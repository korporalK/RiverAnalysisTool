# -*- coding: utf-8 -*-
"""
river_analysis.dynamics
=======================

Tool 4: Pure-Python (ZERO ArcPy) Fluvial Regime & Channel Dynamics Classifier
with 100% parity with `scripts/ChannelDynamicsCalculator.py`.
"""

from __future__ import annotations

import shlex
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from river_analysis.io import read_vector, write_vector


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


def get_degree(value: float, std_dev: float) -> str:
    if std_dev == 0:
        return "Stable"
    abs_val = abs(value)
    if abs_val < std_dev:
        return "Slight"
    if abs_val < 2.0 * std_dev:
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
) -> str:
    if neck_w_ratio is not None and neck_w_ratio > 0:
        if neck_w_ratio < 1.2 and (deg_m in ("Moderate", "High") or deg_w == "High"):
            return "Critical Meander Cut-off Threat (Imminent Avulsion)"
        if neck_w_ratio < 2.0 and deg_m in ("Moderate", "High"):
            return "High Meander Neck Constriction (Cut-off Risk)"
        if neck_w_ratio < 3.5 and width_change > 15.0 and deg_m in ("Moderate", "High"):
            return "Chute Cut-off Overspill Threat (Point Bar Channeling)"

    if accel_c is not None and accel_c > 2.0 and deg_m in ("Moderate", "High"):
        mig_dir = "Right" if migration >= 0 else "Left"
        return f"Accelerating Outer-Bank Attack ({mig_dir} Bank Hotspot)"

    if hickin_rc_w is not None and hickin_rc_w > 0:
        if 2.0 <= hickin_rc_w <= 3.2 and deg_m in ("Slight", "Moderate", "High"):
            mig_dir = "Right" if migration >= 0 else "Left"
            return f"Active Bend Migration (Hickin-Nanson Peak Erosion to {mig_dir})"
        if hickin_rc_w < 2.0 and (curv is not None and abs(curv) > 0.00015):
            return "Tight Bend Retardation (Flow Separation & Eddy Damping)"
        if hickin_rc_w > 3.2 and (curv is not None and abs(curv) > 0.0001):
            mig_dir = "Right" if migration >= 0 else "Left"
            if abs(migration) > 25.0:
                return f"Compound Multi-Harmonic Meander Sweep (Translational Migration to {mig_dir})"
            return f"Mild Curvature Bend Sweep (Translational Migration to {mig_dir})"

    if accel_c is not None and accel_c < -2.0 and deg_m in ("Moderate", "High"):
        return "Decelerating Bend Growth (Stabilizing Migration)"

    if state_l == "Eroding" and state_r == "Eroding" and width_change > 0:
        return f"{deg_w} Symmetrical Braided Widening (Floodplain Aggradation)"
    if state_l == "Accreting" and state_r == "Accreting" and width_change < 0:
        return f"{deg_w} Symmetrical Channel Incision / Entrenchment"

    if state_l == "Eroding" and state_r == "Stable" and abs(migration) > 20.0:
        return f"{deg_l} Pinned Valley Margin Confinement (Right Bank Resistant/Pinned)"
    if state_r == "Eroding" and state_l == "Stable" and abs(migration) > 20.0:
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
) -> str:
    hazard_score = 0
    hazard_score += {"High": 3, "Moderate": 2, "Slight": 1}.get(deg_m, 0)
    hazard_score += {"High": 3, "Moderate": 2, "Slight": 1}.get(deg_w, 0)

    if neck_w_ratio is not None and neck_w_ratio > 0:
        if neck_w_ratio < 1.2:
            hazard_score += 4
        elif neck_w_ratio < 2.0:
            hazard_score += 2
    if accel_c is not None:
        if accel_c > 5.0:
            hazard_score += 2
        elif accel_c > 1.0:
            hazard_score += 1
    if hickin_rc_w is not None and 2.0 <= hickin_rc_w <= 3.2:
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
) -> str:
    if neck_w_ratio is not None and 0 < neck_w_ratio < 1.5:
        return "Meander Neck Choking / Cut-off"
    if neck_w_ratio is not None and 1.5 <= neck_w_ratio < 3.5 and width_change > 15.0:
        return "Chute Cut-off Channeling"
    if hickin_rc_w is not None and 2.0 <= hickin_rc_w <= 3.2 and abs(migration) > 10.0:
        return "Rotational Bend Expansion"
    if (state_l == "Eroding" and state_r == "Stable" and abs(migration) > 20.0) or (
        state_r == "Eroding" and state_l == "Stable" and abs(migration) > 20.0
    ):
        return "Pinned Valley Margin Confinement"
    if abs(migration) > 20.0 and abs(width_change) < abs(migration):
        return "Translational Meander Sweep"
    if state_l == "Eroding" and state_r == "Eroding":
        return "Symmetrical Reach Aggradation"
    if state_l == "Accreting" and state_r == "Accreting":
        return "Uniform Channel Constriction"
    if abs(migration) < 10.0 and abs(width_change) < 10.0:
        return "Static Channel Equilibrium"
    return "Lateral Bank Shift"


