# -*- coding: utf-8 -*-
"""
tests/test_docs_site_build.py
=============================
Verifies the pure-Python Esri Calcite / ArcGIS Pro documentation site build
(`scripts/build_docs_site.py`), ensuring:
  - All 16 expected HTML pages and static assets build cleanly into `tmp_path`
  - Zero broken internal links, images, stylesheets, scripts, or fragment anchors
  - All 7 tools and all 121 parameters from `RiverAnalysisTools*.pyt.xml` are rendered
  - Changelog and Shared Global River Corpus Server roadmap content are present
  - Live benchmark numbers from `docs/benchmarks/v1_after_results.json` are rendered
  - `assets/search-index.json` is valid JSON indexing all pages & all 121 parameters
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Set, Tuple

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts" / "dev"))

import build_docs_site as docs_builder  # noqa: E402

EXPECTED_PAGES = [
    "index.html",
    "getting-started.html",
    "workflow.html",
    "river-config.html",
    "tools/index.html",
    "tools/1-1-river-body-extractor.html",
    "tools/2-1-river-bank-change-analysis.html",
    "tools/2-2-custom-period-change-calculator.html",
    "tools/2-3-bankline-morphometrics-calculator.html",
    "tools/2-4-channel-dynamics-calculator.html",
    "tools/2-5-planform-budget-analyzer.html",
    "tools/3-1-river-migration-forecaster.html",
    "tools/3-2-anomaly-poi-detector.html",
    "tools/3-2-river-summary-statistics.html",
    "cli-and-python.html",
    "ai-agents.html",
    "examples-and-benchmarks.html",
    "roadmap.html",
    "changelog.html",
    "attribution-and-license.html",
    "support-and-issues.html",
]


class _LinkAndIdExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: List[str] = []
        self.srcs: List[str] = []
        self.ids: Set[str] = set()

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if attr_map.get("id"):
            self.ids.add(str(attr_map["id"]))
        if tag in ("a", "link") and attr_map.get("href"):
            self.hrefs.append(str(attr_map["href"]))
        if tag in ("img", "script") and attr_map.get("src"):
            self.srcs.append(str(attr_map["src"]))


@pytest.fixture(scope="module")
def built_site(tmp_path_factory: pytest.TempPathFactory) -> Tuple[Path, Dict]:
    out_dir = tmp_path_factory.mktemp("calcite_docs_site")
    summary = docs_builder.build_site(out_dir, repo_root=REPO_ROOT)
    return out_dir, summary


def test_all_expected_pages_and_assets_exist(built_site: Tuple[Path, Dict]) -> None:
    out_dir, summary = built_site
    assert summary["tools_count"] == 9
    assert summary["params_count"] == 142
    assert summary["images_copied"] >= 10

    for rel in EXPECTED_PAGES:
        p = out_dir / rel
        assert p.is_file(), f"Missing expected HTML page: {rel}"
        assert p.stat().st_size > 1000, f"Unexpectedly small HTML page: {rel}"

    assert (out_dir / ".nojekyll").is_file()
    assert (out_dir / "assets/css/calcite-docs.css").is_file()
    assert (out_dir / "assets/js/calcite-docs.js").is_file()
    assert (out_dir / "assets/search-index.json").is_file()


def test_zero_broken_internal_links_images_and_anchors(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    page_ids: Dict[Path, Set[str]] = {}
    page_parsers: Dict[Path, _LinkAndIdExtractor] = {}

    for html_file in out_dir.rglob("*.html"):
        parser = _LinkAndIdExtractor()
        parser.feed(html_file.read_text(encoding="utf-8"))
        page_ids[html_file.resolve()] = parser.ids
        page_parsers[html_file.resolve()] = parser

    broken: List[str] = []
    for html_file, parser in page_parsers.items():
        for src in parser.srcs:
            if src.startswith(("http://", "https://", "data:")):
                continue
            target = (html_file.parent / src).resolve()
            if not target.is_file():
                broken.append(f"{html_file.relative_to(out_dir)} -> missing src: {src}")

        for href in parser.hrefs:
            if href.startswith(("http://", "https://", "mailto:", "javascript:")):
                continue
            path_part, _, frag = href.partition("#")
            target = html_file if not path_part else (html_file.parent / path_part).resolve()
            if not target.is_file():
                broken.append(f"{html_file.relative_to(out_dir)} -> missing href: {href}")
                continue
            if frag and target in page_ids and frag not in page_ids[target]:
                broken.append(f"{html_file.relative_to(out_dir)} -> missing anchor #{frag} in {target.name}")

    assert not broken, "Broken internal references found:\n" + "\n".join(broken)


def test_all_7_tools_and_121_parameters_rendered(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    tool_xml_files = sorted((REPO_ROOT / "toolbox").glob("RiverAnalysisTools.*.pyt.xml"))
    assert len(tool_xml_files) == 9

    rendered_param_count = 0
    for xml_path in tool_xml_files:
        root = ET.parse(xml_path).getroot()
        tool_el = root.find("tool")
        assert tool_el is not None
        class_name = tool_el.attrib["name"]
        params = [p.attrib["name"] for p in tool_el.findall("./parameters/param")]
        rendered_param_count += len(params)

        # Find matching tool page
        matches = [p for p in (out_dir / "tools").glob("*.html") if class_name in p.read_text(encoding="utf-8")]
        assert len(matches) == 1, f"Expected 1 tool page for {class_name}, found {len(matches)}"
        content = matches[0].read_text(encoding="utf-8")

        # Verify authentic ArcGIS Pro GP tool layout sections
        for section_id in ('id="summary"', 'id="usage"', 'id="parameters"', 'id="environments"', 'id="syntax"', 'id="code-samples"'):
            assert section_id in content, f"{matches[0].name} missing section {section_id}"

        # Verify every single parameter anchor is rendered
        for pname in params:
            assert f'id="param-{pname}"' in content, f"{matches[0].name} missing parameter {pname}"

    assert rendered_param_count == 142


def test_changelog_roadmap_and_benchmarks_content(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    ver = docs_builder._read_package_version()

    changelog_html = (out_dir / "changelog.html").read_text(encoding="utf-8")
    assert "[Unreleased]" in changelog_html
    assert f"[{ver}]" in changelog_html
    assert "Zero-ArcPy Open-Source Python Library" in changelog_html

    index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert f"v{ver}" in index_html
    init_path = REPO_ROOT / "src" / "river_analysis" / "__init__.py"
    init_text = init_path.read_text(encoding="utf-8")
    assert f'__version__ = "{ver}"' in init_text or "__version__ = _resolve_version()" in init_text
    if "__version__ = _resolve_version()" in init_text:
        import ast

        tree = ast.parse(init_text)
        fn_node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_resolve_version")
        ns: Dict[str, object] = {"__file__": str(init_path)}
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), str(init_path), "exec"), ns)
        assert ns["_resolve_version"]() == ver  # type: ignore[operator]
    cff_text = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert f'version: "{ver}"' in cff_text

    roadmap_html = (out_dir / "roadmap.html").read_text(encoding="utf-8")
    assert "Shared Global River Corpus Server" in roadmap_html
    assert "Never Re-Process the Same River-Year" in roadmap_html

    benchmarks_html = (out_dir / "examples-and-benchmarks.html").read_text(encoding="utf-8")
    after_data = json.loads((REPO_ROOT / "docs/benchmarks/v1_after_results.json").read_text(encoding="utf-8"))
    gh_cov = str(after_data["part3"]["ghaghra_ayodhya"]["cqr_empirical_cov95_pct"])
    gh_rmse = f"{after_data['part3']['ghaghra_ayodhya']['histgbr_centerline_rmse_m']:.2f}"
    assert gh_cov in benchmarks_html
    assert gh_rmse in benchmarks_html
    assert "Known Limitations" in benchmarks_html


def test_search_index_valid_and_complete(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    raw = (out_dir / "assets/search-index.json").read_text(encoding="utf-8")
    entries = json.loads(raw)
    assert isinstance(entries, list)

    page_entries = [e for e in entries if e["kind"] == "page"]
    param_entries = [e for e in entries if e["kind"] == "parameter"]

    assert len(page_entries) == len(EXPECTED_PAGES)
    assert len(param_entries) == 142

    for e in entries:
        assert e.get("title") and e.get("url")
        url_path = e["url"].split("#", 1)[0]
        assert (out_dir / url_path).is_file(), f"Search index URL missing: {e['url']}"


def test_no_emojis_and_no_self_referential_xml_links(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    for html_file in out_dir.rglob("*.html"):
        text = html_file.read_text(encoding="utf-8")
        assert "&#128269;" not in text
        assert "rat-online-doc" not in text
        for ch in text:
            cp = ord(ch)
            assert not (0x1F300 <= cp <= 0x1FAFF), f"Emoji character U+{cp:X} found in {html_file.name}"


def test_xml_files_contain_anchored_online_doc_links() -> None:
    slug_map = {
        "RiverBodyExtractor": "1-1-river-body-extractor",
        "RiverBankChangeAnalysis": "2-1-river-bank-change-analysis",
        "CustomPeriodChangeCalculator": "2-2-custom-period-change-calculator",
        "BanklineMorphometricsCalculator": "2-3-bankline-morphometrics-calculator",
        "ChannelDynamicsCalculator": "2-4-channel-dynamics-calculator",
        "PlanformBudgetAnalyzer": "2-5-planform-budget-analyzer",
        "RiverMigrationForecaster": "3-1-river-migration-forecaster",
        "AnomalyPOIDetector": "3-2-anomaly-poi-detector",
        "RiverSummaryStatistics": "3-2-river-summary-statistics",
    }
    total_checked = 0
    for xml_path in sorted((REPO_ROOT / "toolbox").glob("RiverAnalysisTools.*.pyt.xml")):
        root = ET.parse(xml_path).getroot()
        tool_el = root.find("tool")
        assert tool_el is not None
        cname = tool_el.attrib["name"]
        expected_url = f"https://korporalk.github.io/RiverAnalysisTool/tools/{slug_map[cname]}.html"
        summary_txt = tool_el.findtext("summary") or ""
        assert expected_url in summary_txt, f"Missing summary doc link in {xml_path.name}"
        for pel in tool_el.findall("./parameters/param"):
            pname = pel.attrib["name"]
            expected_anchor = f"{expected_url}#param-{pname}"
            dref = pel.findtext("dialogReference") or ""
            cref = pel.findtext("commandReference") or ""
            assert expected_anchor in dref, f"Missing dialogReference anchor for {cname}.{pname}"
            assert expected_anchor in cref, f"Missing commandReference anchor for {cname}.{pname}"
            total_checked += 1
    assert total_checked == 142


def test_responsive_full_width_layout_and_new_pages(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    css_text = (out_dir / "assets/css/calcite-docs.css").read_text(encoding="utf-8")
    assert "max-width: 1020px" not in css_text
    assert "@media (max-width: 1180px)" in css_text
    assert "@media (max-width: 680px)" in css_text

    index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert 'class="brand-svg"' in index_html
    assert 'class="mobile-toc"' in index_html
    assert 'class="mermaid"' in index_html

    wf_html = (out_dir / "workflow.html").read_text(encoding="utf-8")
    assert 'class="mermaid"' in wf_html
    assert "9-Step Extraction Workflow" in wf_html

    rm_html = (out_dir / "roadmap.html").read_text(encoding="utf-8")
    assert 'class="mermaid"' in rm_html

    attr_html = (out_dir / "attribution-and-license.html").read_text(encoding="utf-8")
    assert "AGPL-3.0" in attr_html
    assert "CC BY-SA 4.0" in attr_html
    for doc_name, content in (
        ("attribution-and-license.html", attr_html),
        ("NOTICE", (REPO_ROOT / "NOTICE").read_text(encoding="utf-8")),
    ):
        assert "Aadil Hamid Ganie" in content, f"Missing Aadil Hamid Ganie in {doc_name}"
        assert "Raihan Ahmad Khan" in content, f"Missing Raihan Ahmad Khan in {doc_name}"
        assert content.index("Aadil Hamid Ganie") < content.index("Raihan Ahmad Khan"), (
            f"Expected Aadil Hamid Ganie before Raihan Ahmad Khan in {doc_name}"
        )

    cff_text = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert "given-names: Aadil Hamid" in cff_text and "family-names: Ganie" in cff_text
    assert "given-names: Raihan Ahmad" in cff_text and "family-names: Khan" in cff_text
    assert cff_text.index("family-names: Ganie") < cff_text.index("family-names: Khan")


def test_calcite_icons_and_issue_reporting_everywhere(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    for icon_name in ("github", "search", "moon", "brightness", "debug", "hamburger"):
        assert f'data-icon="{icon_name}"' in index_html, f"Missing {icon_name} SVG icon on index.html"

    sup_html = (out_dir / "support-and-issues.html").read_text(encoding="utf-8")
    for tpl in (
        "bug_report.yml",
        "feature_request.yml",
        "documentation_or_data_issue.yml",
        "scientific_question.yml",
        "downstream_modification.yml",
    ):
        assert tpl in sup_html, f"Missing issue template link {tpl} on support-and-issues.html"
    assert "GpMessages/" in sup_html
    assert "river-analysis doctor" in sup_html

    for xml_path in sorted((REPO_ROOT / "toolbox").glob("RiverAnalysisTools.*.pyt.xml")):
        root = ET.parse(xml_path).getroot()
        tool_el = root.find("tool")
        assert tool_el is not None
        cname = tool_el.attrib["name"]
        summary_txt = tool_el.findtext("summary") or ""
        assert "issues/new?template=bug_report.yml" in summary_txt, f"Missing issue link in {xml_path.name}"

        matches = [p for p in (out_dir / "tools").glob("*.html") if cname in p.read_text(encoding="utf-8")]
        assert len(matches) == 1
        tool_html = matches[0].read_text(encoding="utf-8")
        assert f"template=bug_report.yml&amp;title=[Bug]%20{cname}" in tool_html, f"Missing pre-filled bug link on {matches[0].name}"


def test_zero_dsas_references_in_docs_and_toolbox_xml(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    for html_file in out_dir.rglob("*.html"):
        text = html_file.read_text(encoding="utf-8").lower()
        assert "dsas" not in text, f"Unexpected 'DSAS' reference in {html_file.name}"

    search_text = (out_dir / "assets/search-index.json").read_text(encoding="utf-8").lower()
    assert "dsas" not in search_text, "Unexpected 'DSAS' reference in search-index.json"

    for xml_path in sorted((REPO_ROOT / "toolbox").glob("RiverAnalysisTools*.pyt.xml")):
        xml_text = xml_path.read_text(encoding="utf-8").lower()
        assert "dsas" not in xml_text, f"Unexpected 'DSAS' reference in {xml_path.name}"


def test_compatibility_packaging_and_agent_onboarding_pages(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    index_html = (out_dir / "index.html").read_text(encoding="utf-8")
    assert 'data-pathway="agent"' in index_html
    assert "I Use an AI Agent" in index_html

    gs_html = (out_dir / "getting-started.html").read_text(encoding="utf-8")
    assert 'id="download-options"' in gs_html
    assert 'id="compatibility-matrix"' in gs_html
    assert "RiverAnalysisTool-ArcGISPro-v*.zip" in gs_html
    assert "FlatGeobuf" in gs_html
    assert "force_2d=True" in gs_html

    agents_html = (out_dir / "ai-agents.html").read_text(encoding="utf-8")
    assert 'id="bootstrap-prompt"' in agents_html
    assert 'id="cli-skill-setup"' in agents_html
    assert 'id="task-prompts"' in agents_html
    assert "git clone https://github.com/korporalK/RiverAnalysisTool.git" in agents_html
    assert ".agents/skills/river-analysis/SKILL.md" in agents_html


class _A11yParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.h1_count = 0
        self.img_alts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, str | None]]) -> None:
        if tag == "h1":
            self.h1_count += 1
        elif tag == "img":
            attr_map = dict(attrs)
            self.img_alts.append((attr_map.get("alt") or "").strip())


def test_icons_favicon_and_accessibility_contracts(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    icons_json = (REPO_ROOT / "docs_site" / "content" / "icons.json").read_text(encoding="utf-8")
    assert "M0 0h16v16H0z" not in icons_json
    assert (out_dir / "favicon.svg").is_file()

    html_files = sorted(out_dir.rglob("*.html"))
    assert len(html_files) >= len(EXPECTED_PAGES)
    for html_path in html_files:
        text = html_path.read_text(encoding="utf-8")
        rel = html_path.relative_to(out_dir).as_posix()
        assert "M0 0h16v16H0z" not in text, f"Opaque icon bounding-box path found in {rel}"
        assert "favicon.svg" in text, f"Missing favicon link in {rel}"
        assert 'class="skip-link"' in text, f"Missing skip-link in {rel}"
        assert 'id="main-content"' in text, f"Missing #main-content in {rel}"
        assert 'aria-current="page"' in text, f"Missing aria-current='page' in {rel}"
        assert 'id="sr-live-region"' in text, f"Missing #sr-live-region in {rel}"

        parser = _A11yParser()
        parser.feed(text)
        assert parser.h1_count == 1, f"Expected exactly 1 <h1> in {rel}, found {parser.h1_count}"
        assert all(alt for alt in parser.img_alts), f"Found <img> with missing/empty alt in {rel}"


def test_readability_pinned_copy_and_jargon_cleanup(built_site: Tuple[Path, Dict]) -> None:
    out_dir, _ = built_site
    css_text = (out_dir / "assets/css/calcite-docs.css").read_text(encoding="utf-8")
    js_text = (out_dir / "assets/js/calcite-docs.js").read_text(encoding="utf-8")

    # Typography & pinned copy UI contracts
    assert "font-size: 16px;" in css_text
    assert "max-width: 76ch;" not in css_text
    assert "max-width: 72ch;" not in css_text
    assert ".code-block-shell" in css_text
    assert ".code-block-header" in css_text
    assert "pre.wrap-pre" in css_text
    assert 'shell.className = "code-block-shell"' in js_text
    assert "pre.appendChild(btn)" not in js_text

    # Prompt & citation blocks use wrap-pre to avoid horizontal scroll
    agents_html = (out_dir / "ai-agents.html").read_text(encoding="utf-8")
    assert 'class="wrap-pre"' in agents_html
    attr_html = (out_dir / "attribution-and-license.html").read_text(encoding="utf-8")
    assert 'class="wrap-pre"' in attr_html

    # Redesigned workflow diagrams include structured subgraphs & color roles
    wf_html = (out_dir / "workflow.html").read_text(encoding="utf-8")
    assert "subgraph PH1" in wf_html
    assert "subgraph M2" in wf_html
    assert ":::part1" in wf_html
    assert "End-to-End Data &amp; Layer Flow" in wf_html

    # Tool usage sections must render inline code cleanly (no raw backticks)
    t1_html = (out_dir / "tools/1-1-river-body-extractor.html").read_text(encoding="utf-8")
    assert "<code>dynamic_utm</code>" in t1_html
    assert "`dynamic_utm`" not in t1_html

    # Banned AI filler jargon and low-value count clutter must not appear in user-facing pages or README
    banned = (
        "Alpha Foundation",
        "Declarative River Config",
        "progressive-disclosure",
        "Master Executive Summary",
        "zero-mock",
        "Honest Known Limitations",
        "3 Parts / 7 Tools",
        "3-Part / 7-Tool",
        "3 Parts (7 tools)",
        "119 parameters",
        "119 searchable parameters",
        "All 7 Tools",
    )
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for phrase in banned:
        assert phrase.lower() not in readme_text.lower(), f"Jargon phrase '{phrase}' found in README.md"
    for html_path in sorted(out_dir.rglob("*.html")):
        text = html_path.read_text(encoding="utf-8")
        for phrase in banned:
            assert phrase.lower() not in text.lower(), f"Jargon phrase '{phrase}' found in {html_path.name}"



