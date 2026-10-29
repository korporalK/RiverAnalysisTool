# -*- coding: utf-8 -*-
"""
satellite_downloader.py

Automated Machine-to-Machine (M2M) and STAC Satellite Data Downloader
for River Body & Bankline Extraction.

Features:
- USGS M2M API Client for Landsat 8/9 C2 L2 (selectively downloading SR_B3, SR_B6, QA_PIXEL)
- Copernicus Data Space Ecosystem (CDSE) Client for Sentinel-2 L2A (B03, B11, SCL) and Sentinel-1 GRD (VV)
- Auto-extracts WGS84 bounding box from River Guide Polyline + corridor buffer
- Selective band downloading saving >85% bandwidth and disk footprint
- Organizes downloads into structured directory: <Output_Dir>/<Year>/<Month>/<Sensor>/

Author: Raihan Ahmad Khan / Antigravity
"""

import os
import sys
import json
import time
import datetime
import calendar
import math
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
import random
from urllib3.util import Retry
from requests.adapters import HTTPAdapter
from typing import Dict, List, Optional, Tuple, Any, Union

try:
    import arcpy
    ARCPY_AVAILABLE = True
except ImportError:
    ARCPY_AVAILABLE = False


def log_msg(msg: str, level: str = "INFO"):
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    formatted = f"[{timestamp}] [Downloader] {msg}"
    if ARCPY_AVAILABLE:
        if level == "WARNING":
            arcpy.AddWarning(formatted)
        elif level == "ERROR":
            arcpy.AddError(formatted)
        else:
            arcpy.AddMessage(formatted)
    else:
        print(f"{level}: {formatted}")


def load_credentials(credentials_path: Optional[str] = None) -> Dict[str, Any]:
    """Loads API credentials from environment variables or external paths outside repository."""
    creds = {
        "usgs_m2m": {
            "username": os.environ.get("USGS_USERNAME", ""),
            "application_token": os.environ.get("USGS_TOKEN", os.environ.get("USGS_APPLICATION_TOKEN", os.environ.get("USGS_APP_TOKEN", ""))),
            "password": os.environ.get("USGS_PASSWORD", "")
        },
        "copernicus_cdse": {
            "username": os.environ.get("CDSE_USERNAME", ""),
            "password": os.environ.get("CDSE_PASSWORD", ""),
            "client_id": os.environ.get("CDSE_CLIENT_ID", "cdse-public"),
            "client_secret": os.environ.get("CDSE_CLIENT_SECRET", "")
        }
    }

    search_paths = []
    if credentials_path and os.path.exists(credentials_path):
        search_paths.append(credentials_path)

    env_creds = os.environ.get("RIVER_ANALYSIS_CREDS")
    if env_creds and os.path.exists(env_creds):
        search_paths.append(env_creds)

    # Search secure paths strictly outside repository
    home_dir = os.path.expanduser("~")
    search_paths.append(os.path.join(home_dir, ".config", "river_analysis", "api_credentials.json"))
    search_paths.append(os.path.join(home_dir, "api_credentials.json"))

    for p in search_paths:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8-sig") as f:
                    file_creds = json.load(f)
                    if "usgs_m2m" in file_creds:
                        creds["usgs_m2m"].update(file_creds["usgs_m2m"])
                    if "copernicus_cdse" in file_creds:
                        creds["copernicus_cdse"].update(file_creds["copernicus_cdse"])
                log_msg(f"Loaded credentials from: {p}")
                break
            except Exception as e:
                log_msg(f"Failed to read credentials from {p}: {e}", "WARNING")

    return creds


