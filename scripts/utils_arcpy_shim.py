# -*- coding: utf-8 -*-
"""
scripts/utils_arcpy_shim.py

Headless OpenFileGDB + Shapely/GDAL fallback implementation of the `arcpy`
interfaces used across RiverAnalysisTool (RSK-06 mitigation when ArcGIS Pro's
runtime license or matching DLLs are unavailable in CLI/CI environments).

Supports read/write `.gdb` operations via GDAL's `OpenFileGDB` driver, in-memory
layers, geometry primitives (`Point`, `Array`, `Polyline`, `Polygon`, `FromWKB`),
`SpatialReference`, `Describe`, `ListFields`, `ListFeatureClasses`, and
`arcpy.da.{SearchCursor,InsertCursor,UpdateCursor}` context managers.
"""

from __future__ import annotations

import datetime
import fnmatch
import math
import os
import re
import shutil
import uuid
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

import numpy as np
import pyproj
from osgeo import gdal, ogr, osr
from shapely import wkb as shapely_wkb
from shapely import wkt as shapely_wkt
from shapely.geometry import (
    GeometryCollection,
    LineString,
    MultiLineString,
    MultiPolygon,
    Point as ShapelyPoint,
    Polygon as ShapelyPolygon,
)
from shapely.ops import linemerge, transform as shapely_transform, unary_union

gdal.UseExceptions()
ogr.UseExceptions()

_IN_MEMORY_LAYERS: Dict[str, Dict[str, Any]] = {}


def _norm_mem_key(path: str) -> Optional[str]:
    s = str(path).replace("\\", "/").strip()
    low = s.lower()
    if low.startswith("in_memory/") or low.startswith("memory/") or low in ("in_memory", "memory"):
        return low
    return None


def _split_gdb_layer(path: str, workspace: Optional[str] = None) -> Tuple[str, str]:
    s = str(path).strip()
    mem_key = _norm_mem_key(s)
    if mem_key is not None:
        return mem_key.split("/", 1)[0], s

    norm = s.replace("\\", "/")
    m = re.search(r"(.+?\.gdb)(?:/(.*))?$", norm, flags=re.IGNORECASE)
    if m:
        gdb_part = os.path.normpath(m.group(1))
        lyr_part = (m.group(2) or "").strip("/")
        return gdb_part, lyr_part

    if workspace:
        ws_norm = str(workspace).replace("\\", "/").strip()
        if ws_norm.lower().endswith(".gdb"):
            return os.path.normpath(ws_norm), os.path.basename(norm)
        cand = os.path.join(workspace, s)
        if ".gdb" in cand.lower():
            return _split_gdb_layer(cand, None)

    return os.path.normpath(os.path.dirname(s)), os.path.basename(s)


def _open_gdb(gdb_path: str, update: bool = False):
    mode = gdal.OF_VECTOR | (gdal.OF_UPDATE if update else gdal.OF_READONLY)
    try:
        ds = gdal.OpenEx(gdb_path, mode, allowed_drivers=["OpenFileGDB"])
    except RuntimeError:
        ds = None
    if ds is None and not update and os.path.isdir(gdb_path):
        # Newly created empty OpenFileGDBs (0 layers) reject OF_READONLY in GDAL 3.12
        try:
            ds = gdal.OpenEx(gdb_path, gdal.OF_VECTOR | gdal.OF_UPDATE, allowed_drivers=["OpenFileGDB"])
        except RuntimeError:
            ds = None
    if ds is None:
        raise RuntimeError(f"Failed to open FileGDB '{gdb_path}' (update={update})")
    return ds


def _osr_to_epsg(srs: Optional[osr.SpatialReference]) -> int:
    if srs is None:
        return 0
    try:
        srs_copy = srs.Clone()
        srs_copy.AutoIdentifyEPSG()
        code = srs_copy.GetAuthorityCode(None)
        if code:
            return int(code)
    except Exception:
        pass
    try:
        name = (srs.GetName() or "").lower()
        if "mercator" in name or "3857" in name or "pseudo" in name:
            return 3857
        if "wgs_1984" in name or "4326" in name:
            return 4326
    except Exception:
        pass
    return 0


class SpatialReference:
    def __init__(self, item: Any = 4326):
        self._srs = osr.SpatialReference()
        if isinstance(item, SpatialReference):
            self._srs = item._srs.Clone()
        elif isinstance(item, osr.SpatialReference):
            self._srs = item.Clone()
        elif isinstance(item, int):
            self._srs.ImportFromEPSG(int(item))
        elif isinstance(item, str):
            s = item.strip()
            if s.isdigit():
                self._srs.ImportFromEPSG(int(s))
            elif s.upper().startswith("EPSG:"):
                self._srs.ImportFromEPSG(int(s.split(":", 1)[1]))
            else:
                try:
                    self._srs.ImportFromWkt(s)
                except Exception:
                    try:
                        self._srs.SetFromUserInput(s)
                    except Exception:
                        self._srs.ImportFromEPSG(4326)
        self._srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        self.factoryCode = _osr_to_epsg(self._srs)
        self.name = self._srs.GetName() or f"EPSG:{self.factoryCode}"
        if self._srs.IsProjected():
            self.type = "Projected"
        elif self._srs.IsGeographic():
            self.type = "Geographic"
        else:
            self.type = "Unknown"

    def exportToString(self) -> str:
        return self._srs.ExportToWkt()

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SpatialReference):
            return False
        if self.factoryCode and other.factoryCode:
            return self.factoryCode == other.factoryCode
        return bool(self._srs.IsSame(other._srs))

    def __repr__(self) -> str:
        return f"SpatialReference(factoryCode={self.factoryCode}, type={self.type!r})"


class _Extent:
    def __init__(self, xmin: float = 0.0, ymin: float = 0.0, xmax: float = 0.0, ymax: float = 0.0):
        self.XMin = float(xmin)
        self.YMin = float(ymin)
        self.XMax = float(xmax)
        self.YMax = float(ymax)


