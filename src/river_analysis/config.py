# -*- coding: utf-8 -*-
"""
river_analysis.config
=====================

Pure-Python declarative multi-river / multi-year YAML configuration dataclasses,
schema validator, and loader (`load_river_config`), with ZERO ArcPy dependency.
"""

from __future__ import annotations

import datetime
import math
import os
import re
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Union

import yaml

VALID_CONFINEMENT_TYPES = frozenset({"confined", "semi_confined", "alluvial", "braided"})
VALID_SENSORS = frozenset(
    {"SENTINEL_2", "LANDSAT_89", "LANDSAT_8", "LANDSAT_9", "LANDSAT_5", "LANDSAT_7"}
)
_MM_DD_RE = re.compile(r"^\d{2}-\d{2}$")
_INT_TOKEN_RE = re.compile(r"^[+-]?\d+$")
_MONTH_NAME_MAP: Dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def _require_dict(mapping: Any, ctx: str) -> Dict[str, Any]:
    if not isinstance(mapping, dict):
        raise ValueError(f"Expected mapping/dict for '{ctx}', got {type(mapping).__name__}")
    return mapping


def _require_str(mapping: Dict[str, Any], key: str, ctx: str, allow_empty: bool = False) -> str:
    if key not in mapping:
        raise ValueError(f"Missing required field '{ctx}.{key}'")
    val = mapping[key]
    if not isinstance(val, str):
        raise ValueError(f"Field '{ctx}.{key}' must be a string, got {type(val).__name__}")
    if not allow_empty and not val.strip():
        raise ValueError(f"Field '{ctx}.{key}' must be a non-empty string")
    return val


def _require_bool(mapping: Dict[str, Any], key: str, ctx: str) -> bool:
    if key not in mapping:
        raise ValueError(f"Missing required field '{ctx}.{key}'")
    val = mapping[key]
    if not isinstance(val, bool):
        raise ValueError(f"Field '{ctx}.{key}' must be a boolean, got {type(val).__name__}")
    return val


def _require_int(mapping: Dict[str, Any], key: str, ctx: str) -> int:
    if key not in mapping:
        raise ValueError(f"Missing required field '{ctx}.{key}'")
    val = mapping[key]
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"Field '{ctx}.{key}' must be an integer, got {type(val).__name__}")
    return int(val)


def _require_float(
    mapping: Dict[str, Any],
    key: str,
    ctx: str,
    *,
    allow_inf: bool = False,
    min_val: Optional[float] = None,
    strictly_greater_than: Optional[float] = None,
    max_val: Optional[float] = None,
) -> float:
    if key not in mapping:
        raise ValueError(f"Missing required field '{ctx}.{key}'")
    raw = mapping[key]
    if isinstance(raw, str) and allow_inf and raw.strip().lower() in {"inf", "+inf", ".inf"}:
        val = float("inf")
    elif isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"Field '{ctx}.{key}' must be a number, got {type(raw).__name__}")
    else:
        val = float(raw)

    if math.isnan(val) or (math.isinf(val) and not allow_inf) or val == float("-inf"):
        raise ValueError(f"Field '{ctx}.{key}' has invalid numeric value: {raw!r}")
    if min_val is not None and val < min_val:
        raise ValueError(f"Field '{ctx}.{key}'={val} must be >= {min_val}")
    if strictly_greater_than is not None and val <= strictly_greater_than:
        raise ValueError(f"Field '{ctx}.{key}'={val} must be > {strictly_greater_than}")
    if max_val is not None and val > max_val:
        raise ValueError(f"Field '{ctx}.{key}'={val} must be <= {max_val}")
    return val


def _validate_mm_dd(val: str, field_name: str) -> str:
    if not _MM_DD_RE.match(val):
        raise ValueError(f"Field '{field_name}' must be in 'MM-DD' format, got {val!r}")
    try:
        datetime.datetime.strptime(f"2020-{val}", "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Field '{field_name}' has invalid calendar date {val!r}: {exc}") from exc
    return val


def _parse_single_month(token: Any, field_name: str = "exclude_months") -> int:
    if isinstance(token, bool):
        raise ValueError(f"Field '{field_name}' must contain month numbers 1..12, not boolean {token!r}")
    if isinstance(token, int):
        month = int(token)
    elif isinstance(token, str):
        cleaned = token.strip()
        if not cleaned:
            raise ValueError(f"Field '{field_name}' contains an empty month entry")
        low = cleaned.lower()
        if low in _MONTH_NAME_MAP:
            month = _MONTH_NAME_MAP[low]
        elif _INT_TOKEN_RE.match(cleaned):
            month = int(cleaned)
        else:
            raise ValueError(
                f"Field '{field_name}' has invalid month {token!r}; expected 1..12 or English month name"
            )
    else:
        raise ValueError(
            f"Field '{field_name}' entries must be integers 1..12 or month names, got {type(token).__name__}"
        )
    if not (1 <= month <= 12):
        raise ValueError(f"Field '{field_name}' month {month} is out of range (expected 1..12)")
    return month