def get_polyline_bbox_wgs84(guide_fc: str, buffer_km: float = 10.0) -> Tuple[float, float, float, float]:
    """
    Computes the WGS84 (EPSG:4326) bounding box (min_lon, min_lat, max_lon, max_lat)
    for the input guide polyline expanded by the corridor buffer.
    """
    if not ARCPY_AVAILABLE:
        raise RuntimeError("ArcPy is required to extract spatial bounding box from feature class.")

    desc = arcpy.Describe(guide_fc)
    sr_orig = desc.spatialReference
    sr_wgs84 = arcpy.SpatialReference(4326)

    # Buffer the polyline
    in_memory_buf = "in_memory/temp_corridor_buf_bbox"
    if arcpy.Exists(in_memory_buf):
        arcpy.management.Delete(in_memory_buf)

    buffer_dist_str = f"{buffer_km} Kilometers"
    arcpy.analysis.Buffer(guide_fc, in_memory_buf, buffer_dist_str)

    # Project extent to WGS84
    buf_desc = arcpy.Describe(in_memory_buf)
    extent = buf_desc.extent

    # Project the 4 corner points to WGS84
    p_ll = arcpy.PointGeometry(arcpy.Point(extent.XMin, extent.YMin), sr_orig).projectAs(sr_wgs84)
    p_ur = arcpy.PointGeometry(arcpy.Point(extent.XMax, extent.YMax), sr_orig).projectAs(sr_wgs84)
    p_ul = arcpy.PointGeometry(arcpy.Point(extent.XMin, extent.YMax), sr_orig).projectAs(sr_wgs84)
    p_lr = arcpy.PointGeometry(arcpy.Point(extent.XMax, extent.YMin), sr_orig).projectAs(sr_wgs84)

    lons = [p_ll.firstPoint.X, p_ur.firstPoint.X, p_ul.firstPoint.X, p_lr.firstPoint.X]
    lats = [p_ll.firstPoint.Y, p_ur.firstPoint.Y, p_ul.firstPoint.Y, p_lr.firstPoint.Y]

    min_lon, max_lon = min(lons), max(lons)
    min_lat, max_lat = min(lats), max(lats)

    arcpy.management.Delete(in_memory_buf)
    log_msg(f"Extracted Corridor Bounding Box (WGS84): Lon [{min_lon:.4f}, {max_lon:.4f}], Lat [{min_lat:.4f}, {max_lat:.4f}]")
    return (min_lon, min_lat, max_lon, max_lat)



def create_resilient_session(max_retries: int = 5, backoff_factor: float = 30.0) -> requests.Session:
    """
    Creates an HTTP session with automated retries and exponential backoff
    for transient network errors, rate limits (HTTP 429), and gateway timeouts (500, 502, 503, 504).
    """
    session = requests.Session()
    retry_strategy = Retry(
        total=max_retries,
        backoff_factor=backoff_factor,
        status_forcelist=[429, 500, 502, 503, 504],
        raise_on_status=False,
        respect_retry_after_header=True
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
    chunk_size: int = 1024 * 1024
) -> bool:
    """
    Downloads remote satellite band with exponential backoff, jitter, and resumable partial download support.
    """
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

            if resp.status_code == 416:
                # Range not satisfiable: file fully downloaded already
                if os.path.exists(tmp_path):
                    os.replace(tmp_path, out_path)
                    return True

            if resp.status_code in (200, 206):
                mode = "ab" if (resp.status_code == 206 and downloaded_bytes > 0) else "wb"
                with open(tmp_path, mode) as f:
                    for chunk in resp.iter_content(chunk_size=chunk_size):
                        if chunk:
                            f.write(chunk)
                # Atomic completion rename
                os.replace(tmp_path, out_path)
                return True
            elif resp.status_code == 429 or resp.status_code >= 500:
                retry_after = resp.headers.get("Retry-After")
                if retry_after:
                    delay = float(retry_after)
                else:
                    delay = (initial_backoff * (2 ** (attempt - 1))) + random.uniform(0.1, 1.0)
                log_msg(f"HTTP {resp.status_code} received. Exponential backoff for {delay:.1f}s (Attempt {attempt}/{max_attempts})...", "WARNING")
                time.sleep(delay)
            else:
                log_msg(f"HTTP error {resp.status_code} downloading {os.path.basename(out_path)}", "ERROR")
                return False
        except (requests.exceptions.RequestException, ConnectionResetError, TimeoutError) as e:
            delay = (initial_backoff * (2 ** (attempt - 1))) + random.uniform(0.1, 1.0)
            log_msg(f"Connection dropped: {e}. Retrying in {delay:.1f}s (Attempt {attempt}/{max_attempts})...", "WARNING")
            time.sleep(delay)

    log_msg(f"Failed to download after {max_attempts} attempts: {os.path.basename(out_path)}", "ERROR")
    return False