class Point:
    def __init__(self, x: float = 0.0, y: float = 0.0, z: Optional[float] = None, m: Optional[float] = None, ID: int = 0):
        self.X = float(x)
        self.Y = float(y)
        self.Z = float(z) if z is not None else 0.0
        self.M = float(m) if m is not None else None
        self.ID = int(ID)


class Array:
    def __init__(self, items: Optional[Iterable[Any]] = None):
        self._items: List[Any] = list(items) if items is not None else []

    @property
    def count(self) -> int:
        return len(self._items)

    def add(self, item: Any) -> None:
        self._items.append(item)

    def append(self, item: Any) -> None:
        self._items.append(item)

    def getObject(self, idx: int) -> Any:
        return self._items[idx]

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self):
        return iter(self._items)

    def __getitem__(self, idx):
        return self._items[idx]


def _array_to_coords(arr: Any) -> List[List[Tuple[float, float]]]:
    if isinstance(arr, Point):
        return [[(float(arr.X), float(arr.Y))]]
    if isinstance(arr, Array):
        items = list(arr)
    elif isinstance(arr, (list, tuple)):
        items = list(arr)
    else:
        return []
    if not items:
        return []
    if isinstance(items[0], Point):
        return [[(float(p.X), float(p.Y)) for p in items]]
    parts: List[List[Tuple[float, float]]] = []
    for sub in items:
        if isinstance(sub, Point):
            if not parts:
                parts.append([])
            parts[-1].append((float(sub.X), float(sub.Y)))
        else:
            sub_parts = _array_to_coords(sub)
            parts.extend(sub_parts)
    return [p for p in parts if p]


class _BaseGeometry:
    def __init__(self, shp: Any, spatial_reference: Optional[SpatialReference] = None):
        self._shp = shp
        self.spatialReference = (
            spatial_reference
            if isinstance(spatial_reference, SpatialReference)
            else (SpatialReference(spatial_reference) if spatial_reference is not None else SpatialReference(3857))
        )

    @property
    def WKT(self) -> str:
        return _shapely_to_fgdb_wkt(self._shp)

    @property
    def WKB(self) -> bytes:
        return self._shp.wkb

    @property
    def length(self) -> float:
        return float(self._shp.length) if self._shp is not None else 0.0

    @property
    def area(self) -> float:
        return float(self._shp.area) if self._shp is not None else 0.0

    @property
    def partCount(self) -> int:
        if self._shp is None or self._shp.is_empty:
            return 0
        if hasattr(self._shp, "geoms"):
            return len(self._shp.geoms)
        return 1

    @property
    def extent(self) -> _Extent:
        if self._shp is None or self._shp.is_empty:
            return _Extent()
        return _Extent(*self._shp.bounds)

    @property
    def firstPoint(self) -> Point:
        pts = _extract_first_ring(self._shp)
        if not pts:
            return Point(0.0, 0.0)
        return Point(pts[0][0], pts[0][1])

    @property
    def lastPoint(self) -> Point:
        pts = _extract_last_ring(self._shp)
        if not pts:
            return Point(0.0, 0.0)
        return Point(pts[-1][0], pts[-1][1])

    def positionAlongLine(self, value: float, use_percentage: bool = False) -> "_BaseGeometry":
        if self._shp is None or self._shp.is_empty:
            return _PointGeometry(ShapelyPoint(0.0, 0.0), self.spatialReference)
        line = _to_single_line(self._shp)
        dist = float(value) * line.length if use_percentage else float(value)
        pt = line.interpolate(max(0.0, min(line.length, dist)))
        return _PointGeometry(pt, self.spatialReference)

    def distanceTo(self, other: Any) -> float:
        other_shp = _coerce_shapely(other)
        if self._shp is None or other_shp is None:
            return float("inf")
        return float(self._shp.distance(other_shp))

    def projectAs(self, target_sr: Any) -> "_BaseGeometry":
        dst_sr = target_sr if isinstance(target_sr, SpatialReference) else SpatialReference(target_sr)
        if self.spatialReference == dst_sr:
            return self.__class__(self._shp, dst_sr)
        src_epsg = self.spatialReference.factoryCode
        dst_epsg = dst_sr.factoryCode
        src_crs = f"EPSG:{src_epsg}" if src_epsg else self.spatialReference.exportToString()
        dst_crs = f"EPSG:{dst_epsg}" if dst_epsg else dst_sr.exportToString()
        tf = pyproj.Transformer.from_crs(src_crs, dst_crs, always_xy=True).transform
        return self.__class__(shapely_transform(tf, self._shp), dst_sr)

    def getPart(self, index: Optional[int] = None):
        parts = list(self)
        if index is None:
            return Array(parts)
        return parts[int(index)]

    def __iter__(self):
        if isinstance(self._shp, LineString):
            yield Array([Point(c[0], c[1]) for c in self._shp.coords])
        elif isinstance(self._shp, MultiLineString):
            for g in self._shp.geoms:
                yield Array([Point(c[0], c[1]) for c in g.coords])
        elif isinstance(self._shp, ShapelyPolygon):
            yield Array([Point(c[0], c[1]) for c in self._shp.exterior.coords])
        elif isinstance(self._shp, MultiPolygon):
            for g in self._shp.geoms:
                yield Array([Point(c[0], c[1]) for c in g.exterior.coords])


class _PointGeometry(_BaseGeometry):
    def __init__(self, pt: ShapelyPoint, spatial_reference: Optional[SpatialReference] = None):
        super().__init__(pt, spatial_reference)

    @property
    def firstPoint(self) -> Point:
        return Point(self._shp.x, self._shp.y)