def normalize_exclude_months(raw: Any, field_name: str = "exclude_months") -> List[int]:
    """
    Normalize excluded calendar months into a deduplicated, ascending list of ints in 1..12.

    Accepts ``None``, ``""``, a comma-separated string of month numbers/names
    (e.g. ``"6,7,8,9"`` or ``"Jun,Jul,Aug,Sep"``), or a sequence of ints/strings.
    Rejects booleans, non-integer numbers, out-of-range values, and unknown names.
    """
    if raw is None:
        return []
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return []
        tokens = [part.strip() for part in stripped.split(",")]
        return sorted({_parse_single_month(tok, field_name=field_name) for tok in tokens})
    if isinstance(raw, (bool, int, float, bytes, bytearray)):
        raise ValueError(
            f"Field '{field_name}' must be a sequence of month numbers 1..12 or a comma-separated string, "
            f"got {type(raw).__name__}"
        )
    if not isinstance(raw, Sequence):
        raise ValueError(
            f"Field '{field_name}' must be a sequence of month numbers 1..12 or a comma-separated string, "
            f"got {type(raw).__name__}"
        )
    return sorted({_parse_single_month(item, field_name=field_name) for item in raw})


def months_in_season_window(season_start: str, season_end: str) -> List[int]:
    """
    Return the ordered list of calendar months (1..12) covered by a ``MM-DD`` season window.

    - Same-year window (e.g. ``10-15..11-30``) -> ``[10, 11]``.
    - Cross-year window (e.g. ``12-01..02-15``) -> ``[12, 1, 2]``.
    - Full-year wrap (e.g. ``03-15..03-14``) -> ``[1, 2, ..., 12]``.
    """
    s_clean = _validate_mm_dd(str(season_start).strip(), "season_start")
    e_clean = _validate_mm_dd(str(season_end).strip(), "season_end")
    sm, sd = int(s_clean[:2]), int(s_clean[3:])
    em, ed = int(e_clean[:2]), int(e_clean[3:])
    if (em, ed) < (sm, sd):
        if em == sm and ed < sd:
            return list(range(1, 13))
        return list(range(sm, 13)) + list(range(1, em + 1))
    return list(range(sm, em + 1))


def _validate_effective_season_window(
    season_start: str,
    season_end: str,
    exclude_months: Sequence[int],
) -> None:
    window_months = months_in_season_window(season_start, season_end)
    remaining = set(window_months) - set(exclude_months)
    if not remaining:
        raise ValueError(
            f"exclude_months={list(exclude_months)} excludes the entire season window "
            f"({season_start}..{season_end}; months {window_months}). At least one month must remain."
        )


def _is_valid_utm_epsg(epsg: Any) -> bool:
    if isinstance(epsg, bool) or not isinstance(epsg, int):
        return False
    return (32601 <= epsg <= 32660) or (32701 <= epsg <= 32760)


@dataclass(frozen=True)
class RiverMetaConfig:
    id: str
    name: str
    basin: str
    flow_direction: str
    expected_flow_vector: List[float]
    expected_flow_direction_deg: float


@dataclass(frozen=True)
class CoordinateSystemsConfig:
    base_geographic_epsg: int
    planar_work_epsg: int
    utm_zones: List[int]


@dataclass(frozen=True)
class DatumConfig:
    centerline_geojson: str
    stations_500m_geojson: str
    dem_mosaic_vrt: str
    reference_ground_length_km: float
    coordinate_systems: CoordinateSystemsConfig


@dataclass(frozen=True)
class GeomorphicRegimeConfig:
    name: str
    station_start_km: float
    station_end_km: float
    confinement_type: str
    corridor_half_width_m: float
    max_braid_proximity_m: float
    max_braid_gap_m: float
    max_braid_dist_from_guide_m: float
    macro_loop_departure_ceiling_m: float
    closing_longitudinal_m: float
    closing_lateral_m: float
    max_island_area_m2: float
    bridge_width_m: float
    step2_max_prox_m: float
    is_mountain_gorge: bool = False

    @property
    def station_start_m(self) -> float:
        return self.station_start_km * 1000.0

    @property
    def station_end_m(self) -> float:
        return self.station_end_km * 1000.0


