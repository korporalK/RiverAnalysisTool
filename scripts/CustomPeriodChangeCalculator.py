# ---------------------------------------------------------------------------
# CustomPeriodChangeCalculator.py
#
# Description:
#   An ArcGIS Pro tool that calculates Net Bankline Movement (NBM) and
#   End Point Rate (EPR) for multiple user-selected period combinations
#   using the intersections, transects, and baseline from the River Bank
#   Change Analysis tool.
#   Results are written directly into the input transects feature class.
#
# Author: Raihan Ahmad Khan
# Contact: raihanahmadkhan@gmail.com
# Version: 2.0
# ---------------------------------------------------------------------------

import arcpy
import datetime
import shlex

# --- The Validator Class for ArcGIS Pro ---
class ToolValidator:
    def __init__(self):
        self.params = arcpy.GetParameterInfo()

    def initializeParameters(self):
        # 5: period_combinations (GPValueTable)
        if len(self.params) > 5:
            p_periods = self.params[5]
            p_periods.columns = [
                ["GPString", "Start Date / Year"],
                ["GPString", "End Date / Year"]
            ]
            if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
                p_periods.filters[0].type = "ValueList"
                p_periods.filters[1].type = "ValueList"
        return

    def updateParameters(self):
        if len(self.params) < 6:
            return

        p_transects = self.params[0]
        p_intersects = self.params[1]
        p_baseline = self.params[2]
        p_date = self.params[3]
        p_mode = self.params[4]
        p_periods = self.params[5]

        # Ensure column definitions are set
        if not p_periods.columns or len(p_periods.columns) < 2:
            p_periods.columns = [
                ["GPString", "Start Date / Year"],
                ["GPString", "End Date / Year"]
            ]
        if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
            p_periods.filters[0].type = "ValueList"
            p_periods.filters[1].type = "ValueList"

        pts_fc = p_intersects.valueAsText if p_intersects.value else None
        if pts_fc and arcpy.Exists(pts_fc):
            try:
                fields = [f.name for f in arcpy.ListFields(pts_fc) if f.type not in ('Geometry', 'OID', 'Blob', 'Raster')]
                if fields:
                    p_date.filter.list = sorted(fields)
                    if not p_date.value or str(p_date.value) not in fields:
                        for cand in ["DSAS_date", "Date", "Year", "survey_date", "DATE"]:
                            if cand in fields:
                                p_date.value = cand
                                break

                d_field = str(p_date.value) if p_date.value else None
                if d_field and d_field in fields:
                    unique_dates = set()
                    with arcpy.da.SearchCursor(pts_fc, [d_field]) as cur:
                        for (row_val,) in cur:
                            d_obj = _to_date_only(row_val)
                            if d_obj:
                                unique_dates.add(d_obj)

                    if unique_dates:
                        sorted_d_objs = sorted(list(unique_dates))
                        date_strs = [_format_date(d) for d in sorted_d_objs]
                        p_periods.filters[0].list = date_strs
                        p_periods.filters[1].list = date_strs

                        mode = str(p_mode.value) if p_mode.value else "Custom Selection (Specify in Table Below)"

                        if p_mode.altered or not p_periods.values or len(p_periods.values) == 0:
                            if mode == "All Consecutive Periods (Step-by-Step)":
                                if len(date_strs) >= 2:
                                    p_periods.values = [[date_strs[i], date_strs[i+1]] for i in range(len(date_strs)-1)]
                            elif mode == "All Historical Periods to Most Recent":
                                if len(date_strs) >= 2:
                                    p_periods.values = [[date_strs[i], date_strs[-1]] for i in range(len(date_strs)-1)]
                            elif mode == "All Possible Pairwise Combinations":
                                if len(date_strs) >= 2:
                                    p_periods.values = [[date_strs[i], date_strs[j]] for i in range(len(date_strs)) for j in range(i+1, len(date_strs))]
                            elif mode == "Custom Selection (Specify in Table Below)":
                                if not p_periods.values or len(p_periods.values) == 0:
                                    if len(date_strs) >= 2:
                                        p_periods.values = [[date_strs[0], date_strs[-1]]]
            except Exception:
                pass
        else:
            p_date.filter.list = []
            p_date.value = None
            if hasattr(p_periods, "filters") and len(p_periods.filters) >= 2:
                p_periods.filters[0].list = []
                p_periods.filters[1].list = []
            p_periods.values = []
        return

    def updateMessages(self):
        if len(self.params) < 6:
            return
        p_mode = self.params[4]
        p_periods = self.params[5]

        pairs = _parse_period_combinations(p_periods.value, p_periods.valueAsText)
        if not pairs:
            p_periods.setErrorMessage("At least one period combination (Start Date and End Date) must be specified.")
            return

        for idx, (s_date, e_date) in enumerate(pairs):
            if s_date == e_date:
                p_periods.setErrorMessage(f"Row {idx+1}: Start Date and End Date cannot be identical ({_format_date(s_date)}).")
                return
            elif s_date > e_date:
                p_periods.setErrorMessage(f"Row {idx+1}: End Date ({_format_date(e_date)}) must be later than Start Date ({_format_date(s_date)}).")
                return

        p_periods.clearMessage()
        return


