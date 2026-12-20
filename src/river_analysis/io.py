# -*- coding: utf-8 -*-
"""
river_analysis.io
=================

100% open-source vector & table I/O via `osgeo.ogr`/`osgeo.osr`, `shapely`,
`pyproj`, and `pandas` (supports GeoPackage `.gpkg`, GeoJSON `.geojson`,
Shapefile `.shp`, OpenFileGDB `.gdb`, CSV, JSON; ZERO `arcpy`).
"""

from __future__ import annotations

import datetime
import logging
import math
import os
import re
import shutil
import tempfile
import uuid
import warnings
import zipfile
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
import pyproj
from osgeo import gdal, ogr, osr
from shapely import wkb as shapely_wkb
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPoint,
    MultiPolygon,
    Point,
    Polygon,
)
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as shapely_transform

gdal.UseExceptions()
ogr.UseExceptions()

logger = logging.getLogger(__name__)

_LINEAR_UNIT_FACTORS: Dict[str, float] = {
    "m": 1.0,
    "meter": 1.0,
    "meters": 1.0,
    "metre": 1.0,
    "metres": 1.0,
    "km": 1000.0,
    "kilometer": 1000.0,
    "kilometers": 1000.0,
    "kilometre": 1000.0,
    "kilometres": 1000.0,
    "ft": 0.3048,
    "foot": 0.3048,
    "feet": 0.3048,
    "mi": 1609.344,
    "mile": 1609.344,
    "miles": 1609.344,
}


@dataclass
class VectorLayer:
    """In-memory representation of a vector feature layer."""

    geometries: List[Optional[BaseGeometry]]
    records: List[Dict[str, Any]]
    crs: pyproj.CRS
    layer_name: str = ""
    geom_type: str = "Unknown"

    def __len__(self) -> int:
        return len(self.geometries)

    @property
    def epsg(self) -> Optional[int]:
        try:
            code = self.crs.to_epsg()
            return int(code) if code else None
        except Exception:
            return None

    @property
    def is_projected(self) -> bool:
        return bool(self.crs and self.crs.is_projected)

    def to_dataframe(self, include_geometry: bool = True) -> pd.DataFrame:
        df = pd.DataFrame(self.records) if self.records else pd.DataFrame(index=range(len(self.geometries)))
        if include_geometry:
            df = df.copy()
            df["geometry"] = self.geometries
        return df


def split_vector_target(
    path: str, layer: Optional[str] = None
) -> Tuple[str, Optional[str], str]:
    """
    Splits a dataset path (and optional `layer`) into `(container_path, layer_name, driver_name)`.
    Supports:
      - `path/to/data.gdb/layer_name` or `(path/to/data.gdb, layer_name)`
      - `path/to/data.gpkg|layername=layer_name` or `path/to/data.gpkg/layer_name` or `(path/to/data.gpkg, layer_name)`
      - `path/to/data.sqlite/layer_name` or `.spatialite`
      - `path/to/data.shp` (and zipped shapefiles `.zip` / `.shp.zip` via `/vsizip/`)
      - `path/to/data.geojson` / `.json`
      - `path/to/data.fgb` (FlatGeobuf)
      - `path/to/data.kml` / `.kmz` (KML / KMZ)
      - `path/to/data.parquet` / `.geoparquet` (GeoParquet)
      - `path/to/data.gml`, `.gpx`, `.tab`, `.dxf`, `.csv`, `.tsv`, `.xlsx`
    """
    raw = str(path).strip()
    if "|layername=" in raw:
        base, lyr = raw.split("|layername=", 1)
        raw = base.strip()
        layer = layer or lyr.strip()

    norm = raw.replace("\\", "/")

    # Multi-layer containers with optional /layer suffix
    for pattern, drv in (
        (r"(.+?\.gdb)(?:/(.*))?$", "OpenFileGDB"),
        (r"(.+?\.gpkg)(?:/(.*))?$", "GPKG"),
        (r"(.+?\.(?:sqlite|spatialite))(?:/(.*))?$", "SQLite"),
    ):
        m = re.search(pattern, norm, flags=re.IGNORECASE)
        if m:
            container = os.path.normpath(m.group(1))
            lyr_part = (m.group(2) or "").strip("/") or layer
            if drv == "GPKG" and lyr_part and lyr_part.lower().startswith("main.") and len(lyr_part) > 5:
                # ArcGIS Pro GeoPackage catalog paths often use `main.<layer>` SQLite schema prefix
                lyr_part = lyr_part[5:]
            return container, lyr_part, drv

    low = norm.lower()
    if low.startswith("/vsizip/"):
        return norm, layer, ""

    if low.endswith(".zip"):
        abs_zip = os.path.abspath(raw).replace("\\", "/")
        vsi_path = f"/vsizip/{abs_zip}"
        if os.path.isfile(raw):
            try:
                with zipfile.ZipFile(raw, "r") as zf:
                    for member in zf.namelist():
                        m_low = member.lower()
                        if m_low.endswith((".shp", ".geojson", ".fgb", ".kml", ".gml", ".gpx")):
                            vsi_path = f"/vsizip/{abs_zip}/{member.lstrip('/')}"
                            break
            except zipfile.BadZipFile:
                pass
        return vsi_path, layer, ""

    if low.endswith(".kmz"):
        abs_kmz = os.path.abspath(raw).replace("\\", "/")
        return f"/vsizip/{abs_kmz}", layer, "KML"

    ext = os.path.splitext(norm)[1].lower()
    ext_map = {
        ".shp": "ESRI Shapefile",
        ".geojson": "GeoJSON",
        ".json": "GeoJSON",
        ".fgb": "FlatGeobuf",
        ".kml": "KML",
        ".parquet": "Parquet",
        ".geoparquet": "Parquet",
        ".gml": "GML",
        ".gpx": "GPX",
        ".tab": "MapInfo File",
        ".dxf": "DXF",
        ".csv": "CSV",
        ".tsv": "CSV",
        ".xlsx": "XLSX",
    }
    if ext in ext_map:
        default_lyr = layer or os.path.splitext(os.path.basename(raw))[0] if ext == ".shp" else layer
        return os.path.normpath(raw), default_lyr, ext_map[ext]

    raise ValueError(f"Unsupported vector/table path format: {path!r}")


