# -*- coding: utf-8 -*-
import json

with open('outputs/tables/top30_belt_interior_main_river_failing_two_end.json') as f:
    d = json.load(f)

gt1200 = [x for x in d if x['outlet_gap_m'] > 1200.0 or x['inlet_gap_m'] > 1200.0]
gt800 = [x for x in d if x['outlet_gap_m'] > 800.0 or x['inlet_gap_m'] > 800.0]
gt500 = [x for x in d if x['outlet_gap_m'] > 500.0 or x['inlet_gap_m'] > 500.0]

print("Gaps of the 30 belt-interior features:")
print(f"Total in list: {len(d)}")
print(f"Gap > 1200 m: {len(gt1200)}")
print(f"Gap > 800 m:  {len(gt800)}")
print(f"Gap > 500 m:  {len(gt500)}")

print("\nDetailed list:")
for i, x in enumerate(d):
    oid = x['oid']
    area = x['area_ha']
    inlet = x['inlet_gap_m']
    outlet = x['outlet_gap_m']
    st = x['station_km']
    print(f"{i+1:2d} | OID {oid:<5} | St {st:6.1f} km | Area {area:6.2f} ha | Inlet Gap {inlet:6.1f} m | Outlet Gap {outlet:6.1f} m")
