# -*- coding: utf-8 -*-
"""
river_analysis.extraction
=========================

Tool 1.1: Pure-Python (ZERO ArcPy) River Bankline, Polygon & Centerline
Extraction Engine. Supports three Sentinel-2 + Landsat acquisition modes
(`"nogee_stac"`, `"m2m_download"`, and `"local_tiles"`), runs the full 10-step
Polygon-First Whole-Corridor Engine, and writes clean vector outputs to
`.gpkg` or `.gdb` via `river_analysis.io`.
"""

from __future__ import annotations

import csv
import datetime
import glob
import json
import logging
import math
import multiprocessing
import os
import random
import shutil
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, ThreadPoolExecutor, as_completed, wait
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import pyproj
import requests
import shapely
from osgeo import gdal, ogr, osr
from requests.adapters import HTTPAdapter
from shapely import wkb as shp_wkb
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPolygon,
    Point,
    Polygon,
    box,
    mapping,
    shape,
)
from shapely.ops import linemerge, substring, transform as shp_transform, unary_union
from shapely.prepared import prep
from shapely.strtree import STRtree
from urllib3.util import Retry

from river_analysis import _polygon_engine as pe
from river_analysis._auto_calibrate import auto_calibrate_geomorphic_regimes
from river_analysis._orchestrator import (
    PipelineTask,
    PipelinedCorridorOrchestrator,
    Stage1Result,
    Stage2Result,
)
from river_analysis._resources import (
    DynamicDispatchGovernor,
    apply_worker_resource_limits,
    apply_worker_thread_limits,
    can_spawn_worker_processes,
    compute_tail_chunk_workers,
    compute_worker_plan,
    get_current_process_rss_gb,
    get_worker_mp_context,
    make_process_pool,
)
from river_analysis._stac_ingest import (
    compute_season_window,
    compute_water_mask_from_local_raster,
    normalize_raster_storage_mode,
    resolve_tile_resolution_m,
    run_nogee_stac_tile,
    split_date_window_excluding_months,
)
from river_analysis._terrain import (
    build_copernicus_vsicurl_vrt,
    build_local_gorge_lookup,
    build_topographic_barrier_polygon,
    detect_valley_confinement,
    is_virtual_or_remote_dem,
)
from river_analysis.config import (
    CoordinateSystemsConfig,
    DatumConfig,
    GeomorphicRegimeConfig,
    RiverConfig,
    RiverMetaConfig,
    SpatialFiltersConfig,
    YearDefaultsConfig,
    apply_river_config_overrides,
    load_river_config,
    normalize_exclude_months,
    save_river_config,
)
from river_analysis.credentials import CredentialsConfig
from river_analysis.crs import (
    DynamicUTMTransformer,
    compute_polygon_utm_area_m2,
    resolve_corridor_metric_crs,
)
from river_analysis._tiling import generate_corridor_tiles, generate_corridor_tiles_from_coords
from river_analysis.io import read_vector, write_vector

gdal.UseExceptions()
ogr.UseExceptions()

logger = logging.getLogger(__name__)

TF_4326_TO_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
TF_3857_TO_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform


VALID_SOURCE_MODES = frozenset({"nogee_stac", "m2m_download", "local_tiles"})

INTERMEDIATE_STEP_LAYERS: Tuple[str, ...] = (
    "step01_raw_water",
    "step02_reach_filter",
    "step03_island_filter",
    "step04_terrain_barrier",
    "step05_bridge_weld",
    "step06_belt_closing",
    "step07_voronoi_banks",
    "step08_terminal_trim",
    "step09_loop_pruning",
    "step10_smooth_snap_clean",
)

LEGACY_INTERMEDIATE_LAYER_ALIASES: Dict[str, str] = {
    "Step1_Raw_Water_Polygons": "step01_raw_water",
    "Step2_Reach_Span_Filtered": "step02_reach_filter",
    "Step3_HoleFilled_Channel_Polygons": "step03_island_filter",
    "Step4b_Topographic_Barrier": "step04_terrain_barrier",
    "Step4_Unified_Corridor_Envelope": "step05_bridge_weld",
    "Step5_Unpruned_Channel_Envelope": "step06_belt_closing",
    "Step5_Pruned_Channel_Envelope": "step06_belt_closing",
    "Step6_Raw_Left_Bank": "step08_terminal_trim",
    "Step6_Raw_Right_Bank": "step08_terminal_trim",
    "Step6_Raw_Centerline": "step08_terminal_trim",
    "Step7_Pruned_Left_Bank": "step09_loop_pruning",
    "Step7_Pruned_Right_Bank": "step09_loop_pruning",
    "Step8_Smoothed_Left_Bank": "step10_smooth_snap_clean",
    "Step8_Smoothed_Right_Bank": "step10_smooth_snap_clean",
}


def resolve_intermediate_layer_name(layer_name: str) -> str:
    """Resolve a legacy ``Step1_..Step8_`` layer name to its canonical ``step01_..step10_`` name."""
    raw = str(layer_name or "").strip()
    return LEGACY_INTERMEDIATE_LAYER_ALIASES.get(raw, raw)


def _dedupe_chunk_polygons_by_seams(
    chunk_poly_lists: Sequence[Sequence[Polygon]],
    guide_line: LineString,
    seams: Sequence[float],
) -> List[Polygon]:
    """Keep each polygon only in the chunk owning its centroid station between overlap midpoints."""
    if not chunk_poly_lists:
        return []
    if len(chunk_poly_lists) == 1:
        return [p for p in chunk_poly_lists[0] if p is not None and not p.is_empty]
    out: List[Polygon] = []
    for idx, plist in enumerate(chunk_poly_lists):
        lo = float(seams[idx - 1]) if idx > 0 and (idx - 1) < len(seams) else -float("inf")
        hi = float(seams[idx]) if idx < len(seams) else float("inf")
        is_last = idx >= len(seams)
        for p in plist:
            if p is None or p.is_empty:
                continue
            s = float(guide_line.project(p.centroid))
            if s >= lo and (s <= hi if is_last else s < hi):
                out.append(p)
    return out


def _collect_intermediate_layers_from_gpkg(gpkg_path: str) -> Dict[str, List[Tuple[bytes, Dict[str, Any]]]]:
    """Read any persisted canonical intermediate step layers from a temporary per-year GeoPackage."""
    import sqlite3

    present: set[str] = set()
    con = sqlite3.connect(gpkg_path)
    try:
        present = {
            str(row[0])
            for row in con.execute("SELECT table_name FROM gpkg_contents").fetchall()
        }
    finally:
        con.close()
    out: Dict[str, List[Tuple[bytes, Dict[str, Any]]]] = {}
    for lname in INTERMEDIATE_STEP_LAYERS:
        if lname not in present:
            continue
        vl = read_vector(gpkg_path, layer=lname)
        items = [
            (g.wkb, dict(r))
            for g, r in zip(vl.geometries, vl.records)
            if g is not None and not g.is_empty
        ]
        if items:
            out[lname] = items
    return out


def normalize_source_mode(source_mode: str) -> str:
    """
    Normalize a CLI token, legacy alias, or human-readable ArcGIS Pro dropdown label
    to a canonical extraction backend (`'nogee_stac'`, `'m2m_download'`, or `'local_tiles'`).
    """
    raw = str(source_mode or "").strip()
    low = raw.lower()
    if not low:
        return "nogee_stac"

    if low in {"gee", "google earth engine", "earth engine"} or "google earth engine" in low:
        raise ValueError(
            "source_mode='gee' was archived to experiments/legacy/gee_comparison/ as a reference comparison track. "
            "Supported active Sentinel-2 / Landsat modes are: ['local_tiles', 'm2m_download', 'nogee_stac']."
        )

    direct_aliases = {
        "nogee_stac": "nogee_stac",
        "cloud_stac": "nogee_stac",
        "stac": "nogee_stac",
        "cloud stac": "nogee_stac",
        "cloud stac (sentinel-2 & landsat)": "nogee_stac",
        "cloud stac - sentinel-2 & landsat (recommended - no token required)": "nogee_stac",
        "m2m_download": "m2m_download",
        "direct_download": "m2m_download",
        "direct download": "m2m_download",
        "direct download (copernicus cdse + usgs m2m)": "m2m_download",
        "local_tiles": "local_tiles",
        "local": "local_tiles",
        "local imagery": "local_tiles",
        "local imagery folder": "local_tiles",
        "local pre-downloaded imagery": "local_tiles",
        "local pre-downloaded imagery folder": "local_tiles",
    }
    if low in direct_aliases:
        return direct_aliases[low]

    if "cloud stac" in low or "nogee" in low or "stac" in low:
        return "nogee_stac"
    if "direct download" in low or "cdse" in low or "m2m" in low:
        return "m2m_download"
    if "local" in low:
        return "local_tiles"

    raise ValueError(
        f"Unsupported source_mode {source_mode!r}; expected one of {sorted(VALID_SOURCE_MODES)} "
        "or a supported GUI label (e.g. 'Cloud STAC (Sentinel-2 & Landsat)')."
    )


@dataclass
class ExtractionResult:
    """Structured output returned by `extract_banklines`."""

    river_id: str
    years: List[int]
    source_mode: str
    output_path: str
    left_bank_layer: str
    right_bank_layer: str
    centerline_layer: str
    polygon_layer: str = "Annual_River_Polygons"
    qa_reports: Dict[int, Dict[str, Any]] = field(default_factory=dict)
    tiles_dir: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def polygon_path(self) -> str:
        if os.path.isdir(self.output_path) or self.output_path.lower().endswith((".gpkg", ".gdb")):
            return f"{self.output_path}/{self.polygon_layer}"
        return self.polygon_layer

    @property
    def left_bank_path(self) -> str:
        if os.path.isdir(self.output_path) or self.output_path.lower().endswith((".gpkg", ".gdb")):
            return f"{self.output_path}/{self.left_bank_layer}"
        return self.left_bank_layer

    @property
    def right_bank_path(self) -> str:
        if os.path.isdir(self.output_path) or self.output_path.lower().endswith((".gpkg", ".gdb")):
            return f"{self.output_path}/{self.right_bank_layer}"
        return self.right_bank_layer

    @property
    def centerline_path(self) -> str:
        if os.path.isdir(self.output_path) or self.output_path.lower().endswith((".gpkg", ".gdb")):
            return f"{self.output_path}/{self.centerline_layer}"
        return self.centerline_layer

    @property
    def years_extracted(self) -> List[int]:
        return self.years

    @property
    def left_count(self) -> int:
        return sum(int(v.get("left_features", 1 if v.get("qa_left") else 0)) for v in self.qa_reports.values())

    @property
    def right_count(self) -> int:
        return sum(int(v.get("right_features", 1 if v.get("qa_right") else 0)) for v in self.qa_reports.values())


def create_resilient_session(max_retries: int = 5, backoff_factor: float = 30.0) -> requests.Session:
    session = requests.Session()
    retry_strategy = Retry(
        total=max_retries,
        backoff_factor=backoff_factor,
        status_forcelist=[429, 500, 502, 503, 504],
        raise_on_status=False,
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=10, pool_maxsize=20)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def download_file_with_backoff(
    session: requests.Session,
    url: str,
    out_path: str,
    max_attempts: int = 5,
    initial_backoff: float = 30.0,
    chunk_size: int = 1024 * 1024,
) -> bool:
    tmp_path = out_path + ".part"
    for attempt in range(1, max_attempts + 1):
        try:
            headers = {}
            downloaded_bytes = 0
            if os.path.exists(tmp_path):
                downloaded_bytes = os.path.getsize(tmp_path)
                if downloaded_bytes > 0:
                    headers["Range"] = f"bytes={downloaded_bytes}-"

            resp = session.get(url, headers=headers, stream=True, timeout=(15, 90))
            if resp.status_code == 416 and os.path.exists(tmp_path):
                os.replace(tmp_path, out_path)
                return True
            if resp.status_code in (200, 206):
                mode = "ab" if (resp.status_code == 206 and downloaded_bytes > 0) else "wb"
                with open(tmp_path, mode) as f:
                    for chunk in resp.iter_content(chunk_size=chunk_size):
                        if chunk:
                            f.write(chunk)
                os.replace(tmp_path, out_path)
                return True
            if resp.status_code == 429 or resp.status_code >= 500:
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else (initial_backoff * (2 ** (attempt - 1))) + random.uniform(0.1, 1.0)
                time.sleep(delay)
            else:
                return False
        except (requests.exceptions.RequestException, ConnectionResetError, TimeoutError):
            delay = (initial_backoff * (2 ** (attempt - 1))) + random.uniform(0.1, 1.0)
            time.sleep(delay)
    return False


class USGSM2MClient:
    """USGS Machine-to-Machine (M2M) API client for Landsat C2 L2 (zero ArcPy)."""

    BASE_URL = "https://m2m.cr.usgs.gov/api/api/json/stable"

    def __init__(self, username: str, application_token: str):
        self.username = username
        self.token = application_token
        self.api_key: Optional[str] = None
        self.session = create_resilient_session(max_retries=5, backoff_factor=15.0)

    def login(self) -> bool:
        if not self.username or not self.token:
            return False
        resp = self.session.post(f"{self.BASE_URL}/login-token", json={"username": self.username, "token": self.token}, timeout=30)
        data = resp.json()
        if data.get("errorCode"):
            return False
        self.api_key = data.get("data")
        if self.api_key:
            self.session.headers.update({"X-Auth-Token": self.api_key})
            return True
        return False

    def logout(self) -> None:
        if self.api_key:
            try:
                self.session.post(f"{self.BASE_URL}/logout", timeout=15)
            except Exception:
                pass
            self.api_key = None

    def search_scenes(
        self,
        bbox: Tuple[float, float, float, float],
        start_date: str,
        end_date: str,
        max_cloud: int = 40,
        dataset_name: Optional[str] = None,
        exclude_months: Optional[Sequence[int]] = None,
    ) -> List[Dict[str, Any]]:
        if not self.api_key and not self.login():
            return []
        if not dataset_name:
            yr = int(start_date.split("-")[0])
            dataset_name = "landsat_ot_c2_l2" if yr >= 2013 else ("landsat_etm_c2_l2" if yr >= 1999 else "landsat_tm_c2_l2")
        excl_list = normalize_exclude_months(exclude_months)
        excl_set = set(excl_list)
        segments = split_date_window_excluding_months(start_date, end_date, excl_list)
        min_lon, min_lat, max_lon, max_lat = bbox
        deduped: Dict[str, Dict[str, Any]] = {}
        ordered: List[Dict[str, Any]] = []
        for seg_start, seg_end in segments:
            payload = {
                "datasetName": dataset_name,
                "maxResults": 10,
                "sortOrder": "ASC",
                "sceneFilter": {
                    "spatialFilter": {
                        "filterType": "mbr",
                        "lowerLeft": {"latitude": min_lat, "longitude": min_lon},
                        "upperRight": {"latitude": max_lat, "longitude": max_lon},
                    },
                    "acquisitionFilter": {"start": seg_start, "end": seg_end},
                    "cloudCoverFilter": {"min": 0, "max": max_cloud},
                },
            }
            logger.info("[USGS M2M] Searching %s (%s..%s, cloud <= %s%%)...", dataset_name, seg_start, seg_end, max_cloud)
            resp = self.session.post(f"{self.BASE_URL}/scene-search", json=payload, timeout=60)
            data = resp.json()
            if data.get("errorCode"):
                logger.warning("[USGS M2M] Scene search error (%s..%s): %s", seg_start, seg_end, data.get("errorCode"))
                continue
            for scene in data.get("data", {}).get("results", []):
                eid = str(scene.get("entityId") or scene.get("displayId") or "")
                acq_dt = str(scene.get("publishDate") or "")
                temporal = scene.get("temporalCoverage") or {}
                t_start = str(temporal.get("startDate") or acq_dt)[:10]
                if excl_set and len(t_start) >= 7:
                    try:
                        if int(t_start[5:7]) in excl_set:
                            continue
                    except ValueError:
                        pass
                if eid:
                    if eid in deduped:
                        continue
                    deduped[eid] = scene
                ordered.append(scene)
        logger.info("[USGS M2M] Found %d candidate Landsat scene(s).", len(ordered))
        return ordered

    def download_bands(self, entity_id: str, dest_dir: str, dataset_name: Optional[str] = None) -> List[str]:
        if not self.api_key and not self.login():
            return []
        if not dataset_name:
            dataset_name = (
                "landsat_etm_c2_l2" if ("LE07" in entity_id or "ETM" in entity_id)
                else ("landsat_tm_c2_l2" if (entity_id.startswith(("LT05", "LT04")) or "TM" in entity_id) else "landsat_ot_c2_l2")
            )
        resp = self.session.post(f"{self.BASE_URL}/download-options", json={"datasetName": dataset_name, "entityIds": [entity_id]}, timeout=45)
        options = resp.json().get("data", [])
        target_suffixes = ("_SR_B1.TIF", "_SR_B2.TIF", "_SR_B3.TIF", "_SR_B4.TIF", "_SR_B5.TIF", "_SR_B6.TIF", "_SR_B7.TIF", "_QA_PIXEL.TIF")
        os.makedirs(dest_dir, exist_ok=True)
        all_items = []
        for opt in options:
            all_items.append(opt)
            all_items.extend(opt.get("secondaryDownloads", []) or [])
        tasks: List[Tuple[str, str]] = []
        to_req: List[Dict[str, Any]] = []
        seen = set()
        for item in all_items:
            name = (item.get("displayId") or item.get("productName") or "").upper()
            sec_id = (item.get("secondaryId") or "").upper()
            if any(name.endswith(s) for s in target_suffixes) or any(s in sec_id for s in ("SR_B", "QA_PIXEL")):
                uid = item.get("entityId") or item.get("id")
                if uid and uid not in seen:
                    seen.add(uid)
                    if item.get("url"):
                        tasks.append((item.get("displayId") or f"{entity_id}_{sec_id}.TIF", item["url"]))
                    elif item.get("entityId") and item.get("id"):
                        to_req.append({"entityId": item["entityId"], "productId": item["id"], "displayId": item.get("displayId")})
        if to_req:
            req_r = self.session.post(f"{self.BASE_URL}/download-request", json={"downloads": [{"entityId": r["entityId"], "productId": r["productId"]} for r in to_req]}, timeout=45)
            avail = req_r.json().get("data", {}).get("availableDownloads", [])
            avail_map = {a.get("entityId"): a.get("url") for a in avail if a.get("url")}
            for r in to_req:
                if r["entityId"] in avail_map:
                    tasks.append((r.get("displayId") or f"{r['entityId']}.TIF", avail_map[r["entityId"]]))
        downloaded: List[str] = []
        logger.info("[USGS M2M] Downloading %d band file(s) for scene %s -> %s", len(tasks), entity_id, dest_dir)
        for idx, (fname, url) in enumerate(tasks, start=1):
            out_p = os.path.join(dest_dir, fname)
            if os.path.exists(out_p) and os.path.getsize(out_p) > 1000:
                logger.info("[USGS M2M] Cached band %d/%d: %s", idx, len(tasks), fname)
                downloaded.append(out_p)
            elif download_file_with_backoff(self.session, url, out_p, max_attempts=4, initial_backoff=10.0):
                logger.info("[USGS M2M] Downloaded band %d/%d: %s", idx, len(tasks), fname)
                downloaded.append(out_p)
            else:
                logger.warning("[USGS M2M] Failed downloading band %d/%d: %s", idx, len(tasks), fname)
        return downloaded