def _coerce_pyproj_crs(crs: Union[None, int, str, pyproj.CRS, osr.SpatialReference]) -> pyproj.CRS:
    if crs is None:
        return pyproj.CRS("EPSG:4326")
    if isinstance(crs, pyproj.CRS):
        return crs
    if isinstance(crs, osr.SpatialReference):
        srs_copy = crs.Clone()
        try:
            srs_copy.AutoIdentifyEPSG()
            code = srs_copy.GetAuthorityCode(None)
            if code:
                return pyproj.CRS.from_epsg(int(code))
        except Exception:
            pass
        return pyproj.CRS.from_wkt(srs_copy.ExportToWkt())
    if isinstance(crs, int):
        return pyproj.CRS.from_epsg(crs)
    s = str(crs).strip()
    if s.isdigit():
        return pyproj.CRS.from_epsg(int(s))
    return pyproj.CRS.from_user_input(s)


_ARCGIS_PROJ_FALLBACK_DIR = r"C:\Program Files\ArcGIS\Pro\Resources\pedata\gdaldata"
_PROJ_ENV_LOCKED_FALLBACK = False


def _ensure_compatible_proj_data() -> Optional[str]:
    """
    On Windows environments where GDAL >= 3.10 coexists with an older ``proj.db``
    (e.g. PostGIS or conda ``DATABASE.LAYOUT.VERSION.MINOR = 2``), auto-switches
    ``PROJ_DATA``/``PROJ_LIB`` to ArcGIS Pro's ``pedata\\gdaldata`` directory if present.
    """
    global _PROJ_ENV_LOCKED_FALLBACK
    if _PROJ_ENV_LOCKED_FALLBACK and os.path.isdir(_ARCGIS_PROJ_FALLBACK_DIR):
        os.environ["PROJ_DATA"] = _ARCGIS_PROJ_FALLBACK_DIR
        os.environ["PROJ_LIB"] = _ARCGIS_PROJ_FALLBACK_DIR
        return _ARCGIS_PROJ_FALLBACK_DIR

    try:
        test_srs = osr.SpatialReference()
        err = test_srs.ImportFromEPSG(4326)
        if err == 0 and test_srs.ExportToWkt():
            return None
    except Exception:
        pass

    if os.path.isdir(_ARCGIS_PROJ_FALLBACK_DIR):
        try:
            os.environ["PROJ_DATA"] = _ARCGIS_PROJ_FALLBACK_DIR
            os.environ["PROJ_LIB"] = _ARCGIS_PROJ_FALLBACK_DIR
            try:
                osr.SetPROJSearchPaths([_ARCGIS_PROJ_FALLBACK_DIR])
            except Exception:
                pass
            _PROJ_ENV_LOCKED_FALLBACK = True
            return _ARCGIS_PROJ_FALLBACK_DIR
        except Exception:
            pass
    return None