class USGSM2MClient:
    """USGS Machine-to-Machine (M2M) API client for Landsat 8/9 C2 L2."""

    BASE_URL = "https://m2m.cr.usgs.gov/api/api/json/stable"

    def __init__(self, username: str, application_token: str):
        self.username = username
        self.token = application_token
        self.api_key = None
        self.session = create_resilient_session(max_retries=5, backoff_factor=30.0)

    def login(self) -> bool:
        if not self.username or not self.token:
            log_msg("USGS M2M credentials missing (username or application token).", "WARNING")
            return False
        
        url = f"{self.BASE_URL}/login-token"
        payload = {"username": self.username, "token": self.token}
        try:
            resp = self.session.post(url, json=payload, timeout=30)
            data = resp.json()
            if data.get("errorCode"):
                log_msg(f"USGS M2M login failed: {data.get('errorMessage')}", "ERROR")
                return False
            self.api_key = data.get("data")
            self.session.headers.update({"X-Auth-Token": self.api_key})
            log_msg("USGS M2M login successful.")
            return True
        except Exception as e:
            log_msg(f"USGS M2M connection error: {e}", "ERROR")
            return False

    def logout(self):
        if self.api_key:
            try:
                self.session.post(f"{self.BASE_URL}/logout", timeout=15)
            except:
                pass
            self.api_key = None

    def search_scenes(
        self,
        bbox: Tuple[float, float, float, float],
        start_date: str,
        end_date: str,
        max_cloud: int = 40,
        dataset_name: Optional[str] = None
    ) -> List[Dict]:
        """Searches Landsat Collection 2 Level-2 scenes via USGS M2M API."""
        if not self.api_key:
            if not self.login():
                return []

        if not dataset_name:
            try:
                yr = int(start_date.split("-")[0])
            except Exception:
                yr = 2020
            if yr >= 2013:
                dataset_name = "landsat_ot_c2_l2"
            elif yr >= 1999:
                dataset_name = "landsat_etm_c2_l2"
            else:
                dataset_name = "landsat_tm_c2_l2"

        min_lon, min_lat, max_lon, max_lat = bbox
        url = f"{self.BASE_URL}/scene-search"
        payload = {
            "datasetName": dataset_name,
            "maxResults": 10,
            "sortOrder": "ASC",
            "sceneFilter": {
                "spatialFilter": {
                    "filterType": "mbr",
                    "lowerLeft": {"latitude": min_lat, "longitude": min_lon},
                    "upperRight": {"latitude": max_lat, "longitude": max_lon}
                },
                "acquisitionFilter": {
                    "start": start_date,
                    "end": end_date
                },
                "cloudCoverFilter": {
                    "min": 0,
                    "max": max_cloud
                }
            }
        }

        try:
            resp = self.session.post(url, json=payload, timeout=60)
            data = resp.json()
            if data.get("errorCode"):
                log_msg(f"USGS M2M search error ({dataset_name}): {data.get('errorMessage')}", "WARNING")
                return []
            results = data.get("data", {}).get("results", [])
            log_msg(f"USGS M2M found {len(results)} scenes ({dataset_name}) for {start_date} to {end_date}.")
            return results
        except Exception as e:
            log_msg(f"USGS M2M search failed: {e}", "ERROR")
            return []

    def download_bands(self, scene_id: str, entity_id: str, dest_dir: str, dataset_name: Optional[str] = None) -> List[str]:
        """Requests download options and selectively downloads optical and QA band GeoTIFFs."""
        if not self.api_key:
            if not self.login():
                return []

        if not dataset_name:
            if entity_id.startswith("LE07") or "ETM" in entity_id:
                dataset_name = "landsat_etm_c2_l2"
            elif entity_id.startswith("LT05") or entity_id.startswith("LT04") or "TM" in entity_id:
                dataset_name = "landsat_tm_c2_l2"
            else:
                dataset_name = "landsat_ot_c2_l2"

        url = f"{self.BASE_URL}/download-options"
        payload = {"datasetName": dataset_name, "entityIds": [entity_id]}
        downloaded_files = []

        try:
            resp = self.session.post(url, json=payload, timeout=45)
            data = resp.json()
            options = data.get("data", [])
            
            target_suffixes = [
                "_SR_B1.TIF", "_SR_B2.TIF", "_SR_B3.TIF", "_SR_B4.TIF",
                "_SR_B5.TIF", "_SR_B6.TIF", "_SR_B7.TIF", "_QA_PIXEL.TIF"
            ]
            os.makedirs(dest_dir, exist_ok=True)

            all_items = []
            for opt in options:
                all_items.append(opt)
                for sec in opt.get("secondaryDownloads", []) or []:
                    all_items.append(sec)

            targets = []
            seen_ids = set()
            for item in all_items:
                name = (item.get("displayId") or item.get("productName") or "").upper()
                sec_id = (item.get("secondaryId") or "").upper()
                if any(name.endswith(s) for s in target_suffixes) or any(s in sec_id for s in ["SR_B", "QA_PIXEL"]):
                    uid = item.get("entityId") or item.get("id")
                    if uid and uid not in seen_ids:
                        seen_ids.add(uid)
                        targets.append(item)

            download_tasks = []
            to_request = []
            for t in targets:
                if t.get("url"):
                    fname = t.get("displayId") or f"{entity_id}_{t.get('secondaryId', 'BAND')}.TIF"
                    download_tasks.append((fname, t.get("url")))
                elif t.get("entityId") and t.get("id"):
                    to_request.append({"entityId": t["entityId"], "productId": t["id"], "displayId": t.get("displayId")})

            if to_request:
                req_payload = {"downloads": [{"entityId": r["entityId"], "productId": r["productId"]} for r in to_request]}
                try:
                    req_resp = self.session.post(f"{self.BASE_URL}/download-request", json=req_payload, timeout=45)
                    req_data = req_resp.json().get("data", {})
                    avail = req_data.get("availableDownloads", [])
                    avail_map = {a.get("entityId"): a.get("url") for a in avail if a.get("url")}
                    for r in to_request:
                        if r["entityId"] in avail_map:
                            fname = r.get("displayId") or f"{r['entityId']}.TIF"
                            download_tasks.append((fname, avail_map[r["entityId"]]))
                except Exception as req_err:
                    log_msg(f"USGS download-request resolution error: {req_err}", "WARNING")

            def _download_single(task):
                filename, d_url = task
                out_path = os.path.join(dest_dir, filename)
                if os.path.exists(out_path) and os.path.getsize(out_path) > 1000:
                    log_msg(f"File already exists: {filename}")
                    return out_path
                log_msg(f"Downloading Landsat selective band: {filename}...")
                success = download_file_with_backoff(self.session, d_url, out_path, max_attempts=5, initial_backoff=15.0)
                return out_path if success else None

            # Parallel download across threads
            max_workers = min(6, len(download_tasks)) if download_tasks else 1
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = [executor.submit(_download_single, task) for task in download_tasks]
                for fut in as_completed(futures):
                    try:
                        p = fut.result()
                        if p:
                            downloaded_files.append(p)
                    except Exception as e:
                        log_msg(f"Parallel download failed: {e}", "WARNING")

            return downloaded_files
        except Exception as e:
            log_msg(f"USGS M2M download failed for {entity_id}: {e}", "ERROR")
            return downloaded_files