@dataclass(frozen=True)
class SpatialFiltersConfig:
    max_transect_channel_width_m: float
    min_channel_clearance_m: float
    water_density_threshold: float
    negative_control_masks_geojson: Optional[str] = None


@dataclass(frozen=True)
class YearDefaultsConfig:
    season_start_mm_dd: str
    season_end_mm_dd: str
    max_cloud_cover_pct: float
    default_sensor: str
    adaptive_otsu_rails: List[float]
    exclude_months: List[int] = field(default_factory=list)


@dataclass(frozen=True)
class ProofWindowConfig:
    label: str
    lon_min: float
    lat_min: float
    lon_max: float
    lat_max: float
    description: str = ""


@dataclass(frozen=True)
class RiverConfig:
    river: RiverMetaConfig
    datum: DatumConfig
    geomorphic_regimes: List[GeomorphicRegimeConfig]
    spatial_filters: SpatialFiltersConfig
    year_defaults: YearDefaultsConfig
    verification_proof_windows: List[ProofWindowConfig] = field(default_factory=list)
    config_path: Optional[str] = None
    repo_root: Optional[str] = None

    def get_regime_at_station(self, station_m: float) -> GeomorphicRegimeConfig:
        """Returns the GeomorphicRegimeConfig covering `station_m` (meters)."""
        for regime in self.geomorphic_regimes:
            if regime.station_start_m <= station_m < regime.station_end_m:
                return regime
        if station_m < self.geomorphic_regimes[0].station_start_m:
            return self.geomorphic_regimes[0]
        return self.geomorphic_regimes[-1]

    def resolve_path(self, path_str: str) -> str:
        """Resolves a relative asset path against `repo_root` or config parent."""
        if os.path.isabs(path_str):
            return path_str
        base = self.repo_root or os.getcwd()
        return os.path.normpath(os.path.join(base, path_str))


def _parse_river_meta(raw: Any) -> RiverMetaConfig:
    d = _require_dict(raw, "river")
    rid = _require_str(d, "id", "river")
    name = _require_str(d, "name", "river")
    basin = _require_str(d, "basin", "river")
    flow_dir = _require_str(d, "flow_direction", "river")

    if "expected_flow_vector" not in d:
        raise ValueError("Missing required field 'river.expected_flow_vector'")
    vec = d["expected_flow_vector"]
    if not isinstance(vec, list) or len(vec) != 2:
        raise ValueError("Field 'river.expected_flow_vector' must be a 2-element list [dx, dy]")
    parsed_vec: List[float] = []
    for i, item in enumerate(vec):
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(float(item)):
            raise ValueError(f"Field 'river.expected_flow_vector[{i}]' must be a finite number, got {item!r}")
        parsed_vec.append(float(item))
    if math.hypot(parsed_vec[0], parsed_vec[1]) <= 1e-9:
        raise ValueError("Field 'river.expected_flow_vector' must have non-zero magnitude")

    flow_deg = _require_float(
        d, "expected_flow_direction_deg", "river", min_val=-360.0, max_val=360.0
    )
    return RiverMetaConfig(
        id=rid,
        name=name,
        basin=basin,
        flow_direction=flow_dir,
        expected_flow_vector=parsed_vec,
        expected_flow_direction_deg=flow_deg,
    )


def _parse_datum(raw: Any) -> DatumConfig:
    d = _require_dict(raw, "datum")
    cl_path = _require_str(d, "centerline_geojson", "datum")
    stn_raw = d.get("stations_500m_geojson")
    if stn_raw is None:
        stn_path = ""
    elif isinstance(stn_raw, str):
        stn_path = stn_raw
    else:
        raise ValueError(
            f"Field 'datum.stations_500m_geojson' must be a string or null, got {type(stn_raw).__name__}"
        )
    dem_raw = d.get("dem_mosaic_vrt")
    if dem_raw is None:
        dem_vrt = ""
    elif isinstance(dem_raw, str):
        dem_vrt = dem_raw
    else:
        raise ValueError(
            f"Field 'datum.dem_mosaic_vrt' must be a string or null, got {type(dem_raw).__name__}"
        )
    ref_len = _require_float(d, "reference_ground_length_km", "datum", strictly_greater_than=0.0)

    cs_raw = _require_dict(d.get("coordinate_systems"), "datum.coordinate_systems")
    base_epsg = _require_int(cs_raw, "base_geographic_epsg", "datum.coordinate_systems")
    planar_epsg = _require_int(cs_raw, "planar_work_epsg", "datum.coordinate_systems")
    if base_epsg <= 0:
        raise ValueError(f"Invalid base_geographic_epsg: {base_epsg}")
    if planar_epsg <= 0:
        raise ValueError(f"Invalid planar_work_epsg: {planar_epsg}")

    utm_raw = cs_raw.get("utm_zones")
    if not isinstance(utm_raw, list) or not utm_raw:
        raise ValueError("Field 'datum.coordinate_systems.utm_zones' must be a non-empty list of UTM EPSG codes")
    utm_zones: List[int] = []
    for z in utm_raw:
        if not _is_valid_utm_epsg(z):
            raise ValueError(
                f"Invalid UTM EPSG code {z!r} in 'datum.coordinate_systems.utm_zones' "
                "(expected 32601..32660 or 32701..32760)"
            )
        utm_zones.append(int(z))

    return DatumConfig(
        centerline_geojson=cl_path,
        stations_500m_geojson=stn_path,
        dem_mosaic_vrt=dem_vrt,
        reference_ground_length_km=ref_len,
        coordinate_systems=CoordinateSystemsConfig(
            base_geographic_epsg=base_epsg,
            planar_work_epsg=planar_epsg,
            utm_zones=utm_zones,
        ),
    )