def _pyproj_to_osr(crs: pyproj.CRS) -> osr.SpatialReference:
    srs = osr.SpatialReference()
    epsg = crs.to_epsg()

    def _import_into(target_srs: osr.SpatialReference) -> None:
        if epsg:
            rc = target_srs.ImportFromEPSG(int(epsg))
            if rc != 0:
                target_srs.ImportFromWkt(crs.to_wkt())
        else:
            target_srs.ImportFromWkt(crs.to_wkt())

    try:
        _import_into(srs)
    except RuntimeError as exc:
        msg = str(exc)
        if "DATABASE.LAYOUT.VERSION" in msg or "proj.db" in msg.lower():
            fallback = _ensure_compatible_proj_data()
            if fallback is not None:
                srs = osr.SpatialReference()
                try:
                    _import_into(srs)
                except RuntimeError:
                    srs = osr.SpatialReference()
                    srs.ImportFromWkt(crs.to_wkt())
            else:
                srs = osr.SpatialReference()
                srs.ImportFromWkt(crs.to_wkt())
        else:
            raise
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def _open_ogr_ds(container: str, driver_name: str, update: bool = False):
    flags = gdal.OF_VECTOR | (gdal.OF_UPDATE if update else gdal.OF_READONLY)
    if not driver_name:
        drivers = None
    elif driver_name == "KML":
        drivers = ["KML", "LIBKML"]
    else:
        drivers = [driver_name]
    try:
        ds = gdal.OpenEx(container, flags, allowed_drivers=drivers) if drivers else gdal.OpenEx(container, flags)
    except RuntimeError:
        ds = None
    if ds is None and driver_name == "KML":
        try:
            ds = gdal.OpenEx(container, flags)
        except RuntimeError:
            ds = None
    if ds is None and not update and driver_name == "OpenFileGDB" and os.path.isdir(container):
        try:
            ds = gdal.OpenEx(container, gdal.OF_VECTOR | gdal.OF_UPDATE, allowed_drivers=["OpenFileGDB"])
        except RuntimeError:
            ds = None
    if ds is None:
        raise RuntimeError(f"Failed to open {driver_name or 'vector'} datasource: {container}")
    return ds


def _force_2d_geometry(geom: Optional[BaseGeometry]) -> Optional[BaseGeometry]:
    """Strips Z/M dimensions so downstream 2D planar geometry ops stay deterministic."""
    if geom is None or geom.is_empty:
        return geom
    try:
        from shapely import force_2d as _shp_force_2d

        if getattr(geom, "has_z", False) or getattr(geom, "has_m", False):
            return _shp_force_2d(geom)
        return geom
    except Exception:
        if getattr(geom, "has_z", False):
            return shapely_transform(lambda x, y, *_: (x, y), geom)
        return geom


def list_layers(path: str) -> List[str]:
    """Lists layer names inside a `.gpkg`, `.gdb`, `.shp`, or `.geojson` file."""
    container, _, driver_name = split_vector_target(path)
    if not os.path.exists(container):
        return []
    ds = _open_ogr_ds(container, driver_name, update=False)
    try:
        return [ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount())]
    finally:
        ds = None


def _resolve_ogr_layer(ds: Any, lyr_name: Optional[str], container: str, driver_name: str):
    """Finds an OGR layer, handling ArcGIS `main.` GeoPackage prefixes and clear errors."""
    if not lyr_name:
        if ds.GetLayerCount() == 0:
            raise RuntimeError(f"Datasource contains no layers: {container}")
        return ds.GetLayerByIndex(0)

    lyr = ds.GetLayerByName(lyr_name)
    if lyr is None and driver_name == "GPKG" and lyr_name.lower().startswith("main.") and len(lyr_name) > 5:
        stripped = lyr_name[5:]
        lyr = ds.GetLayerByName(stripped)
    if lyr is None:
        avail = [ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount())]
        raise RuntimeError(
            f"Layer {lyr_name!r} not found in {container}. Available layers: {avail}"
        )
    return lyr


def get_crs(path: str, layer: Optional[str] = None) -> pyproj.CRS:
    """Returns the `pyproj.CRS` of a vector dataset/layer."""
    container, lyr_name, driver_name = split_vector_target(path, layer=layer)
    ds = _open_ogr_ds(container, driver_name, update=False)
    try:
        lyr = _resolve_ogr_layer(ds, lyr_name, container, driver_name)
        srs = lyr.GetSpatialRef()
        if srs is None:
            return pyproj.CRS("EPSG:4326")
        return _coerce_pyproj_crs(srs)
    finally:
        ds = None


def reproject_geometries(
    geometries: Sequence[Optional[BaseGeometry]],
    src_crs: Union[int, str, pyproj.CRS],
    dst_crs: Union[int, str, pyproj.CRS],
) -> List[Optional[BaseGeometry]]:
    """Reprojects a sequence of Shapely geometries from `src_crs` to `dst_crs`."""
    c_src = _coerce_pyproj_crs(src_crs)
    c_dst = _coerce_pyproj_crs(dst_crs)
    if c_src == c_dst:
        return list(geometries)
    tf = pyproj.Transformer.from_crs(c_src, c_dst, always_xy=True).transform
    return [shapely_transform(tf, g) if (g is not None and not g.is_empty) else g for g in geometries]


