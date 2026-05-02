# ---------------------------------------------------------------------------
# RiverAnalysisTool.py
#
# Description:
#   An ArcGIS Pro tool for analyzing riverbank migration over time. It
#   calculates foundational statistics like Net Bankline Movement (NBM),
#   End Point Rate (EPR), Linear Regression Rate (LRR), and annual widths.
#
# Author: Raihan Ahmad Khan
# Contact: raihanahmadkhan@gmail.com
# Version: 1.0
# ---------------------------------------------------------------------------

import arcpy
import os
import datetime
import math
from collections import defaultdict

# --- Tool Validation Class ---
class ToolValidator:
    """Class for validating the script tool's parameters and UI."""
    def __init__(self):
        self.params = arcpy.GetParameterInfo()
        try:
            import geopandas as gpd
            from joblib import Parallel, delayed
            from shapely.geometry import LineString
            self.GEOPANDAS_AVAILABLE = True
        except ImportError:
            self.GEOPANDAS_AVAILABLE = False

    def initializeParameters(self):
        """Set default values for parameters when the tool is opened."""
        self.params[5].value = "2000 Meters"
        self.params[6].value = "1000 Meters"
        self.params[9].value = "50 Meters"
        self.params[10].value = "3000 Meters"
        self.params[11].value = "6000 Meters"

        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            default_gdb = aprx.defaultGeodatabase
            if default_gdb:
                self.params[7].value = os.path.join(default_gdb, "baseline")
                self.params[8].value = os.path.join(default_gdb, "river_change_statistics")
                self.params[12].value = os.path.join(default_gdb, "intersects")
        except Exception:
            scratch_gdb = arcpy.env.scratchGDB
            if scratch_gdb:
                self.params[7].value = os.path.join(scratch_gdb, "baseline")
                self.params[8].value = os.path.join(default_gdb, "river_change_statistics")
                self.params[12].value = os.path.join(default_gdb, "intersects")
        return

    def updateParameters(self):
        """Enable/disable parameters based on user selections."""
        if not self.GEOPANDAS_AVAILABLE:
            self.params[3].value = False
            self.params[3].enabled = False
            self.params[4].enabled = True
        elif self.params[3].value:
            self.params[4].enabled = False
            self.params[5].enabled = True
            self.params[6].enabled = True
            self.params[7].enabled = True
        else:
            self.params[4].enabled = True
            self.params[5].enabled = False
            self.params[6].enabled = False
            self.params[7].enabled = False
        return

    def updateMessages(self):
        """Provide validation messages to the user in the tool's UI."""
        if not self.GEOPANDAS_AVAILABLE:
            self.params[3].setWarningMessage("Automatic baseline generation is disabled. Required libraries (geopandas, joblib) are not installed. See documentation.")
        else:
            self.params[3].clearMessage()

        if not self.params[0].value and not self.params[1].value:
            self.params[0].setErrorMessage("At least one Input Bank (Left or Right) must be provided.")
        else:
            self.params[0].clearMessage()

        if self.params[3].value and not self.params[1].value:
            self.params[1].setErrorMessage("The Right Bank must be provided to generate a baseline automatically.")
        elif not self.params[3].value and not self.params[4].value:
            self.params[4].setErrorMessage("A manual baseline must be provided if not generating one automatically.")
        else:
            self.params[1].clearMessage()
            self.params[4].clearMessage()

        try:
            import scipy
        except ImportError:
            self.params[0].setWarningMessage("The 'scipy' library is required for LRR calculation. See documentation.")
        return

# --- Main Geoprocessing Functions ---
try:
    import geopandas as gpd
    from joblib import Parallel, delayed
    from shapely.geometry import LineString, shape
    GEOPANDAS_AVAILABLE_MAIN = True
except ImportError:
    GEOPANDAS_AVAILABLE_MAIN = False

