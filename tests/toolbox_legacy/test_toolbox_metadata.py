import unittest
import os
import xml.etree.ElementTree as ET

WORKSPACE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

EXPECTED_TOOLS = [
    "RiverBankChangeAnalysis",
    "CustomPeriodChangeCalculator",
    "BanklineMorphometricsCalculator",
    "ChannelDynamicsCalculator",
    "RiverMigrationForecaster",
    "RiverSummaryStatistics",
    "RiverBodyExtractor",
]

class TestToolboxMetadata(unittest.TestCase):
    def test_xml_metadata_files_exist_and_parse(self):
        xml_files = [
            "RiverAnalysisTools.pyt.xml",
            "RiverAnalysisTools.RiverBankChangeAnalysis.pyt.xml",
            "RiverAnalysisTools.CustomPeriodChangeCalculator.pyt.xml",
            "RiverAnalysisTools.BanklineMorphometricsCalculator.pyt.xml",
            "RiverAnalysisTools.ChannelDynamicsCalculator.pyt.xml",
            "RiverAnalysisTools.RiverMigrationForecaster.pyt.xml",
            "RiverAnalysisTools.RiverSummaryStatistics.pyt.xml",
            "RiverAnalysisTools.RiverBodyExtractor.pyt.xml",
        ]
        for xf in xml_files:
            xp = os.path.join(WORKSPACE_DIR, "toolbox", xf)
            self.assertTrue(os.path.exists(xp), f"Missing XML metadata file: {xf}")
            tree = ET.parse(xp)
            root = tree.getroot()
            self.assertEqual(root.tag, "metadata")
            if xf != "RiverAnalysisTools.pyt.xml":
                tool_el = root.find("tool")
                self.assertIsNotNone(tool_el, f"Missing <tool> tag in {xf}")
                params = tool_el.find("parameters")
                self.assertIsNotNone(params, f"Missing <parameters> in {xf}")
                for p in params.findall("param"):
                    dref = p.find("dialogReference")
                    self.assertIsNotNone(dref, f"Missing <dialogReference> for param {p.get('name')} in {xf}")
                    self.assertGreater(len(dref.text or ""), 10)

    def test_pyt_toolbox_structure_and_classes(self):
        pyt_path = os.path.join(WORKSPACE_DIR, "toolbox", "RiverAnalysisTools.pyt")
        self.assertTrue(os.path.exists(pyt_path), f"Missing {pyt_path}")
        with open(pyt_path, "r", encoding="utf-8") as f:
            code = f.read()

        self.assertIn('self.alias = "RiverAnalysisTools"', code)
        self.assertIn('class Toolbox(object):', code)
        for tool in EXPECTED_TOOLS:
            self.assertIn(f"class {tool}", code, f"Missing class {tool} in RiverAnalysisTools.pyt")

    def test_no_atbx_files_in_workspace_root(self):
        atbx_files = [f for f in os.listdir(WORKSPACE_DIR) if f.endswith(".atbx")]
        self.assertEqual(len(atbx_files), 0, f"Found deprecated .atbx files in root: {atbx_files}")

    def test_distribution_package_is_user_focused(self):
        import zipfile
        dist_zip = os.path.join(WORKSPACE_DIR, "dist", "RiverAnalysisTools_v2.0_Distribution.zip")
        self.assertTrue(os.path.exists(dist_zip), f"Missing distribution zip: {dist_zip}")
        
        with zipfile.ZipFile(dist_zip, "r") as zf:
            namelist = zf.namelist()
            self.assertGreater(len(namelist), 10)
            
            # Check for forbidden developer / legacy items
            forbidden_fragments = [
                "/test/", "/developer/", "/legacy/", "/benchmarks/",
                "package_release.py", "build_documentation.py", "update_toolbox_metadata.py",
                "convert_user_guide.py", ".gitignore", ".pyHistory", ".pyc"
            ]
            for name in namelist:
                for frag in forbidden_fragments:
                    self.assertNotIn(frag, name, f"Forbidden developer file found in distribution: {name}")

            # Check that key user files ARE present
            names_lower = [n.lower() for n in namelist]
            self.assertTrue(any("riveranalysistools.pyt" in n for n in names_lower))
            self.assertTrue(any("riveranalysistools_userguide_v2.pdf" in n for n in names_lower))
            self.assertTrue(any("sample_data/left_bank.shp" in n.replace("\\", "/") for n in names_lower))
            self.assertTrue(any("sample_data/right_bank.shp" in n.replace("\\", "/") for n in names_lower))
            self.assertTrue(any("readme.md" in n for n in names_lower))

if __name__ == "__main__":
    unittest.main()

