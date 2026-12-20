# ---------------------------------------------------------------------------
# ChannelDynamicsCalculator.py
#
# Description:
#   An ArcGIS Pro tool that calculates higher-level channel dynamics
#   (width change, lateral migration, fluvial regimes, and stability hazards)
#   using dimensionless width- and time-normalized physics and physical Level
#   of Detection (LoD) in 100% parity with `river_analysis.dynamics`.
#
# Author: Raihan Ahmad Khan
# Contact: raihanahmadkhan@gmail.com
# Version: 1.0
# ---------------------------------------------------------------------------

import datetime
import math
import shlex

import arcpy
import numpy as np


_WEB_MERCATOR_WKIDS = {3857, 3785, 900913, 102100, 102113}

DEFAULT_DYNAMICS_CONFIG = {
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


def resolve_dynamics_config(dynamics_config=None):
    cfg = dict(DEFAULT_DYNAMICS_CONFIG)
    if dynamics_config:
        for k, v in dynamics_config.items():
            if v is not None:
                cfg[k] = v
    return cfg


def _is_web_mercator_sr(sr):
    if sr is None:
        return False
    wkid = getattr(sr, "factoryCode", 0) or 0
    if int(wkid) in _WEB_MERCATOR_WKIDS:
        return True
    name_low = (getattr(sr, "name", "") or "").lower()
    if "transverse" in name_low or "utm" in name_low:
        return False
    return ("mercator" in name_low) or ("pseudo" in name_low) or ("auxiliary" in name_low)


def _infer_period_dt_years(start_tag, end_tag):
    def _parse(tag):
        if isinstance(tag, datetime.datetime):
            return tag.date()
        if isinstance(tag, datetime.date):
            return tag
        if isinstance(tag, (int, float)) and not isinstance(tag, bool):
            fv = float(tag)
            if math.isfinite(fv) and fv.is_integer() and 1900 <= int(fv) <= 2150:
                return datetime.date(int(fv), 1, 1)
            return None
        raw_s = str(tag).strip().strip("'\"")
        if not raw_s:
            return None
        import re as _re
        s = _re.split(r"[T ]+(?=\d{2}:\d{2})", raw_s, maxsplit=1)[0].strip()
        if s.endswith("Z"):
            s = s[:-1].strip()
        if len(s) == 8 and s.isdigit():
            try:
                return datetime.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
            except ValueError:
                pass
        if len(s) == 4 and s.isdigit():
            return datetime.date(int(s), 1, 1)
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
                return datetime.datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        return None

    d1, d2 = _parse(start_tag), _parse(end_tag)
    if d1 is not None and d2 is not None and d2 > d1:
        if len(str(start_tag).strip()) == 4 and len(str(end_tag).strip()) == 4:
            return max(1.0, float(d2.year - d1.year))
        return max(1.0 / 365.25, (d2 - d1).days / 365.25)
    return 1.0


def parse_available_nbm_periods(field_names):
    """Scans field names and pairs up matching Left and Right NBM fields."""
    l_fields = {}
    r_fields = {}
    for f in field_names:
        fu = f.upper()
        if fu.startswith("NBM_") and fu.endswith("_L_M"):
            l_fields[fu[4:-4]] = f
        elif fu.startswith("NBM_") and fu.endswith("_R_M"):
            r_fields[fu[4:-4]] = f

    pairs = []
    for base, lf in l_fields.items():
        if base in r_fields:
            rf = r_fields[base]
            period_label = lf[4:-4]
            parts = period_label.split("_")
            start_str, end_str = (parts[0], parts[1]) if len(parts) == 2 else (period_label, period_label)
            pairs.append((start_str, end_str, period_label, lf, rf))
    return pairs


def _parse_period_combinations(param_val, param_text=None):
    pairs = []
    if isinstance(param_val, (list, tuple)):
        for row in param_val:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                s = str(row[0]).strip().strip("'\"")
                e = str(row[1]).strip().strip("'\"")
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


# --- Tool Validation Class ---
class ToolValidator:
    def __init__(self):
        self.params = arcpy.GetParameterInfo()

    def initializeParameters(self):
        return

    def updateParameters(self):
        p_transects = self.params[0]
        p_mode = self.params[1]
        p_periods = self.params[2]

        if not p_periods.columns or len(p_periods.columns) < 2:
            p_periods.columns = [
                ["GPString", "Start Date / Year"],
                ["GPString", "End Date / Year"],
            ]
        if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
            p_periods.filters[0].type = "ValueList"
            p_periods.filters[1].type = "ValueList"

        if p_transects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_transects.valueAsText)]
                matched_pairs = parse_available_nbm_periods(fields)
                if matched_pairs:
                    unique_dates = set()
                    for s, e, _, _, _ in matched_pairs:
                        unique_dates.add(s)
                        unique_dates.add(e)
                    sorted_dates = sorted(unique_dates)
                    p_periods.filters[0].list = sorted_dates
                    p_periods.filters[1].list = sorted_dates
                    mode = str(p_mode.value) if p_mode.value else "All Available NBM Periods (from layer)"

                    if p_mode.altered or not p_periods.values or len(p_periods.values) == 0:
                        if mode == "All Consecutive Periods (Step-by-Step)":
                            consec = [
                                [sorted_dates[i], sorted_dates[i + 1]]
                                for i in range(len(sorted_dates) - 1)
                                if any(p[0] == sorted_dates[i] and p[1] == sorted_dates[i + 1] for p in matched_pairs)
                            ]
                            p_periods.values = consec if consec else [[p[0], p[1]] for p in matched_pairs]
                        elif mode == "All Historical Periods to Most Recent":
                            to_recent = []
                            if len(sorted_dates) >= 2:
                                latest = sorted_dates[-1]
                                to_recent = [
                                    [s, latest]
                                    for s in sorted_dates[:-1]
                                    if any(p[0] == s and p[1] == latest for p in matched_pairs)
                                ]
                            p_periods.values = to_recent if to_recent else [[p[0], p[1]] for p in matched_pairs]
                        elif mode == "Custom Selection (Specify in Table Below)":
                            if not p_periods.values and matched_pairs:
                                p_periods.values = [[matched_pairs[0][0], matched_pairs[0][1]]]
                        else:
                            p_periods.values = [[p[0], p[1]] for p in matched_pairs]
            except Exception:
                pass
        else:
            p_periods.filters[0].list = []
            p_periods.filters[1].list = []
            p_periods.values = None

    def updateMessages(self):
        p_transects = self.params[0]
        p_periods = self.params[2]
        if p_transects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_transects.valueAsText)]
                if not parse_available_nbm_periods(fields):
                    p_transects.setWarningMessage(
                        "Input transects layer lacks matching NBM_<period>_L_m and NBM_<period>_R_m fields."
                    )
                else:
                    p_transects.clearMessage()
            except Exception:
                pass
        if p_periods.value:
            pairs = _parse_period_combinations(p_periods.value, p_periods.valueAsText)
            for i, (s, e) in enumerate(pairs):
                if s == e:
                    p_periods.setErrorMessage(f"Row {i + 1}: Start Date and End Date cannot be identical ({s}).")
                    break