def parallel_offset(gdf, distance, n_jobs=-1, quad_segs=8, join_style="round", mitre_limit=2.0, threshold=100):
    """Creates a parallel offset of line geometries using GeoPandas and Shapely."""
    if len(gdf) < threshold:
        offsets = gdf.geometry.offset_curve(distance, quad_segs=quad_segs, join_style=join_style, mitre_limit=mitre_limit)
    else:
        def _offset(geom):
            return geom.offset_curve(distance, quad_segs=quad_segs, join_style=join_style, mitre_limit=mitre_limit)
        offsets = Parallel(n_jobs=n_jobs, prefer="processes")(
            delayed(_offset)(geom) for geom in gdf.geometry
        )
    return gpd.GeoDataFrame(gdf.drop(columns="geometry"), geometry=offsets, crs=gdf.crs)

def parse_date_field(date_val):
    """Parses a date value from various possible formats."""
    if isinstance(date_val, (datetime.datetime, datetime.date)): return date_val
    formats_to_try = ['%d/%m/%Y', '%Y/%m/%d', '%m/%d/%Y', '%Y-%m-%d', '%Y']
    for fmt in formats_to_try:
        try: return datetime.datetime.strptime(str(date_val).split(' ')[0], fmt)
        except (ValueError, TypeError): continue
    arcpy.AddWarning(f"Could not parse date '{date_val}'. Skipping."); return None

def get_most_recent_bank(bank_fc, date_field):
    """Finds and returns the collection of features for the most recent bankline."""
    arcpy.AddMessage(f"Identifying most recent bankline from '{os.path.basename(str(bank_fc))}'...")
    latest_date, latest_oids = None, []
    desc = arcpy.Describe(bank_fc)
    oid_field_name = desc.OIDFieldName
    
    with arcpy.da.SearchCursor(bank_fc, ['OID@', date_field]) as cursor:
        for oid, date_val in cursor:
            current_date = parse_date_field(date_val)
            if not current_date: continue
            
            if latest_date is None or current_date > latest_date:
                latest_date = current_date
                latest_oids = [oid]
            elif current_date == latest_date:
                latest_oids.append(oid)

    if not latest_oids: raise ValueError("Could not find any valid dates in the specified date field.")
    arcpy.AddMessage(f"Most recent date found: {latest_date.strftime('%Y-%m-%d')}. Found {len(latest_oids)} segments.")
    
    where_clause = f"{arcpy.AddFieldDelimiters(bank_fc, oid_field_name)} IN ({','.join(map(str, latest_oids))})"
    bank_layer = "most_recent_bank_layer"
    arcpy.management.MakeFeatureLayer(bank_fc, bank_layer, where_clause)
    in_memory_feature = r"in_memory\most_recent_bank_fc"
    arcpy.management.CopyFeatures(bank_layer, in_memory_feature)
    arcpy.management.Delete(bank_layer)
    return in_memory_feature

def parse_linear_unit(param_text):
    """Extracts the numeric value from a linear unit string."""
    if isinstance(param_text, (int, float)): return param_text
    if isinstance(param_text, str):
        try: return float(param_text.split()[0])
        except (ValueError, IndexError): raise ValueError(f"Could not parse numeric value from: '{param_text}'")
    raise TypeError(f"Unexpected type for linear unit parameter: {type(param_text)}")

def shapely_to_arcpy(geom, spatial_ref):
    """Converts a Shapely geometry object to an arcpy geometry object."""
    if geom is None or geom.is_empty: return None
    geom_type = geom.geom_type
    if geom_type == 'LineString':
        return arcpy.Polyline(arcpy.Array([arcpy.Point(*c) for c in geom.coords]), spatial_ref)
    if geom_type == 'MultiLineString':
        parts = arcpy.Array()
        for part in geom.geoms:
            parts.add(arcpy.Array([arcpy.Point(*c) for c in part.coords]))
        return arcpy.Polyline(parts, spatial_ref)
    arcpy.AddWarning(f"Skipping unsupported geometry type from GeoPandas: {geom_type}"); return None

