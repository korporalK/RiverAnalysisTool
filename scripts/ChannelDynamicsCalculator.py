# ---------------------------------------------------------------------------
# ChannelDynamicsCalculator.py
#
# Description:
#   An ArcGIS Pro tool that calculates higher-level channel dynamics
#   (width change, lateral migration, and dominant geomorphic process)
#   for multiple period combinations of Net Bankline Movement (NBM) fields.
#
# Author: Raihan Ahmad Khan
# Contact: raihanahmadkhan@gmail.com
# Version: 2.0
# ---------------------------------------------------------------------------

import arcpy
import os
import shlex
import numpy as np

def parse_available_nbm_periods(field_names):
    """
    Scans field names and pairs up matching Left and Right NBM fields.
    Returns list of tuples: (start_str, end_str, period_label, l_field_name, r_field_name)
    """
    l_fields = {}
    r_fields = {}
    for f in field_names:
        fu = f.upper()
        if fu.startswith("NBM_") and fu.endswith("_L_M"):
            base = fu[4:-4]
            l_fields[base] = f
        elif fu.startswith("NBM_") and fu.endswith("_R_M"):
            base = fu[4:-4]
            r_fields[base] = f

    pairs = []
    for base, lf in l_fields.items():
        if base in r_fields:
            rf = r_fields[base]
            period_label = lf[4:-4]
            parts = period_label.split("_")
            if len(parts) == 2:
                start_str, end_str = parts[0], parts[1]
            else:
                start_str, end_str = period_label, period_label
            pairs.append((start_str, end_str, period_label, lf, rf))
    return pairs

def _parse_period_combinations(param_val, param_text=None):
    """Extracts (start, end) string pairs from a GPValueTable parameter."""
    pairs = []
    if isinstance(param_val, (list, tuple)):
        for row in param_val:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                s = str(row[0]).strip().strip("'\"")
                e = str(row[1]).strip().strip("'\"")
                if s and e:
                    pairs.append((s, e))
            elif isinstance(row, str) and ';' in row:
                parts = [p.strip().strip("'\"") for p in row.split(';') if p.strip()]
                if len(parts) >= 2:
                    pairs.append((parts[0], parts[1]))
            elif isinstance(row, str) and ' ' in row:
                parts = [p.strip().strip("'\"") for p in row.split() if p.strip()]
                if len(parts) >= 2:
                    pairs.append((parts[0], parts[1]))
    elif param_text:
        rows = [r.strip() for r in str(param_text).replace('\r', '').split('\n') if r.strip()]
        if len(rows) == 1 and ';' in rows[0]:
            rows = [r.strip() for r in rows[0].split(';') if r.strip()]
        for r in rows:
            parts = shlex.split(r) if ' ' in r else r.split()
            if len(parts) >= 2:
                pairs.append((parts[0], parts[1]))
    return pairs