def read_vector(
    path: str,
    layer: Optional[str] = None,
    target_crs: Optional[Union[int, str, pyproj.CRS]] = None,
    where: Optional[str] = None,
    force_2d: bool = True,
) -> VectorLayer:
    """
    Reads a vector layer from `.gpkg`, `.gdb`, `.shp`, `.geojson`, `.fgb`,
    `.kml`/`.kmz`, `.parquet`, `.gml`, `.gpx`, `.sqlite`, or `/vsizip/` `.zip`
    into a `VectorLayer`.
    """
    container, lyr_name, driver_name = split_vector_target(path, layer=layer)
    logger.debug("Reading vector layer=%r from %s (%s)", lyr_name, container, driver_name)
    ds = _open_ogr_ds(container, driver_name, update=False)
    try:
        lyr = _resolve_ogr_layer(ds, lyr_name, container, driver_name)
        if where:
            lyr.SetAttributeFilter(where)
        srs = lyr.GetSpatialRef()
        src_crs = _coerce_pyproj_crs(srs) if srs is not None else pyproj.CRS("EPSG:4326")
        defn = lyr.GetLayerDefn()
        field_names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        gtype_name = ogr.GeometryTypeToName(lyr.GetGeomType()) or "Unknown"
        actual_name = lyr.GetName() or (lyr_name or "")

        geoms: List[Optional[BaseGeometry]] = []
        records: List[Dict[str, Any]] = []

        lyr.ResetReading()
        for feat in lyr:
            gref = feat.GetGeometryRef()
            shp = shapely_wkb.loads(bytes(gref.ExportToWkb())) if gref is not None else None
            if force_2d and shp is not None:
                shp = _force_2d_geometry(shp)
            geoms.append(shp)
            rec = {fn: feat.GetField(fn) for fn in field_names}
            records.append(rec)
    finally:
        ds = None

    out_crs = src_crs
    if target_crs is not None:
        dst_crs = _coerce_pyproj_crs(target_crs)
        if dst_crs != src_crs:
            geoms = reproject_geometries(geoms, src_crs, dst_crs)
            out_crs = dst_crs

    return VectorLayer(
        geometries=geoms,
        records=records,
        crs=out_crs,
        layer_name=actual_name,
        geom_type=gtype_name,
    )


def _infer_ogr_geom_type(geoms: Sequence[Optional[BaseGeometry]], geom_type: Optional[str] = None) -> int:
    if geom_type:
        t = geom_type.strip().upper()
        if "LINE" in t:
            return ogr.wkbMultiLineString
        if "POLYGON" in t:
            return ogr.wkbMultiPolygon
        if "POINT" in t:
            return ogr.wkbPoint
        if "NONE" in t or "TABLE" in t:
            return ogr.wkbNone

    for g in geoms:
        if g is None or g.is_empty:
            continue
        gt = g.geom_type
        if gt in ("LineString", "MultiLineString"):
            return ogr.wkbMultiLineString
        if gt in ("Polygon", "MultiPolygon"):
            return ogr.wkbMultiPolygon
        if gt in ("Point", "MultiPoint"):
            return ogr.wkbMultiPoint if gt == "MultiPoint" else ogr.wkbPoint
    return ogr.wkbUnknown


def _coerce_ogr_geometry(shp: Optional[BaseGeometry], target_wkb: int) -> Optional[ogr.Geometry]:
    if shp is None or shp.is_empty:
        return None
    if isinstance(shp, GeometryCollection):
        if target_wkb in (ogr.wkbPolygon, ogr.wkbMultiPolygon, ogr.wkbPolygon25D, ogr.wkbMultiPolygon25D):
            poly_parts: List[Polygon] = []
            for sub in shp.geoms:
                if isinstance(sub, Polygon) and not sub.is_empty:
                    poly_parts.append(sub)
                elif isinstance(sub, MultiPolygon):
                    poly_parts.extend(p for p in sub.geoms if not p.is_empty)
            if not poly_parts:
                return None
            shp = MultiPolygon(poly_parts)
        elif target_wkb in (ogr.wkbLineString, ogr.wkbMultiLineString, ogr.wkbLineString25D, ogr.wkbMultiLineString25D):
            line_parts: List[LineString] = []
            for sub in shp.geoms:
                if isinstance(sub, LineString) and not sub.is_empty:
                    line_parts.append(sub)
                elif isinstance(sub, MultiLineString):
                    line_parts.extend(l for l in sub.geoms if not l.is_empty)
            if not line_parts:
                return None
            shp = MultiLineString(line_parts)
        elif target_wkb in (ogr.wkbPoint, ogr.wkbMultiPoint, ogr.wkbPoint25D, ogr.wkbMultiPoint25D):
            pt_parts: List[Point] = []
            for sub in shp.geoms:
                if isinstance(sub, Point) and not sub.is_empty:
                    pt_parts.append(sub)
                elif isinstance(sub, MultiPoint):
                    pt_parts.extend(p for p in sub.geoms if not p.is_empty)
            if not pt_parts:
                return None
            shp = pt_parts[0] if (target_wkb in (ogr.wkbPoint, ogr.wkbPoint25D) and len(pt_parts) == 1) else MultiPoint(pt_parts)
    if target_wkb in (ogr.wkbMultiLineString, ogr.wkbMultiLineString25D) and isinstance(shp, LineString):
        shp = MultiLineString([shp])
    elif target_wkb in (ogr.wkbMultiPolygon, ogr.wkbMultiPolygon25D) and isinstance(shp, Polygon):
        shp = MultiPolygon([shp])
    elif target_wkb in (ogr.wkbMultiPoint, ogr.wkbMultiPoint25D) and isinstance(shp, Point):
        shp = MultiPoint([shp])
    return ogr.CreateGeometryFromWkb(shp.wkb)


