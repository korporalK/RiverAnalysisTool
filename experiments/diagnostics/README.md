# Archived Diagnostic & Experimental Scripts

This directory archives one-off diagnostic, reach-inspection, plotting, ablation, and ad-hoc verification scripts and CSVs moved out of scripts/ during repository reorganization.

None of the core pipeline modules, ArcGIS Pro toolbox (RiverAnalysisTools.pyt), or test suites import from this directory.

**Total archived files:** 122

## Reach & Spot Inspection / Diagnostics (62)

| File | Summary |
| :--- | :--- |
| analyze_baseline_asymmetry.py | One-off diagnostic / inspection script |
| analyze_key_oids_evidence.py | Calculates the exact criteria, metrics, point breakdown, and multi-temporal persistence |
| audit_2022_removed_water.py | Diagnostic Script for Ganga 2022 Bankline Channel Pruning Audit (Phase 1). |
| audit_envelope.py | One-off diagnostic / inspection script |
| check_bank_lengths.py | One-off diagnostic / inspection script |
| check_intermediate_banks.py | One-off diagnostic / inspection script |
| check_mirzapur_spots.py | One-off diagnostic / inspection script |
| check_patna_reach_lookup.py | One-off diagnostic / inspection script |
| check_patna_s4_vs_s5.py | One-off diagnostic / inspection script |
| check_patna_zamania.py | One-off diagnostic / inspection script |
| check_station_anomaly.py | One-off diagnostic / inspection script |
| debug_patna_s3_polys.py | One-off diagnostic / inspection script |
| diagnose_patna_lb.py | One-off diagnostic / inspection script |
| diagnose_user_screenshot.py | One-off diagnostic / inspection script |
| find_exact_zamania_mouth.py | One-off diagnostic / inspection script |
| find_screenshot5_u_loop.py | One-off diagnostic / inspection script |
| find_south_channel_layer.py | One-off diagnostic / inspection script |
| find_u_loop_exact_fc.py | One-off diagnostic / inspection script |
| find_user_features.py | One-off diagnostic / inspection script |
| find_zamania_loop_bounds.py | One-off diagnostic / inspection script |
| inspect_all_5_spots.py | One-off diagnostic / inspection script |
| inspect_all_test_lb_rows.py | One-off diagnostic / inspection script |
| inspect_bridge_chords_and_fields.py | 1. Checks fields on Annual_Left_Banks and Annual_Right_Banks (confirming Is_Synthetic and Gap_Length_m). |
| inspect_false_positives.py | One-off diagnostic / inspection script |
| inspect_mirzapur_coords.py | One-off diagnostic / inspection script |
| inspect_patna_s4_s5_s6.py | One-off diagnostic / inspection script |
| inspect_patna_s5_coords.py | One-off diagnostic / inspection script |
| inspect_patna_steps.py | One-off diagnostic / inspection script |
| inspect_patna_west_north.py | One-off diagnostic / inspection script |
| inspect_poly0_holes.py | One-off diagnostic / inspection script |
| inspect_poly0_patna.py | One-off diagnostic / inspection script |
| inspect_reach_1000.py | One-off diagnostic / inspection script |
| inspect_screenshot5_popup_vertex.py | One-off diagnostic / inspection script |
| inspect_spots_detail.py | One-off diagnostic / inspection script |
| inspect_three_spots.py | One-off diagnostic / inspection script |
| inspect_user_two_issues.py | One-off diagnostic / inspection script |
| inspect_zamania_loop_coords.py | One-off diagnostic / inspection script |
| inspect_zamania_y_levels.py | One-off diagnostic / inspection script |
| list_intermediate_lines.py | One-off diagnostic / inspection script |
| locate_screenshot_spots.py | One-off diagnostic / inspection script |
| map_zamania_station.py | One-off diagnostic / inspection script |
| match_exact_views.py | One-off diagnostic / inspection script |
| measure_spots_summary.py | One-off diagnostic / inspection script |
| patna_polys_dist.py | One-off diagnostic / inspection script |
| patna_step_cross_sections.py | One-off diagnostic / inspection script |
| pinpoint_screenshot5_mouth.py | One-off diagnostic / inspection script |
| print_all_81_reaches.py | One-off diagnostic / inspection script |
| print_before_9890.py | One-off diagnostic / inspection script |
| print_lb_screenshot5.py | One-off diagnostic / inspection script |
| print_pts_screenshot5.py | One-off diagnostic / inspection script |
| print_screenshot5_c_rb.py | One-off diagnostic / inspection script |
| print_sub_coords.py | One-off diagnostic / inspection script |
| print_u_loop_descent.py | One-off diagnostic / inspection script |
| scan_all_rb_u_loops.py | One-off diagnostic / inspection script |
| scan_all_u_loops.py | One-off diagnostic / inspection script |
| scan_patna_reaches.py | One-off diagnostic / inspection script |
| scan_spikes.py | One-off diagnostic / inspection script |
| scan_water_deviations.py | Audits and scans river banklines for spatial deviations from reference water boundaries. |
| search_transcript.py | One-off diagnostic / inspection script |
| trace_lb_patna.py | One-off diagnostic / inspection script |
| trace_rb_patna.py | One-off diagnostic / inspection script |
| track_mokama_steps.py | One-off diagnostic / inspection script |

