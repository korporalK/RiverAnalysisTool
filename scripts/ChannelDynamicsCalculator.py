# ---------------------------------------------------------------------------
# ChannelDynamicsCalculator.py
#
# Description:
#   An ArcGIS Pro tool that calculates higher-level channel dynamics
#   (width change, lateral migration, and dominant geomorphic process)
#   from any pair of Net Bankline Movement (NBM) fields.
#
# Author: Raihan Ahmad Khan
# Contact: raihanahmadkhan@gmail.com
# Version: 1.0
# ---------------------------------------------------------------------------

import arcpy
import os
import numpy as np

# --- Tool Validation Class ---
class ToolValidator:
    """Class for validating the script tool's parameters and UI."""
    def __init__(self):
        self.params = arcpy.GetParameterInfo()

    def initializeParameters(self):
        """Refreshed whenever the tool is opened."""
        return

    def updateParameters(self):
        """Populate the NBM field dropdowns based on the input layer."""
        if self.params[0].value:
            try:
                fields = arcpy.ListFields(self.params[0].valueAsText)
                left_fields = [f.name for f in fields if f.name.startswith("NBM_") and f.name.endswith("_L_m")]
                right_fields = [f.name for f in fields if f.name.startswith("NBM_") and f.name.endswith("_R_m")]
                
                self.params[1].filter.list = sorted(left_fields)
                self.params[2].filter.list = sorted(right_fields)
            except Exception:
                self.params[1].filter.list = []
                self.params[2].filter.list = []
        else:
            self.params[1].filter.list = []
            self.params[2].filter.list = []
        return

    def updateMessages(self):
        """Provide validation messages to the user in the tool's UI."""
        if self.params[0].value:
            if not self.params[1].filter.list or not self.params[2].filter.list:
                self.params[0].setWarningMessage("Input is missing the required NBM fields. Run the 'River Bank Change Analysis' or 'Custom Period NBM Calculator' tool first.")
            else:
                self.params[0].clearMessage()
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

def calculate_transect_dynamics(nbm_l, nbm_r, nbm_sd, width_sd, mig_sd, stable_threshold):
    """Calculates all dynamics for a single transect."""
    state_l = get_bank_state(nbm_l, stable_threshold)
    deg_l = get_degree(nbm_l, nbm_sd)
    
    state_r = get_bank_state(nbm_r, stable_threshold)
    deg_r = get_degree(nbm_r, nbm_sd)
    
    width_change = -(nbm_l + nbm_r)
    migration = (nbm_l - nbm_r) / 2
    
    deg_w = get_degree(width_change, width_sd)
    deg_m = get_degree(migration, mig_sd)
    
    process = classify_process(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m)
    
    return {
        "State_L": state_l, "Degree_L": deg_l,
        "State_R": state_r, "Degree_R": deg_r,
        "Width_Change": width_change, "Migration": migration,
        "Degree_W": deg_w, "Degree_M": deg_m,
        "Process": process
    }

def main():
    """Main function to orchestrate the entire analysis workflow."""
    try:
        input_fc = arcpy.GetParameterAsText(0)
        nbm_l_field = arcpy.GetParameterAsText(1)
        nbm_r_field = arcpy.GetParameterAsText(2)
        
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
        
        arcpy.AddMessage("Step 1/4: Reading Net Bankline Movement (NBM) data...")
        
        nbm_values = []
        transect_data = {}
        required_fields = ["TransectID", nbm_l_field, nbm_r_field]
        
        with arcpy.da.SearchCursor(input_fc, required_fields) as cursor:
            for row in cursor:
                tid, nbm_l, nbm_r = row
                nbm_l = float(nbm_l) if nbm_l is not None else 0.0
                nbm_r = float(nbm_r) if nbm_r is not None else 0.0
                
                transect_data[tid] = {"NBM_L": nbm_l, "NBM_R": nbm_r}
                if nbm_l != 0: nbm_values.append(nbm_l)
                if nbm_r != 0: nbm_values.append(nbm_r)

        if not nbm_values:
            arcpy.AddError("No valid non-zero Net Bankline Movement values found in the input file.")
            return

        arcpy.AddMessage("Step 2/4: Calculating statistical thresholds...")
        
        nbm_std_dev = np.std(nbm_values)
        stable_threshold = 0.25 * nbm_std_dev
        arcpy.AddMessage(f"  - Stability Threshold: +/- {stable_threshold:.2f} m")

        width_changes = []
        migrations = []
        
        for tid, data in transect_data.items():
            nbm_l, nbm_r = data["NBM_L"], data["NBM_R"]
            width_change = -(nbm_l + nbm_r)
            migration = (nbm_l - nbm_r) / 2
            data["Width_Change_Raw"] = width_change
            data["Migration_Raw"] = migration
            
            if width_change != 0: width_changes.append(width_change)
            if migration != 0: migrations.append(migration)

        width_std_dev = np.std(width_changes) if width_changes else 0
        mig_std_dev = np.std(migrations) if migrations else 0

        arcpy.AddMessage("Step 3/4: Classifying dominant geomorphic processes...")
        
        for tid, data in transect_data.items():
            results = calculate_transect_dynamics(
                data["NBM_L"], data["NBM_R"], 
                nbm_std_dev, width_std_dev, mig_std_dev, 
                stable_threshold
            )
            data.update(results)


        arcpy.AddMessage("Step 4/4: Writing new fields to the output table...")
        
        period = nbm_l_field.replace("NBM_", "").replace("_L_m", "")
        width_field_name = f"WidthChange_{period}_m"
        mig_field_name = f"Migration_{period}_m"
        process_field_name = f"Process_{period}"
        width_degree_field_name = f"WidthChange_Degree_{period}"
        mig_degree_field_name = f"Migration_Degree_{period}"

        fields_to_add = {
            width_field_name: "DOUBLE",
            mig_field_name: "DOUBLE",
            process_field_name: "TEXT",
            width_degree_field_name: "TEXT",
            mig_degree_field_name: "TEXT"
        }
        
        existing_fields = [f.name for f in arcpy.ListFields(input_fc)]
        for field, f_type in fields_to_add.items():
            if field not in existing_fields:
                arcpy.management.AddField(input_fc, field, f_type, field_length=100)
        
        update_fields = ["TransectID", width_field_name, mig_field_name, process_field_name, width_degree_field_name, mig_degree_field_name]
        with arcpy.da.UpdateCursor(input_fc, update_fields) as cursor:
            for row in cursor:
                tid = row[0]
                if tid in transect_data:
                    row[1] = transect_data[tid]["Width_Change"]
                    row[2] = transect_data[tid]["Migration"]
                    row[3] = transect_data[tid]["Process"]
                    row[4] = transect_data[tid]["Degree_W"]
                    row[5] = transect_data[tid]["Degree_M"]
                    cursor.updateRow(row)
        
        arcpy.AddMessage("Analysis complete.")

    except Exception as e:
        arcpy.AddError(str(e))
        raise

if __name__ == '__main__':
    main()