def generate_geopandas_baseline(bank_fc, offset, smoothing):
    """Generates a smooth, offset baseline using GeoPandas/Shapely."""
    arcpy.AddMessage("Step 1/6: Generating automatic baseline using GeoPandas...")
    if not GEOPANDAS_AVAILABLE_MAIN:
        raise ImportError("Automatic baseline generation requires 'geopandas' and 'joblib'.")
    try:
        smoothed_bank_arcpy = r"in_memory\smoothed_bank_for_gpd"
        arcpy.cartography.SmoothLine(bank_fc, smoothed_bank_arcpy, "PAEK", smoothing)
        
        features, sr_raw = [], arcpy.Describe(smoothed_bank_arcpy).spatialReference
        sr = arcpy.SpatialReference(sr_raw.factoryCode)
        with arcpy.da.SearchCursor(smoothed_bank_arcpy, ['SHAPE@']) as cursor:
            for i, row in enumerate(cursor):
                if row[0]: features.append({'type': 'Feature', 'properties': {'id': i}, 'geometry': row[0].__geo_interface__})
        
        if not features: raise ValueError("No valid features found in the smoothed bank line.")

        gdf = gpd.GeoDataFrame.from_features(features, crs=sr.exportToString())
        exploded_gdf = gdf.explode(index_parts=True)
        arcpy.AddMessage(f"  - Exploded bankline segments for offset: {len(exploded_gdf)}")
        
        offset_gdf = parallel_offset(exploded_gdf, distance=-offset)
        
        baseline_fc = arcpy.management.CreateFeatureclass("in_memory", "baseline", "POLYLINE", spatial_reference=sr)[0]
        
        total_baseline_len = 0
        with arcpy.da.InsertCursor(baseline_fc, ['SHAPE@']) as cursor:
            for geom in offset_gdf.geometry:
                a_geom = shapely_to_arcpy(geom, sr)
                if a_geom:
                    cursor.insertRow([a_geom])
                    total_baseline_len += a_geom.length
                else:
                    arcpy.AddWarning("  - Skipping an empty or invalid offset segment.")
        
        arcpy.AddMessage(f"  - Total length of generated baseline: {total_baseline_len:.2f} meters")
        arcpy.AddMessage("Baseline generated successfully.")
        return baseline_fc
    except Exception as e:
        arcpy.AddError(f"Error generating baseline with GeoPandas: {e}"); raise

def create_parallel_transects(baseline_fc, spacing, length, smoothing_dist, sr):
    """Generates parallel, orthogonal transects from a baseline."""
    arcpy.AddMessage("Step 2/6: Generating transects...")
    try:
        # Create a physical scratch shapefile for stable geometry persistence
        import uuid
        uid = str(uuid.uuid4())[:8]
        temp_transects = os.path.join(arcpy.env.scratchFolder, f"transects_{uid}.shp")
        # Spatial reference is now passed dynamically from the input data
        
        all_transect_geoms = []
        transect_id_counter = 1

        orientation_baseline_fc = r"in_memory\orientation_baseline"
        arcpy.cartography.SmoothLine(baseline_fc, orientation_baseline_fc, "PAEK", smoothing_dist)
        
        # Use the whole smoothed baseline for orientation, not just the first segment.
        orientation_geoms = [row[0] for row in arcpy.da.SearchCursor(orientation_baseline_fc, ["SHAPE@"])]
        if not orientation_geoms:
            raise ValueError("Smoothed orientation baseline is empty. Try reducing Transect Smoothing Distance.")
        
        # We merge into one geometry for easier queryPointAndDistance across segments
        # Using an Array of parts is significantly faster and more robust than geometry.union()
        parts = arcpy.Array()
        for g in orientation_geoms:
            if g:
                for part in g: parts.add(part)
        combined_orientation_geom = arcpy.Polyline(parts, sr)
        
        arcpy.AddMessage(f"  - Combined orientation baseline length: {combined_orientation_geom.length:.2f} meters")
        
        transect_id_counter = 1
        all_transect_geoms = []
        
        for i, row in enumerate(arcpy.da.SearchCursor(baseline_fc, ["SHAPE@"])):
            baseline_geom = row[0]
            if not baseline_geom or baseline_geom.type != 'polyline' or baseline_geom.length == 0: continue
            
            segment_count = 0
            for dist in range(0, int(baseline_geom.length), int(spacing)):
                center_point = baseline_geom.positionAlongLine(dist)
                query_point = center_point.centroid
                
                # Find closest point on orientation line to get tangent
                _, near_dist, _, _ = combined_orientation_geom.queryPointAndDistance(query_point)
                
                p1 = combined_orientation_geom.positionAlongLine(max(0, near_dist - 0.1)).centroid
                p2 = combined_orientation_geom.positionAlongLine(min(combined_orientation_geom.length, near_dist + 0.1)).centroid
                
                tangent_rad = math.atan2(p2.Y - p1.Y, p2.X - p1.X)
                perp_angle_rad = tangent_rad + (math.pi / 2) # Points left (towards river)

                end_x = center_point.centroid.X + length * math.cos(perp_angle_rad)
                end_y = center_point.centroid.Y + length * math.sin(perp_angle_rad)
                
                transect_line = arcpy.Polyline(arcpy.Array([center_point.centroid, arcpy.Point(end_x, end_y)]), sr)
                all_transect_geoms.append(transect_line)
                
                if len(all_transect_geoms) % 100 == 0:
                    arcpy.AddMessage(f"    - [Heartbeat] Generated {len(all_transect_geoms)} transects...")
                
                transect_id_counter += 1
                segment_count += 1
            
            arcpy.AddMessage(f"    * Baseline segment {i+1}: Generated {segment_count} transects.")
                        
        # Write to physical scratch shapefile
        arcpy.management.CopyFeatures(all_transect_geoms, temp_transects)
        
        # Add the ID field and populate it
        arcpy.management.AddField(temp_transects, "TransectID", "LONG")
        with arcpy.da.UpdateCursor(temp_transects, ["TransectID"]) as up_cursor:
            for j, up_row in enumerate(up_cursor):
                up_cursor.updateRow([j + 1])
        
        count = int(arcpy.management.GetCount(temp_transects)[0])
        arcpy.AddMessage(f"Generated {count} parallel transects."); return temp_transects
    except Exception as e:
        arcpy.AddError(f"Error generating transects: {e}"); raise

