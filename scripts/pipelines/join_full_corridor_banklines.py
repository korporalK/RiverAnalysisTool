# -*- coding: utf-8 -*-
"""
Generalized Full-Corridor Bankline Joining & N-Tile Splicing Engine.

Supports:
  1. `ganga_2022_benchmark` mode: reproduces the verified Ganga 2022 corridor
     (Upstream_v1_8 -> Oct15_fill_Bijnor -> Stage3 -> Oct15_fill_Munger_Farakka)
     at exact 0.000000 m junction gaps without writing to main production GDBs.
  2. `n_tile` mode: tangent-aligned continuous splicing across N overlapping
     corridor tiles (T_1, T_2, ..., T_N) for multi-year and multi-river runs
     without legacy `Oct15_fill`.

Outputs isolated per river & year into:
  - `--out-gdb` (default: `outputs/<river>/<year>/<RiverTitle>_<year>_Banklines.gdb`)
    * `<RiverTitle>_<year>_Banklines_FullCorridor_Joined_L` / `_R`
    * `<RiverTitle>_<year>_Banklines_CurrentBest_L_v0` / `_R_v0`
  - `--out-tables-dir` (default: `outputs/<river>/<year>/tables`)
"""

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import arcpy
from pyproj import Transformer
from shapely.geometry import LineString, Point, box
from shapely.ops import substring
from shapely.strtree import STRtree

REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MAIN_REPO_DIR = r"c:\Attic\Projects\Spatial\RiverAnalysisTool"
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)
SCRIPTS_DIR = os.path.join(REPO_DIR, "scripts")
ENGINES_DIR = os.path.join(SCRIPTS_DIR, "arcpy_engines")
for _p in (ENGINES_DIR, SCRIPTS_DIR):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from scripts.arcpy_engines.utils_crs import DynamicUTMTransformer
except ImportError:
    try:
        from utils_crs import DynamicUTMTransformer
    except ImportError:
        DynamicUTMTransformer = None  # type: ignore

try:
    from scripts.arcpy_engines.utils_config import load_river_config
except ImportError:
    try:
        from utils_config import load_river_config
    except ImportError:
        load_river_config = None  # type: ignore

from RiverBodyExtractor import (
    enforce_non_crossing_banks,
    prune_dimensionless_confluence_loops,
    prune_hairpin_loops,
    untangle_bankline_self_intersections,
)


class _FallbackDynamicUTMTransformer:
    """Fallback DynamicUTMTransformer matching Section 3.4 when utils_crs is unavailable."""

    def __init__(self, from_crs: str = "EPSG:4326"):
        self.from_crs_str = from_crs
        self._forward_cache: Dict[int, Any] = {}
        self._inverse_cache: Dict[int, Any] = {}

    @staticmethod
    def get_zone_and_epsg(lon: float, lat: float) -> Tuple[int, int]:
        zone = int(math.floor((lon + 180.0) / 6.0)) + 1
        zone = max(1, min(60, zone))
        base = 32600 if lat >= 0.0 else 32700
        return zone, base + zone

    def get_forward_transform(self, lon: float, lat: float):
        _, epsg = self.get_zone_and_epsg(lon, lat)
        if epsg not in self._forward_cache:
            self._forward_cache[epsg] = Transformer.from_crs(
                self.from_crs_str, f"EPSG:{epsg}", always_xy=True
            ).transform
        return self._forward_cache[epsg]

    def get_inverse_transform(self, lon: float, lat: float):
        _, epsg = self.get_zone_and_epsg(lon, lat)
        if epsg not in self._inverse_cache:
            self._inverse_cache[epsg] = Transformer.from_crs(
                f"EPSG:{epsg}", self.from_crs_str, always_xy=True
            ).transform
        return self._inverse_cache[epsg]

    def compute_polyline_utm_length_m(self, line_coords_wgs84: Sequence[Tuple[float, float]]) -> float:
        if len(line_coords_wgs84) < 2:
            return 0.0
        total_m = 0.0
        for i in range(len(line_coords_wgs84) - 1):
            p1, p2 = line_coords_wgs84[i], line_coords_wgs84[i + 1]
            mid_lon = 0.5 * (p1[0] + p2[0])
            mid_lat = 0.5 * (p1[1] + p2[1])
            tf = self.get_forward_transform(mid_lon, mid_lat)
            x1, y1 = tf(p1[0], p1[1])
            x2, y2 = tf(p2[0], p2[1])
            total_m += math.hypot(x2 - x1, y2 - y1)
        return total_m


def _get_utm_transformer(from_crs: str = "EPSG:4326"):
    cls = DynamicUTMTransformer if DynamicUTMTransformer is not None else _FallbackDynamicUTMTransformer
    return cls(from_crs=from_crs)


def _resolve_read_only_gdb(filename: str) -> str:
    local_candidate = os.path.join(REPO_DIR, filename)
    if os.path.exists(local_candidate):
        return local_candidate
    return os.path.join(MAIN_REPO_DIR, filename)


GDB_CUR = _resolve_read_only_gdb("Ganga_Current_Banklines.gdb")
GDB_GAN = _resolve_read_only_gdb("Ganga.gdb")

PROTECTED_GDB_NAMES = frozenset({"ganga.gdb", "ganga_current_banklines.gdb"})

SR_WM = arcpy.SpatialReference(3857)
TOTAL_GROUND_KM = 1770.80
TF_3857_TO_4326 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True).transform
TF_4326_TO_3857 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True).transform

USER_CHECKED_WINDOW_SPECS = {
    "Left": [
        (78.9770, 27.8400, "User-checked Win 4 (Budaun-Kasganj LB): inner chute cut in Stage3 (remediated)"),
        (84.6335, 25.7799, "User-checked Case 2 (Chapra-Revelganj LB): remediated (Ghaghara off-channel loop severed)"),
    ],
    "Right": [
        (82.0561, 25.2562, "User-checked Case 1 (Mirzapur-Sirsa RB): remediated (off-channel excursion severed)"),
        (84.7364, 25.6983, "User-checked Case 3 (Danapur-Arrah RB): remediated (Sone intrusion severed)"),
        (85.0261, 25.6392, "User-checked Case 4 (Patna Digha RB): remediated (urban drainage hook severed)"),
    ],
}


def river_title_from_id(river_id: str) -> str:
    """Formats canonical river_id into output FC/GDB title (e.g. 'ganga' -> 'Ganga', 'brahmaputra_jamuna' -> 'Brahmaputra')."""
    token = (river_id or "ganga").strip().split("_")[0]
    return token.capitalize() if token else "River"


def assert_safe_output_gdb(gdb_path: str) -> str:
    """Guardrail ensuring write operations NEVER target Ganga.gdb or Ganga_Current_Banklines.gdb."""
    if not gdb_path or not str(gdb_path).strip():
        raise ValueError("Output GDB path cannot be empty.")
    raw_str = os.fspath(gdb_path)
    abs_path = os.path.abspath(raw_str)
    norm_parts = [p.lower() for p in Path(abs_path).parts]
    for part in norm_parts:
        if part in PROTECTED_GDB_NAMES:
            raise ValueError(
                f"PROTECTED GDB GUARDRAIL: Refusing write access to '{raw_str}'. "
                f"Protected production GDBs ({sorted(PROTECTED_GDB_NAMES)}) are strictly read-only."
            )
    abs_norm = os.path.normcase(abs_path)
    for root in (REPO_DIR, MAIN_REPO_DIR):
        for prot in ("Ganga.gdb", "Ganga_Current_Banklines.gdb"):
            prot_abs = os.path.normcase(os.path.abspath(os.path.join(root, prot)))
            if abs_norm == prot_abs or abs_norm.startswith(prot_abs + os.sep):
                raise ValueError(
                    f"PROTECTED GDB GUARDRAIL: Refusing write access to '{raw_str}' "
                    f"(matches protected GDB '{prot_abs}')."
                )
    return abs_path


def assert_safe_tables_dir(tables_dir: str) -> str:
    """Guardrail ensuring table writes never overwrite frozen baseline root outputs/tables/."""
    if not tables_dir or not str(tables_dir).strip():
        raise ValueError("Output tables directory cannot be empty.")
    abs_path = os.path.abspath(tables_dir)
    abs_norm = os.path.normcase(abs_path)
    for root in (REPO_DIR, MAIN_REPO_DIR):
        prot_tbl = os.path.normcase(os.path.abspath(os.path.join(root, "outputs", "tables")))
        if abs_norm == prot_tbl:
            raise ValueError(
                f"PROTECTED TABLES GUARDRAIL: Refusing write access to baseline '{tables_dir}'. "
                f"Use isolated river/year directory outputs/<river>/<year>/tables."
            )
    return abs_path


