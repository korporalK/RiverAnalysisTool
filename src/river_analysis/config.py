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
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import yaml

VALID_CONFINEMENT_TYPES = frozenset({"confined", "semi_confined", "alluvial", "braided"})
VALID_SENSORS = frozenset(
    {"SENTINEL_2", "LANDSAT_89", "LANDSAT_8", "LANDSAT_9", "LANDSAT_5", "LANDSAT_7"}
)
_MM_DD_RE = re.compile(r"^\d{2}-\d{2}$")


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
    stn_path = _require_str(d, "stations_500m_geojson", "datum")
    dem_vrt = _require_str(d, "dem_mosaic_vrt", "datum")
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

    return YearDefaultsConfig(
        season_start_mm_dd=s_start,
        season_end_mm_dd=s_end,
        max_cloud_cover_pct=cloud,
        default_sensor=sensor,
        adaptive_otsu_rails=r_parsed,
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