def pre_intersection_checks(transects_fc, left_fc, right_fc, date_field, transect_length, baseline_offset, is_auto_baseline):
    """Performs a series of data quality checks before the main analysis."""
    arcpy.AddMessage("Step 3/6: Performing pre-intersection checks...")
    transects_sr = arcpy.Describe(transects_fc).spatialReference
    
    arcpy.AddMessage(f"  - Transects CRS: {transects_sr.name} (WKID: {transects_sr.factoryCode})")

    for fc, name in [(left_fc, "Left Bank"), (right_fc, "Right Bank")]:
        if fc:
            sr = arcpy.Describe(fc).spatialReference
            arcpy.AddMessage(f"  - {name} CRS: {sr.name} (WKID: {sr.factoryCode})")
            if transects_sr.factoryCode != sr.factoryCode:
                raise ValueError(f"Spatial reference mismatch: Transects and {name} do not have the same WKID.")
            if date_field not in [f.name for f in arcpy.ListFields(fc)]:
                raise ValueError(f"Date field '{date_field}' not found in {name}.")

    if is_auto_baseline:
        if transect_length < (baseline_offset * 2):
            arcpy.AddWarning(f"Caution: The transect length ({transect_length}m) is less than double the baseline offset ({baseline_offset}m).")

    arcpy.AddMessage("  - Pre-flight checks passed.")