def _infer_ogr_field_type(values: Sequence[Any]) -> int:
    has_non_null = False
    all_bool = True
    all_int = True
    any_big_int = False
    all_num = True
    all_date = True
    for v in values:
        if v is None or (isinstance(v, (float, np.floating)) and math.isnan(float(v))):
            continue
        has_non_null = True
        if isinstance(v, bool):
            all_int = False
            all_date = False
        elif isinstance(v, (int, np.integer)):
            all_bool = False
            all_date = False
            if abs(int(v)) > 2_000_000_000:
                any_big_int = True
        elif isinstance(v, (float, np.floating)):
            all_bool = False
            all_int = False
            all_date = False
        elif isinstance(v, (datetime.datetime, datetime.date)):
            all_bool = False
            all_int = False
            all_num = False
        else:
            return ogr.OFTString
    if not has_non_null:
        return ogr.OFTString
    if all_bool:
        return ogr.OFTInteger
    if all_int:
        return ogr.OFTInteger64 if any_big_int else ogr.OFTInteger
    if all_num:
        return ogr.OFTReal
    if all_date:
        return ogr.OFTDateTime
    return ogr.OFTString


def validate_field_count_for_format(target_path: str, total_fields: int, context: str = "") -> None:
    """
    Validates that `total_fields` fits safely within the target vector format's
    attribute-column limit before creating or replacing any layer.
    """
    _, _, driver_name = split_vector_target(target_path)
    ctx_prefix = f"[{context}] " if context else ""
    if driver_name == "GPKG" and total_fields > 1950:
        raise ValueError(
            f"{ctx_prefix}Output requires {total_fields} attribute columns, exceeding the safe "
            "GeoPackage/SQLite limit (1950 columns; hard limit 2000). "
            "Switch period_mode to 'Consecutive' or pass a smaller 'Custom' list of period_combinations "
            "(or use FileGDB .gdb / FlatGeobuf .fgb for wide tables)."
        )
    if driver_name == "ESRI Shapefile" and total_fields > 250:
        raise ValueError(
            f"{ctx_prefix}Output requires {total_fields} attribute columns, exceeding the safe "
            "ESRI Shapefile DBF limit (250 columns; hard limit 255). "
            "Switch period_mode to 'Consecutive' or pass a smaller 'Custom' list of period_combinations, "
            "or write to GeoPackage (.gpkg) / FileGDB (.gdb)."
        )


_SINGLE_FILE_WRITABLE_DRIVERS = (
    "ESRI Shapefile",
    "GeoJSON",
    "FlatGeobuf",
    "KML",
    "Parquet",
    "GML",
    "GPX",
    "MapInfo File",
    "DXF",
)
_MULTI_LAYER_CONTAINERS = ("GPKG", "OpenFileGDB", "SQLite")


def _resolve_writable_ogr_driver(driver_name: str):
    candidates = ("KML", "LIBKML") if driver_name == "KML" else (driver_name,)
    for cand in candidates:
        drv = ogr.GetDriverByName(cand)
        if drv is not None:
            return drv
    return None


def _remove_single_file_dataset(path: str, driver_name: str) -> None:
    if driver_name == "ESRI Shapefile":
        stem = os.path.splitext(path)[0]
        for ext in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx", ".shp.xml"):
            if os.path.exists(stem + ext):
                os.remove(stem + ext)
    elif os.path.isdir(path):
        shutil.rmtree(path)
    elif os.path.exists(path):
        os.remove(path)


def _ensure_container(container: str, driver_name: str, overwrite: bool = True) -> None:
    parent = os.path.dirname(os.path.abspath(container))
    if parent:
        os.makedirs(parent, exist_ok=True)
    if driver_name in _SINGLE_FILE_WRITABLE_DRIVERS:
        if os.path.exists(container) and not overwrite:
            raise FileExistsError(f"Output file already exists: {container}")
        return

    if not os.path.exists(container):
        drv = _resolve_writable_ogr_driver(driver_name)
        if drv is None:
            raise RuntimeError(f"GDAL/OGR driver not available: {driver_name}")
        ds = drv.CreateDataSource(container)
        if ds is None:
            raise RuntimeError(f"Failed to create {driver_name} container: {container}")
        ds = None