class Polyline(_BaseGeometry):
    def __init__(self, inputs: Any, spatial_reference: Optional[Any] = None, has_z: bool = False, has_m: bool = False):
        if isinstance(inputs, (LineString, MultiLineString)):
            shp = inputs
        else:
            parts = _array_to_coords(inputs)
            if len(parts) == 1:
                shp = LineString(parts[0])
            elif len(parts) > 1:
                shp = MultiLineString(parts)
            else:
                shp = LineString()
        super().__init__(shp, spatial_reference)


class Polygon(_BaseGeometry):
    def __init__(self, inputs: Any, spatial_reference: Optional[Any] = None, has_z: bool = False, has_m: bool = False):
        if isinstance(inputs, (ShapelyPolygon, MultiPolygon)):
            shp = inputs
        else:
            parts = _array_to_coords(inputs)
            if len(parts) == 1:
                shp = ShapelyPolygon(parts[0])
            elif len(parts) > 1:
                shp = ShapelyPolygon(parts[0], parts[1:])
            else:
                shp = ShapelyPolygon()
        super().__init__(shp, spatial_reference)


def FromWKB(byte_array: bytes, spatial_reference: Optional[Any] = None) -> _BaseGeometry:
    shp = shapely_wkb.loads(bytes(byte_array))
    if isinstance(shp, (LineString, MultiLineString)):
        return Polyline(shp, spatial_reference)
    if isinstance(shp, (ShapelyPolygon, MultiPolygon)):
        return Polygon(shp, spatial_reference)
    if isinstance(shp, ShapelyPoint):
        return _PointGeometry(shp, spatial_reference)
    return _BaseGeometry(shp, spatial_reference)


def _extract_first_ring(shp: Any) -> List[Tuple[float, float]]:
    if isinstance(shp, LineString):
        return list(shp.coords)
    if isinstance(shp, MultiLineString) and len(shp.geoms) > 0:
        return list(shp.geoms[0].coords)
    if isinstance(shp, ShapelyPolygon):
        return list(shp.exterior.coords)
    if isinstance(shp, MultiPolygon) and len(shp.geoms) > 0:
        return list(shp.geoms[0].exterior.coords)
    return []


def _extract_last_ring(shp: Any) -> List[Tuple[float, float]]:
    if isinstance(shp, LineString):
        return list(shp.coords)
    if isinstance(shp, MultiLineString) and len(shp.geoms) > 0:
        return list(shp.geoms[-1].coords)
    if isinstance(shp, ShapelyPolygon):
        return list(shp.exterior.coords)
    if isinstance(shp, MultiPolygon) and len(shp.geoms) > 0:
        return list(shp.geoms[-1].exterior.coords)
    return []


def _to_single_line(shp: Any) -> LineString:
    if isinstance(shp, LineString):
        return shp
    if isinstance(shp, MultiLineString):
        merged = linemerge(shp)
        if isinstance(merged, LineString):
            return merged
        return max(shp.geoms, key=lambda g: g.length)
    raise TypeError(f"Expected line geometry, got {type(shp).__name__}")


def _coerce_shapely(geom: Any) -> Any:
    if geom is None:
        return None
    if isinstance(geom, _BaseGeometry):
        return geom._shp
    if isinstance(geom, Point):
        return ShapelyPoint(geom.X, geom.Y)
    if hasattr(geom, "geom_type"):
        return geom
    if hasattr(geom, "WKB"):
        return shapely_wkb.loads(bytes(geom.WKB))
    if hasattr(geom, "WKT"):
        return shapely_wkt.loads(geom.WKT)
    return None


def _shapely_to_fgdb_wkt(shp: Any) -> str:
    """Match Esri FGDB WKT representation (MULTILINESTRING for Polylines)."""
    if shp is None or shp.is_empty:
        return ""
    if isinstance(shp, LineString):
        return MultiLineString([shp]).wkt
    return shp.wkt


class _Env:
    workspace: Optional[str] = None
    overwriteOutput: bool = True
    outputCoordinateSystem: Optional[Any] = None
    scratchFolder: Optional[str] = None
    scratchGDB: Optional[str] = None
    snapRaster: Optional[Any] = None
    cellSize: Optional[Any] = None
    extent: Optional[Any] = None
    outputMFlag: Optional[str] = None
    outputZFlag: Optional[str] = None
    XYDomain: Optional[Any] = None
    XYResolution: Optional[Any] = None
    XYTolerance: Optional[Any] = None
    parallelProcessingFactor: Optional[Any] = None


env = _Env()


def AddMessage(msg: str) -> None:
    print(str(msg), flush=True)


def AddWarning(msg: str) -> None:
    print(f"WARNING: {msg}", flush=True)


def AddError(msg: str) -> None:
    print(f"ERROR: {msg}", flush=True)


def GetParameterAsText(idx: int) -> str:
    return ""


def AddFieldDelimiters(datasource: str, field_name: str) -> str:
    return f'"{field_name}"'


def ValidateTableName(name: str, workspace: Optional[str] = None) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(name))
    if cleaned and cleaned[0].isdigit():
        cleaned = "T_" + cleaned
    return cleaned


class _FieldInfo:
    def __init__(self, name: str, ftype: str, length: int = 0):
        self.name = name
        self.type = ftype
        self.length = length


class _DescInfo:
    def __init__(
        self,
        oid_field: str = "OBJECTID",
        sr: Optional[SpatialReference] = None,
        extent: Optional[_Extent] = None,
        shape_type: str = "Polyline",
    ):
        self.OIDFieldName = oid_field
        self.spatialReference = sr or SpatialReference(3857)
        self.extent = extent or _Extent()
        self.shapeType = shape_type


