import arcpy, re

gdb_int = r'C:\Attic\Projects\Spatial\RiverAnalysisTool\Ganga_Intermediates.gdb'
for fc_name in ['Ganga_2022_Left_Bank_DEM_Constrained', 'Step4b_Topographic_Barrier', 'Step9_Final_Smoothed_LB']:
    fc = gdb_int + '\\' + fc_name
    md = arcpy.metadata.Metadata(fc)
    xml = md.xml
    matches = re.findall(r'<Process ToolSource="([^"]*)" Date="([^"]*)" Time="([^"]*)">(.*?)</Process>', xml)
    print(f"\n=== {fc_name} (Total process steps: {len(matches)}) ===")
    for tool, d, t, cmd in matches[-4:]:
        tool_name = tool.split('\\')[-1]
        print(f"  {d} {t} | {tool_name:20s} | {cmd[:110]}")
