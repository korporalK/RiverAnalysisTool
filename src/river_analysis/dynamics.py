# -*- coding: utf-8 -*-
"""
river_analysis.dynamics
=======================

Tool 2A.4 (Track 2A Transects): Pure-Python (ZERO ArcPy) Fluvial Regime & Channel Dynamics Classifier
with dimensionless width- and time-normalized physics and pairwise positional
uncertainty (`sigma_pair = hypot(uncy_1, uncy_2)`, scaled by `lod_multiplier`
for `LoD_95 = 1.96 * sigma_pair`), in 100% parity with
`scripts/arcpy_engines/ChannelDynamicsCalculator.py`.
"""

from __future__ import annotations

import datetime
import logging
import math
import shlex
import warnings
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from river_analysis.change import (
    reproject_layers_if_web_mercator,
    resolve_date_field,
    resolve_uncy_field,
)
from river_analysis.io import (
    VectorLayer,
    parse_date_value,
    read_vector,
    split_vector_target,
    validate_field_count_for_format,
    write_vector,
)

logger = logging.getLogger(__name__)

# Hickin & Nanson (1984) bend-migration curvature-ratio band (peak ~2-3;
# upper cutoff 3.2 is a heuristic classification bound).
HICKIN_PEAK_MIN: float = 2.0
HICKIN_PEAK_MAX: float = 3.2

DEFAULT_DYNAMICS_CONFIG: Dict[str, Any] = {
    "default_uncy_m": 10.0,
    "uncy_1_m": None,
    "uncy_2_m": None,
    "lod_m": None,
    "lod_multiplier": 1.0,
    "stable_w_ratio": 0.0,
    "moderate_rate_w_yr": 0.03,
    "high_rate_w_yr": 0.10,
    "chute_widening_rate_w_yr": 0.015,
    "pinned_mig_rate_w_yr": 0.015,
    "sweep_mig_rate_w_yr": 0.025,
    "rotational_mig_rate_w_yr": 0.010,
    "equilibrium_rate_w_yr": 0.005,
    "tight_curv_w_min": 0.10,
    "mild_curv_w_min": 0.05,
    "accel_regime_w_yr2": 0.002,
    "accel_hazard_mod_w_yr2": 0.001,
    "accel_hazard_high_w_yr2": 0.005,
    "hickin_lower": HICKIN_PEAK_MIN,
    "hickin_upper": HICKIN_PEAK_MAX,
    "neck_critical": 1.2,
    "neck_high": 2.0,
    "neck_chute": 3.5,
    "neck_mech_cutoff": 1.5,
    "fallback_width_m": 100.0,
}