# --- Utility Helpers ---

def _to_date_only(val):
    """Converts a string, date, or datetime to datetime.date object."""
    if val is None:
        return None
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.date() if isinstance(val, datetime.datetime) else val
    date_string = str(val).split(" ")[0].strip().strip("'\"")
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%m/%d/%Y", "%d/%m/%Y", "%Y"):
        try:
            return datetime.datetime.strptime(date_string, fmt).date()
        except ValueError:
            pass
    try:
        if len(date_string) == 4 and date_string.isdigit():
            return datetime.date(int(date_string), 1, 1)
    except Exception:
        pass
    return None

def _format_date(d):
    """Formats a datetime.date object into a clean string for dropdowns/tables."""
    if d is None:
        return ""
    if d.month == 1 and d.day == 1:
        return str(d.year)
    return d.strftime("%Y-%m-%d")

def _parse_period_combinations(param_val, param_text=None):
    """
    Parses period pairs from GPValueTable list/object or semicolon-delimited text.
    Returns list of (start_date_obj, end_date_obj) tuples.
    """
    pairs = []
    if isinstance(param_val, (list, tuple)):
        for row in param_val:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                s_obj = _to_date_only(row[0])
                e_obj = _to_date_only(row[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
    elif hasattr(param_val, "rowCount"):
        for i in range(param_val.rowCount):
            row_items = param_val.getRow(i)
            if isinstance(row_items, (list, tuple)) and len(row_items) >= 2:
                s_obj = _to_date_only(row_items[0])
                e_obj = _to_date_only(row_items[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
            elif isinstance(row_items, str):
                parts = row_items.split()
                if len(parts) >= 2:
                    s_obj = _to_date_only(parts[0])
                    e_obj = _to_date_only(parts[1])
                    if s_obj and e_obj:
                        pairs.append((s_obj, e_obj))
    elif param_text:
        raw_rows = str(param_text).split(";")
        for r in raw_rows:
            r = r.strip()
            if not r:
                continue
            try:
                tokens = shlex.split(r)
            except Exception:
                tokens = r.split()
            if len(tokens) >= 2:
                s_obj = _to_date_only(tokens[0])
                e_obj = _to_date_only(tokens[1])
                if s_obj and e_obj:
                    pairs.append((s_obj, e_obj))
    return pairs

def _bank_code(val):
    if val is None:
        return None
    s = str(val).strip().upper()
    if s in ("L", "LEFT", "LEFT BANK"): return "L"
    if s in ("R", "RIGHT", "RIGHT BANK"): return "R"
    return None

def _get_bank_field_name(fc):
    candidates = ["Bank_Side", "Bank Side", "Bank", "Side", "BANK", "BANK_SIDE"]
    fc_fields = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in fc_fields: return c
    for f in fc_fields:
        if "bank" in f.lower() or "side" in f.lower(): return f
    raise ValueError("Could not find a bank side field (e.g. Bank_Side) in intersection points.")

def _get_transect_id_field_name(fc):
    candidates = ["TransectID", "Transect_ID", "TransectId", "TRANSECTID"]
    fc_fields = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in fc_fields: return c
    for f in fc_fields:
        if "transect" in f.lower(): return f
    raise ValueError("Could not find a TransectID field in input feature class.")


# --- Core Multi-Period Calculation Engine ---

def run_custom_period_calculation(transects_fc, intersects_fc, baseline_fc, date_field, period_combinations):
    """
    Calculates NBM and EPR for all specified period combinations in a single
    vectorized pass and writes the fields to transects_fc.
    """
    raw_pairs = _parse_period_combinations(period_combinations) if not (
        isinstance(period_combinations, list) and period_combinations and isinstance(period_combinations[0][0], datetime.date)
    ) else period_combinations

    unique_pairs = []
    seen = set()
    for s_d, e_d in raw_pairs:
        if s_d < e_d and (s_d, e_d) not in seen:
            seen.add((s_d, e_d))
            unique_pairs.append((s_d, e_d))

    if not unique_pairs:
        raise ValueError("No valid period combinations with Start Date < End Date were found.")

    all_needed_dates = {s_d for s_d, e_d in unique_pairs} | {e_d for s_d, e_d in unique_pairs}
    arcpy.AddMessage(f"Calculating {len(unique_pairs)} period combination(s) across {len(all_needed_dates)} survey date(s)...")

    # Spatial reference check
    sr = arcpy.Describe(transects_fc).spatialReference
    if sr.type != "Projected":
        error_msg = (
            "CRITICAL ERROR: The input transects must be in a Projected Coordinate System (PCS) "
            "to calculate accurate linear distances. Your data is currently in "
            "a Geographic Coordinate System.\n"
            "SOLUTION: Please project your data to an appropriate PCS (e.g., UTM) before running this tool."
        )
        arcpy.AddError(error_msg)
        raise ValueError("Invalid Coordinate System: Projected Coordinate System required.")

    bank_field = _get_bank_field_name(intersects_fc)
    tid_field = _get_transect_id_field_name(intersects_fc)
    t_tid_field = _get_transect_id_field_name(transects_fc)

    # Dissolve or retrieve baseline geometry
    baseline_geom = [row[0] for row in arcpy.da.SearchCursor(baseline_fc, ["SHAPE@"])][0]

    # Step 1: Single-pass distance extraction for all needed dates
    arcpy.AddMessage("Extracting baseline distances for all surveyed bankline intersections...")
    data_by_transect = {}
    with arcpy.da.SearchCursor(intersects_fc, [tid_field, date_field, bank_field, "SHAPE@"]) as cur:
        for tid, dt_val, b_val, geom in cur:
            if tid is None or geom is None:
                continue
            d_obj = _to_date_only(dt_val)
            b_code = _bank_code(b_val)
            if not d_obj or not b_code:
                continue
            if d_obj not in all_needed_dates:
                continue

            dist = geom.distanceTo(baseline_geom)
            if tid not in data_by_transect:
                data_by_transect[tid] = {}

            key = (d_obj, b_code)
            if key not in data_by_transect[tid] or dist < data_by_transect[tid][key]:
                data_by_transect[tid][key] = dist

    # Step 2: Determine tag names (use YYYY if years unique across involved dates, else YYYYMMDD)
    years = [d.year for d in all_needed_dates]
    years_are_unique = (len(years) == len(set(years)))

    def _tag(d):
        if (d.month == 1 and d.day == 1) or years_are_unique:
            return str(d.year)
        return d.strftime("%Y%m%d")

    # Step 3: Create output fields
    arcpy.AddMessage("Ensuring output NBM and EPR fields exist on transects...")
    existing_fields = [f.name for f in arcpy.ListFields(transects_fc)]
    pair_specs = []

    for s_date, e_date in unique_pairs:
        s_tag = _tag(s_date)
        e_tag = _tag(e_date)
        nbm_l_f = f"NBM_{s_tag}_{e_tag}_L_m"
        nbm_r_f = f"NBM_{s_tag}_{e_tag}_R_m"
        epr_l_f = f"EPR_{s_tag}_{e_tag}_L_m_yr"
        epr_r_f = f"EPR_{s_tag}_{e_tag}_R_m_yr"

        for fld in (nbm_l_f, nbm_r_f, epr_l_f, epr_r_f):
            if fld not in existing_fields:
                arcpy.management.AddField(transects_fc, fld, "DOUBLE")
                existing_fields.append(fld)

        time_years = (e_date - s_date).days / 365.25
        pair_specs.append((s_date, e_date, time_years, nbm_l_f, epr_l_f, nbm_r_f, epr_r_f))

    # Step 4: Single-pass UpdateCursor to compute and write statistics
    arcpy.AddMessage(f"Calculating NBM and EPR across {len(pair_specs)} period combinations...")
    cursor_fields = [t_tid_field]
    idx_map = []
    for s_date, e_date, time_years, nl, el, nr, er in pair_specs:
        i_nl = len(cursor_fields); cursor_fields.append(nl)
        i_el = len(cursor_fields); cursor_fields.append(el)
        i_nr = len(cursor_fields); cursor_fields.append(nr)
        i_er = len(cursor_fields); cursor_fields.append(er)
        idx_map.append((s_date, e_date, time_years, i_nl, i_el, i_nr, i_er))

    with arcpy.da.UpdateCursor(transects_fc, cursor_fields) as cur:
        for row in cur:
            tid = row[0]
            t_dict = data_by_transect.get(tid, {})
            for (s_date, e_date, time_years, i_nl, i_el, i_nr, i_er) in idx_map:
                # Left Bank
                if (s_date, 'L') in t_dict and (e_date, 'L') in t_dict:
                    d_start = t_dict[(s_date, 'L')]
                    d_end = t_dict[(e_date, 'L')]
                    nbm_l = -(d_end - d_start)
                    row[i_nl] = nbm_l
                    if time_years > 0:
                        row[i_el] = nbm_l / time_years

                # Right Bank
                if (s_date, 'R') in t_dict and (e_date, 'R') in t_dict:
                    d_start = t_dict[(s_date, 'R')]
                    d_end = t_dict[(e_date, 'R')]
                    nbm_r = (d_end - d_start)
                    row[i_nr] = nbm_r
                    if time_years > 0:
                        row[i_er] = nbm_r / time_years
            cur.updateRow(row)

    arcpy.AddMessage(f"Custom period change calculation complete! Successfully computed {len(unique_pairs)} combinations.")
    return [p[3] for p in pair_specs]


# --- Main Geoprocessing Entry Point ---

def main():
    try:
        transects_fc  = arcpy.GetParameterAsText(0)
        intersects_fc = arcpy.GetParameterAsText(1)
        baseline_fc   = arcpy.GetParameterAsText(2)
        date_field    = arcpy.GetParameterAsText(3)
        period_mode   = arcpy.GetParameterAsText(4)
        periods_param = arcpy.GetParameter(5)
        periods_text  = arcpy.GetParameterAsText(5)

        period_combos = _parse_period_combinations(periods_param, periods_text)
        if not period_combos:
            raise ValueError("No period combinations were specified. Please select or enter at least one period.")

        run_custom_period_calculation(
            transects_fc=transects_fc,
            intersects_fc=intersects_fc,
            baseline_fc=baseline_fc,
            date_field=date_field,
            period_combinations=period_combos
        )

    except Exception as e:
        arcpy.AddError(f"Error in Custom Period Calculator: {e}")
        raise

if __name__ == "__main__":
    main()