def calculate_intersections(transects, banks, date_field, sr):
    """Calculates intersection points and returns the path to a temporary feature class."""
    temp_files = []
    try:
        # Sanitize name for GDB compatibility (remove .shp etc)
        bank_name = arcpy.ValidateTableName(os.path.basename(str(banks)), arcpy.env.scratchGDB)
        scratch_gdb = arcpy.env.scratchGDB
        
        # Deep sanitization workflow to ensure data compatibility.
        # Use templates to inherit fields (like TransectID and date_field)
        # while forcing the fresh spatial reference to avoid domain restrictions.
        clean_transects_template = arcpy.management.CreateFeatureclass(scratch_gdb, f"clean_transects_template_{bank_name}", "POLYLINE", template=transects, spatial_reference=sr, has_m="DISABLED", has_z="DISABLED")[0]
        clean_banks_template = arcpy.management.CreateFeatureclass(scratch_gdb, f"clean_banks_template_{bank_name}", "POLYLINE", template=banks, spatial_reference=sr, has_m="DISABLED", has_z="DISABLED")[0]
        temp_files.extend([clean_transects_template, clean_banks_template])

        pure_2d_transects = os.path.join(scratch_gdb, f"pure_2d_transects_{bank_name}")
        pure_2d_banks = os.path.join(scratch_gdb, f"pure_2d_banks_{bank_name}")
        arcpy.management.CopyFeatures(clean_transects_template, pure_2d_transects)
        arcpy.management.CopyFeatures(clean_banks_template, pure_2d_banks)
        arcpy.management.Append(transects, pure_2d_transects, "NO_TEST")
        arcpy.management.Append(banks, pure_2d_banks, "NO_TEST")
        # Use original transects directly if they are already in a GDB to preserve field names.
        # Sanitization is only needed if the source is an external shapefile with domain risks.
        sanitized_transects = pure_2d_transects
        sanitized_banks = os.path.join(scratch_gdb, f"sanitized_banks_{bank_name}")
        arcpy.management.MultipartToSinglepart(pure_2d_banks, sanitized_banks)
        temp_files.append(sanitized_banks)
        
        intersections_temp_fc = os.path.join(scratch_gdb, f"intersections_{bank_name}")
        arcpy.analysis.Intersect([sanitized_transects, sanitized_banks], intersections_temp_fc, "ALL", "0.001 Meters", "POINT")
        
        count = int(arcpy.management.GetCount(intersections_temp_fc)[0])
        arcpy.AddMessage(f"Found {count} intersection points for the '{bank_name}' bank.")
        
        if count == 0: return None
        return intersections_temp_fc
    except Exception as e:
        arcpy.AddError(f"Intersection error for {os.path.basename(str(banks))}: {e}"); return None