def calculate_transect_dynamics(
    nbm_l: float,
    nbm_r: float,
    nbm_sd: float,
    width_sd: float,
    mig_sd: float,
    stable_threshold: float,
    *,
    hickin_rc_w: Optional[float] = None,
    neck_w_ratio: Optional[float] = None,
    curv: Optional[float] = None,
    accel_c: Optional[float] = None,
    vel_c: Optional[float] = None,
) -> Dict[str, Any]:
    state_l = get_bank_state(nbm_l, stable_threshold)
    deg_l = get_degree(nbm_l, nbm_sd)
    state_r = get_bank_state(nbm_r, stable_threshold)
    deg_r = get_degree(nbm_r, nbm_sd)

    width_change = -(nbm_l + nbm_r)
    migration = (nbm_l - nbm_r) / 2.0
    deg_w = get_degree(width_change, width_sd)
    deg_m = get_degree(migration, mig_sd)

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
            hickin_rc_w, neck_w_ratio, curv, accel_c, vel_c,
        ),
        "Stability_Hazard": classify_stability_hazard(deg_w, deg_m, neck_w_ratio, accel_c, hickin_rc_w),
        "Planform_Mech": classify_migration_mechanism(state_l, state_r, width_change, migration, hickin_rc_w, neck_w_ratio),
    }


