import pandas as pd
df = pd.read_csv('scripts/baseline_bankline_validation.csv')
df['Reach_Index_Num'] = pd.to_numeric(df['Reach_Index'], errors='coerce')
reaches = df[df['Reach_Index_Num'].notna()].copy()
reaches['Reach_Index'] = reaches['Reach_Index_Num'].astype(int)

s2 = reaches[reaches['Reference_Water'] == 'Step2_Reach_Span_Filtered'].copy()
lb = s2[s2['Bank'] == 'Left Bank']
rb = s2[s2['Bank'] == 'Right Bank']
m = pd.merge(lb, rb, on='Reach_Index', suffixes=('_LB', '_RB'))
m['Diff_LB_RB'] = m['Bank_Length_km_LB'] - m['Bank_Length_km_RB']
m['Ratio_LB_RB'] = m['Bank_Length_km_LB'] / m['Bank_Length_km_RB']

cols = ['Reach_Index', 'Station_Start_km_LB', 'Station_End_km_LB', 'Centerline_Length_km_LB', 
        'Bank_Length_km_LB', 'Bank_Length_km_RB', 'Bank_Centerline_Ratio_LB', 'Bank_Centerline_Ratio_RB',
        'Diff_LB_RB', 'Ratio_LB_RB']

print(f"{'Reach':<6} {'Station Range (km)':<20} {'CL (km)':<8} {'LB (km)':<9} {'RB (km)':<9} {'LB/CL':<7} {'RB/CL':<7} {'LB-RB (km)':<11} {'LB/RB':<7}")
print("-" * 88)
for idx, r in m.sort_values(by='Reach_Index').iterrows():
    st_range = f"{r['Station_Start_km_LB']:.1f} - {r['Station_End_km_LB']:.1f}"
    print(f"{r['Reach_Index']:<6} {st_range:<20} {r['Centerline_Length_km_LB']:<8.2f} {r['Bank_Length_km_LB']:<9.2f} {r['Bank_Length_km_RB']:<9.2f} {r['Bank_Centerline_Ratio_LB']:<7.2f} {r['Bank_Centerline_Ratio_RB']:<7.2f} {r['Diff_LB_RB']:<+11.2f} {r['Ratio_LB_RB']:<7.2f}")