def get_degree(value, stable_threshold, w_ref=None, dt_years=1.0, cfg=None):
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


def get_bank_state(nbm_val, stable_threshold):
    if abs(nbm_val) < stable_threshold:
        return "Stable"
    return "Accreting" if nbm_val > 0 else "Eroding"


def classify_process(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m):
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
    state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m,
    hickin_rc_w=None, neck_w_ratio=None, curv=None, accel_c=None, vel_c=None,
    *, w_ref=None, dt_years=1.0, lod_m=0.0, dynamics_config=None,
):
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
    deg_w, deg_m, neck_w_ratio=None, accel_c=None, hickin_rc_w=None,
    *, width_change=0.0, w_ref=None, dynamics_config=None,
):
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
    state_l, state_r, width_change, migration, hickin_rc_w=None, neck_w_ratio=None,
    *, w_ref=None, dt_years=1.0, lod_m=0.0, dynamics_config=None,
):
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
    nbm_l, nbm_r, stable_threshold,
    *, w_ref=None, dt_years=1.0,
    hickin_rc_w=None, neck_w_ratio=None, curv=None, accel_c=None, vel_c=None,
    dynamics_config=None,
):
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
        "State_L": state_l, "Degree_L": deg_l,
        "State_R": state_r, "Degree_R": deg_r,
        "Width_Change": width_change, "Migration": migration,
        "Degree_W": deg_w, "Degree_M": deg_m,
        "Process": classify_process(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m),
        "Fluvial_Regime": classify_fluvial_regime(
            state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m,
            hickin_rc_w=hickin_rc_w, neck_w_ratio=neck_w_ratio, curv=curv, accel_c=accel_c, vel_c=vel_c,
            w_ref=w_ref, dt_years=dt_years, lod_m=stable_threshold, dynamics_config=cfg,
        ),
        "Stability_Hazard": classify_stability_hazard(
            deg_w, deg_m, neck_w_ratio=neck_w_ratio, accel_c=accel_c, hickin_rc_w=hickin_rc_w,
            width_change=width_change, w_ref=w_ref, dynamics_config=cfg,
        ),
        "Planform_Mech": classify_migration_mechanism(
            state_l, state_r, width_change, migration, hickin_rc_w=hickin_rc_w, neck_w_ratio=neck_w_ratio,
            w_ref=w_ref, dt_years=dt_years, lod_m=stable_threshold, dynamics_config=cfg,
        ),
    }