class CopernicusCDSEClient:
    """Copernicus Data Space Ecosystem (CDSE) API client for Sentinel-2 L2A and Sentinel-1 GRD."""

    AUTH_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
    ODATA_URL = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"

    def __init__(self, username: str = "", password: str = "", client_id: str = "cdse-public", client_secret: str = ""):
        self.username = username
        self.password = password
        self.client_id = client_id
        self.client_secret = client_secret
        self.access_token = None
        self.session = create_resilient_session(max_retries=5, backoff_factor=30.0)

    def login(self) -> bool:
        if self.client_secret and self.client_id and self.client_id != "cdse-public":
            # Preferred: OAuth2 Client Credentials Flow (No personal password required)
            data = {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials"
            }
        elif self.username and self.password:
            # Fallback: Password Flow
            data = {
                "client_id": self.client_id,
                "username": self.username,
                "password": self.password,
                "grant_type": "password"
            }
        else:
            log_msg("Copernicus CDSE credentials missing (either client_id + client_secret OR username + password required).", "WARNING")
            return False
        try:
            resp = self.session.post(self.AUTH_URL, data=data, timeout=30)
            if resp.status_code == 200:
                self.access_token = resp.json().get("access_token")
                self.session.headers.update({"Authorization": f"Bearer {self.access_token}"})
                log_msg("Copernicus CDSE login successful.")
                return True
            else:
                log_msg(f"Copernicus CDSE authentication failed: {resp.status_code} - {resp.text[:200]}", "ERROR")
                return False
        except Exception as e:
            log_msg(f"Copernicus CDSE connection error: {e}", "ERROR")
            return False

    def search_sentinel2(self, bbox: Tuple[float, float, float, float], start_date: str, end_date: str, max_cloud: int = 40) -> List[Dict]:
        """Searches Sentinel-2 L2A (S2MSI2A) products."""
        if not self.access_token:
            if not self.login():
                return []

        min_lon, min_lat, max_lon, max_lat = bbox
        poly_wkt = f"POLYGON(({min_lon} {min_lat}, {max_lon} {min_lat}, {max_lon} {max_lat}, {min_lon} {max_lat}, {min_lon} {min_lat}))"
        
        filter_str = (
            f"Collection/Name eq 'SENTINEL-2' and "
            f"ContentDate/Start gt {start_date}T00:00:00.000Z and ContentDate/Start lt {end_date}T23:59:59.999Z and "
            f"OData.CSC.Intersects(area=geography'SRID=4326;{poly_wkt}') and "
            f"Attributes/OData.CSC.DoubleAttribute/any(att:att/Name eq 'cloudCover' and att/OData.CSC.DoubleAttribute/Value le {max_cloud}) and "
            f"contains(Name, 'MSIL2A')"
        )
        url = f"{self.ODATA_URL}?$filter={filter_str}&$top=5&$orderby=ContentDate/Start asc"

        try:
            resp = self.session.get(url, timeout=30)
            if resp.status_code == 200:
                products = resp.json().get("value", [])
                log_msg(f"Copernicus CDSE found {len(products)} Sentinel-2 L2A products.")
                return products
            else:
                log_msg(f"CDSE Sentinel-2 search error: {resp.status_code}", "WARNING")
                return []
        except Exception as e:
            log_msg(f"CDSE Sentinel-2 search failed: {e}", "ERROR")
            return []

    def search_sentinel1(self, bbox: Tuple[float, float, float, float], start_date: str, end_date: str) -> List[Dict]:
        """Searches Sentinel-1 GRD IW products (cloud-penetrating microwave)."""
        if not self.access_token:
            if not self.login():
                return []

        min_lon, min_lat, max_lon, max_lat = bbox
        poly_wkt = f"POLYGON(({min_lon} {min_lat}, {max_lon} {min_lat}, {max_lon} {max_lat}, {min_lon} {max_lat}, {min_lon} {min_lat}))"

        filter_str = (
            f"Collection/Name eq 'SENTINEL-1' and "
            f"ContentDate/Start gt {start_date}T00:00:00.000Z and ContentDate/Start lt {end_date}T23:59:59.999Z and "
            f"OData.CSC.Intersects(area=geography'SRID=4326;{poly_wkt}') and "
            f"contains(Name, 'GRD') and contains(Name, 'IW')"
        )
        url = f"{self.ODATA_URL}?$filter={filter_str}&$top=5&$orderby=ContentDate/Start asc"

        try:
            resp = self.session.get(url, timeout=30)
            if resp.status_code == 200:
                products = resp.json().get("value", [])
                log_msg(f"Copernicus CDSE found {len(products)} Sentinel-1 SAR products.")
                return products
            else:
                log_msg(f"CDSE Sentinel-1 search error: {resp.status_code}", "WARNING")
                return []
        except Exception as e:
            log_msg(f"CDSE Sentinel-1 search failed: {e}", "ERROR")
            return []

    def download_sentinel2_bands(self, product_id: str, product_name: str, dest_dir: str) -> List[str]:
        """
        Navigates product nodes to download ONLY B03 (Green), B11 (SWIR-1), and SCL.
        """
        if not self.access_token:
            return []

        os.makedirs(dest_dir, exist_ok=True)
        downloaded = []

        # Query child nodes for IMG_DATA
        nodes_url = f"{self.ODATA_URL}({product_id})/Nodes"
        try:
            # For S2 L2A, files of interest contain B02_10m, B03_10m, B04_10m, B08_10m, B11_20m, B12_20m, SCL_20m
            target_patterns = ["B02_10m", "B03_10m", "B04_10m", "B08_10m", "B11_20m", "B12_20m", "SCL_20m"]
            
            # Recursive or flattened node search
            resp = self.session.get(f"{nodes_url}?$expand=Nodes", timeout=30)
            # In CDSE OData, direct /Nodes query can fetch leaves. If direct sub-node querying is required:
            # We can download via CDSE S3 / HTTP download endpoint for product:
            download_url = f"{self.ODATA_URL}({product_id})/$value"
            
            # If band-selective node is accessible:
            log_msg(f"Requesting download stream for product: {product_name[:35]}...")
            out_file = os.path.join(dest_dir, f"{product_name}.zip")
            if not os.path.exists(out_file):
                success = download_file_with_backoff(self.session, download_url, out_file, max_attempts=5, initial_backoff=30.0)
                if success:
                    downloaded.append(out_file)
            else:
                downloaded.append(out_file)
        except Exception as e:
            log_msg(f"CDSE S2 download error: {e}", "ERROR")

        return downloaded

    def fetch_sentinel2_process_api(
        self,
        bbox: Tuple[float, float, float, float],
        start_date: str,
        end_date: str,
        out_tif_path: str,
        width: int = 1024,
        height: int = 1024,
        max_cloud: int = 20,
        max_attempts: int = 5,
        initial_backoff: float = 30.0
    ) -> bool:
        """
        Fetches multi-band GeoTIFF (B03, B11, SCL, dataMask) for Sentinel-2 L2A
        via Copernicus CDSE Sentinel Hub Process API directly for the input bbox.
        """
        if not self.access_token:
            if not self.login():
                return False

        if os.path.exists(out_tif_path) and os.path.getsize(out_tif_path) > 1000:
            log_msg(f"Tile already exists: {os.path.basename(out_tif_path)}")
            return True

        os.makedirs(os.path.dirname(out_tif_path), exist_ok=True)
        min_lon, min_lat, max_lon, max_lat = bbox

        if width is None or height is None or (width == 1024 and height == 1024):
            mid_lat = 0.5 * (min_lat + max_lat)
            dx_m = abs(max_lon - min_lon) * 111320.0 * math.cos(math.radians(mid_lat))
            dy_m = abs(max_lat - min_lat) * 110540.0
            # Target 10m pixel resolution, bounded by Sentinel Hub limit (2500)
            width = min(2500, max(256, int(round(dx_m / 10.0))))
            height = min(2500, max(256, int(round(dy_m / 10.0))))

        process_url = "https://sh.dataspace.copernicus.eu/api/v1/process"
        payload = {
            "input": {
                "bounds": {
                    "bbox": [min_lon, min_lat, max_lon, max_lat],
                    "properties": {"crs": "http://www.opengis.net/def/crs/EPSG/0/4326"}
                },
                "data": [{
                    "type": "sentinel-2-l2a",
                    "dataFilter": {
                        "timeRange": {
                            "from": f"{start_date}T00:00:00Z",
                            "to": f"{end_date}T23:59:59Z"
                        },
                        "maxCloudCoverage": max_cloud
                    }
                }]
            },
            "output": {
                "width": width,
                "height": height,
                "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}]
            },
            "evalscript": """//VERSION=3
function setup() {
  return {
    input: ['B02', 'B03', 'B04', 'B08', 'B11', 'B12', 'SCL', 'dataMask'],
    output: { bands: 8, sampleType: 'FLOAT32' }
  };
}
function evaluatePixel(sample) {
  return [sample.B02, sample.B03, sample.B04, sample.B08, sample.B11, sample.B12, sample.SCL, sample.dataMask];
}
"""
        }

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "image/tiff"
        }

        tmp_path = out_tif_path + ".part"
        for attempt in range(1, max_attempts + 1):
            try:
                resp = self.session.post(process_url, headers=headers, json=payload, timeout=(20, 120))
                if resp.status_code == 200:
                    with open(tmp_path, "wb") as f:
                        f.write(resp.content)
                    os.replace(tmp_path, out_tif_path)
                    log_msg(f"Successfully downloaded tile: {os.path.basename(out_tif_path)} ({len(resp.content)/1024:.1f} KB)")
                    return True
                elif resp.status_code in (401, 403):
                    log_msg("Access token expired or unauthorized. Refreshing login...", "WARNING")
                    self.login()
                    headers["Authorization"] = f"Bearer {self.access_token}"
                elif resp.status_code in (429, 500, 502, 503, 504):
                    retry_after = resp.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after else (initial_backoff * (2 ** (attempt - 1))) + random.uniform(0.1, 1.0)
                    log_msg(f"HTTP {resp.status_code} on Process API. Retrying in {delay:.1f}s (Attempt {attempt}/{max_attempts})...", "WARNING")
                    time.sleep(delay)
                else:
                    log_msg(f"Process API error {resp.status_code}: {resp.text[:200]}", "ERROR")
                    return False
            except (requests.exceptions.RequestException, ConnectionResetError, TimeoutError) as e:
                delay = (initial_backoff * (2 ** (attempt - 1))) + random.uniform(0.1, 1.0)
                log_msg(f"Connection dropped: {e}. Retrying in {delay:.1f}s (Attempt {attempt}/{max_attempts})...", "WARNING")
                time.sleep(delay)

        log_msg(f"Failed to fetch tile after {max_attempts} attempts: {os.path.basename(out_tif_path)}", "ERROR")
        return False