def classify_channel_dynamics(
    transects: str,
    period_mode: str = "All Available NBM Periods (from layer)",
    period_combinations: Optional[Any] = None,
    *,
    out_transects: Optional[str] = None,
    transects_layer: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Tool 4: Pure-Python Fluvial Regime & Channel Dynamics Classifier.
    Reads NBM & optional morphometric attributes on `transects`, classifies
    bank states, width changes, lateral migration, fluvial regimes, stability
    hazards, and planform mechanisms, and writes results back to vector storage.
    """
    t_vl = read_vector(transects, layer=transects_layer)
    if not t_vl.is_projected:
        raise ValueError("Input transects must be in a Projected Coordinate System (PCS).")
    if not t_vl.records:
        raise ValueError("Input transects layer is empty.")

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

    resolved_periods: List[Tuple[str, str, str]] = []
    for s, e in requested_pairs:
        matched = None
        for av_s, av_e, lbl, lf, rf in available_pairs:
            if (s == av_s and e == av_e) or (s == lbl or f"{s}_{e}" == lbl):
                matched = (lbl, lf, rf)
                break
        if matched is None:
            cand_l = f"NBM_{s}_{e}_L_m"
            cand_r = f"NBM_{s}_{e}_R_m"
            lf = next((f for f in field_names if f.lower() == cand_l.lower()), None)
            rf = next((f for f in field_names if f.lower() == cand_r.lower()), None)
            if lf and rf:
                matched = (f"{s}_{e}", lf, rf)
        if matched and matched not in resolved_periods:
            resolved_periods.append(matched)

    if not resolved_periods:
        resolved_periods = [(p[2], p[3], p[4]) for p in available_pairs]

    morph_fields = {
        "hickin": next((f for f in field_names if f.lower() == "hickin_rc_w"), None),
        "neck_ratio": next((f for f in field_names if f.lower() == "neck_width_ratio"), None),
        "curv": next((f for f in field_names if f.lower() == "curv_center_1_m"), None),
        "accel": next((f for f in field_names if f.lower() == "accel_c_m_yr2"), None),
        "vel": next((f for f in field_names if f.lower() == "vel_c_m_yr"), None),
    }
    has_morphometrics = any(morph_fields.values())

    fields_added: List[str] = []
    for lbl, lf, rf in resolved_periods:
        nbm_vals: List[float] = []
        wc_list: List[float] = []
        mg_list: List[float] = []
        row_nbms: List[Tuple[float, float]] = []

        for rec in t_vl.records:
            nl = float(rec[lf]) if rec.get(lf) is not None else 0.0
            nr = float(rec[rf]) if rec.get(rf) is not None else 0.0
            row_nbms.append((nl, nr))
            if nl != 0.0:
                nbm_vals.append(nl)
            if nr != 0.0:
                nbm_vals.append(nr)
            wc = -(nl + nr)
            mg = (nl - nr) / 2.0
            if wc != 0.0:
                wc_list.append(wc)
            if mg != 0.0:
                mg_list.append(mg)

        nbm_sd = float(np.std(nbm_vals)) if nbm_vals else 0.0
        stable_threshold = 0.25 * nbm_sd
        width_sd = float(np.std(wc_list)) if wc_list else 0.0
        mig_sd = float(np.std(mg_list)) if mg_list else 0.0

        f_wc = f"WidthChange_{lbl}_m"
        f_mg = f"Migration_{lbl}_m"
        f_pr = f"Process_{lbl}"
        f_wd = f"WidthChange_Degree_{lbl}"
        f_md = f"Migration_Degree_{lbl}"
        fields_added.extend([f_wc, f_mg, f_pr, f_wd, f_md])
        if has_morphometrics:
            fields_added.extend([f"Fluvial_Regime_{lbl}", f"Stability_Hazard_{lbl}", f"Planform_Mech_{lbl}"])

        for rec, (nl, nr) in zip(t_vl.records, row_nbms):
            hickin_val = float(rec[morph_fields["hickin"]]) if morph_fields["hickin"] and rec.get(morph_fields["hickin"]) is not None else None
            neck_val = float(rec[morph_fields["neck_ratio"]]) if morph_fields["neck_ratio"] and rec.get(morph_fields["neck_ratio"]) is not None else None
            curv_val = float(rec[morph_fields["curv"]]) if morph_fields["curv"] and rec.get(morph_fields["curv"]) is not None else None
            accel_val = float(rec[morph_fields["accel"]]) if morph_fields["accel"] and rec.get(morph_fields["accel"]) is not None else None
            vel_val = float(rec[morph_fields["vel"]]) if morph_fields["vel"] and rec.get(morph_fields["vel"]) is not None else None

            dyn = calculate_transect_dynamics(
                nl, nr, nbm_sd, width_sd, mig_sd, stable_threshold,
                hickin_rc_w=hickin_val,
                neck_w_ratio=neck_val,
                curv=curv_val,
                accel_c=accel_val,
                vel_c=vel_val,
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

    return {
        "output_path": written,
        "periods": [lbl for lbl, _, _ in resolved_periods],
        "periods_classified": [lbl for lbl, _, _ in resolved_periods],
        "has_morphometrics": has_morphometrics,
        "fields_added": fields_added,
        "n_transects": len(t_vl),
    }
