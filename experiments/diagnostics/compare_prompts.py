# -*- coding: utf-8 -*-
import csv, sys
sys.stdout.reconfigure(encoding='utf-8')

for name, path in [
    ('Baseline', 'scripts/baseline_bankline_validation.csv'),
    ('Prompt 3', 'scripts/prompt3_bankline_validation.csv'),
    ('Prompt 4', 'scripts/prompt4_bankline_validation.csv'),
]:
    print('=== ' + name + ' ===')
    with open(path, newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for r in reader:
            if 'OVERALL' in r.get('Reach_Label', ''):
                bank = r['Bank']
                ref = r['Reference_Water']
                n = r['N_Samples']
                p50 = r['P50_Dist_m']
                p90 = r['P90_Dist_m']
                p95 = r['P95_Dist_m']
                p99 = r['P99_Dist_m']
                mx = r['Max_Dist_m']
                p10 = r['Pct_LE_10m']
                p20 = r['Pct_LE_20m']
                p50_pct = r['Pct_LE_50m']
                p100_pct = r['Pct_LE_100m']
                gt100 = r['Bank_Len_GT_100m_km']
                gt400 = r['Bank_Len_GT_400m_km']
                islice = r['Interior_Cut_Len_km']
                blen = r['Bank_Length_km']
                print(f"  {bank} vs {ref}: N={n}, blen={blen}km, p50={p50}m, p90={p90}m, p95={p95}m, p99={p99}m, max={mx}m, <=10m={p10}%, <=20m={p20}%, <=50m={p50_pct}%, <=100m={p100_pct}%, >100m={gt100}km, >400m={gt400}km, slice={islice}km")