## Plotting & Visual Verification (15)

| File | Summary |
| :--- | :--- |
| generate_before_after_plots.py | One-off diagnostic / inspection script |
| generate_phase2_overlay_plots.py | Generates before vs after overlay comparison plots for the 5 user screenshot spots: |
| generate_verification_maps.py | Renders publication-quality verification maps comparing before and after |
| plot_all_rb_u_loops.py | One-off diagnostic / inspection script |
| plot_exact_user_spots.py | One-off diagnostic / inspection script |
| plot_patna_step5_analysis.py | One-off diagnostic / inspection script |
| plot_reordered_comparison.py | One-off diagnostic / inspection script |
| plot_screenshot4_exact.py | One-off diagnostic / inspection script |
| plot_screenshot5_exact.py | One-off diagnostic / inspection script |
| plot_screenshot_zoom_comparison.py | One-off diagnostic / inspection script |
| plot_three_spots.py | One-off diagnostic / inspection script |
| plot_zamania_indices.py | One-off diagnostic / inspection script |
| render_after_fix.py | One-off diagnostic / inspection script |
| render_screenshot_match.py | One-off diagnostic / inspection script |
| render_snapping_fix.py | One-off diagnostic / inspection script |

## Ad-Hoc Validation, Ablation & Experimental Scripts (37)