def calculate_and_write_statistics(output_fc, left_intersects_fc, right_intersects_fc, date_field, baseline_geom):
    """Calculates all statistics (Rates and Widths) and writes them to the output."""
    try:
        if not left_intersects_fc and not right_intersects_fc:
            arcpy.AddWarning("Warning: No valid intersections were found. No statistics will be calculated.")
            return

        from scipy.stats import linregress
        arcpy.AddMessage("Step 5/6: Calculating and writing statistics...")

        all_intersects = defaultdict(lambda: defaultdict(dict))
        unique_years = set()
        min_year, max_year = None, None

        def aggregate_data(intersects_fc, side_char):
            nonlocal min_year, max_year
            # Robust field finding to handle case-insensitivity in different workspaces
            all_fields = [f.name for f in arcpy.ListFields(intersects_fc)]
            t_id_field = next((f for f in all_fields if f.lower() == "transectid"), None)
            # Fallback: The Intersect tool sometimes renames fields to include prefixes (e.g., FID_...)
            if not t_id_field:
                t_id_field = next((f for f in all_fields if "transectid" in f.lower()), None)
            
            d_field = next((f for f in all_fields if f.lower() == date_field.lower()), None)
            if not d_field:
                d_field = next((f for f in all_fields if date_field.lower() in f.lower()), None)
            
            if not t_id_field: 
                arcpy.AddError(f"Fields found in {os.path.basename(intersects_fc)}: {', '.join(all_fields)}")
                raise RuntimeError(f"Cannot find field 'TransectID' in {intersects_fc}")
            if not d_field: 
                raise RuntimeError(f"Cannot find field '{date_field}' in {intersects_fc}")

            with arcpy.da.SearchCursor(intersects_fc, [t_id_field, d_field, "SHAPE@"]) as cursor:
                for tid, date_val, geom in cursor:
                    py_date = parse_date_field(date_val)
                    if py_date:
                        year = py_date.year
                        unique_years.add(year)
                        if min_year is None or year < min_year: min_year = year
                        if max_year is None or year > max_year: max_year = year
                        all_intersects[tid][year][side_char] = geom

        if left_intersects_fc: aggregate_data(left_intersects_fc, 'L')
        if right_intersects_fc: aggregate_data(right_intersects_fc, 'R')

        # Dynamically name NBM fields based on the actual min and max years.
        nbm_l_field = f"NBM_{min_year}_{max_year}_L_m" if min_year and max_year else "NBM_L_m"
        nbm_r_field = f"NBM_{min_year}_{max_year}_R_m" if min_year and max_year else "NBM_R_m"
        
        if left_intersects_fc:
            arcpy.management.AddField(output_fc, nbm_l_field, "DOUBLE"); arcpy.management.AddField(output_fc, "EPR_L_m_yr", "DOUBLE")
            arcpy.management.AddField(output_fc, "LRR_L_m_yr", "DOUBLE"); arcpy.management.AddField(output_fc, "LRR_L_R2", "DOUBLE")
        if right_intersects_fc:
            arcpy.management.AddField(output_fc, nbm_r_field, "DOUBLE"); arcpy.management.AddField(output_fc, "EPR_R_m_yr", "DOUBLE")
            arcpy.management.AddField(output_fc, "LRR_R_m_yr", "DOUBLE"); arcpy.management.AddField(output_fc, "LRR_R_R2", "DOUBLE")
        
        sorted_years = sorted(list(unique_years))
        for year in sorted_years:
            arcpy.management.AddField(output_fc, f"Width_{year}_m", "DOUBLE")

        update_fields = ["TransectID"] + [f.name for f in arcpy.ListFields(output_fc) if f.name.startswith(('NBM', 'EPR', 'LRR', 'Width'))]
        with arcpy.da.UpdateCursor(output_fc, update_fields) as cursor:
            for row in cursor:
                tid = row[0]
                transect_intersects = all_intersects.get(tid)
                if not transect_intersects: continue

                left_rate_data = [{'date': datetime.date(y, 1, 1), 'point': p['L']} for y, p in transect_intersects.items() if 'L' in p]
                right_rate_data = [{'date': datetime.date(y, 1, 1), 'point': p['R']} for y, p in transect_intersects.items() if 'R' in p]

                if left_rate_data: process_bank_rates(row, left_rate_data, 'L', update_fields, linregress, baseline_geom, nbm_l_field)
                if right_rate_data: process_bank_rates(row, right_rate_data, 'R', update_fields, linregress, baseline_geom, nbm_r_field)
                
                for year in sorted_years:
                    year_data = transect_intersects.get(year)
                    if year_data and 'L' in year_data and 'R' in year_data:
                        width = year_data['L'].distanceTo(year_data['R'])
                        row[update_fields.index(f"Width_{year}_m")] = width
                
                cursor.updateRow(row)

        arcpy.AddMessage("Step 6/6: Analysis complete.")
    except ImportError: arcpy.AddError("'scipy' is required for LRR calculation."); raise
    except Exception as e: arcpy.AddError(f"Error calculating statistics: {e}"); raise

def process_bank_rates(row, intersections, bank_suffix, fields, linregress, baseline_geom, nbm_field_name):
    """Calculates NBM, EPR, and LRR for a single transect and bank."""
    if len(intersections) < 2: return
    
    all_distances = [{'date': item['date'], 'distance': item['point'].distanceTo(baseline_geom)} for item in intersections]
    all_distances.sort(key=lambda x: x['date'])
    
    oldest, newest = all_distances[0], all_distances[-1]
    
    nbm = newest['distance'] - oldest['distance']
    if bank_suffix == 'L': nbm = -nbm
    row[fields.index(nbm_field_name)] = nbm
    
    time_delta = (newest['date'] - oldest['date']).days / 365.25
    if time_delta > 0: row[fields.index(f"EPR_{bank_suffix}_m_yr")] = nbm / time_delta
    
    dates = [d['date'].toordinal() for d in all_distances]
    distances = [d['distance'] for d in all_distances]
    try:
        slope, _, r_val, _, _ = linregress(dates, distances)
        lrr = slope * 365.25
        if bank_suffix == 'L': lrr = -lrr
        row[fields.index(f"LRR_{bank_suffix}_m_yr")] = lrr
        row[fields.index(f"LRR_{bank_suffix}_R2")] = r_val**2
    except: pass