# --- Tool Validation Class ---
class ToolValidator:
    """Class for validating the script tool's parameters and UI."""
    def __init__(self):
        self.params = arcpy.GetParameterInfo()

    def initializeParameters(self):
        """Refreshed whenever the tool is opened."""
        return

    def updateParameters(self):
        """Populate the period combination options based on available NBM fields."""
        p_transects = self.params[0]
        p_mode = self.params[1]
        p_periods = self.params[2]

        if not p_periods.columns or len(p_periods.columns) < 2:
            p_periods.columns = [
                ["GPString", "Start Date / Year"],
                ["GPString", "End Date / Year"]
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
                    
                    sorted_dates = sorted(list(unique_dates))
                    p_periods.filters[0].list = sorted_dates
                    p_periods.filters[1].list = sorted_dates

                    mode = str(p_mode.value) if p_mode.value else "All Available NBM Periods (from layer)"

                    if p_mode.altered or not p_periods.values or len(p_periods.values) == 0:
                        if mode == "All Available NBM Periods (from layer)":
                            p_periods.values = [[p[0], p[1]] for p in matched_pairs]
                        elif mode == "All Consecutive Periods (Step-by-Step)":
                            consec = []
                            for i in range(len(sorted_dates) - 1):
                                s, e = sorted_dates[i], sorted_dates[i+1]
                                if any(p[0] == s and p[1] == e for p in matched_pairs):
                                    consec.append([s, e])
                            p_periods.values = consec if consec else [[p[0], p[1]] for p in matched_pairs]
                        elif mode == "All Historical Periods to Most Recent":
                            to_recent = []
                            if len(sorted_dates) >= 2:
                                latest = sorted_dates[-1]
                                for s in sorted_dates[:-1]:
                                    if any(p[0] == s and p[1] == latest for p in matched_pairs):
                                        to_recent.append([s, latest])
                            p_periods.values = to_recent if to_recent else [[p[0], p[1]] for p in matched_pairs]
                        elif mode == "All Possible Pairwise Combinations":
                            p_periods.values = [[p[0], p[1]] for p in matched_pairs]
                        elif mode == "Custom Selection (Specify in Table Below)":
                            if not p_periods.values and matched_pairs:
                                p_periods.values = [[matched_pairs[0][0], matched_pairs[0][1]]]
            except Exception:
                pass
        else:
            p_periods.filters[0].list = []
            p_periods.filters[1].list = []
            p_periods.values = None
        return

    def updateMessages(self):
        """Provide validation messages to the user in the tool's UI."""
        p_transects = self.params[0]
        p_periods = self.params[2]

        if p_transects.value:
            try:
                fields = [f.name for f in arcpy.ListFields(p_transects.valueAsText)]
                matched_pairs = parse_available_nbm_periods(fields)
                if not matched_pairs:
                    p_transects.setWarningMessage(
                        "Input transects layer does not contain matching Left and Right NBM fields (e.g., NBM_<period>_L_m and NBM_<period>_R_m). "
                        "Run 'River Bank Change Analysis' or 'Custom Period Change Calculator' first."
                    )
                else:
                    p_transects.clearMessage()
            except Exception:
                pass

        if p_periods.value:
            pairs = _parse_period_combinations(p_periods.value, p_periods.valueAsText)
            for i, (s, e) in enumerate(pairs):
                if s == e:
                    p_periods.setErrorMessage(f"Row {i+1}: Start Date and End Date cannot be identical ({s}).")
                    break
        return

# --- Main Geoprocessing Functions ---

def get_degree(value, std_dev):
    """Classifies a value into a degree (Slight, Moderate, High) based on standard deviation."""
    if std_dev == 0: return "Stable"
    abs_val = abs(value)
    if abs_val < (1 * std_dev):
        return "Slight"
    elif abs_val < (2 * std_dev):
        return "Moderate"
    else:
        return "High"

def get_bank_state(nbm_val, stable_threshold):
    """Determines if a bank is Stable, Accreting, or Eroding."""
    if abs(nbm_val) < stable_threshold: 
        return "Stable"
    elif nbm_val > 0: 
        return "Accreting"
    else: 
        return "Eroding"

def classify_process(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m):
    """Determines the dominant geomorphic process string based on bank states and change magnitudes."""
    if state_l == "Stable" and state_r == "Stable":
        return "Stable Channel"
    elif state_l == "Stable" and state_r == "Eroding":
        return f"{deg_r} Asymmetrical Widening (Right Bank Erosion)"
    elif state_l == "Stable" and state_r == "Accreting":
        return f"{deg_r} Asymmetrical Narrowing (Right Bank Accretion)"
    elif state_l == "Eroding" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Widening (Left Bank Erosion)"
    elif state_l == "Accreting" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Narrowing (Left Bank Accretion)"
    else:
        width_str = "Widening" if width_change >= 0 else "Narrowing"
        mig_dir = "Right" if migration >= 0 else "Left"
        return f"{deg_w} Channel {width_str} with {deg_m} Lateral Migration to the {mig_dir}"

def classify_fluvial_regime(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m,
                            hickin_rc_w=None, neck_w_ratio=None, curv=None, accel_c=None, vel_c=None):
    """
    Classifies the detailed fluvial and geomorphic regime based on bank movements,
    width adjustments, and (optionally) planform morphometrics (Hickin-Nanson curvature,
    meander neck cut-off ratio, lateral acceleration).
    """
    # 1. Critical Meander Cut-off / Avulsion Vulnerability
    if neck_w_ratio is not None and neck_w_ratio > 0:
        if neck_w_ratio < 1.2 and (deg_m in ("Moderate", "High") or deg_w == "High"):
            return "Critical Meander Cut-off Threat (Imminent Avulsion)"
        elif neck_w_ratio < 2.0 and deg_m in ("Moderate", "High"):
            return "High Meander Neck Constriction (Cut-off Risk)"
        elif neck_w_ratio < 3.5 and width_change > 15.0 and deg_m in ("Moderate", "High"):
            return "Chute Cut-off Overspill Threat (Point Bar Channeling)"

    # 2. Accelerating Erosion Hotspot (Bank Attack Apex)
    if accel_c is not None and accel_c > 2.0 and deg_m in ("Moderate", "High"):
        mig_dir = "Right" if migration >= 0 else "Left"
        return f"Accelerating Outer-Bank Attack ({mig_dir} Bank Hotspot)"

    # 3. Curvature & Hickin-Nanson Fluvial Regimes
    if hickin_rc_w is not None and hickin_rc_w > 0:
        if 2.0 <= hickin_rc_w <= 3.2 and deg_m in ("Slight", "Moderate", "High"):
            mig_dir = "Right" if migration >= 0 else "Left"
            return f"Active Bend Migration (Hickin-Nanson Peak Erosion to {mig_dir})"
        elif hickin_rc_w < 2.0 and (curv is not None and abs(curv) > 0.00015):
            return "Tight Bend Retardation (Flow Separation & Eddy Damping)"
        elif hickin_rc_w > 3.2 and (curv is not None and abs(curv) > 0.0001):
            mig_dir = "Right" if migration >= 0 else "Left"
            if abs(migration) > 25.0:
                return f"Compound Multi-Harmonic Meander Sweep (Translational Migration to {mig_dir})"
            return f"Mild Curvature Bend Sweep (Translational Migration to {mig_dir})"

    # 4. Decelerating / Stabilizing Bend
    if accel_c is not None and accel_c < -2.0 and (deg_m in ("Moderate", "High")):
        return "Decelerating Bend Growth (Stabilizing Migration)"

    # 5. Symmetrical Floodplain Aggradation / Braided Widening vs Incision
    if state_l == "Eroding" and state_r == "Eroding" and width_change > 0:
        return f"{deg_w} Symmetrical Braided Widening (Floodplain Aggradation)"
    elif state_l == "Accreting" and state_r == "Accreting" and width_change < 0:
        return f"{deg_w} Symmetrical Channel Incision / Entrenchment"

    # 6. Asymmetrical Single-Bank Attack & Pinned Valley Margin Confinement
    if state_l == "Eroding" and state_r == "Stable" and abs(migration) > 20.0:
        return f"{deg_l} Pinned Valley Margin Confinement (Right Bank Resistant/Pinned)"
    elif state_r == "Eroding" and state_l == "Stable" and abs(migration) > 20.0:
        return f"{deg_r} Pinned Valley Margin Confinement (Left Bank Resistant/Pinned)"
    elif state_l == "Eroding" and state_r != "Eroding":
        opp_state = "with Point Bar Accretion" if state_r == "Accreting" else "with Stable Right Bank"
        return f"{deg_l} Asymmetrical Left Bank Attack ({opp_state})"
    elif state_r == "Eroding" and state_l != "Eroding":
        opp_state = "with Point Bar Accretion" if state_l == "Accreting" else "with Stable Left Bank"
        return f"{deg_r} Asymmetrical Right Bank Attack ({opp_state})"

    # 7. Asymmetrical Narrowing
    if state_l == "Accreting" and state_r == "Stable":
        return f"{deg_l} Asymmetrical Narrowing (Left Bank Encroachment)"
    elif state_r == "Accreting" and state_l == "Stable":
        return f"{deg_r} Asymmetrical Narrowing (Right Bank Encroachment)"

    # 8. Equilibrium / Stable Channel
    if state_l == "Stable" and state_r == "Stable":
        return "Quasi-Equilibrium / Stable Reach"

    # Fallback to standard compound classification
    width_str = "Widening" if width_change >= 0 else "Narrowing"
    mig_dir = "Right" if migration >= 0 else "Left"
    return f"{deg_w} Channel {width_str} with {deg_m} Lateral Migration to the {mig_dir}"

def classify_stability_hazard(deg_w, deg_m, neck_w_ratio=None, accel_c=None, hickin_rc_w=None):
    """
    Computes an integrated bank stability and erosion hazard rating
    (Critical Hazard, High Hazard, Moderate Hazard, Low Hazard, Stable).
    """
    hazard_score = 0
    if deg_m == "High": hazard_score += 3
    elif deg_m == "Moderate": hazard_score += 2
    elif deg_m == "Slight": hazard_score += 1
    
    if deg_w == "High": hazard_score += 3
    elif deg_w == "Moderate": hazard_score += 2
    elif deg_w == "Slight": hazard_score += 1
    
    if neck_w_ratio is not None and neck_w_ratio > 0:
        if neck_w_ratio < 1.2: hazard_score += 4
        elif neck_w_ratio < 2.0: hazard_score += 2
        
    if accel_c is not None:
        if accel_c > 5.0: hazard_score += 2
        elif accel_c > 1.0: hazard_score += 1
        
    if hickin_rc_w is not None and 2.0 <= hickin_rc_w <= 3.2:
        hazard_score += 1

    if hazard_score >= 6:
        return "Critical Hazard"
    elif hazard_score >= 4:
        return "High Hazard"
    elif hazard_score >= 2:
        return "Moderate Hazard"
    elif hazard_score == 1:
        return "Low Hazard"
    else:
        return "Stable"

def classify_migration_mechanism(state_l, state_r, width_change, migration, hickin_rc_w=None, neck_w_ratio=None):
    """
    Determines the dominant geometric mechanism of channel planform evolution:
    Rotational Expansion, Translational Sweep, Neck Constriction, Symmetrical Expansion, Constriction, or Passive Drift.
    """
    if neck_w_ratio is not None and 0 < neck_w_ratio < 1.5:
        return "Meander Neck Choking / Cut-off"
    if neck_w_ratio is not None and 1.5 <= neck_w_ratio < 3.5 and width_change > 15.0:
        return "Chute Cut-off Channeling"
    if hickin_rc_w is not None and 2.0 <= hickin_rc_w <= 3.2 and abs(migration) > 10.0:
        return "Rotational Bend Expansion"
    if (state_l == "Eroding" and state_r == "Stable" and abs(migration) > 20.0) or \
       (state_r == "Eroding" and state_l == "Stable" and abs(migration) > 20.0):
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

def calculate_transect_dynamics(nbm_l, nbm_r, nbm_sd, width_sd, mig_sd, stable_threshold,
                                hickin_rc_w=None, neck_w_ratio=None, curv=None, accel_c=None, vel_c=None, neck_dist=None):
    """Calculates all dynamics and geomorphic regime classifications for a single transect."""
    state_l = get_bank_state(nbm_l, stable_threshold)
    deg_l = get_degree(nbm_l, nbm_sd)
    
    state_r = get_bank_state(nbm_r, stable_threshold)
    deg_r = get_degree(nbm_r, nbm_sd)
    
    width_change = -(nbm_l + nbm_r)
    migration = (nbm_l - nbm_r) / 2
    
    deg_w = get_degree(width_change, width_sd)
    deg_m = get_degree(migration, mig_sd)
    
    process = classify_process(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m)
    fluvial_regime = classify_fluvial_regime(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m,
                                            hickin_rc_w, neck_w_ratio, curv, accel_c, vel_c)
    stability_hazard = classify_stability_hazard(deg_w, deg_m, neck_w_ratio, accel_c, hickin_rc_w)
    mechanism = classify_migration_mechanism(state_l, state_r, width_change, migration, hickin_rc_w, neck_w_ratio)
    
    return {
        "State_L": state_l, "Degree_L": deg_l,
        "State_R": state_r, "Degree_R": deg_r,
        "Width_Change": width_change, "Migration": migration,
        "Degree_W": deg_w, "Degree_M": deg_m,
        "Process": process,
        "Fluvial_Regime": fluvial_regime,
        "Stability_Hazard": stability_hazard,
        "Planform_Mech": mechanism
    }

def calculate_channel_dynamics(input_fc, param_mode="All Available NBM Periods (from layer)", param_combinations=None):
    """Calculates multi-period channel dynamics, geomorphic processes, and advanced fluvial regimes."""
    try:
        # --- Mandatory Projected Coordinate System Check ---
        sr = arcpy.Describe(input_fc).spatialReference
        if sr.type != "Projected":
            error_msg = (
                "CRITICAL ERROR: The input data must be in a Projected Coordinate System (PCS). "
                "Geographic systems are not supported for geomorphic analysis. \n\n"
                "SOLUTION: Please project your data to an appropriate local UTM zone."
            )
            arcpy.AddError(error_msg)
            raise ValueError("Invalid Coordinate System")

        arcpy.env.overwriteOutput = True
        
        arcpy.AddMessage("Step 1/4: Inspecting input transect fields and period combinations...")
        
        existing_field_objs = arcpy.ListFields(input_fc)
        existing_field_names = [f.name for f in existing_field_objs]
        available_pairs = parse_available_nbm_periods(existing_field_names)

        if not available_pairs:
            raise ValueError(
                "No matching Left and Right NBM fields found on input transects. "
                "Please run Tool 1 (River Bank Change Analysis) or Tool 2 (Custom Period Change Calculator) first."
            )

        # Parse requested period combinations
        requested_pairs = []
        if param_combinations is not None:
            if isinstance(param_combinations, str):
                requested_pairs = _parse_period_combinations(None, param_combinations)
            else:
                requested_pairs = _parse_period_combinations(param_combinations)
        elif param_mode is not None and str(param_mode).strip():
            parsed_1 = _parse_period_combinations(param_mode)
            if parsed_1:
                requested_pairs = parsed_1

        if not requested_pairs:
            requested_pairs = [(p[0], p[1]) for p in available_pairs]

        # Resolve requested pairs to actual NBM field pairs
        resolved_periods = []
        for s, e in requested_pairs:
            matched = None
            for av_s, av_e, period_lbl, lf, rf in available_pairs:
                if (s == av_s and e == av_e) or (s == period_lbl or f"{s}_{e}" == period_lbl):
                    matched = (period_lbl, lf, rf)
                    break
            if not matched:
                cand_l = f"NBM_{s}_{e}_L_m"
                cand_r = f"NBM_{s}_{e}_R_m"
                cand_l_f = next((f for f in existing_field_names if f.lower() == cand_l.lower()), None)
                cand_r_f = next((f for f in existing_field_names if f.lower() == cand_r.lower()), None)
                if cand_l_f and cand_r_f:
                    matched = (f"{s}_{e}", cand_l_f, cand_r_f)
            
            if matched and matched not in resolved_periods:
                resolved_periods.append(matched)

        if not resolved_periods and available_pairs:
            resolved_periods = [(p[2], p[3], p[4]) for p in available_pairs]

        if not resolved_periods:
            raise ValueError(f"Could not resolve any valid NBM field pairs from requested combinations: {requested_pairs}")

        arcpy.AddMessage(f"  - Resolved {len(resolved_periods)} period combinations to calculate:")
        for lbl, lf, rf in resolved_periods:
            arcpy.AddMessage(f"    * Period '{lbl}': Left='{lf}', Right='{rf}'")

        # Step 2: Read NBM data and optional morphometrics in batch
        arcpy.AddMessage("Step 2/4: Reading Net Bankline Movement (NBM) data and morphometrics...")
        
        morph_fields = {
            "hickin": next((f for f in existing_field_names if f.lower() == "hickin_rc_w"), None),
            "neck_ratio": next((f for f in existing_field_names if f.lower() == "neck_width_ratio"), None),
            "curv": next((f for f in existing_field_names if f.lower() == "curv_center_1_m"), None),
            "accel": next((f for f in existing_field_names if f.lower() == "accel_c_m_yr2"), None),
            "vel": next((f for f in existing_field_names if f.lower() == "vel_c_m_yr"), None),
            "neck_dist": next((f for f in existing_field_names if f.lower() == "neck_dist_m"), None),
        }
        has_morphometrics = any(morph_fields.values())
        if has_morphometrics:
            arcpy.AddMessage("  + Detected bankline morphometrics on layer. Advanced Fluvial Regime & Stability Hazard Classifications ACTIVE.")
        else:
            arcpy.AddMessage("  - Morphometrics not detected on layer. Running in Standard Net Movement & Width Change mode.")

        needed_fields = ["TransectID"]
        for _, lf, rf in resolved_periods:
            if lf not in needed_fields: needed_fields.append(lf)
            if rf not in needed_fields: needed_fields.append(rf)

        for k, f_name in morph_fields.items():
            if f_name and f_name not in needed_fields:
                needed_fields.append(f_name)

        raw_data = {row[0]: row for row in arcpy.da.SearchCursor(input_fc, needed_fields)}
        tids = sorted(list(raw_data.keys()))

        # Step 3: Compute channel dynamics for each period
        arcpy.AddMessage("Step 3/4: Calculating statistical thresholds and geomorphic classifications...")
        
        period_results = {}
        new_fields_dict = {}

        for lbl, lf, rf in resolved_periods:
            idx_l = needed_fields.index(lf)
            idx_r = needed_fields.index(rf)
            
            nbm_vals = []
            transect_temp = {}
            for tid in tids:
                row = raw_data[tid]
                nl = float(row[idx_l]) if row[idx_l] is not None else 0.0
                nr = float(row[idx_r]) if row[idx_r] is not None else 0.0
                transect_temp[tid] = {"NBM_L": nl, "NBM_R": nr}
                if nl != 0: nbm_vals.append(nl)
                if nr != 0: nbm_vals.append(nr)

            nbm_sd = np.std(nbm_vals) if nbm_vals else 0.0
            stable_threshold = 0.25 * nbm_sd

            wc_list, mg_list = [], []
            for tid in tids:
                data = transect_temp[tid]
                wc = -(data["NBM_L"] + data["NBM_R"])
                mg = (data["NBM_L"] - data["NBM_R"]) / 2.0
                data["Width_Change"] = wc
                data["Migration"] = mg
                if wc != 0: wc_list.append(wc)
                if mg != 0: mg_list.append(mg)

            width_sd = np.std(wc_list) if wc_list else 0.0
            mig_sd = np.std(mg_list) if mg_list else 0.0

            period_results[lbl] = {}
            for tid in tids:
                data = transect_temp[tid]
                row = raw_data[tid]
                
                # Fetch morphometrics if available
                hickin_val = float(row[needed_fields.index(morph_fields["hickin"])]) if morph_fields["hickin"] and row[needed_fields.index(morph_fields["hickin"])] is not None else None
                neck_ratio_val = float(row[needed_fields.index(morph_fields["neck_ratio"])]) if morph_fields["neck_ratio"] and row[needed_fields.index(morph_fields["neck_ratio"])] is not None else None
                curv_val = float(row[needed_fields.index(morph_fields["curv"])]) if morph_fields["curv"] and row[needed_fields.index(morph_fields["curv"])] is not None else None
                accel_val = float(row[needed_fields.index(morph_fields["accel"])]) if morph_fields["accel"] and row[needed_fields.index(morph_fields["accel"])] is not None else None
                vel_val = float(row[needed_fields.index(morph_fields["vel"])]) if morph_fields["vel"] and row[needed_fields.index(morph_fields["vel"])] is not None else None
                neck_dist_val = float(row[needed_fields.index(morph_fields["neck_dist"])]) if morph_fields["neck_dist"] and row[needed_fields.index(morph_fields["neck_dist"])] is not None else None

                dyn = calculate_transect_dynamics(
                    data["NBM_L"], data["NBM_R"],
                    nbm_sd, width_sd, mig_sd,
                    stable_threshold,
                    hickin_rc_w=hickin_val,
                    neck_w_ratio=neck_ratio_val,
                    curv=curv_val,
                    accel_c=accel_val,
                    vel_c=vel_val,
                    neck_dist=neck_dist_val
                )
                period_results[lbl][tid] = dyn

            f_wc = f"WidthChange_{lbl}_m"
            f_mg = f"Migration_{lbl}_m"
            f_pr = f"Process_{lbl}"
            f_wd = f"WidthChange_Degree_{lbl}"
            f_md = f"Migration_Degree_{lbl}"
            
            new_fields_dict[f_wc] = ("DOUBLE", 0)
            new_fields_dict[f_mg] = ("DOUBLE", 0)
            new_fields_dict[f_pr] = ("TEXT", 100)
            new_fields_dict[f_wd] = ("TEXT", 50)
            new_fields_dict[f_md] = ("TEXT", 50)

            if has_morphometrics:
                new_fields_dict[f"Fluvial_Regime_{lbl}"] = ("TEXT", 100)
                new_fields_dict[f"Stability_Hazard_{lbl}"] = ("TEXT", 50)
                new_fields_dict[f"Planform_Mech_{lbl}"] = ("TEXT", 50)

        # Step 4: Batch write to output layer
        arcpy.AddMessage("Step 4/4: Writing dynamic classification fields to output layer...")
        
        for f_name, (f_type, f_len) in new_fields_dict.items():
            if f_name not in existing_field_names:
                if f_type == "TEXT":
                    arcpy.management.AddField(input_fc, f_name, f_type, field_length=f_len)
                else:
                    arcpy.management.AddField(input_fc, f_name, f_type)
                existing_field_names.append(f_name)

        update_cols = ["TransectID"]
        for lbl, _, _ in resolved_periods:
            update_cols.extend([
                f"WidthChange_{lbl}_m",
                f"Migration_{lbl}_m",
                f"Process_{lbl}",
                f"WidthChange_Degree_{lbl}",
                f"Migration_Degree_{lbl}"
            ])
            if has_morphometrics:
                update_cols.extend([
                    f"Fluvial_Regime_{lbl}",
                    f"Stability_Hazard_{lbl}",
                    f"Planform_Mech_{lbl}"
                ])

        with arcpy.da.UpdateCursor(input_fc, update_cols) as cur:
            for row in cur:
                tid = row[0]
                col_idx = 1
                for lbl, _, _ in resolved_periods:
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

        arcpy.AddMessage(f"Successfully calculated and classified channel dynamics for {len(resolved_periods)} periods.")
        arcpy.AddMessage("Channel Dynamics Analysis complete!")

    except Exception as e:
        arcpy.AddError(str(e))
        raise

def main():
    """Main CLI / Script Tool entrypoint."""
    input_fc = arcpy.GetParameterAsText(0)
    param_mode = arcpy.GetParameterAsText(1)
    param_comb = arcpy.GetParameter(2)
    param_comb_text = arcpy.GetParameterAsText(2)
    calculate_channel_dynamics(
        input_fc=input_fc,
        param_mode=param_mode,
        param_combinations=param_comb if param_comb is not None else param_comb_text
    )

if __name__ == '__main__':
    main()