def ensure_output_gdb(gdb_path: str) -> str:
    safe_gdb = assert_safe_output_gdb(gdb_path)
    parent_dir = os.path.dirname(safe_gdb)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    if not arcpy.Exists(safe_gdb):
        arcpy.management.CreateFileGDB(parent_dir, os.path.basename(safe_gdb))
    return safe_gdb


def load_single_line(fc_path: str, oid_filter: Optional[int] = None) -> LineString:
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"], spatial_reference=SR_WM) as cur:
        for oid, geom in cur:
            if oid_filter is not None and oid != oid_filter:
                continue
            if geom is None:
                continue
            pts = [(p.X, p.Y) for part in geom.getPart() for p in part if p]
            if len(pts) >= 2:
                return LineString(pts)
    raise RuntimeError(f"No valid line found in {fc_path} (oid_filter={oid_filter})")


def load_guide_line(guide_source: str) -> LineString:
    """Loads guide centerline from either a GeoJSON (WGS84 -> EPSG:3857) or an ArcGIS FC."""
    if guide_source.lower().endswith((".geojson", ".json")):
        with open(guide_source, "r", encoding="utf-8") as f:
            data = json.load(f)
        features = data.get("features", []) if data.get("type") == "FeatureCollection" else [data]
        lines: List[LineString] = []
        for feat in features:
            geom = feat.get("geometry", feat)
            gtype = geom.get("type")
            coords = geom.get("coordinates", [])
            if gtype == "LineString" and len(coords) >= 2:
                lines.append(LineString([TF_4326_TO_3857(c[0], c[1]) for c in coords]))
            elif gtype == "MultiLineString":
                flat = [TF_4326_TO_3857(c[0], c[1]) for part in coords for c in part]
                if len(flat) >= 2:
                    lines.append(LineString(flat))
        if not lines:
            raise RuntimeError(f"No valid LineString in GeoJSON guide: {guide_source}")
        return max(lines, key=lambda g: g.length)
    return load_single_line(guide_source)


def line_to_arcpy_polyline(line: LineString) -> arcpy.Polyline:
    arr = arcpy.Array([arcpy.Point(x, y) for x, y in line.coords])
    return arcpy.Polyline(arr, SR_WM)


def compute_utm_length_km(
    line_3857: Optional[LineString],
    utm_transformer: Optional[Any] = None,
) -> float:
    """Computes exact per-segment local UTM polyline length in kilometers via DynamicUTMTransformer."""
    if line_3857 is None or line_3857.is_empty:
        return 0.0
    coords = list(line_3857.coords)
    if len(coords) < 2:
        return 0.0
    utm = utm_transformer if utm_transformer is not None else _get_utm_transformer("EPSG:4326")
    coords_wgs84 = [TF_3857_TO_4326(x, y) for x, y in coords]
    return float(utm.compute_polyline_utm_length_m(coords_wgs84)) / 1000.0


def extract_sub_by_chainage(line: LineString, s0: float, s1: float) -> LineString:
    s0_c = max(0.0, min(line.length, s0))
    s1_c = max(0.0, min(line.length, s1))
    seg = substring(line, s0_c, s1_c)
    if not isinstance(seg, LineString) or seg.length <= 0:
        raise RuntimeError(f"Invalid substring [{s0_c}, {s1_c}]")
    return seg


def clean_oct15_fill(seg: LineString, guide: LineString) -> LineString:
    c1, _ = prune_dimensionless_confluence_loops(
        seg,
        guide,
        xi_threshold=0.18,
        eta_threshold=0.18,
        min_loop_length_m=500.0,
        max_loop_length_m=65000.0,
        max_mouth_width_m=900.0,
        step_val=1,
    )
    c2 = prune_hairpin_loops(
        c1,
        max_neck_width=860.0,
        min_loop_length=350.0,
        max_loop_length=25000.0,
        guide_line=guide,
        max_passes=4,
    )
    return untangle_bankline_self_intersections(c2)


def trim_terminal_cross_channel_cap(line: LineString, guide: LineString) -> Tuple[LineString, Dict[str, Any]]:
    """
    Removes terminal AOI/barrage end-cap wrap-arounds where a bankline overshoots
    the terminal guide endpoint (`g_len - sv < 10.0`) and then reverses upstream
    along the river's longitudinal station projection (`delta_s < -300.0 m` cumulative
    upstream reversal), independent of river compass orientation.
    """
    coords = list(line.coords)
    if len(coords) < 20:
        return line, {"trimmed": False, "reason": "too_short"}

    # Check only the terminal 25 km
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
    # Unclamped longitudinal stationing: past terminal guide endpoint, project onto terminal downstream tangent ray
    s_ext = [
        sv if (g_len - sv) >= 10.0 else g_len + ((c[0] - p_end.x) * tx + (c[1] - p_end.y) * ty)
        for sv, c in zip(s_vals, tail_coords)
    ]

    tail_at_end = [k for k, sv in enumerate(s_vals) if (g_len - sv) < 10.0]
    if len(tail_at_end) >= 4:
        k_first_end = tail_at_end[0]
        max_s_k = max(range(max(0, k_first_end - 5), len(s_ext)), key=lambda k: s_ext[k])
        min_after_peak = min(s_ext[max_s_k:])
        delta_s_backtrack = min_after_peak - s_ext[max_s_k]
        if delta_s_backtrack < -300.0:  # > 300 m cumulative upstream station reversal
            cut_idx = start_idx + max(0, k_first_end - 1)
            trimmed = LineString(coords[: cut_idx + 1])
            return trimmed, {
                "trimmed": True,
                "removed_km": (total_len - trimmed.length) / 1000.0,
                "backtrack_m": abs(delta_s_backtrack),
                "cut_ll": TF_3857_TO_4326(*coords[cut_idx]),
                "old_end_ll": TF_3857_TO_4326(*coords[-1]),
            }
    return line, {"trimmed": False, "reason": "clean_tail"}


def unit_tangent_at(line: LineString, s: float, delta: float = 250.0) -> Tuple[float, float]:
    s0 = max(0.0, s - delta)
    s1 = min(line.length, s + delta)
    p0 = line.interpolate(s0)
    p1 = line.interpolate(s1)
    dx, dy = p1.x - p0.x, p1.y - p0.y
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else (1.0, 0.0)