class CopernicusCDSEClient:
    """Copernicus Data Space Ecosystem (CDSE) API client (zero ArcPy)."""

    AUTH_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    ODATA_URL = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"
    PROCESS_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"

    def __init__(self, username: str = "", password: str = "", client_id: str = "cdse-public", client_secret: str = ""):
        self.username = username
        self.password = password
        self.client_id = client_id or "cdse-public"
        self.client_secret = client_secret
        self.access_token: Optional[str] = None
        self.session = create_resilient_session(max_retries=5, backoff_factor=15.0)

    def login(self) -> bool:
        if self.client_secret and self.client_id and self.client_id != "cdse-public":
            data = {"client_id": self.client_id, "client_secret": self.client_secret, "grant_type": "client_credentials"}
        elif self.username and self.password:
            data = {"client_id": self.client_id, "username": self.username, "password": self.password, "grant_type": "password"}
        else:
            return False
        resp = self.session.post(self.AUTH_URL, data=data, timeout=30)
        if resp.status_code == 200:
            self.access_token = resp.json().get("access_token")
            if self.access_token:
                self.session.headers.update({"Authorization": f"Bearer {self.access_token}"})
                return True
        return False

    def fetch_sentinel2_process_api(
        self,
        bbox: Tuple[float, float, float, float],
        start_date: str,
        end_date: str,
        out_tif_path: str,
        max_cloud: int = 25,
        exclude_months: Optional[Sequence[int]] = None,
    ) -> bool:
        if not self.access_token and not self.login():
            return False
        if os.path.exists(out_tif_path) and os.path.getsize(out_tif_path) > 1000:
            logger.info("[CDSE] Using cached Sentinel-2 Process API raster: %s", out_tif_path)
            return True
        excl_list = normalize_exclude_months(exclude_months)
        if excl_list:
            segments = split_date_window_excluding_months(start_date, end_date, excl_list)
            if len(segments) == 1:
                start_date, end_date = segments[0]
            else:
                logger.warning(
                    "[CDSE] Process API returns a single composite TIFF and cannot exclude interior months %s "
                    "across %d split segments for %s..%s. Proceeding with full window; use source_mode='nogee_stac' "
                    "for exact multi-segment month exclusion.",
                    excl_list,
                    len(segments),
                    start_date,
                    end_date,
                )
        os.makedirs(os.path.dirname(os.path.abspath(out_tif_path)), exist_ok=True)
        min_lon, min_lat, max_lon, max_lat = bbox
        mid_lat = 0.5 * (min_lat + max_lat)
        dx_m = abs(max_lon - min_lon) * 111320.0 * math.cos(math.radians(mid_lat))
        dy_m = abs(max_lat - min_lat) * 110540.0
        width = min(2500, max(256, int(round(dx_m / 10.0))))
        height = min(2500, max(256, int(round(dy_m / 10.0))))
        payload = {
            "input": {
                "bounds": {"bbox": [min_lon, min_lat, max_lon, max_lat], "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}},
                "data": [{"type": "sentinel-2-l2a", "dataFilter": {"timeRange": {"from": f"{start_date}T00:00:00Z", "to": f"{end_date}T23:59:59Z"}, "maxCloudCoverage": max_cloud}}],
            },
            "output": {"width": width, "height": height, "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}]},
            "evalscript": "//VERSION=3\nfunction setup(){return{input:['B02','B03','B04','B08','B11','B12','SCL','dataMask'],output:{bands:8,sampleType:'FLOAT32'}};}\nfunction evaluatePixel(s){return [s.B02,s.B03,s.B04,s.B08,s.B11,s.B12,s.SCL,s.dataMask];}\n",
        }
        logger.info(
            "[CDSE] Requesting Sentinel-2 L2A (%dx%d px, %s..%s, cloud <= %s%%)...",
            width,
            height,
            start_date,
            end_date,
            max_cloud,
        )
        resp = self.session.post(self.PROCESS_URL, headers={"Authorization": f"Bearer {self.access_token}", "Content-Type": "application/json", "Accept": "image/tiff"}, json=payload, timeout=(20, 120))
        if resp.status_code == 200:
            tmp = out_tif_path + ".part"
            with open(tmp, "wb") as f:
                f.write(resp.content)
            os.replace(tmp, out_tif_path)
            logger.info("[CDSE] Downloaded Sentinel-2 raster -> %s", out_tif_path)
            return True
        logger.warning("[CDSE] Process API returned HTTP %s.", resp.status_code)
        return False


def get_polyline_bbox_wgs84(guide_polyline: Union[str, LineString], buffer_km: float = 10.0) -> Tuple[float, float, float, float]:
    """
    Pure-OGR/Shapely WGS84 bounding box extraction around a river guide polyline + `buffer_km`.
    """
    if isinstance(guide_polyline, LineString):
        line_wgs84 = guide_polyline
    else:
        vl = read_vector(str(guide_polyline), target_crs="EPSG:4326")
        lines = [g for g in vl.geometries if g is not None and not g.is_empty]
        if not lines:
            raise ValueError(f"No valid polyline geometry found in {guide_polyline}")
        line_wgs84 = _ensure_single_linestring(unary_union(lines))

    c_lon, c_lat = line_wgs84.centroid.x, line_wgs84.centroid.y
    utm = DynamicUTMTransformer("EPSG:4326")
    line_utm = utm.project_geometry_to_local_utm(line_wgs84, c_lon, c_lat)
    buf_utm = line_utm.buffer(float(buffer_km) * 1000.0)
    buf_wgs = utm.project_geometry_from_local_utm(buf_utm, c_lon, c_lat)
    min_lon, min_lat, max_lon, max_lat = buf_wgs.bounds
    return (float(min_lon), float(min_lat), float(max_lon), float(max_lat))


def _iter_polygons(geom: Any) -> List[Polygon]:
    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, (MultiPolygon, GeometryCollection)):
        out: List[Polygon] = []
        for g in geom.geoms:
            out.extend(_iter_polygons(g))
        return out
    return []


def _ensure_single_polygon(geom: Any, guide: Optional[LineString] = None) -> Polygon:
    polys = [p for p in _iter_polygons(geom) if not p.is_empty and p.area > 0]
    if not polys:
        raise ValueError(f"Expected Polygon with area > 0, got {type(geom).__name__}")
    if guide is not None and len(polys) > 1:
        return max(polys, key=lambda p: (p.intersection(guide).length, p.area))
    return max(polys, key=lambda p: p.area)


def _ensure_single_linestring(geom: Any) -> LineString:
    if isinstance(geom, LineString):
        return geom
    if isinstance(geom, MultiLineString):
        merged = linemerge(geom)
        if isinstance(merged, LineString):
            return merged
        return max(merged.geoms, key=lambda g: g.length)
    if isinstance(geom, GeometryCollection):
        lines = [g for g in geom.geoms if isinstance(g, (LineString, MultiLineString))]
        if lines:
            return _ensure_single_linestring(linemerge(lines))
    raise ValueError(f"Expected LineString, got {type(geom).__name__}")


def _dedup_coords(coords: Sequence[Tuple[float, float]], tol: float = 1e-4) -> List[Tuple[float, float]]:
    out: List[Tuple[float, float]] = []
    for c in coords:
        if not out or math.hypot(c[0] - out[-1][0], c[1] - out[-1][1]) > tol:
            out.append((float(c[0]), float(c[1])))
    return out


def _trim_terminal_cross_channel_cap(line: LineString, guide: LineString) -> LineString:
    coords = list(line.coords)
    if len(coords) < 20:
        return line
    cum = [0.0]
    for i in range(1, len(coords)):
        cum.append(cum[-1] + math.hypot(coords[i][0] - coords[i - 1][0], coords[i][1] - coords[i - 1][1]))
    total_len = cum[-1]
    start_idx = next((i for i, d in enumerate(cum) if d >= total_len - 25000.0), 0)
    g_len = float(guide.length)
    p_end = guide.interpolate(g_len)
    p_prev = guide.interpolate(max(0.0, g_len - 2000.0))
    tx_raw, ty_raw = p_end.x - p_prev.x, p_end.y - p_prev.y
    t_norm = math.hypot(tx_raw, ty_raw)
    tx, ty = (tx_raw / t_norm, ty_raw / t_norm) if t_norm > 1e-9 else (1.0, 0.0)
    tail_coords = coords[start_idx:]
    s_vals = [float(guide.project(Point(c))) for c in tail_coords]
    s_ext = [
        sv if (g_len - sv) >= 10.0 else g_len + ((c[0] - p_end.x) * tx + (c[1] - p_end.y) * ty)
        for sv, c in zip(s_vals, tail_coords)
    ]
    tail_at_end = [k for k, sv in enumerate(s_vals) if (g_len - sv) < 10.0]
    if len(tail_at_end) >= 4:
        k_first = tail_at_end[0]
        max_k = max(range(max(0, k_first - 5), len(s_ext)), key=lambda k: s_ext[k])
        if min(s_ext[max_k:]) - s_ext[max_k] < -300.0:
            return LineString(coords[: start_idx + max(0, k_first - 1) + 1])
    return line


def _clip_bankline_to_guide_span(
    line: LineString, guide: LineString, start_margin_m: float = 500.0, end_margin_m: float = 1500.0
) -> LineString:
    coords = list(line.coords)
    if len(coords) < 4:
        return line
    s_vals = [float(guide.project(Point(c))) for c in coords]
    if s_vals[0] > s_vals[-1]:
        coords, s_vals = coords[::-1], s_vals[::-1]
    s_min = float(start_margin_m)
    s_max = max(s_min + 1000.0, float(guide.length) - float(end_margin_m))
    i_start = next((idx for idx, sv in enumerate(s_vals) if sv >= s_min), 0)
    i_end = len(coords) - 1
    for idx in range(i_start + 1, len(coords)):
        if s_vals[idx] >= s_max:
            i_end = idx
            break
    if i_end - i_start >= 2:
        coords, s_vals = coords[i_start : i_end + 1], s_vals[i_start : i_end + 1]
    return LineString(_dedup_coords(coords)) if len(coords) >= 2 else line


def _vectorize_tile_mask_to_crs(
    tif_path: str,
    neg_controls: Sequence[Dict[str, Any]],
    target_crs: Union[str, pyproj.CRS] = "EPSG:3857",
    kernel_radius: Optional[int] = None,
    min_area_m2: float = 15_000.0,
) -> Tuple[List[Polygon], Polygon, float]:
    ds = gdal.Open(tif_path, gdal.GA_ReadOnly)
    if ds is None:
        raise RuntimeError(f"Failed to open raster: {tif_path}")
    try:
        w_idx = 4 if ds.RasterCount >= 4 else 1
        for b_i in range(1, ds.RasterCount + 1):
            if str(ds.GetRasterBand(b_i).GetDescription() or "").strip().lower() == "water":
                w_idx = b_i
                break
        rb_w = ds.GetRasterBand(w_idx)
        raw_w = rb_w.ReadAsArray()
        nd_w = rb_w.GetNoDataValue()
        if nd_w is not None and math.isfinite(float(nd_w)):
            water = ((raw_w > 0) & (raw_w != nd_w)).astype(np.uint8)
        else:
            water = (raw_w > 0).astype(np.uint8)
        gt = ds.GetGeoTransform()
        proj_wkt = ds.GetProjection()
        srs = osr.SpatialReference()
        srs.ImportFromWkt(proj_wkt)
        try:
            epsg_code = pyproj.CRS.from_wkt(proj_wkt).to_epsg() if proj_wkt else None
        except Exception:
            epsg_code = None
        if epsg_code is None and proj_wkt:
            try:
                srs.AutoIdentifyEPSG()
                epsg_code = srs.GetAuthorityCode(None)
            except Exception:
                epsg_code = None
        src_crs = f"EPSG:{epsg_code}" if epsg_code else pyproj.CRS.from_wkt(proj_wkt)
        res_m = float(abs(gt[1])) if abs(gt[1]) > 0.1 else 10.0
        eff_radius = (
            int(pe.compute_sensor_scaled_params(res_m)["kernel_radius"])
            if kernel_radius is None
            else int(kernel_radius)
        )
        rows, cols = water.shape
        xmin, ymax = gt[0], gt[3]
        xmax, ymin = xmin + cols * gt[1], ymax + rows * gt[5]
        tile_box_src = box(min(xmin, xmax), min(ymin, ymax), max(xmin, xmax), max(ymin, ymax))
        tf_src_to_target = pyproj.Transformer.from_crs(src_crs, target_crs, always_xy=True).transform
        tile_fp_target = shp_transform(tf_src_to_target, tile_box_src)

        if neg_controls:
            tf_wgs_to_src = pyproj.Transformer.from_crs("EPSG:4326", src_crs, always_xy=True).transform
            excl_geoms = [shp_transform(tf_wgs_to_src, nc["geom_wgs84"]) for nc in neg_controls]
            excl_geoms = [g for g in excl_geoms if g.intersects(tile_box_src)]
            if excl_geoms:
                mem_ogr = (ogr.GetDriverByName("Memory") or ogr.GetDriverByName("MEM")).CreateDataSource("excl")
                lyr_e = mem_ogr.CreateLayer("excl", srs=srs, geom_type=ogr.wkbPolygon)
                for g_e in excl_geoms:
                    feat = ogr.Feature(lyr_e.GetLayerDefn())
                    feat.SetGeometry(ogr.CreateGeometryFromWkb(g_e.wkb))
                    lyr_e.CreateFeature(feat)
                excl_ds = gdal.GetDriverByName("MEM").Create("", cols, rows, 1, gdal.GDT_Byte)
                excl_ds.SetGeoTransform(gt)
                excl_ds.SetProjection(proj_wkt)
                excl_ds.GetRasterBand(1).Fill(0)
                gdal.RasterizeLayer(excl_ds, [1], lyr_e, burn_values=[1])
                water[excl_ds.GetRasterBand(1).ReadAsArray() > 0] = 0
                excl_ds = None
                mem_ogr = None

        if eff_radius > 0:
            from scipy import ndimage

            y_g, x_g = np.ogrid[-eff_radius : eff_radius + 1, -eff_radius : eff_radius + 1]
            struct = (x_g * x_g + y_g * y_g) <= (eff_radius * eff_radius)
            opened = ndimage.binary_opening(water > 0, structure=struct).astype(np.uint8)
        else:
            opened = water

        mem_ras = gdal.GetDriverByName("MEM").Create("", cols, rows, 1, gdal.GDT_Byte)
        mem_ras.SetGeoTransform(gt)
        mem_ras.SetProjection(proj_wkt)
        mem_ras.GetRasterBand(1).WriteArray(opened)
        vec_ds = (ogr.GetDriverByName("Memory") or ogr.GetDriverByName("MEM")).CreateDataSource("poly")
        vec_lyr = vec_ds.CreateLayer("poly", srs=srs, geom_type=ogr.wkbPolygon)
        vec_lyr.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
        gdal.Polygonize(mem_ras.GetRasterBand(1), mem_ras.GetRasterBand(1), vec_lyr, 0, [], callback=None)

        polys_target: List[Polygon] = []
        for feat in vec_lyr:
            if feat.GetField("val") != 1:
                continue
            gref = feat.GetGeometryRef()
            if gref is None:
                continue
            g_utm = shp_wkb.loads(bytes(gref.ExportToWkb()))
            if not g_utm.is_valid:
                g_utm = g_utm.buffer(0)
            for pg in _iter_polygons(g_utm):
                if pg.area < min_area_m2:
                    continue
                pg_target = shp_transform(tf_src_to_target, pg)
                if not pg_target.is_valid:
                    pg_target = pg_target.buffer(0)
                polys_target.extend(_iter_polygons(pg_target))
        mem_ras = None
        vec_ds = None
    finally:
        ds = None
    return polys_target, tile_fp_target, res_m


def _vectorize_tile_mask_to_3857(
    tif_path: str,
    neg_controls: Sequence[Dict[str, Any]],
    kernel_radius: Optional[int] = None,
    min_area_m2: float = 15_000.0,
) -> Tuple[List[Polygon], Polygon, float]:
    return _vectorize_tile_mask_to_crs(
        tif_path,
        neg_controls=neg_controls,
        target_crs="EPSG:3857",
        kernel_radius=kernel_radius,
        min_area_m2=min_area_m2,
    )


def _dissolve_overlapping_polygons(polys: List[Polygon]) -> List[Polygon]:
    if len(polys) <= 1:
        return polys
    # Process largest polygons first so prepared geometry predicates cache massive perimeters.
    ordered = sorted(polys, key=lambda p: p.area, reverse=True)
    tree = STRtree(ordered)
    parent = list(range(len(ordered)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, pg in enumerate(ordered):
        cands = [int(j) for j in tree.query(pg) if int(j) > i and find(int(j)) != find(i)]
        if not cands:
            continue
        if len(cands) >= 2:
            p_pg = prep(pg)
            for j in cands:
                if find(j) != find(i) and p_pg.intersects(ordered[j]):
                    union(i, j)
        else:
            j = cands[0]
            if pg.intersects(ordered[j]):
                union(i, j)
    groups: Dict[int, List[Polygon]] = {}
    for i, pg in enumerate(ordered):
        groups.setdefault(find(i), []).append(pg)
    dissolved: List[Polygon] = []
    for grp in groups.values():
        if len(grp) == 1:
            dissolved.append(grp[0])
        else:
            u = unary_union(grp)
            if not u.is_valid:
                u = u.buffer(0)
            dissolved.extend(_iter_polygons(u))
    return dissolved


def _compute_utm_qa(
    line_metric: LineString,
    guide_metric: LineString,
    src_crs: Union[str, pyproj.CRS] = "EPSG:3857",
) -> Dict[str, Any]:
    utm = DynamicUTMTransformer(src_crs)
    coords = list(line_metric.coords)
    cum = utm.compute_polyline_utm_length_m(coords)
    max_seg = 0.0
    if len(coords) >= 2:
        tf_to_4326 = pyproj.Transformer.from_crs(src_crs, "EPSG:4326", always_xy=True).transform
        for i in range(len(coords) - 1):
            mx = 0.5 * (coords[i][0] + coords[i + 1][0])
            my = 0.5 * (coords[i][1] + coords[i + 1][1])
            lon_m, lat_m = tf_to_4326(mx, my)
            tf = utm.get_forward_transform(lon_m, lat_m)
            p0 = tf(*coords[i])
            p1 = tf(*coords[i + 1])
            d = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if d > max_seg:
                max_seg = d
    tent_cnt, _ = pe.count_branch_spurs(line_metric, guide_metric, src_crs=src_crs)
    return {
        "utm_len_km": round(cum / 1000.0, 2),
        "is_simple": bool(line_metric.is_simple),
        "max_seg_len_m": round(max_seg, 1),
        "n_tentacles": int(tent_cnt),
    }


def _build_ad_hoc_river_config(guide_path: str, buffer_km: float = 10.0) -> Tuple[RiverConfig, LineString, LineString]:
    vl = read_vector(guide_path, target_crs="EPSG:4326")
    geoms = [g for g in vl.geometries if g is not None and not g.is_empty]
    if not geoms:
        raise ValueError(f"Guide polyline is empty: {guide_path}")
    guide_wgs = _ensure_single_linestring(unary_union(geoms))
    guide_3857 = shp_transform(TF_4326_TO_3857, guide_wgs)
    utm = DynamicUTMTransformer("EPSG:4326")
    len_km = max(1.0, utm.compute_polyline_utm_length_m(list(guide_wgs.coords)) / 1000.0)
    mid = guide_wgs.interpolate(0.5, normalized=True)
    _, epsg = DynamicUTMTransformer.get_zone_and_epsg(mid.x, mid.y)
    hw_m = max(1500.0, float(buffer_km) * 1000.0)

    cfg = RiverConfig(
        river=RiverMetaConfig(
            id="custom_river",
            name="Custom River",
            basin="Custom",
            flow_direction="upstream-to-downstream",
            expected_flow_vector=[1.0, 0.0],
            expected_flow_direction_deg=90.0,
        ),
        datum=DatumConfig(
            centerline_geojson=str(guide_path),
            stations_500m_geojson="",
            dem_mosaic_vrt="",
            reference_ground_length_km=round(len_km, 2),
            coordinate_systems=CoordinateSystemsConfig(base_geographic_epsg=4326, planar_work_epsg=3857, utm_zones=[epsg]),
        ),
        geomorphic_regimes=[
            GeomorphicRegimeConfig(
                name="Alluvial Corridor",
                station_start_km=0.0,
                station_end_km=float("inf"),
                confinement_type="alluvial",
                corridor_half_width_m=hw_m,
                max_braid_proximity_m=max(700.0, 0.25 * hw_m),
                max_braid_gap_m=max(2000.0, 0.5 * hw_m),
                max_braid_dist_from_guide_m=hw_m,
                macro_loop_departure_ceiling_m=hw_m,
                closing_longitudinal_m=180.0,
                closing_lateral_m=40.0,
                max_island_area_m2=1_500_000.0,
                bridge_width_m=600.0,
                step2_max_prox_m=400.0,
                is_mountain_gorge=False,
            )
        ],
        spatial_filters=SpatialFiltersConfig(
            max_transect_channel_width_m=hw_m * 2.0,
            min_channel_clearance_m=30.0,
            water_density_threshold=0.15,
            negative_control_masks_geojson=None,
        ),
        year_defaults=YearDefaultsConfig(
            season_start_mm_dd="10-15",
            season_end_mm_dd="11-30",
            max_cloud_cover_pct=60.0,
            default_sensor="SENTINEL_2",
            adaptive_otsu_rails=[-0.08, 0.15],
        ),
    )
    return cfg, guide_wgs, guide_3857


def _vector_dataset_exists(path_str: str) -> bool:
    """Return True if a file, directory, or container/layer vector path exists on disk."""
    if os.path.exists(path_str):
        return True
    norm = path_str.replace("\\", "/")
    for ext in (".gpkg/", ".gdb/"):
        idx = norm.lower().find(ext)
        if idx != -1:
            container = path_str[: idx + len(ext) - 1]
            if os.path.exists(container):
                return True
    return False


def _load_neg_controls(
    cfg: RiverConfig,
    tf_wgs_to_work: Any,
) -> Tuple[List[Dict[str, Any]], Optional[Any]]:
    neg_controls: List[Dict[str, Any]] = []
    nc_rel = cfg.spatial_filters.negative_control_masks_geojson
    if nc_rel:
        nc_path = cfg.resolve_path(nc_rel)
        if _vector_dataset_exists(nc_path):
            if nc_path.lower().endswith((".geojson", ".json")) and os.path.isfile(nc_path):
                with open(nc_path, "r", encoding="utf-8") as f:
                    gj = json.load(f)
                raw_items = [
                    (shape(feat["geometry"]), feat.get("properties") or {})
                    for feat in gj.get("features", [])
                    if feat.get("geometry") is not None
                ]
            else:
                vl = read_vector(nc_path, target_crs="EPSG:4326")
                raw_items = [
                    (geom, rec or {})
                    for geom, rec in zip(vl.geometries, vl.records)
                    if geom is not None and not geom.is_empty
                ]
            for idx, (gw, props) in enumerate(raw_items):
                if props.get("exclude_water", True) is False:
                    continue
                if not gw.is_valid:
                    gw = gw.buffer(0)
                polys = _iter_polygons(gw)
                if not polys:
                    continue
                poly_union = unary_union(polys) if len(polys) > 1 else polys[0]
                neg_controls.append({
                    "name": str(props.get("name") or props.get("Name") or f"excl_{idx + 1}"),
                    "geom_wgs84": poly_union,
                    "geom_3857": shp_transform(TF_4326_TO_3857, poly_union),
                    "geom_metric": shp_transform(tf_wgs_to_work, poly_union),
                })
        else:
            logger.warning("Exclusion polygon layer not found; skipping negative-control mask: %s", nc_path)
    excl_union = unary_union([nc["geom_metric"] for nc in neg_controls]) if neg_controls else None
    return neg_controls, excl_union


def _vectorize_tiles_parallel(
    tifs: Sequence[str],
    neg_controls: Sequence[Dict[str, Any]],
    target_crs: Union[str, pyproj.CRS],
    kernel_radius: Optional[int],
    min_area_m2: float,
    max_workers: Optional[int] = None,
) -> Tuple[List[Polygon], float]:
    """Vectorize tile GeoTIFF water masks in parallel across CPU workers."""
    eff_workers = int(max_workers) if (max_workers is not None and int(max_workers) > 0) else (os.cpu_count() or 4)
    eff_workers = max(1, min(eff_workers, len(tifs)))
    all_polys: List[Polygon] = []
    cell_size_m = 10.0

    def _run_one(tif_p: str) -> Tuple[List[Polygon], float]:
        t_polys, _, res_m = _vectorize_tile_mask_to_crs(
            tif_p,
            neg_controls=neg_controls,
            target_crs=target_crs,
            kernel_radius=kernel_radius,
            min_area_m2=min_area_m2,
        )
        return t_polys, res_m

    if eff_workers == 1 or len(tifs) == 1:
        for tif_p in tifs:
            t_polys, res_m = _run_one(tif_p)
            cell_size_m = res_m
            all_polys.extend(t_polys)
        return all_polys, cell_size_m

    with ThreadPoolExecutor(max_workers=eff_workers) as pool:
        results = list(pool.map(_run_one, tifs))
    for t_polys, res_m in results:
        cell_size_m = res_m
        all_polys.extend(t_polys)
    return all_polys, cell_size_m


def _load_persisted_tile_polygons(
    poly_caches: Sequence[str],
    target_crs: Union[str, pyproj.CRS],
    min_area_m2: float,
) -> Tuple[List[Polygon], float]:
    """Load persisted raw tile polygons created by ``stream_cleanup`` storage mode."""
    target_c = pyproj.CRS.from_user_input(target_crs)
    all_polys: List[Polygon] = []
    res_values: List[float] = []
    tf_cache: Dict[str, Any] = {}

    for cache_path in poly_caches:
        with open(cache_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        meta = payload.get("metadata") or {}
        if "res_m" in meta and meta["res_m"]:
            res_values.append(float(meta["res_m"]))
        src_crs_str = str(meta.get("crs") or target_c.to_string())
        tf_fn = None
        if src_crs_str not in tf_cache:
            src_c = pyproj.CRS.from_user_input(src_crs_str)
            tf_cache[src_crs_str] = (
                None
                if src_c == target_c
                else pyproj.Transformer.from_crs(src_c, target_c, always_xy=True).transform
            )
        tf_fn = tf_cache[src_crs_str]

        for feat in payload.get("features") or []:
            geom_raw = feat.get("geometry")
            if not geom_raw:
                continue
            g = shape(geom_raw)
            if tf_fn is not None:
                g = shp_transform(tf_fn, g)
            if not g.is_valid:
                g = g.buffer(0)
            for pg in _iter_polygons(g):
                if pg.area >= min_area_m2:
                    all_polys.append(pg)
    return all_polys, (min(res_values) if res_values else 10.0)


def _shift_river_config_for_chunk(cfg: RiverConfig, station_offset_km: float) -> RiverConfig:
    """Shift a RiverConfig's regime station brackets by ``station_offset_km`` for chunked runs."""
    if station_offset_km <= 0.0:
        return cfg
    shifted: List[GeomorphicRegimeConfig] = []
    for r in cfg.geomorphic_regimes:
        s0 = max(0.0, float(r.station_start_km) - station_offset_km)
        s1 = float("inf") if math.isinf(r.station_end_km) else (float(r.station_end_km) - station_offset_km)
        if s1 <= 0.0:
            continue
        shifted.append(replace(r, station_start_km=s0, station_end_km=s1))
    if not shifted:
        shifted = [replace(cfg.geomorphic_regimes[-1], station_start_km=0.0, station_end_km=float("inf"))]
    return replace(cfg, geomorphic_regimes=shifted)


def _run_9step_slice(
    cfg_slice: RiverConfig,
    guide_slice: LineString,
    year: int,
    raw_polys: List[Polygon],
    metric_crs: pyproj.CRS,
    work_crs: str,
    scale_ground: float,
    neg_controls: Sequence[Dict[str, Any]],
    excl_union: Optional[Any],
    cell_size_m: float,
    dem_vrt: Optional[str],
    use_dem_barrier: bool,
    barrier_relief_m: float,
    min_area_m2: float,
    start_margin_m: float,
    end_margin_m: float,
    voronoi_step_m: Optional[float],
    snap_search_dist_m: Optional[float],
    relief_mode: str,
    bridge_width_scale: float,
    max_bridge_gap_m: float,
    tighten_dry_bulges: bool,
    excise_tentacles: bool,
    route_neg_controls: bool,
    barrier_cache_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute Steps 1 (dissolve) through 9 on one river corridor slice."""
    pe.set_active_river_config(cfg_slice)

    adaptive_corridor = pe.build_adaptive_corridor_polygon(guide_slice, config=cfg_slice)
    if excl_union is not None:
        adaptive_corridor = adaptive_corridor.difference(excl_union)
    prep_corr = prep(adaptive_corridor)

    raw_in_corr = [p for p in raw_polys if prep_corr.intersects(p)]
    step1_polys = _dissolve_overlapping_polygons(raw_in_corr)
    logger.info("[9-Step %d] Slice Step 1 dissolved %d -> %d polys", year, len(raw_in_corr), len(step1_polys))
    if excl_union is not None:
        cleaned_s1: List[Polygon] = []
        for p in step1_polys:
            if p.intersects(excl_union):
                cleaned_s1.extend([g for g in _iter_polygons(p.difference(excl_union)) if g.area >= min_area_m2])
            else:
                cleaned_s1.append(p)
        step1_polys = cleaned_s1

    g_slice_tree, g_slice_stns = pe._build_guide_station_kdtree(
        guide_slice,
        step_m=min(50.0, max(5.0, guide_slice.length / 200.0)),
    )
    s2_polys: List[Polygon] = []
    for p in step1_polys:
        if not prep_corr.intersects(p):
            continue
        p_clip = p.intersection(adaptive_corridor) if not prep_corr.contains(p) else p
        for part in _iter_polygons(p_clip):
            if part.area < min_area_m2:
                continue
            coords = list(part.exterior.coords)
            step_c = max(1, len(coords) // 40)
            sampled_coords = coords[::step_c]
            if sampled_coords:
                st_vals = pe._query_stations_fast(
                    g_slice_tree,
                    g_slice_stns,
                    np.asarray(sampled_coords, dtype=np.float64)[:, :2],
                )
                span_m = float(np.max(st_vals) - np.min(st_vals))
            else:
                span_m = 0.0
            c_pt = part.centroid
            stn_p = float(
                pe._query_stations_fast(
                    g_slice_tree,
                    g_slice_stns,
                    np.asarray([[c_pt.x, c_pt.y]], dtype=np.float64),
                )[0]
            )
            reg_p = cfg_slice.get_regime_at_station(stn_p * scale_ground)
            lat_lim = max(float(reg_p.corridor_half_width_m), float(reg_p.step2_max_prox_m))
            lat_ok = (guide_slice.distance(part.representative_point()) <= lat_lim) or (guide_slice.distance(part) <= lat_lim)
            if (span_m >= 300.0 or part.area >= 250_000.0) and lat_ok:
                s2_polys.append(part)

    if not s2_polys:
        raise RuntimeError(f"Step 2 produced 0 wetted channel polygons for {cfg_slice.river.id} {year}")

    s3_polys: List[Polygon] = [
        pe.tier3_eradicate_holes(p, guide_line=guide_slice, config=cfg_slice, scale_ground=scale_ground)
        for p in s2_polys
    ]

    mountain_barrier = None
    is_mountain_gorge = False
    regime_name = "Alluvial_Plain"
    local_gorge_fn = None
    if use_dem_barrier and dem_vrt and is_virtual_or_remote_dem(dem_vrt):
        est_width = max(50.0, sum(g.area for g in s2_polys) / max(1.0, guide_slice.length))
        regime_info = detect_valley_confinement(
            guide_slice,
            dem_vrt,
            proj_crs=metric_crs,
            channel_width_m=est_width,
            config=cfg_slice,
        )
        regime_name = str(regime_info.get("regime", "Alluvial_Plain"))
        is_mountain_gorge = bool(regime_info.get("is_mountain_gorge", False))
        local_gorge_fn = build_local_gorge_lookup(regime_info)
        def _dem_hw_m(s_m: float) -> float:
            return min(8000.0, float(cfg_slice.get_regime_at_station(s_m * scale_ground).corridor_half_width_m))

        eff_b_cache = barrier_cache_dir
        if not eff_b_cache and not str(dem_vrt).startswith(("/vsi", "http://", "https://")):
            dem_parent = os.path.dirname(os.path.abspath(str(dem_vrt)))
            if os.path.isdir(dem_parent):
                eff_b_cache = os.path.join(dem_parent, ".dem_barrier_cache")

        raw_barrier = build_topographic_barrier_polygon(
            guide_line=guide_slice,
            dem_path=dem_vrt,
            proj_crs=metric_crs,
            barrier_relief_m=barrier_relief_m,
            relief_mode=relief_mode,
            corridor_half_width_m=_dem_hw_m,
            water_polys=s2_polys,
            barrier_cache_dir=eff_b_cache,
        )
        if raw_barrier is not None and not raw_barrier.is_empty:
            bar_parts = _iter_polygons(raw_barrier)
            bar_tree = STRtree(bar_parts) if bar_parts else None
            s2_bufs: List[Any] = []
            s2_buf_preps: List[Any] = []
            if bar_tree is not None:
                for p in s2_polys:
                    bx0, by0, bx1, by1 = p.bounds
                    if len(bar_tree.query(box(bx0 - 35.0, by0 - 35.0, bx1 + 35.0, by1 + 35.0))) == 0:
                        continue
                    p_s = p.simplify(15.0, preserve_topology=True)
                    p_b = (p_s if not p_s.is_empty else p).buffer(30.0, quad_segs=1)
                    if not p_b.is_empty:
                        s2_bufs.append(p_b)
                        s2_buf_preps.append(prep(p_b))
            s2_buf_tree = STRtree(s2_bufs) if s2_bufs else None
            carved_parts: List[Polygon] = []
            for bp in bar_parts:
                if s2_buf_tree is not None:
                    cand_hits = s2_buf_tree.query(bp)
                    real_clips: List[Any] = []
                    if len(cand_hits) > 0:
                        bminx, bminy, bmaxx, bmaxy = bp.bounds
                        for h in cand_hits:
                            hi = int(h)
                            if s2_buf_preps[hi].intersects(bp):
                                w_clip = shapely.clip_by_rect(s2_bufs[hi], bminx - 1.0, bminy - 1.0, bmaxx + 1.0, bmaxy + 1.0)
                                if not w_clip.is_empty:
                                    real_clips.append(w_clip)
                    if real_clips:
                        local_w = unary_union(real_clips) if len(real_clips) > 1 else real_clips[0]
                        diff_bp = pe._safe_poly_difference(bp, local_w)
                        carved_parts.extend(_iter_polygons(diff_bp))
                        continue
                carved_parts.append(bp)
            if len(carved_parts) > 1:
                mountain_barrier = MultiPolygon(carved_parts)
            elif carved_parts:
                mountain_barrier = carved_parts[0]
            else:
                mountain_barrier = Polygon()
    logger.info(
        "[9-Step %d] Slice DEM barrier ready (parts=%d); entering Step 4 bridging",
        year,
        len(_iter_polygons(mountain_barrier)) if mountain_barrier is not None else 0,
    )

    s2_tree = STRtree(s2_polys)
    clean_s3: List[Polygon] = []
    for g in s3_polys:
        ext_coords = list(g.exterior.coords) if hasattr(g, "exterior") and g.exterior is not None else []
        c_pt = g.centroid
        sample_xy: List[Tuple[float, float]] = [(float(c_pt.x), float(c_pt.y))]
        if ext_coords:
            stride = max(1, len(ext_coords) // 16)
            sample_xy.extend((float(c[0]), float(c[1])) for c in ext_coords[::stride])
        st_arr = pe._query_stations_fast(g_slice_tree, g_slice_stns, np.asarray(sample_xy, dtype=np.float64))
        is_braid = False
        for st_val in st_arr:
            reg = cfg_slice.get_regime_at_station(float(st_val) * scale_ground)
            if (reg.confinement_type == "braided") or (reg.corridor_half_width_m >= 8000.0):
                is_braid = True
                break
        if g.area >= 500_000.0 and not is_braid:
            mouth_step = max(2, len(ext_coords) // 5000)
            g_sl = pe.slice_distributary_mouths(
                g,
                guide_slice,
                primary_water=s2_tree,
                step_val=mouth_step,
                preserve_holes=True,
            )
            clean_s3.extend(_iter_polygons(g_sl))
        else:
            clean_s3.append(g)

    solid_channel, _, _ = pe.bridge_channel_gaps(
        channel_polygons=clean_s3,
        guide_line=guide_slice,
        bridge_width_m=lambda s: float(cfg_slice.get_regime_at_station(s * scale_ground).bridge_width_m) * float(bridge_width_scale),
        welding_buffer_m=max(15.0, 1.5 * cell_size_m),
        max_bridge_gap_m=float(max_bridge_gap_m),
        max_island_area_m2=max(float(r.max_island_area_m2) for r in cfg_slice.geomorphic_regimes),
        max_braid_gap_m=lambda s: float(cfg_slice.get_regime_at_station(s * scale_ground).max_braid_gap_m),
        min_braid_area_m2=30_000.0,
        min_braid_char_width_m=25.0,
        max_braid_dist_from_guide_m=lambda s: float(cfg_slice.get_regime_at_station(s * scale_ground).max_braid_dist_from_guide_m),
        return_records=True,
        mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge,
    )
    if excl_union is not None:
        solid_channel = solid_channel.difference(excl_union)
    if not solid_channel.is_valid:
        solid_channel = solid_channel.buffer(0)
    solid_main = pe.connect_corridor_components(
        solid_channel,
        guide_line=guide_slice,
        bridge_half_width_m=50.0,
        mountain_barrier=mountain_barrier,
        corridor_poly=adaptive_corridor,
    )

    t_s5 = time.perf_counter()
    all_braided = all((r.confinement_type == "braided" or r.corridor_half_width_m >= 8000.0) for r in cfg_slice.geomorphic_regimes)
    clean_poly = pe.close_channel_belt_envelope(
        poly=solid_main,
        guide_line=guide_slice,
        closing_radius_m="adaptive",
        max_corridor_width_m=adaptive_corridor,
        simplify_tol=15.0,
        mountain_barrier=mountain_barrier,
        primary_water=s2_tree,
        config=cfg_slice,
        scale_ground=scale_ground,
        slice_mouths=(not all_braided),
        preserve_large_islands=True,
    )
    if excl_union is not None:
        clean_poly = clean_poly.difference(excl_union)
    if not clean_poly.is_valid:
        clean_poly = clean_poly.buffer(0)
    clean_poly = pe.connect_corridor_components(
        clean_poly,
        guide_line=guide_slice,
        bridge_half_width_m=50.0,
        mountain_barrier=mountain_barrier,
        corridor_poly=adaptive_corridor,
    )
    logger.info("[9-Step %d] Step 5 close_channel_belt_envelope finished in %.1fs", year, time.perf_counter() - t_s5)

    split_poly = Polygon(clean_poly.exterior) if clean_poly.exterior is not None else clean_poly
    if excl_union is not None and split_poly.intersects(excl_union):
        split_poly = _ensure_single_polygon(split_poly.difference(excl_union), guide=guide_slice)

    t_s6 = time.perf_counter()
    max_hw = max(float(r.corridor_half_width_m) for r in cfg_slice.geomorphic_regimes)
    lb_raw, rb_raw, c_raw = pe.derive_banklines_transverse_cross_sections(
        river_poly=split_poly,
        guide_line=guide_slice,
        step_m=voronoi_step_m,
        corridor_width_m=max_hw * 2.0 + 4000.0,
        solidify_envelope=False,
        mountain_barrier=mountain_barrier,
        cell_size_m=cell_size_m,
        config=cfg_slice,
    )
    lb_raw = _ensure_single_linestring(lb_raw)
    rb_raw = _ensure_single_linestring(rb_raw)
    c_raw = _ensure_single_linestring(c_raw)
    logger.info("[9-Step %d] Step 6 medial_axis + split_banks finished in %.1fs", year, time.perf_counter() - t_s6)

    lb_trim = _trim_terminal_cross_channel_cap(
        pe.clip_bankline_to_guide_span(lb_raw, guide_slice, start_margin_m=start_margin_m, end_margin_m=end_margin_m),
        guide_slice,
    )
    rb_trim = _trim_terminal_cross_channel_cap(
        pe.clip_bankline_to_guide_span(rb_raw, guide_slice, start_margin_m=start_margin_m, end_margin_m=end_margin_m),
        guide_slice,
    )
    c_trim = pe.clip_bankline_to_guide_span(c_raw, guide_slice, start_margin_m=start_margin_m, end_margin_m=end_margin_m)

    def _local_mouth_cap_m(s_m: float) -> float:
        hw_loc = float(cfg_slice.get_regime_at_station(s_m * scale_ground).corridor_half_width_m)
        return min(4500.0, max(1500.0, 0.35 * hw_loc))

    t_s7 = time.perf_counter()
    lb_stem, _ = pe.prune_dimensionless_confluence_loops(
        lb_trim, guide_slice, opposite_bank=rb_trim, mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge, regime=regime_name,
        max_mouth_width_m=_local_mouth_cap_m, max_loop_length_m=180_000.0,
        active_water_polys=s2_polys, config=cfg_slice, scale_ground=scale_ground,
        local_gorge_fn=local_gorge_fn,
    )
    rb_stem, _ = pe.prune_dimensionless_confluence_loops(
        rb_trim, guide_slice, opposite_bank=lb_stem, mountain_barrier=mountain_barrier,
        is_mountain_gorge=is_mountain_gorge, regime=regime_name,
        max_mouth_width_m=_local_mouth_cap_m, max_loop_length_m=180_000.0,
        active_water_polys=s2_polys, config=cfg_slice, scale_ground=scale_ground,
        local_gorge_fn=local_gorge_fn,
    )
    logger.info("[9-Step %d] Step 7 prune_dimensionless (LB + RB) finished in %.1fs", year, time.perf_counter() - t_s7)

    water_rho = float(cfg_slice.spatial_filters.water_density_threshold)
    lb_macro, _ = pe.prune_macro_paleochannel_loops(
        lb_stem, guide_slice, opposite_bank=rb_stem, active_water_polys=s2_polys,
        max_departure_m="adaptive", min_water_density=water_rho, clearance_m=150.0, bank_side="left", config=cfg_slice,
    )
    rb_macro, _ = pe.prune_macro_paleochannel_loops(
        rb_stem, guide_slice, opposite_bank=lb_macro, active_water_polys=s2_polys,
        max_departure_m="adaptive", min_water_density=water_rho, clearance_m=150.0, bank_side="right", config=cfg_slice,
    )

    lb_pruned = pe.prune_hairpin_loops(lb_macro, max_neck_width=250.0, min_loop_length=400.0, max_loop_length=5000.0, opposite_bank=rb_macro, guide_line=guide_slice)
    rb_pruned = pe.prune_hairpin_loops(rb_macro, max_neck_width=250.0, min_loop_length=400.0, max_loop_length=5000.0, opposite_bank=lb_pruned, guide_line=guide_slice)
    lb_pruned, _ = pe.enforce_streamline_momentum_bankline(
        lb_pruned, guide_slice, opposite_bank=rb_pruned, max_throat_width_m=800.0, active_water_polys=s2_polys,
    )
    rb_pruned, _ = pe.enforce_streamline_momentum_bankline(
        rb_pruned, guide_slice, opposite_bank=lb_pruned, max_throat_width_m=800.0, active_water_polys=s2_polys,
    )
    lb_pruned = pe.untangle_bankline_self_intersections(lb_pruned)
    rb_pruned = pe.untangle_bankline_self_intersections(rb_pruned)
    lb_pruned, _ = pe.prune_dry_tentacle_spikes(lb_pruned, s2_polys, opposite_bank=rb_pruned)
    rb_pruned, _ = pe.prune_dry_tentacle_spikes(rb_pruned, s2_polys, opposite_bank=lb_pruned)

    if tighten_dry_bulges:
        lb_pruned, _ = pe.tighten_mid_corridor_dry_bulges(
            lb_pruned, guide_slice, s2_polys, opposite_bank=rb_pruned, excl_union=excl_union,
        )
        rb_pruned, _ = pe.tighten_mid_corridor_dry_bulges(
            rb_pruned, guide_slice, s2_polys, opposite_bank=lb_pruned, excl_union=excl_union,
        )

    lb_final = pe.smooth_bankline_two_step(lb_pruned, cell_size=cell_size_m, prune_hairpins=False, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name, opposite_bank=rb_pruned, mountain_barrier=mountain_barrier)
    rb_final = pe.smooth_bankline_two_step(rb_pruned, cell_size=cell_size_m, prune_hairpins=False, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name, opposite_bank=lb_pruned, mountain_barrier=mountain_barrier)
    lb_smooth = lb_final
    rb_smooth = rb_final
    c_final = pe.smooth_bankline_two_step(c_trim, cell_size=cell_size_m, prune_hairpins=False, prune_confluence_loops=False, is_mountain_gorge=is_mountain_gorge, regime=regime_name)

    min_clr = float(cfg_slice.spatial_filters.min_channel_clearance_m)
    lb_final = pe.untangle_bankline_self_intersections(lb_final)
    rb_final = pe.untangle_bankline_self_intersections(rb_final)
    lb_final, rb_final = pe.enforce_non_crossing_banks(lb_final, rb_final, lb_pruned, rb_pruned, guide_line=guide_slice, min_clearance_m=min_clr)

    eff_snap_dist = (
        float(snap_search_dist_m)
        if snap_search_dist_m is not None
        else min(300.0, max(100.0, 0.02 * max_hw))
    )
    snap_water_polys = s2_polys
    pruned_belt = pe.build_bank_corridor_polygon(lb_pruned, rb_pruned, guide_line=guide_slice)
    if not pruned_belt.is_empty:
        belt_core = pruned_belt.buffer(50.0, quad_segs=2)
        prep_core = prep(belt_core)
        snap_env = pruned_belt.buffer(eff_snap_dist, quad_segs=2)
        filtered_snap: List[Polygon] = []
        for wp in s2_polys:
            if prep_core.intersects(wp):
                clipped_wp = pe._safe_poly_intersection(wp, snap_env)
                filtered_snap.extend(_iter_polygons(clipped_wp))
        if filtered_snap:
            snap_water_polys = filtered_snap

    lb_final, _ = pe.snap_bankline_to_outer_wet_boundary(
        lb_final, snap_water_polys, guide_slice, opposite_bank=rb_final, bank_side="left",
        tolerance_m=max(20.0, 2.0 * cell_size_m), max_search_dist_m=eff_snap_dist,
        densify_step_m=max(25.0, 2.5 * cell_size_m), min_opposite_clearance_m=min_clr,
    )
    rb_final, _ = pe.snap_bankline_to_outer_wet_boundary(
        rb_final, snap_water_polys, guide_slice, opposite_bank=lb_final, bank_side="right",
        tolerance_m=max(20.0, 2.0 * cell_size_m), max_search_dist_m=eff_snap_dist,
        densify_step_m=max(25.0, 2.5 * cell_size_m), min_opposite_clearance_m=min_clr,
    )
    if route_neg_controls and neg_controls:
        lb_final = pe.route_outside_neg_controls(lb_final, neg_controls, geom_key="geom_metric")
        rb_final = pe.route_outside_neg_controls(rb_final, neg_controls, geom_key="geom_metric")

    lb_final, rb_final = pe.enforce_non_crossing_banks(lb_final, rb_final, lb_pruned, rb_pruned, guide_line=guide_slice, min_clearance_m=min_clr)

    if excise_tentacles:
        lb_final, n_exc_l = pe.excise_branch_spurs(lb_final, guide_slice, opposite_bank=rb_final, src_crs=work_crs)
        rb_final, n_exc_r = pe.excise_branch_spurs(rb_final, guide_slice, opposite_bank=lb_final, src_crs=work_crs)
        if (n_exc_l > 0 or n_exc_r > 0) and (lb_final.intersects(rb_final) or lb_final.distance(rb_final) < min_clr):
            lb_final, rb_final = pe.enforce_non_crossing_banks(lb_final, rb_final, lb_pruned, rb_pruned, guide_line=guide_slice, min_clearance_m=min_clr)

    if guide_slice.project(Point(lb_final.coords[0])) > guide_slice.project(Point(lb_final.coords[-1])):
        lb_final = LineString(list(lb_final.coords)[::-1])
    if guide_slice.project(Point(rb_final.coords[0])) > guide_slice.project(Point(rb_final.coords[-1])):
        rb_final = LineString(list(rb_final.coords)[::-1])

    step5_poly = clean_poly
    pruned_poly = pe.constrain_polygon_to_pruned_banks(
        step5_poly,
        lb_final,
        rb_final,
        guide_slice,
        config=cfg_slice,
        scale_ground=scale_ground,
        excl_union=excl_union,
        mountain_barrier=mountain_barrier,
        corridor_poly=adaptive_corridor,
    )

    return {
        "polygon": pruned_poly,
        "step5_poly": step5_poly,
        "left_bank": lb_final,
        "right_bank": rb_final,
        "centerline": c_final,
        "step1_polys": step1_polys,
        "s2_polys": s2_polys,
        "step3_polys": clean_s3,
        "step4_poly": solid_main,
        "step4_barrier": mountain_barrier,
        "step07_voronoi_left_bank": lb_raw,
        "step07_voronoi_right_bank": rb_raw,
        "step07_voronoi_centerline": c_raw,
        "step6_left_bank": lb_trim,
        "step6_right_bank": rb_trim,
        "step6_centerline": c_trim,
        "step7_left_bank": lb_pruned,
        "step7_right_bank": rb_pruned,
        "step8_left_bank": lb_final,
        "step8_right_bank": rb_final,
        "step10_centerline": c_final,
    }


def _load_chunk_checkpoint(ckpt_path: str, expected_fp: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Load a persisted chunk result if its fingerprint matches ``expected_fp``."""
    if not os.path.exists(ckpt_path):
        return None
    try:
        with open(ckpt_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if payload.get("fingerprint") != expected_fp:
            return None
        poly_geom = shp_wkb.loads(bytes.fromhex(payload["polygon_wkb"]))
        lb_geom = shp_wkb.loads(bytes.fromhex(payload["left_bank_wkb"]))
        rb_geom = shp_wkb.loads(bytes.fromhex(payload["right_bank_wkb"]))
        cl_geom = shp_wkb.loads(bytes.fromhex(payload["centerline_wkb"]))
        barrier_parts = [shp_wkb.loads(bytes.fromhex(h)) for h in payload.get("step4_barrier_wkb", [])]
        barrier_geom: Optional[Any] = None
        if len(barrier_parts) > 1:
            barrier_geom = MultiPolygon(barrier_parts)
        elif len(barrier_parts) == 1:
            barrier_geom = barrier_parts[0]
        return {
            "polygon": poly_geom,
            "step5_poly": (
                shp_wkb.loads(bytes.fromhex(payload["step5_poly_wkb"]))
                if payload.get("step5_poly_wkb")
                else poly_geom
            ),
            "left_bank": lb_geom,
            "right_bank": rb_geom,
            "centerline": cl_geom,
            "step1_polys": [shp_wkb.loads(bytes.fromhex(h)) for h in payload.get("step1_wkb", [])],
            "s2_polys": [shp_wkb.loads(bytes.fromhex(h)) for h in payload.get("s2_wkb", [])],
            "step3_polys": [shp_wkb.loads(bytes.fromhex(h)) for h in payload.get("step3_wkb", [])],
            "step4_poly": (
                shp_wkb.loads(bytes.fromhex(payload["step4_poly_wkb"]))
                if payload.get("step4_poly_wkb")
                else poly_geom
            ),
            "step4_barrier": barrier_geom,
            "step07_voronoi_left_bank": (
                shp_wkb.loads(bytes.fromhex(payload["step07_voronoi_left_bank_wkb"]))
                if payload.get("step07_voronoi_left_bank_wkb")
                else lb_geom
            ),
            "step07_voronoi_right_bank": (
                shp_wkb.loads(bytes.fromhex(payload["step07_voronoi_right_bank_wkb"]))
                if payload.get("step07_voronoi_right_bank_wkb")
                else rb_geom
            ),
            "step07_voronoi_centerline": (
                shp_wkb.loads(bytes.fromhex(payload["step07_voronoi_centerline_wkb"]))
                if payload.get("step07_voronoi_centerline_wkb")
                else cl_geom
            ),
            "step6_left_bank": (
                shp_wkb.loads(bytes.fromhex(payload["step6_left_bank_wkb"]))
                if payload.get("step6_left_bank_wkb")
                else lb_geom
            ),
            "step6_right_bank": (
                shp_wkb.loads(bytes.fromhex(payload["step6_right_bank_wkb"]))
                if payload.get("step6_right_bank_wkb")
                else rb_geom
            ),
            "step6_centerline": (
                shp_wkb.loads(bytes.fromhex(payload["step6_centerline_wkb"]))
                if payload.get("step6_centerline_wkb")
                else cl_geom
            ),
            "step7_left_bank": (
                shp_wkb.loads(bytes.fromhex(payload["step7_left_bank_wkb"]))
                if payload.get("step7_left_bank_wkb")
                else lb_geom
            ),
            "step7_right_bank": (
                shp_wkb.loads(bytes.fromhex(payload["step7_right_bank_wkb"]))
                if payload.get("step7_right_bank_wkb")
                else rb_geom
            ),
            "step8_left_bank": (
                shp_wkb.loads(bytes.fromhex(payload["step8_left_bank_wkb"]))
                if payload.get("step8_left_bank_wkb")
                else lb_geom
            ),
            "step8_right_bank": (
                shp_wkb.loads(bytes.fromhex(payload["step8_right_bank_wkb"]))
                if payload.get("step8_right_bank_wkb")
                else rb_geom
            ),
        }
    except Exception:
        return None


def _save_chunk_checkpoint(ckpt_path: str, fingerprint: Dict[str, Any], c_res: Dict[str, Any]) -> None:
    """Atomically persist a completed chunk's geometries as WKB hex JSON."""
    os.makedirs(os.path.dirname(ckpt_path), exist_ok=True)
    payload = {
        "fingerprint": fingerprint,
        "polygon_wkb": c_res["polygon"].wkb_hex,
        "step5_poly_wkb": (c_res.get("step5_poly") or c_res["polygon"]).wkb_hex,
        "left_bank_wkb": c_res["left_bank"].wkb_hex,
        "right_bank_wkb": c_res["right_bank"].wkb_hex,
        "centerline_wkb": c_res["centerline"].wkb_hex,
        "step1_wkb": [p.wkb_hex for p in c_res.get("step1_polys", ())],
        "s2_wkb": [p.wkb_hex for p in c_res.get("s2_polys", ())],
        "step3_wkb": [p.wkb_hex for p in c_res.get("step3_polys", ())],
        "step4_poly_wkb": (c_res.get("step4_poly") or c_res["polygon"]).wkb_hex,
        "step4_barrier_wkb": [p.wkb_hex for p in _iter_polygons(c_res.get("step4_barrier"))],
        "step07_voronoi_left_bank_wkb": (c_res.get("step07_voronoi_left_bank") or c_res.get("step6_left_bank") or c_res["left_bank"]).wkb_hex,
        "step07_voronoi_right_bank_wkb": (c_res.get("step07_voronoi_right_bank") or c_res.get("step6_right_bank") or c_res["right_bank"]).wkb_hex,
        "step07_voronoi_centerline_wkb": (c_res.get("step07_voronoi_centerline") or c_res.get("step6_centerline") or c_res["centerline"]).wkb_hex,
        "step6_left_bank_wkb": (c_res.get("step6_left_bank") or c_res["left_bank"]).wkb_hex,
        "step6_right_bank_wkb": (c_res.get("step6_right_bank") or c_res["right_bank"]).wkb_hex,
        "step6_centerline_wkb": (c_res.get("step6_centerline") or c_res["centerline"]).wkb_hex,
        "step7_left_bank_wkb": (c_res.get("step7_left_bank") or c_res["left_bank"]).wkb_hex,
        "step7_right_bank_wkb": (c_res.get("step7_right_bank") or c_res["right_bank"]).wkb_hex,
        "step8_left_bank_wkb": (c_res.get("step8_left_bank") or c_res["left_bank"]).wkb_hex,
        "step8_right_bank_wkb": (c_res.get("step8_right_bank") or c_res["right_bank"]).wkb_hex,
    }
    tmp_path = f"{ckpt_path}.tmp.{os.getpid()}.{threading.get_ident()}"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp_path, ckpt_path)


def _run_9step_chunk_worker(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Subprocess entrypoint executing one station chunk in an isolated GEOS context."""
    t_w0 = time.perf_counter()
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
            stream=sys.stdout,
        )
    apply_worker_thread_limits(int(payload.get("inner_threads", 1)))

    metric_crs = pyproj.CRS.from_user_input(payload["work_crs"])
    guide_slice = shp_wkb.loads(payload["guide_wkb"])
    raw_polys = [shp_wkb.loads(b) for b in payload["raw_wkbs"]]
    excl_union = shp_wkb.loads(payload["excl_wkb"]) if payload.get("excl_wkb") else None
    neg_controls = [
        {
            "name": name,
            "geom_wgs84": shp_wkb.loads(w_wgs),
            "geom_3857": shp_wkb.loads(w_3857),
            "geom_metric": shp_wkb.loads(w_m),
        }
        for (name, w_wgs, w_3857, w_m) in payload.get("neg_controls_ser", ())
    ]

    res_c = _run_9step_slice(
        cfg_slice=payload["cfg_slice"],
        guide_slice=guide_slice,
        year=int(payload["year"]),
        raw_polys=raw_polys,
        metric_crs=metric_crs,
        work_crs=str(payload["work_crs"]),
        scale_ground=float(payload["scale_ground"]),
        neg_controls=neg_controls,
        excl_union=excl_union,
        cell_size_m=float(payload["cell_size_m"]),
        dem_vrt=payload["dem_vrt"],
        use_dem_barrier=bool(payload["use_dem_barrier"]),
        barrier_relief_m=float(payload["barrier_relief_m"]),
        min_area_m2=float(payload["min_area_m2"]),
        start_margin_m=float(payload["start_margin_m"]),
        end_margin_m=float(payload["end_margin_m"]),
        voronoi_step_m=payload["voronoi_step_m"],
        snap_search_dist_m=payload["snap_search_dist_m"],
        relief_mode=str(payload["relief_mode"]),
        bridge_width_scale=float(payload["bridge_width_scale"]),
        max_bridge_gap_m=float(payload["max_bridge_gap_m"]),
        tighten_dry_bulges=bool(payload["tighten_dry_bulges"]),
        excise_tentacles=bool(payload["excise_tentacles"]),
        route_neg_controls=bool(payload["route_neg_controls"]),
        barrier_cache_dir=payload.get("barrier_cache_dir"),
    )
    ck_p = payload.get("ckpt_path")
    if ck_p:
        _save_chunk_checkpoint(str(ck_p), payload["ckpt_fp"], res_c)

    return {
        "chunk_idx": int(payload["chunk_idx"]),
        "elapsed_s": round(time.perf_counter() - t_w0, 2),
        "ckpt_path": ck_p,
        "polygon_wkb": res_c["polygon"].wkb,
        "step5_poly_wkb": (res_c.get("step5_poly") or res_c["polygon"]).wkb,
        "left_bank_wkb": res_c["left_bank"].wkb,
        "right_bank_wkb": res_c["right_bank"].wkb,
        "centerline_wkb": res_c["centerline"].wkb,
        "step1_wkbs": [p.wkb for p in res_c.get("step1_polys", ())],
        "s2_wkbs": [p.wkb for p in res_c.get("s2_polys", ())],
        "step3_wkbs": [p.wkb for p in res_c.get("step3_polys", ())],
        "step4_poly_wkb": (res_c.get("step4_poly") or res_c["polygon"]).wkb,
        "step4_barrier_wkbs": [p.wkb for p in _iter_polygons(res_c.get("step4_barrier"))],
        "step07_voronoi_left_bank_wkb": (res_c.get("step07_voronoi_left_bank") or res_c.get("step6_left_bank") or res_c["left_bank"]).wkb,
        "step07_voronoi_right_bank_wkb": (res_c.get("step07_voronoi_right_bank") or res_c.get("step6_right_bank") or res_c["right_bank"]).wkb,
        "step07_voronoi_centerline_wkb": (res_c.get("step07_voronoi_centerline") or res_c.get("step6_centerline") or res_c["centerline"]).wkb,
        "step6_left_bank_wkb": (res_c.get("step6_left_bank") or res_c["left_bank"]).wkb,
        "step6_right_bank_wkb": (res_c.get("step6_right_bank") or res_c["right_bank"]).wkb,
        "step6_centerline_wkb": (res_c.get("step6_centerline") or res_c["centerline"]).wkb,
        "step7_left_bank_wkb": (res_c.get("step7_left_bank") or res_c["left_bank"]).wkb,
        "step7_right_bank_wkb": (res_c.get("step7_right_bank") or res_c["right_bank"]).wkb,
        "step8_left_bank_wkb": (res_c.get("step8_left_bank") or res_c["left_bank"]).wkb,
        "step8_right_bank_wkb": (res_c.get("step8_right_bank") or res_c["right_bank"]).wkb,
    }


def _normalize_auto_calibrate_mode(val: Union[bool, str, None]) -> str:
    if isinstance(val, bool):
        return "always" if val else "off"
    raw = str(val or "auto").strip().lower()
    if raw in ("auto",):
        return "auto"
    if raw in ("always", "true", "yes", "1", "on"):
        return "always"
    if raw in ("off", "false", "no", "0", "none"):
        return "off"
    raise ValueError(f"Unsupported auto_calibrate_regimes mode: {val!r} (expected 'auto', 'always', or 'off')")


def run_9step_corridor_pure_python(
    cfg: RiverConfig,
    guide_3857: LineString,
    year: int,
    source_tag: str,
    tiles_dir: str,
    out_path: str,
    dem_path: Optional[str] = None,
    use_dem_barrier: bool = False,
    barrier_relief_m: float = 30.0,
    min_area_m2: float = 15_000.0,
    kernel_radius: Optional[int] = None,
    write_intermediate_layers: bool = True,
    *,
    guide_wgs84: Optional[LineString] = None,
    metric_crs_mode: str = "dynamic_utm",
    trim_km: float = 1.0,
    voronoi_step_m: Optional[float] = None,
    snap_search_dist_m: Optional[float] = None,
    relief_mode: str = "hand",
    bridge_width_scale: float = 0.25,
    max_bridge_gap_m: float = 35_000.0,
    tighten_dry_bulges: bool = True,
    excise_tentacles: bool = True,
    route_neg_controls: bool = True,
    corridor_chunk_km: Optional[float] = 1000.0,
    corridor_overlap_km: float = 40.0,
    max_workers: Optional[int] = None,
    target_resolution_m: Union[float, str] = 10.0,
    min_scenes_early_stop: int = 2,
    auto_calibrate_regimes: Union[bool, str] = "auto",
    max_chunk_workers: Optional[int] = None,
    barrier_cache_dir: Optional[str] = None,
    defer_intermediate_write: bool = False,
) -> Dict[str, Any]:
    """
    Executes the full 9-Step Polygon-First Whole-Corridor Engine in pure Python
    using true metric corridor CRS (``metric_crs_mode="dynamic_utm"`` by default),
    parallel tile vectorization, and automatic overlapping station-chunked execution
    when ``guide_work.length > corridor_chunk_km * 1000`` (mega-corridors >= 1,000 km).
    """
    t0 = time.perf_counter()
    pe.set_active_river_config(cfg)

    guide_wgs = guide_wgs84 if (guide_wgs84 is not None and not guide_wgs84.is_empty) else shp_transform(TF_3857_TO_4326, guide_3857)
    metric_spec = resolve_corridor_metric_crs(guide_wgs, metric_crs_mode=metric_crs_mode)
    work_crs = metric_spec.crs_str
    tf_wgs_to_work = pyproj.Transformer.from_crs("EPSG:4326", metric_spec.crs, always_xy=True).transform
    guide_work = _ensure_single_linestring(shp_transform(tf_wgs_to_work, guide_wgs))

    total_work_km = max(0.001, guide_work.length / 1000.0)
    scale_ground = float(cfg.datum.reference_ground_length_km) / total_work_km

    neg_controls, excl_union = _load_neg_controls(cfg, tf_wgs_to_work)

    tifs = sorted(
        p for p in glob.glob(os.path.join(tiles_dir, "*.tif"))
        if any(p.lower().endswith(s) for s in ("_s2_masks.tif", "_ls_masks.tif", "_nogee_masks.tif", "_masks.tif"))
    )
    poly_caches = sorted(glob.glob(os.path.join(tiles_dir, "*_nogee_polys.geojson")))
    if not tifs and not poly_caches:
        tifs = sorted(glob.glob(os.path.join(tiles_dir, "*.tif")))
    if not tifs and not poly_caches:
        raise FileNotFoundError(f"No GeoTIFF tiles or persisted polygon caches found in {tiles_dir}")

    all_raw_polys: List[Polygon] = []
    cell_size_m = 10.0
    if tifs:
        logger.info("[9-Step %d] Vectorizing %d raster tile(s) -> %s...", year, len(tifs), work_crs)
        tif_polys, cell_size_m = _vectorize_tiles_parallel(
            tifs,
            neg_controls=neg_controls,
            target_crs=metric_spec.crs,
            kernel_radius=kernel_radius,
            min_area_m2=min_area_m2,
            max_workers=max_workers,
        )
        all_raw_polys.extend(tif_polys)
        logger.info("[9-Step %d] Vectorized %d water polygon(s) from %d raster(s).", year, len(tif_polys), len(tifs))
    if poly_caches:
        logger.info("[9-Step %d] Loading %d cached stream_cleanup polygon file(s)...", year, len(poly_caches))
        cache_polys, cache_res = _load_persisted_tile_polygons(
            poly_caches,
            target_crs=metric_spec.crs,
            min_area_m2=min_area_m2,
        )
        if not tifs:
            cell_size_m = cache_res
        all_raw_polys.extend(cache_polys)
        logger.info("[9-Step %d] Loaded %d cached water polygon(s).", year, len(cache_polys))

    raw_dem = (
        dem_path
        if (dem_path is not None and str(dem_path).strip())
        else (
            cfg.datum.dem_mosaic_vrt
            if (cfg.datum.dem_mosaic_vrt and str(cfg.datum.dem_mosaic_vrt).strip())
            else None
        )
    )
    if raw_dem is None:
        dem_vrt = None
    elif str(raw_dem).strip().lower() == "auto_vsicurl":
        dem_vrt = (
            build_copernicus_vsicurl_vrt(
                guide_line_wgs84=guide_wgs,
                out_vrt_path=os.path.join(tiles_dir, "copernicus_dem_vsicurl.vrt"),
            )
            if use_dem_barrier
            else "auto_vsicurl"
        )
    elif dem_path is not None or str(raw_dem).strip().lower().startswith(("/vsimem/", "/vsicurl/", "http://", "https://")):
        dem_vrt = str(raw_dem).strip()
    else:
        dem_vrt = cfg.resolve_path(str(raw_dem).strip())

    auto_cal_mode = _normalize_auto_calibrate_mode(auto_calibrate_regimes)
    auto_cal_summary: Optional[Dict[str, Any]] = None
    should_auto_cal = (
        (auto_cal_mode == "always")
        or (auto_cal_mode == "auto" and cfg.river.id == "custom_river" and len(cfg.geomorphic_regimes) == 1)
    )
    if should_auto_cal and all_raw_polys:
        cfg, auto_cal_summary = auto_calibrate_geomorphic_regimes(
            guide_work,
            all_raw_polys,
            dem_path=(dem_vrt if use_dem_barrier else None),
            metric_crs=metric_spec.crs,
            scale_ground=scale_ground,
            base_cfg=cfg,
        )
        pe.set_active_river_config(cfg)
        if auto_cal_summary.get("calibrated"):
            logger.info(
                "[9-Step %d] Auto-calibrated %d geomorphic reach(es) from corridor data: %s",
                year,
                len(auto_cal_summary.get("regimes") or []),
                ", ".join(
                    f"{r['name']}@{r['start_km']:.0f}-{r['end_km'] if r['end_km'] is not None else 'end'}km(hw={r['corridor_half_width_m']:.0f}m,gorge={r['is_mountain_gorge']})"
                    for r in (auto_cal_summary.get("regimes") or [])
                ),
            )

    eff_end_margin = min(max(100.0, float(trim_km) * 1000.0), max(100.0, 0.25 * guide_work.length))
    eff_start_margin = min(500.0, 0.5 * eff_end_margin, max(50.0, 0.1 * guide_work.length))

    use_chunking = (
        corridor_chunk_km is not None
        and float(corridor_chunk_km) > 0.0
        and guide_work.length > float(corridor_chunk_km) * 1000.0
    )
    logger.info(
        "[9-Step %d] Corridor %.1f km (%s) | mode=%s | raw water polygons=%d",
        year,
        total_work_km,
        work_crs,
        "station-chunked" if use_chunking else "whole-corridor",
        len(all_raw_polys),
    )

    if use_chunking:
        chunk_m = float(corridor_chunk_km) * 1000.0
        overlap_m = float(corridor_overlap_km) * 1000.0
        intervals, seams = pe.plan_station_chunks(guide_work.length, chunk_m=chunk_m, overlap_m=overlap_m)
        raw_tree = STRtree(all_raw_polys) if all_raw_polys else None
        max_hw_global = max(float(r.corridor_half_width_m) for r in cfg.geomorphic_regimes)
        min_clr = float(cfg.spatial_filters.min_channel_clearance_m)

        chunk_outputs: List[Optional[Dict[str, Any]]] = [None] * len(intervals)
        chunks_dir = os.path.join(tiles_dir, "chunks") if (tiles_dir and len(intervals) > 1) else None
        pending_chunks: List[Tuple[int, LineString, RiverConfig, List[Polygon], Optional[str], Dict[str, Any], float, float]] = []

        for idx, (s0, s1) in enumerate(intervals):
            guide_chunk = _ensure_single_linestring(substring(guide_work, s0, s1))
            cfg_chunk = _shift_river_config_for_chunk(cfg, (s0 * scale_ground) / 1000.0)
            if raw_tree is not None:
                chunk_buf = guide_chunk.buffer(max_hw_global + 8000.0)
                chunk_raw = [all_raw_polys[int(k)] for k in raw_tree.query(chunk_buf)]
            else:
                chunk_raw = []

            ckpt_path = os.path.join(chunks_dir, f"chunk_{idx:02d}.json") if chunks_dir else None
            ckpt_fp = {
                "engine_version": "v4_auto_pruner",
                "river_id": cfg.river.id,
                "year": int(year),
                "start_km": round(float(s0) / 1000.0, 3),
                "end_km": round(float(s1) / 1000.0, 3),
                "use_dem_barrier": bool(use_dem_barrier),
                "barrier_relief_m": float(barrier_relief_m),
                "relief_mode": str(relief_mode),
                "n_chunk_tiles": len(chunk_raw),
                "regimes_sig": [[r.name, float(r.station_start_km), float(r.corridor_half_width_m)] for r in cfg_chunk.geomorphic_regimes],
            }
            c_res = _load_chunk_checkpoint(ckpt_path, ckpt_fp) if ckpt_path else None
            if c_res is not None:
                pe.log_msg(f"[chunk {idx + 1}/{len(intervals)}] Loaded checkpoint: {ckpt_path}")
                chunk_outputs[idx] = c_res
            else:
                c_start_trim = eff_start_margin if idx == 0 else min(500.0, 0.1 * guide_chunk.length)
                c_end_trim = eff_end_margin if idx == (len(intervals) - 1) else min(500.0, 0.1 * guide_chunk.length)
                pending_chunks.append((idx, guide_chunk, cfg_chunk, chunk_raw, ckpt_path, ckpt_fp, c_start_trim, c_end_trim))

        def _exec_chunk(spec: Tuple[int, LineString, RiverConfig, List[Polygon], Optional[str], Dict[str, Any], float, float]) -> Tuple[int, Dict[str, Any]]:
            c_idx, g_ch, c_ch, r_ch, ck_p, ck_fp, s_trim, e_trim = spec
            res_c = _run_9step_slice(
                cfg_slice=c_ch,
                guide_slice=g_ch,
                year=year,
                raw_polys=r_ch,
                metric_crs=metric_spec.crs,
                work_crs=work_crs,
                scale_ground=scale_ground,
                neg_controls=neg_controls,
                excl_union=excl_union,
                cell_size_m=cell_size_m,
                dem_vrt=dem_vrt,
                use_dem_barrier=use_dem_barrier,
                barrier_relief_m=barrier_relief_m,
                min_area_m2=min_area_m2,
                start_margin_m=s_trim,
                end_margin_m=e_trim,
                voronoi_step_m=voronoi_step_m,
                snap_search_dist_m=snap_search_dist_m,
                relief_mode=relief_mode,
                bridge_width_scale=bridge_width_scale,
                max_bridge_gap_m=max_bridge_gap_m,
                tighten_dry_bulges=tighten_dry_bulges,
                excise_tentacles=excise_tentacles,
                route_neg_controls=route_neg_controls,
                barrier_cache_dir=barrier_cache_dir,
            )
            if ck_p:
                _save_chunk_checkpoint(ck_p, ck_fp, res_c)
                pe.log_msg(f"[chunk {c_idx + 1}/{len(intervals)}] Saved checkpoint: {ck_p}")
            return c_idx, res_c

        chunk_plan = compute_worker_plan(
            n_years=1,
            n_chunks=max(1, len(pending_chunks)),
            target_resolution_m=target_resolution_m,
            work_dir=(tiles_dir or os.path.dirname(out_path)),
            requested_chunk_workers=max_chunk_workers,
        )
        eff_chunk_workers = (
            min(len(pending_chunks), max(1, int(chunk_plan.chunk_workers)))
            if len(pending_chunks) > 1
            else 1
        )
        if eff_chunk_workers > 1 and len(pending_chunks) > 1:
            logger.info(
                "[9-Step %d] Launching %d chunk(s) across %d parallel subprocesses (inner_threads=%d, avail_ram=%.1fGB)...",
                year,
                len(pending_chunks),
                eff_chunk_workers,
                chunk_plan.inner_threads,
                chunk_plan.hw.available_ram_gb,
            )
            neg_controls_ser = [
                (
                    str(nc.get("name", "")),
                    nc["geom_wgs84"].wkb,
                    nc["geom_3857"].wkb,
                    nc["geom_metric"].wkb,
                )
                for nc in neg_controls
            ]
            excl_wkb = excl_union.wkb if excl_union is not None else None
            payloads = [
                {
                    "chunk_idx": c_idx,
                    "cfg_slice": c_ch,
                    "guide_wkb": g_ch.wkb,
                    "year": int(year),
                    "raw_wkbs": [p.wkb for p in r_ch],
                    "work_crs": str(work_crs),
                    "scale_ground": float(scale_ground),
                    "neg_controls_ser": neg_controls_ser,
                    "excl_wkb": excl_wkb,
                    "cell_size_m": float(cell_size_m),
                    "dem_vrt": dem_vrt,
                    "use_dem_barrier": bool(use_dem_barrier),
                    "barrier_relief_m": float(barrier_relief_m),
                    "min_area_m2": float(min_area_m2),
                    "start_margin_m": float(s_trim),
                    "end_margin_m": float(e_trim),
                    "voronoi_step_m": voronoi_step_m,
                    "snap_search_dist_m": snap_search_dist_m,
                    "relief_mode": str(relief_mode),
                    "bridge_width_scale": float(bridge_width_scale),
                    "max_bridge_gap_m": float(max_bridge_gap_m),
                    "tighten_dry_bulges": bool(tighten_dry_bulges),
                    "excise_tentacles": bool(excise_tentacles),
                    "route_neg_controls": bool(route_neg_controls),
                    "barrier_cache_dir": barrier_cache_dir,
                    "ckpt_path": ck_p,
                    "ckpt_fp": ck_fp,
                    "inner_threads": int(chunk_plan.inner_threads),
                }
                for (c_idx, g_ch, c_ch, r_ch, ck_p, ck_fp, s_trim, e_trim) in pending_chunks
            ]
            try:
                with make_process_pool(eff_chunk_workers) as pool:
                    fut_map = {pool.submit(_run_9step_chunk_worker, pl): pl["chunk_idx"] for pl in payloads}
                    for fut in as_completed(fut_map):
                        out_w = fut.result()
                        ci = int(out_w["chunk_idx"])
                        bar_parts_w = [shp_wkb.loads(b) for b in out_w.get("step4_barrier_wkbs", ())]
                        bar_geom_w: Optional[Any] = None
                        if len(bar_parts_w) > 1:
                            bar_geom_w = MultiPolygon(bar_parts_w)
                        elif len(bar_parts_w) == 1:
                            bar_geom_w = bar_parts_w[0]
                        poly_w = shp_wkb.loads(out_w["polygon_wkb"])
                        lb_w = shp_wkb.loads(out_w["left_bank_wkb"])
                        rb_w = shp_wkb.loads(out_w["right_bank_wkb"])
                        cl_w = shp_wkb.loads(out_w["centerline_wkb"])
                        chunk_outputs[ci] = {
                            "polygon": poly_w,
                            "step5_poly": shp_wkb.loads(out_w["step5_poly_wkb"]),
                            "left_bank": lb_w,
                            "right_bank": rb_w,
                            "centerline": cl_w,
                            "step1_polys": [shp_wkb.loads(b) for b in out_w.get("step1_wkbs", ())],
                            "s2_polys": [shp_wkb.loads(b) for b in out_w.get("s2_wkbs", ())],
                            "step3_polys": [shp_wkb.loads(b) for b in out_w.get("step3_wkbs", ())],
                            "step4_poly": (
                                shp_wkb.loads(out_w["step4_poly_wkb"])
                                if out_w.get("step4_poly_wkb")
                                else poly_w
                            ),
                            "step4_barrier": bar_geom_w,
                            "step07_voronoi_left_bank": (
                                shp_wkb.loads(out_w["step07_voronoi_left_bank_wkb"])
                                if out_w.get("step07_voronoi_left_bank_wkb")
                                else lb_w
                            ),
                            "step07_voronoi_right_bank": (
                                shp_wkb.loads(out_w["step07_voronoi_right_bank_wkb"])
                                if out_w.get("step07_voronoi_right_bank_wkb")
                                else rb_w
                            ),
                            "step07_voronoi_centerline": (
                                shp_wkb.loads(out_w["step07_voronoi_centerline_wkb"])
                                if out_w.get("step07_voronoi_centerline_wkb")
                                else cl_w
                            ),
                            "step6_left_bank": (
                                shp_wkb.loads(out_w["step6_left_bank_wkb"])
                                if out_w.get("step6_left_bank_wkb")
                                else lb_w
                            ),
                            "step6_right_bank": (
                                shp_wkb.loads(out_w["step6_right_bank_wkb"])
                                if out_w.get("step6_right_bank_wkb")
                                else rb_w
                            ),
                            "step6_centerline": (
                                shp_wkb.loads(out_w["step6_centerline_wkb"])
                                if out_w.get("step6_centerline_wkb")
                                else cl_w
                            ),
                            "step7_left_bank": (
                                shp_wkb.loads(out_w["step7_left_bank_wkb"])
                                if out_w.get("step7_left_bank_wkb")
                                else lb_w
                            ),
                            "step7_right_bank": (
                                shp_wkb.loads(out_w["step7_right_bank_wkb"])
                                if out_w.get("step7_right_bank_wkb")
                                else rb_w
                            ),
                            "step8_left_bank": (
                                shp_wkb.loads(out_w["step8_left_bank_wkb"])
                                if out_w.get("step8_left_bank_wkb")
                                else lb_w
                            ),
                            "step8_right_bank": (
                                shp_wkb.loads(out_w["step8_right_bank_wkb"])
                                if out_w.get("step8_right_bank_wkb")
                                else rb_w
                            ),
                        }
                        pe.log_msg(
                            f"[chunk {ci + 1}/{len(intervals)}] Completed in {out_w['elapsed_s']:.1f}s"
                            + (f" -> {out_w['ckpt_path']}" if out_w.get("ckpt_path") else "")
                        )
            except (OSError, PermissionError) as pool_exc:
                logger.warning(
                    "[9-Step %d] ProcessPoolExecutor unavailable (%s); falling back to sequential chunks.",
                    year,
                    pool_exc,
                )
                for spec in pending_chunks:
                    if chunk_outputs[spec[0]] is None:
                        c_idx, res_c = _exec_chunk(spec)
                        chunk_outputs[c_idx] = res_c
        else:
            for spec in pending_chunks:
                c_idx, res_c = _exec_chunk(spec)
                chunk_outputs[c_idx] = res_c

        resolved_chunks = [c for c in chunk_outputs if c is not None]
        step1_polys = _dedupe_chunk_polygons_by_seams([c.get("step1_polys", ()) for c in resolved_chunks], guide_work, seams)
        s2_polys = _dedupe_chunk_polygons_by_seams([c.get("s2_polys", ()) for c in resolved_chunks], guide_work, seams)
        step3_polys = _dedupe_chunk_polygons_by_seams([c.get("step3_polys", ()) for c in resolved_chunks], guide_work, seams)
        step4_barrier_parts = _dedupe_chunk_polygons_by_seams(
            [_iter_polygons(c.get("step4_barrier")) for c in resolved_chunks], guide_work, seams
        )

        pe.set_active_river_config(cfg)
        spliced = pe.splice_corridor_chunks(
            resolved_chunks,
            guide_line=guide_work,
            seams=seams,
            min_clearance_m=min_clr,
            corridor_half_width_m=max_hw_global,
            src_crs=work_crs,
        )
        lb_final = spliced["left_bank"]
        rb_final = spliced["right_bank"]
        c_final = spliced["centerline"]
        clean_poly = pe.constrain_polygon_to_pruned_banks(
            spliced["polygon"],
            lb_final,
            rb_final,
            guide_work,
            config=cfg,
            scale_ground=scale_ground,
            excl_union=excl_union,
        )
        step4_poly = pe._splice_chunk_polygons(
            [c.get("step4_poly", c["polygon"]) for c in resolved_chunks],
            guide_line=guide_work,
            seams=seams,
            corridor_half_width_m=max_hw_global,
        )
        step5_unpruned_poly = pe._splice_chunk_polygons(
            [c.get("step5_poly", c["polygon"]) for c in resolved_chunks],
            guide_line=guide_work,
            seams=seams,
            corridor_half_width_m=max_hw_global,
        )
        step6_lb = pe._splice_chunk_linestrings(
            [c.get("step6_left_bank") or c["left_bank"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step6_rb = pe._splice_chunk_linestrings(
            [c.get("step6_right_bank") or c["right_bank"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step6_cl = pe._splice_chunk_linestrings(
            [c.get("step6_centerline") or c["centerline"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step07_vor_lb = pe._splice_chunk_linestrings(
            [c.get("step07_voronoi_left_bank") or c.get("step6_left_bank") or c["left_bank"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step07_vor_rb = pe._splice_chunk_linestrings(
            [c.get("step07_voronoi_right_bank") or c.get("step6_right_bank") or c["right_bank"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step07_vor_cl = pe._splice_chunk_linestrings(
            [c.get("step07_voronoi_centerline") or c.get("step6_centerline") or c["centerline"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step7_lb = pe._splice_chunk_linestrings(
            [c.get("step7_left_bank") or c["left_bank"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step7_rb = pe._splice_chunk_linestrings(
            [c.get("step7_right_bank") or c["right_bank"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step8_lb = pe._splice_chunk_linestrings(
            [c.get("step8_left_bank") or c["left_bank"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step8_rb = pe._splice_chunk_linestrings(
            [c.get("step8_right_bank") or c["right_bank"] for c in resolved_chunks], guide_line=guide_work, seams=seams
        )
        step10_cl = c_final
        n_chunks = len(intervals)
    else:
        single = _run_9step_slice(
            cfg_slice=cfg,
            guide_slice=guide_work,
            year=year,
            raw_polys=all_raw_polys,
            metric_crs=metric_spec.crs,
            work_crs=work_crs,
            scale_ground=scale_ground,
            neg_controls=neg_controls,
            excl_union=excl_union,
            cell_size_m=cell_size_m,
            dem_vrt=dem_vrt,
            use_dem_barrier=use_dem_barrier,
            barrier_relief_m=barrier_relief_m,
            min_area_m2=min_area_m2,
            start_margin_m=eff_start_margin,
            end_margin_m=eff_end_margin,
            voronoi_step_m=voronoi_step_m,
            snap_search_dist_m=snap_search_dist_m,
            relief_mode=relief_mode,
            bridge_width_scale=bridge_width_scale,
            max_bridge_gap_m=max_bridge_gap_m,
            tighten_dry_bulges=tighten_dry_bulges,
            excise_tentacles=excise_tentacles,
            route_neg_controls=route_neg_controls,
            barrier_cache_dir=barrier_cache_dir,
        )
        clean_poly = single["polygon"]
        step4_poly = single.get("step4_poly", clean_poly)
        step4_barrier_parts = _iter_polygons(single.get("step4_barrier"))
        step5_unpruned_poly = single.get("step5_poly", clean_poly)
        lb_final = single["left_bank"]
        rb_final = single["right_bank"]
        c_final = single["centerline"]
        step1_polys = single["step1_polys"]
        s2_polys = single["s2_polys"]
        step3_polys = single.get("step3_polys", ())
        step07_vor_lb = single.get("step07_voronoi_left_bank") or single.get("step6_left_bank") or lb_final
        step07_vor_rb = single.get("step07_voronoi_right_bank") or single.get("step6_right_bank") or rb_final
        step07_vor_cl = single.get("step07_voronoi_centerline") or single.get("step6_centerline") or c_final
        step6_lb = single.get("step6_left_bank") or lb_final
        step6_rb = single.get("step6_right_bank") or rb_final
        step6_cl = single.get("step6_centerline") or c_final
        step7_lb = single.get("step7_left_bank") or lb_final
        step7_rb = single.get("step7_right_bank") or rb_final
        step8_lb = single.get("step8_left_bank") or lb_final
        step8_rb = single.get("step8_right_bank") or rb_final
        step10_cl = single.get("step10_centerline") or c_final
        n_chunks = 1

    intermediate_layers: Dict[str, Tuple[List[Any], List[Dict[str, Any]]]] = {}
    if write_intermediate_layers:
        is_true_metric_crs = bool(metric_spec.crs.is_projected and (metric_spec.crs.to_epsg() != 3857))
        _fast_area_km2 = (
            (lambda pg: round(float(pg.area) / 1e6, 4))
            if is_true_metric_crs
            else (lambda pg: round(compute_polygon_utm_area_m2(pg, from_crs=work_crs) / 1e6, 4))
        )
        _fast_len_km = (
            (lambda ln: round(float(ln.length) / 1000.0, 4))
            if is_true_metric_crs
            else (lambda ln: round(DynamicUTMTransformer(work_crs).compute_polyline_utm_length_m(list(ln.coords)) / 1000.0, 4))
        )

        def _reg_poly_layer(lname: str, geoms: Sequence[Any], stage_tag: Optional[str] = None) -> None:
            valid = [p for p in geoms if p is not None and not p.is_empty]
            if valid:
                recs = []
                for p in valid:
                    r: Dict[str, Any] = {"Source": source_tag, "Year": int(year), "Area_km2": _fast_area_km2(p)}
                    if stage_tag is not None:
                        r["Stage"] = stage_tag
                    recs.append(r)
                intermediate_layers[lname] = (valid, recs)

        def _reg_multi_poly_layer(lname: str, parts: Sequence[Tuple[Sequence[Any], str]]) -> None:
            g_all: List[Any] = []
            r_all: List[Dict[str, Any]] = []
            for geoms, stage_tag in parts:
                for p in geoms:
                    if p is not None and not p.is_empty:
                        g_all.append(p)
                        r_all.append({"Source": source_tag, "Year": int(year), "Stage": stage_tag, "Area_km2": _fast_area_km2(p)})
            if g_all:
                intermediate_layers[lname] = (g_all, r_all)

        def _reg_multi_line_layer(lname: str, items: Sequence[Tuple[Any, str]]) -> None:
            g_all: List[Any] = []
            r_all: List[Dict[str, Any]] = []
            for ln, side in items:
                if ln is not None and not ln.is_empty:
                    g_all.append(ln)
                    r_all.append({"Source": source_tag, "Year": int(year), "Side": side, "Length_km": _fast_len_km(ln)})
            if g_all:
                intermediate_layers[lname] = (g_all, r_all)

        _reg_poly_layer("step01_raw_water", step1_polys)
        _reg_poly_layer("step02_reach_filter", s2_polys)
        _reg_poly_layer("step03_island_filter", step3_polys)
        _reg_poly_layer("step04_terrain_barrier", step4_barrier_parts)
        _reg_poly_layer("step05_bridge_weld", [step4_poly])
        _reg_multi_poly_layer("step06_belt_closing", [([step5_unpruned_poly], "unpruned"), ([clean_poly], "pruned")])
        _reg_multi_line_layer("step07_voronoi_banks", [(step07_vor_lb, "Left"), (step07_vor_rb, "Right"), (step07_vor_cl, "Centerline")])
        _reg_multi_line_layer("step08_terminal_trim", [(step6_lb, "Left"), (step6_rb, "Right"), (step6_cl, "Centerline")])
        _reg_multi_line_layer("step09_loop_pruning", [(step7_lb, "Left"), (step7_rb, "Right")])
        _reg_multi_line_layer("step10_smooth_snap_clean", [(step8_lb, "Left"), (step8_rb, "Right"), (step10_cl, "Centerline")])

        if not defer_intermediate_write:
            for lname in INTERMEDIATE_STEP_LAYERS:
                if lname in intermediate_layers:
                    l_geoms, l_recs = intermediate_layers[lname]
                    write_vector(out_path, l_geoms, l_recs, crs=work_crs, layer=lname)

    qa_l = _compute_utm_qa(lb_final, guide_work, src_crs=work_crs)
    qa_r = _compute_utm_qa(rb_final, guide_work, src_crs=work_crs)
    align_l = pe.compute_water_edge_alignment(lb_final, s2_polys)
    align_r = pe.compute_water_edge_alignment(rb_final, s2_polys)
    area_utm_km2 = round(compute_polygon_utm_area_m2(clean_poly, from_crs=work_crs) / 1e6, 4)
    elapsed_9step = round(time.perf_counter() - t0, 2)
    logger.info(
        "[9-Step %d] Finished in %.2fs | Area=%.2f km2 | Left=%.2f km | Right=%.2f km | MinClearance=%.1fm",
        year,
        elapsed_9step,
        area_utm_km2,
        qa_l["utm_len_km"],
        qa_r["utm_len_km"],
        float(lb_final.distance(rb_final)),
    )
    return {
        "year": int(year),
        "source_tag": source_tag,
        "metric_crs": work_crs,
        "metric_crs_mode": metric_spec.mode,
        "intermediate_layers": intermediate_layers,
        "elapsed_seconds": elapsed_9step,
        "polygon": clean_poly,
        "left_bank": lb_final,
        "right_bank": rb_final,
        "centerline": c_final,
        "area_utm_km2": area_utm_km2,
        "n_islands_preserved": len(getattr(clean_poly, "interiors", ())),
        "qa_left": qa_l,
        "qa_right": qa_r,
        "align_left": align_l,
        "align_right": align_r,
        "min_clearance_m": round(float(lb_final.distance(rb_final)), 2),
        "cross_bank_intersections": 1 if lb_final.intersects(rb_final) else 0,
        "chunked": bool(use_chunking),
        "n_chunks": int(n_chunks),
        "corridor_chunk_km": float(corridor_chunk_km) if corridor_chunk_km is not None else None,
        "target_resolution_m": target_resolution_m,
        "min_scenes_early_stop": int(min_scenes_early_stop),
        "auto_calibrate_summary": auto_cal_summary,
        "calibrated_cfg": cfg if (auto_cal_summary and auto_cal_summary.get("calibrated")) else None,
    }


def _persist_stream_cleanup_from_tif(
    tif_path: str,
    poly_cache_path: str,
    stats_json_path: str,
    label: str,
    year: int,
    target_crs: Union[str, pyproj.CRS],
    neg_controls: Sequence[Dict[str, Any]],
    kernel_radius: Optional[int],
    min_area_m2: float,
    delete_tif: bool = True,
) -> str:
    """Vectorize a mask GeoTIFF, persist raw tile polygons + stats JSON, and remove temp TIFF."""
    try:
        polys, _, res_m = _vectorize_tile_mask_to_crs(
            tif_path,
            neg_controls=neg_controls,
            target_crs=target_crs,
            kernel_radius=kernel_radius,
            min_area_m2=min_area_m2,
        )
    finally:
        if delete_tif and os.path.exists(tif_path):
            try:
                os.remove(tif_path)
            except OSError:
                pass
    crs_str = target_crs.to_string() if hasattr(target_crs, "to_string") else str(target_crs)
    with open(poly_cache_path, "w", encoding="utf-8") as pf:
        json.dump(
            {
                "type": "FeatureCollection",
                "metadata": {"label": label, "year": int(year), "crs": crs_str, "res_m": float(res_m)},
                "features": [
                    {
                        "type": "Feature",
                        "properties": {"tile": label, "year": int(year), "area_m2": round(float(pg.area), 2)},
                        "geometry": mapping(pg),
                    }
                    for pg in polys
                ],
            },
            pf,
        )
    with open(stats_json_path, "w", encoding="utf-8") as sf:
        json.dump(
            {
                "label": label,
                "year": int(year),
                "poly_crs": crs_str,
                "n_polygons": len(polys),
                "total_area_m2": round(sum(float(pg.area) for pg in polys), 2),
                "res_m": float(res_m),
            },
            sf,
            indent=2,
        )
    return poly_cache_path


def _estimate_bank_uncertainty_m(
    year: int,
    target_resolution_m: Union[float, str],
    sensor_type: str,
    tile_half_width_m: Optional[float] = None,
) -> float:
    """Estimate sub-pixel bankline positional uncertainty (0.5 px floor) from epoch sensor/resolution."""
    st_low = str(sensor_type or "").strip().lower()
    if int(year) <= 2016 or ("landsat" in st_low and "sentinel" not in st_low and "auto" not in st_low):
        return 15.0
    res_m = resolve_tile_resolution_m(target_resolution_m, tile_half_width_m=tile_half_width_m)
    return round(max(5.0, 0.5 * res_m), 1)


def _sensor_cache_slug(sensor_type: Optional[str]) -> str:
    """Return a filesystem-safe cache slug so paired sensor runs never collide."""
    raw = str(sensor_type or "").strip().lower()
    if not raw:
        return ""
    if "auto" in raw:
        return "auto"
    if "landsat" in raw and "sentinel" not in raw:
        return "landsat"
    if "sentinel" in raw and "landsat" not in raw:
        return "sentinel2"
    import re

    slug = re.sub(r"[^a-z0-9]+", "_", raw).strip("_")
    return slug[:24]


def _resolve_year_tiles_dir(
    target_out: str,
    river_id: str,
    yr: int,
    tiles_dir: Optional[str],
    sensor_type: Optional[str] = None,
) -> Tuple[str, bool]:
    """Return ``(yr_tiles_dir, is_auto_temp_dir)`` for a single year.

    When ``tiles_dir`` is omitted and ``sensor_type`` is supplied, the auto
    cache folder is scoped by sensor slug (e.g., ``{river_id}_{yr}_landsat_tiles``)
    so paired Landsat vs Sentinel-2 runs in the same output directory never reuse
    stale polygons from a different sensor.
    """
    if tiles_dir:
        yr_sub = os.path.join(tiles_dir, str(yr))
        if os.path.isdir(yr_sub):
            return yr_sub, False
        return tiles_dir, False
    out_parent = os.path.dirname(target_out)
    slug = _sensor_cache_slug(sensor_type)
    folder = f"{river_id}_{yr}_{slug}_tiles" if slug else f"{river_id}_{yr}_tiles"
    is_repo_root = os.path.isfile(os.path.join(out_parent, "pyproject.toml")) and os.path.isdir(
        os.path.join(out_parent, "src", "river_analysis")
    )
    if is_repo_root:
        return os.path.join(out_parent, "data", "tiles", folder), True
    return os.path.join(out_parent, folder), True


def _fetch_year_imagery_tiles(
    *,
    yr: int,
    mode: str,
    cfg: RiverConfig,
    guide_wgs: LineString,
    guide_3857: LineString,
    metric_crs: Any,
    neg_controls: Sequence[Dict[str, Any]],
    yr_tiles_dir: str,
    sensor_type: str,
    buffer_km: float,
    water_offset: float,
    min_area_m2: float,
    enable_landsat_infill: bool,
    water_index_method: str,
    creds: CredentialsConfig,
    tile_length_km: float,
    overlap_km: float,
    max_dates: int,
    eff_tile_workers: int,
    eff_max_workers: int,
    kernel_radius: Optional[int],
    hls_harmonize: bool,
    min_corridor_missing_pct: float,
    storage_mode: str,
    early_stop_coverage_pct: float,
    min_scenes_early_stop: int,
    target_resolution_m: Union[float, str],
    river_config_provided: bool,
    telemetry_cb: Optional[Any] = None,
    save_stage_rasters: bool = False,
) -> None:
    """Execute Stage 1 remote STAC or M2M/CDSE tile acquisition into ``yr_tiles_dir``."""
    os.makedirs(yr_tiles_dir, exist_ok=True)
    w_start, w_end = compute_season_window(
        yr, cfg.year_defaults.season_start_mm_dd, cfg.year_defaults.season_end_mm_dd
    )
    logger.info("[%d] Season window %s..%s | tile cache dir: %s", yr, w_start, w_end, yr_tiles_dir)

    if mode == "nogee_stac":
        if river_config_provided and cfg.datum.centerline_geojson and os.path.exists(cfg.resolve_path(cfg.datum.centerline_geojson)):
            tiles = generate_corridor_tiles(cfg, tile_length_km=tile_length_km, overlap_km=overlap_km)
        else:
            coords_wgs = [(float(c[0]), float(c[1])) for c in guide_wgs.coords]
            if len(coords_wgs) >= 2:
                try:
                    tiles = generate_corridor_tiles_from_coords(
                        coords_wgs,
                        tile_length_km=tile_length_km,
                        overlap_km=overlap_km,
                        corridor_buffer_km=buffer_km,
                        cfg=cfg,
                    )
                except ValueError:
                    bbox = get_polyline_bbox_wgs84(guide_wgs, buffer_km=buffer_km)
                    _, epsg = DynamicUTMTransformer.get_zone_and_epsg(0.5 * (bbox[0] + bbox[2]), 0.5 * (bbox[1] + bbox[3]))
                    tiles = [{"label": "tile_01", "bbox": list(bbox), "crs": f"EPSG:{epsg}", "half_width_m": float(buffer_km) * 1000.0}]
            else:
                bbox = get_polyline_bbox_wgs84(guide_wgs, buffer_km=buffer_km)
                _, epsg = DynamicUTMTransformer.get_zone_and_epsg(0.5 * (bbox[0] + bbox[2]), 0.5 * (bbox[1] + bbox[3]))
                tiles = [{"label": "tile_01", "bbox": list(bbox), "crs": f"EPSG:{epsg}", "half_width_m": float(buffer_km) * 1000.0}]

        rails = (float(cfg.year_defaults.adaptive_otsu_rails[0]), float(cfg.year_defaults.adaptive_otsu_rails[1]))
        tile_workers = max(1, min(int(eff_tile_workers), len(tiles)))
        logger.info("[%d] STAC ingestion partitioned into %d corridor tile(s) (workers=%d).", yr, len(tiles), tile_workers)

        def _ingest_tile(tinfo: Dict[str, Any]) -> Tuple[str, str]:
            return run_nogee_stac_tile(
                label=tinfo["label"],
                bbox_wgs84=tinfo["bbox"],
                crs_epsg=int(str(tinfo["crs"]).split(":")[-1]),
                start_date=w_start,
                end_date=w_end,
                out_dir=yr_tiles_dir,
                year=yr,
                guide_line_3857=shp_transform(TF_4326_TO_3857, guide_wgs),
                max_cloud_pct=float(cfg.year_defaults.max_cloud_cover_pct),
                max_dates=max_dates,
                max_workers=eff_max_workers,
                rail_mndwi=rails,
                water_offset=water_offset,
                enable_landsat_infill=enable_landsat_infill,
                pc_subscription_key=creds.pc_subscription_key,
                water_index_method=water_index_method,
                hls_harmonize=hls_harmonize,
                min_corridor_missing_pct=min_corridor_missing_pct,
                corridor_seed_radius_m=min(15000.0, max(6000.0, float(tinfo.get("half_width_m") or 6000.0))),
                raster_storage_mode=storage_mode,
                early_stop_coverage_pct=early_stop_coverage_pct,
                min_scenes_early_stop=min_scenes_early_stop,
                target_resolution_m=target_resolution_m,
                tile_half_width_m=tinfo.get("half_width_m"),
                stream_target_crs=metric_crs,
                stream_neg_controls=neg_controls,
                stream_kernel_radius=kernel_radius,
                stream_min_area_m2=min_area_m2,
                sensor_type=sensor_type,
                telemetry_cb=telemetry_cb,
                exclude_months=cfg.year_defaults.exclude_months,
                save_stage_rasters=bool(save_stage_rasters),
            )

        if tile_workers == 1 or len(tiles) == 1:
            for idx, tinfo in enumerate(tiles, start=1):
                t_tile = time.perf_counter()
                out_tile_p, _ = _ingest_tile(tinfo)
                logger.info("[%d] Tile %d/%d (%s) complete in %.1fs -> %s", yr, idx, len(tiles), tinfo["label"], time.perf_counter() - t_tile, os.path.basename(out_tile_p))
        else:
            with ThreadPoolExecutor(max_workers=tile_workers) as pool:
                fut_map = {pool.submit(_ingest_tile, tinfo): (tinfo["label"], time.perf_counter()) for tinfo in tiles}
                done_cnt = 0
                for fut in as_completed(fut_map):
                    tlabel, t_sub = fut_map[fut]
                    out_tile_p, _ = fut.result()
                    done_cnt += 1
                    logger.info("[%d] Tile %d/%d (%s) complete in %.1fs -> %s", yr, done_cnt, len(tiles), tlabel, time.perf_counter() - t_sub, os.path.basename(out_tile_p))
    elif mode == "m2m_download":
        bbox = get_polyline_bbox_wgs84(guide_wgs, buffer_km=buffer_km)
        if creds.has_cdse() and yr >= 2016 and "landsat" not in sensor_type.lower():
            cdse = CopernicusCDSEClient(
                username=creds.cdse_username,
                password=creds.cdse_password,
                client_id=creds.cdse_client_id,
                client_secret=creds.cdse_client_secret,
            )
            raw_tif = os.path.join(yr_tiles_dir, f"cdse_s2_{yr}_raw.tif")
            if cdse.fetch_sentinel2_process_api(
                bbox,
                w_start,
                w_end,
                raw_tif,
                max_cloud=int(round(cfg.year_defaults.max_cloud_cover_pct)),
                exclude_months=cfg.year_defaults.exclude_months,
            ):
                mask_out = os.path.join(yr_tiles_dir, f"cdse_s2_{yr}_masks.tif")
                logger.info("[%d] Generating water mask from CDSE Sentinel-2 composite...", yr)
                compute_water_mask_from_local_raster(
                    raw_tif,
                    mask_out,
                    water_offset=water_offset,
                    water_index_method=water_index_method,
                    raster_storage_mode="compact" if storage_mode == "stream_cleanup" else storage_mode,
                )
                if storage_mode == "stream_cleanup":
                    _persist_stream_cleanup_from_tif(
                        mask_out,
                        os.path.join(yr_tiles_dir, f"cdse_s2_{yr}_nogee_polys.geojson"),
                        os.path.join(yr_tiles_dir, f"cdse_s2_{yr}_nogee_stats.json"),
                        label="cdse_s2",
                        year=yr,
                        target_crs=metric_crs,
                        neg_controls=neg_controls,
                        kernel_radius=kernel_radius,
                        min_area_m2=min_area_m2,
                        delete_tif=True,
                    )
        if creds.has_usgs() and (yr < 2016 or "landsat" in sensor_type.lower() or not glob.glob(os.path.join(yr_tiles_dir, "*_masks.tif"))):
            usgs = USGSM2MClient(creds.usgs_username, creds.usgs_token)
            scenes = usgs.search_scenes(
                bbox,
                w_start,
                w_end,
                max_cloud=int(cfg.year_defaults.max_cloud_cover_pct),
                exclude_months=cfg.year_defaults.exclude_months,
            )
            if scenes:
                usgs.download_bands(scenes[0].get("entityId", ""), os.path.join(yr_tiles_dir, "landsat_bands"))
            usgs.logout()


def _stage1_fetch_year_subprocess(payload: Dict[str, Any]) -> Stage1Result:
    """Windows-spawn-safe Stage 1 worker executing remote imagery download for one year."""
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
            stream=sys.stdout,
        )
    apply_worker_resource_limits(
        int(payload.get("inner_threads", 2)),
        gdal_cache_mb=payload.get("gdal_cache_mb"),
    )
    t0 = time.perf_counter()
    yr = int(payload["year"])
    provider = str(payload.get("provider") or "s2")
    yr_tiles_dir = str(payload["tiles_dir"])
    events: List[Tuple[str, float, bool, bool]] = []
    ev_lock = threading.Lock()

    def _on_tile(ev_prov: str, elapsed_s: float, ok: bool, bp: bool) -> None:
        with ev_lock:
            events.append((str(ev_prov), float(elapsed_s), bool(ok), bool(bp)))

    try:
        cfg = payload["cfg"]
        cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
        vl = read_vector(cl_path, target_crs="EPSG:4326")
        guide_wgs = _ensure_single_linestring(unary_union([g for g in vl.geometries if g is not None]))
        guide_3857 = shp_transform(TF_4326_TO_3857, guide_wgs)
        metric_spec = resolve_corridor_metric_crs(guide_wgs, metric_crs_mode=str(payload["metric_crs_mode"]))
        tf_wgs_to_work = pyproj.Transformer.from_crs("EPSG:4326", metric_spec.crs, always_xy=True).transform
        neg_controls, _ = _load_neg_controls(cfg, tf_wgs_to_work)

        _fetch_year_imagery_tiles(
            yr=yr,
            mode=str(payload["source_mode"]),
            cfg=cfg,
            guide_wgs=guide_wgs,
            guide_3857=guide_3857,
            metric_crs=metric_spec.crs,
            neg_controls=neg_controls,
            yr_tiles_dir=yr_tiles_dir,
            sensor_type=str(payload["sensor_type"]),
            buffer_km=float(payload["buffer_km"]),
            water_offset=float(payload["water_offset"]),
            min_area_m2=float(payload["min_area_m2"]),
            enable_landsat_infill=bool(payload["enable_landsat_infill"]),
            water_index_method=str(payload["water_index_method"]),
            creds=payload["credentials"],
            tile_length_km=float(payload["tile_length_km"]),
            overlap_km=float(payload["overlap_km"]),
            max_dates=int(payload["max_dates"]),
            eff_tile_workers=int(payload["max_tile_workers"]),
            eff_max_workers=int(payload["max_workers"]),
            kernel_radius=payload["kernel_radius"],
            hls_harmonize=bool(payload["hls_harmonize"]),
            min_corridor_missing_pct=float(payload["min_corridor_missing_pct"]),
            storage_mode=str(payload["raster_storage_mode"]),
            early_stop_coverage_pct=float(payload["early_stop_coverage_pct"]),
            min_scenes_early_stop=int(payload["min_scenes_early_stop"]),
            target_resolution_m=payload["target_resolution_m"],
            river_config_provided=bool(payload.get("river_config_provided", True)),
            telemetry_cb=_on_tile,
            save_stage_rasters=bool(payload.get("save_stage_rasters", False)),
        )
        return Stage1Result(
            year=yr,
            provider=provider,
            status="ok",
            tiles_dir=yr_tiles_dir,
            wall_s=round(time.perf_counter() - t0, 2),
            peak_rss_gb=get_current_process_rss_gb(),
            tile_events=events,
        )
    except Exception as exc:
        return Stage1Result(
            year=yr,
            provider=provider,
            status="error",
            tiles_dir=yr_tiles_dir,
            wall_s=round(time.perf_counter() - t0, 2),
            peak_rss_gb=get_current_process_rss_gb(),
            tile_events=events,
            error=f"{type(exc).__name__}: {exc}",
        )


def _stage2_extract_year_subprocess(payload: Dict[str, Any]) -> Stage2Result:
    """Windows-spawn-safe Stage 2 worker running 9-Step extraction on prepared tiles."""
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
            stream=sys.stdout,
        )
    apply_worker_resource_limits(
        int(payload.get("inner_threads", 1)),
        gdal_cache_mb=payload.get("gdal_cache_mb"),
    )
    t0 = time.perf_counter()
    yr = int(payload["year"])
    provider = str(payload.get("provider") or "s2")
    sub_gpkg = str(payload["sub_gpkg"])
    yr_tiles_dir = payload.get("tiles_dir")
    try:
        res = extract_banklines(
            river_config=payload["cfg"],
            source_mode="local_tiles",
            start_year=yr,
            end_year=yr,
            sensor_type=str(payload["sensor_type"]),
            buffer_km=float(payload["buffer_km"]),
            trim_km=float(payload["trim_km"]),
            water_offset=float(payload["water_offset"]),
            min_area_ha=float(payload["min_area_ha"]),
            out_path=sub_gpkg,
            out_left_bank=str(payload["out_left_bank"]),
            out_right_bank=str(payload["out_right_bank"]),
            out_centerline=str(payload["out_centerline"]),
            out_polygon=str(payload["out_polygon"]),
            tiles_dir=yr_tiles_dir,
            dem_path=payload["dem_path"],
            use_dem_barrier=bool(payload["use_dem_barrier"]),
            barrier_relief_m=float(payload["barrier_relief_m"]),
            enable_landsat_infill=bool(payload["enable_landsat_infill"]),
            water_index_method=str(payload["water_index_method"]),
            credentials=payload["credentials"],
            tile_length_km=float(payload["tile_length_km"]),
            overlap_km=float(payload["overlap_km"]),
            max_dates=int(payload["max_dates"]),
            max_workers=payload.get("max_workers"),
            kernel_radius=payload["kernel_radius"],
            write_intermediate_layers=bool(payload.get("write_intermediate_layers", False)),
            metric_crs_mode=str(payload["metric_crs_mode"]),
            hls_harmonize=bool(payload["hls_harmonize"]),
            min_corridor_missing_pct=float(payload["min_corridor_missing_pct"]),
            voronoi_step_m=payload["voronoi_step_m"],
            relief_mode=str(payload["relief_mode"]),
            snap_search_dist_m=payload["snap_search_dist_m"],
            raster_storage_mode=str(payload["raster_storage_mode"]),
            corridor_chunk_km=payload["corridor_chunk_km"],
            early_stop_coverage_pct=float(payload["early_stop_coverage_pct"]),
            max_tile_workers=payload.get("max_tile_workers"),
            target_resolution_m=payload["target_resolution_m"],
            min_scenes_early_stop=int(payload["min_scenes_early_stop"]),
            auto_calibrate_regimes=payload["auto_calibrate_regimes"],
            max_chunk_workers=payload["max_chunk_workers"],
            barrier_cache_dir=payload["barrier_cache_dir"],
            parallel_years=1,
            save_stage_rasters=bool(payload.get("save_stage_rasters", False)),
            _warn_local_tiles_exclude_months=(str(payload.get("source_mode") or "local_tiles") == "local_tiles"),
        )
        qa_rep = dict(res.qa_reports[yr])
        if payload.get("source_tag"):
            qa_rep["source_tag"] = str(payload["source_tag"])
        vl_p = read_vector(sub_gpkg, layer=str(payload["out_polygon"]))
        vl_l = read_vector(sub_gpkg, layer=str(payload["out_left_bank"]))
        vl_r = read_vector(sub_gpkg, layer=str(payload["out_right_bank"]))
        vl_c = read_vector(sub_gpkg, layer=str(payload["out_centerline"]))
        out_dict = {
            "year": yr,
            "poly_wkb": vl_p.geometries[0].wkb,
            "poly_rec": dict(vl_p.records[0]),
            "lb_wkb": vl_l.geometries[0].wkb,
            "lb_rec": dict(vl_l.records[0]),
            "rb_wkb": vl_r.geometries[0].wkb,
            "rb_rec": dict(vl_r.records[0]),
            "cl_wkb": vl_c.geometries[0].wkb,
            "cl_rec": dict(vl_c.records[0]),
            "qa_report": qa_rep,
            "intermediate_layers": (
                _collect_intermediate_layers_from_gpkg(sub_gpkg)
                if bool(payload.get("write_intermediate_layers", False))
                else {}
            ),
        }
        return Stage2Result(
            year=yr,
            provider=provider,
            status="ok",
            wall_s=round(time.perf_counter() - t0, 2),
            peak_rss_gb=get_current_process_rss_gb(),
            result=out_dict,
        )
    except Exception as exc:
        return Stage2Result(
            year=yr,
            provider=provider,
            status="error",
            wall_s=round(time.perf_counter() - t0, 2),
            peak_rss_gb=get_current_process_rss_gb(),
            error=f"{type(exc).__name__}: {exc}",
        )
    finally:
        if os.path.exists(sub_gpkg):
            try:
                os.remove(sub_gpkg)
            except OSError:
                pass
        if (
            bool(payload.get("cleanup_auto_tiles_dir", False))
            and yr_tiles_dir
            and os.path.isdir(str(yr_tiles_dir))
        ):
            shutil.rmtree(str(yr_tiles_dir), ignore_errors=True)


def _extract_single_year_subprocess(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Subprocess entrypoint extracting one year for multi-year ProcessPoolExecutor."""
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
            stream=sys.stdout,
        )
    apply_worker_thread_limits(int(payload.get("inner_threads", 1)))
    yr = int(payload["year"])
    sub_gpkg = str(payload["sub_gpkg"])
    res = extract_banklines(
        river_config=payload["cfg"],
        source_mode=str(payload["source_mode"]),
        start_year=yr,
        end_year=yr,
        sensor_type=str(payload["sensor_type"]),
        buffer_km=float(payload["buffer_km"]),
        trim_km=float(payload["trim_km"]),
        water_offset=float(payload["water_offset"]),
        min_area_ha=float(payload["min_area_ha"]),
        out_path=sub_gpkg,
        out_left_bank=str(payload["out_left_bank"]),
        out_right_bank=str(payload["out_right_bank"]),
        out_centerline=str(payload["out_centerline"]),
        out_polygon=str(payload["out_polygon"]),
        tiles_dir=payload.get("tiles_dir"),
        dem_path=payload["dem_path"],
        use_dem_barrier=bool(payload["use_dem_barrier"]),
        barrier_relief_m=float(payload["barrier_relief_m"]),
        enable_landsat_infill=bool(payload["enable_landsat_infill"]),
        water_index_method=str(payload["water_index_method"]),
        credentials=payload["credentials"],
        tile_length_km=float(payload["tile_length_km"]),
        overlap_km=float(payload["overlap_km"]),
        max_dates=int(payload["max_dates"]),
        max_workers=payload["max_workers"],
        kernel_radius=payload["kernel_radius"],
        write_intermediate_layers=bool(payload.get("write_intermediate_layers", False)),
        metric_crs_mode=str(payload["metric_crs_mode"]),
        hls_harmonize=bool(payload["hls_harmonize"]),
        min_corridor_missing_pct=float(payload["min_corridor_missing_pct"]),
        voronoi_step_m=payload["voronoi_step_m"],
        relief_mode=str(payload["relief_mode"]),
        snap_search_dist_m=payload["snap_search_dist_m"],
        raster_storage_mode=str(payload["raster_storage_mode"]),
        corridor_chunk_km=payload["corridor_chunk_km"],
        early_stop_coverage_pct=float(payload["early_stop_coverage_pct"]),
        max_tile_workers=payload["max_tile_workers"],
        target_resolution_m=payload["target_resolution_m"],
        min_scenes_early_stop=int(payload["min_scenes_early_stop"]),
        auto_calibrate_regimes=payload["auto_calibrate_regimes"],
        max_chunk_workers=payload["max_chunk_workers"],
        barrier_cache_dir=payload["barrier_cache_dir"],
        parallel_years=1,
        download_semaphore=payload.get("download_semaphore"),
        phase_tracker=payload.get("phase_tracker"),
    )
    try:
        vl_p = read_vector(sub_gpkg, layer=str(payload["out_polygon"]))
        vl_l = read_vector(sub_gpkg, layer=str(payload["out_left_bank"]))
        vl_r = read_vector(sub_gpkg, layer=str(payload["out_right_bank"]))
        vl_c = read_vector(sub_gpkg, layer=str(payload["out_centerline"]))
        return {
            "year": yr,
            "poly_wkb": vl_p.geometries[0].wkb,
            "poly_rec": dict(vl_p.records[0]),
            "lb_wkb": vl_l.geometries[0].wkb,
            "lb_rec": dict(vl_l.records[0]),
            "rb_wkb": vl_r.geometries[0].wkb,
            "rb_rec": dict(vl_r.records[0]),
            "cl_wkb": vl_c.geometries[0].wkb,
            "cl_rec": dict(vl_c.records[0]),
            "qa_report": res.qa_reports[yr],
            "intermediate_layers": (
                _collect_intermediate_layers_from_gpkg(sub_gpkg)
                if bool(payload.get("write_intermediate_layers", False))
                else {}
            ),
        }
    finally:
        if os.path.exists(sub_gpkg):
            try:
                os.remove(sub_gpkg)
            except OSError:
                pass


def _clamp_mm_dd_for_year(mm_dd: str, year: int) -> str:
    """Clamp ``02-29`` to ``02-28`` on non-leap years so date math never raises."""
    parts = str(mm_dd).strip().split("-")
    month, day = int(parts[0]), int(parts[1])
    import calendar as _cal

    last_day = _cal.monthrange(int(year), month)[1]
    return f"{month:02d}-{min(day, last_day):02d}"


def _collect_selected_dates_from_tiles_dir(tiles_dir: str, year: int) -> List[str]:
    """Read unique ISO acquisition dates from tile ``_nogee_stats.json`` / ``_nogee_config.csv``."""
    if not tiles_dir or not os.path.isdir(tiles_dir):
        return []
    yr_tag = f"_{int(year)}_nogee_"
    found: List[str] = []
    for path in sorted(glob.glob(os.path.join(tiles_dir, "*_nogee_stats.json"))):
        if yr_tag not in os.path.basename(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as sf:
                data = json.load(sf)
            for dt_raw in data.get("selected_dates") or []:
                s = str(dt_raw).strip()[:10]
                if len(s) == 10:
                    found.append(s)
        except Exception:
            continue
    for path in sorted(glob.glob(os.path.join(tiles_dir, "*_nogee_config.csv"))):
        if yr_tag not in os.path.basename(path):
            continue
        try:
            with open(path, "r", newline="", encoding="utf-8") as cf:
                reader = csv.DictReader(cf)
                row = next(reader, None)
            if row and row.get("selected_dates"):
                for part in str(row["selected_dates"]).split(","):
                    s = part.strip()[:10]
                    if len(s) == 10:
                        found.append(s)
        except Exception:
            continue
    return sorted(set(found))


def _compute_epoch_survey_date_str(
    yr: int,
    season_start: str,
    season_end: str,
    exclude_months: Optional[Sequence[int]] = None,
    selected_dates: Optional[Sequence[str]] = None,
) -> str:
    """
    Compute the representative epoch survey date formatted as ``DD/MM/YYYY``.

    Prefers the median actual acquisition date from ``selected_dates`` when
    available; otherwise falls back to the midpoint of the effective season
    window for ``yr`` (respecting cross-year wrapping and ``exclude_months``).
    """
    parsed_dates: List[datetime.date] = []
    for raw in selected_dates or ():
        s = str(raw).strip()[:10]
        if not s:
            continue
        try:
            parsed_dates.append(datetime.date.fromisoformat(s))
        except ValueError:
            continue
    if parsed_dates:
        parsed_dates.sort()
        mid = len(parsed_dates) // 2
        if len(parsed_dates) % 2 == 1:
            chosen = parsed_dates[mid]
        else:
            d_lo, d_hi = parsed_dates[mid - 1], parsed_dates[mid]
            chosen = d_lo + datetime.timedelta(days=(d_hi - d_lo).days // 2)
        return chosen.strftime("%d/%m/%Y")

    s_mm_dd = _clamp_mm_dd_for_year(season_start, int(yr))
    s_parts = [int(p) for p in s_mm_dd.split("-")]
    e_parts = [int(p) for p in str(season_end).strip().split("-")]
    cross = (e_parts[0] < s_parts[0]) or (e_parts[0] == s_parts[0] and e_parts[1] < s_parts[1])
    end_yr = int(yr) + 1 if cross else int(yr)
    e_mm_dd = _clamp_mm_dd_for_year(season_end, end_yr)
    w_start = f"{int(yr)}-{s_mm_dd}"
    w_end = f"{end_yr}-{e_mm_dd}"
    segments = split_date_window_excluding_months(w_start, w_end, exclude_months)
    seg_dates = [(datetime.date.fromisoformat(a), datetime.date.fromisoformat(b)) for a, b in segments]
    total_days = sum((b - a).days + 1 for a, b in seg_dates)
    target_idx = (total_days - 1) // 2
    offset = 0
    for a, b in seg_dates:
        seg_len = (b - a).days + 1
        if target_idx < offset + seg_len:
            chosen = a + datetime.timedelta(days=(target_idx - offset))
            return chosen.strftime("%d/%m/%Y")
        offset += seg_len
    return seg_dates[0][0].strftime("%d/%m/%Y")


def extract_banklines(
    guide_polyline: Optional[str] = None,
    *,
    river_config: Optional[Union[str, RiverConfig]] = None,
    source_mode: str = "nogee_stac",
    start_year: int = 2022,
    end_year: Optional[int] = None,
    sensor_type: str = "Auto (Sentinel-2 >=2016, Landsat <2016)",
    buffer_km: float = 10.0,
    trim_km: float = 1.0,
    water_offset: float = 0.0,
    min_area_ha: float = 1.5,
    out_path: Optional[str] = None,
    out_left_bank: str = "Annual_Left_Banks",
    out_right_bank: str = "Annual_Right_Banks",
    out_centerline: str = "Annual_Centerlines",
    out_polygon: str = "Annual_River_Polygons",
    tiles_dir: Optional[str] = None,
    dem_path: Optional[str] = None,
    use_dem_barrier: bool = False,
    barrier_relief_m: float = 30.0,
    enable_landsat_infill: bool = True,
    water_index_method: str = "Ensemble Consensus (MNDWI + AWEI + NDWI)",
    credentials: Optional[CredentialsConfig] = None,
    tile_length_km: float = 50.0,
    overlap_km: float = 6.0,
    max_dates: int = 5,
    max_workers: Optional[int] = None,
    kernel_radius: Optional[int] = None,
    write_intermediate_layers: bool = True,
    metric_crs_mode: str = "dynamic_utm",
    hls_harmonize: bool = True,
    min_corridor_missing_pct: float = 0.5,
    voronoi_step_m: Optional[float] = None,
    relief_mode: str = "hand",
    snap_search_dist_m: Optional[float] = None,
    raster_storage_mode: str = "full",
    corridor_chunk_km: Optional[float] = 1000.0,
    early_stop_coverage_pct: float = 99.0,
    max_tile_workers: Optional[int] = None,
    target_resolution_m: Union[float, str] = 10.0,
    min_scenes_early_stop: int = 2,
    season_start: Optional[str] = None,
    season_end: Optional[str] = None,
    exclude_months: Optional[Union[Sequence[int], str]] = None,
    max_cloud_cover_pct: Optional[float] = None,
    otsu_rail_min: Optional[float] = None,
    otsu_rail_max: Optional[float] = None,
    exclusion_polygons: Optional[str] = None,
    min_channel_clearance_m: Optional[float] = None,
    geomorphic_regimes: Optional[Sequence[Union[GeomorphicRegimeConfig, Dict[str, Any]]]] = None,
    export_config_yaml: Optional[str] = None,
    auto_calibrate_regimes: Union[bool, str] = "auto",
    max_chunk_workers: Optional[int] = None,
    barrier_cache_dir: Optional[str] = None,
    parallel_years: Optional[int] = None,
    download_semaphore: Optional[Any] = None,
    phase_tracker: Optional[Any] = None,
    save_stage_rasters: bool = False,
    _warn_local_tiles_exclude_months: bool = True,
) -> ExtractionResult:
    """
    Tool 1.1: Extract annual River Polygons, Left/Right Banklines, and Centerlines
    using the 9-Step Polygon-First Whole-Corridor Engine (zero ArcPy).

    River configuration can be supplied via a declarative YAML (`river_config`),
    inline parameters (`season_start`, `season_end`, `max_cloud_cover_pct`,
    `otsu_rail_min`, `otsu_rail_max`, `exclusion_polygons`, `min_channel_clearance_m`,
    `geomorphic_regimes`), or both (inline parameters override YAML values).
    Set `export_config_yaml` to save the resolved configuration for reuse.
    """
    storage_mode = normalize_raster_storage_mode(raster_storage_mode)
    mode = normalize_source_mode(source_mode)

    creds = credentials or CredentialsConfig.resolve()
    creds.validate_for_provider(mode)

    if end_year is None:
        end_year = int(start_year)
    if int(start_year) > int(end_year):
        raise ValueError(f"start_year ({start_year}) must be <= end_year ({end_year})")

    if river_config is not None:
        cfg = river_config if isinstance(river_config, RiverConfig) else load_river_config(river_config)
        cl_path = cfg.resolve_path(cfg.datum.centerline_geojson)
        vl = read_vector(cl_path, target_crs="EPSG:4326")
        guide_wgs = _ensure_single_linestring(unary_union([g for g in vl.geometries if g is not None]))
        guide_3857 = shp_transform(TF_4326_TO_3857, guide_wgs)
    elif guide_polyline is not None:
        cfg, guide_wgs, guide_3857 = _build_ad_hoc_river_config(guide_polyline, buffer_km=buffer_km)
    else:
        raise ValueError("Either `river_config` or `guide_polyline` must be provided.")

    cfg = apply_river_config_overrides(
        cfg,
        season_start=season_start,
        season_end=season_end,
        exclude_months=exclude_months,
        max_cloud_cover_pct=max_cloud_cover_pct,
        otsu_rail_min=otsu_rail_min,
        otsu_rail_max=otsu_rail_max,
        exclusion_polygons=exclusion_polygons,
        min_channel_clearance_m=min_channel_clearance_m,
        geomorphic_regimes=geomorphic_regimes,
        default_half_width_m=max(1500.0, float(buffer_km) * 1000.0),
    )

    if mode == "local_tiles" and cfg.year_defaults.exclude_months and _warn_local_tiles_exclude_months:
        logger.warning(
            "exclude_months=%s was provided with source_mode='local_tiles'; unlabeled local rasters "
            "cannot be filtered by acquisition month and will be processed as supplied.",
            cfg.year_defaults.exclude_months,
        )

    exported_cfg_path: Optional[str] = None
    if export_config_yaml is not None and str(export_config_yaml).strip():
        exported_cfg_path = save_river_config(cfg, str(export_config_yaml).strip())
        logger.info("Exported resolved RiverConfig YAML -> %s", exported_cfg_path)

    target_out = os.path.abspath(out_path or os.path.join(os.getcwd(), f"{cfg.river.id}_banklines.gpkg"))
    years = list(range(int(start_year), int(end_year) + 1))
    min_area_m2 = max(1000.0, float(min_area_ha) * 10_000.0)

    if (
        use_dem_barrier
        and barrier_cache_dir is None
        and (
            len(years) > 1
            or (dem_path is not None and str(dem_path).startswith(("auto_vsicurl", "/vsi", "http://", "https://")))
        )
    ):
        barrier_cache_dir = os.path.join(os.path.dirname(target_out), ".dem_barrier_cache")

    est_len_km = max(1.0, float(getattr(cfg.datum, "reference_ground_length_km", 0.0) or 1.0))
    est_chunks = (
        max(1, int(math.ceil(est_len_km / float(corridor_chunk_km))))
        if (corridor_chunk_km is not None and float(corridor_chunk_km) > 0.0)
        else 1
    )
    wplan = compute_worker_plan(
        n_years=len(years),
        n_chunks=est_chunks,
        source_mode=mode,
        target_resolution_m=target_resolution_m,
        work_dir=os.path.dirname(target_out),
        requested_parallel_years=parallel_years,
        requested_chunk_workers=max_chunk_workers,
        requested_tile_workers=max_tile_workers,
        requested_band_workers=max_workers,
    )
    eff_max_workers = int(wplan.band_workers)
    eff_tile_workers = int(wplan.tile_workers)
    eff_chunk_workers = (
        int(max_chunk_workers)
        if (max_chunk_workers is not None and int(max_chunk_workers) > 0)
        else int(wplan.chunk_workers)
    )
    if download_semaphore is None:
        apply_worker_thread_limits(wplan.inner_threads)
    logger.info(
        "[Resources] Auto-sized workers (%dP/%dL cores, %.1f/%.1f GB RAM): "
        "par_years=%d, chunk_workers=%d, dl_slots=(pc=%d,s2=%d), tile_workers=%d, band_workers=%d, inner_threads=%d",
        wplan.hw.physical_cores,
        wplan.hw.logical_cores,
        wplan.hw.available_ram_gb,
        wplan.hw.total_ram_gb,
        wplan.parallel_years,
        eff_chunk_workers,
        wplan.max_pc_downloads,
        wplan.max_s2_downloads,
        eff_tile_workers,
        eff_max_workers,
        wplan.inner_threads,
    )

    metric_spec = resolve_corridor_metric_crs(guide_wgs, metric_crs_mode=metric_crs_mode)
    tf_wgs_to_work = pyproj.Transformer.from_crs("EPSG:4326", metric_spec.crs, always_xy=True).transform
    neg_controls, _ = _load_neg_controls(cfg, tf_wgs_to_work)
    logger.info(
        "Tool 1.1 extract_banklines starting: river=%s | mode=%s | years=%s | metric_crs=%s | storage=%s | buffer=%.1fkm | tile_len=%.1fkm -> %s",
        cfg.river.id,
        mode,
        years,
        metric_spec.crs_str,
        storage_mode,
        float(buffer_km),
        float(tile_length_km),
        target_out,
    )

    poly_geoms: List[Polygon] = []
    poly_recs: List[Dict[str, Any]] = []
    lb_geoms: List[LineString] = []
    lb_recs: List[Dict[str, Any]] = []
    rb_geoms: List[LineString] = []
    rb_recs: List[Dict[str, Any]] = []
    cl_geoms: List[LineString] = []
    cl_recs: List[Dict[str, Any]] = []
    qa_reports: Dict[int, Dict[str, Any]] = {}

    tiles_ok_for_parallel = (
        tiles_dir is None
        or mode != "local_tiles"
        or all(os.path.isdir(os.path.join(tiles_dir, str(y))) for y in years)
    )
    if (
        len(years) > 1
        and wplan.parallel_years > 1
        and tiles_ok_for_parallel
        and download_semaphore is None
        and can_spawn_worker_processes()
    ):
        tmp_years_dir = os.path.join(os.path.dirname(target_out), f".tmp_years_{cfg.river.id}_{os.getpid()}")
        os.makedirs(tmp_years_dir, exist_ok=True)
        try:
            s_low = str(sensor_type or "").lower()
            s2_years = {y for y in years if y >= 2016 and "landsat" not in s_low}
            res_num = 20.0 if str(target_resolution_m).strip().lower() == "adaptive" else float(target_resolution_m)
            pipe_tasks: List[PipelineTask] = []
            for yr in years:
                prov = "s2" if (yr in s2_years and mode != "local_tiles") else ("local" if mode == "local_tiles" else "pc")
                yr_tiles_arg, is_auto_tiles = _resolve_year_tiles_dir(
                    target_out, cfg.river.id, yr, tiles_dir, sensor_type=sensor_type
                )
                sub_gpkg = os.path.join(tmp_years_dir, f"{cfg.river.id}_{yr}.gpkg")
                base_payload = {
                    "year": int(yr),
                    "provider": prov,
                    "cfg": cfg,
                    "source_mode": mode,
                    "source_tag": mode.upper(),
                    "river_config_provided": (river_config is not None),
                    "sensor_type": sensor_type,
                    "buffer_km": float(buffer_km),
                    "trim_km": float(trim_km),
                    "water_offset": float(water_offset),
                    "min_area_ha": float(min_area_ha),
                    "min_area_m2": float(min_area_m2),
                    "sub_gpkg": sub_gpkg,
                    "out_left_bank": out_left_bank,
                    "out_right_bank": out_right_bank,
                    "out_centerline": out_centerline,
                    "out_polygon": out_polygon,
                    "tiles_dir": yr_tiles_arg,
                    "cleanup_auto_tiles_dir": bool(is_auto_tiles and storage_mode == "stream_cleanup"),
                    "dem_path": dem_path,
                    "use_dem_barrier": bool(use_dem_barrier),
                    "barrier_relief_m": float(barrier_relief_m),
                    "enable_landsat_infill": bool(enable_landsat_infill),
                    "water_index_method": water_index_method,
                    "credentials": creds,
                    "tile_length_km": float(tile_length_km),
                    "overlap_km": float(overlap_km),
                    "max_dates": int(max_dates),
                    "kernel_radius": kernel_radius,
                    "metric_crs_mode": metric_crs_mode,
                    "hls_harmonize": bool(hls_harmonize),
                    "min_corridor_missing_pct": float(min_corridor_missing_pct),
                    "voronoi_step_m": voronoi_step_m,
                    "relief_mode": relief_mode,
                    "snap_search_dist_m": snap_search_dist_m,
                    "raster_storage_mode": storage_mode,
                    "write_intermediate_layers": bool(write_intermediate_layers),
                    "corridor_chunk_km": corridor_chunk_km,
                    "early_stop_coverage_pct": float(early_stop_coverage_pct),
                    "target_resolution_m": target_resolution_m,
                    "min_scenes_early_stop": int(min_scenes_early_stop),
                    "auto_calibrate_regimes": auto_calibrate_regimes,
                    "barrier_cache_dir": barrier_cache_dir,
                    "save_stage_rasters": bool(save_stage_rasters),
                }
                pipe_tasks.append(
                    PipelineTask(
                        year=int(yr),
                        provider=prov,
                        resolution_m=res_num,
                        est_chunks=est_chunks,
                        payload=base_payload,
                    )
                )

            orchestrator = PipelinedCorridorOrchestrator(
                fetch_fn=_stage1_fetch_year_subprocess,
                extract_fn=_stage2_extract_year_subprocess,
                work_dir=os.path.dirname(target_out),
                min_free_gb=0.0,
                requested_parallel_years=parallel_years,
                requested_tile_workers=max_tile_workers,
                requested_band_workers=max_workers,
                requested_chunk_workers=max_chunk_workers,
                skip_stage1=(mode == "local_tiles"),
            )
            s2_results, _ = orchestrator.run(pipe_tasks)
            year_results: Dict[int, Dict[str, Any]] = {}
            for s2r in s2_results:
                if s2r.status != "ok" or s2r.result is None:
                    raise RuntimeError(f"Extraction failed for year {s2r.year}: {s2r.error or 'unknown error'}")
                year_results[int(s2r.year)] = s2r.result

            inter_acc_par: Dict[str, Tuple[List[Any], List[Dict[str, Any]]]] = {}
            for yr in years:
                yres = year_results[yr]
                qa_reports[yr] = yres["qa_report"]
                poly_geoms.append(shp_wkb.loads(yres["poly_wkb"]))
                poly_recs.append(yres["poly_rec"])
                lb_geoms.append(shp_wkb.loads(yres["lb_wkb"]))
                lb_recs.append(yres["lb_rec"])
                rb_geoms.append(shp_wkb.loads(yres["rb_wkb"]))
                rb_recs.append(yres["rb_rec"])
                cl_geoms.append(shp_wkb.loads(yres["cl_wkb"]))
                cl_recs.append(yres["cl_rec"])
                if write_intermediate_layers:
                    for lname, items in (yres.get("intermediate_layers") or {}).items():
                        bucket_g, bucket_r = inter_acc_par.setdefault(lname, ([], []))
                        for wkb_bytes, rec_d in items:
                            bucket_g.append(shp_wkb.loads(wkb_bytes))
                            bucket_r.append(dict(rec_d))

            out_crs_final = qa_reports[years[-1]]["metric_crs"]
            logger.info("Tool 1.1 writing annual outputs (%d year(s)) -> %s", len(years), target_out)
            write_vector(target_out, poly_geoms, poly_recs, crs=out_crs_final, layer=out_polygon)
            write_vector(target_out, lb_geoms, lb_recs, crs=out_crs_final, layer=out_left_bank)
            write_vector(target_out, rb_geoms, rb_recs, crs=out_crs_final, layer=out_right_bank)
            write_vector(target_out, cl_geoms, cl_recs, crs=out_crs_final, layer=out_centerline)
            if write_intermediate_layers:
                for lname in INTERMEDIATE_STEP_LAYERS:
                    if lname in inter_acc_par:
                        l_geoms, l_recs = inter_acc_par[lname]
                        if l_geoms:
                            write_vector(target_out, l_geoms, l_recs, crs=out_crs_final, layer=lname)
            return ExtractionResult(
                river_id=cfg.river.id,
                years=years,
                source_mode=mode,
                output_path=target_out,
                left_bank_layer=out_left_bank,
                right_bank_layer=out_right_bank,
                centerline_layer=out_centerline,
                polygon_layer=out_polygon,
                qa_reports=qa_reports,
                tiles_dir=tiles_dir,
                metadata={
                    "sensor_type": sensor_type,
                    "water_index_method": water_index_method,
                    "trim_km": trim_km,
                    "metric_crs_mode": metric_crs_mode,
                    "metric_crs": out_crs_final,
                    "relief_mode": relief_mode,
                    "hls_harmonize": hls_harmonize,
                    "raster_storage_mode": storage_mode,
                    "corridor_chunk_km": corridor_chunk_km,
                    "early_stop_coverage_pct": early_stop_coverage_pct,
                    "min_scenes_early_stop": min_scenes_early_stop,
                    "target_resolution_m": target_resolution_m,
                    "max_tile_workers": eff_tile_workers,
                    "max_workers": eff_max_workers,
                    "parallel_years": wplan.parallel_years,
                    "season_start": cfg.year_defaults.season_start_mm_dd,
                    "season_end": cfg.year_defaults.season_end_mm_dd,
                    "exclude_months": list(cfg.year_defaults.exclude_months),
                    "max_cloud_cover_pct": float(cfg.year_defaults.max_cloud_cover_pct),
                    "adaptive_otsu_rails": list(cfg.year_defaults.adaptive_otsu_rails),
                    "min_channel_clearance_m": float(cfg.spatial_filters.min_channel_clearance_m),
                    "exclusion_polygons": cfg.spatial_filters.negative_control_masks_geojson,
                    "exported_config_yaml": exported_cfg_path,
                },
            )
        finally:
            shutil.rmtree(tmp_years_dir, ignore_errors=True)

    inter_acc_seq: Dict[str, Tuple[List[Any], List[Dict[str, Any]]]] = {}
    defer_seq_inter = bool(write_intermediate_layers) and (len(years) > 1)
    for yr in years:
        yr_tiles_dir, _ = _resolve_year_tiles_dir(
            target_out, cfg.river.id, yr, tiles_dir, sensor_type=sensor_type
        )
        os.makedirs(yr_tiles_dir, exist_ok=True)
        w_start, w_end = compute_season_window(yr, cfg.year_defaults.season_start_mm_dd, cfg.year_defaults.season_end_mm_dd)
        logger.info("[%d] Season window %s..%s | tile cache dir: %s", yr, w_start, w_end, yr_tiles_dir)

        if mode == "nogee_stac":
            if river_config is not None and cfg.datum.centerline_geojson and os.path.exists(cfg.resolve_path(cfg.datum.centerline_geojson)):
                tiles = generate_corridor_tiles(cfg, tile_length_km=tile_length_km, overlap_km=overlap_km)
            else:
                coords_wgs = [(float(c[0]), float(c[1])) for c in guide_wgs.coords]
                if len(coords_wgs) >= 2:
                    try:
                        tiles = generate_corridor_tiles_from_coords(
                            coords_wgs,
                            tile_length_km=tile_length_km,
                            overlap_km=overlap_km,
                            corridor_buffer_km=buffer_km,
                            cfg=cfg,
                        )
                    except ValueError:
                        bbox = get_polyline_bbox_wgs84(guide_wgs, buffer_km=buffer_km)
                        _, epsg = DynamicUTMTransformer.get_zone_and_epsg(0.5 * (bbox[0] + bbox[2]), 0.5 * (bbox[1] + bbox[3]))
                        tiles = [{"label": "tile_01", "bbox": list(bbox), "crs": f"EPSG:{epsg}", "half_width_m": float(buffer_km) * 1000.0}]
                else:
                    bbox = get_polyline_bbox_wgs84(guide_wgs, buffer_km=buffer_km)
                    _, epsg = DynamicUTMTransformer.get_zone_and_epsg(0.5 * (bbox[0] + bbox[2]), 0.5 * (bbox[1] + bbox[3]))
                    tiles = [{"label": "tile_01", "bbox": list(bbox), "crs": f"EPSG:{epsg}", "half_width_m": float(buffer_km) * 1000.0}]

            rails = (float(cfg.year_defaults.adaptive_otsu_rails[0]), float(cfg.year_defaults.adaptive_otsu_rails[1]))
            tile_workers = max(1, min(eff_tile_workers, len(tiles)))
            logger.info("[%d] STAC ingestion partitioned into %d corridor tile(s) (workers=%d).", yr, len(tiles), tile_workers)

            def _ingest_tile(tinfo: Dict[str, Any]) -> Tuple[str, str]:
                return run_nogee_stac_tile(
                    label=tinfo["label"],
                    bbox_wgs84=tinfo["bbox"],
                    crs_epsg=int(str(tinfo["crs"]).split(":")[-1]),
                    start_date=w_start,
                    end_date=w_end,
                    out_dir=yr_tiles_dir,
                    year=yr,
                    guide_line_3857=guide_3857,
                    max_cloud_pct=float(cfg.year_defaults.max_cloud_cover_pct),
                    max_dates=max_dates,
                    max_workers=eff_max_workers,
                    rail_mndwi=rails,
                    water_offset=water_offset,
                    enable_landsat_infill=enable_landsat_infill,
                    pc_subscription_key=creds.pc_subscription_key,
                    water_index_method=water_index_method,
                    hls_harmonize=hls_harmonize,
                    min_corridor_missing_pct=min_corridor_missing_pct,
                    corridor_seed_radius_m=min(15000.0, max(6000.0, float(tinfo.get("half_width_m") or 6000.0))),
                    raster_storage_mode=storage_mode,
                    early_stop_coverage_pct=early_stop_coverage_pct,
                    min_scenes_early_stop=min_scenes_early_stop,
                    target_resolution_m=target_resolution_m,
                    tile_half_width_m=tinfo.get("half_width_m"),
                    stream_target_crs=metric_spec.crs,
                    stream_neg_controls=neg_controls,
                    stream_kernel_radius=kernel_radius,
                    stream_min_area_m2=min_area_m2,
                    sensor_type=sensor_type,
                    exclude_months=cfg.year_defaults.exclude_months,
                    save_stage_rasters=bool(save_stage_rasters),
                )

            if phase_tracker is not None:
                try:
                    phase_tracker[int(yr)] = "downloading"
                except Exception:
                    pass
            if download_semaphore is not None:
                logger.info("[%d] Waiting for provider download slot (semaphore)...", yr)
                download_semaphore.acquire()
                logger.info("[%d] Acquired provider download slot; starting STAC ingestion.", yr)
            try:
                if tile_workers == 1 or len(tiles) == 1:
                    for idx, tinfo in enumerate(tiles, start=1):
                        t_tile = time.perf_counter()
                        out_tile_p, _ = _ingest_tile(tinfo)
                        logger.info("[%d] Tile %d/%d (%s) complete in %.1fs -> %s", yr, idx, len(tiles), tinfo["label"], time.perf_counter() - t_tile, os.path.basename(out_tile_p))
                else:
                    with ThreadPoolExecutor(max_workers=tile_workers) as pool:
                        fut_map = {pool.submit(_ingest_tile, tinfo): (tinfo["label"], time.perf_counter()) for tinfo in tiles}
                        done_cnt = 0
                        for fut in as_completed(fut_map):
                            tlabel, t_sub = fut_map[fut]
                            out_tile_p, _ = fut.result()
                            done_cnt += 1
                            logger.info("[%d] Tile %d/%d (%s) complete in %.1fs -> %s", yr, done_cnt, len(tiles), tlabel, time.perf_counter() - t_sub, os.path.basename(out_tile_p))
            finally:
                if phase_tracker is not None:
                    try:
                        phase_tracker[int(yr)] = "extracting"
                    except Exception:
                        pass
                if download_semaphore is not None:
                    download_semaphore.release()
                    logger.info("[%d] Released provider download slot; proceeding to CPU 9-Step extraction.", yr)
        elif mode == "m2m_download":
            bbox = get_polyline_bbox_wgs84(guide_wgs, buffer_km=buffer_km)
            if phase_tracker is not None:
                try:
                    phase_tracker[int(yr)] = "downloading"
                except Exception:
                    pass
            if download_semaphore is not None:
                logger.info("[%d] Waiting for M2M/CDSE download slot (semaphore)...", yr)
                download_semaphore.acquire()
                logger.info("[%d] Acquired M2M/CDSE download slot; starting imagery fetch.", yr)
            try:
                if creds.has_cdse() and yr >= 2016 and "landsat" not in sensor_type.lower():
                    cdse = CopernicusCDSEClient(
                        username=creds.cdse_username,
                        password=creds.cdse_password,
                        client_id=creds.cdse_client_id,
                        client_secret=creds.cdse_client_secret,
                    )
                    raw_tif = os.path.join(yr_tiles_dir, f"cdse_s2_{yr}_raw.tif")
                    if cdse.fetch_sentinel2_process_api(
                        bbox,
                        w_start,
                        w_end,
                        raw_tif,
                        max_cloud=int(round(cfg.year_defaults.max_cloud_cover_pct)),
                        exclude_months=cfg.year_defaults.exclude_months,
                    ):
                        mask_out = os.path.join(yr_tiles_dir, f"cdse_s2_{yr}_masks.tif")
                        logger.info("[%d] Generating water mask from CDSE Sentinel-2 composite...", yr)
                        compute_water_mask_from_local_raster(
                            raw_tif,
                            mask_out,
                            water_offset=water_offset,
                            water_index_method=water_index_method,
                            raster_storage_mode="compact" if storage_mode == "stream_cleanup" else storage_mode,
                        )
                        if storage_mode == "stream_cleanup":
                            _persist_stream_cleanup_from_tif(
                                mask_out,
                                os.path.join(yr_tiles_dir, f"cdse_s2_{yr}_nogee_polys.geojson"),
                                os.path.join(yr_tiles_dir, f"cdse_s2_{yr}_nogee_stats.json"),
                                label="cdse_s2",
                                year=yr,
                                target_crs=metric_spec.crs,
                                neg_controls=neg_controls,
                                kernel_radius=kernel_radius,
                                min_area_m2=min_area_m2,
                                delete_tif=True,
                            )
                if creds.has_usgs() and (yr < 2016 or "landsat" in sensor_type.lower() or not glob.glob(os.path.join(yr_tiles_dir, "*_masks.tif"))):
                    usgs = USGSM2MClient(creds.usgs_username, creds.usgs_token)
                    scenes = usgs.search_scenes(
                        bbox,
                        w_start,
                        w_end,
                        max_cloud=int(cfg.year_defaults.max_cloud_cover_pct),
                        exclude_months=cfg.year_defaults.exclude_months,
                    )
                    if scenes:
                        usgs.download_bands(scenes[0].get("entityId", ""), os.path.join(yr_tiles_dir, "landsat_bands"))
                    usgs.logout()
            finally:
                if phase_tracker is not None:
                    try:
                        phase_tracker[int(yr)] = "extracting"
                    except Exception:
                        pass
                if download_semaphore is not None:
                    download_semaphore.release()
                    logger.info("[%d] Released M2M/CDSE download slot; proceeding to CPU 9-Step extraction.", yr)
        elif mode == "local_tiles":
            if not os.path.isdir(yr_tiles_dir):
                raise FileNotFoundError(f"local_tiles directory not found: {yr_tiles_dir}")
            raw_tifs = sorted(glob.glob(os.path.join(yr_tiles_dir, "*.tif")))
            logger.info("[%d] Inspecting %d local GeoTIFF(s) in %s", yr, len(raw_tifs), yr_tiles_dir)
            for rt in raw_tifs:
                low = rt.lower()
                if not any(low.endswith(s) for s in ("_s2_masks.tif", "_ls_masks.tif", "_nogee_masks.tif", "_masks.tif")):
                    stem = os.path.splitext(os.path.basename(rt))[0]
                    mask_out = os.path.splitext(rt)[0] + "_masks.tif"
                    poly_out = os.path.join(yr_tiles_dir, f"{stem}_{yr}_nogee_polys.geojson")
                    if storage_mode == "stream_cleanup" and os.path.exists(poly_out):
                        logger.info("[%d] Reusing stream_cleanup cache: %s", yr, os.path.basename(poly_out))
                        continue
                    if not os.path.exists(mask_out):
                        logger.info("[%d] Computing water mask from local raster: %s", yr, os.path.basename(rt))
                        compute_water_mask_from_local_raster(
                            rt,
                            mask_out,
                            water_offset=water_offset,
                            water_index_method=water_index_method,
                            raster_storage_mode="compact" if storage_mode == "stream_cleanup" else storage_mode,
                        )
                    if storage_mode == "stream_cleanup" and os.path.exists(mask_out):
                        _persist_stream_cleanup_from_tif(
                            mask_out,
                            poly_out,
                            os.path.join(yr_tiles_dir, f"{stem}_{yr}_nogee_stats.json"),
                            label=stem,
                            year=yr,
                            target_crs=metric_spec.crs,
                            neg_controls=neg_controls,
                            kernel_radius=kernel_radius,
                            min_area_m2=min_area_m2,
                            delete_tif=True,
                        )

        eff_auto_cal = _normalize_auto_calibrate_mode(auto_calibrate_regimes)
        if geomorphic_regimes is not None and eff_auto_cal == "auto":
            eff_auto_cal = "off"

        rep = run_9step_corridor_pure_python(
            cfg=cfg,
            guide_3857=guide_3857,
            year=yr,
            source_tag=mode.upper(),
            tiles_dir=yr_tiles_dir,
            out_path=target_out,
            dem_path=dem_path,
            use_dem_barrier=use_dem_barrier,
            barrier_relief_m=barrier_relief_m,
            min_area_m2=min_area_m2,
            kernel_radius=kernel_radius,
            write_intermediate_layers=write_intermediate_layers,
            guide_wgs84=guide_wgs,
            metric_crs_mode=metric_crs_mode,
            trim_km=trim_km,
            voronoi_step_m=voronoi_step_m,
            snap_search_dist_m=snap_search_dist_m,
            relief_mode=relief_mode,
            corridor_chunk_km=corridor_chunk_km,
            max_workers=eff_max_workers,
            target_resolution_m=target_resolution_m,
            min_scenes_early_stop=min_scenes_early_stop,
            auto_calibrate_regimes=eff_auto_cal,
            max_chunk_workers=eff_chunk_workers,
            barrier_cache_dir=barrier_cache_dir,
            defer_intermediate_write=defer_seq_inter,
        )
        if defer_seq_inter:
            for lname, (l_geoms, l_recs) in (rep.get("intermediate_layers") or {}).items():
                bucket_g, bucket_r = inter_acc_seq.setdefault(lname, ([], []))
                bucket_g.extend(l_geoms)
                bucket_r.extend(l_recs)
        if export_config_yaml is not None and str(export_config_yaml).strip() and rep.get("calibrated_cfg") is not None:
            exported_cfg_path = save_river_config(rep["calibrated_cfg"], str(export_config_yaml).strip())
            logger.info("Re-exported auto-calibrated RiverConfig YAML -> %s", exported_cfg_path)
        qa_reports[yr] = {
            k: v
            for k, v in rep.items()
            if k not in ("polygon", "left_bank", "right_bank", "centerline", "calibrated_cfg", "intermediate_layers")
        }
        out_crs = rep["metric_crs"]
        utm_cl_len_km = round(DynamicUTMTransformer(out_crs).compute_polyline_utm_length_m(list(rep["centerline"].coords)) / 1000.0, 3)

        selected_dates = _collect_selected_dates_from_tiles_dir(yr_tiles_dir, yr)
        survey_date_str = _compute_epoch_survey_date_str(
            yr,
            cfg.year_defaults.season_start_mm_dd,
            cfg.year_defaults.season_end_mm_dd,
            exclude_months=cfg.year_defaults.exclude_months,
            selected_dates=selected_dates,
        )
        max_hw_uncy_m = max(
            [float(r.corridor_half_width_m) for r in (cfg.geomorphic_regimes or ())] or [float(buffer_km) * 1000.0]
        )
        uncy_m = _estimate_bank_uncertainty_m(
            yr,
            target_resolution_m,
            sensor_type,
            tile_half_width_m=max_hw_uncy_m,
        )
        poly_geom = rep["polygon"]
        poly_geoms.append(poly_geom)
        poly_recs.append({
            "Year": yr, "Date": survey_date_str, "River_ID": cfg.river.id,
            "Source_Mode": mode, "Area_km2": rep["area_utm_km2"],
        })
        lb_geoms.append(rep["left_bank"])
        lb_recs.append({
            "Year": yr, "Bank_Side": "Left", "Date": survey_date_str, "Uncy_m": uncy_m,
            "Length_UTM_km": rep["qa_left"]["utm_len_km"], "Source_Mode": mode,
        })
        rb_geoms.append(rep["right_bank"])
        rb_recs.append({
            "Year": yr, "Bank_Side": "Right", "Date": survey_date_str, "Uncy_m": uncy_m,
            "Length_UTM_km": rep["qa_right"]["utm_len_km"], "Source_Mode": mode,
        })
        cl_geoms.append(rep["centerline"])
        cl_recs.append({"Year": yr, "Date": survey_date_str, "Length_km": utm_cl_len_km, "Source_Mode": mode})

    out_crs_final = qa_reports[years[-1]]["metric_crs"] if years and years[-1] in qa_reports else resolve_corridor_metric_crs(guide_wgs, metric_crs_mode=metric_crs_mode).crs_str
    logger.info("Tool 1.1 writing annual outputs (%d year(s)) -> %s", len(years), target_out)
    write_vector(target_out, poly_geoms, poly_recs, crs=out_crs_final, layer=out_polygon)
    write_vector(target_out, lb_geoms, lb_recs, crs=out_crs_final, layer=out_left_bank)
    write_vector(target_out, rb_geoms, rb_recs, crs=out_crs_final, layer=out_right_bank)
    write_vector(target_out, cl_geoms, cl_recs, crs=out_crs_final, layer=out_centerline)
    if defer_seq_inter:
        for lname in INTERMEDIATE_STEP_LAYERS:
            if lname in inter_acc_seq:
                l_geoms, l_recs = inter_acc_seq[lname]
                if l_geoms:
                    write_vector(target_out, l_geoms, l_recs, crs=out_crs_final, layer=lname)

    return ExtractionResult(
        river_id=cfg.river.id,
        years=years,
        source_mode=mode,
        output_path=target_out,
        left_bank_layer=out_left_bank,
        right_bank_layer=out_right_bank,
        centerline_layer=out_centerline,
        polygon_layer=out_polygon,
        qa_reports=qa_reports,
        tiles_dir=tiles_dir,
        metadata={
            "sensor_type": sensor_type,
            "water_index_method": water_index_method,
            "trim_km": trim_km,
            "metric_crs_mode": metric_crs_mode,
            "metric_crs": out_crs_final,
            "relief_mode": relief_mode,
            "hls_harmonize": hls_harmonize,
            "raster_storage_mode": storage_mode,
            "corridor_chunk_km": corridor_chunk_km,
            "early_stop_coverage_pct": early_stop_coverage_pct,
            "min_scenes_early_stop": min_scenes_early_stop,
            "target_resolution_m": target_resolution_m,
            "max_tile_workers": eff_tile_workers,
            "max_workers": eff_max_workers,
            "parallel_years": wplan.parallel_years,
            "season_start": cfg.year_defaults.season_start_mm_dd,
            "season_end": cfg.year_defaults.season_end_mm_dd,
            "exclude_months": list(cfg.year_defaults.exclude_months),
            "max_cloud_cover_pct": float(cfg.year_defaults.max_cloud_cover_pct),
            "adaptive_otsu_rails": list(cfg.year_defaults.adaptive_otsu_rails),
            "min_channel_clearance_m": float(cfg.spatial_filters.min_channel_clearance_m),
            "exclusion_polygons": cfg.spatial_filters.negative_control_masks_geojson,
            "exported_config_yaml": exported_cfg_path,
        },
    )