def _write_layer_contents(
    ds: Any,
    layer_name: str,
    geom_list: Sequence[Optional[BaseGeometry]],
    rec_list: Sequence[Dict[str, Any]],
    all_fields: Sequence[str],
    srs: osr.SpatialReference,
    target_wkb: int,
    driver_name: str,
    field_types: Optional[Dict[str, str]],
) -> None:
    create_opts = ["OVERWRITE=YES"] if driver_name == "GPKG" else []
    lyr = ds.CreateLayer(
        layer_name,
        srs=srs if target_wkb != ogr.wkbNone else None,
        geom_type=target_wkb,
        options=create_opts,
    )
    if lyr is None:
        raise RuntimeError(f"Failed to create layer {layer_name!r}")

    type_map = {
        "TEXT": ogr.OFTString,
        "STRING": ogr.OFTString,
        "DOUBLE": ogr.OFTReal,
        "FLOAT": ogr.OFTReal,
        "REAL": ogr.OFTReal,
        "LONG": ogr.OFTInteger64,
        "INTEGER64": ogr.OFTInteger64,
        "SHORT": ogr.OFTInteger,
        "INTEGER": ogr.OFTInteger,
        "DATE": ogr.OFTDateTime,
        "DATETIME": ogr.OFTDateTime,
    }

    actual_field_names: Dict[str, str] = {}
    for fn in all_fields:
        if field_types and fn in field_types:
            oft = type_map.get(field_types[fn].upper(), ogr.OFTString)
        else:
            oft = _infer_ogr_field_type([r.get(fn) for r in rec_list])
        fd = ogr.FieldDefn(fn, oft)
        if oft == ogr.OFTString:
            fd.SetWidth(255)
        rc = lyr.CreateField(fd)
        if rc != 0:
            raise RuntimeError(f"Failed to add field {fn!r} to layer {layer_name!r}")
        defn = lyr.GetLayerDefn()
        actual_field_names[fn] = defn.GetFieldDefn(defn.GetFieldCount() - 1).GetName()

    defn = lyr.GetLayerDefn()
    # Precompute field indices once outside the row loop
    field_idx_pairs: List[Tuple[str, int]] = []
    for fn in all_fields:
        idx = defn.GetFieldIndex(actual_field_names[fn])
        if idx >= 0:
            field_idx_pairs.append((fn, idx))

    tx_started = False
    try:
        if lyr.StartTransaction() == 0:
            tx_started = True
    except Exception:
        tx_started = False

    try:
        for shp, rec in zip(geom_list, rec_list):
            feat = ogr.Feature(defn)
            if target_wkb != ogr.wkbNone and shp is not None and not shp.is_empty:
                og = _coerce_ogr_geometry(shp, target_wkb)
                if og is not None:
                    feat.SetGeometry(og)
            for fn, idx in field_idx_pairs:
                val = rec.get(fn)
                if val is None or (isinstance(val, (float, np.floating)) and not math.isfinite(float(val))):
                    continue
                if isinstance(val, (datetime.datetime, datetime.date)):
                    feat.SetField(idx, val.isoformat())
                elif isinstance(val, (np.integer, bool)):
                    feat.SetField(idx, int(val))
                elif isinstance(val, np.floating):
                    feat.SetField(idx, float(val))
                else:
                    feat.SetField(idx, val)
            lyr.CreateFeature(feat)
            feat = None
        if tx_started:
            lyr.CommitTransaction()
        lyr.SyncToDisk()
    except Exception:
        if tx_started:
            try:
                lyr.RollbackTransaction()
            except Exception:
                pass
        raise