def _parse_geomorphic_regimes(raw: Any) -> List[GeomorphicRegimeConfig]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("Section 'geomorphic_regimes' must be a non-empty list")

    regimes: List[GeomorphicRegimeConfig] = []
    for idx, item in enumerate(raw):
        ctx = f"geomorphic_regimes[{idx}]"
        d = _require_dict(item, ctx)
        name = _require_str(d, "name", ctx)
        s_start = _require_float(d, "station_start_km", ctx, min_val=0.0)
        s_end = _require_float(d, "station_end_km", ctx, allow_inf=True, strictly_greater_than=s_start)

        conf_type = _require_str(d, "confinement_type", ctx)
        if conf_type not in VALID_CONFINEMENT_TYPES:
            raise ValueError(
                f"Field '{ctx}.confinement_type'={conf_type!r} invalid; "
                f"expected one of {sorted(VALID_CONFINEMENT_TYPES)}"
            )

        regime = GeomorphicRegimeConfig(
            name=name,
            station_start_km=s_start,
            station_end_km=s_end,
            confinement_type=conf_type,
            corridor_half_width_m=_require_float(d, "corridor_half_width_m", ctx, strictly_greater_than=0.0),
            max_braid_proximity_m=_require_float(d, "max_braid_proximity_m", ctx, strictly_greater_than=0.0),
            max_braid_gap_m=_require_float(d, "max_braid_gap_m", ctx, strictly_greater_than=0.0),
            max_braid_dist_from_guide_m=_require_float(d, "max_braid_dist_from_guide_m", ctx, strictly_greater_than=0.0),
            macro_loop_departure_ceiling_m=_require_float(d, "macro_loop_departure_ceiling_m", ctx, strictly_greater_than=0.0),
            closing_longitudinal_m=_require_float(d, "closing_longitudinal_m", ctx, strictly_greater_than=0.0),
            closing_lateral_m=_require_float(d, "closing_lateral_m", ctx, strictly_greater_than=0.0),
            max_island_area_m2=_require_float(d, "max_island_area_m2", ctx, strictly_greater_than=0.0),
            bridge_width_m=_require_float(d, "bridge_width_m", ctx, strictly_greater_than=0.0),
            step2_max_prox_m=_require_float(d, "step2_max_prox_m", ctx, strictly_greater_than=0.0),
            is_mountain_gorge=_require_bool(d, "is_mountain_gorge", ctx),
        )
        regimes.append(regime)

    if abs(regimes[0].station_start_km) > 1e-6:
        raise ValueError(
            f"First geomorphic regime must start at station_start_km == 0.0, got {regimes[0].station_start_km}"
        )
    for i in range(1, len(regimes)):
        prev = regimes[i - 1]
        curr = regimes[i]
        if math.isinf(prev.station_end_km):
            raise ValueError(f"Non-terminal regime '{prev.name}' cannot have infinite station_end_km")
        if abs(curr.station_start_km - prev.station_end_km) > 1e-6:
            raise ValueError(
                f"Geomorphic regimes must have ascending contiguous station bounds: "
                f"'{prev.name}' ends at {prev.station_end_km} km, but '{curr.name}' starts at {curr.station_start_km} km"
            )

    return regimes


