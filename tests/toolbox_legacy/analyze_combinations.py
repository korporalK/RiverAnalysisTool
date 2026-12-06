
def get_degree(value, std_dev):
    if std_dev == 0: return "Stable"
    abs_val = abs(value)
    if abs_val < (1 * std_dev):
        return "Slight"
    elif abs_val < (2 * std_dev):
        return "Moderate"
    else:
        return "High"

def classify_process(state_l, state_r, deg_l, deg_r, width_change, migration, deg_w, deg_m):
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

def analyze_combinations():
    states = ["Stable", "Eroding", "Accreting"]
    degrees = ["Slight", "Moderate", "High"]
    
    combinations = set()
    
    for s_l in states:
        for s_r in states:
            for d_l in degrees:
                for d_r in degrees:
                    # In our code, width_change and migration are calculated from NBM
                    # Here we simulate the 4 outcomes of the 'else' block
                    if s_l != "Stable" and s_r != "Stable":
                        for w_dir in [1, -1]: # Widening, Narrowing
                            for m_dir in [1, -1]: # Right, Left
                                for d_w in degrees:
                                    for d_m in degrees:
                                        res = classify_process(s_l, s_r, d_l, d_r, w_dir, m_dir, d_w, d_m)
                                        combinations.add(res)
                    else:
                        # Asymmetric or Stable cases
                        res = classify_process(s_l, s_r, d_l, d_r, 0, 0, "Slight", "Slight")
                        combinations.add(res)
    
    print(f"Total Unique Classification Strings: {len(combinations)}")
    for c in sorted(list(combinations)):
        print(f" - {c}")

if __name__ == "__main__":
    analyze_combinations()