def write_vector(
    path: str,
    geometries: Union[VectorLayer, Sequence[Optional[BaseGeometry]], pd.DataFrame],
    records: Optional[Sequence[Dict[str, Any]]] = None,
    crs: Optional[Union[int, str, pyproj.CRS]] = None,
    layer: Optional[str] = None,
    geom_type: Optional[str] = None,
    overwrite: bool = True,
    field_types: Optional[Dict[str, str]] = None,
) -> str:
    """
    Writes geometries and attribute records to `.gpkg`, `.gdb`, `.sqlite`,
    `.shp`, `.geojson`, `.fgb`, `.kml`, `.parquet`, `.gml`, `.gpx`, `.tab`, or `.dxf`.
    Uses atomic temporary-layer / staging writes so a failed write never destroys
    an existing input layer. Returns the normalized output path (including `/layer`
    for multi-layer containers).
    """
    if isinstance(geometries, VectorLayer):
        vl = geometries
        geom_list = list(vl.geometries)
        rec_list = list(vl.records)
        crs_obj = _coerce_pyproj_crs(crs if crs is not None else vl.crs)
        geom_type = geom_type or vl.geom_type
    elif isinstance(geometries, pd.DataFrame):
        df = geometries
        df_crs = getattr(df, "crs", None)
        if "geometry" in df.columns:
            geom_list = list(df["geometry"])
            rec_df = df.drop(columns=["geometry"])
        else:
            geom_list = [None] * len(df)
            rec_df = df
        rec_list = rec_df.to_dict(orient="records")
        crs_obj = _coerce_pyproj_crs(crs if crs is not None else df_crs)
    else:
        geom_list = list(geometries)
        rec_list = list(records) if records is not None else [{} for _ in geom_list]
        crs_obj = _coerce_pyproj_crs(crs)

    if len(rec_list) != len(geom_list):
        raise ValueError(f"Length mismatch: {len(geom_list)} geometries vs {len(rec_list)} records")

    container, lyr_name, driver_name = split_vector_target(path, layer=layer)
    if driver_name in _MULTI_LAYER_CONTAINERS and not lyr_name:
        lyr_name = "layer"

    # Collect all field names in deterministic insertion order
    all_fields: List[str] = []
    seen_fields = set()
    for rec in rec_list:
        for k in rec.keys():
            if k in ("OBJECTID", "FID", "Shape_Length", "Shape_Area", "geometry"):
                continue
            if k not in seen_fields:
                seen_fields.add(k)
                all_fields.append(k)

    # Validate attribute column count before touching disk
    validate_field_count_for_format(path, len(all_fields), context="write_vector")

    if driver_name == "ESRI Shapefile":
        long_fields = [fn for fn in all_fields if len(fn) > 10]
        if long_fields:
            warnings.warn(
                f"ESRI Shapefile truncates attribute names > 10 characters ({long_fields[:5]}); "
                "consider GeoPackage (.gpkg), FileGDB (.gdb), or FlatGeobuf (.fgb) for full field names.",
                UserWarning,
                stacklevel=2,
            )

    # KML requires WGS84 geographic coordinates per specification
    if driver_name == "KML" and crs_obj.to_epsg() != 4326:
        geom_list = reproject_geometries(geom_list, crs_obj, pyproj.CRS("EPSG:4326"))
        crs_obj = pyproj.CRS("EPSG:4326")

    _ensure_container(container, driver_name, overwrite=overwrite)
    srs = _pyproj_to_osr(crs_obj)
    target_wkb = _infer_ogr_geom_type(geom_list, geom_type=geom_type)

    if driver_name in _SINGLE_FILE_WRITABLE_DRIVERS:
        drv = _resolve_writable_ogr_driver(driver_name)
        if drv is None:
            raise RuntimeError(f"GDAL/OGR driver not available in this environment: {driver_name}")
        parent_dir = os.path.dirname(os.path.abspath(container)) or "."
        base_name = os.path.basename(container)
        stem, ext = os.path.splitext(base_name)
        stage_dir = tempfile.mkdtemp(prefix=f"._ra_stage_{stem}_", dir=parent_dir)
        stage_path = os.path.join(stage_dir, base_name)
        try:
            ds = drv.CreateDataSource(stage_path)
            if ds is None:
                raise RuntimeError(f"Failed to create staged {driver_name} datasource: {stage_path}")
            try:
                _write_layer_contents(
                    ds, lyr_name or stem or "layer", geom_list, rec_list,
                    all_fields, srs, target_wkb, driver_name, field_types,
                )
            finally:
                ds = None

            if os.path.exists(container):
                _remove_single_file_dataset(container, driver_name)

            if driver_name == "ESRI Shapefile":
                stage_stem = os.path.splitext(stage_path)[0]
                target_stem = os.path.splitext(container)[0]
                for side_ext in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx", ".shp.xml"):
                    src_p = stage_stem + side_ext
                    if os.path.exists(src_p):
                        shutil.move(src_p, target_stem + side_ext)
            else:
                shutil.move(stage_path, container)
        finally:
            if os.path.isdir(stage_dir):
                shutil.rmtree(stage_dir, ignore_errors=True)
        logger.debug("Wrote %d features to %s (layer=%r)", len(geom_list), container, lyr_name)
        return container

    # Atomic temp-layer replacement for multi-layer containers (GPKG, OpenFileGDB, SQLite)
    ds = _open_ogr_ds(container, driver_name, update=True)
    target_layer_name = lyr_name or "layer"
    temp_layer_name: Optional[str] = None
    try:
        existing = ds.GetLayerByName(target_layer_name)
        if existing is not None and not overwrite:
            raise FileExistsError(f"Layer '{target_layer_name}' already exists in {container}")

        if existing is None:
            _write_layer_contents(
                ds, target_layer_name, geom_list, rec_list,
                all_fields, srs, target_wkb, driver_name, field_types,
            )
        else:
            temp_layer_name = f"__ra_tmp_{uuid.uuid4().hex[:10]}"
            try:
                _write_layer_contents(
                    ds, temp_layer_name, geom_list, rec_list,
                    all_fields, srs, target_wkb, driver_name, field_types,
                )
            except Exception:
                # Roll back only the staging layer; original layer remains intact!
                for idx in range(ds.GetLayerCount()):
                    if ds.GetLayerByIndex(idx).GetName() == temp_layer_name:
                        try:
                            ds.DeleteLayer(idx)
                        except Exception:
                            pass
                        break
                raise

            # Staging layer succeeded — now replace original layer safely
            for idx in range(ds.GetLayerCount()):
                if ds.GetLayerByIndex(idx).GetName() == target_layer_name:
                    ds.DeleteLayer(idx)
                    break

            copied = ds.CopyLayer(ds.GetLayerByName(temp_layer_name), target_layer_name, options=["OVERWRITE=YES"] if driver_name == "GPKG" else [])
            if copied is None:
                # Attempt fallback rewrite into target_layer_name from memory before dropping temp
                _write_layer_contents(
                    ds, target_layer_name, geom_list, rec_list,
                    all_fields, srs, target_wkb, driver_name, field_types,
                )
            copied = None
            for idx in range(ds.GetLayerCount()):
                if ds.GetLayerByIndex(idx).GetName() == temp_layer_name:
                    ds.DeleteLayer(idx)
                    break
            temp_layer_name = None

        logger.debug("Wrote %d features to %s (layer=%r)", len(geom_list), container, target_layer_name)
    finally:
        if temp_layer_name is not None and ds is not None:
            try:
                for idx in range(ds.GetLayerCount()):
                    if ds.GetLayerByIndex(idx).GetName() == temp_layer_name:
                        ds.DeleteLayer(idx)
                        break
            except Exception:
                pass
        ds = None

    return os.path.join(container, target_layer_name)