def Exists(path: str) -> bool:
    if not path:
        return False
    mem_key = _norm_mem_key(path)
    if mem_key is not None:
        return mem_key in _IN_MEMORY_LAYERS
    s = os.path.normpath(str(path))
    if os.path.exists(s):
        return True
    gdb_path, lyr_name = _split_gdb_layer(s, env.workspace)
    if gdb_path.lower().endswith(".gdb") and os.path.exists(gdb_path):
        if not lyr_name:
            return True
        ds = _open_gdb(gdb_path, update=False)
        try:
            return ds.GetLayerByName(lyr_name) is not None
        finally:
            ds = None
    return False


def ListFeatureClasses(wild_card: Optional[str] = None, feature_type: Optional[str] = None) -> List[str]:
    ws = env.workspace
    if not ws:
        return []
    mem_key = _norm_mem_key(ws)
    if mem_key is not None:
        names = [v["name"] for k, v in _IN_MEMORY_LAYERS.items() if k.startswith(mem_key + "/")]
    else:
        if not os.path.exists(ws):
            return []
        ds = _open_gdb(ws, update=False)
        try:
            names = [ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount())]
        finally:
            ds = None
    if wild_card:
        names = [n for n in names if fnmatch.fnmatch(n, wild_card)]
    return names


def ListFields(fc_path: str) -> List[_FieldInfo]:
    mem_key = _norm_mem_key(fc_path)
    if mem_key is not None:
        mem_lyr = _IN_MEMORY_LAYERS.get(mem_key)
        if mem_lyr is None:
            raise RuntimeError(f"In-memory layer not found: {fc_path}")
        out = [_FieldInfo("OBJECTID", "OID"), _FieldInfo("Shape", "Geometry")]
        for fn, ft, fl in mem_lyr["fields"]:
            out.append(_FieldInfo(fn, ft, fl))
        return out

    gdb_path, lyr_name = _split_gdb_layer(fc_path, env.workspace)
    ds = _open_gdb(gdb_path, update=False)
    try:
        lyr = ds.GetLayerByName(lyr_name)
        if lyr is None:
            raise RuntimeError(f"Layer '{lyr_name}' not found in '{gdb_path}'")
        fid_col = lyr.GetFIDColumn() or "OBJECTID"
        geom_col = lyr.GetGeometryColumn() or "Shape"
        fields = [_FieldInfo(fid_col, "OID"), _FieldInfo(geom_col, "Geometry")]
        defn = lyr.GetLayerDefn()
        ogr_to_esri = {
            ogr.OFTString: "String",
            ogr.OFTReal: "Double",
            ogr.OFTInteger: "SmallInteger",
            ogr.OFTInteger64: "Integer",
            ogr.OFTDate: "Date",
            ogr.OFTDateTime: "Date",
        }
        for i in range(defn.GetFieldCount()):
            fd = defn.GetFieldDefn(i)
            esri_t = ogr_to_esri.get(fd.GetType(), "String")
            fields.append(_FieldInfo(fd.GetName(), esri_t, fd.GetWidth()))
        return fields
    finally:
        ds = None


def Describe(path: str) -> _DescInfo:
    mem_key = _norm_mem_key(path)
    if mem_key is not None:
        mem_lyr = _IN_MEMORY_LAYERS.get(mem_key)
        if mem_lyr is None:
            raise RuntimeError(f"In-memory layer not found: {path}")
        geoms = [_coerce_shapely(r.get("SHAPE@")) for r in mem_lyr["rows"] if r.get("SHAPE@") is not None]
        if geoms:
            u = unary_union([g for g in geoms if g is not None and not g.is_empty])
            ext = _Extent(*u.bounds) if not u.is_empty else _Extent()
        else:
            ext = _Extent()
        return _DescInfo("OBJECTID", mem_lyr["sr"], ext, mem_lyr["geom_type"].title())

    gdb_path, lyr_name = _split_gdb_layer(path, env.workspace)
    ds = _open_gdb(gdb_path, update=False)
    try:
        lyr = ds.GetLayerByName(lyr_name)
        if lyr is None:
            raise RuntimeError(f"Layer '{lyr_name}' not found in '{gdb_path}'")
        fid_col = lyr.GetFIDColumn() or "OBJECTID"
        srs = lyr.GetSpatialRef()
        sr = SpatialReference(srs) if srs is not None else SpatialReference(3857)
        try:
            ext_tuple = lyr.GetExtent()
            ext = _Extent(ext_tuple[0], ext_tuple[2], ext_tuple[1], ext_tuple[3])
        except Exception:
            ext = _Extent()
        gtype = ogr.GeometryTypeToName(lyr.GetGeomType())
        return _DescInfo(fid_col, sr, ext, gtype)
    finally:
        ds = None


class _FieldMap:
    def __init__(self):
        self.inputs: List[Tuple[str, str]] = []
        self.outputField = _FieldInfo("field", "String", 254)

    def addInputField(self, table: str, field_name: str) -> None:
        self.inputs.append((table, field_name))
        self.outputField.name = field_name


class _FieldMappings:
    def __init__(self):
        self.fieldMaps: List[_FieldMap] = []

    def addFieldMap(self, fm: _FieldMap) -> None:
        self.fieldMaps.append(fm)


FieldMap = _FieldMap
FieldMappings = _FieldMappings


def _esri_type_to_ogr(ftype: str) -> int:
    t = str(ftype).strip().upper()
    if t in ("TEXT", "STRING"):
        return ogr.OFTString
    if t in ("DOUBLE", "FLOAT"):
        return ogr.OFTReal
    if t in ("SHORT", "SMALLINTEGER"):
        return ogr.OFTInteger
    if t in ("LONG", "INTEGER"):
        return ogr.OFTInteger64
    if t == "DATE":
        return ogr.OFTDateTime
    return ogr.OFTString


def _geom_type_to_ogr(gtype: str) -> int:
    t = str(gtype).strip().upper()
    if "POLYLINE" in t or "LINE" in t:
        return ogr.wkbMultiLineString
    if "POLYGON" in t:
        return ogr.wkbMultiPolygon
    if "POINT" in t:
        return ogr.wkbPoint
    return ogr.wkbUnknown


