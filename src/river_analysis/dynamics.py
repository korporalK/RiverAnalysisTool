# -*- coding: utf-8 -*-
"""
river_analysis.dynamics
=======================

Tool 4: Pure-Python (ZERO ArcPy) Fluvial Regime & Channel Dynamics Classifier
with dimensionless width- and time-normalized physics and physical Level of
Detection (`LoD = hypot(uncy_1, uncy_2)`), in 100% parity with
`scripts/ChannelDynamicsCalculator.py`.
"""

from __future__ import annotations

import datetime
import logging
import math
import shlex
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from river_analysis.change import (
    reproject_layers_if_web_mercator,
    resolve_date_field,
    resolve_uncy_field,
)
from river_analysis.io import parse_date_value, read_vector, write_vector

logger = logging.getLogger(__name__)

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
    "hickin_lower": 2.0,
    "hickin_upper": 3.2,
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
    accel_norm = (accel_c / w_eff) if (accel_c is not None and math.isfinite(accel_c)) else None
    dim_curv = (abs(curv) * w_eff) if (curv is not None and math.isfinite(curv)) else None

    if neck_w_ratio is not None and math.isfinite(neck_w_ratio) and neck_w_ratio > 0:
        if neck_w_ratio < float(cfg["neck_critical"]) and (deg_m in ("Moderate", "High") or (deg_w == "High" and width_change > 0)):
            return "Critical Meander Cut-off Threat (Imminent Avulsion)"
        if neck_w_ratio < float(cfg["neck_high"]) and deg_m in ("Moderate", "High"):
            return "High Meander Neck Constriction (Cut-off Risk)"
        if (
            neck_w_ratio < float(cfg["neck_chute"])
            and width_change > lod_m
            and wc_rate_w > float(cfg["chute_widening_rate_w_yr"])
            and deg_m in ("Moderate", "High")
        ):
            return "Chute Cut-off Overspill Threat (Point Bar Channeling)"

    if accel_norm is not None and accel_norm > float(cfg["accel_regime_w_yr2"]) and deg_m in ("Moderate", "High"):
        mig_dir = "Right" if migration >= 0 else "Left"
        return f"Accelerating Outer-Bank Attack ({mig_dir} Bank Hotspot)"

    if hickin_rc_w is not None and math.isfinite(hickin_rc_w) and hickin_rc_w > 0:
        h_lo, h_hi = float(cfg["hickin_lower"]), float(cfg["hickin_upper"])
        if h_lo <= hickin_rc_w <= h_hi and deg_m in ("Slight", "Moderate", "High"):
            mig_dir = "Right" if migration >= 0 else "Left"
            return f"Active Bend Migration (Hickin-Nanson Peak Erosion to {mig_dir})"
        if hickin_rc_w < h_lo and (dim_curv is not None and dim_curv > float(cfg["tight_curv_w_min"])):
            return "Tight Bend Retardation (Flow Separation & Eddy Damping)"
        if hickin_rc_w > h_hi and (dim_curv is not None and dim_curv > float(cfg["mild_curv_w_min"])):
            mig_dir = "Right" if migration >= 0 else "Left"
            if abs(migration) > lod_m and mig_rate_w > float(cfg["sweep_mig_rate_w_yr"]):
                return f"Compound Multi-Harmonic Meander Sweep (Translational Migration to {mig_dir})"
            return f"Mild Curvature Bend Sweep (Translational Migration to {mig_dir})"

    if accel_norm is not None and accel_norm < -float(cfg["accel_regime_w_yr2"]) and deg_m in ("Moderate", "High"):
        return "Decelerating Bend Growth (Stabilizing Migration)"

    if state_l == "Eroding" and state_r == "Eroding" and width_change > 0:
        return f"{deg_w} Symmetrical Braided Widening (Floodplain Aggradation)"
    if state_l == "Accreting" and state_r == "Accreting" and width_change < 0:
        return f"{deg_w} Symmetrical Channel Narrowing / Constriction"

    pinned_active = abs(migration) > lod_m and mig_rate_w > float(cfg["pinned_mig_rate_w_yr"])
    if state_l == "Eroding" and state_r == "Stable" and pinned_active:
        return f"{deg_l} Pinned Valley Margin Confinement (Right Bank Resistant/Pinned)"
    if state_r == "Eroding" and state_l == "Stable" and pinned_active:
        return f"{deg_r} Pinned Valley Margin Confinement (Left Bank Resistant/Pinned)"
    if state_l == "Eroding" and state_r != "Eroding":
        opp = "with Point Bar Accretion" if state_r == "Accreting" else "with Stable Right Bank"
        return f"{deg_l} Asymmetrical Left Bank Attack ({opp})"
    if state_r == "Eroding" and state_l != "Eroding":
        opp = "with Point Bar Accretion" if state_l == "Accreting" else "with Stable Left Bank"
        return f"{deg_r} Asymmetrical Right Bank Attack ({opp})"

    if state_l == "Accreting" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Narrowing (Left Bank Encroachment)"
    if state_r == "Accreting" and state_l == "Stable":
        return f"{deg_r} Asymmetrical Narrowing (Right Bank Encroachment)"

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
    width_change: float = 0.0,
    w_ref: Optional[float] = None,
    dynamics_config: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Exploratory geomorphic stability & bank-erosion hazard index.
    Wetted channel narrowing (`width_change < 0`) is excluded from positive
    widening/erosion hazard points, and acceleration is normalized by `w_ref`.
    """
    cfg = resolve_dynamics_config(dynamics_config)
    w_eff = max(float(w_ref) if (w_ref is not None and w_ref > 0) else float(cfg["fallback_width_m"]), 1e-3)

    hazard_score = 0
    hazard_score += {"High": 3, "Moderate": 2, "Slight": 1}.get(deg_m, 0)
    if width_change > 0.0:
        hazard_score += {"High": 3, "Moderate": 2, "Slight": 1}.get(deg_w, 0)

    if neck_w_ratio is not None and math.isfinite(neck_w_ratio) and neck_w_ratio > 0:
        if neck_w_ratio < float(cfg["neck_critical"]):
            hazard_score += 4
        elif neck_w_ratio < float(cfg["neck_high"]):
            hazard_score += 2
    if accel_c is not None and math.isfinite(accel_c):
        accel_norm = accel_c / w_eff
        if accel_norm > float(cfg["accel_hazard_high_w_yr2"]):
            hazard_score += 2
        elif accel_norm > float(cfg["accel_hazard_mod_w_yr2"]):
            hazard_score += 1
    if hickin_rc_w is not None and math.isfinite(hickin_rc_w) and float(cfg["hickin_lower"]) <= hickin_rc_w <= float(cfg["hickin_upper"]):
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

    if neck_w_ratio is not None and math.isfinite(neck_w_ratio) and 0 < neck_w_ratio < float(cfg["neck_mech_cutoff"]):
        return "Meander Neck Choking / Cut-off"
    if (
        neck_w_ratio is not None
        and math.isfinite(neck_w_ratio)
        and float(cfg["neck_mech_cutoff"]) <= neck_w_ratio < float(cfg["neck_chute"])
        and width_change > lod_m
        and wc_rate_w > float(cfg["chute_widening_rate_w_yr"])
    ):
        return "Chute Cut-off Channeling"
    if (
        hickin_rc_w is not None
        and math.isfinite(hickin_rc_w)
        and float(cfg["hickin_lower"]) <= hickin_rc_w <= float(cfg["hickin_upper"])
        and abs(migration) > lod_m
        and mig_rate_w > float(cfg["rotational_mig_rate_w_yr"])
    ):
        return "Rotational Bend Expansion"
    pinned_active = abs(migration) > lod_m and mig_rate_w > float(cfg["pinned_mig_rate_w_yr"])
    if (state_l == "Eroding" and state_r == "Stable" and pinned_active) or (
        state_r == "Eroding" and state_l == "Stable" and pinned_active
    ):
        return "Pinned Valley Margin Confinement"
    if abs(migration) > lod_m and mig_rate_w > float(cfg["pinned_mig_rate_w_yr"]) and abs(width_change) < abs(migration):
        return "Translational Meander Sweep"
    if state_l == "Eroding" and state_r == "Eroding":
        return "Symmetrical Reach Aggradation"
    if state_l == "Accreting" and state_r == "Accreting":
        return "Uniform Channel Constriction"
    eq_r = float(cfg["equilibrium_rate_w_yr"])
    if (abs(migration) <= lod_m and abs(width_change) <= lod_m) or (mig_rate_w < eq_r and abs_wc_rate_w < eq_r):
        return "Static Channel Equilibrium"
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
    vel_c: Optional[float] = None,
    dynamics_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cfg = resolve_dynamics_config(dynamics_config)
    state_l = get_bank_state(nbm_l, stable_threshold)
    deg_l = get_degree(nbm_l, stable_threshold, w_ref=w_ref, dt_years=dt_years, cfg=cfg)
    state_r = get_bank_state(nbm_r, stable_threshold)
    deg_r = get_degree(nbm_r, stable_threshold, w_ref=w_ref, dt_years=dt_years, cfg=cfg)

    width_change = -(nbm_l + nbm_r)
    migration = (nbm_l - nbm_r) / 2.0
    deg_w = get_degree(width_change, stable_threshold, w_ref=w_ref, dt_years=dt_years, cfg=cfg)
    deg_m = get_degree(migration, stable_threshold, w_ref=w_ref, dt_years=dt_years, cfg=cfg)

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
            vel_c=vel_c,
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
    t_vl = read_vector(transects, layer=transects_layer)
    if not t_vl.is_projected:
        raise ValueError("Input transects must be in a Projected Coordinate System (PCS).")
    if not t_vl.records:
        raise ValueError("Input transects layer is empty.")

    [t_vl], crs_info = reproject_layers_if_web_mercator(
        [t_vl], context_label="Tool 2.4 (classify_channel_dynamics)"
    )

    intersects_uncy_by_tag: Dict[str, float] = {}
    if intersects:
        try:
            i_vl = read_vector(intersects, layer=intersects_layer)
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
        except Exception:
            pass

    field_names = list(t_vl.records[0].keys())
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
        "vel": next((f for f in field_names if f.lower() == "vel_c_m_yr"), None),
    }
    has_morphometrics = any(morph_fields.values())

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

    fields_added: List[str] = []
    lod_by_period: Dict[str, float] = {}

    for s_tag, e_tag, lbl, lf, rf in resolved_periods:
        dt_years = _infer_period_dt_years(s_tag, e_tag)
        lod_m = _resolve_period_lod(
            lbl, s_tag, e_tag, t_vl.records, field_names, cfg, intersects_uncy_by_tag
        )
        lod_by_period[lbl] = lod_m

        f_wc = f"WidthChange_{lbl}_m"
        f_mg = f"Migration_{lbl}_m"
        f_pr = f"Process_{lbl}"
        f_wd = f"WidthChange_Degree_{lbl}"
        f_md = f"Migration_Degree_{lbl}"
        fields_added.extend([f_wc, f_mg, f_pr, f_wd, f_md])
        if has_morphometrics:
            fields_added.extend([f"Fluvial_Regime_{lbl}", f"Stability_Hazard_{lbl}", f"Planform_Mech_{lbl}"])

        for rec in t_vl.records:
            raw_nl = rec.get(lf)
            raw_nr = rec.get(rf)
            if raw_nl is None or raw_nr is None:
                rec[f_wc] = None
                rec[f_mg] = None
                rec[f_pr] = "Insufficient Data"
                rec[f_wd] = "Insufficient Data"
                rec[f_md] = "Insufficient Data"
                if has_morphometrics:
                    rec[f"Fluvial_Regime_{lbl}"] = "Insufficient Data"
                    rec[f"Stability_Hazard_{lbl}"] = "Insufficient Data"
                    rec[f"Planform_Mech_{lbl}"] = "Insufficient Data"
                continue

            nl = float(raw_nl)
            nr = float(raw_nr)
            if not (math.isfinite(nl) and math.isfinite(nr)):
                rec[f_wc] = None
                rec[f_mg] = None
                rec[f_pr] = "Insufficient Data"
                rec[f_wd] = "Insufficient Data"
                rec[f_md] = "Insufficient Data"
                if has_morphometrics:
                    rec[f"Fluvial_Regime_{lbl}"] = "Insufficient Data"
                    rec[f"Stability_Hazard_{lbl}"] = "Insufficient Data"
                    rec[f"Planform_Mech_{lbl}"] = "Insufficient Data"
                continue

            w_local = (
                float(rec[width_col])
                if (width_col and rec.get(width_col) is not None and math.isfinite(float(rec[width_col])) and float(rec[width_col]) > 0)
                else reach_w_mean
            )
            stable_threshold = max(lod_m, float(cfg["stable_w_ratio"]) * w_local)

            hickin_val = float(rec[morph_fields["hickin"]]) if morph_fields["hickin"] and rec.get(morph_fields["hickin"]) is not None else None
            neck_val = float(rec[morph_fields["neck_ratio"]]) if morph_fields["neck_ratio"] and rec.get(morph_fields["neck_ratio"]) is not None else None
            curv_val = float(rec[morph_fields["curv"]]) if morph_fields["curv"] and rec.get(morph_fields["curv"]) is not None else None
            accel_val = float(rec[morph_fields["accel"]]) if morph_fields["accel"] and rec.get(morph_fields["accel"]) is not None else None
            vel_val = float(rec[morph_fields["vel"]]) if morph_fields["vel"] and rec.get(morph_fields["vel"]) is not None else None

            dyn = calculate_transect_dynamics(
                nl,
                nr,
                stable_threshold,
                w_ref=w_local,
                dt_years=dt_years,
                hickin_rc_w=hickin_val,
                neck_w_ratio=neck_val,
                curv=curv_val,
                accel_c=accel_val,
                vel_c=vel_val,
                dynamics_config=cfg,
            )
            rec[f_wc] = float(dyn["Width_Change"])
            rec[f_mg] = float(dyn["Migration"])
            rec[f_pr] = str(dyn["Process"])
            rec[f_wd] = str(dyn["Degree_W"])
            rec[f_md] = str(dyn["Degree_M"])
            if has_morphometrics:
                rec[f"Fluvial_Regime_{lbl}"] = str(dyn["Fluvial_Regime"])
                rec[f"Stability_Hazard_{lbl}"] = str(dyn["Stability_Hazard"])
                rec[f"Planform_Mech_{lbl}"] = str(dyn["Planform_Mech"])

    target = out_transects or transects
    out_lyr = transects_layer or t_vl.layer_name
    written = write_vector(target, t_vl, layer=out_lyr)
    logger.info(
        "Tool 2.4 classify_channel_dynamics complete: %d transects, %d periods -> %s",
        len(t_vl),
        len(resolved_periods),
        written,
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
    }