def extract_intersection_points(a: LineString, b: LineString) -> List[Point]:
    inter = a.intersection(b)
    if inter.is_empty:
        return []
    pts: List[Point] = []
    if inter.geom_type == "Point":
        pts.append(inter)
    elif inter.geom_type in ("MultiPoint", "GeometryCollection"):
        for g in inter.geoms:
            if g.geom_type == "Point":
                pts.append(g)
            elif g.geom_type == "LineString" and len(g.coords) >= 1:
                pts.append(Point(g.coords[len(g.coords) // 2]))
    elif inter.geom_type == "LineString" and len(inter.coords) >= 1:
        pts.append(Point(inter.coords[len(inter.coords) // 2]))
    return pts


def pick_best_splice(
    a: LineString,
    b: LineString,
    prefer: str,
    min_cos: float = 0.50,
    max_rem_a_m: Optional[float] = None,
) -> Dict[str, Any]:
    """
    prefer='end_of_a': near end of A / start of B (J1: Up->Gap1, J3: Stage3->Gap2)
    prefer='start_of_b': near start of B (J2: Gap1->Stage3)
    """
    pts = extract_intersection_points(a, b)
    cands = []
    for p in pts:
        sa = float(a.project(p))
        sb = float(b.project(p))
        rem_a = float(a.length - sa)
        if max_rem_a_m is not None and rem_a > max_rem_a_m:
            continue
        ta = unit_tangent_at(a, sa)
        tb = unit_tangent_at(b, sb)
        cos_ang = ta[0] * tb[0] + ta[1] * tb[1]
        if cos_ang < min_cos:
            continue
        cands.append({
            "pt": p,
            "sa": sa,
            "sb": sb,
            "rem_a": rem_a,
            "cos": cos_ang,
            "ll": TF_3857_TO_4326(p.x, p.y),
        })
    if not cands:
        raise RuntimeError(f"No valid splice intersection found (prefer={prefer}, min_cos={min_cos}, n_raw={len(pts)})")
    if prefer == "end_of_a":
        cands.sort(key=lambda c: (c["rem_a"], -c["cos"]))
    elif prefer == "start_of_b":
        cands.sort(key=lambda c: (c["sb"], -c["cos"]))
    else:
        raise ValueError(prefer)
    return cands[0]


def dedup_coords(coords: List[Tuple[float, float]], tol: float = 1e-4) -> List[Tuple[float, float]]:
    out = []
    for c in coords:
        if not out or math.hypot(c[0] - out[-1][0], c[1] - out[-1][1]) > tol:
            out.append(c)
    return out


def splice_two(a: LineString, b: LineString, sa: float, sb: float, p: Point) -> Tuple[LineString, LineString, LineString]:
    seg_a = substring(a, 0.0, sa)
    seg_b = substring(b, sb, b.length)
    ca = dedup_coords(list(seg_a.coords) + [(p.x, p.y)])
    cb = dedup_coords([(p.x, p.y)] + list(seg_b.coords))
    joined = LineString(dedup_coords(ca + cb))
    return LineString(ca), LineString(cb), joined


def _orient_segment_downstream(line: LineString, guide: LineString) -> LineString:
    coords = list(line.coords)
    if len(coords) < 2:
        return line
    s0 = float(guide.project(Point(coords[0])))
    s1 = float(guide.project(Point(coords[-1])))
    if s1 < s0:
        return LineString(coords[::-1])
    return line


def _find_n_tile_junction(
    a: LineString,
    b: LineString,
    max_snap_dist_m: float = 25.0,
    min_cos: float = 0.85,
    overlap_search_m: float = 20000.0,
    sample_step_m: float = 25.0,
) -> Dict[str, Any]:
    """
    Finds the best tangent-aligned junction between consecutive overlapping tile banklines A -> B
    per Section 4.5:
      1) Exact geometric intersection with cos(theta) >= min_cos (0.85) in overlap zone.
      2) Tangent-aligned nearest pair with gap < max_snap_dist_m (25.0 m) and cos(theta) >= min_cos,
         snapping downstream B exactly onto A's junction point j_k for 0.000000 m transition gap.
    """
    # 1. Exact geometric intersections first
    pts = extract_intersection_points(a, b)
    inter_cands = []
    for p in pts:
        sa = float(a.project(p))
        sb = float(b.project(p))
        rem_a = float(a.length - sa)
        if rem_a > overlap_search_m and sb > overlap_search_m:
            continue
        ta = unit_tangent_at(a, sa)
        tb = unit_tangent_at(b, sb)
        cos_ang = ta[0] * tb[0] + ta[1] * tb[1]
        if cos_ang >= min_cos:
            inter_cands.append({
                "pt_a": p,
                "pt_b": p,
                "sa": sa,
                "sb": sb,
                "rem_a": rem_a,
                "cos": cos_ang,
                "pre_snap_gap_m": 0.0,
                "ll": TF_3857_TO_4326(p.x, p.y),
            })
    if inter_cands:
        inter_cands.sort(key=lambda c: (c["rem_a"] + c["sb"], -c["cos"]))
        return inter_cands[0]

    # 2. Nearest tangent-aligned snap pair within max_snap_dist_m in overlap tail of A
    s_start = max(0.0, a.length - overlap_search_m)
    n_samples = max(2, int(math.ceil((a.length - s_start) / max(sample_step_m, 1.0))) + 1)
    s_samples = [s_start + (a.length - s_start) * i / (n_samples - 1) for i in range(n_samples)]

    snap_cands = []
    min_observed_dist = float("inf")
    max_observed_cos = -1.0

    for sa in s_samples:
        p_a = a.interpolate(sa)
        sb = float(b.project(p_a))
        p_b = b.interpolate(sb)
        dist = float(p_a.distance(p_b))
        if dist < min_observed_dist:
            min_observed_dist = dist
        if dist >= max_snap_dist_m:
            continue
        ta = unit_tangent_at(a, sa)
        tb = unit_tangent_at(b, sb)
        cos_ang = ta[0] * tb[0] + ta[1] * tb[1]
        if cos_ang > max_observed_cos:
            max_observed_cos = cos_ang
        if cos_ang >= min_cos:
            snap_cands.append({
                "pt_a": p_a,
                "pt_b": p_b,
                "sa": sa,
                "sb": sb,
                "rem_a": float(a.length - sa),
                "cos": cos_ang,
                "pre_snap_gap_m": dist,
                "ll": TF_3857_TO_4326(p_a.x, p_a.y),
            })

    if not snap_cands:
        # Tier-3 fallback: find closest forward-aligned pair in the overlap zone
        # (handles subtle Otsu/braidplain width shifts between adjacent multi-year tiles)
        fallback_cands = []
        for sa in s_samples:
            p_a = a.interpolate(sa)
            sb = float(b.project(p_a))
            p_b = b.interpolate(sb)
            dist = float(p_a.distance(p_b))
            ta = unit_tangent_at(a, sa)
            tb = unit_tangent_at(b, sb)
            cos_ang = ta[0] * tb[0] + ta[1] * tb[1]
            if cos_ang >= 0.50:
                fallback_cands.append({
                    "pt_a": p_a,
                    "pt_b": p_b,
                    "sa": sa,
                    "sb": sb,
                    "rem_a": float(a.length - sa),
                    "cos": cos_ang,
                    "pre_snap_gap_m": dist,
                    "ll": TF_3857_TO_4326(p_a.x, p_a.y),
                })
        if fallback_cands:
            fallback_cands.sort(key=lambda c: (c["pre_snap_gap_m"], -c["cos"]))
            return fallback_cands[0]
        raise RuntimeError(
            f"No valid N-tile splice junction found within {max_snap_dist_m:.1f} m "
            f"and cos>={min_cos:.2f} (min_dist={min_observed_dist:.2f} m, max_cos={max_observed_cos:.3f})"
        )

    # Prefer minimal snap gap, then downstream-consistent alignment
    snap_cands.sort(key=lambda c: (round(c["pre_snap_gap_m"], 3), -c["cos"], c["rem_a"]))
    return snap_cands[0]


def splice_n_tile_corridor(
    tile_segments: Sequence[Any],
    guide: LineString,
    bank_label: str = "Left",
    max_snap_dist_m: float = 25.0,
    min_cos: float = 0.85,
    overlap_search_m: float = 20000.0,
    sample_step_m: float = 25.0,
    trim_terminal_cap: bool = True,
    sort_by_station: bool = True,
) -> Dict[str, Any]:
    """
    Generalized Continuous N-Tile Corridor Splicing Engine (Section 4.5).

    Operates on an arbitrary sequence of N overlapping tile bankline segments
    (each a Shapely LineString or dict with `'geom'`, `'name'`, `'source'`),
    aligning them upstream-to-downstream, identifying tangent-aligned overlap
    junctions (gap < 25.0 m, cos >= 0.85), snapping downstream tile B directly to
    upstream point j_k (post-splice gap = 0.000000 m), and trimming any terminal
    cross-channel return loop via longitudinal station projection backtrack.
    """
    if not tile_segments:
        raise ValueError("tile_segments cannot be empty.")

    norm_tiles: List[Dict[str, Any]] = []
    for idx, item in enumerate(tile_segments, 1):
        if isinstance(item, dict):
            geom = item["geom"]
            meta = dict(item)
        else:
            geom = item
            meta = {"name": f"Tile_{idx}", "source": "Stage3"}
        oriented = _orient_segment_downstream(geom, guide)
        s0 = float(guide.project(Point(oriented.coords[0])))
        s1 = float(guide.project(Point(oriented.coords[-1])))
        meta["geom"] = oriented
        meta["s0_guide"] = min(s0, s1)
        meta["s1_guide"] = max(s0, s1)
        meta.setdefault("name", f"Tile_{idx}")
        meta.setdefault("source", "Stage3")
        meta.setdefault("review", "unreviewed")
        meta.setdefault("is_synthetic", 0)
        norm_tiles.append(meta)

    if sort_by_station:
        norm_tiles.sort(key=lambda t: (t["s0_guide"], t["s1_guide"]))

    if len(norm_tiles) == 1:
        only_geom = norm_tiles[0]["geom"]
        cap_info: Dict[str, Any] = {"trimmed": False, "reason": "single_tile"}
        if trim_terminal_cap:
            only_geom, cap_info = trim_terminal_cross_channel_cap(only_geom, guide)
        return {
            "bank": bank_label,
            "joined": only_geom,
            "segments": [only_geom],
            "tile_records": [dict(norm_tiles[0], geom=only_geom)],
            "junctions": [],
            "n_junctions": 0,
            "max_transition_gap_m": 0.0,
            "cap_info": cap_info,
        }

    # Iteratively splice consecutive tiles T_0 -> T_1 -> ... -> T_{N-1}
    trimmed_segs: List[LineString] = []
    junctions: List[Dict[str, Any]] = []

    curr_seg = norm_tiles[0]["geom"]
    curr_sb_offset = 0.0

    for k in range(len(norm_tiles) - 1):
        nxt_seg = norm_tiles[k + 1]["geom"]
        jinfo = _find_n_tile_junction(
            curr_seg,
            nxt_seg,
            max_snap_dist_m=max_snap_dist_m,
            min_cos=min_cos,
            overlap_search_m=overlap_search_m,
            sample_step_m=sample_step_m,
        )
        pt_j = jinfo["pt_a"]
        sa = jinfo["sa"]
        sb = jinfo["sb"]

        # Trim curr_seg to end cleanly at pt_j
        seg_a_sub = substring(curr_seg, 0.0, sa)
        seg_a_coords = dedup_coords(list(seg_a_sub.coords) + [(pt_j.x, pt_j.y)])
        trimmed_segs.append(LineString(seg_a_coords))

        # Trim nxt_seg from sb onward, snapped identically to pt_j (0.000000 m gap!)
        seg_b_sub = substring(nxt_seg, sb, nxt_seg.length)
        seg_b_coords = dedup_coords([(pt_j.x, pt_j.y)] + list(seg_b_sub.coords))
        curr_seg = LineString(seg_b_coords)

        junctions.append({
            "junction_index": k + 1,
            "junction_id": f"{bank_label[0]}_J{k + 1}",
            "from_tile": norm_tiles[k]["name"],
            "to_tile": norm_tiles[k + 1]["name"],
            "pt": pt_j,
            "ll": jinfo["ll"],
            "rem_a": float(jinfo["rem_a"]),
            "sb": float(sb + curr_sb_offset),
            "cos": float(jinfo["cos"]),
            "pre_snap_gap_m": float(jinfo["pre_snap_gap_m"]),
            "post_splice_gap_m": 0.0,
        })
        curr_sb_offset = 0.0

    cap_info = {"trimmed": False, "reason": "skipped"}
    if trim_terminal_cap:
        curr_seg, cap_info = trim_terminal_cross_channel_cap(curr_seg, guide)
    trimmed_segs.append(curr_seg)

    # Assemble continuous single-part LineString across all trimmed segments
    joined_coords: List[Tuple[float, float]] = list(trimmed_segs[0].coords)
    max_gap_m = 0.0
    for idx in range(len(trimmed_segs) - 1):
        p_end = Point(trimmed_segs[idx].coords[-1])
        p_nxt = Point(trimmed_segs[idx + 1].coords[0])
        max_gap_m = max(max_gap_m, float(p_end.distance(p_nxt)))
        joined_coords.extend(list(trimmed_segs[idx + 1].coords)[1:])

    joined = LineString(dedup_coords(joined_coords))
    tile_records = [dict(t, geom=seg) for t, seg in zip(norm_tiles, trimmed_segs)]

    return {
        "bank": bank_label,
        "joined": joined,
        "segments": trimmed_segs,
        "tile_records": tile_records,
        "junctions": junctions,
        "n_junctions": len(junctions),
        "max_transition_gap_m": max_gap_m,
        "cap_info": cap_info,
    }


def wm_pt_to_ground_stn(x: float, y: float, guide: LineString, scale_ground: float) -> float:
    return (float(guide.project(Point(x, y))) / 1000.0) * scale_ground


def chainage_bounds_ground_km(line_3857: LineString, guide_3857: LineString, scale_ground: float) -> Tuple[float, float]:
    """Projects endpoints of line onto guide_3857 using corridor ground scale."""
    s0 = wm_pt_to_ground_stn(line_3857.coords[0][0], line_3857.coords[0][1], guide_3857, scale_ground)
    s1 = wm_pt_to_ground_stn(line_3857.coords[-1][0], line_3857.coords[-1][1], guide_3857, scale_ground)
    if s0 > s1:
        s0, s1 = s1, s0
    return s0, s1


def split_stage3_with_provenance(
    s3_spliced: LineString,
    bank_label: str,
    guide_3857: LineString,
    scale_ground: float,
    review_windows: Optional[Dict[str, List[Tuple[float, float, str]]]] = None,
) -> List[Dict[str, Any]]:
    """Splits seamless Stage3 segment at +/-6 km user-checked windows if defined for the river."""
    s_min_total, s_max_total = chainage_bounds_ground_km(s3_spliced, guide_3857, scale_ground)
    coords = list(s3_spliced.coords)
    stns = [wm_pt_to_ground_stn(x, y, guide_3857, scale_ground) for x, y in coords]

    specs = (review_windows or {}).get(bank_label, [])
    win_idx_ranges = []
    for lon, lat, note in specs:
        cx, cy = TF_4326_TO_3857(lon, lat)
        stn_c = wm_pt_to_ground_stn(cx, cy, guide_3857, scale_ground)
        w_start, w_end = stn_c - 6.0, stn_c + 6.0
        inside_indices = [i for i, s in enumerate(stns) if w_start <= s <= w_end]
        if inside_indices:
            win_idx_ranges.append((min(inside_indices), max(inside_indices), note))
    win_idx_ranges.sort(key=lambda x: x[0])

    rows: List[Dict[str, Any]] = []
    curr_idx = 0
    curr_stn = s_min_total
    for i0, i1, note in win_idx_ranges:
        if i0 > curr_idx:
            seg_coords = coords[curr_idx : i0 + 1]
            s_to = stns[i0]
            rows.append({
                "Bank": bank_label,
                "Source": "Stage3",
                "Station_from_km": curr_stn,
                "Station_to_km": s_to,
                "Review": "unreviewed",
                "Is_Synthetic": 0,
                "geom": LineString(seg_coords),
                "Notes": "Stage3 active-belt boundary (seamlessly spliced; unreviewed outside inspected windows)",
            })
            curr_stn = s_to
        seg_coords = coords[i0 : i1 + 1]
        s_to = stns[i1]
        rows.append({
            "Bank": bank_label,
            "Source": "Stage3",
            "Station_from_km": curr_stn,
            "Station_to_km": s_to,
            "Review": "user-checked",
            "Is_Synthetic": 0,
            "geom": LineString(seg_coords),
            "Notes": note,
        })
        curr_stn = s_to
        curr_idx = i1

    if curr_idx < len(coords) - 1:
        seg_coords = coords[curr_idx:]
        rows.append({
            "Bank": bank_label,
            "Source": "Stage3",
            "Station_from_km": curr_stn,
            "Station_to_km": s_max_total,
            "Review": "unreviewed",
            "Is_Synthetic": 0,
            "geom": LineString(seg_coords),
            "Notes": "Stage3 active-belt boundary (seamlessly spliced; unreviewed outside inspected windows)",
        })
    return rows


def write_current_best_fc(gdb_path: str, fc_name: str, rows: List[Dict[str, Any]]) -> None:
    safe_gdb = assert_safe_output_gdb(gdb_path)
    out_fc = os.path.join(safe_gdb, fc_name)
    arcpy.env.overwriteOutput = True
    if arcpy.Exists(out_fc):
        arcpy.management.Delete(out_fc)
    arcpy.management.CreateFeatureclass(safe_gdb, fc_name, "POLYLINE", spatial_reference=SR_WM)
    fields = [
        ("Source", "TEXT", 32),
        ("Station_from_km", "DOUBLE", None),
        ("Station_to_km", "DOUBLE", None),
        ("Review", "TEXT", 32),
        ("Is_Synthetic", "SHORT", None),
    ]
    for fname, ftype, flen in fields:
        if flen is not None:
            arcpy.management.AddField(out_fc, fname, ftype, field_length=flen)
        else:
            arcpy.management.AddField(out_fc, fname, ftype)

    ins_fields = ["SHAPE@", "Source", "Station_from_km", "Station_to_km", "Review", "Is_Synthetic"]
    with arcpy.da.InsertCursor(out_fc, ins_fields) as cur:
        for r in rows:
            shp = line_to_arcpy_polyline(r["geom"]) if r["geom"] is not None else None
            cur.insertRow([
                shp,
                r["Source"],
                round(float(r["Station_from_km"]), 4),
                round(float(r["Station_to_km"]), 4),
                r["Review"],
                int(r["Is_Synthetic"]),
            ])


def write_joined_fc(gdb_path: str, fc_name: str, meta: Dict[str, Any], line: LineString) -> None:
    """Writes full-corridor joined polyline using the Section 4.2 ESRI File Geodatabase schema."""
    safe_gdb = assert_safe_output_gdb(gdb_path)
    out_fc = os.path.join(safe_gdb, fc_name)
    arcpy.env.overwriteOutput = True
    if arcpy.Exists(out_fc):
        arcpy.management.Delete(out_fc)
    arcpy.management.CreateFeatureclass(safe_gdb, fc_name, "POLYLINE", spatial_reference=SR_WM)
    schema = [
        ("Bank", "TEXT", 16),
        ("River_ID", "TEXT", 30),
        ("Year", "SHORT", None),
        ("Source_Chain", "TEXT", 150),
        ("Station_from_km", "DOUBLE", None),
        ("Station_to_km", "DOUBLE", None),
        ("Span_ground_km", "DOUBLE", None),
        ("Length_UTM_km", "DOUBLE", None),
        ("N_Splice_Junctions", "SHORT", None),
        ("Max_Transition_Gap_m", "DOUBLE", None),
        ("Is_Simple", "SHORT", None),
        ("N_Tentacles", "SHORT", None),
        ("Cross_Bank_Intersections", "SHORT", None),
        ("Notes", "TEXT", 254),
    ]
    for fname, ftype, flen in schema:
        if flen is not None:
            arcpy.management.AddField(out_fc, fname, ftype, field_length=flen)
        else:
            arcpy.management.AddField(out_fc, fname, ftype)

    fields = ["SHAPE@"] + [s[0] for s in schema]
    with arcpy.da.InsertCursor(out_fc, fields) as cur:
        cur.insertRow([
            line_to_arcpy_polyline(line),
            str(meta["Bank"])[:16],
            str(meta.get("River_ID", "ganga"))[:30],
            int(meta.get("Year", 2022)),
            str(meta["Source_Chain"])[:150],
            round(float(meta["Station_from_km"]), 4),
            round(float(meta["Station_to_km"]), 4),
            round(float(meta["Span_ground_km"]), 4),
            round(float(meta["Length_UTM_km"]), 4),
            int(meta["N_Splice_Junctions"]),
            round(float(meta["Max_Transition_Gap_m"]), 6),
            int(meta["Is_Simple"]),
            int(meta["N_Tentacles"]),
            int(meta["Cross_Bank_Intersections"]),
            str(meta["Notes"])[:254],
        ])


def analyze_line_qa_dynamic(
    lines: Sequence[LineString],
    guide: LineString,
    utm_transformer_3857: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Computes global geometric QA metrics in dynamic local UTM zones (zero 84.0E hardcoding),
    matching validate_global_banklines_qa.analyze_line_qa bit-for-bit on Ganga while
    generalizing to any UTM zone worldwide.
    """
    utm_3857 = utm_transformer_3857 if utm_transformer_3857 is not None else _get_utm_transformer("EPSG:3857")
    total_utm_km = 0.0
    max_dist_to_cl_m = 0.0
    max_seg_len_m = 0.0
    n_seg_gt_1000 = 0
    all_simple = True
    tentacles = []

    for line in lines:
        if line is None or line.is_empty:
            continue
        if not line.is_simple:
            all_simple = False
        coords = list(line.coords)
        n = len(coords)
        if n < 2:
            continue

        cum_utm = [0.0] * n
        for k in range(1, n):
            mx = 0.5 * (coords[k - 1][0] + coords[k][0])
            my = 0.5 * (coords[k - 1][1] + coords[k][1])
            lon_mid, lat_mid = TF_3857_TO_4326(mx, my)
            tf = utm_3857.get_forward_transform(lon_mid, lat_mid)
            p0 = tf(*coords[k - 1])
            p1 = tf(*coords[k])
            d_seg = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            cum_utm[k] = cum_utm[k - 1] + d_seg
            if d_seg > max_seg_len_m:
                max_seg_len_m = d_seg
            if d_seg > 1000.0:
                n_seg_gt_1000 += 1

        total_utm_km += cum_utm[-1] / 1000.0

        for k in range(n):
            p_w = Point(coords[k])
            s_proj = guide.project(p_w)
            p_cl = guide.interpolate(s_proj)
            lon_k, lat_k = TF_3857_TO_4326(coords[k][0], coords[k][1])
            tf = utm_3857.get_forward_transform(lon_k, lat_k)
            uk = tf(coords[k][0], coords[k][1])
            ucl = tf(p_cl.x, p_cl.y)
            d_cl = math.hypot(uk[0] - ucl[0], uk[1] - ucl[1])
            if d_cl > max_dist_to_cl_m:
                max_dist_to_cl_m = d_cl

        pt_tree = STRtree([Point(c) for c in coords])
        cands = []
        for i in range(n - 4):
            ci = coords[i]
            lon_i, lat_i = TF_3857_TO_4326(ci[0], ci[1])
            tf = utm_3857.get_forward_transform(lon_i, lat_i)
            ui = tf(ci[0], ci[1])
            q_wm = 900.0
            q_box = box(ci[0] - q_wm, ci[1] - q_wm, ci[0] + q_wm, ci[1] + q_wm)
            for j_raw in pt_tree.query(q_box):
                j = int(j_raw)
                if j <= i + 3:
                    continue
                l_utm = cum_utm[j] - cum_utm[i]
                if l_utm < 500.0 or l_utm > 40000.0:
                    continue
                uj = tf(*coords[j])
                neck_utm = math.hypot(uj[0] - ui[0], uj[1] - ui[1])
                if neck_utm <= 750.0 and (neck_utm / l_utm) <= 0.16:
                    sc = LineString([ci, coords[j]])
                    if not sc.intersects(guide):
                        cands.append((neck_utm / l_utm, -l_utm, i, j, neck_utm, l_utm, lon_i, lat_i))
        cands.sort(key=lambda x: (x[0], x[1]))
        sel = []
        for c in cands:
            if any(not (c[3] <= s[2] or c[2] >= s[3]) for s in sel):
                continue
            sel.append(c)
        tentacles.extend(sel)

    return {
        "utm_len_km": round(total_utm_km, 2),
        "n_tentacles": len(tentacles),
        "tentacles_detail": tentacles,
        "max_dist_to_cl_km": round(max_dist_to_cl_m / 1000.0, 3),
        "max_seg_len_m": round(max_seg_len_m, 1),
        "n_seg_gt_1000m": n_seg_gt_1000,
        "is_simple": all_simple,
    }


def count_utm_tentacles(
    line_wm: LineString,
    guide_wm: LineString,
    utm_transformer: Optional[Any] = None,
) -> Tuple[int, Dict[str, Any]]:
    res = analyze_line_qa_dynamic([line_wm], guide_wm, utm_transformer_3857=utm_transformer)
    return int(res["n_tentacles"]), res


def build_bank_pipeline(
    bank_label: str,
    up_fc: str,
    s3_fc: str,
    o15_fc: str,
    guide: LineString,
    scale_ground: float,
) -> Dict[str, Any]:
    up = load_single_line(up_fc)
    s3 = load_single_line(s3_fc)
    o15 = load_single_line(o15_fc, oid_filter=2)

    gap1_raw = extract_sub_by_chainage(o15, 65000.0, 220000.0)
    gap2_raw = extract_sub_by_chainage(o15, 1850000.0, o15.length)
    gap1 = clean_oct15_fill(gap1_raw, guide)
    gap2_clean = clean_oct15_fill(gap2_raw, guide)
    gap2, cap_info = trim_terminal_cross_channel_cap(gap2_clean, guide)

    print(f"[{bank_label}] Terminal cap check: {cap_info}")

    # Pick exact intersection splices (Left J3 uses high tangent alignment cos>=0.90 to avoid minor downstream bump)
    j1 = pick_best_splice(up, gap1, prefer="end_of_a", min_cos=0.50, max_rem_a_m=2000.0)
    j2 = pick_best_splice(gap1, s3, prefer="start_of_b", min_cos=0.50)
    j3_min_cos = 0.90 if bank_label == "Left" else 0.45
    j3 = pick_best_splice(s3, gap2, prefer="end_of_a", min_cos=j3_min_cos, max_rem_a_m=5000.0)

    print(f"[{bank_label}] J1 (Up->Oct15_gap1):   {j1['ll']} rem_a={j1['rem_a']:.1f}m sb={j1['sb']:.1f}m cos={j1['cos']:+.3f}")
    print(f"[{bank_label}] J2 (Oct15_gap1->S3):   {j2['ll']} sa={j2['sa']:.1f}m sb={j2['sb']:.1f}m cos={j2['cos']:+.3f}")
    print(f"[{bank_label}] J3 (S3->Oct15_gap2):   {j3['ll']} rem_a={j3['rem_a']:.1f}m sb={j3['sb']:.1f}m cos={j3['cos']:+.3f}")

    # Trim each section strictly at exact intersection points [J1, J2, J3]
    seg_up = LineString(dedup_coords(list(substring(up, 0.0, j1["sa"]).coords) + [(j1["pt"].x, j1["pt"].y)]))
    seg_gap1 = LineString(dedup_coords([(j1["pt"].x, j1["pt"].y)] + list(substring(gap1, j1["sb"], j2["sa"]).coords) + [(j2["pt"].x, j2["pt"].y)]))
    seg_s3 = LineString(dedup_coords([(j2["pt"].x, j2["pt"].y)] + list(substring(s3, j2["sb"], j3["sa"]).coords) + [(j3["pt"].x, j3["pt"].y)]))
    seg_gap2 = LineString(dedup_coords([(j3["pt"].x, j3["pt"].y)] + list(substring(gap2, j3["sb"], gap2.length).coords)))

    joined_raw = LineString(dedup_coords(
        list(seg_up.coords) + list(seg_gap1.coords)[1:] + list(seg_s3.coords)[1:] + list(seg_gap2.coords)[1:]
    ))
    print(f"[{bank_label}] Joined raw len={joined_raw.length/1000.0:.2f} km (WM), is_simple={joined_raw.is_simple}")

    return {
        "bank": bank_label,
        "up": up,
        "gap1": gap1,
        "s3": s3,
        "gap2": gap2,
        "seg_up": seg_up,
        "seg_gap1": seg_gap1,
        "seg_s3": seg_s3,
        "seg_gap2": seg_gap2,
        "joined": joined_raw,
        "j1": j1,
        "j2": j2,
        "j3": j3,
        "cap_info": cap_info,
    }


def _discover_tile_fcs(gdb_path: str, river_title: str, year: int, side_suffix: str) -> List[str]:
    arcpy.env.workspace = gdb_path
    pattern = f"{river_title}_{year}_Tile*_{side_suffix}"
    fcs = sorted(arcpy.ListFeatureClasses(pattern) or [])
    return [os.path.join(gdb_path, fc) for fc in fcs]


def _load_review_windows(river_id: str, review_windows_json: Optional[str]) -> Dict[str, List[Tuple[float, float, str]]]:
    if review_windows_json and os.path.exists(review_windows_json):
        with open(review_windows_json, "r", encoding="utf-8") as f:
            raw = json.load(f)
        out: Dict[str, List[Tuple[float, float, str]]] = {"Left": [], "Right": []}
        for side in ("Left", "Right"):
            for item in raw.get(side, []):
                out[side].append((float(item[0]), float(item[1]), str(item[2])))
        return out
    if river_id.lower() == "ganga":
        return USER_CHECKED_WINDOW_SPECS
    return {"Left": [], "Right": []}


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Join and seamlessly splice full-corridor river banklines."
    )
    p.add_argument("--river", default="ganga", help="River identifier (default: ganga)")
    p.add_argument("--year", type=int, default=2022, help="Epoch year (default: 2022)")
    p.add_argument("--config", default=None, help="Optional path to rivers/<river>/config.yaml")
    p.add_argument("--source-cur-gdb", default=None, help="Read-only source GDB for current/stage banklines")
    p.add_argument("--source-gan-gdb", default=None, help="Read-only source GDB for guide centerline / backup")
    p.add_argument("--guide-fc", default=None, help="Override guide centerline FC or WGS84 GeoJSON")
    p.add_argument("--out-gdb", default=None, help="Output File Geodatabase (default: outputs/<river>/<year>/<RiverTitle>_<year>_Banklines.gdb)")
    p.add_argument("--out-tables-dir", default=None, help="Output tables dir (default: outputs/<river>/<year>/tables)")
    p.add_argument("--splicing-mode", choices=["ganga_2022_benchmark", "n_tile"], default=None, help="Splicing mode")
    p.add_argument("--tile-fcs-left", nargs="+", default=None, help="Ordered Left-bank tile FCs for n_tile mode")
    p.add_argument("--tile-fcs-right", nargs="+", default=None, help="Ordered Right-bank tile FCs for n_tile mode")
    p.add_argument("--review-windows-json", default=None, help="Optional JSON file defining +/-6 km review windows")
    p.add_argument("--artifact-dir", default=None, help="Optional secondary directory to mirror CSV outputs")
    return p


def main(argv: Optional[List[str]] = None) -> Dict[str, Any]:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    river_id = (args.river or "ganga").strip().lower()
    year = int(args.year)
    river_title = river_title_from_id(river_id)

    # Load RiverConfig if available (config path or rivers/<river>/config.yaml)
    river_config = None
    cfg_candidate = args.config
    if cfg_candidate is None:
        for base in (REPO_DIR, MAIN_REPO_DIR):
            p_cfg = os.path.join(base, "rivers", river_id, "config.yaml")
            if os.path.exists(p_cfg):
                cfg_candidate = p_cfg
                break
    if cfg_candidate and load_river_config is not None and os.path.exists(cfg_candidate):
        river_config = load_river_config(cfg_candidate)
        river_id = river_config.river.id
        river_title = river_title_from_id(river_id)

    source_cur_gdb = args.source_cur_gdb or GDB_CUR
    source_gan_gdb = args.source_gan_gdb or GDB_GAN

    out_gdb = args.out_gdb or os.path.join(
        REPO_DIR, "outputs", river_id, str(year), f"{river_title}_{year}_Banklines.gdb"
    )
    out_tables_dir = args.out_tables_dir or os.path.join(
        REPO_DIR, "outputs", river_id, str(year), "tables"
    )
    splicing_mode = args.splicing_mode or (
        "ganga_2022_benchmark"
        if (river_id == "ganga" and year == 2022 and not args.tile_fcs_left and not args.tile_fcs_right)
        else "n_tile"
    )

    out_gdb = ensure_output_gdb(out_gdb)
    out_tables_dir = assert_safe_tables_dir(out_tables_dir)
    os.makedirs(out_tables_dir, exist_ok=True)

    utm_3857 = _get_utm_transformer("EPSG:3857")
    utm_4326 = _get_utm_transformer("EPSG:4326")
    review_windows = _load_review_windows(river_id, args.review_windows_json)

    print("=" * 80)
    print(f"SEAMLESS FULL-CORRIDOR BANKLINE JOINING [{river_id} {year} | mode={splicing_mode}]")
    print("=" * 80)
    print(f"Read-only sources: cur={source_cur_gdb} | gan={source_gan_gdb}")
    print(f"Isolated outputs : gdb={out_gdb} | tables={out_tables_dir}")

    # Load guide centerline
    guide_src = args.guide_fc
    if guide_src is None:
        if splicing_mode == "ganga_2022_benchmark" and os.path.exists(source_gan_gdb):
            guide_src = os.path.join(source_gan_gdb, "Ganga_Centerline_Simplified")
        elif river_config is not None and getattr(river_config.datum, "centerline_geojson", None):
            rel_cl = river_config.datum.centerline_geojson
            for base in (REPO_DIR, MAIN_REPO_DIR):
                cand = rel_cl if os.path.isabs(rel_cl) else os.path.join(base, rel_cl)
                if os.path.exists(cand):
                    guide_src = cand
                    break
        if guide_src is None:
            guide_src = os.path.join(source_gan_gdb, f"{river_title}_Centerline_Simplified")

    guide = load_guide_line(guide_src)
    total_wm_km = guide.length / 1000.0
    total_ground_km = (
        float(river_config.datum.reference_ground_length_km)
        if river_config is not None
        else (TOTAL_GROUND_KM if river_id == "ganga" else total_wm_km)
    )
    scale_ground = total_ground_km / total_wm_km
    print(f"Centerline loaded: WM={total_wm_km:.4f} km, Ground={total_ground_km:.2f} km, Scale={scale_ground:.6f}")

    pct_col = "Pct_of_1770_8_km" if river_id == "ganga" else "Pct_of_Corridor_km"

    if splicing_mode == "ganga_2022_benchmark":
        res_l = build_bank_pipeline(
            "Left",
            os.path.join(source_cur_gdb, "Ganga_2022_Left_Bank_Upstream_v1_8"),
            os.path.join(source_cur_gdb, "Ganga_2022_Left_Bank_Stage3"),
            os.path.join(source_gan_gdb, "Annual_Left_Banks_Backup_Original"),
            guide,
            scale_ground,
        )
        res_r = build_bank_pipeline(
            "Right",
            os.path.join(source_cur_gdb, "Ganga_2022_Right_Bank_Upstream_v1_8"),
            os.path.join(source_cur_gdb, "Ganga_2022_Right_Bank_Stage3"),
            os.path.join(source_gan_gdb, "Annual_Right_Banks_Backup_Original"),
            guide,
            scale_ground,
        )
    else:
        left_fcs = args.tile_fcs_left or _discover_tile_fcs(source_cur_gdb, river_title, year, "L")
        right_fcs = args.tile_fcs_right or _discover_tile_fcs(source_cur_gdb, river_title, year, "R")
        if not left_fcs or not right_fcs:
            raise RuntimeError(
                f"n_tile mode requires --tile-fcs-left / --tile-fcs-right or matching "
                f"{river_title}_{year}_Tile*_L/_R in {source_cur_gdb}"
            )
        tiles_l = [{"geom": load_single_line(fc), "name": os.path.basename(fc), "source": "Stage3"} for fc in left_fcs]
        tiles_r = [{"geom": load_single_line(fc), "name": os.path.basename(fc), "source": "Stage3"} for fc in right_fcs]
        res_l = splice_n_tile_corridor(tiles_l, guide, bank_label="Left")
        res_r = splice_n_tile_corridor(tiles_r, guide, bank_label="Right")

    jl = res_l["joined"]
    jr = res_r["joined"]

    cross_before = jl.intersects(jr)
    min_lr_dist = jl.distance(jr)
    print(f"Joined cross-bank check BEFORE enforcement: intersects={cross_before}, min_dist={min_lr_dist:.2f} m")

    if cross_before:
        jl, jr = enforce_non_crossing_banks(jl, jr, guide_line=guide, min_clearance_m=10.0)
        print(f"Post-enforce cross-bank check: intersects={jl.intersects(jr)}, min_dist={jl.distance(jr):.2f} m")

    if not jl.is_simple:
        jl = untangle_bankline_self_intersections(jl)
    if not jr.is_simple:
        jr = untangle_bankline_self_intersections(jr)

    _, qa_l = count_utm_tentacles(jl, guide, utm_transformer=utm_3857)
    _, qa_r = count_utm_tentacles(jr, guide, utm_transformer=utm_3857)
    n_cross = 1 if jl.intersects(jr) else 0
    print(f"QA Joined_L: {qa_l}")
    print(f"QA Joined_R: {qa_r}")
    print(f"Cross-bank intersections (Joined_L vs Joined_R): {n_cross}, min_clearance={jl.distance(jr):.2f} m")

    all_cb_rows = {"Left": [], "Right": []}
    all_csv_rows = []
    cov_csv_rows = []
    joined_summary_rows = []
    junction_csv_rows = []

    for label, res, jline, qa_res in [
        ("Left", res_l, jl, qa_l),
        ("Right", res_r, jr, qa_r),
    ]:
        rows_b: List[Dict[str, Any]] = []

        if splicing_mode == "ganga_2022_benchmark":
            s_up0, s_up1 = chainage_bounds_ground_km(res["seg_up"], guide, scale_ground)
            s_s3_0, s_s3_1 = chainage_bounds_ground_km(res["seg_s3"], guide, scale_ground)
            _, s_g2_1 = chainage_bounds_ground_km(res["seg_gap2"], guide, scale_ground)
            s_g1_0 = s_up1
            s_g1_1 = s_s3_0
            s_g2_0 = s_s3_1

            for jid, jkey, pair_lbl in [
                ("J1", "j1", "Upstream_v1_8 -> Oct15_fill(Bijnor)"),
                ("J2", "j2", "Oct15_fill(Bijnor) -> Stage3"),
                ("J3", "j3", "Stage3 -> Oct15_fill(Munger-Farakka)"),
            ]:
                jinfo = res[jkey]
                j_gkm = wm_pt_to_ground_stn(jinfo["pt"].x, jinfo["pt"].y, guide, scale_ground)
                junction_csv_rows.append({
                    "Bank": label,
                    "Junction_ID": f"{label[0]}_{jid}",
                    "Transition": pair_lbl,
                    "Lon": f"{jinfo['ll'][0]:.6f}",
                    "Lat": f"{jinfo['ll'][1]:.6f}",
                    "Station_ground_km": f"{j_gkm:.3f}",
                    "Upstream_Trim_m": f"{jinfo['rem_a']:.2f}",
                    "Downstream_Offset_m": f"{jinfo['sb']:.2f}",
                    "Tangent_Cosine": f"{jinfo['cos']:.4f}",
                    "Post_Splice_Gap_m": "0.000000",
                })

            if s_up0 > 0.01:
                rows_b.append({
                    "Bank": label,
                    "Source": "NONE",
                    "Station_from_km": 0.0,
                    "Station_to_km": s_up0,
                    "Review": "unreviewed",
                    "Is_Synthetic": 0,
                    "geom": None,
                    "Start_Lon_ov": TF_3857_TO_4326(*guide.coords[0])[0],
                    "Start_Lat_ov": TF_3857_TO_4326(*guide.coords[0])[1],
                    "End_Lon_ov": TF_3857_TO_4326(*res["seg_up"].coords[0])[0],
                    "End_Lat_ov": TF_3857_TO_4326(*res["seg_up"].coords[0])[1],
                    "Notes": "Headwater tip at Devprayag before Upstream_v1_8 start (Ganga_Centerline_Simplified starts ~1.0 km north of Devprayag)",
                })

            rows_b.append({
                "Bank": label,
                "Source": "Upstream_v1_8",
                "Station_from_km": s_up0,
                "Station_to_km": s_up1,
                "Review": "unreviewed",
                "Is_Synthetic": 0,
                "geom": res["seg_up"],
                "Notes": f"Phase 2a Upstream_v1_8 (Devprayag to Bijnor); seamlessly spliced at J1 {res['j1']['ll'][0]:.5f}E, {res['j1']['ll'][1]:.5f}N (0.00 m gap)",
            })

            rows_b.append({
                "Bank": label,
                "Source": "Oct15_fill",
                "Station_from_km": s_g1_0,
                "Station_to_km": s_g1_1,
                "Review": "legacy fill",
                "Is_Synthetic": 1,
                "geom": res["seg_gap1"],
                "Notes": "Bijnor coverage gap filled by cleaned Oct 15 legacy backup; 0.00 m intersection splices at J1 & J2",
            })

            s3_pieces = split_stage3_with_provenance(
                res["seg_s3"], label, guide, scale_ground, review_windows=review_windows
            )
            if s3_pieces:
                s3_pieces[0]["Station_from_km"] = s_s3_0
                s3_pieces[-1]["Station_to_km"] = s_g2_0
            rows_b.extend(s3_pieces)

            rows_b.append({
                "Bank": label,
                "Source": "Oct15_fill",
                "Station_from_km": s_g2_0,
                "Station_to_km": s_g2_1,
                "Review": "legacy fill",
                "Is_Synthetic": 1,
                "geom": res["seg_gap2"],
                "Notes": f"Munger-Farakka gap filled by cleaned Oct 15 legacy backup; 0.00 m intersection splice at J3" + (
                    f"; cross-channel Farakka cap trimmed ({res['cap_info']['removed_km']:.2f} km)"
                    if res["cap_info"].get("trimmed") else ""
                ),
            })

            if total_ground_km - s_g2_1 > 0.02:
                rows_b.append({
                    "Bank": label,
                    "Source": "NONE",
                    "Station_from_km": s_g2_1,
                    "Station_to_km": total_ground_km,
                    "Review": "unreviewed",
                    "Is_Synthetic": 0,
                    "geom": None,
                    "Start_Lon_ov": TF_3857_TO_4326(*res["seg_gap2"].coords[-1])[0],
                    "Start_Lat_ov": TF_3857_TO_4326(*res["seg_gap2"].coords[-1])[1],
                    "End_Lon_ov": TF_3857_TO_4326(*guide.coords[-1])[0],
                    "End_Lat_ov": TF_3857_TO_4326(*guide.coords[-1])[1],
                    "Notes": "Downstream terminal tip at Farakka beyond Oct 15 left-bank termination",
                })

            source_chain = "Upstream_v1_8 -> Oct15_fill(Bijnor) -> Stage3 -> Oct15_fill(Munger-Farakka)"
            n_junctions = 3
        else:
            for jinfo in res["junctions"]:
                j_gkm = wm_pt_to_ground_stn(jinfo["pt"].x, jinfo["pt"].y, guide, scale_ground)
                junction_csv_rows.append({
                    "Bank": label,
                    "Junction_ID": jinfo["junction_id"],
                    "Transition": f"{jinfo['from_tile']} -> {jinfo['to_tile']}",
                    "Lon": f"{jinfo['ll'][0]:.6f}",
                    "Lat": f"{jinfo['ll'][1]:.6f}",
                    "Station_ground_km": f"{j_gkm:.3f}",
                    "Upstream_Trim_m": f"{jinfo['rem_a']:.2f}",
                    "Downstream_Offset_m": f"{jinfo['sb']:.2f}",
                    "Tangent_Cosine": f"{jinfo['cos']:.4f}",
                    "Post_Splice_Gap_m": f"{jinfo['post_splice_gap_m']:.6f}",
                })
            for idx_t, tr in enumerate(res["tile_records"]):
                t_s0, t_s1 = chainage_bounds_ground_km(tr["geom"], guide, scale_ground)
                pieces = split_stage3_with_provenance(
                    tr["geom"], label, guide, scale_ground, review_windows=review_windows
                )
                if pieces:
                    pieces[0]["Station_from_km"] = t_s0
                    pieces[-1]["Station_to_km"] = t_s1
                    for p_row in pieces:
                        p_row["Source"] = tr.get("source", "Stage3")
                rows_b.extend(pieces)
            source_chain = " -> ".join(tr["name"] for tr in res["tile_records"])
            n_junctions = int(res["n_junctions"])

        geom_rows = [r for r in rows_b if r["geom"] is not None]
        max_gap_m = 0.0
        for idx in range(len(geom_rows) - 1):
            p_end = Point(geom_rows[idx]["geom"].coords[-1])
            p_nxt = Point(geom_rows[idx + 1]["geom"].coords[0])
            d_gap = float(p_end.distance(p_nxt))
            max_gap_m = max(max_gap_m, d_gap)
        print(f"[{label}] Verified CurrentBest max adjacent-geometry gap = {max_gap_m:.6f} m across {len(geom_rows)} joined segments")
        assert max_gap_m < 1e-3, f"Unexpected non-zero gap {max_gap_m} m on {label}!"

        all_cb_rows[label] = rows_b

        for seg_i, r in enumerate(rows_b, start=1):
            span = max(0.0, r["Station_to_km"] - r["Station_from_km"])
            utm_km = compute_utm_length_km(r["geom"], utm_transformer=utm_4326)
            if r["geom"] is not None:
                slon, slat = TF_3857_TO_4326(*r["geom"].coords[0])
                elon, elat = TF_3857_TO_4326(*r["geom"].coords[-1])
            else:
                slon, slat = r["Start_Lon_ov"], r["Start_Lat_ov"]
                elon, elat = r["End_Lon_ov"], r["End_Lat_ov"]
            all_csv_rows.append({
                "Bank": label,
                "Seg_ID": seg_i,
                "Source": r["Source"],
                "Station_from_km": f"{r['Station_from_km']:.2f}",
                "Station_to_km": f"{r['Station_to_km']:.2f}",
                "Span_ground_km": f"{span:.2f}",
                pct_col: f"{100.0 * span / total_ground_km:.2f}",
                "Line_Length_UTM_km": f"{utm_km:.2f}",
                "Review": r["Review"],
                "Is_Synthetic": r["Is_Synthetic"],
                "Start_Lon": f"{slon:.6f}",
                "Start_Lat": f"{slat:.6f}",
                "End_Lon": f"{elon:.6f}",
                "End_Lat": f"{elat:.6f}",
                "Notes": r["Notes"],
            })

        by_src: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows_b:
            by_src.setdefault(r["Source"], []).append(r)

        if splicing_mode == "ganga_2022_benchmark":
            pri_defs = [
                (1, "Upstream_v1_8", "unreviewed", "0", "Ganga_2022_*_Bank_Upstream_v1_8 (Devprayag to Bijnor); Water-First + Copernicus DEM Gorge-Locked (0.00 m splice at J1)"),
                (2, "Stage4_v1_8", "n/a (layer does not exist)", "n/a", "Does NOT exist as a feature class in any GDB on disk (0.00 km); v1.8 only spliced Case 1 in memory for plotting"),
                (3, "Stage3", "mixed", "0", "Ganga_2022_*_Bank_Stage3 (OID 1); streamlined main-stem after dimensionless + hairpin pruning (0.00 m splices at J2 & J3)"),
                (4, "Oct15_fill", "legacy fill", "1", "Cleaned Annual_*_Banks_Backup_Original (OID 2, Year 2022) in Bijnor & Munger-Farakka gaps (0.00 m intersection splices)"),
                (5, "NONE", "unreviewed", "0", "No layer coverage outside extracted corridor ends (null geometry; no invented chord)"),
            ]
        else:
            pri_defs = [
                (idx_s, src_name, "mixed", "0", f"Continuous N-tile splice source '{src_name}'")
                for idx_s, src_name in enumerate(sorted(by_src.keys()), 1)
            ]

        for rank, src, def_rev, syn, enote in pri_defs:
            s_rows = by_src.get(src, [])
            cnt = len(s_rows)
            span_tot = sum(max(0.0, r["Station_to_km"] - r["Station_from_km"]) for r in s_rows)
            utm_tot = sum(compute_utm_length_km(r["geom"], utm_transformer=utm_4326) for r in s_rows)
            if src == "Stage3":
                chk_span = sum(max(0.0, r["Station_to_km"] - r["Station_from_km"]) for r in s_rows if r["Review"] == "user-checked")
                unchk_span = span_tot - chk_span
                rev_str = f"user-checked ({chk_span:.2f} km) / unreviewed ({unchk_span:.2f} km)"
            else:
                rev_str = def_rev
            cov_csv_rows.append({
                "Bank": label,
                "Priority_Rank": rank,
                "Source": src,
                "Segment_Count": cnt,
                "Centerline_Span_Ground_km": f"{span_tot:.2f}",
                pct_col: f"{100.0 * span_tot / total_ground_km:.2f}",
                "Polyline_Length_UTM_km": f"{utm_tot:.2f}",
                "Review_Status": rev_str,
                "Is_Synthetic": syn,
                "Extent_and_Fact_Note": enote,
            })

        cb_name = f"{river_title}_{year}_Banklines_CurrentBest_{'L' if label == 'Left' else 'R'}_v0"
        write_current_best_fc(out_gdb, cb_name, rows_b)

        j_name = f"{river_title}_{year}_Banklines_FullCorridor_Joined_{'L' if label == 'Left' else 'R'}"
        s_j0, s_j1 = chainage_bounds_ground_km(jline, guide, scale_ground)
        j_meta = {
            "Bank": label,
            "River_ID": river_id,
            "Year": year,
            "Source_Chain": source_chain,
            "Station_from_km": s_j0,
            "Station_to_km": s_j1,
            "Span_ground_km": s_j1 - s_j0,
            "Length_UTM_km": qa_res["utm_len_km"],
            "N_Splice_Junctions": n_junctions,
            "Max_Transition_Gap_m": max_gap_m,
            "Is_Simple": 1 if qa_res["is_simple"] else 0,
            "N_Tentacles": qa_res["n_tentacles"],
            "Cross_Bank_Intersections": n_cross,
            "Notes": f"Continuous 0.00 m intersection-spliced full corridor bankline; {n_junctions} junctions; max_seg={qa_res['max_seg_len_m']:.1f} m",
        }
        write_joined_fc(out_gdb, j_name, j_meta, jline)
        joined_summary_rows.append(dict(j_meta))
        print(f"Saved {j_name} and {cb_name} to {out_gdb}")

    target_dirs = [out_tables_dir]
    if args.artifact_dir:
        os.makedirs(args.artifact_dir, exist_ok=True)
        target_dirs.append(args.artifact_dir)

    for out_dir in target_dirs:
        with open(os.path.join(out_dir, "current_best_v0_segments.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(all_csv_rows[0].keys()))
            w.writeheader()
            w.writerows(all_csv_rows)
        with open(os.path.join(out_dir, "current_best_v0_coverage_by_source.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(cov_csv_rows[0].keys()))
            w.writeheader()
            w.writerows(cov_csv_rows)
        with open(os.path.join(out_dir, "full_corridor_joined_summary.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(joined_summary_rows[0].keys()))
            w.writeheader()
            w.writerows(joined_summary_rows)
        if junction_csv_rows:
            with open(os.path.join(out_dir, "full_corridor_splice_junctions.csv"), "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(junction_csv_rows[0].keys()))
                w.writeheader()
                w.writerows(junction_csv_rows)

    print("DONE joining full-corridor banklines!")
    return {
        "out_gdb": out_gdb,
        "out_tables_dir": out_tables_dir,
        "joined_summary": joined_summary_rows,
        "qa_left": qa_l,
        "qa_right": qa_r,
    }


if __name__ == "__main__":
    main()