def _parse_spatial_filters(raw: Any) -> SpatialFiltersConfig:
    d = _require_dict(raw, "spatial_filters")
    max_w = _require_float(d, "max_transect_channel_width_m", "spatial_filters", strictly_greater_than=0.0)
    min_clr = _require_float(d, "min_channel_clearance_m", "spatial_filters", min_val=0.0)
    rho = _require_float(d, "water_density_threshold", "spatial_filters", min_val=0.0, max_val=1.0)
    neg_mask = d.get("negative_control_masks_geojson")
    if neg_mask is not None:
        if not isinstance(neg_mask, str) or not neg_mask.strip():
            raise ValueError("Field 'spatial_filters.negative_control_masks_geojson' must be a non-empty string or null")
    return SpatialFiltersConfig(
        max_transect_channel_width_m=max_w,
        min_channel_clearance_m=min_clr,
        water_density_threshold=rho,
        negative_control_masks_geojson=neg_mask,
    )


def _parse_year_defaults(raw: Any) -> YearDefaultsConfig:
    d = _require_dict(raw, "year_defaults")
    s_start = _validate_mm_dd(_require_str(d, "season_start_mm_dd", "year_defaults"), "year_defaults.season_start_mm_dd")
    s_end = _validate_mm_dd(_require_str(d, "season_end_mm_dd", "year_defaults"), "year_defaults.season_end_mm_dd")
    cloud = _require_float(d, "max_cloud_cover_pct", "year_defaults", min_val=0.0, max_val=100.0)
    sensor = _require_str(d, "default_sensor", "year_defaults")
    if sensor not in VALID_SENSORS:
        raise ValueError(
            f"Field 'year_defaults.default_sensor'={sensor!r} invalid; expected one of {sorted(VALID_SENSORS)}"
        )

    rails = d.get("adaptive_otsu_rails")
    if not isinstance(rails, list) or len(rails) != 2:
        raise ValueError("Field 'year_defaults.adaptive_otsu_rails' must be a 2-element list [min, max]")
    r_parsed: List[float] = []
    for i, item in enumerate(rails):
        if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(float(item)):
            raise ValueError(f"Field 'year_defaults.adaptive_otsu_rails[{i}]' must be finite number, got {item!r}")
        r_parsed.append(float(item))
    if not (-1.0 <= r_parsed[0] < r_parsed[1] <= 1.0):
        raise ValueError(
            f"Field 'year_defaults.adaptive_otsu_rails'={r_parsed} must satisfy -1.0 <= min < max <= 1.0"
        )

    excl_months = normalize_exclude_months(d.get("exclude_months"), field_name="year_defaults.exclude_months")
    _validate_effective_season_window(s_start, s_end, excl_months)

    return YearDefaultsConfig(
        season_start_mm_dd=s_start,
        season_end_mm_dd=s_end,
        max_cloud_cover_pct=cloud,
        default_sensor=sensor,
        adaptive_otsu_rails=r_parsed,
        exclude_months=excl_months,
    )


def _parse_proof_windows(raw: Any) -> List[ProofWindowConfig]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("Section 'verification_proof_windows' must be a list when present")
    windows: List[ProofWindowConfig] = []
    for idx, item in enumerate(raw):
        ctx = f"verification_proof_windows[{idx}]"
        d = _require_dict(item, ctx)
        label = _require_str(d, "label", ctx)
        lon_min = _require_float(d, "lon_min", ctx, min_val=-180.0, max_val=180.0)
        lat_min = _require_float(d, "lat_min", ctx, min_val=-90.0, max_val=90.0)
        lon_max = _require_float(d, "lon_max", ctx, strictly_greater_than=lon_min, max_val=180.0)
        lat_max = _require_float(d, "lat_max", ctx, strictly_greater_than=lat_min, max_val=90.0)
        desc = _require_str(d, "description", ctx, allow_empty=True) if "description" in d else ""
        windows.append(
            ProofWindowConfig(
                label=label,
                lon_min=lon_min,
                lat_min=lat_min,
                lon_max=lon_max,
                lat_max=lat_max,
                description=desc,
            )
        )
    return windows


def validate_river_config_dict(
    raw: Any, config_path: Optional[str] = None, repo_root: Optional[str] = None
) -> RiverConfig:
    """Validates a parsed YAML dict and constructs a `RiverConfig` instance."""
    root = _require_dict(raw, "root")
    for req in ("river", "datum", "geomorphic_regimes", "spatial_filters", "year_defaults"):
        if req not in root:
            raise ValueError(f"Missing required top-level config section '{req}'")

    return RiverConfig(
        river=_parse_river_meta(root["river"]),
        datum=_parse_datum(root["datum"]),
        geomorphic_regimes=_parse_geomorphic_regimes(root["geomorphic_regimes"]),
        spatial_filters=_parse_spatial_filters(root["spatial_filters"]),
        year_defaults=_parse_year_defaults(root["year_defaults"]),
        verification_proof_windows=_parse_proof_windows(root.get("verification_proof_windows")),
        config_path=config_path,
        repo_root=repo_root,
    )