| File | Summary |
| :--- | :--- |
| cluster_all_u_loops.py | One-off diagnostic / inspection script |
| compare_pillar3_approaches.py | One-off diagnostic / inspection script |
| compare_prompts.py | One-off diagnostic / inspection script |
| compare_step8_step9.py | One-off diagnostic / inspection script |
| compute_counterfactual_ablation.py | Computes the counterfactual area and feature recovery if each pruning rule were removed on its own. |
| download_ganga_2014_corridor.py | Asynchronous background downloader for historical October 2014 Landsat 8 Collection 2 Level-2 |
| download_ganga_2022_landsat.py | Downloads pristine, 0% cloud cover Landsat 8 scenes for the Middle Ganga (Patna reach) |
| export_landsat_provenance.py | Extracts and exports exact spatial layers and summary tables detailing Landsat 8/9 |
| extract_ganga_2014_landsat.py | Dedicated extraction script for the 2014 Historical Landsat 8 baseline on the Ganga River. |
| extract_ganga_2022.py | Automated Pipeline for 2022 Ganga River Bankline Extraction. |
| recompute_clean_water_masks.py | Batch processor that recomputes clean binary water masks across all 88 cached |
| recompute_persistence_other_dates.py | Computes persistence from the OTHER dates ONLY (excluding 2022-10-15): |
| run_phase2_classification_validation.py | Executes the Phase 2 Scored Multi-Criteria Channel Classifier on Ganga 2022-10-15. |
| run_sensitivity_analysis.py | Performs sensitivity analysis on Ganga 2022 banklines: |
| run_true_marginal_ablation.py | Computes true marginal counterfactual ablation: |
| sample_and_evaluate_stratified.py | Performs stratified sampling across reaches and lateral distances for: |
| test_bridge_remedy.py | One-off diagnostic / inspection script |
| test_dimless_pruner.py | One-off diagnostic / inspection script |
| test_patna_bridging.py | One-off diagnostic / inspection script |
| test_patna_new_banks.py | One-off diagnostic / inspection script |
| test_patna_slice.py | One-off diagnostic / inspection script |
| test_proper_snapping.py | One-off diagnostic / inspection script |
| test_refined_pruner.py | One-off diagnostic / inspection script |
| test_refined_snapping.py | One-off diagnostic / inspection script |
| test_remedy_reach_1000.py | One-off diagnostic / inspection script |
| test_reorder_bridging.py | One-off diagnostic / inspection script |
| test_snapper_hypothesis.py | One-off diagnostic / inspection script |
| test_why_u_loop_kept.py | One-off diagnostic / inspection script |
| test_zamania_prune.py | One-off diagnostic / inspection script |
| validate_reaches_and_independent_dates.py | 1. Haridwar/Narora Canal Reach (Station 0-35 km and 385-425 km): |
| validate_updated_database.py | One-off diagnostic / inspection script |
| verify_all_fixes.py | One-off diagnostic / inspection script |
| verify_braid_aware_slice.py | Verifies the braid-aware slice_distributary_mouths on: |
| verify_ganga_patna_reach.py | Audits the regenerated 2022 banklines and intermediate polygons around Patna |
| verify_patna_new_coords.py | One-off diagnostic / inspection script |
| verify_screenshot_1.py | One-off diagnostic / inspection script |
| verify_step5_closing.py | One-off diagnostic / inspection script |

## Diagnostic Data & Config Artifacts (8)

| File | Summary |
| :--- | :--- |
| baseline_bankline_validation.csv | Diagnostic CSV export (columns: Reference_Water,Bank,Reach_Index,Station_Start_km,Station_End_km,Reach_Label,Cen) |
| prompt3_bankline_validation.csv | Diagnostic CSV export (columns: Reference_Water,Bank,Reach_Index,Station_Start_km,Station_End_km,Reach_Label,Cen) |
| prompt4_bankline_validation.csv | Diagnostic CSV export (columns: Reference_Water,Bank,Reach_Index,Station_Start_km,Station_End_km,Reach_Label,Cen) |
| scanner_config.json | Scanner configuration JSON for water deviation checks |
| stratified_validation_sample_results.csv | Diagnostic CSV export (columns: Orig_Feature_ID,Predicted_Class,Score,Ground_Truth_Label,Match,Reach,Dist_to_Axi) |
| topological_fix_bankline_validation.csv | Diagnostic CSV export (columns: Reference_Water,Bank,Reach_Index,Station_Start_km,Station_End_km,Reach_Label,Cen) |
| water_deviations_Step1_Raw_Water_Polygons_100m_20261029_233100.csv | Diagnostic CSV export (columns: Scan_Timestamp,Reference_Water,Threshold_m,Bank_Side,Feature_OID,Cluster_ID,Stat) |
| water_deviations_Step2_Reach_Span_Filtered_100m_20261029_232527.csv | Diagnostic CSV export (columns: Scan_Timestamp,Reference_Water,Threshold_m,Bank_Side,Feature_OID,Cluster_ID,Stat) |