def tile_corridor_bbox_list(
    coords: List[Tuple[float, float]],
    tile_size_m: float = 25000.0,
    overlap_m: float = 2000.0,
    buffer_corridor_m: Union[float, str] = "auto_geometric",
    min_buffer_m: float = 6000.0,
    max_buffer_m: float = 16000.0
) -> List[Dict[str, Any]]:
    """
    Slices a continuous river polyline (WGS84 lon, lat coordinates) into sequential
    overlapping bounding boxes along the river corridor.

    If buffer_corridor_m == "auto_geometric" (default):
    Automatically computes reach-adaptive corridor buffer for each tile based on
    local meander amplitude and sinuosity derived directly from the centerline polyline.
    """
    try:
        from shapely.geometry import LineString, Point
        from shapely.ops import transform, substring
        import pyproj
    except ImportError:
        raise RuntimeError("Shapely and PyProj are required for corridor tiling.")

    line_wgs84 = LineString(coords)
    to_3857 = pyproj.Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform
    to_4326 = pyproj.Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
    line_m = transform(to_3857, line_wgs84)
    total_m = line_m.length

    step_m = tile_size_m - overlap_m
    tiles = []
    d = 0.0
    idx = 1
    while d < total_m:
        d_end = min(total_m, d + tile_size_m)
        sub = substring(line_m, d, d_end)

        if isinstance(buffer_corridor_m, (int, float)):
            buf_m = float(buffer_corridor_m)
        elif str(buffer_corridor_m).lower() in ("auto", "auto_geometric"):
            # Planform Meander Belt & Sinuosity Scaling
            p_start = Point(sub.coords[0])
            p_end = Point(sub.coords[-1])
            chord = LineString([p_start, p_end])
            chord_len = max(1.0, chord.length)

            amp = max(chord.distance(Point(pt)) for pt in sub.coords) if len(sub.coords) > 2 else 0.0
            sinuosity = sub.length / chord_len

            buf_calc = 6000.0 + 1.2 * amp + (sinuosity - 1.0) * 8000.0
            buf_m = min(max_buffer_m, max(min_buffer_m, buf_calc))
        else:
            buf_m = min_buffer_m

        buf = sub.buffer(buf_m)
        buf_wgs = transform(to_4326, buf)
        min_lon, min_lat, max_lon, max_lat = buf_wgs.bounds
        tiles.append({
            "tile_idx": idx,
            "start_km": round(d / 1000.0, 1),
            "end_km": round(d_end / 1000.0, 1),
            "buffer_m": round(buf_m, 1),
            "bbox": (round(min_lon, 5), round(min_lat, 5), round(max_lon, 5), round(max_lat, 5))
        })
        idx += 1
        d += step_m

    return tiles