def _shapely_to_ogr(shp: Any, target_wkb_type: int) -> Optional[ogr.Geometry]:
    if shp is None or shp.is_empty:
        return None
    if target_wkb_type in (ogr.wkbMultiLineString, ogr.wkbMultiLineString25D) and isinstance(shp, LineString):
        shp = MultiLineString([shp])
    elif target_wkb_type in (ogr.wkbMultiPolygon, ogr.wkbMultiPolygon25D) and isinstance(shp, ShapelyPolygon):
        shp = MultiPolygon([shp])
    geom = ogr.CreateGeometryFromWkb(shp.wkb)
    return geom


class _Management:
    def CreateFileGDB(self, out_folder_path: str, out_name: str, out_version: str = "CURRENT") -> str:
        if not str(out_name).lower().endswith(".gdb"):
            out_name = f"{out_name}.gdb"
        gdb_path = os.path.join(out_folder_path, out_name)
        if os.path.exists(gdb_path):
            if env.overwriteOutput:
                shutil.rmtree(gdb_path, ignore_errors=True)
            else:
                return gdb_path
        os.makedirs(out_folder_path, exist_ok=True)
        drv = ogr.GetDriverByName("OpenFileGDB")
        ds = drv.CreateDataSource(gdb_path)
        if ds is None:
            raise RuntimeError(f"OpenFileGDB failed to create '{gdb_path}'")
        ds = None
        return gdb_path

    def CreateFeatureclass(
        self,
        out_path: str,
        out_name: str,
        geometry_type: str = "POLYLINE",
        template: Optional[str] = None,
        has_m: str = "DISABLED",
        has_z: str = "DISABLED",
        spatial_reference: Optional[Any] = None,
    ) -> str:
        sr = spatial_reference if isinstance(spatial_reference, SpatialReference) else SpatialReference(spatial_reference or 3857)
        mem_key = _norm_mem_key(f"{out_path}/{out_name}")
        if mem_key is not None:
            _IN_MEMORY_LAYERS[mem_key] = {
                "name": out_name,
                "geom_type": geometry_type,
                "sr": sr,
                "fields": [],
                "rows": [],
            }
            return f"{out_path}/{out_name}"

        gdb_path = os.path.normpath(out_path)
        if not os.path.exists(gdb_path):
            parent, bn = os.path.dirname(gdb_path), os.path.basename(gdb_path)
            self.CreateFileGDB(parent, bn)

        ds = _open_gdb(gdb_path, update=True)
        try:
            existing = ds.GetLayerByName(out_name)
            if existing is not None:
                for i in range(ds.GetLayerCount()):
                    if ds.GetLayerByIndex(i).GetName() == out_name:
                        ds.DeleteLayer(i)
                        break
            wkb_type = _geom_type_to_ogr(geometry_type)
            ds.CreateLayer(out_name, srs=sr._srs, geom_type=wkb_type)
        finally:
            ds = None
        return os.path.join(gdb_path, out_name)

    def AddField(
        self,
        in_table: str,
        field_name: str,
        field_type: str,
        field_precision: Optional[int] = None,
        field_scale: Optional[int] = None,
        field_length: Optional[int] = None,
        **kwargs: Any,
    ) -> str:
        mem_key = _norm_mem_key(in_table)
        if mem_key is not None:
            mem_lyr = _IN_MEMORY_LAYERS[mem_key]
            mem_lyr["fields"].append((field_name, field_type, int(field_length or 254)))
            return in_table

        gdb_path, lyr_name = _split_gdb_layer(in_table, env.workspace)
        ds = _open_gdb(gdb_path, update=True)
        try:
            lyr = ds.GetLayerByName(lyr_name)
            if lyr is None:
                raise RuntimeError(f"Layer '{lyr_name}' not found in '{gdb_path}'")
            fd = ogr.FieldDefn(field_name, _esri_type_to_ogr(field_type))
            if fd.GetType() == ogr.OFTString:
                fd.SetWidth(int(field_length or 254))
            lyr.CreateField(fd)
        finally:
            ds = None
        return in_table

    def Delete(self, in_data: str) -> None:
        s = str(in_data).strip()
        if s.lower() in ("memory", "in_memory"):
            for k in [k for k in _IN_MEMORY_LAYERS if k.startswith(s.lower() + "/")]:
                _IN_MEMORY_LAYERS.pop(k, None)
            return
        mem_key = _norm_mem_key(s)
        if mem_key is not None:
            _IN_MEMORY_LAYERS.pop(mem_key, None)
            return
        gdb_path, lyr_name = _split_gdb_layer(s, env.workspace)
        if gdb_path.lower().endswith(".gdb") and lyr_name and os.path.exists(gdb_path):
            ds = _open_gdb(gdb_path, update=True)
            try:
                for i in range(ds.GetLayerCount()):
                    if ds.GetLayerByIndex(i).GetName() == lyr_name:
                        ds.DeleteLayer(i)
                        break
            finally:
                ds = None

    def GetCount(self, in_rows: str) -> List[int]:
        mem_key = _norm_mem_key(in_rows)
        if mem_key is not None:
            return [len(_IN_MEMORY_LAYERS.get(mem_key, {}).get("rows", []))]
        gdb_path, lyr_name = _split_gdb_layer(in_rows, env.workspace)
        ds = _open_gdb(gdb_path, update=False)
        try:
            lyr = ds.GetLayerByName(lyr_name)
            return [int(lyr.GetFeatureCount())] if lyr is not None else [0]
        finally:
            ds = None

    def MakeFeatureLayer(self, in_features: str, out_layer: str, where_clause: Optional[str] = None) -> str:
        desc = Describe(in_features)
        fields = [f for f in ListFields(in_features) if f.type not in ("OID", "Geometry") and f.name != "Shape_Length"]
        fnames = [f.name for f in fields]
        rows: List[Dict[str, Any]] = []
        with da.SearchCursor(in_features, ["SHAPE@"] + fnames, where_clause=where_clause) as cur:
            for row in cur:
                rec = {"SHAPE@": row[0]}
                for fn, val in zip(fnames, row[1:]):
                    rec[fn] = val
                rows.append(rec)
        mem_key = f"in_memory/{out_layer}".lower()
        _IN_MEMORY_LAYERS[mem_key] = {
            "name": out_layer,
            "geom_type": desc.shapeType,
            "sr": desc.spatialReference,
            "fields": [(f.name, f.type, f.length) for f in fields],
            "rows": rows,
        }
        return out_layer

    def CopyFeatures(self, in_features: str, out_feature_class: str) -> str:
        desc = Describe(in_features)
        fields = [f for f in ListFields(in_features) if f.type not in ("OID", "Geometry") and f.name != "Shape_Length"]
        fnames = [f.name for f in fields]
        rows: List[Dict[str, Any]] = []
        with da.SearchCursor(in_features, ["SHAPE@"] + fnames) as cur:
            for row in cur:
                rec = {"SHAPE@": row[0]}
                for fn, val in zip(fnames, row[1:]):
                    rec[fn] = val
                rows.append(rec)

        mem_out = _norm_mem_key(out_feature_class)
        if mem_out is not None:
            _IN_MEMORY_LAYERS[mem_out] = {
                "name": os.path.basename(out_feature_class),
                "geom_type": desc.shapeType,
                "sr": desc.spatialReference,
                "fields": [(f.name, f.type, f.length) for f in fields],
                "rows": rows,
            }
            return out_feature_class

        gdb_path, lyr_name = _split_gdb_layer(out_feature_class, env.workspace)
        self.CreateFeatureclass(gdb_path, lyr_name, desc.shapeType, spatial_reference=desc.spatialReference)
        for f in fields:
            self.AddField(out_feature_class, f.name, f.type, field_length=f.length or 254)
        with da.InsertCursor(out_feature_class, ["SHAPE@"] + fnames) as cur:
            for rec in rows:
                cur.insertRow([rec["SHAPE@"]] + [rec[fn] for fn in fnames])
        return out_feature_class

    def Merge(self, inputs: Sequence[str], output: str, field_mappings: Optional[_FieldMappings] = None) -> str:
        if not inputs:
            raise ValueError("Merge requires at least one input layer")
        desc = Describe(inputs[0])
        if field_mappings is not None and field_mappings.fieldMaps:
            fields = [(fm.outputField.name, fm.outputField.type, 254) for fm in field_mappings.fieldMaps]
        else:
            raw_fields = [f for f in ListFields(inputs[0]) if f.type not in ("OID", "Geometry") and f.name != "Shape_Length"]
            fields = [(f.name, f.type, f.length or 254) for f in raw_fields]
        fnames = [f[0] for f in fields]
        gdb_path, lyr_name = _split_gdb_layer(output, env.workspace)
        self.CreateFeatureclass(gdb_path, lyr_name, desc.shapeType, spatial_reference=desc.spatialReference)
        for fn, ft, fl in fields:
            self.AddField(output, fn, ft, field_length=fl)
        with da.InsertCursor(output, ["SHAPE@"] + fnames) as icur:
            for src in inputs:
                src_fields = {f.name for f in ListFields(src)}
                present = [fn for fn in fnames if fn in src_fields]
                with da.SearchCursor(src, ["SHAPE@"] + present) as scur:
                    for row in scur:
                        row_map = dict(zip(present, row[1:]))
                        icur.insertRow([row[0]] + [row_map.get(fn) for fn in fnames])
        return output