def _infer_repo_root(start_path: str) -> str:
    cur = os.path.abspath(start_path)
    if os.path.isfile(cur):
        cur = os.path.dirname(cur)
    for _ in range(5):
        if os.path.isdir(os.path.join(cur, "rivers")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.getcwd()


def load_river_config(
    river_id_or_path: str, repo_root: Optional[str] = None
) -> RiverConfig:
    """
    Loads and validates a river configuration from `rivers/<river_id>/config.yaml`
    or an explicit YAML file path.
    """
    if not isinstance(river_id_or_path, str) or not river_id_or_path.strip():
        raise ValueError("river_id_or_path must be a non-empty string")

    is_path = (
        river_id_or_path.endswith((".yaml", ".yml"))
        or "/" in river_id_or_path
        or "\\" in river_id_or_path
        or os.path.exists(river_id_or_path)
    )
    resolved_root = os.path.abspath(repo_root) if repo_root is not None else _infer_repo_root(
        river_id_or_path if is_path and os.path.exists(river_id_or_path) else os.getcwd()
    )

    if is_path:
        if os.path.isabs(river_id_or_path):
            cfg_path = river_id_or_path
        elif os.path.exists(river_id_or_path):
            cfg_path = os.path.abspath(river_id_or_path)
        else:
            cfg_path = os.path.abspath(os.path.join(resolved_root, river_id_or_path))
        if repo_root is None:
            resolved_root = _infer_repo_root(cfg_path)
    else:
        cfg_path = os.path.join(resolved_root, "rivers", river_id_or_path, "config.yaml")

    if not os.path.exists(cfg_path):
        raise FileNotFoundError(f"River config YAML not found: {cfg_path}")

    with open(cfg_path, "r", encoding="utf-8") as f:
        parsed = yaml.safe_load(f)

    return validate_river_config_dict(parsed, config_path=cfg_path, repo_root=resolved_root)


def build_geomorphic_regimes(
    raw_regimes: Sequence[Union[GeomorphicRegimeConfig, Dict[str, Any]]],
    *,
    default_half_width_m: float = 10_000.0,
) -> List[GeomorphicRegimeConfig]:
    """
    Construct and validate a contiguous list of `GeomorphicRegimeConfig` items
    from either `GeomorphicRegimeConfig` instances or partial/full dicts.
    """
    if not raw_regimes:
        raise ValueError("geomorphic_regimes must be a non-empty sequence")

    base_hw = max(1500.0, float(default_half_width_m))
    normalized: List[Dict[str, Any]] = []
    n_items = len(raw_regimes)
    for idx, item in enumerate(raw_regimes):
        if isinstance(item, GeomorphicRegimeConfig):
            normalized.append(
                {
                    "name": item.name,
                    "station_start_km": item.station_start_km,
                    "station_end_km": item.station_end_km,
                    "confinement_type": item.confinement_type,
                    "corridor_half_width_m": item.corridor_half_width_m,
                    "max_braid_proximity_m": item.max_braid_proximity_m,
                    "max_braid_gap_m": item.max_braid_gap_m,
                    "max_braid_dist_from_guide_m": item.max_braid_dist_from_guide_m,
                    "macro_loop_departure_ceiling_m": item.macro_loop_departure_ceiling_m,
                    "closing_longitudinal_m": item.closing_longitudinal_m,
                    "closing_lateral_m": item.closing_lateral_m,
                    "max_island_area_m2": item.max_island_area_m2,
                    "bridge_width_m": item.bridge_width_m,
                    "step2_max_prox_m": item.step2_max_prox_m,
                    "is_mountain_gorge": item.is_mountain_gorge,
                }
            )
            continue

        if not isinstance(item, dict):
            raise ValueError(
                f"geomorphic_regimes[{idx}] must be a dict or GeomorphicRegimeConfig, got {type(item).__name__}"
            )
        d = dict(item)
        conf_type = d.get("confinement_type", "alluvial")
        hw_val = d.get("corridor_half_width_m", base_hw)
        if isinstance(hw_val, bool) or not isinstance(hw_val, (int, float)):
            raise ValueError(
                f"Field 'geomorphic_regimes[{idx}].corridor_half_width_m' must be a number, got {type(hw_val).__name__}"
            )
        hw = float(hw_val)
        d.setdefault("name", f"Reach {idx + 1}")
        if idx == 0:
            d.setdefault("station_start_km", 0.0)
        if idx == n_items - 1:
            d.setdefault("station_end_km", float("inf"))
        d.setdefault("confinement_type", conf_type)
        d.setdefault("corridor_half_width_m", hw)
        d.setdefault("max_braid_proximity_m", max(700.0, 0.25 * hw))
        d.setdefault("max_braid_gap_m", max(2000.0, 0.5 * hw))
        d.setdefault("max_braid_dist_from_guide_m", hw)
        d.setdefault("macro_loop_departure_ceiling_m", hw)
        d.setdefault("closing_longitudinal_m", 180.0)
        d.setdefault("closing_lateral_m", 40.0)
        d.setdefault("max_island_area_m2", 1_500_000.0)
        d.setdefault("bridge_width_m", 600.0)
        d.setdefault("step2_max_prox_m", 400.0)
        d.setdefault("is_mountain_gorge", conf_type == "confined")
        normalized.append(d)

    return _parse_geomorphic_regimes(normalized)


def apply_river_config_overrides(
    cfg: RiverConfig,
    *,
    season_start: Optional[str] = None,
    season_end: Optional[str] = None,
    exclude_months: Optional[Union[Sequence[int], str]] = None,
    max_cloud_cover_pct: Optional[float] = None,
    otsu_rail_min: Optional[float] = None,
    otsu_rail_max: Optional[float] = None,
    exclusion_polygons: Optional[str] = None,
    min_channel_clearance_m: Optional[float] = None,
    geomorphic_regimes: Optional[Sequence[Union[GeomorphicRegimeConfig, Dict[str, Any]]]] = None,
    default_half_width_m: Optional[float] = None,
) -> RiverConfig:
    """
    Return a new validated `RiverConfig` with any non-None inline parameter
    overrides applied cleanly on top of `cfg`.
    """
    yd = cfg.year_defaults
    s_start = yd.season_start_mm_dd
    if season_start is not None and str(season_start).strip():
        s_start = _validate_mm_dd(str(season_start).strip(), "season_start")

    s_end = yd.season_end_mm_dd
    if season_end is not None and str(season_end).strip():
        s_end = _validate_mm_dd(str(season_end).strip(), "season_end")

    cloud = yd.max_cloud_cover_pct
    if max_cloud_cover_pct is not None:
        cloud = _require_float(
            {"max_cloud_cover_pct": max_cloud_cover_pct},
            "max_cloud_cover_pct",
            "override",
            min_val=0.0,
            max_val=100.0,
        )

    r_min = float(yd.adaptive_otsu_rails[0])
    r_max = float(yd.adaptive_otsu_rails[1])
    if otsu_rail_min is not None:
        r_min = _require_float(
            {"otsu_rail_min": otsu_rail_min},
            "otsu_rail_min",
            "override",
            min_val=-1.0,
            max_val=1.0,
        )
    if otsu_rail_max is not None:
        r_max = _require_float(
            {"otsu_rail_max": otsu_rail_max},
            "otsu_rail_max",
            "override",
            min_val=-1.0,
            max_val=1.0,
        )
    if not (-1.0 <= r_min < r_max <= 1.0):
        raise ValueError(
            f"Adaptive Otsu rails [{r_min}, {r_max}] must satisfy -1.0 <= otsu_rail_min < otsu_rail_max <= 1.0"
        )

    if exclude_months is None:
        new_excl_months = list(yd.exclude_months)
    else:
        new_excl_months = normalize_exclude_months(exclude_months, field_name="exclude_months")
    _validate_effective_season_window(s_start, s_end, new_excl_months)

    new_yd = replace(
        yd,
        season_start_mm_dd=s_start,
        season_end_mm_dd=s_end,
        max_cloud_cover_pct=cloud,
        adaptive_otsu_rails=[r_min, r_max],
        exclude_months=new_excl_months,
    )

    sf = cfg.spatial_filters
    new_min_clr = sf.min_channel_clearance_m
    if min_channel_clearance_m is not None:
        new_min_clr = _require_float(
            {"min_channel_clearance_m": min_channel_clearance_m},
            "min_channel_clearance_m",
            "override",
            min_val=0.0,
        )

    new_excl = sf.negative_control_masks_geojson
    if exclusion_polygons is not None and str(exclusion_polygons).strip():
        new_excl = str(exclusion_polygons).strip()

    new_sf = replace(
        sf,
        min_channel_clearance_m=new_min_clr,
        negative_control_masks_geojson=new_excl,
    )

    new_regimes = cfg.geomorphic_regimes
    if geomorphic_regimes is not None:
        fallback_hw = (
            float(default_half_width_m)
            if default_half_width_m is not None
            else (
                float(cfg.geomorphic_regimes[0].corridor_half_width_m)
                if cfg.geomorphic_regimes
                else 10_000.0
            )
        )
        new_regimes = build_geomorphic_regimes(geomorphic_regimes, default_half_width_m=fallback_hw)

    return replace(
        cfg,
        year_defaults=new_yd,
        spatial_filters=new_sf,
        geomorphic_regimes=new_regimes,
    )


def river_config_to_dict(cfg: RiverConfig) -> Dict[str, Any]:
    """Serialize a `RiverConfig` dataclass into a YAML-compatible dictionary."""
    data: Dict[str, Any] = {
        "river": {
            "id": cfg.river.id,
            "name": cfg.river.name,
            "basin": cfg.river.basin,
            "flow_direction": cfg.river.flow_direction,
            "expected_flow_vector": [float(v) for v in cfg.river.expected_flow_vector],
            "expected_flow_direction_deg": float(cfg.river.expected_flow_direction_deg),
        },
        "datum": {
            "centerline_geojson": cfg.datum.centerline_geojson,
            "stations_500m_geojson": cfg.datum.stations_500m_geojson,
            "dem_mosaic_vrt": cfg.datum.dem_mosaic_vrt,
            "reference_ground_length_km": float(cfg.datum.reference_ground_length_km),
            "coordinate_systems": {
                "base_geographic_epsg": int(cfg.datum.coordinate_systems.base_geographic_epsg),
                "planar_work_epsg": int(cfg.datum.coordinate_systems.planar_work_epsg),
                "utm_zones": [int(z) for z in cfg.datum.coordinate_systems.utm_zones],
            },
        },
        "geomorphic_regimes": [
            {
                "name": r.name,
                "station_start_km": float(r.station_start_km),
                "station_end_km": float("inf") if math.isinf(r.station_end_km) else float(r.station_end_km),
                "confinement_type": r.confinement_type,
                "corridor_half_width_m": float(r.corridor_half_width_m),
                "max_braid_proximity_m": float(r.max_braid_proximity_m),
                "max_braid_gap_m": float(r.max_braid_gap_m),
                "max_braid_dist_from_guide_m": float(r.max_braid_dist_from_guide_m),
                "macro_loop_departure_ceiling_m": float(r.macro_loop_departure_ceiling_m),
                "closing_longitudinal_m": float(r.closing_longitudinal_m),
                "closing_lateral_m": float(r.closing_lateral_m),
                "max_island_area_m2": float(r.max_island_area_m2),
                "bridge_width_m": float(r.bridge_width_m),
                "step2_max_prox_m": float(r.step2_max_prox_m),
                "is_mountain_gorge": bool(r.is_mountain_gorge),
            }
            for r in cfg.geomorphic_regimes
        ],
        "spatial_filters": {
            "max_transect_channel_width_m": float(cfg.spatial_filters.max_transect_channel_width_m),
            "min_channel_clearance_m": float(cfg.spatial_filters.min_channel_clearance_m),
            "water_density_threshold": float(cfg.spatial_filters.water_density_threshold),
            "negative_control_masks_geojson": cfg.spatial_filters.negative_control_masks_geojson,
        },
        "year_defaults": {
            "season_start_mm_dd": cfg.year_defaults.season_start_mm_dd,
            "season_end_mm_dd": cfg.year_defaults.season_end_mm_dd,
            "exclude_months": [int(m) for m in cfg.year_defaults.exclude_months],
            "max_cloud_cover_pct": float(cfg.year_defaults.max_cloud_cover_pct),
            "default_sensor": cfg.year_defaults.default_sensor,
            "adaptive_otsu_rails": [float(v) for v in cfg.year_defaults.adaptive_otsu_rails],
        },
    }
    if cfg.verification_proof_windows:
        data["verification_proof_windows"] = [
            {
                "label": w.label,
                "lon_min": float(w.lon_min),
                "lat_min": float(w.lat_min),
                "lon_max": float(w.lon_max),
                "lat_max": float(w.lat_max),
                "description": w.description,
            }
            for w in cfg.verification_proof_windows
        ]
    return data


def save_river_config(cfg: RiverConfig, out_yaml_path: str) -> str:
    """
    Write a `RiverConfig` to a reusable YAML file that round-trips cleanly
    through `load_river_config()`. Returns the absolute output file path.
    """
    abs_path = os.path.abspath(str(out_yaml_path))
    parent = os.path.dirname(abs_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    payload = river_config_to_dict(cfg)
    with open(abs_path, "w", encoding="utf-8") as f:
        f.write("# RiverAnalysisTool declarative river configuration\n")
        yaml.safe_dump(payload, f, sort_keys=False, default_flow_style=False)
    return abs_path