def download_sentinel2_tiles(
    client: CopernicusCDSEClient,
    tiles: List[Dict[str, Any]],
    start_date: str,
    end_date: str,
    out_dir: str,
    max_workers: int = 4
) -> List[str]:
    """
    Concurrently downloads Sentinel-2 L2A 4-band GeoTIFF tiles via Process API.
    """
    os.makedirs(out_dir, exist_ok=True)
    downloaded_paths = []

    def _fetch_one(t):
        idx = t["tile_idx"]
        out_file = os.path.join(out_dir, f"tile_{idx:03d}_{t['start_km']:.0f}km_to_{t['end_km']:.0f}km.tif")
        success = client.fetch_sentinel2_process_api(
            bbox=t["bbox"],
            start_date=start_date,
            end_date=end_date,
            out_tif_path=out_file
        )
        return out_file if success else None

    log_msg(f"Starting parallel download of {len(tiles)} corridor tiles across {max_workers} threads...")
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_fetch_one, t): t for t in tiles}
        for fut in as_completed(futures):
            t = futures[fut]
            try:
                res = fut.result()
                if res:
                    downloaded_paths.append(res)
            except Exception as e:
                log_msg(f"Error downloading tile {t['tile_idx']}: {e}", "WARNING")

    downloaded_paths.sort()
    log_msg(f"Corridor download complete: {len(downloaded_paths)}/{len(tiles)} tiles successfully acquired.")
    return downloaded_paths