class _Cartography:
    def SmoothLine(self, in_features: str, out_feature_class: str, algorithm: str = "PAEK", tolerance: Union[float, str] = 100.0) -> str:
        tol_m = float(str(tolerance).split()[0]) if tolerance is not None else 100.0
        desc = Describe(in_features)
        fields = [f for f in ListFields(in_features) if f.type not in ("OID", "Geometry") and f.name != "Shape_Length"]
        fnames = [f.name for f in fields]
        rows: List[Dict[str, Any]] = []
        with da.SearchCursor(in_features, ["SHAPE@"] + fnames) as cur:
            for row in cur:
                shp = _coerce_shapely(row[0])
                if shp is not None and not shp.is_empty:
                    line = _to_single_line(shp)
                    simp = line.simplify(max(1.0, tol_m * 0.15), preserve_topology=True)
                    coords = list(simp.coords)
                    if len(coords) >= 3:
                        # Two passes of Chaikin smoothing for PAEK compatibility
                        for _ in range(2):
                            nxt = [coords[0]]
                            for i in range(len(coords) - 1):
                                p0, p1 = coords[i], coords[i + 1]
                                nxt.append((0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1]))
                                nxt.append((0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1]))
                            nxt.append(coords[-1])
                            coords = nxt
                    sm_geom = Polyline(LineString(coords), desc.spatialReference)
                else:
                    sm_geom = row[0]
                rec = {"SHAPE@": sm_geom}
                for fn, val in zip(fnames, row[1:]):
                    rec[fn] = val
                rows.append(rec)

        mem_out = _norm_mem_key(out_feature_class)
        if mem_out is not None:
            _IN_MEMORY_LAYERS[mem_out] = {
                "name": os.path.basename(out_feature_class),
                "geom_type": desc.shapeType,
                "sr": desc.spatialReference,
                "fields": [(f.name, f.type, f.length) for f in fields],
                "rows": rows,
            }
            return out_feature_class

        gdb_path, lyr_name = _split_gdb_layer(out_feature_class, env.workspace)
        management.CreateFeatureclass(gdb_path, lyr_name, desc.shapeType, spatial_reference=desc.spatialReference)
        for f in fields:
            management.AddField(out_feature_class, f.name, f.type, field_length=f.length or 254)
        with da.InsertCursor(out_feature_class, ["SHAPE@"] + fnames) as cur:
            for rec in rows:
                cur.insertRow([rec["SHAPE@"]] + [rec[fn] for fn in fnames])
        return out_feature_class