def main():
    """Main function to orchestrate the entire analysis workflow."""
    temp_data_to_clean = []
    try:
        # Global selection clearing to prevent data truncation issues
        arcpy.management.SelectLayerByAttribute(arcpy.GetParameterAsText(0), "CLEAR_SELECTION")
        arcpy.management.SelectLayerByAttribute(arcpy.GetParameterAsText(1), "CLEAR_SELECTION")
        
        def get_catalog_path(fc):
            if not fc: return None
            try: return arcpy.Describe(fc).catalogPath
            except: return fc

        left_fc = get_catalog_path(arcpy.GetParameterAsText(0))
        right_fc = get_catalog_path(arcpy.GetParameterAsText(1))
        date_field = arcpy.GetParameterAsText(2)
        gen_baseline, manual_baseline = arcpy.GetParameter(3), arcpy.GetParameterAsText(4)
        output_baseline_fc = arcpy.GetParameterAsText(7)
        output_fc = arcpy.GetParameterAsText(8)
        output_intersections_fc = arcpy.GetParameterAsText(12)
        offset = parse_linear_unit(arcpy.GetParameterAsText(5))
        b_smooth = parse_linear_unit(arcpy.GetParameterAsText(6))
        spacing = parse_linear_unit(arcpy.GetParameterAsText(9))
        length = parse_linear_unit(arcpy.GetParameterAsText(10))
        t_smooth = parse_linear_unit(arcpy.GetParameterAsText(11))
        
        primary_input = right_fc if right_fc else left_fc
        if not primary_input: raise ValueError("At least one input bank must be provided.")
        
        desc = arcpy.Describe(primary_input)
        sr_raw = desc.spatialReference
        
        # --- Clean Spatial Reference Fix ---
        # Recreating the SR from its WKID (factoryCode) strips away any restricted
        # XY Domains or Extents inherited from the input feature classes.
        sr = arcpy.SpatialReference(sr_raw.factoryCode)
        
        # --- Mandatory Projected Coordinate System Check ---
        if sr.type != "Projected":
            error_msg = (
                "CRITICAL ERROR: The input data must be in a Projected Coordinate System (PCS) "
                "(e.g., UTM) to calculate accurate linear distances. Your data is currently in "
                "a Geographic Coordinate System (Decimal Degrees). \n\n"
                "SOLUTION: Use the 'Project' tool in ArcGIS Pro to project your data to an "
                "appropriate local UTM zone before running this analysis."
            )
            arcpy.AddError(error_msg)
            raise ValueError("Invalid Coordinate System")
        
        arcpy.env.outputCoordinateSystem = sr
        arcpy.env.outputZFlag = "Disabled"
        arcpy.env.outputMFlag = "Disabled"
        
        # --- Spatial Domain Integrity Fix ---
        # Resetting the XY Domain to a massive extent prevents silent feature rejection 
        # in long study areas (>50km).
        arcpy.env.XYDomain = "-10000000 -10000000 20000000 20000000"
        arcpy.env.XYTolerance = "0.001"
        arcpy.env.XYResolution = "0.0001"
        arcpy.env.extent = None
        
        arcpy.env.overwriteOutput = True
        arcpy.env.parallelProcessingFactor = "100%"

        if gen_baseline:
            if not right_fc: raise ValueError("Right Bank is required for automatic baseline.")
            if not date_field: raise ValueError("Date Field must be provided.")
            most_recent_bank = get_most_recent_bank(right_fc, date_field)
            temp_data_to_clean.append(most_recent_bank)
            
            bank_len = sum([row[0].length for row in arcpy.da.SearchCursor(most_recent_bank, ["SHAPE@"])])
            arcpy.AddMessage(f"  - Input bankline length: {bank_len:.2f} meters")
            
            baseline_fc = generate_geopandas_baseline(most_recent_bank, offset, b_smooth)
            temp_data_to_clean.append(baseline_fc)
            if output_baseline_fc: arcpy.management.CopyFeatures(baseline_fc, output_baseline_fc); arcpy.AddMessage(f"Generated baseline saved to: {output_baseline_fc}")
        else:
            if not manual_baseline: raise ValueError("Manual baseline is required.")
            baseline_fc = manual_baseline

        transects_fc_temp = create_parallel_transects(baseline_fc, spacing, length, t_smooth, sr)
        
        # Immediate copy to GDB to support long field names (NBM, EPR, etc)
        arcpy.management.CopyFeatures(transects_fc_temp, output_fc)
        transects_fc = output_fc # All further analysis on the GDB FC
        
        # Verify TransectID exists (handle potential shapefile lowercasing)
        existing_fields = {f.name.lower(): f.name for f in arcpy.ListFields(transects_fc)}
        if "transectid" in existing_fields:
            actual_name = existing_fields["transectid"]
            if actual_name != "TransectID":
                arcpy.management.AlterField(transects_fc, actual_name, "TransectID", "TransectID")
        else:
            raise RuntimeError(f"TransectID field is missing from generated transects. Fields found: {list(existing_fields.values())}")
        
        pre_intersection_checks(transects_fc, left_fc, right_fc, date_field, length, offset, gen_baseline)

        arcpy.AddMessage("Step 4/6: Calculating intersections...")
        arcpy.management.Dissolve(baseline_fc, r"in_memory\dissolved_baseline")
        baseline_geom = [row[0] for row in arcpy.da.SearchCursor(r"in_memory\dissolved_baseline", ["SHAPE@"])][0]
        
        left_intersects_fc = calculate_intersections(transects_fc, left_fc, date_field, sr) if left_fc else None
        right_intersects_fc = calculate_intersections(transects_fc, right_fc, date_field, sr) if right_fc else None

        if left_intersects_fc:
            arcpy.management.AddField(left_intersects_fc, "Bank_Side", "TEXT")
            arcpy.management.CalculateField(left_intersects_fc, "Bank_Side", "'Left'", "PYTHON3")
            temp_data_to_clean.append(left_intersects_fc)
        
        if right_intersects_fc:
            arcpy.management.AddField(right_intersects_fc, "Bank_Side", "TEXT")
            arcpy.management.CalculateField(right_intersects_fc, "Bank_Side", "'Right'", "PYTHON3")
            temp_data_to_clean.append(right_intersects_fc)

        if output_intersections_fc:
            temp_intersects_to_merge = [fc for fc in [left_intersects_fc, right_intersects_fc] if fc]
            if temp_intersects_to_merge:
                field_mappings = arcpy.FieldMappings()
                # Define output fields explicitly to avoid attribute errors on empty maps
                output_fields = {"TransectID": "LONG", date_field: "DATE", "Bank_Side": "TEXT"}
                
                for out_name, out_type in output_fields.items():
                    fm = arcpy.FieldMap()
                    found_any = False
                    for temp_fc in temp_intersects_to_merge:
                        if out_name in [f.name for f in arcpy.ListFields(temp_fc)]:
                            fm.addInputField(temp_fc, out_name)
                            found_any = True
                    
                    if found_any:
                        new_field = fm.outputField
                        new_field.name = out_name
                        new_field.aliasName = out_name.replace("_", " ")
                        new_field.type = out_type
                        fm.outputField = new_field
                        field_mappings.addFieldMap(fm)

                arcpy.management.Merge(temp_intersects_to_merge, output_intersections_fc, field_mappings)
                arcpy.AddMessage(f"Successfully created clean intersection points output: {output_intersections_fc}")
            else:
                arcpy.AddWarning("No intersection points were found.")
        
        calculate_and_write_statistics(transects_fc, left_intersects_fc, right_intersects_fc, date_field, baseline_geom)
        
        arcpy.AddMessage("Analysis complete.")
    except Exception as e:
        arcpy.AddError(str(e)); raise
    finally:
        arcpy.Delete_management("memory")
        arcpy.Delete_management("in_memory")
        for item in temp_data_to_clean:
            if arcpy.Exists(item):
                arcpy.management.Delete(item)

if __name__ == '__main__':
    main()