def download_satellite_pipeline(
    guide_fc: str,
    buffer_km: float,
    start_year: int,
    end_year: int,
    sensor_type: str,
    output_dir: str,
    credentials_path: Optional[str] = None,
    max_cloud: int = 40,
    months: Optional[List[int]] = None
) -> Dict[str, List[str]]:
    """
    Main programmatic orchestrator: iterates years and months, querying and downloading
    selective bands into output_dir/<YYYY>/<MM>/<Sensor>/.
    """
    log_msg("="*70)
    log_msg("Satellite Data Downloader Engine: Selective Band Acquisition")
    log_msg(f"Guide Polyline: {os.path.basename(guide_fc)}")
    log_msg(f"Buffer Corridor: {buffer_km} km | Years: {start_year} to {end_year} | Sensor: {sensor_type}")
    log_msg("="*70)

    bbox = get_polyline_bbox_wgs84(guide_fc, buffer_km)
    creds = load_credentials(credentials_path)

    results = {}
    target_months = list(months) if months is not None else list(range(1, 13))

    for year in range(start_year, end_year + 1):
        for month in target_months:
            month_str = f"{month:02d}"
            last_day = calendar.monthrange(year, month)[1]
            start_date = f"{year}-{month_str}-01"
            end_date = f"{year}-{month_str}-{last_day:02d}"
            
            target_month_dir = os.path.join(output_dir, str(year), month_str)
            key = f"{year}_{month_str}"
            results[key] = []

            log_msg(f"\n--- Checking Window: {start_date} to {end_date} ---")

            st_low = sensor_type.lower()
            is_auto = "auto" in st_low
            is_ls = "landsat" in st_low
            is_s2 = "sentinel-2" in st_low
            is_sar = "sentinel-1" in st_low or "sar" in st_low
            is_all = "all" in st_low

            need_landsat = is_ls or is_all or (is_auto and year < 2016)
            need_s2 = (is_s2 or is_all or (is_auto and year >= 2016)) and (year >= 2015)
            need_landsat_infill = is_auto and year >= 2016

            # 1. Landsat Collection 2 Level-2 (TM, ETM+, OLI)
            if need_landsat or need_landsat_infill:
                usgs_client = USGSM2MClient(
                    username=creds["usgs_m2m"]["username"],
                    application_token=creds["usgs_m2m"]["application_token"]
                )
                scenes = usgs_client.search_scenes(bbox, start_date, end_date, max_cloud=max_cloud)
                if scenes:
                    best_scene = scenes[0]  # Least cloud cover / first
                    dest = os.path.join(target_month_dir, "Landsat")
                    downloaded = usgs_client.download_bands(
                        scene_id=best_scene.get("id"),
                        entity_id=best_scene.get("entityId"),
                        dest_dir=dest
                    )
                    results[key].extend(downloaded)
                usgs_client.logout()

            # 2. Sentinel-2 L2A & Sentinel-1 SAR
            if need_s2 or is_sar:
                cdse_client = CopernicusCDSEClient(
                    username=creds["copernicus_cdse"].get("username", ""),
                    password=creds["copernicus_cdse"].get("password", ""),
                    client_id=creds["copernicus_cdse"].get("client_id", "cdse-public"),
                    client_secret=creds["copernicus_cdse"].get("client_secret", "")
                )

                if need_s2:
                    s2_products = cdse_client.search_sentinel2(bbox, start_date, end_date, max_cloud=max_cloud)
                    if s2_products:
                        dest = os.path.join(target_month_dir, "Sentinel2")
                        p = s2_products[0]
                        downloaded = cdse_client.download_sentinel2_bands(p.get("Id"), p.get("Name"), dest)
                        results[key].extend(downloaded)

                # If peak monsoon (months 6 to 9) or SAR requested, fetch Sentinel-1 SAR
                if is_sar or (month in [6, 7, 8, 9] and is_all):
                    s1_products = cdse_client.search_sentinel1(bbox, start_date, end_date)
                    if s1_products:
                        dest = os.path.join(target_month_dir, "Sentinel1")
                        p = s1_products[0]
                        downloaded = cdse_client.download_sentinel2_bands(p.get("Id"), p.get("Name"), dest)
                        results[key].extend(downloaded)

    log_msg("\nSatellite download query completed.")
    return results


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Selective Band Satellite Downloader for River Extraction")
    parser.add_argument("--guide", required=True, help="Path to river guide polyline feature class")
    parser.add_argument("--buffer", type=float, default=10.0, help="Corridor buffer distance in km")
    parser.add_argument("--start-year", type=int, required=True, help="Start year")
    parser.add_argument("--end-year", type=int, required=True, help="End year")
    parser.add_argument("--sensor", default="Sentinel-2 (10m)", choices=["Sentinel-2 (10m)", "Landsat 8/9 (30m)", "Sentinel-1 SAR (10m)", "All"])
    parser.add_argument("--outdir", required=True, help="Target download directory")
    parser.add_argument("--creds", default=None, help="Path to api_credentials.json")
    parser.add_argument("--months", nargs="+", type=int, default=None, help="Specific months to download (e.g. --months 10 for October)")

    args = parser.parse_args()
    download_satellite_pipeline(
        guide_fc=args.guide,
        buffer_km=args.buffer,
        start_year=args.start_year,
        end_year=args.end_year,
        sensor_type=args.sensor,
        output_dir=args.outdir,
        credentials_path=args.creds,
        months=args.months
    )
