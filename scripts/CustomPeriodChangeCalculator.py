# ---------------------------------------------------------------------------
# CustomPeriodChangeCalculator.py
#
# Description:
#   An ArcGIS Pro tool that calculates Net Bankline Movement (NBM) and
#   End Point Rate (EPR) for a user-selected pair of dates using the
#   intersections, transects, and baseline from the River Bank Change Analysis.
#   Results are written directly into the input transects feature class.
#
# Author: Raihan Ahmad Khan
# Contact: raihanahmadkhan@gmail.com
# Version: 1.0
# ---------------------------------------------------------------------------


import arcpy
import datetime

# --- The Validator Class ---
class ToolValidator:
    def __init__(self):
        self.params = arcpy.GetParameterInfo()

    def initializeParameters(self):
        return

    def updateParameters(self):
        return

    def updateMessages(self):
        p_start = self.params[4]
        p_end   = self.params[5]

        if p_start.value and p_end.value:
            try:
                start_date = _to_date_only(p_start.valueAsText)
                end_date   = _to_date_only(p_end.valueAsText)
                
                if start_date and end_date:
                    if start_date == end_date:
                        p_end.setErrorMessage("Start Date and End Date cannot be the same.")
                    elif start_date > end_date:
                        p_end.setErrorMessage("End Date must be later than Start Date.")
                else:
                    p_start.setErrorMessage("Invalid date format. Use the calendar to select a date.")

            except Exception as e:
                p_start.setErrorMessage(f"An unexpected error occurred: {e}")
        return


# --- Utility helpers ---

def _to_date_only(val):
    if val is None:
        return None
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val

    date_string = str(val).split(" ")[0]

    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.datetime.strptime(date_string, fmt).date()
        except ValueError:
            pass
    return None

def _bank_code(val):
    if val is None: return None
    s = str(val).strip().upper()
    if s in ("L", "LEFT", "LEFT BANK"): return "L"
    if s in ("R", "RIGHT", "RIGHT BANK"): return "R"
    return None

def _get_bank_field_name(fc):
    candidates = ["Bank_Side", "Bank Side", "Bank", "Side", "BANK", "BANK_SIDE"]
    existing = [f.name for f in arcpy.ListFields(fc)]
    for c in candidates:
        if c in existing:
            return c
    raise ValueError("Could not find a bank side field (tried: Bank_Side, Bank, Side).")


# --- Main Geoprocessing ---

def main():
    try:
        transects_fc   = arcpy.GetParameterAsText(0)
        intersects_fc  = arcpy.GetParameterAsText(1)
        baseline_fc    = arcpy.GetParameterAsText(2)
        date_field     = arcpy.GetParameterAsText(3)
        start_str      = arcpy.GetParameterAsText(4)
        end_str        = arcpy.GetParameterAsText(5)

        if not start_str or not end_str:
            raise ValueError("Start Date and End Date must be provided.")

        start_date = _to_date_only(start_str)
        end_date   = _to_date_only(end_str)

        if not start_date or not end_date:
            raise ValueError("Could not understand the date format. Please use the calendar picker.")

        if start_date >= end_date:
            raise ValueError("Start Date must be earlier than End Date.")

        start_year, end_year = start_date.strftime("%Y"), end_date.strftime("%Y")
        
        # --- Mandatory Projected Coordinate System Check ---
        sr = arcpy.Describe(transects_fc).spatialReference
        if sr.type != "Projected":
            error_msg = (
                "CRITICAL ERROR: The input data must be in a Projected Coordinate System (PCS) "
                "to calculate accurate linear distances. Your data is currently in "
                "a Geographic Coordinate System. \n\n"
                "SOLUTION: Please project your data to an appropriate PCS (e.g., UTM) before running this tool."
            )
            arcpy.AddError(error_msg)
            raise ValueError("Invalid Coordinate System")

        arcpy.env.overwriteOutput = True
        arcpy.AddMessage("Step 1/4: Preparing inputs...")

        tmp_diss = arcpy.management.Dissolve(baseline_fc, "in_memory\\_baseline_diss")[0]
        baseline_geom = [row[0] for row in arcpy.da.SearchCursor(tmp_diss, ["SHAPE@"])][0]
        bank_field = _get_bank_field_name(intersects_fc)

        arcpy.AddMessage("Step 2/4: Extracting distances...")
        distances = {}
        fields = ["TransectID", date_field, bank_field, "SHAPE@"]
        with arcpy.da.SearchCursor(intersects_fc, fields) as cur:
            for tid, dtv, bank_val, geom in cur:
                if tid is None or geom is None: continue
                bank = _bank_code(bank_val)
                if bank is None: continue
                d = _to_date_only(dtv)
                if d not in (start_date, end_date): continue

                dist = geom.distanceTo(baseline_geom)
                key = (tid, bank)
                if key not in distances: distances[key] = {}
                
                if d == start_date:
                    prev = distances[key].get("start")
                    distances[key]["start"] = min(prev, dist) if prev is not None else dist
                elif d == end_date:
                    prev = distances[key].get("end")
                    distances[key]["end"] = min(prev, dist) if prev is not None else dist

        years = (end_date - start_date).days / 365.25
        if years <= 0: raise ValueError("Computed time span is non-positive.")

        nbm_l = f"NBM_{start_year}_{end_year}_L_m"
        nbm_r = f"NBM_{start_year}_{end_year}_R_m"
        epr_l = f"EPR_{start_year}_{end_year}_L_m_yr"
        epr_r = f"EPR_{start_year}_{end_year}_R_m_yr"

        arcpy.AddMessage("Step 3/4: Creating output fields...")
        existing = [f.name for f in arcpy.ListFields(transects_fc)]
        for fn, ft in [(nbm_l, "DOUBLE"), (epr_l, "DOUBLE"), (nbm_r, "DOUBLE"), (epr_r, "DOUBLE")]:
            if fn not in existing:
                arcpy.management.AddField(transects_fc, fn, ft)

        arcpy.AddMessage("Step 4/4: Writing NBM and EPR...")
        upd_fields = ["TransectID", nbm_l, epr_l, nbm_r, epr_r]
        with arcpy.da.UpdateCursor(transects_fc, upd_fields) as ucur:
            for row in ucur:
                tid = row[0]
                left = distances.get((tid, "L"))
                if left and "start" in left and "end" in left:
                    nbm_val = -(left["end"] - left["start"])
                    row[1], row[2] = nbm_val, nbm_val / years
                
                right = distances.get((tid, "R"))
                if right and "start" in right and "end" in right:
                    nbm_val = right["end"] - right["start"]
                    row[3], row[4] = nbm_val, nbm_val / years
                
                ucur.updateRow(row)

        arcpy.AddMessage("Custom period calculation complete.")

    except Exception as e:
        arcpy.AddError(str(e))
        raise
    finally:
        try: arcpy.management.Delete("in_memory")
        except Exception: pass

if __name__ == "__main__":
    main()