def _resolve_period_lod(lbl, existing_field_names, raw_data, needed_fields, cfg):
    if cfg.get("lod_m") is not None:
        return float(cfg["lod_m"]) * float(cfg["lod_multiplier"])
    if cfg.get("uncy_1_m") is not None and cfg.get("uncy_2_m") is not None:
        return math.hypot(float(cfg["uncy_1_m"]), float(cfg["uncy_2_m"])) * float(cfg["lod_multiplier"])

    lod_cols = [
        f for f in existing_field_names
        if f.lower() in (f"lod_{lbl.lower()}_l_m", f"lod_{lbl.lower()}_r_m", f"lod_{lbl.lower()}_m")
    ]
    for c in lod_cols:
        if c not in needed_fields:
            needed_fields.append(c)
    if lod_cols:
        vals = [
            float(row[needed_fields.index(c)])
            for row in raw_data.values()
            for c in lod_cols
            if row[needed_fields.index(c)] is not None and math.isfinite(float(row[needed_fields.index(c)]))
        ]
        if vals:
            return float(np.median(vals)) * float(cfg["lod_multiplier"])

    mean_u_col = next((f for f in existing_field_names if f.lower() in ("mean_uncy_m", "uncy_m", "dsas_uncy")), None)
    if mean_u_col and mean_u_col in needed_fields:
        idx_u = needed_fields.index(mean_u_col)
        vals = [
            float(row[idx_u])
            for row in raw_data.values()
            if row[idx_u] is not None and math.isfinite(float(row[idx_u]))
        ]
        if vals:
            u = float(np.median(vals))
            return math.hypot(u, u) * float(cfg["lod_multiplier"])

    u_def = float(cfg["default_uncy_m"])
    return math.hypot(u_def, u_def) * float(cfg["lod_multiplier"])


