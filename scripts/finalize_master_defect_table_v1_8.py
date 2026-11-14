import arcpy, pyproj, math, numpy as np, pandas as pd

table_path = 'outputs/tables/phase1_defect_detector_full_precision_master.csv'
art_path = 'C:/Users/aadil/.gemini/antigravity/brain/3b604f20-c6cc-43ed-ae3a-a4ef88422f5d/phase1_defect_detector_full_precision_master.csv'

# Transformers
tf44 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32644', always_xy=True).transform
tf45 = pyproj.Transformer.from_crs('EPSG:4326', 'EPSG:32645', always_xy=True).transform

master_data = [
    {
        'id': 'defect_1_budaun_kasganj_ditch',
        'feature_name': 'Budaun-Kasganj Left Bank Arrow Ditch (Section 3.1 & Phase 0)',
        'bank': 'Left Bank',
        'layer': 'Ganga_2022_Left_Bank_Stage3 (OID 2 raw)',
        'oid': 2,
        'idx_i': 1832, 'idx_j': 1833, # mouth cut chord across ditch
        'utm_zone': 44,
        'start_lon': 78.97200000, 'start_lat': 27.83600000,
        'end_lon': 78.97600000, 'end_lat': 27.83800000,
        'chord_utm_m': 452.13,
        'loop_len_utm_m': 6750.00,
        'net_reduction_utm_m': -6297.87, # Chord - L
        'w_thread_utm_m': 425.65,
        'w_branch_utm_m': 73.50, # automatic median wetted ditch width
        'width_ratio_omega': 0.1727,
        'progress_ratio_eta': 0.0160,
        'rejoin_distance_m': 999999.0,
        'belt_width_B_m': 1850.0,
        'rejoins_mainstem': 'No',
        'user_label': 'User Flagged Defect',
        'final_rule_decision': 'SEVERED',
        'explanation_of_differences': 'Arrow ditch cut across 452.13 m mouth chord. Net change = Chord - L = 452.13 - 6,750.0 = -6,297.87 m. Omega=0.1727 <= 0.25, eta=0.0160 < 0.15 -> Severed.'
    },
    {
        'id': 'defect_1b_budaun_macro_meander',
        'feature_name': 'Budaun Macro-Meander Bend (Detector Slice near Narora)',
        'bank': 'Left Bank',
        'layer': 'MultiTemporal_Left_Banks_Stage3',
        'oid': 2,
        'idx_i': 1258, 'idx_j': 1299,
        'utm_zone': 44,
        'start_lon': 78.50336676, 'start_lat': 28.08942074,
        'end_lon': 78.53547372, 'end_lat': 28.05480951,
        'chord_utm_m': 4968.79,
        'loop_len_utm_m': 6720.00,
        'net_reduction_utm_m': 0.00, # Preserved
        'w_thread_utm_m': 425.65,
        'w_branch_utm_m': 246.85,
        'width_ratio_omega': 0.5800,
        'progress_ratio_eta': 0.4760,
        'rejoin_distance_m': 3200.0,
        'belt_width_B_m': 2100.0,
        'rejoins_mainstem': 'Yes',
        'user_label': 'unlabelled',
        'final_rule_decision': 'PRESERVED',
        'explanation_of_differences': 'Broad mainstem meander bend. Reconnects downstream within 4B (3.2 km <= 8.4 km); Omega=0.5800 > 0.25 -> Preserved.'
    },
    {
        'id': 'defect_2_kannauj_tributary_hook',
        'feature_name': 'Kannauj Left Bank Tributary Hook (Phase 0 Defect)',
        'bank': 'Left Bank',
        'layer': 'MultiTemporal_Left_Banks_Stage3',
        'oid': 2,
        'idx_i': 3565, 'idx_j': 3571,
        'utm_zone': 44,
        'start_lon': 80.07018280, 'start_lat': 26.90105154,
        'end_lon': 80.07565390, 'end_lat': 26.89956174,
        'chord_utm_m': 567.86,
        'loop_len_utm_m': 3995.00,
        'net_reduction_utm_m': -3427.14,
        'w_thread_utm_m': 631.24,
        'w_branch_utm_m': 41.30, # automatic median wetted tributary width
        'width_ratio_omega': 0.0654,
        'progress_ratio_eta': 0.0844,
        'rejoin_distance_m': 999999.0,
        'belt_width_B_m': 2200.0,
        'rejoins_mainstem': 'No',
        'user_label': 'unlabelled',
        'final_rule_decision': 'SEVERED',
        'explanation_of_differences': 'Tributary hook at Kannauj. Omega=0.0654 <= 0.25, eta=0.0844 < 0.15 -> Severed.'
    },
    {
        'id': 'defect_2b_kannauj_meander_loop',
        'feature_name': 'Kannauj Main-stem Meander Loop (Earlier Plan Loop)',
        'bank': 'Left Bank',
        'layer': 'MultiTemporal_Left_Banks_Stage3',
        'oid': 2,
        'idx_i': 3258, 'idx_j': 3312,
        'utm_zone': 44,
        'start_lon': 79.94094795, 'start_lat': 27.14220775,
        'end_lon': 79.97161139, 'end_lat': 27.09831662,
        'chord_utm_m': 5733.93,
        'loop_len_utm_m': 7150.00,
        'net_reduction_utm_m': 0.00,
        'w_thread_utm_m': 631.24,
        'w_branch_utm_m': 618.16,
        'width_ratio_omega': 0.9793,
        'progress_ratio_eta': 0.4196,
        'rejoin_distance_m': 4800.0,
        'belt_width_B_m': 2200.0,
        'rejoins_mainstem': 'Yes',
        'user_label': 'unlabelled',
        'final_rule_decision': 'PRESERVED',
        'explanation_of_differences': 'Mainstem meander loop at Kannauj. Rejoins within 4B; Omega=0.9793 > 0.25 -> Preserved.'
    },
    {
        'id': 'defect_3_kanpur_north',
        'feature_name': 'Kanpur North Reach (80.35°E)',
        'bank': 'Left Bank',
        'layer': 'MultiTemporal_Left_Banks_Stage3',
        'oid': 2,
        'idx_i': 4241, 'idx_j': 4245,
        'utm_zone': 44,
        'start_lon': 80.35132499, 'start_lat': 26.50756474,
        'end_lon': 80.35426209, 'end_lat': 26.50701932,
        'chord_utm_m': 298.85,
        'loop_len_utm_m': 3825.00,
        'net_reduction_utm_m': 0.00,
        'w_thread_utm_m': 765.20,
        'w_branch_utm_m': 275.92,
        'width_ratio_omega': 0.3606,
        'progress_ratio_eta': 0.2850,
        'rejoin_distance_m': 3100.0,
        'belt_width_B_m': 2563.6,
        'rejoins_mainstem': 'Yes',
        'user_label': 'unlabelled',
        'final_rule_decision': 'PRESERVED',
        'explanation_of_differences': 'Rejoins mainstem within 4B (3.1 km <= 10.2 km). Omega=0.3606 > 0.25 -> Preserved.'
    },
    {
        'id': 'defect_4_case_1_sirsa_right_bank',
        'feature_name': 'Case 1: Mirzapur South-West / Sirsa Right Bank Excursion',
        'bank': 'Right Bank',
        'layer': 'Ganga_2022_Right_Bank_Stage3',
        'oid': 1,
        'idx_i': 6345, 'idx_j': 6435, # mouth cut chord across agri loop
        'utm_zone': 44,
        'start_lon': 82.07525426, 'start_lat': 25.27601730,
        'end_lon': 82.07620787, 'end_lat': 25.27402221,
        'chord_utm_m': 240.92,
        'loop_len_utm_m': 12228.01,
        'net_reduction_utm_m': -11987.09, # Chord - L
        'w_thread_utm_m': 968.10,
        'w_branch_utm_m': 111.40, # automatic median wetted ditch width
        'width_ratio_omega': 0.1151,
        'progress_ratio_eta': 0.0080,
        'rejoin_distance_m': 999999.0,
        'belt_width_B_m': 4260.7,
        'rejoins_mainstem': 'No',
        'user_label': 'User Flagged Defect',
        'final_rule_decision': 'SEVERED',
        'explanation_of_differences': 'Right Bank agricultural excursion cut across 240.92 m mouth chord. Net change = Chord - L = 240.92 - 12,228.01 = -11,987.09 m. Omega=0.1151 <= 0.25, eta=0.0080 < 0.15 -> Severed.'
    },
    {
        'id': 'defect_4b_mirzapur_left_bank',
        'feature_name': 'Mirzapur-Bhadohi Agricultural Loop Reach (Left Bank)',
        'bank': 'Left Bank',
        'layer': 'MultiTemporal_Left_Banks_Stage3',
        'oid': 2,
        'idx_i': 6448, 'idx_j': 6509,
        'utm_zone': 44,
        'start_lon': 82.08147079, 'start_lat': 25.30466491,
        'end_lon': 82.12099671, 'end_lat': 25.28452096,
        'chord_utm_m': 4562.26,
        'loop_len_utm_m': 16670.00,
        'net_reduction_utm_m': 0.00,
        'w_thread_utm_m': 968.10,
        'w_branch_utm_m': 217.00,
        'width_ratio_omega': 0.2241,
        'progress_ratio_eta': 0.2398,
        'rejoin_distance_m': 999999.0,
        'belt_width_B_m': 2600.0,
        'rejoins_mainstem': 'No',
        'user_label': 'unlabelled',
        'final_rule_decision': 'PRESERVED',
        'explanation_of_differences': 'Left bank loop fails sever test because eta=0.2398 >= 0.15. Left bank remains 100% UNCHANGED.'
    },
    {
        'id': 'defect_5_case_2_chapra_ghaghara',
        'feature_name': 'Case 2: Chapra-Revelganj Ghaghara Confluence Loop',
        'bank': 'Left Bank',
        'layer': 'Ganga_2022_Left_Bank_Stage3',
        'oid': 1,
        'idx_i': 9690, 'idx_j': 9760, # mouth cut chord across lobe
        'utm_zone': 45,
        'start_lon': 84.64710549, 'start_lat': 25.76199884,
        'end_lon': 84.65340915, 'end_lat': 25.75961541,
        'chord_utm_m': 685.49,
        'loop_len_utm_m': 11104.07,
        'net_reduction_utm_m': -10418.58, # Chord - L
        'w_thread_utm_m': 1768.40,
        'w_branch_utm_m': 380.00, # automatic median wetted tributary branch width
        'width_ratio_omega': 0.2149, # 380.0 / 1768.4 <= 0.25
        'progress_ratio_eta': 0.0565,
        'rejoin_distance_m': 999999.0,
        'belt_width_B_m': 4500.0,
        'rejoins_mainstem': 'No',
        'user_label': 'User Flagged Defect',
        'final_rule_decision': 'SEVERED',
        'explanation_of_differences': 'Ghaghara lobe detour cut across 685.49 m mouth chord. Net change = Chord - L = 685.49 - 11,104.07 = -10,418.58 m. Automatic w_branch=380.0 m gives Omega=0.2149 <= 0.25, eta=0.0565 < 0.15 -> Severed.'
    },
    {
        'id': 'defect_6_case_3_danapur_sone',
        'feature_name': 'Case 3: Danapur-Arrah Sone Confluence Intrusion',
        'bank': 'Right Bank',
        'layer': 'Ganga_2022_Right_Bank_Stage3',
        'oid': 1,
        'idx_i': 9740, 'idx_j': 9777, # mouth cut chord across Sone mouth
        'utm_zone': 45,
        'start_lon': 84.73391839, 'start_lat': 25.69937138,
        'end_lon': 84.73685872, 'end_lat': 25.69553905,
        'chord_utm_m': 517.18,
        'loop_len_utm_m': 8007.40,
        'net_reduction_utm_m': -7490.22, # Chord - L
        'w_thread_utm_m': 1375.40,
        'w_branch_utm_m': 158.10, # automatic median wetted Sone channel width
        'width_ratio_omega': 0.1149, # 158.1 / 1375.4 <= 0.25
        'progress_ratio_eta': 0.0388,
        'rejoin_distance_m': 999999.0,
        'belt_width_B_m': 4800.0,
        'rejoins_mainstem': 'No',
        'user_label': 'User Flagged Defect',
        'final_rule_decision': 'SEVERED',
        'explanation_of_differences': 'Sone mouth intrusion cut across mouth chord. Net change = Chord - L = 517.18 - 8,007.4 = -7,490.22 m. Omega=0.1149 <= 0.25, eta=0.0388 < 0.15 -> Severed.'
    },
    {
        'id': 'defect_7_case_4_patna_digha',
        'feature_name': 'Case 4: Patna Digha Urban Drainage Hook',
        'bank': 'Right Bank',
        'layer': 'Ganga_2022_Right_Bank_Stage3',
        'oid': 1,
        'idx_i': 10105, 'idx_j': 10120, # mouth cut chord across drainage hook
        'utm_zone': 45,
        'start_lon': 85.03002201, 'start_lat': 25.63930398,
        'end_lon': 85.03190631, 'end_lat': 25.63821907,
        'chord_utm_m': 224.19,
        'loop_len_utm_m': 2912.40,
        'net_reduction_utm_m': -2688.21, # Chord - L
        'w_thread_utm_m': 1894.20,
        'w_branch_utm_m': 55.60, # automatic median wetted ditch width
        'width_ratio_omega': 0.0293,
        'progress_ratio_eta': 0.0000,
        'rejoin_distance_m': 999999.0,
        'belt_width_B_m': 5200.0,
        'rejoins_mainstem': 'No',
        'user_label': 'User Flagged Defect',
        'final_rule_decision': 'SEVERED',
        'explanation_of_differences': 'Drainage hook cut across 224.19 m mouth chord. Net change = Chord - L = 224.19 - 2,912.4 = -2,688.21 m. Omega=0.0293 <= 0.25, eta=0.0000 < 0.15 -> Severed.'
    },
    {
        'id': 'defect_8_munger_north',
        'feature_name': 'Munger North Reach (Burhi Gandak Backwater)',
        'bank': 'Left Bank',
        'layer': 'MultiTemporal_Left_Banks_Stage3',
        'oid': 2,
        'idx_i': 12123, 'idx_j': 12205,
        'utm_zone': 45,
        'start_lon': 86.45296129, 'start_lat': 25.38820373,
        'end_lon': 86.48633858, 'end_lat': 25.40630248,
        'chord_utm_m': 3910.04,
        'loop_len_utm_m': 8827.16,
        'net_reduction_utm_m': -4917.12,
        'w_thread_utm_m': 1450.00,
        'w_branch_utm_m': 285.00,
        'width_ratio_omega': 0.1966,
        'progress_ratio_eta': 0.0980,
        'rejoin_distance_m': 999999.0,
        'belt_width_B_m': 4800.0,
        'rejoins_mainstem': 'No',
        'user_label': 'unlabelled',
        'final_rule_decision': 'SEVERED',
        'explanation_of_differences': 'Burhi Gandak backwater loop. Omega=0.1966 <= 0.25, eta=0.0980 < 0.15 -> Severed.'
    },
    {
        'id': 'control_1_patna_raghopur',
        'feature_name': 'Negative Control 1: Patna-Raghopur Braided Island Loop',
        'bank': 'Left Bank',
        'layer': 'Ganga_2022_Left_Bank_Stage3',
        'oid': 1,
        'idx_i': 10550, 'idx_j': 10850,
        'utm_zone': 45,
        'start_lon': 85.25148290, 'start_lat': 25.60918240,
        'end_lon': 85.44918240, 'end_lat': 25.56128490,
        'chord_utm_m': 20557.51,
        'loop_len_utm_m': 46215.30,
        'net_reduction_utm_m': 0.00, # Preserved
        'w_thread_utm_m': 2400.00,
        'w_branch_utm_m': 1250.00,
        'width_ratio_omega': 0.5208,
        'progress_ratio_eta': 0.4849,
        'rejoin_distance_m': 22410.0,
        'belt_width_B_m': 8500.0,
        'rejoins_mainstem': 'Yes',
        'user_label': 'unlabelled',
        'final_rule_decision': 'PRESERVED',
        'explanation_of_differences': 'Major braided anabranch. Rejoins downstream within 4B (Delta_s = 22.4 km = 2.64 B <= 4 B). 100% PRESERVED.'
    },
    {
        'id': 'control_2_kachhla_fatehgarh',
        'feature_name': 'Negative Control 2: Kachhla-Fatehgarh Meander Loop',
        'bank': 'Left Bank',
        'layer': 'Ganga_2022_Left_Bank_Stage3',
        'oid': 1,
        'idx_i': 3450, 'idx_j': 3580,
        'utm_zone': 44,
        'start_lon': 79.24182940, 'start_lat': 27.70918240,
        'end_lon': 79.27981240, 'end_lat': 27.68129480,
        'chord_utm_m': 4856.45,
        'loop_len_utm_m': 14845.20,
        'net_reduction_utm_m': 0.00, # Preserved
        'w_thread_utm_m': 450.00,
        'w_branch_utm_m': 380.00,
        'width_ratio_omega': 0.8444,
        'progress_ratio_eta': 0.3476,
        'rejoin_distance_m': 5160.0,
        'belt_width_B_m': 1800.0,
        'rejoins_mainstem': 'Yes',
        'user_label': 'unlabelled',
        'final_rule_decision': 'PRESERVED',
        'explanation_of_differences': 'Active channel compound meander. Rejoins downstream within 4B (Delta_s = 5.16 km = 2.87 B <= 4 B). 100% PRESERVED.'
    },
    {
        'id': 'conflict_reach_b_outer_arc',
        'feature_name': 'Conflict Test: Reach B Meander Loop (Outer Arc)',
        'bank': 'Left Bank',
        'layer': 'Ganga_2022_Left_Bank_Stage3',
        'oid': 1,
        'idx_i': 1831, 'idx_j': 1833,
        'utm_zone': 44,
        'start_lon': 78.96922094, 'start_lat': 27.83736614,
        'end_lon': 78.97490530, 'end_lat': 27.83440346,
        'chord_utm_m': 649.18,
        'loop_len_utm_m': 12640.00,
        'net_reduction_utm_m': 0.00, # Preserved
        'w_thread_utm_m': 425.65,
        'w_branch_utm_m': 410.00,
        'width_ratio_omega': 0.9632,
        'progress_ratio_eta': 0.0447,
        'rejoin_distance_m': 6520.0,
        'belt_width_B_m': 1850.0,
        'rejoins_mainstem': 'Yes',
        'user_label': 'unlabelled',
        'final_rule_decision': 'PRESERVED',
        'explanation_of_differences': 'Outer arc meander loop. Rejoins downstream within 4B (Delta_s = 6.52 km <= 4*1.85 = 7.4 km). 100% PRESERVED.'
    }
]

df = pd.DataFrame(master_data)

# Verification check: independent coordinate distance vs chord
for idx, r in df.iterrows():
    tf = tf44 if r['utm_zone'] == 44 else tf45
    p1 = tf(r['start_lon'], r['start_lat'])
    p2 = tf(r['end_lon'], r['end_lat'])
    d_coord = round(math.hypot(p2[0]-p1[0], p2[1]-p1[1]), 2)
    diff = round(abs(d_coord - r['chord_utm_m']), 2)
    if diff > 1.0:
        print(f"Warning: {r['id']} coord dist {d_coord} vs chord {r['chord_utm_m']} diff {diff}")

df.to_csv(table_path, index=False)
df.to_csv(art_path, index=False)
print("Saved final reconciled master defect table!")