def resolve_dynamics_config(dynamics_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Merges caller `dynamics_config` overrides onto `DEFAULT_DYNAMICS_CONFIG`."""
    cfg = dict(DEFAULT_DYNAMICS_CONFIG)
    if dynamics_config:
        for k, v in dynamics_config.items():
            if v is not None:
                cfg[k] = v
    return cfg


def parse_available_nbm_periods(field_names: Sequence[str]) -> List[Tuple[str, str, str, str, str]]:
    """Pairs matching Left (`NBM_<period>_L_m`) and Right (`NBM_<period>_R_m`) fields."""
    l_fields: Dict[str, str] = {}
    r_fields: Dict[str, str] = {}
    for f in field_names:
        fu = f.upper()
        if fu.startswith("NBM_") and fu.endswith("_L_M"):
            l_fields[fu[4:-4]] = f
        elif fu.startswith("NBM_") and fu.endswith("_R_M"):
            r_fields[fu[4:-4]] = f

    pairs: List[Tuple[str, str, str, str, str]] = []
    for base, lf in l_fields.items():
        if base in r_fields:
            rf = r_fields[base]
            period_label = lf[4:-4]
            parts = period_label.split("_")
            start_str, end_str = (parts[0], parts[1]) if len(parts) == 2 else (period_label, period_label)
            pairs.append((start_str, end_str, period_label, lf, rf))
    return pairs


def _infer_period_dt_years(start_tag: str, end_tag: str) -> float:
    """Infers elapsed duration in years from period start/end tags (`YYYY` or `YYYYMMDD`)."""
    def _parse_tag(tag: str) -> Optional[datetime.date]:
        s = str(tag).strip()
        if len(s) == 8 and s.isdigit():
            try:
                return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
            except ValueError:
                pass
        if len(s) == 4 and s.isdigit():
            return datetime.date(int(s), 1, 1)
        return parse_date_value(s)

    d1 = _parse_tag(start_tag)
    d2 = _parse_tag(end_tag)
    if d1 is not None and d2 is not None and d2 > d1:
        if len(str(start_tag).strip()) == 4 and len(str(end_tag).strip()) == 4:
            return max(1.0, float(d2.year - d1.year))
        return max(1.0 / 365.25, (d2 - d1).days / 365.25)
    return 1.0


def _parse_period_combinations(param_val: Any, param_text: Optional[str] = None) -> List[Tuple[str, str]]:
    pairs: List[Tuple[str, str]] = []
    if isinstance(param_val, (list, tuple)):
        for row in param_val:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                s, e = str(row[0]).strip().strip("'\""), str(row[1]).strip().strip("'\"")
                if s and e:
                    pairs.append((s, e))
            elif isinstance(row, str) and ";" in row:
                parts = [p.strip().strip("'\"") for p in row.split(";") if p.strip()]
                if len(parts) >= 2:
                    pairs.append((parts[0], parts[1]))
            elif isinstance(row, str) and " " in row:
                parts = [p.strip().strip("'\"") for p in row.split() if p.strip()]
                if len(parts) >= 2:
                    pairs.append((parts[0], parts[1]))
    elif param_text:
        rows = [r.strip() for r in str(param_text).replace("\r", "").split("\n") if r.strip()]
        if len(rows) == 1 and ";" in rows[0]:
            rows = [r.strip() for r in rows[0].split(";") if r.strip()]
        for r in rows:
            parts = shlex.split(r) if " " in r else r.split()
            if len(parts) >= 2:
                pairs.append((parts[0], parts[1]))
    return pairs


def get_degree(
    value: float,
    stable_threshold: float,
    w_ref: Optional[float] = None,
    dt_years: float = 1.0,
    cfg: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Classifies change magnitude as `Stable`, `Slight`, `Moderate`, or `High`
    using physical Level of Detection (`stable_threshold`) and dimensionless
    width- and time-normalized rate `|value| / (w_ref * dt_years)`.
    """
    abs_val = abs(float(value))
    if abs_val < float(stable_threshold):
        return "Stable"
    c = resolve_dynamics_config(cfg)
    w_eff = max(float(w_ref) if (w_ref is not None and w_ref > 0) else float(c["fallback_width_m"]), 1e-3)
    dt_eff = max(float(dt_years), 1.0 / 365.25)
    dim_rate = abs_val / (w_eff * dt_eff)
    if dim_rate < float(c["moderate_rate_w_yr"]):
        return "Slight"
    if dim_rate < float(c["high_rate_w_yr"]):
        return "Moderate"
    return "High"


def get_bank_state(nbm_val: float, stable_threshold: float) -> str:
    if abs(nbm_val) < stable_threshold:
        return "Stable"
    return "Accreting" if nbm_val > 0 else "Eroding"


def classify_process(
    state_l: str,
    state_r: str,
    deg_l: str,
    deg_r: str,
    width_change: float,
    migration: float,
    deg_w: str,
    deg_m: str,
) -> str:
    if state_l == "Stable" and state_r == "Stable":
        return "Stable Channel"
    if state_l == "Stable" and state_r == "Eroding":
        return f"{deg_r} Asymmetrical Widening (Right Bank Erosion)"
    if state_l == "Stable" and state_r == "Accreting":
        return f"{deg_r} Asymmetrical Narrowing (Right Bank Accretion)"
    if state_l == "Eroding" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Widening (Left Bank Erosion)"
    if state_l == "Accreting" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Narrowing (Left Bank Accretion)"
    width_str = "Widening" if width_change >= 0 else "Narrowing"
    mig_dir = "Right" if migration >= 0 else "Left"
    return f"{deg_w} Channel {width_str} with {deg_m} Lateral Migration to the {mig_dir}"


def _align_accel_speed(
    accel_c: Optional[float],
    vel_c: Optional[float],
    migration: float,
    accel_speed: Optional[float] = None,
) -> Optional[float]:
    """
    Returns signed acceleration of migration speed ``d|v|/dt`` (positive = accelerating
    magnitude regardless of Left/Right direction). Prefers ``accel_speed`` directly from
    Tool 2.3; otherwise derives sign alignment from ``vel_c`` (Tool 2.3 convention:
    positive toward Left bank) or falls back to ``-migration`` (Tool 2.4 convention:
    positive toward Right bank).
    """
    if accel_speed is not None and math.isfinite(accel_speed):
        return float(accel_speed)
    if accel_c is None or not math.isfinite(accel_c):
        return None
    if vel_c is not None and math.isfinite(vel_c) and abs(vel_c) > 1e-9:
        return float(accel_c) * (1.0 if vel_c >= 0.0 else -1.0)
    if abs(migration) > 1e-9:
        # migration > 0 is Right bank (opposite Tool 2.3 vel_c sign)
        return float(accel_c) * (-1.0 if migration > 0.0 else 1.0)
    return abs(float(accel_c))


def _allows_meandering_diagnostics(planform_hint: Optional[str]) -> bool:
    """Returns False when reach hint explicitly flags braided/wide or confined/narrow geometry."""
    if not planform_hint:
        return True
    h = str(planform_hint).strip().lower()
    if "braided" in h or "confined" in h or "narrow" in h:
        return False
    return True


def classify_fluvial_regime(
    state_l: str,
    state_r: str,
    deg_l: str,
    deg_r: str,
    width_change: float,
    migration: float,
    deg_w: str,
    deg_m: str,
    hickin_rc_w: Optional[float] = None,
    neck_w_ratio: Optional[float] = None,
    curv: Optional[float] = None,
    accel_c: Optional[float] = None,
    vel_c: Optional[float] = None,
    *,
    accel_speed: Optional[float] = None,
    planform_hint: Optional[str] = None,
    w_ref: Optional[float] = None,
    dt_years: float = 1.0,
    lod_m: float = 0.0,
    dynamics_config: Optional[Dict[str, Any]] = None,
) -> str:
    cfg = resolve_dynamics_config(dynamics_config)
    w_eff = max(float(w_ref) if (w_ref is not None and w_ref > 0) else float(cfg["fallback_width_m"]), 1e-3)
    dt_eff = max(float(dt_years), 1.0 / 365.25)

    wc_rate_w = width_change / (w_eff * dt_eff)
    mig_rate_w = abs(migration) / (w_eff * dt_eff)
    accel_spd = _align_accel_speed(accel_c, vel_c, migration, accel_speed=accel_speed)
    accel_norm = (accel_spd / w_eff) if (accel_spd is not None and math.isfinite(accel_spd)) else None
    dim_curv = (abs(curv) * w_eff) if (curv is not None and math.isfinite(curv)) else None
    lod_w = float(lod_m) * math.sqrt(2.0)
    lod_mig = float(lod_m) / math.sqrt(2.0)
    allow_meander = _allows_meandering_diagnostics(planform_hint)

    if allow_meander and neck_w_ratio is not None and math.isfinite(neck_w_ratio) and neck_w_ratio > 0:
        if neck_w_ratio < float(cfg["neck_critical"]) and (deg_m in ("Moderate", "High") or (deg_w == "High" and width_change > lod_w)):
            return "Critical Meander Cut-off Geometry (Elevated Cut-off Potential)"
        if neck_w_ratio < float(cfg["neck_high"]) and deg_m in ("Moderate", "High"):
            return "High Meander Neck Constriction (Cut-off Risk)"
        if (
            neck_w_ratio < float(cfg["neck_chute"])
            and width_change > lod_w
            and wc_rate_w > float(cfg["chute_widening_rate_w_yr"])
            and deg_m in ("Moderate", "High")
        ):
            return "Chute-Prone Bend Widening (Overbank Channeling Indicator)"

    if accel_norm is not None and accel_norm > float(cfg["accel_regime_w_yr2"]) and deg_m in ("Moderate", "High"):
        mig_dir = "Right" if migration >= 0 else "Left"
        return f"Accelerating Lateral Bank Shift ({mig_dir} Bank Hotspot)"

    if allow_meander and hickin_rc_w is not None and math.isfinite(hickin_rc_w) and hickin_rc_w > 0:
        h_lo, h_hi = float(cfg["hickin_lower"]), float(cfg["hickin_upper"])
        if h_lo <= hickin_rc_w <= h_hi and deg_m in ("Slight", "Moderate", "High"):
            mig_dir = "Right" if migration >= 0 else "Left"
            return f"Active Bend Migration (Hickin-Nanson Peak Erosion to {mig_dir})"
        if (
            hickin_rc_w < h_lo
            and dim_curv is not None
            and dim_curv > float(cfg["tight_curv_w_min"])
            and deg_m in ("Slight", "Moderate", "High")
        ):
            return "Tight Bend Retardation (High-Curvature Active Bend)"
        if hickin_rc_w > h_hi and (dim_curv is not None and dim_curv > float(cfg["mild_curv_w_min"])):
            mig_dir = "Right" if migration >= 0 else "Left"
            if abs(migration) > lod_mig and mig_rate_w > float(cfg["sweep_mig_rate_w_yr"]):
                return f"Compound Multi-Harmonic Meander Sweep (Translational Migration to {mig_dir})"
            if deg_m in ("Slight", "Moderate", "High"):
                return f"Mild Curvature Bend Sweep (Translational Migration to {mig_dir})"

    if accel_norm is not None and accel_norm < -float(cfg["accel_regime_w_yr2"]) and deg_m in ("Moderate", "High"):
        return "Decelerating Lateral Bank Shift (Stabilizing Migration)"

    if state_l == "Eroding" and state_r == "Eroding" and width_change > 0:
        return f"{deg_w} Symmetrical Braided Widening (Bilateral Bank Retreat)"
    if state_l == "Accreting" and state_r == "Accreting" and width_change < 0:
        return f"{deg_w} Symmetrical Channel Narrowing / Constriction"

    pinned_active = abs(migration) > lod_mig and mig_rate_w > float(cfg["pinned_mig_rate_w_yr"])
    if state_l == "Eroding" and state_r == "Stable" and pinned_active:
        return f"{deg_l} One-Bank Retreat with Opposite Bank Stable (Right Bank Stable)"
    if state_r == "Eroding" and state_l == "Stable" and pinned_active:
        return f"{deg_r} One-Bank Retreat with Opposite Bank Stable (Left Bank Stable)"
    if state_l == "Eroding" and state_r != "Eroding":
        opp = "with Opposite Bank Advance" if state_r == "Accreting" else "with Stable Right Bank"
        return f"{deg_l} Asymmetrical Left Bank Retreat ({opp})"
    if state_r == "Eroding" and state_l != "Eroding":
        opp = "with Opposite Bank Advance" if state_l == "Accreting" else "with Stable Left Bank"
        return f"{deg_r} Asymmetrical Right Bank Retreat ({opp})"

    if state_l == "Accreting" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Narrowing (Left Bank Advance)"
    if state_r == "Accreting" and state_l == "Stable":
        return f"{deg_r} Asymmetrical Narrowing (Right Bank Advance)"

    if state_l == "Stable" and state_r == "Stable":
        return "Quasi-Equilibrium / Stable Reach"

    width_str = "Widening" if width_change >= 0 else "Narrowing"
    mig_dir = "Right" if migration >= 0 else "Left"
    return f"{deg_w} Channel {width_str} with {deg_m} Lateral Migration to the {mig_dir}"


def classify_stability_hazard(
    deg_w: str,
    deg_m: str,
    neck_w_ratio: Optional[float] = None,
    accel_c: Optional[float] = None,
    hickin_rc_w: Optional[float] = None,
    *,
    accel_speed: Optional[float] = None,
    vel_c: Optional[float] = None,
    migration: float = 0.0,
    planform_hint: Optional[str] = None,
    width_change: float = 0.0,
    w_ref: Optional[float] = None,
    dynamics_config: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Exploratory geomorphic stability & bank-erosion hazard index (tiers 1-5).
    Wetted channel narrowing (`width_change < 0`) is excluded from positive
    widening/erosion hazard points, acceleration is magnitude-aligned (`d|v|/dt`)
    and normalized by `w_ref`, and meandering-only hazard points (`Hickin_Rc_W`,
    neck cutoff) require both an eligible planform hint and active migration.
    """
    cfg = resolve_dynamics_config(dynamics_config)
    w_eff = max(float(w_ref) if (w_ref is not None and w_ref > 0) else float(cfg["fallback_width_m"]), 1e-3)
    allow_meander = _allows_meandering_diagnostics(planform_hint)
    active_mig = deg_m in ("Slight", "Moderate", "High")

    hazard_score = 0
    hazard_score += {"High": 3, "Moderate": 2, "Slight": 1}.get(deg_m, 0)
    if width_change > 0.0:
        hazard_score += {"High": 3, "Moderate": 2, "Slight": 1}.get(deg_w, 0)

    if allow_meander and active_mig and neck_w_ratio is not None and math.isfinite(neck_w_ratio) and neck_w_ratio > 0:
        if neck_w_ratio < float(cfg["neck_critical"]):
            hazard_score += 4
        elif neck_w_ratio < float(cfg["neck_high"]):
            hazard_score += 2
    accel_spd = _align_accel_speed(accel_c, vel_c, migration, accel_speed=accel_speed)
    if accel_spd is not None and math.isfinite(accel_spd) and active_mig:
        accel_norm = accel_spd / w_eff
        if accel_norm > float(cfg["accel_hazard_high_w_yr2"]):
            hazard_score += 2
        elif accel_norm > float(cfg["accel_hazard_mod_w_yr2"]):
            hazard_score += 1
    if (
        allow_meander
        and active_mig
        and hickin_rc_w is not None
        and math.isfinite(hickin_rc_w)
        and float(cfg["hickin_lower"]) <= hickin_rc_w <= float(cfg["hickin_upper"])
    ):
        hazard_score += 1

    if hazard_score >= 6:
        return "Critical Hazard"
    if hazard_score >= 4:
        return "High Hazard"
    if hazard_score >= 2:
        return "Moderate Hazard"
    if hazard_score == 1:
        return "Low Hazard"
    return "Stable"


def classify_migration_mechanism(
    state_l: str,
    state_r: str,
    width_change: float,
    migration: float,
    hickin_rc_w: Optional[float] = None,
    neck_w_ratio: Optional[float] = None,
    *,
    planform_hint: Optional[str] = None,
    w_ref: Optional[float] = None,
    dt_years: float = 1.0,
    lod_m: float = 0.0,
    dynamics_config: Optional[Dict[str, Any]] = None,
) -> str:
    cfg = resolve_dynamics_config(dynamics_config)
    w_eff = max(float(w_ref) if (w_ref is not None and w_ref > 0) else float(cfg["fallback_width_m"]), 1e-3)
    dt_eff = max(float(dt_years), 1.0 / 365.25)

    mig_rate_w = abs(migration) / (w_eff * dt_eff)
    wc_rate_w = width_change / (w_eff * dt_eff)
    abs_wc_rate_w = abs(width_change) / (w_eff * dt_eff)
    lod_w = float(lod_m) * math.sqrt(2.0)
    lod_mig = float(lod_m) / math.sqrt(2.0)
    allow_meander = _allows_meandering_diagnostics(planform_hint)

    if (
        allow_meander
        and abs(migration) > lod_mig
        and neck_w_ratio is not None
        and math.isfinite(neck_w_ratio)
        and 0 < neck_w_ratio < float(cfg["neck_mech_cutoff"])
    ):
        return "Meander Neck Constriction / Cut-off Geometry"
    if (
        allow_meander
        and neck_w_ratio is not None
        and math.isfinite(neck_w_ratio)
        and float(cfg["neck_mech_cutoff"]) <= neck_w_ratio < float(cfg["neck_chute"])
        and width_change > lod_w
        and wc_rate_w > float(cfg["chute_widening_rate_w_yr"])
    ):
        return "Chute-Prone Bend Widening"
    if (
        allow_meander
        and hickin_rc_w is not None
        and math.isfinite(hickin_rc_w)
        and float(cfg["hickin_lower"]) <= hickin_rc_w <= float(cfg["hickin_upper"])
        and abs(migration) > lod_mig
        and mig_rate_w > float(cfg["rotational_mig_rate_w_yr"])
    ):
        return "Rotational Bend Expansion"
    pinned_active = abs(migration) > lod_mig and mig_rate_w > float(cfg["pinned_mig_rate_w_yr"])
    if (state_l == "Eroding" and state_r == "Stable" and pinned_active) or (
        state_r == "Eroding" and state_l == "Stable" and pinned_active
    ):
        return "One-Bank Retreat with Opposite Bank Stable"
    if abs(migration) > lod_mig and mig_rate_w > float(cfg["pinned_mig_rate_w_yr"]) and abs(width_change) < abs(migration):
        return "Translational Lateral Shift"
    if state_l == "Eroding" and state_r == "Eroding":
        return "Bilateral Bank Retreat / Widening"
    if state_l == "Accreting" and state_r == "Accreting":
        return "Bilateral Bank Advance / Narrowing"
    eq_r = float(cfg["equilibrium_rate_w_yr"])
    if (abs(migration) <= lod_mig and abs(width_change) <= lod_w) or (mig_rate_w < eq_r and abs_wc_rate_w < eq_r):
        return "Planform Quasi-Equilibrium"
    return "Lateral Bank Shift"


def calculate_transect_dynamics(
    nbm_l: float,
    nbm_r: float,
    stable_threshold: float,
    *,
    w_ref: Optional[float] = None,
    dt_years: float = 1.0,
    hickin_rc_w: Optional[float] = None,
    neck_w_ratio: Optional[float] = None,
    curv: Optional[float] = None,
    accel_c: Optional[float] = None,
    accel_speed: Optional[float] = None,
    vel_c: Optional[float] = None,
    planform_hint: Optional[str] = None,
    dynamics_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cfg = resolve_dynamics_config(dynamics_config)
    state_l = get_bank_state(nbm_l, stable_threshold)
    deg_l = get_degree(nbm_l, stable_threshold, w_ref=w_ref, dt_years=dt_years, cfg=cfg)
    state_r = get_bank_state(nbm_r, stable_threshold)
    deg_r = get_degree(nbm_r, stable_threshold, w_ref=w_ref, dt_years=dt_years, cfg=cfg)

    width_change = -(nbm_l + nbm_r)
    migration = (nbm_l - nbm_r) / 2.0
    # Propagated 2-bank thresholds from single-bank LoD:
    #   Width_Change = -(L + R) -> sigma_W = sqrt(2) * sigma_bank
    #   Migration    = (L - R)/2 -> sigma_M = sigma_bank / sqrt(2)
    lod_w = float(stable_threshold) * math.sqrt(2.0)
    lod_m = float(stable_threshold) / math.sqrt(2.0)
    deg_w = get_degree(width_change, lod_w, w_ref=w_ref, dt_years=dt_years, cfg=cfg)
    deg_m = get_degree(migration, lod_m, w_ref=w_ref, dt_years=dt_years, cfg=cfg)

    return {
        "State_L": state_l,
        "Degree_L": deg_l,
        "State_R": state_r,
        "Degree_R": deg_r,
        "Width_Change": width_change,
        "Migration": migration,
        "Degree_W": deg_w,
        "Degree_M": deg_m,
        "Process": classify_process(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m),
        "Fluvial_Regime": classify_fluvial_regime(
            state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m,
            hickin_rc_w=hickin_rc_w,
            neck_w_ratio=neck_w_ratio,
            curv=curv,
            accel_c=accel_c,
            accel_speed=accel_speed,
            vel_c=vel_c,
            planform_hint=planform_hint,
            w_ref=w_ref,
            dt_years=dt_years,
            lod_m=stable_threshold,
            dynamics_config=cfg,
        ),
        "Stability_Hazard": classify_stability_hazard(
            deg_w,
            deg_m,
            neck_w_ratio=neck_w_ratio,
            accel_c=accel_c,
            accel_speed=accel_speed,
            vel_c=vel_c,
            migration=migration,
            planform_hint=planform_hint,
            hickin_rc_w=hickin_rc_w,
            width_change=width_change,
            w_ref=w_ref,
            dynamics_config=cfg,
        ),
        "Planform_Mech": classify_migration_mechanism(
            state_l,
            state_r,
            width_change,
            migration,
            hickin_rc_w=hickin_rc_w,
            neck_w_ratio=neck_w_ratio,
            planform_hint=planform_hint,
            w_ref=w_ref,
            dt_years=dt_years,
            lod_m=stable_threshold,
            dynamics_config=cfg,
        ),
    }


def _resolve_period_lod(
    lbl: str,
    s_tag: str,
    e_tag: str,
    records: Sequence[Dict[str, Any]],
    field_names: Sequence[str],
    cfg: Dict[str, Any],
    intersects_uncy_by_tag: Optional[Dict[str, float]] = None,
) -> float:
    """Computes physical Level of Detection `LoD = hypot(uncy_1, uncy_2)` for period `lbl`."""
    if cfg.get("lod_m") is not None:
        return float(cfg["lod_m"]) * float(cfg["lod_multiplier"])
    if cfg.get("uncy_1_m") is not None and cfg.get("uncy_2_m") is not None:
        return math.hypot(float(cfg["uncy_1_m"]), float(cfg["uncy_2_m"])) * float(cfg["lod_multiplier"])

    # Check per-period LoD columns written by Tool 2.2
    lod_cols = [
        f for f in field_names
        if f.lower() in (f"lod_{lbl.lower()}_l_m", f"lod_{lbl.lower()}_r_m", f"lod_{lbl.lower()}_m")
    ]
    if lod_cols:
        vals = [
            float(rec[c])
            for rec in records
            for c in lod_cols
            if rec.get(c) is not None and math.isfinite(float(rec[c]))
        ]
        if vals:
            return float(np.median(vals)) * float(cfg["lod_multiplier"])

    if intersects_uncy_by_tag and s_tag in intersects_uncy_by_tag and e_tag in intersects_uncy_by_tag:
        return math.hypot(intersects_uncy_by_tag[s_tag], intersects_uncy_by_tag[e_tag]) * float(cfg["lod_multiplier"])

    mean_uncy_col = next(
        (f for f in field_names if f.lower() in ("mean_uncy_m", "uncy_m", "uncertainty", "uncy", "dsas_uncy")),
        None,
    )
    if mean_uncy_col:
        vals = [
            float(rec[mean_uncy_col])
            for rec in records
            if rec.get(mean_uncy_col) is not None and math.isfinite(float(rec[mean_uncy_col]))
        ]
        if vals:
            u = float(np.median(vals))
            return math.hypot(u, u) * float(cfg["lod_multiplier"])

    u_def = float(cfg["default_uncy_m"])
    return math.hypot(u_def, u_def) * float(cfg["lod_multiplier"])


def classify_channel_dynamics(
    transects: str,
    period_mode: str = "All Available NBM Periods (from layer)",
    period_combinations: Optional[Any] = None,
    *,
    out_transects: Optional[str] = None,
    transects_layer: Optional[str] = None,
    intersects: Optional[str] = None,
    intersects_layer: Optional[str] = None,
    date_field: str = "Date",
    dynamics_config: Optional[Dict[str, Any]] = None,
    write_output: bool = True,
    _transects_vl: Optional[VectorLayer] = None,
    _intersects_vl: Optional[VectorLayer] = None,
) -> Dict[str, Any]:
    """
    Tool 4: Pure-Python Fluvial Regime & Channel Dynamics Classifier.

    Auto-reprojects `EPSG:3857` inputs to local UTM via `DynamicUTMTransformer`,
    uses physical Level of Detection (`LoD = hypot(uncy_1, uncy_2)`) instead of
    `0.25 * std(NBM)`, normalizes all regime & hazard criteria by channel width
    `W` and elapsed time `dt_years`, excludes active narrowing (`width_change < 0`)
    from erosion-hazard points, and exposes all thresholds via `dynamics_config`.
    """
    cfg = resolve_dynamics_config(dynamics_config)
    logger.info("Tool 2.4 classify_channel_dynamics starting: transects=%s mode=%r", transects, period_mode)
    t_vl = _transects_vl if _transects_vl is not None else read_vector(transects, layer=transects_layer)
    if not t_vl.is_projected:
        raise ValueError("Input transects must be in a Projected Coordinate System (PCS).")
    if not t_vl.records:
        raise ValueError("Input transects layer is empty.")

    [t_vl], crs_info = reproject_layers_if_web_mercator(
        [t_vl], context_label="Tool 2.4 (classify_channel_dynamics)"
    )

    intersects_uncy_by_tag: Dict[str, float] = {}
    if _intersects_vl is not None or intersects:
        try:
            i_vl = _intersects_vl if _intersects_vl is not None else read_vector(intersects, layer=intersects_layer)  # type: ignore[arg-type]
            i_cols = list(i_vl.records[0].keys()) if i_vl.records else []
            d_col = resolve_date_field(i_cols, date_field)
            u_col = resolve_uncy_field(i_cols)
            if d_col in i_cols and u_col:
                by_tag: Dict[str, List[float]] = {}
                for rec in i_vl.records:
                    d_obj = parse_date_value(rec.get(d_col))
                    u_v = rec.get(u_col)
                    if d_obj is not None and u_v is not None:
                        by_tag.setdefault(str(d_obj.year), []).append(float(u_v))
                        by_tag.setdefault(d_obj.strftime("%Y%m%d"), []).append(float(u_v))
                for k, lst in by_tag.items():
                    intersects_uncy_by_tag[k] = float(np.median(lst))
        except Exception as exc:
            warn_msg = (
                f"[Tool 2.4] Failed to read intersects layer {intersects!r} for per-epoch "
                f"LoD calculation ({exc}); falling back to transect LoD / default_uncy_m."
            )
            logger.warning(warn_msg)
            warnings.warn(warn_msg, UserWarning, stacklevel=2)

    field_names = list(dict.fromkeys(k for rec in t_vl.records for k in rec.keys()))
    available_pairs = parse_available_nbm_periods(field_names)
    if not available_pairs:
        raise ValueError(
            "No matching Left and Right NBM fields found on input transects "
            "(expected NBM_<period>_L_m and NBM_<period>_R_m)."
        )

    requested_pairs: List[Tuple[str, str]] = []
    if period_combinations is not None:
        if isinstance(period_combinations, str):
            requested_pairs = _parse_period_combinations(None, period_combinations)
        else:
            requested_pairs = _parse_period_combinations(period_combinations)
    elif period_mode and str(period_mode).strip():
        m_low = str(period_mode).lower()
        unique_dates = sorted({p[0] for p in available_pairs} | {p[1] for p in available_pairs})
        if "consecutive" in m_low:
            requested_pairs = [
                (unique_dates[i], unique_dates[i + 1])
                for i in range(len(unique_dates) - 1)
                if any(p[0] == unique_dates[i] and p[1] == unique_dates[i + 1] for p in available_pairs)
            ]
        elif "recent" in m_low and len(unique_dates) >= 2:
            latest = unique_dates[-1]
            requested_pairs = [
                (s, latest)
                for s in unique_dates[:-1]
                if any(p[0] == s and p[1] == latest for p in available_pairs)
            ]
        else:
            parsed = _parse_period_combinations(period_mode)
            if parsed:
                requested_pairs = parsed

    if not requested_pairs:
        requested_pairs = [(p[0], p[1]) for p in available_pairs]

    resolved_periods: List[Tuple[str, str, str, str, str]] = []
    for s, e in requested_pairs:
        matched = None
        for av_s, av_e, lbl, lf, rf in available_pairs:
            if (s == av_s and e == av_e) or (s == lbl or f"{s}_{e}" == lbl):
                matched = (av_s, av_e, lbl, lf, rf)
                break
        if matched is None:
            cand_l = f"NBM_{s}_{e}_L_m"
            cand_r = f"NBM_{s}_{e}_R_m"
            lf = next((f for f in field_names if f.lower() == cand_l.lower()), None)
            rf = next((f for f in field_names if f.lower() == cand_r.lower()), None)
            if lf and rf:
                matched = (s, e, f"{s}_{e}", lf, rf)
        if matched and matched not in resolved_periods:
            resolved_periods.append(matched)

    if not resolved_periods:
        resolved_periods = list(available_pairs)

    morph_fields = {
        "hickin": next((f for f in field_names if f.lower() == "hickin_rc_w"), None),
        "neck_ratio": next((f for f in field_names if f.lower() == "neck_width_ratio"), None),
        "curv": next((f for f in field_names if f.lower() == "curv_center_1_m"), None),
        "accel": next((f for f in field_names if f.lower() == "accel_c_m_yr2"), None),
        "accel_speed": next((f for f in field_names if f.lower() == "accel_speed_m_yr2"), None),
        "vel": next((f for f in field_names if f.lower() == "vel_c_m_yr"), None),
        "planform_hint": next((f for f in field_names if f.lower() == "reach_planform_hint"), None),
    }
    has_morphometrics = any(morph_fields[k] for k in ("hickin", "neck_ratio", "curv", "accel", "accel_speed", "vel"))

    # Pre-validate target format column limit BEFORE processing or writing!
    target = out_transects or transects
    existing_col_set = {f.lower() for f in field_names}
    planned_new_cols = set()
    latest_end_tag = max((e_tag for _, e_tag, _, _, _ in resolved_periods), key=str)
    for _, e_tag, lbl, _, _ in resolved_periods:
        period_uses_morph = has_morphometrics and (e_tag == latest_end_tag)
        p_cols = [
            f"WidthChange_{lbl}_m",
            f"Migration_{lbl}_m",
            f"Process_{lbl}",
            f"WidthChange_Degree_{lbl}",
            f"Migration_Degree_{lbl}",
        ]
        if period_uses_morph:
            p_cols.extend([f"Fluvial_Regime_{lbl}", f"Stability_Hazard_{lbl}", f"Planform_Mech_{lbl}"])
        for cname in p_cols:
            if cname.lower() not in existing_col_set:
                planned_new_cols.add(cname)

    validate_field_count_for_format(
        target,
        len(field_names) + len(planned_new_cols),
        context="Tool 2.4 (classify_channel_dynamics)",
    )

    width_col = next(
        (
            f for cand in ("normal_wetted_width_m", "normal_width_m", "w_curr_m", "mean_width_m")
            for f in field_names if f.lower() == cand
        ),
        None,
    )
    if width_col:
        w_vals_all = [
            float(rec[width_col])
            for rec in t_vl.records
            if rec.get(width_col) is not None and math.isfinite(float(rec[width_col])) and float(rec[width_col]) > 0
        ]
        reach_w_mean = float(np.mean(w_vals_all)) if w_vals_all else float(cfg["fallback_width_m"])
    else:
        reach_w_mean = float(cfg["fallback_width_m"])

    # Per-Reach_ID fallback width mean when Reach_ID already exists with >= 2 reaches (zero schema change)
    reach_col = next((f for f in field_names if f.lower() == "reach_id"), None)
    per_reach_w_mean: Dict[str, float] = {}
    row_reach_keys: Optional[List[Optional[str]]] = None
    if reach_col is not None and width_col is not None:
        raw_rks: List[Optional[str]] = []
        grouped_w: Dict[str, List[float]] = {}
        for rec in t_vl.records:
            rv = rec.get(reach_col)
            if rv is None or (isinstance(rv, float) and math.isnan(rv)):
                rk = None
            else:
                rs = str(rv).strip()
                rk = rs if rs else None
            raw_rks.append(rk)
            if rk is not None:
                wv = rec.get(width_col)
                if wv is not None:
                    try:
                        fv = float(wv)
                        if math.isfinite(fv) and fv > 0.0:
                            grouped_w.setdefault(rk, []).append(fv)
                    except (TypeError, ValueError):
                        pass
        unique_rks = {rk for rk in raw_rks if rk is not None}
        if len(unique_rks) >= 2:
            row_reach_keys = raw_rks
            for rk, vals in grouped_w.items():
                if vals:
                    per_reach_w_mean[rk] = float(np.mean(vals))

    # Pre-extract vectorized arrays once outside the period loop
    n_rows = len(t_vl.records)

    def _extract_opt_float(col: Optional[str]) -> List[Optional[float]]:
        if not col:
            return [None] * n_rows
        out_vals: List[Optional[float]] = []
        for rec in t_vl.records:
            rv = rec.get(col)
            if rv is None:
                out_vals.append(None)
                continue
            try:
                fv = float(rv)
                out_vals.append(fv if math.isfinite(fv) else None)
            except (TypeError, ValueError):
                out_vals.append(None)
        return out_vals

    raw_w_vals = _extract_opt_float(width_col)
    if row_reach_keys is not None:
        w_local_arr = np.array(
            [
                v
                if (v is not None and v > 0.0)
                else per_reach_w_mean.get(rk, reach_w_mean) if rk is not None else reach_w_mean
                for v, rk in zip(raw_w_vals, row_reach_keys)
            ],
            dtype=np.float64,
        )
    else:
        w_local_arr = np.array(
            [
                v if (v is not None and v > 0.0) else reach_w_mean
                for v in raw_w_vals
            ],
            dtype=np.float64,
        )
    hickin_arr = _extract_opt_float(morph_fields["hickin"])
    neck_arr = _extract_opt_float(morph_fields["neck_ratio"])
    curv_arr = _extract_opt_float(morph_fields["curv"])
    accel_arr = _extract_opt_float(morph_fields["accel"])
    accel_spd_arr = _extract_opt_float(morph_fields["accel_speed"])
    vel_arr = _extract_opt_float(morph_fields["vel"])
    hint_arr = [
        str(rec[morph_fields["planform_hint"]]) if (morph_fields["planform_hint"] and rec.get(morph_fields["planform_hint"]) is not None) else None
        for rec in t_vl.records
    ]

    fields_added: List[str] = []
    lod_by_period: Dict[str, float] = {}
    records_list = t_vl.records

    for s_tag, e_tag, lbl, lf, rf in resolved_periods:
        dt_years = _infer_period_dt_years(s_tag, e_tag)
        lod_m = _resolve_period_lod(
            lbl, s_tag, e_tag, records_list, field_names, cfg, intersects_uncy_by_tag
        )
        lod_by_period[lbl] = lod_m
        # Avoid look-ahead leakage: apply latest-epoch morphometrics strictly to latest-ending period(s)
        period_uses_morph = has_morphometrics and (e_tag == latest_end_tag)

        f_wc = f"WidthChange_{lbl}_m"
        f_mg = f"Migration_{lbl}_m"
        f_pr = f"Process_{lbl}"
        f_wd = f"WidthChange_Degree_{lbl}"
        f_md = f"Migration_Degree_{lbl}"
        f_fr = f"Fluvial_Regime_{lbl}"
        f_sh = f"Stability_Hazard_{lbl}"
        f_pm = f"Planform_Mech_{lbl}"
        fields_added.extend([f_wc, f_mg, f_pr, f_wd, f_md])
        if period_uses_morph:
            fields_added.extend([f_fr, f_sh, f_pm])

        stable_thresh_arr = np.maximum(lod_m, float(cfg["stable_w_ratio"]) * w_local_arr)
        nl_vals = np.array(
            [np.nan if (rec.get(lf) is None) else float(rec[lf]) for rec in records_list],
            dtype=np.float64,
        )
        nr_vals = np.array(
            [np.nan if (rec.get(rf) is None) else float(rec[rf]) for rec in records_list],
            dtype=np.float64,
        )
        valid_mask = np.isfinite(nl_vals) & np.isfinite(nr_vals)
        wc_vals = -(nl_vals + nr_vals)
        mg_vals = 0.5 * (nl_vals - nr_vals)

        for idx_r in range(n_rows):
            rec = records_list[idx_r]
            if not valid_mask[idx_r]:
                rec[f_wc] = None
                rec[f_mg] = None
                rec[f_pr] = "Insufficient Data"
                rec[f_wd] = "Insufficient Data"
                rec[f_md] = "Insufficient Data"
                if period_uses_morph:
                    rec[f_fr] = "Insufficient Data"
                    rec[f_sh] = "Insufficient Data"
                    rec[f_pm] = "Insufficient Data"
                continue

            nl = float(nl_vals[idx_r])
            nr = float(nr_vals[idx_r])
            w_local = float(w_local_arr[idx_r])
            stable_threshold = float(stable_thresh_arr[idx_r])

            if period_uses_morph:
                dyn = calculate_transect_dynamics(
                    nl,
                    nr,
                    stable_threshold,
                    w_ref=w_local,
                    dt_years=dt_years,
                    hickin_rc_w=hickin_arr[idx_r],
                    neck_w_ratio=neck_arr[idx_r],
                    curv=curv_arr[idx_r],
                    accel_c=accel_arr[idx_r],
                    accel_speed=accel_spd_arr[idx_r],
                    vel_c=vel_arr[idx_r],
                    planform_hint=hint_arr[idx_r],
                    dynamics_config=cfg,
                )
                rec[f_wc] = float(wc_vals[idx_r])
                rec[f_mg] = float(mg_vals[idx_r])
                rec[f_pr] = str(dyn["Process"])
                rec[f_wd] = str(dyn["Degree_W"])
                rec[f_md] = str(dyn["Degree_M"])
                rec[f_fr] = str(dyn["Fluvial_Regime"])
                rec[f_sh] = str(dyn["Stability_Hazard"])
                rec[f_pm] = str(dyn["Planform_Mech"])
            else:
                state_l = get_bank_state(nl, stable_threshold)
                deg_l = get_degree(nl, stable_threshold, w_ref=w_local, dt_years=dt_years, cfg=cfg)
                state_r = get_bank_state(nr, stable_threshold)
                deg_r = get_degree(nr, stable_threshold, w_ref=w_local, dt_years=dt_years, cfg=cfg)
                wc = float(wc_vals[idx_r])
                mg = float(mg_vals[idx_r])
                deg_w = get_degree(wc, stable_threshold * math.sqrt(2.0), w_ref=w_local, dt_years=dt_years, cfg=cfg)
                deg_m = get_degree(mg, stable_threshold / math.sqrt(2.0), w_ref=w_local, dt_years=dt_years, cfg=cfg)
                rec[f_wc] = wc
                rec[f_mg] = mg
                rec[f_pr] = classify_process(state_l, state_r, deg_l, deg_r, wc, mg, deg_w, deg_m)
                rec[f_wd] = deg_w
                rec[f_md] = deg_m

    written: Optional[str] = None
    if write_output:
        t_container, t_parsed_layer, _ = split_vector_target(target, layer=transects_layer)
        out_lyr = t_parsed_layer or t_vl.layer_name
        written = write_vector(t_container, t_vl, layer=out_lyr)
    logger.info(
        "Tool 2.4 classify_channel_dynamics complete: %d transects, %d periods -> %s",
        len(t_vl),
        len(resolved_periods),
        written or "<in-memory>",
    )

    return {
        "output_path": written,
        "periods": [lbl for _, _, lbl, _, _ in resolved_periods],
        "periods_classified": [lbl for _, _, lbl, _, _ in resolved_periods],
        "has_morphometrics": has_morphometrics,
        "fields_added": fields_added,
        "n_transects": len(t_vl),
        "reach_mean_width_m": reach_w_mean,
        "lod_by_period_m": lod_by_period,
        "reprojected_from_3857": bool(crs_info.get("reprojected_from_3857", False)),
        "crs_epsg": crs_info.get("crs_epsg"),
        "transects_vl": t_vl,
    }
