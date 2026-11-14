# -*- coding: utf-8 -*-
import arcpy, json

gdb = r'c:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga.gdb'
fc = f'{gdb}/Ganga_2022_Classified_Water_Features'

with open('outputs/tables/tile_overlap_duplicates.json') as f:
    dups = json.load(f)

classes = {}
with arcpy.da.SearchCursor(fc, ['Orig_Feature_ID', 'CLASS', 'In_Bankline_Domain', 'Sub_Type']) as cur:
    for r in cur:
        classes[r[0]] = {'class': r[1], 'domain': r[2], 'sub_type': r[3]}

diff_class = []
diff_domain = []

for d in dups:
    o1, o2 = d['oid1'], d['oid2']
    c1 = classes.get(o1)
    c2 = classes.get(o2)
    if c1 and c2:
        if c1['class'] != c2['class']:
            diff_class.append((o1, o2, c1, c2, d['overlap_ratio']))
        if c1['domain'] != c2['domain']:
            diff_domain.append((o1, o2, c1, c2, d['overlap_ratio']))

print(f"Total duplicate pairs checked: {len(dups)}")
print(f"Pairs with different CLASS: {len(diff_class)}")
print(f"Pairs with different In_Bankline_Domain: {len(diff_domain)}")

if diff_class:
    print("\nSample of mismatched pairs:")
    for o1, o2, c1, c2, rat in diff_class[:10]:
        print(f"  OID {o1} ({c1['class']}, Dom={c1['domain']}) vs OID {o2} ({c2['class']}, Dom={c2['domain']}) | Overlap = {rat*100:.1f}%")