def read_table(path: str, layer: Optional[str] = None) -> pd.DataFrame:
    """Reads a CSV, TSV, JSON, Parquet, Excel (.xlsx), GeoPackage, SQLite, or FileGDB table into a DataFrame."""
    raw = str(path).strip()
    ext = os.path.splitext(raw)[1].lower()
    if ext == ".csv" and layer is None:
        return pd.read_csv(raw)
    if ext == ".tsv" and layer is None:
        return pd.read_csv(raw, sep="\t")
    if ext == ".json" and layer is None:
        return pd.read_json(raw)
    if ext in (".parquet", ".geoparquet") and layer is None:
        try:
            return pd.read_parquet(raw)
        except ImportError:
            pass
    if ext == ".xlsx" and layer is None:
        try:
            return pd.read_excel(raw)
        except ImportError:
            pass
    vl = read_vector(path, layer=layer)
    return vl.to_dataframe(include_geometry=False)


def write_table(
    df: pd.DataFrame,
    path: str,
    layer: Optional[str] = None,
    overwrite: bool = True,
) -> str:
    """
    Writes a `pandas.DataFrame` to CSV, TSV, JSON, Parquet, Excel (.xlsx),
    or a non-spatial standalone table inside a `.gpkg`, `.gdb`, or `.sqlite` container.
    """
    raw = str(path).strip()
    ext = os.path.splitext(raw)[1].lower()
    if ext in (".csv", ".tsv", ".json", ".parquet", ".geoparquet", ".xlsx") and layer is None:
        parent = os.path.dirname(os.path.abspath(raw))
        if parent:
            os.makedirs(parent, exist_ok=True)
        if ext == ".csv":
            df.to_csv(raw, index=False)
            return raw
        if ext == ".tsv":
            df.to_csv(raw, sep="\t", index=False)
            return raw
        if ext == ".json":
            df.to_json(raw, orient="records", indent=2)
            return raw
        if ext in (".parquet", ".geoparquet"):
            try:
                df.to_parquet(raw, index=False)
            except ImportError as exc:
                raise ImportError("Writing .parquet tables requires pyarrow (`pip install pyarrow`).") from exc
            return raw
        if ext == ".xlsx":
            try:
                df.to_excel(raw, index=False)
            except ImportError as exc:
                raise ImportError("Writing .xlsx tables requires openpyxl (`pip install \"river-analysis[excel]\"`).") from exc
            return raw

    records = df.to_dict(orient="records")
    return write_vector(
        path=path,
        geometries=[None] * len(records),
        records=records,
        crs=pyproj.CRS("EPSG:4326"),
        layer=layer,
        geom_type="NONE",
        overwrite=overwrite,
    )


def parse_date_value(val: Any) -> Optional[datetime.date]:
    """Parses string, datetime, date, or integer/whole-float year into a `datetime.date`."""
    if val is None or (isinstance(val, (float, np.floating)) and math.isnan(float(val))):
        return None
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val
    if isinstance(val, (int, np.integer)):
        yr = int(val)
        if 1900 <= yr <= 2150:
            return datetime.date(yr, 1, 1)
        return None
    if isinstance(val, (float, np.floating)):
        fv = float(val)
        if fv.is_integer() and 1900 <= int(fv) <= 2150:
            return datetime.date(int(fv), 1, 1)
        return None

    raw_str = str(val).strip().strip("'\"")
    if not raw_str:
        return None
    # Strip trailing time/timezone (e.g. '2020-10-15T12:00:00Z' or '2020-10-15 00:00:00+00:00')
    date_string = re.split(r"[T ]+(?=\d{2}:\d{2})", raw_str, maxsplit=1)[0].strip()
    if date_string.endswith("Z"):
        date_string = date_string[:-1].strip()
    if not date_string:
        return None
    for fmt in (
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%d-%m-%Y",
        "%Y%m%d",
        "%d-%b-%Y",
        "%d %b %Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%d %B %Y",
        "%Y",
    ):
        try:
            return datetime.datetime.strptime(date_string, fmt).date()
        except ValueError:
            continue
    if len(date_string) == 4 and date_string.isdigit():
        return datetime.date(int(date_string), 1, 1)
    return None


def parse_linear_unit(val: Any, default_val: float = 100.0) -> float:
    """
    Parses a numeric distance or ArcGIS-style linear unit string (e.g. `'100 Meters'`,
    `'0.5 Kilometers'`) into meters.
    """
    if val is None:
        return float(default_val)
    if isinstance(val, (int, float, np.integer, np.floating)) and not isinstance(val, bool):
        v = float(val)
        return v if math.isfinite(v) else float(default_val)
    text = str(val).strip()
    if not text:
        return float(default_val)
    parts = text.split()
    try:
        mag = float(parts[0])
    except (ValueError, IndexError):
        return float(default_val)
    if len(parts) > 1:
        factor = _LINEAR_UNIT_FACTORS.get(parts[1].lower(), 1.0)
        return mag * factor
    return mag