class _CursorBase:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._close()
        return False

    def _close(self):
        pass


class _SearchCursor(_CursorBase):
    def __init__(
        self,
        in_table: str,
        field_names: Sequence[str],
        where_clause: Optional[str] = None,
        spatial_reference: Optional[Any] = None,
    ):
        self.field_names = list(field_names)
        self._mem_key = _norm_mem_key(in_table)
        self._ds = None
        self._lyr = None
        self._src_sr = SpatialReference(3857)
        self._dst_sr = (
            spatial_reference
            if isinstance(spatial_reference, SpatialReference)
            else (SpatialReference(spatial_reference) if spatial_reference is not None else None)
        )
        self._tf = None

        if self._mem_key is not None:
            self._mem_lyr = _IN_MEMORY_LAYERS.get(self._mem_key)
            if self._mem_lyr is None:
                raise RuntimeError(f"In-memory layer not found: {in_table}")
            self._src_sr = self._mem_lyr["sr"]
            self._rows = list(self._mem_lyr["rows"])
            self._idx = 0
        else:
            gdb_path, lyr_name = _split_gdb_layer(in_table, env.workspace)
            self._ds = _open_gdb(gdb_path, update=False)
            self._lyr = self._ds.GetLayerByName(lyr_name)
            if self._lyr is None:
                raise RuntimeError(f"Layer '{lyr_name}' not found in '{gdb_path}'")
            if where_clause:
                self._lyr.SetAttributeFilter(where_clause)
            srs = self._lyr.GetSpatialRef()
            if srs is not None:
                self._src_sr = SpatialReference(srs)
            self._fid_col = self._lyr.GetFIDColumn() or "OBJECTID"

        if self._dst_sr is not None and self._dst_sr != self._src_sr:
            s_crs = f"EPSG:{self._src_sr.factoryCode}" if self._src_sr.factoryCode else self._src_sr.exportToString()
            d_crs = f"EPSG:{self._dst_sr.factoryCode}" if self._dst_sr.factoryCode else self._dst_sr.exportToString()
            self._tf = pyproj.Transformer.from_crs(s_crs, d_crs, always_xy=True).transform
        self._out_sr = self._dst_sr or self._src_sr

    def _transform_shp(self, shp: Any) -> Any:
        if shp is None or shp.is_empty or self._tf is None:
            return shp
        return shapely_transform(self._tf, shp)

    def _format_geom_token(self, token: str, shp: Any):
        if shp is None or shp.is_empty:
            return None
        if token == "SHAPE@WKT":
            return _shapely_to_fgdb_wkt(shp)
        if token == "SHAPE@WKB":
            return shp.wkb
        if token == "SHAPE@XY":
            c = shp.centroid
            return (float(c.x), float(c.y))
        if token == "SHAPE@LENGTH":
            return float(shp.length)
        if token == "SHAPE@AREA":
            return float(shp.area)
        if isinstance(shp, (LineString, MultiLineString)):
            return Polyline(shp, self._out_sr)
        if isinstance(shp, (ShapelyPolygon, MultiPolygon)):
            return Polygon(shp, self._out_sr)
        if isinstance(shp, ShapelyPoint):
            return _PointGeometry(shp, self._out_sr)
        return _BaseGeometry(shp, self._out_sr)

    def getPart(self, index: Optional[int] = None):
        parts = list(self)
        if index is None:
            return Array(parts)
        return parts[int(index)]

    def __iter__(self):
        return self

    def __next__(self):
        if self._mem_key is not None:
            if self._idx >= len(self._rows):
                raise StopIteration
            rec = self._rows[self._idx]
            oid = self._idx + 1
            self._idx += 1
            shp = self._transform_shp(_coerce_shapely(rec.get("SHAPE@")))
            vals = []
            for fn in self.field_names:
                if fn == "OID@":
                    vals.append(oid)
                elif fn.startswith("SHAPE@"):
                    vals.append(self._format_geom_token(fn, shp))
                else:
                    vals.append(rec.get(fn))
            return tuple(vals)

        feat = self._lyr.GetNextFeature()
        if feat is None:
            raise StopIteration
        gref = feat.GetGeometryRef()
        shp = self._transform_shp(shapely_wkb.loads(bytes(gref.ExportToWkb()))) if gref is not None else None
        vals = []
        for fn in self.field_names:
            if fn == "OID@" or fn == self._fid_col:
                vals.append(int(feat.GetFID()))
            elif fn.startswith("SHAPE@"):
                vals.append(self._format_geom_token(fn, shp))
            else:
                idx = feat.GetFieldIndex(fn)
                vals.append(feat.GetField(idx) if idx >= 0 else None)
        return tuple(vals)

    def _close(self):
        self._lyr = None
        if self._ds is not None:
            self._ds = None


