import pandas as pd
import numpy as np

df = pd.read_csv('outputs/tables/phase1_defect_detector_full_precision_master.csv')

# Perturb w and L by +/-5%
# That means w_branch in [0.95, 1.05], w_thread in [0.95, 1.05] -> Omega in [0.9048, 1.1053] * Omega
# Neck distance in [0.95, 1.05], L in [0.95, 1.05] -> eta in [0.9048, 1.1053] * eta

perturbations = [
    (0.95, 1.05, 0.95, 1.05), # max Omega, min eta
    (1.05, 0.95, 1.05, 0.95), # min Omega, max eta
    (0.95, 0.95, 0.95, 0.95), # uniform -5%
    (1.05, 1.05, 1.05, 1.05), # uniform +5%
]

kB_base = 4.0
omega_base = 0.250
eta_base = 0.150

results = []
for idx, r in df.iterrows():
    name = r['id']
    base_dec = r['final_rule_decision']
    rejoins = str(r['rejoins_mainstem']).strip().lower() in ['yes', 'true', '1']
    rd = float(r['rejoin_distance_m'])
    B = float(r['belt_width_B_m'])
    om_orig = float(r['width_ratio_omega'])
    et_orig = float(r['progress_ratio_eta'])
    
    # Margin to thresholds
    margin_omega = omega_base - om_orig # positive means below threshold (favors severance)
    margin_eta = eta_base - et_orig # positive means below threshold (favors severance)
    
    flips = 0
    perturbed_decs = []
    # Test grid of perturbations: w_br_factor in [0.95, 1.00, 1.05], w_th_factor in [0.95, 1.00, 1.05], L_factor in [0.95, 1.00, 1.05]
    for f_wbr in [0.95, 1.00, 1.05]:
        for f_wth in [0.95, 1.00, 1.05]:
            for f_L in [0.95, 1.00, 1.05]:
                for f_neck in [0.95, 1.00, 1.05]:
                    om_p = om_orig * (f_wbr / f_wth)
                    et_p = et_orig * (f_neck / f_L)
                    
                    rejoin_ok = rejoins and (rd <= kB_base * B)
                    sever = (not rejoin_ok) and (om_p <= omega_base) and (et_p < eta_base)
                    dec = 'SEVERED' if sever else 'PRESERVED'
                    if dec != base_dec:
                        flips += 1
                        perturbed_decs.append((om_p, et_p, dec))
                        
    tot_combos = 3 * 3 * 3 * 3 # 81
    stability_pct = (tot_combos - flips) / tot_combos * 100.0
    results.append({
        'id': name,
        'feature_name': r['feature_name'],
        'base_decision': base_dec,
        'omega_orig': om_orig,
        'omega_margin_to_0_25': round(margin_omega, 4),
        'omega_margin_to_0_175': round(0.175 - om_orig, 4),
        'eta_orig': et_orig,
        'eta_margin_to_0_15': round(margin_eta, 4),
        'perturb_flips_out_of_81': flips,
        'stability_pct': f"{stability_pct:.1f}%"
    })

df_res = pd.DataFrame(results)
print(df_res.to_string(index=False))
df_res.to_csv('outputs/tables/phase1_parameter_perturbation_stability.csv', index=False)