def calculate_channel_dynamics(
    input_fc,
    param_mode="All Available NBM Periods (from layer)",
    param_combinations=None,
    *,
    dynamics_config=None,
):
    """Calculates multi-period channel dynamics, geomorphic processes, and dimensionless fluvial regimes."""
    try:
        cfg = resolve_dynamics_config(dynamics_config)
        sr = arcpy.Describe(input_fc).spatialReference
        if sr.type != "Projected":
            error_msg = (
                "CRITICAL ERROR: The input data must be in a Projected Coordinate System (PCS). "
                "Geographic systems are not supported for geomorphic analysis."
            )
            arcpy.AddError(error_msg)
            raise ValueError("Invalid Coordinate System")

        if _is_web_mercator_sr(sr):
            arcpy.AddWarning(
                "Input transects are in EPSG:3857 (Web Mercator); reproject inputs to local UTM "
                "for distortion-free metric classification."
            )

        arcpy.env.overwriteOutput = True
        existing_field_names = [f.name for f in arcpy.ListFields(input_fc)]
        available_pairs = parse_available_nbm_periods(existing_field_names)
        if not available_pairs:
            raise ValueError(
                "No matching Left and Right NBM fields found on input transects. "
                "Please run Tool 1 or Tool 2 first."
            )

        requested_pairs = []
        if param_combinations is not None:
            if isinstance(param_combinations, str):
                requested_pairs = _parse_period_combinations(None, param_combinations)
            else:
                requested_pairs = _parse_period_combinations(param_combinations)
        elif param_mode is not None and str(param_mode).strip():
            m_low = str(param_mode).lower()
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
                parsed_1 = _parse_period_combinations(param_mode)
                if parsed_1:
                    requested_pairs = parsed_1

        if not requested_pairs:
            requested_pairs = [(p[0], p[1]) for p in available_pairs]

        resolved_periods = []
        for s, e in requested_pairs:
            matched = None
            for av_s, av_e, period_lbl, lf, rf in available_pairs:
                if (s == av_s and e == av_e) or (s == period_lbl or f"{s}_{e}" == period_lbl):
                    matched = (av_s, av_e, period_lbl, lf, rf)
                    break
            if not matched:
                cand_l = f"NBM_{s}_{e}_L_m"
                cand_r = f"NBM_{s}_{e}_R_m"
                cand_l_f = next((f for f in existing_field_names if f.lower() == cand_l.lower()), None)
                cand_r_f = next((f for f in existing_field_names if f.lower() == cand_r.lower()), None)
                if cand_l_f and cand_r_f:
                    matched = (s, e, f"{s}_{e}", cand_l_f, cand_r_f)
            if matched and matched not in resolved_periods:
                resolved_periods.append(matched)

        if not resolved_periods:
            resolved_periods = list(available_pairs)

        morph_fields = {
            "hickin": next((f for f in existing_field_names if f.lower() == "hickin_rc_w"), None),
            "neck_ratio": next((f for f in existing_field_names if f.lower() == "neck_width_ratio"), None),
            "curv": next((f for f in existing_field_names if f.lower() == "curv_center_1_m"), None),
            "accel": next((f for f in existing_field_names if f.lower() == "accel_c_m_yr2"), None),
            "vel": next((f for f in existing_field_names if f.lower() == "vel_c_m_yr"), None),
        }
        has_morphometrics = any(morph_fields.values())

        width_col = next(
            (f for cand in ("normal_wetted_width_m", "normal_width_m", "w_curr_m", "mean_width_m") for f in existing_field_names if f.lower() == cand),
            None,
        )
        mean_u_col = next((f for f in existing_field_names if f.lower() in ("mean_uncy_m", "uncy_m", "dsas_uncy")), None)

        needed_fields = ["TransectID"]
        for _, _, lbl, lf, rf in resolved_periods:
            for fld in (lf, rf):
                if fld not in needed_fields:
                    needed_fields.append(fld)
            for lc in (f"LoD_{lbl}_L_m", f"LoD_{lbl}_R_m", f"LoD_{lbl}_m"):
                actual_lc = next((f for f in existing_field_names if f.lower() == lc.lower()), None)
                if actual_lc and actual_lc not in needed_fields:
                    needed_fields.append(actual_lc)
        for f_name in list(morph_fields.values()) + [width_col, mean_u_col]:
            if f_name and f_name not in needed_fields:
                needed_fields.append(f_name)

        raw_data = {row[0]: row for row in arcpy.da.SearchCursor(input_fc, needed_fields)}
        tids = sorted(raw_data.keys())

        if width_col:
            idx_w = needed_fields.index(width_col)
            w_vals_all = [
                float(row[idx_w])
                for row in raw_data.values()
                if row[idx_w] is not None and math.isfinite(float(row[idx_w])) and float(row[idx_w]) > 0
            ]
            reach_w_mean = float(np.mean(w_vals_all)) if w_vals_all else float(cfg["fallback_width_m"])
        else:
            reach_w_mean = float(cfg["fallback_width_m"])

        period_results = {}
        new_fields_dict = {}

        for s_tag, e_tag, lbl, lf, rf in resolved_periods:
            dt_years = _infer_period_dt_years(s_tag, e_tag)
            lod_m = _resolve_period_lod(lbl, existing_field_names, raw_data, needed_fields, cfg)
            idx_l = needed_fields.index(lf)
            idx_r = needed_fields.index(rf)

            period_results[lbl] = {}
            for tid in tids:
                row = raw_data[tid]
                raw_nl, raw_nr = row[idx_l], row[idx_r]
                if raw_nl is None or raw_nr is None or not (math.isfinite(float(raw_nl)) and math.isfinite(float(raw_nr))):
                    period_results[lbl][tid] = {
                        "Width_Change": None,
                        "Migration": None,
                        "Process": "Insufficient Data",
                        "Degree_W": "Insufficient Data",
                        "Degree_M": "Insufficient Data",
                        "Fluvial_Regime": "Insufficient Data",
                        "Stability_Hazard": "Insufficient Data",
                        "Planform_Mech": "Insufficient Data",
                    }
                    continue

                nl, nr = float(raw_nl), float(raw_nr)
                w_local = (
                    float(row[needed_fields.index(width_col)])
                    if (width_col and row[needed_fields.index(width_col)] is not None and math.isfinite(float(row[needed_fields.index(width_col)])) and float(row[needed_fields.index(width_col)]) > 0)
                    else reach_w_mean
                )
                stable_threshold = max(lod_m, float(cfg["stable_w_ratio"]) * w_local)

                hickin_val = float(row[needed_fields.index(morph_fields["hickin"])]) if morph_fields["hickin"] and row[needed_fields.index(morph_fields["hickin"])] is not None else None
                neck_ratio_val = float(row[needed_fields.index(morph_fields["neck_ratio"])]) if morph_fields["neck_ratio"] and row[needed_fields.index(morph_fields["neck_ratio"])] is not None else None
                curv_val = float(row[needed_fields.index(morph_fields["curv"])]) if morph_fields["curv"] and row[needed_fields.index(morph_fields["curv"])] is not None else None
                accel_val = float(row[needed_fields.index(morph_fields["accel"])]) if morph_fields["accel"] and row[needed_fields.index(morph_fields["accel"])] is not None else None
                vel_val = float(row[needed_fields.index(morph_fields["vel"])]) if morph_fields["vel"] and row[needed_fields.index(morph_fields["vel"])] is not None else None

                period_results[lbl][tid] = calculate_transect_dynamics(
                    nl, nr, stable_threshold,
                    w_ref=w_local, dt_years=dt_years,
                    hickin_rc_w=hickin_val, neck_w_ratio=neck_ratio_val,
                    curv=curv_val, accel_c=accel_val, vel_c=vel_val,
                    dynamics_config=cfg,
                )

            new_fields_dict[f"WidthChange_{lbl}_m"] = ("DOUBLE", 0)
            new_fields_dict[f"Migration_{lbl}_m"] = ("DOUBLE", 0)
            new_fields_dict[f"Process_{lbl}"] = ("TEXT", 100)
            new_fields_dict[f"WidthChange_Degree_{lbl}"] = ("TEXT", 50)
            new_fields_dict[f"Migration_Degree_{lbl}"] = ("TEXT", 50)
            if has_morphometrics:
                new_fields_dict[f"Fluvial_Regime_{lbl}"] = ("TEXT", 100)
                new_fields_dict[f"Stability_Hazard_{lbl}"] = ("TEXT", 50)
                new_fields_dict[f"Planform_Mech_{lbl}"] = ("TEXT", 50)

        for f_name, (f_type, f_len) in new_fields_dict.items():
            if f_name not in existing_field_names:
                if f_type == "TEXT":
                    arcpy.management.AddField(input_fc, f_name, f_type, field_length=f_len)
                else:
                    arcpy.management.AddField(input_fc, f_name, f_type)
                existing_field_names.append(f_name)

        update_cols = ["TransectID"]
        for _, _, lbl, _, _ in resolved_periods:
            update_cols.extend([
                f"WidthChange_{lbl}_m",
                f"Migration_{lbl}_m",
                f"Process_{lbl}",
                f"WidthChange_Degree_{lbl}",
                f"Migration_Degree_{lbl}",
            ])
            if has_morphometrics:
                update_cols.extend([
                    f"Fluvial_Regime_{lbl}",
                    f"Stability_Hazard_{lbl}",
                    f"Planform_Mech_{lbl}",
                ])

        with arcpy.da.UpdateCursor(input_fc, update_cols) as cur:
            for row in cur:
                tid = row[0]
                col_idx = 1
                for _, _, lbl, _, _ in resolved_periods:
                    dyn = period_results[lbl].get(tid)
                    if dyn:
                        row[col_idx] = dyn["Width_Change"]
                        row[col_idx + 1] = dyn["Migration"]
                        row[col_idx + 2] = dyn["Process"]
                        row[col_idx + 3] = dyn["Degree_W"]
                        row[col_idx + 4] = dyn["Degree_M"]
                        if has_morphometrics:
                            row[col_idx + 5] = dyn.get("Fluvial_Regime")
                            row[col_idx + 6] = dyn.get("Stability_Hazard")
                            row[col_idx + 7] = dyn.get("Planform_Mech")
                            col_idx += 8
                        else:
                            col_idx += 5
                cur.updateRow(row)

        arcpy.AddMessage(f"Successfully classified channel dynamics for {len(resolved_periods)} periods.")
    except Exception as e:
        arcpy.AddError(str(e))
        raise


def main():
    input_fc = arcpy.GetParameterAsText(0)
    param_mode = arcpy.GetParameterAsText(1)
    param_comb = arcpy.GetParameter(2)
    param_comb_text = arcpy.GetParameterAsText(2)
    calculate_channel_dynamics(
        input_fc=input_fc,
        param_mode=param_mode,
        param_combinations=param_comb if param_comb is not None else param_comb_text,
    )


if __name__ == "__main__":
    main()