class _InsertCursor(_CursorBase):
    def __init__(self, in_table: str, field_names: Sequence[str]):
        self.field_names = list(field_names)
        self._mem_key = _norm_mem_key(in_table)
        self._ds = None
        self._lyr = None
        if self._mem_key is not None:
            if self._mem_key not in _IN_MEMORY_LAYERS:
                raise RuntimeError(f"In-memory layer not found: {in_table}")
            self._mem_lyr = _IN_MEMORY_LAYERS[self._mem_key]
            self._target_sr = self._mem_lyr["sr"]
        else:
            gdb_path, lyr_name = _split_gdb_layer(in_table, env.workspace)
            self._ds = _open_gdb(gdb_path, update=True)
            self._lyr = self._ds.GetLayerByName(lyr_name)
            if self._lyr is None:
                raise RuntimeError(f"Layer '{lyr_name}' not found in '{gdb_path}'")
            srs = self._lyr.GetSpatialRef()
            self._target_sr = SpatialReference(srs) if srs is not None else SpatialReference(3857)
            self._wkb_type = self._lyr.GetGeomType()

    def _prepare_shapely(self, geom_obj: Any) -> Any:
        if geom_obj is None:
            return None
        shp = _coerce_shapely(geom_obj)
        if shp is None or shp.is_empty:
            return None
        if isinstance(geom_obj, _BaseGeometry) and geom_obj.spatialReference != self._target_sr:
            src_sr = geom_obj.spatialReference
            s_crs = f"EPSG:{src_sr.factoryCode}" if src_sr.factoryCode else src_sr.exportToString()
            d_crs = f"EPSG:{self._target_sr.factoryCode}" if self._target_sr.factoryCode else self._target_sr.exportToString()
            tf = pyproj.Transformer.from_crs(s_crs, d_crs, always_xy=True).transform
            shp = shapely_transform(tf, shp)
        return shp

    def insertRow(self, row: Sequence[Any]) -> int:
        if self._mem_key is not None:
            rec: Dict[str, Any] = {}
            for fn, val in zip(self.field_names, row):
                if fn.startswith("SHAPE@"):
                    shp = shapely_wkt.loads(val) if fn == "SHAPE@WKT" and isinstance(val, str) else self._prepare_shapely(val)
                    rec["SHAPE@"] = Polyline(shp, self._target_sr) if shp is not None else None
                else:
                    rec[fn] = val
            self._mem_lyr["rows"].append(rec)
            return len(self._mem_lyr["rows"])

        feat = ogr.Feature(self._lyr.GetLayerDefn())
        for fn, val in zip(self.field_names, row):
            if fn.startswith("SHAPE@"):
                shp = shapely_wkt.loads(val) if fn == "SHAPE@WKT" and isinstance(val, str) else self._prepare_shapely(val)
                og = _shapely_to_ogr(shp, self._wkb_type)
                if og is not None:
                    feat.SetGeometry(og)
            else:
                idx = feat.GetFieldIndex(fn)
                if idx >= 0 and val is not None:
                    if isinstance(val, (datetime.datetime, datetime.date)):
                        feat.SetField(idx, val.isoformat())
                    elif isinstance(val, bool):
                        feat.SetField(idx, int(val))
                    else:
                        feat.SetField(idx, val)
        self._lyr.CreateFeature(feat)
        fid = int(feat.GetFID())
        feat = None
        return fid

    def _close(self):
        if self._lyr is not None:
            self._lyr.SyncToDisk()
            self._lyr = None
        if self._ds is not None:
            self._ds = None


class _UpdateCursor(_CursorBase):
    def __init__(self, in_table: str, field_names: Sequence[str], where_clause: Optional[str] = None):
        self.field_names = list(field_names)
        self._mem_key = _norm_mem_key(in_table)
        self._ds = None
        self._lyr = None
        if self._mem_key is not None:
            self._mem_lyr = _IN_MEMORY_LAYERS[self._mem_key]
            self._rows_ref = self._mem_lyr["rows"]
            self._indices = list(range(len(self._rows_ref)))
            self._pos = -1
            self._curr_idx = -1
        else:
            gdb_path, lyr_name = _split_gdb_layer(in_table, env.workspace)
            self._ds = _open_gdb(gdb_path, update=True)
            self._lyr = self._ds.GetLayerByName(lyr_name)
            if self._lyr is None:
                raise RuntimeError(f"Layer '{lyr_name}' not found in '{gdb_path}'")
            if where_clause:
                self._lyr.SetAttributeFilter(where_clause)
            self._curr_feat = None

    def getPart(self, index: Optional[int] = None):
        parts = list(self)
        if index is None:
            return Array(parts)
        return parts[int(index)]

    def __iter__(self):
        return self

    def __next__(self):
        if self._mem_key is not None:
            self._pos += 1
            if self._pos >= len(self._indices):
                raise StopIteration
            self._curr_idx = self._indices[self._pos]
            rec = self._rows_ref[self._curr_idx]
            return [rec.get(fn) for fn in self.field_names]

        feat = self._lyr.GetNextFeature()
        if feat is None:
            raise StopIteration
        self._curr_feat = feat
        vals = []
        for fn in self.field_names:
            idx = feat.GetFieldIndex(fn)
            vals.append(feat.GetField(idx) if idx >= 0 else None)
        return vals

    def updateRow(self, row: Sequence[Any]) -> None:
        if self._mem_key is not None:
            rec = self._rows_ref[self._curr_idx]
            for fn, val in zip(self.field_names, row):
                rec[fn] = val
            return
        if self._curr_feat is not None:
            for fn, val in zip(self.field_names, row):
                idx = self._curr_feat.GetFieldIndex(fn)
                if idx >= 0:
                    self._curr_feat.SetField(idx, val)
            self._lyr.SetFeature(self._curr_feat)

    def deleteRow(self) -> None:
        if self._mem_key is not None:
            self._rows_ref[self._curr_idx] = None
            return
        if self._curr_feat is not None:
            self._lyr.DeleteFeature(self._curr_feat.GetFID())

    def _close(self):
        if self._mem_key is not None:
            self._mem_lyr["rows"] = [r for r in self._rows_ref if r is not None]
        if self._lyr is not None:
            self._lyr.SyncToDisk()
            self._lyr = None
        if self._ds is not None:
            self._ds = None


class _DA:
    SearchCursor = _SearchCursor
    InsertCursor = _InsertCursor
    UpdateCursor = _UpdateCursor


management = _Management()
cartography = _Cartography()
da = _DA()
Delete_management = management.Delete
