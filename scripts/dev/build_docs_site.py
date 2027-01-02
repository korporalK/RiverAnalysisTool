#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/build_docs_site.py
==========================
Zero-Node, zero-third-party-dependency pure-Python static documentation site
generator for RiverAnalysisTool.

Builds a river-themed Esri Calcite Design System / ArcGIS Pro documentation
site into `--out _site` using:
  - Single Source of Truth: `RiverAnalysisTools.pyt` + all 8 `RiverAnalysisTools*.pyt.xml`
  - Curated metadata: `docs_site/content/tool_meta.json`
  - Live benchmark numbers: `docs/benchmarks/v1_before_after_*.csv` & `v1_after_results.json`
  - Auto-rendered changelog: root `CHANGELOG.md`
  - Curated visual figures copied at build time from `docs/figures/` & `docs/figures/audit/`
"""

from __future__ import annotations

import argparse
import csv
import html
import importlib.machinery
import importlib.util
import json
import re
import shutil
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOLBOX_DIR = REPO_ROOT / "toolbox"
DOCS_SITE_DIR = REPO_ROOT / "docs_site"
GITHUB_REPO_URL = "https://github.com/korporalk/RiverAnalysisTool"
GITHUB_ISSUES_URL = f"{GITHUB_REPO_URL}/issues/new"
DOCS_LIVE_URL = "https://korporalk.github.io/RiverAnalysisTool/"
_ICONS_CACHE: Optional[Dict[str, str]] = None


def _read_package_version(repo_root: Path = REPO_ROOT) -> str:
    """Reads `[project].version` dynamically from `pyproject.toml` using stdlib only."""
    text = (repo_root / "pyproject.toml").read_text(encoding="utf-8")
    try:
        import tomllib

        return str(tomllib.loads(text)["project"]["version"])
    except Exception:
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, flags=re.MULTILINE)
        return m.group(1) if m else "0.1.0"

CURATED_IMAGES: Dict[str, Path] = {
    "doc_00_3part_2article_architecture.png": REPO_ROOT / "docs/figures/doc_00_3part_2article_architecture.png",
    "v1_before_after_part1_extraction.png": REPO_ROOT / "docs/figures/audit/v1_before_after_part1_extraction.png",
    "v1_before_after_part2_morphometrics.png": REPO_ROOT / "docs/figures/audit/v1_before_after_part2_morphometrics.png",
    "v1_before_after_part3_forecasting.png": REPO_ROOT / "docs/figures/audit/v1_before_after_part3_forecasting.png",
    "v1_before_after_ghaghra_ml_and_scaling.png": REPO_ROOT / "docs/figures/audit/v1_before_after_ghaghra_ml_and_scaling.png",
    "audit_fig01_step1_step2_ponds_good_vs_edge.png": REPO_ROOT / "docs/figures/audit/audit_fig01_step1_step2_ponds_good_vs_edge.png",
    "audit_fig02_step3_step4_islands_bridges_dam_weld.png": REPO_ROOT / "docs/figures/audit/audit_fig02_step3_step4_islands_bridges_dam_weld.png",
    "audit_fig03_step5_step6_step8_loop_pruning.png": REPO_ROOT / "docs/figures/audit/audit_fig03_step5_step6_step8_loop_pruning.png",
    "audit_fig04_step9_wet_edge_good_vs_bad.png": REPO_ROOT / "docs/figures/audit/audit_fig04_step9_wet_edge_good_vs_bad.png",
    "audit_fig05_part2_part3_transects_regimes_forecast.png": REPO_ROOT / "docs/figures/audit/audit_fig05_part2_part3_transects_regimes_forecast.png",
}

# Custom River-Meander brand emblem & hero contour backdrop
BRAND_RIVER_SVG = (
    '<svg class="brand-svg" viewBox="0 0 28 28" fill="none" aria-hidden="true">'
    '<path d="M4 22C4 16 14 16 14 11C14 6 24 6 24 2" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/>'
    '<path d="M4 16C7 13 10 13 11 10" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity="0.65"/>'
    '<path d="M17 17C18 14 21 14 24 11" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" opacity="0.65"/>'
    '</svg>'
)

HERO_RIVER_SVG = (
    '<svg class="hero-river-svg" viewBox="0 0 440 220" fill="none" aria-hidden="true">'
    '<path d="M-20 190C60 190 95 110 175 115C255 120 275 40 360 42C410 43 440 20 465 10" '
    'stroke="#ffffff" stroke-width="28" stroke-linecap="round" opacity="0.24"/>'
    '<path class="hero-flow-path" d="M-20 190C60 190 95 110 175 115C255 120 275 40 360 42C410 43 440 20 465 10" '
    'stroke="#7dd3fc" stroke-width="2.5" stroke-linecap="round"/>'
    '<path d="M-20 212C70 212 115 132 195 137C275 142 300 62 385 64C425 65 450 45 465 35" '
    'stroke="#bae6fd" stroke-width="1.4" stroke-dasharray="4 6" opacity="0.55"/>'
    '<path d="M-20 168C50 168 75 88 155 93C235 98 250 18 335 20C385 21 420 5 465 -8" '
    'stroke="#bae6fd" stroke-width="1.4" stroke-dasharray="4 6" opacity="0.55"/>'
    '</svg>'
)


# =============================================================================
# 1. SINGLE SOURCE OF TRUTH PARSERS (.pyt + 8 .pyt.xml + CSV/JSON + CHANGELOG)
# =============================================================================

def _load_icons() -> Dict[str, str]:
    global _ICONS_CACHE
    if _ICONS_CACHE is None:
        icons_path = DOCS_SITE_DIR / "content/icons.json"
        _ICONS_CACHE = json.loads(icons_path.read_text(encoding="utf-8"))
    return _ICONS_CACHE


def _icon(name: str, cls: str = "", size: int = 16) -> str:
    """Renders an official bundled Esri Calcite UI (or GitHub) 16px SVG icon."""
    icons = _load_icons()
    inner = icons.get(name)
    if not inner:
        raise KeyError(f"Unknown bundled icon '{name}' in docs_site/content/icons.json")
    classes = f"calcite-svg-icon {cls}".strip()
    return (
        f'<svg class="{html.escape(classes)}" data-icon="{html.escape(name)}" '
        f'width="{size}" height="{size}" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">'
        f"{inner}</svg>"
    )


def _strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_online_doc_links(raw_html: str) -> str:
    """Removes self-referential `.rat-online-doc` footer paragraphs meant for ArcGIS Pro's local help viewer."""
    return re.sub(r'<p\s+class="rat-online-doc"[^>]*>.*?</p>', "", raw_html or "", flags=re.DOTALL).strip()


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s or "section"


def _mermaid_card(
    title: str,
    diagram_src: str,
    subtitle: str = "",
    legend: Optional[Sequence[Tuple[str, str]]] = None,
) -> str:
    escaped = html.escape(diagram_src.strip())
    sub_html = f'<p class="mermaid-card-subtitle">{html.escape(subtitle)}</p>' if subtitle else ""
    legend_html = ""
    if legend:
        items = "".join(
            f'<span class="mermaid-legend-item">'
            f'<span class="legend-swatch {html.escape(cls)}" aria-hidden="true"></span>'
            f'{html.escape(label)}</span>'
            for cls, label in legend
        )
        legend_html = f'<div class="mermaid-legend">{items}</div>'
    return (
        f'<div class="mermaid-card">'
        f'<div class="mermaid-card-header">'
        f'<div class="mermaid-card-title">{html.escape(title)}</div>'
        f'{sub_html}'
        f'</div>'
        f'<div class="mermaid" data-mermaid-src="{escaped}">{escaped}</div>'
        f'{legend_html}'
        f'</div>'
    )


def _load_pyt_toolbox(repo_root: Path) -> Tuple[Any, Dict[str, Dict[str, Any]]]:
    """Loads toolbox/RiverAnalysisTools.pyt using stdlib only (zero ArcPy / NumPy / GDAL required)."""
    pyt_path = repo_root / "toolbox" / "RiverAnalysisTools.pyt"
    loader = importlib.machinery.SourceFileLoader("river_analysis_tools_pyt_docs", str(pyt_path))
    spec = importlib.util.spec_from_loader("river_analysis_tools_pyt_docs", loader)
    if spec is None:
        raise RuntimeError(f"Failed to load spec for {pyt_path}")
    mod = importlib.util.module_from_spec(spec)
    stubbed_numpy = False
    if "numpy" not in sys.modules and importlib.util.find_spec("numpy") is None:
        np_stub = types.ModuleType("numpy")
        np_stub.ndarray = object  # type: ignore[attr-defined]
        np_stub.nan = float("nan")  # type: ignore[attr-defined]
        np_stub.inf = float("inf")  # type: ignore[attr-defined]
        np_stub.float32 = float  # type: ignore[attr-defined]
        np_stub.float64 = float  # type: ignore[attr-defined]
        sys.modules["numpy"] = np_stub
        stubbed_numpy = True
    try:
        loader.exec_module(mod)
    finally:
        if stubbed_numpy:
            sys.modules.pop("numpy", None)
    tb = mod.Toolbox()
    pyt_info: Dict[str, Dict[str, Any]] = {}
    for cls in tb.tools:
        inst = cls()
        params = inst.getParameterInfo()
        param_map: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        for p in params:
            order.append(p.name)
            flist = list(getattr(getattr(p, "filter", None), "list", []) or [])
            dt = p.datatype
            dt_str = ";".join(str(x) for x in dt) if isinstance(dt, (list, tuple)) else str(dt)
            param_map[p.name] = {
                "name": p.name,
                "displayname": p.displayName,
                "category": getattr(p, "category", None) or None,
                "default": getattr(p, "value", None),
                "parameter_type": getattr(p, "parameterType", "Optional"),
                "direction": getattr(p, "direction", "Input"),
                "datatype": dt_str,
                "choices": flist,
            }
        pyt_info[cls.__name__] = {
            "class_name": cls.__name__,
            "label": getattr(inst, "label", cls.__name__),
            "category": getattr(inst, "category", ""),
            "description": getattr(inst, "description", ""),
            "param_order": order,
            "params": param_map,
        }
    return tb, pyt_info


def parse_toolbox_metadata(repo_root: Path) -> Dict[str, Any]:
    """Parses RiverAnalysisTools.pyt + all 8 RiverAnalysisTools*.pyt.xml files."""
    _, pyt_info = _load_pyt_toolbox(repo_root)
    tool_meta = json.loads((DOCS_SITE_DIR / "content/tool_meta.json").read_text(encoding="utf-8"))

    root_xml = ET.parse(repo_root / "toolbox" / "RiverAnalysisTools.pyt.xml").getroot()
    toolbox_title = root_xml.findtext(".//dataIdInfo/idCitation/resTitle") or "RiverAnalysisTools"
    toolbox_purpose = root_xml.findtext(".//dataIdInfo/idPurp") or ""
    toolbox_abstract = root_xml.findtext(".//dataIdInfo/idAbs") or ""
    keywords = [el.text.strip() for el in root_xml.findall(".//searchKeys/keyword") if el.text]

    tools: List[Dict[str, Any]] = []
    total_params = 0

    for class_name, pdata in pyt_info.items():
        xml_path = repo_root / "toolbox" / f"RiverAnalysisTools.{class_name}.pyt.xml"
        if not xml_path.exists():
            raise FileNotFoundError(f"Missing synchronized tool XML: {xml_path}")
        troot = ET.parse(xml_path).getroot()
        tel = troot.find("tool")
        if tel is None:
            raise ValueError(f"Missing <tool> element in {xml_path}")

        summary_html = _strip_online_doc_links(tel.findtext("summary") or "")
        xml_params: Dict[str, Dict[str, str]] = {}
        for pel in tel.findall("./parameters/param"):
            pname = pel.attrib["name"]
            xml_params[pname] = {
                "name": pname,
                "displayname": pel.attrib.get("displayname", pname),
                "type": pel.attrib.get("type", "Optional"),
                "direction": pel.attrib.get("direction", "Input"),
                "datatype": pel.attrib.get("datatype", "GPString"),
                "dialogReference": _strip_online_doc_links(pel.findtext("dialogReference") or ""),
                "commandReference": pel.findtext("commandReference") or "",
            }

        merged_params: List[Dict[str, Any]] = []
        for pname in pdata["param_order"]:
            py_p = pdata["params"][pname]
            xm_p = xml_params.get(pname, {})
            merged_params.append({
                "name": pname,
                "displayname": xm_p.get("displayname") or py_p["displayname"],
                "type": xm_p.get("type") or py_p["parameter_type"],
                "direction": xm_p.get("direction") or py_p["direction"],
                "datatype": xm_p.get("datatype") or py_p["datatype"],
                "category": py_p["category"] or "Core Parameters (Expanded by Default)",
                "is_core": py_p["category"] is None,
                "default": py_p["default"],
                "choices": py_p["choices"],
                "dialogReference": xm_p.get("dialogReference", ""),
                "commandReference": xm_p.get("commandReference", ""),
            })
        total_params += len(merged_params)
        meta = tool_meta[class_name]
        tools.append({
            "class_name": class_name,
            "number": meta["number"],
            "slug": meta["slug"],
            "url": f"tools/{meta['slug']}.html",
            "part": meta["part"],
            "short_title": meta["short_title"],
            "displayname": tel.attrib.get("displayname", pdata["label"]),
            "toolbox_category": pdata["category"],
            "summary_html": summary_html,
            "summary_text": _strip_html(summary_html),
            "params": merged_params,
            "meta": meta,
        })

    return {
        "title": toolbox_title,
        "purpose": toolbox_purpose,
        "abstract": toolbox_abstract,
        "keywords": keywords,
        "tools": tools,
        "total_params": total_params,
    }


def load_benchmarks(repo_root: Path) -> Dict[str, Any]:
    bdir = repo_root / "docs/benchmarks"
    data: Dict[str, Any] = {}
    for key, fname in [
        ("part1_csv", "v1_before_after_part1_extraction.csv"),
        ("part2_csv", "v1_before_after_part2_morphometrics.csv"),
        ("part3_csv", "v1_before_after_part3_forecasting.csv"),
    ]:
        rows: List[Dict[str, str]] = []
        with open(bdir / fname, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                rows.append(row)
        data[key] = rows
    data["after_json"] = json.loads((bdir / "v1_after_results.json").read_text(encoding="utf-8"))
    return data


# =============================================================================
# 2. LIGHTWEIGHT MARKDOWN -> HTML RENDERER (FOR CHANGELOG.md)
# =============================================================================

def _render_inline_md(text: str) -> str:
    out = html.escape(text)
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', out)
    return out


def render_markdown_to_html(md_text: str) -> Tuple[str, List[Tuple[str, str, int]]]:
    """Converts Keep-a-Changelog Markdown into clean HTML + TOC entries."""
    lines = md_text.splitlines()
    html_parts: List[str] = []
    toc: List[Tuple[str, str, int]] = []
    in_ul = False
    in_nested_ul = False

    def close_lists() -> None:
        nonlocal in_ul, in_nested_ul
        if in_nested_ul:
            html_parts.append("</ul>")
            in_nested_ul = False
        if in_ul:
            html_parts.append("</ul>")
            in_ul = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            close_lists()
            continue
        if stripped == "---":
            close_lists()
            html_parts.append("<hr />")
            continue
        if stripped.startswith("# "):
            close_lists()
            continue
        if stripped.startswith("## "):
            close_lists()
            title = stripped[3:].strip()
            hid = _slugify(title)
            toc.append((hid, title, 2))
            html_parts.append(f'<h2 id="{hid}">{_render_inline_md(title)}</h2>')
            continue
        if stripped.startswith("### "):
            close_lists()
            title = stripped[4:].strip()
            hid = _slugify(title)
            toc.append((hid, title, 3))
            html_parts.append(f'<h3 id="{hid}">{_render_inline_md(title)}</h3>')
            continue
        if line.startswith("  - ") or line.startswith("    - "):
            if not in_ul:
                html_parts.append("<ul>")
                in_ul = True
            if not in_nested_ul:
                html_parts.append("<ul>")
                in_nested_ul = True
            html_parts.append(f"<li>{_render_inline_md(stripped[2:].strip())}</li>")
            continue
        if stripped.startswith("- "):
            if in_nested_ul:
                html_parts.append("</ul>")
                in_nested_ul = False
            if not in_ul:
                html_parts.append("<ul>")
                in_ul = True
            html_parts.append(f"<li>{_render_inline_md(stripped[2:].strip())}</li>")
            continue
        close_lists()
        html_parts.append(f"<p>{_render_inline_md(stripped)}</p>")

    close_lists()
    return "\n".join(html_parts), toc


# =============================================================================
# 3. RIVER-THEMED CALCITE PAGE SHELL TEMPLATE
# =============================================================================

def render_sidebar(active_url: str, tools: Sequence[Dict[str, Any]], site_root: str) -> str:
    ver = _read_package_version()

    def link(url: str, label: str, badge: str = "", icon_name: str = "") -> str:
        is_active = url == active_url
        cls = "nav-link active" if is_active else "nav-link"
        aria_curr = ' aria-current="page"' if is_active else ""
        bhtml = f'<span class="tool-num-badge">{html.escape(badge)}</span>' if badge else ""
        ihtml = _icon(icon_name, size=15) if icon_name else ""
        return f'<li><a class="{cls}" href="{site_root}{url}"{aria_curr}>{ihtml}{bhtml}<span>{html.escape(label)}</span></a></li>'

    part_groups = [
        ("Part 1: Extraction", [t for t in tools if t["number"].startswith("1.")]),
        ("Part 2 - Track 2A: Transects", [t for t in tools if t["number"].startswith("2A.")]),
        ("Part 2 - Track 2B: Polygons", [t for t in tools if t["number"].startswith("2B.")]),
        ("Part 3: Forecasting, QA & Reporting", [t for t in tools if t["number"].startswith("3.")]),
    ]

    groups_html = []
    for gtitle, gtools in part_groups:
        items = "\n".join(link(t["url"], t["short_title"], t["number"]) for t in gtools)
        groups_html.append(
            f'<div class="nav-group">'
            f'<button type="button" class="nav-group-toggle" aria-expanded="true">'
            f'<span>{html.escape(gtitle)}</span><span class="nav-group-caret">&#9662;</span>'
            f'</button>'
            f'<ul class="nav-list nav-group-items">{items}</ul>'
            f'</div>'
        )

    return f"""
    <aside id="docs-sidebar" class="docs-sidebar" aria-label="Sidebar">
      <nav class="sidebar-nav" aria-label="Documentation Navigation">
      <div class="nav-section">
        <div class="nav-section-title">Start Here</div>
        <ul class="nav-list">
          {link("index.html", "Overview", icon_name="home")}
          {link("getting-started.html", "Getting Started", icon_name="compass")}
          {link("workflow.html", "Workflow & Architecture", icon_name="workflow-diagram")}
          {link("river-config.html", "River Configuration", icon_name="sliders-horizontal")}
        </ul>
      </div>
      <div class="nav-section">
        <div class="nav-section-title">ArcGIS Pro Tool Reference</div>
        <ul class="nav-list">
          {link("tools/index.html", "All Tools", icon_name="wrench")}
        </ul>
        {"".join(groups_html)}
      </div>
      <div class="nav-section">
        <div class="nav-section-title">CLI, Python &amp; Agents</div>
        <ul class="nav-list">
          {link("cli-and-python.html", "CLI & Python API", icon_name="terminal")}
          {link("ai-agents.html", "AI Coding Agents", icon_name="lightbulb")}
        </ul>
      </div>
      <div class="nav-section">
        <div class="nav-section-title">Benchmarks &amp; Project</div>
        <ul class="nav-list">
          {link("examples-and-benchmarks.html", "Benchmarks & Limits", icon_name="graph-time-series")}
          {link("roadmap.html", "Roadmap & River Corpus", icon_name="data-check")}
          {link("changelog.html", f"Changelog (v{ver})", icon_name="file-text")}
          {link("attribution-and-license.html", "Attribution & Licensing", icon_name="license")}
          {link("support-and-issues.html", "Report an Issue", icon_name="debug")}
        </ul>
      </div>
      </nav>
    </aside>
    """


def render_page(
    *,
    title: str,
    description: str,
    active_url: str,
    site_root: str,
    breadcrumbs: Sequence[Tuple[str, Optional[str]]],
    body_html: str,
    toc: Sequence[Tuple[str, str, int]],
    tools: Sequence[Dict[str, Any]],
) -> str:
    bc_parts = []
    for i, (label, href) in enumerate(breadcrumbs):
        if i > 0:
            bc_parts.append('<span class="sep">/</span>')
        if href:
            bc_parts.append(f'<a href="{site_root}{href}">{html.escape(label)}</a>')
        else:
            bc_parts.append(f"<span>{html.escape(label)}</span>")

    toc_items = "\n".join(
        f'<li><a class="toc-link {"toc-h3" if lvl == 3 else ""}" href="#{html.escape(hid)}">{html.escape(label)}</a></li>'
        for hid, label, lvl in toc
    )

    mobile_toc_html = ""
    if toc:
        m_items = "\n".join(
            f'<li><a class="{"toc-h3" if lvl == 3 else ""}" href="#{html.escape(hid)}">{html.escape(label)}</a></li>'
            for hid, label, lvl in toc
        )
        mobile_toc_html = (
            f'<details class="mobile-toc">'
            f'<summary><span>On this page</span><span aria-hidden="true">&#9662;</span></summary>'
            f'<ul class="mobile-toc-list">{m_items}</ul>'
            f'</details>'
        )

    ver = _read_package_version()
    sidebar_html = render_sidebar(active_url, tools, site_root)
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="theme-color" content="#006d9c" />
  <title>{html.escape(title)} | RiverAnalysisTool Docs</title>
  <meta name="description" content="{html.escape(description)}" />
  <link rel="icon" type="image/svg+xml" href="{site_root}favicon.svg" />
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@esri/calcite-design-tokens@4.2/dist/css/index.css" />
  <link rel="stylesheet" href="{site_root}assets/css/calcite-docs.css" />
</head>
<body data-site-root="{site_root}">
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <div id="sr-live-region" class="sr-only" aria-live="polite" aria-atomic="true"></div>
  <header class="calcite-header">
    <div class="header-left">
      <button id="mobile-menu-btn" class="mobile-menu-btn" type="button" aria-label="Toggle navigation" aria-expanded="false">{_icon("hamburger", size=18)}</button>
      <a class="brand-link" href="{site_root}index.html">
        {BRAND_RIVER_SVG}
        <span>RiverAnalysisTool</span>
      </a>
      <span class="brand-subtitle">ArcGIS Pro Toolbox &amp; Zero-ArcPy Python Docs</span>
      <span class="version-pill">v{html.escape(ver)}</span>
    </div>
    <div class="header-right">
      <div class="search-container">
        <span class="search-icon" aria-hidden="true">{_icon("search", size=14)}</span>
        <input id="site-search-input" class="search-input" type="search" placeholder="Search docs..." autocomplete="off" aria-label="Search documentation" aria-expanded="false" aria-controls="site-search-results" aria-autocomplete="list" />
        <span class="search-kbd">/</span>
        <div id="site-search-results" class="search-results" role="listbox" aria-label="Search results"></div>
      </div>
      <button id="mobile-search-btn" class="mobile-search-btn" type="button" aria-label="Open search">{_icon("search", size=15)}</button>
      <a class="header-btn header-issue-btn" href="{site_root}support-and-issues.html" title="Report an issue or request a feature">{_icon("debug", size=15)}<span>Report Issue</span></a>
      <button id="theme-toggle-btn" class="header-btn" type="button" aria-pressed="false" title="Toggle Light / Dark theme"><span class="theme-icon-dark">{_icon("moon", size=15)}</span><span class="theme-icon-light">{_icon("brightness", size=15)}</span><span class="theme-label">Dark Mode</span></button>
      <a class="header-btn header-github-link" href="{GITHUB_REPO_URL}" target="_blank" rel="noopener" title="View repository on GitHub">{_icon("github", size=15)}<span>GitHub</span></a>
    </div>
    <div class="scroll-progress-bar" id="scroll-progress-bar"></div>
  </header>

  <div class="sidebar-backdrop" id="sidebar-backdrop"></div>

  <div class="docs-shell">
    {sidebar_html}
    <main id="main-content" class="docs-main" tabindex="-1">
      <article class="docs-content">
        <nav class="breadcrumbs" aria-label="Breadcrumb">
          {"".join(bc_parts)}
        </nav>
        {mobile_toc_html}
        {body_html}
        <footer class="docs-footer">
          <span><strong>RiverAnalysisTool v{html.escape(ver)}</strong> &middot; Code: <a href="{site_root}attribution-and-license.html">AGPL-3.0</a> &middot; Data &amp; Docs: <a href="{site_root}attribution-and-license.html#data-license">CC BY-SA 4.0</a> &middot; <a href="{site_root}attribution-and-license.html#how-to-cite">Cite</a></span>
          <span><a href="{site_root}support-and-issues.html">Report Issue</a> &middot; <a href="{site_root}workflow.html">Workflow</a> &middot; <a href="{site_root}changelog.html">Changelog</a> &middot; <a href="{site_root}roadmap.html">Roadmap</a> &middot; <a href="{GITHUB_REPO_URL}/blob/main/CONTRIBUTING.md" target="_blank" rel="noopener">Contributing</a> &middot; <a href="{GITHUB_REPO_URL}/blob/main/SECURITY.md" target="_blank" rel="noopener">Security</a></span>
        </footer>
      </article>
    </main>
    <aside class="docs-toc" aria-label="On this page">
      <div class="toc-title">On this page</div>
      <ul class="toc-list">
        {toc_items}
      </ul>
    </aside>
  </div>

  <script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js" defer></script>
  <script src="{site_root}assets/js/calcite-docs.js" defer></script>
</body>
</html>
"""


# =============================================================================
# 4. HUMAN-FIRST PAGE BUILDERS (WORKFLOW-ALIGNED, ZERO EMOJIS, ZERO SLOP)
# =============================================================================

def build_index_page(tb: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("start-where-you-are", "Choose Your Setup", 2),
        ("pipeline-flow", "How the Workflow Connects", 2),
        ("three-parts", "Workflow Stages", 2),
        ("toolbox-matrix", "Tools at a Glance", 2),
    ]
    tool_rows = []
    for t in tb["tools"]:
        tool_rows.append(
            f"<tr>"
            f"<td><span class='tool-num-badge'>{html.escape(t['number'])}</span></td>"
            f"<td><a href='{t['url']}'><strong>{html.escape(t['displayname'])}</strong></a></td>"
            f"<td><code>{html.escape(t['meta']['cli_command'])}</code></td>"
            f"<td>{len(t['params'])}</td>"
            f"</tr>"
        )

    pipeline_mermaid = _mermaid_card(
        "How the Workflow Connects",
        """
flowchart TB
    IN["Guide Polyline (UTM)<br/>+ Target Years"]:::input
    HAVE["Already Have Multi-Year<br/>Left &amp; Right Banklines?"]:::input

    subgraph P1 ["Part 1 — Extract River Geometry"]
      direction LR
      T1["Tool 1.1: RiverBodyExtractor<br/>Free Sentinel-2 (10 m) + Landsat (30 m)"]:::part1
      OUT1["Annual Polygons (with Islands)<br/>Left &amp; Right Banks · Centerlines"]:::output
      T1 --> OUT1
    end

    subgraph P2 ["Part 2 — Measure Change &amp; Channel Shape"]
      direction LR
      T21["Tool 2.1: Bank Change<br/>Baseline · Transects · Rates"]:::part2
      T22["Tool 2.2: Custom Periods<br/>(Optional Sub-Intervals)"]:::part2
      T23["Tool 2.3: Morphometrics<br/>Shape &amp; Curvature Metrics"]:::part2
      T24["Tool 2.4: Channel Dynamics<br/>Channel Regimes · Stability Hazard"]:::part2
      T21 --> T22
      T21 --> T23 --> T24
    end

    subgraph P3 ["Part 3 — Forecast &amp; Report"]
      direction LR
      T31["Tool 3.1: Migration Forecaster<br/>Future Banks · 68%/95% Corridors"]:::part3
      T32["Tool 3.2: Summary &amp; Insights<br/>Summary Tables · Diagnostic Charts"]:::part3
      T31 --> T32
    end

    IN --> T1
    OUT1 --> T21
    HAVE -. "Skip Part 1" .-> T21
    T23 --> T31
    T24 --> T31
""",
        subtitle="Start at Part 1 with a guide polyline, or jump straight into Part 2 with existing banklines.",
        legend=[
            ("input", "Starting Inputs"),
            ("part1", "Part 1: Satellite Extraction"),
            ("part2", "Part 2: Change & Shape Analysis"),
            ("part3", "Part 3: Forecasting & Reporting"),
            ("output", "Intermediate Layers"),
        ],
    )

    body = f"""
    <section class="hero-banner">
      {HERO_RIVER_SVG}
      <div class="hero-inner">
        <span class="hero-eyebrow">River Bankline Extraction, Change Analysis &amp; Migration Forecasting</span>
        <h1>RiverAnalysisTool Documentation</h1>
        <p>Extract annual river banklines from free Sentinel-2 and Landsat imagery, measure historical bank erosion and channel shape metrics, and forecast future river migration with calibrated uncertainty corridors—using the same math in <strong>ArcGIS Pro</strong> and standalone <strong>Python / CLI</strong>.</p>
        <div class="hero-actions">
          <a class="btn-primary" href="getting-started.html">{_icon("compass", size=15)} Getting Started</a>
          <a class="btn-secondary" href="workflow.html">{_icon("workflow-diagram", size=15)} How It Works</a>
          <a class="btn-secondary" href="tools/index.html">{_icon("wrench", size=15)} Tool Reference</a>
          <a class="btn-secondary" href="examples-and-benchmarks.html">{_icon("graph-time-series", size=15)} Benchmarks</a>
          <a class="btn-secondary" href="support-and-issues.html">{_icon("debug", size=15)} Report an Issue</a>
        </div>
      </div>
    </section>

    <div class="stat-grid">
      <div class="stat-card"><div class="stat-value">ArcGIS Pro + Python</div><div class="stat-label">Same math in desktop GUI, CLI, and Python</div></div>
      <div class="stat-card"><div class="stat-value">No Login Needed</div><div class="stat-label">Free Sentinel-2 (10 m) &amp; Landsat (30 m) STAC</div></div>
      <div class="stat-card"><div class="stat-value">Local Metric UTM</div><div class="stat-label">Automatic projection prevents latitude distortion</div></div>
      <div class="stat-card"><div class="stat-value">Wide Format Support</div><div class="stat-label">GeoPackage, FileGDB, Shapefile, GeoJSON, FlatGeobuf, CSV/Excel</div></div>
    </div>

    <h2 id="start-where-you-are">Choose Your Setup</h2>
    <p>Select the option that matches your tools and starting data:</p>
    <div class="pathway-box">
      <div class="pathway-tabs" role="tablist">
        <button type="button" class="pathway-btn active" data-pathway="arcgis" role="tab" aria-selected="true">I Use ArcGIS Pro</button>
        <button type="button" class="pathway-btn" data-pathway="python" role="tab" aria-selected="false">I Use Python / CLI (No ArcGIS)</button>
        <button type="button" class="pathway-btn" data-pathway="have-banks" role="tab" aria-selected="false">I Already Have Banklines</button>
        <button type="button" class="pathway-btn" data-pathway="agent" role="tab" aria-selected="false">I Use an AI Agent</button>
      </div>
      <div role="tabpanel" class="pathway-panel active" data-pathway="arcgis">
        <p>Download <code>RiverAnalysisTool-ArcGISPro-v*.zip</code> from <a href="https://github.com/korporalK/RiverAnalysisTool/releases" target="_blank" rel="noopener">GitHub Releases</a>, add <code>toolbox/RiverAnalysisTools.pyt</code> in ArcGIS Pro Catalog, draw a single upstream-to-downstream guide line in a projected CRS (such as UTM), and run <strong>Tool 1.1</strong> with default Cloud STAC (no API login needed). Then run Tools <strong>2.1 &rarr; 2.3 &rarr; 2.4 &rarr; 3.1 &rarr; 3.2</strong>.</p>
        <p><a href="getting-started.html">ArcGIS Pro Setup Guide &rarr;</a> &middot; <a href="tools/1-1-river-body-extractor.html">Tool 1.1 Reference &rarr;</a></p>
      </div>
      <div role="tabpanel" class="pathway-panel" data-pathway="python">
        <p>Install <code>river-analysis</code> in Python 3.9–3.13 with GDAL, run <code>river-analysis doctor --check-network</code>, and run any tool from the CLI or Python API (outputs GeoPackage, FileGDB, FlatGeobuf, GeoJSON, or Shapefile):</p>
        <pre data-lang="Bash"><code class="language-bash">git clone https://github.com/korporalK/RiverAnalysisTool.git
cd RiverAnalysisTool
pip install -e ".[ml,excel]"
river-analysis doctor --check-network
river-analysis extract \\
  --guide rivers/yamuna/guide_utm.shp \\
  --start-year 2022 --end-year 2023 \\
  --out outputs/yamuna.gpkg</code></pre>
      </div>
      <div role="tabpanel" class="pathway-panel" data-pathway="have-banks">
        <p><strong>Skip Part 1:</strong> If you already have multi-year Left and Right banklines (Shapefile, GeoPackage, GeoJSON, KML, FlatGeobuf, or <code>.shp.zip</code>—even in WGS84 or Web Mercator), go straight to <strong>Tool 2.1</strong> or <code>RiverPipeline</code>:</p>
        <pre data-lang="Python"><code class="language-python">from river_analysis import RiverPipeline

pipe = RiverPipeline("./outputs/sample_run", output_format="gpkg")
pipe.run_post_extraction_suite(
    left_bank="sample_data/left_bank.shp",
    right_bank="sample_data/right_bank.shp",
    transect_spacing=200.0,
    forecast_horizons="2026;2030;2035",
)</code></pre>
      </div>
      <div role="tabpanel" class="pathway-panel" data-pathway="agent">
        <p>Paste this prompt into <strong>Antigravity</strong>, <strong>Claude Code</strong>, <strong>OpenAI Codex</strong>, or <strong>Cursor</strong> to clone, install, verify, and run a sample test automatically:</p>
        <pre class="wrap-pre" data-lang="Prompt"><code class="language-text">Clone https://github.com/korporalK/RiverAnalysisTool.git into ./RiverAnalysisTool, read AGENTS.md and .agents/skills/river-analysis/SKILL.md, set up Python + GDAL (`pip install -e "./RiverAnalysisTool[ml]"`), run `river-analysis doctor --check-network`, and run the Part 2-3 sample workflow on `sample_data/` to confirm everything works.</code></pre>
        <p><a href="ai-agents.html">Full AI Agent Setup &amp; Task Prompts &rarr;</a></p>
      </div>
    </div>

    <h2 id="pipeline-flow">How the Workflow Connects</h2>
    <p>Each stage creates structured vector or table outputs used directly by the next tool. See the <a href="workflow.html">Workflow &amp; Architecture</a> page for step-by-step details of what happens inside each stage.</p>
    {pipeline_mermaid}

    <h2 id="three-parts">Workflow Stages</h2>
    <div class="card-grid">
      <div class="calcite-card">
        <h3>{_icon("satellite-2", size=17)} Part 1 — Extract (Tool 1.1)</h3>
        <p>Extracts seasonal median-composite wetted <strong>River Polygons</strong> (small bars filled, large islands kept), outer non-crossing <strong>Left &amp; Right Banklines</strong>, and <strong>Centerlines</strong> from free Sentinel-2 (10 m) and Landsat (30 m) imagery in metric UTM.</p>
        <a href="tools/1-1-river-body-extractor.html">Tool 1.1 Reference &rarr;</a>
      </div>
      <div class="calcite-card teal">
        <h3>{_icon("layers", size=17)} Part 2 — Measure (Tools 2.1–2.4)</h3>
        <p>Creates a width-scaled baseline and non-crossing transects, computes bank movement rates (<code>NBM</code>, <code>EPR</code>, <code>LRR</code>, <code>WLR</code>), custom intervals, bank-to-bank wetted width (<code>Normal_Wetted_Width_m</code>), <code>Rc/W</code>, and fluvial regimes.</p>
        <a href="tools/2-1-river-bank-change-analysis.html">Tool 2.1 Reference &rarr;</a>
      </div>
      <div class="calcite-card">
        <h3>{_icon("graph-time-series", size=17)} Part 3 — Forecast &amp; Report (Tools 3.1–3.2)</h3>
        <p>Predicts future banklines, centerlines, and channel polygons using coupled <code>C &plusmn; W/2</code> models, calibrated <strong>CQR</strong> 68%/95% setback corridors, risk zones, summary tables, and 300 DPI charts.</p>
        <a href="tools/3-1-river-migration-forecaster.html">Tool 3.1 Reference &rarr;</a>
      </div>
    </div>

    <h2 id="toolbox-matrix">Tools at a Glance</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Tool</th><th>ArcGIS Pro Tool Name</th><th>CLI Command</th><th>Parameters</th></tr></thead>
        <tbody>{"".join(tool_rows)}</tbody>
      </table>
    </div>
    """
    return body, toc


def build_getting_started_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("download-options", "1. Download & Distribution Options", 2),
        ("choose-setup", "2. Set Up Your Environment", 2),
        ("verify-doctor", "3. Verify with river-analysis doctor", 2),
        ("compatibility-matrix", "4. Input & Output Compatibility Matrix", 2),
        ("imagery-modes", "5. Choose How Imagery Is Loaded", 2),
        ("stac-decision", "How Default Cloud STAC Chooses Pixels", 3),
        ("credentials", "6. Optional Agency Credentials", 2),
    ]

    stac_mermaid = _mermaid_card(
        "How Tool 1.1 Loads Satellite Imagery",
        """
flowchart TD
    START["Tool 1.1: Year Y"]:::input --> MODE{"Extraction Mode"}:::decision

    MODE -- "Cloud STAC (Default)" --> YR{"Year &gt;= 2016<br/>and Auto/S2?"}:::decision
    MODE -- "Direct Download" --> AG["CDSE (Sentinel-2) &amp;<br/>USGS M2M (Landsat)"]:::part2
    MODE -- "Local Folder" --> LOC["Local .tif Water Masks<br/>or Multi-Band Rasters"]:::part2

    YR -- "Yes" --> S2["Stream 10 m Sentinel-2 L2A<br/>(AWS Earth Search, No Login)"]:::part1
    YR -- "No (Pre-2016 / Landsat)" --> L8["Stream 30 m Landsat 5/7/8/9<br/>(Planetary Computer, No Login)"]:::part1

    S2 --> GAP{"Cloud / Void &gt;= 2%?"}:::decision
    GAP -- "No" --> EXT["9-Step River Extraction<br/>(Metric UTM)"]:::output
    GAP -- "Yes + Infill On" --> FILL["Fill Cloud Gaps Only with 30 m Landsat<br/>(Clear 10 m S2 Pixels Untouched)"]:::part3

    FILL --> EXT
    L8 --> EXT
    AG --> EXT
    LOC --> EXT
""",
        subtitle="Default Cloud STAC requires zero accounts; Landsat only fills cloudy gaps when Sentinel-2 is clear.",
        legend=[
            ("part1", "Free Cloud STAC (Default)"),
            ("part3", "Automatic Cloud Infill"),
            ("part2", "Agency Download / Local"),
            ("output", "Extraction Output"),
        ],
    )

    body = f"""
    <h1 class="page-title">Quick Start, Packaging &amp; Compatibility</h1>
    <p class="page-lead">Download and install RiverAnalysisTool via pre-packaged GitHub Releases, Conda, or Python <code>pip</code>, check supported vector/table formats, and stream Sentinel-2 &amp; Landsat imagery with zero login.</p>

    <h2 id="download-options">1. Download &amp; Distribution Options</h2>
    <p>Choose the distribution channel that matches your workflow. All releases include <code>SHA256SUMS.txt</code> verification and bundle code (<code>AGPL-3.0</code>) plus sample datasets (<code>CC BY-SA 4.0</code>).</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Target Environment</th><th>Artifact / Method</th><th>Install / Setup</th></tr></thead>
        <tbody>
          <tr><td><strong>ArcGIS Pro Desktop</strong></td><td>Self-contained bundle <code>RiverAnalysisTool-ArcGISPro-v*.zip</code> from <a href="https://github.com/korporalK/RiverAnalysisTool/releases" target="_blank" rel="noopener">GitHub Releases</a></td><td>Unzip, run <code>scripts/setup_env.bat</code> (or <code>propy.bat scripts/setup_environment.py</code>), then add <code>toolbox/RiverAnalysisTools.pyt</code> in Catalog.</td></tr>
          <tr><td><strong>Python Library &amp; CLI</strong></td><td>Wheel / source tarball on GitHub Releases or direct GitHub install</td><td><code>pip install "river-analysis[ml] @ git+https://github.com/korporalK/RiverAnalysisTool.git"</code> (or <code>pip install -e ".[ml,excel,dev]"</code> from clone).</td></tr>
          <tr><td><strong>Conda Environment</strong></td><td>Repository <code>environment.yml</code> (installs Python + GDAL + ML stack)</td><td><code>conda env create -f environment.yml &amp;&amp; conda activate river_analysis</code></td></tr>
          <tr><td><strong>AI Coding Agents</strong></td><td>Bundled <code>.agents/skills/river-analysis/</code> + <code>AGENTS.md</code></td><td>Follow the <a href="ai-agents.html">AI Agent Onboarding &amp; Bootstrap Prompts</a> guide.</td></tr>
        </tbody>
      </table>
    </div>
    <p><strong>Installing a shared Google Drive Results Pack:</strong> Place a downloaded <code>RiverAnalysisTool_ResultsPack_v*.zip</code> in <code>~/Downloads</code> and run <code>python scripts/install_data_pack.py</code> to verify SHA-256 checksums, unpack results under <code>outputs/</code>, and relink <code>River_Migration.aprx</code> to your local clone.</p>
    <p><strong>Maintainers building a release locally:</strong> Run <code>python scripts/dev/package_release.py --with-python-dist</code> to generate the ArcGIS Pro <code>.zip</code>, Python <code>.whl</code> / <code>.tar.gz</code>, and <code>SHA256SUMS.txt</code> under <code>dist/</code> (automated on version tags via <code>.github/workflows/release.yml</code>).</p>

    <h2 id="choose-setup">2. Set Up Your Environment</h2>
    <div class="code-tabs-box">
      <div class="code-tabs-header" role="tablist">
        <button type="button" class="code-tab-btn active" data-tab-target="setup-arcgis" role="tab" aria-selected="true">ArcGIS Pro Toolbox (.pyt)</button>
        <button type="button" class="code-tab-btn" data-tab-target="setup-python" role="tab" aria-selected="false">Open-Source Python &amp; CLI (Zero ArcPy)</button>
      </div>
      <div role="tabpanel" class="code-tab-panel active" data-tab-id="setup-arcgis">
        <ol>
          <li><strong>Python Dependencies:</strong> Keep ArcGIS Pro on its default <code>arcgispro-py3</code> environment with a matching-ABI local <code>.venv</code> at the repository root (auto-detected by <code>RiverAnalysisTools.pyt</code>), <strong>or</strong> run <code>propy.bat scripts/setup_environment.py</code> once to clone a dedicated <code>river_analysis</code> conda environment.</li>
          <li><strong>Add the Toolbox:</strong> In ArcGIS Pro <strong>Catalog</strong>, right-click <strong>Toolboxes</strong> &rarr; <strong>Add Toolbox</strong> &rarr; select <code>toolbox/RiverAnalysisTools.pyt</code>.</li>
          <li><strong>Run Without Hunting:</strong> All core inputs, years, and outputs appear immediately at the top level of every tool dialog; optional controls stay collapsed until needed.</li>
          <li><strong>Inspect Logs:</strong> Every execution automatically writes a trace log to <code>GpMessages/&lt;ToolName&gt;_&lt;timestamp&gt;.log</code>.</li>
        </ol>
      </div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="setup-python">
        <p>Requires Python <strong>3.9–3.13</strong> with GDAL (<code>osgeo.gdal</code> / <code>osgeo.ogr</code>) and scientific Python packages (<code>numpy</code>, <code>scipy</code>, <code>pandas</code>, <code>shapely</code>, <code>pyproj</code>, <code>scikit-learn</code>, <code>matplotlib</code>, <code>click</code>).</p>
        <pre><code>git clone https://github.com/korporalk/RiverAnalysisTool.git
cd RiverAnalysisTool
pip install -e ".[ml,dev]"
river-analysis --help</code></pre>
      </div>
    </div>

    <h2 id="verify-doctor">3. Verify with <code>river-analysis doctor</code></h2>
    <p>Always run <code>doctor</code> before a large multi-year extraction. It checks Python version, core and extended GDAL/OGR drivers, workspace write permissions, and optionally public STAC endpoint reachability.</p>
    <pre><code>river-analysis doctor
river-analysis doctor --check-network
river-analysis --log-level DEBUG --log-file gp_debug.log doctor</code></pre>

    <h2 id="compatibility-matrix">4. Input &amp; Output Compatibility Matrix</h2>
    <p>All Part 1–3 modules normalize input vectors automatically so practitioners can mix formats from QGIS, ArcGIS Pro, Google Earth, GPS devices, and cloud data lakes:</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Capability</th><th>Supported Formats &amp; Inputs</th><th>Automatic Behavior &amp; Guarantees</th></tr></thead>
        <tbody>
          <tr><td><strong>Multi-Layer Vector Databases</strong></td><td>GeoPackage (<code>.gpkg</code>), File Geodatabase (<code>.gdb</code>), SpatiaLite (<code>.sqlite</code>, <code>.spatialite</code>)</td><td>Preserves full attribute names (&gt;10 chars), supports <code>container/layer</code>, <code>container|layername=layer</code>, and ArcGIS Pro <code>main.&lt;layer&gt;</code> prefixes.</td></tr>
          <tr><td><strong>Single-Layer &amp; Archive Vectors</strong></td><td>Shapefile (<code>.shp</code>), zipped Shapefile/GeoJSON (<code>.zip</code>, <code>.shp.zip</code> via <code>/vsizip/</code>), GeoJSON (<code>.geojson</code>, <code>.json</code>), FlatGeobuf (<code>.fgb</code>), KML/KMZ (<code>.kml</code>, <code>.kmz</code>), GeoParquet (<code>.parquet</code>, <code>.geoparquet</code>), GML (<code>.gml</code>), GPX (<code>.gpx</code>), MapInfo (<code>.tab</code>), DXF (<code>.dxf</code>)</td><td>Emits a warning if writing <code>.shp</code> with field names &gt;10 chars; automatically transforms <code>KML</code> exports to <code>EPSG:4326</code> per KML specification. Extended drivers depend on the local GDAL build (check via <code>river-analysis doctor</code>).</td></tr>
          <tr><td><strong>Tabular Inputs &amp; Outputs</strong></td><td>CSV (<code>.csv</code>), TSV (<code>.tsv</code>), JSON (<code>.json</code>), Excel (<code>.xlsx</code>), Parquet (<code>.parquet</code>), and standalone tables inside <code>.gpkg</code> / <code>.gdb</code> / <code>.sqlite</code></td><td><code>.xlsx</code> writing uses <code>openpyxl</code> (<code>pip install "river-analysis[excel]"</code>); CSV/TSV/JSON/GeoPackage/FileGDB work with zero extra packages.</td></tr>
          <tr><td><strong>CRS &amp; Geometry Normalization</strong></td><td>Any metric UTM / Projected CRS, Web Mercator (<code>EPSG:3857</code>), or Geographic CRS (<code>EPSG:4326</code> / WGS84), plus 2D, 3D (<code>Z</code>), and measured (<code>M</code>) geometries</td><td>Strips <code>Z</code>/<code>M</code> dimensions safely on read (<code>force_2d=True</code>); automatically projects <code>EPSG:3857</code> and geographic (<code>EPSG:4326</code>) layers into local metric UTM via <code>DynamicUTMTransformer</code> with 0.0% projection bias.</td></tr>
          <tr><td><strong>Date &amp; Uncertainty Fields</strong></td><td>ISO <code>YYYY-MM-DD</code> / <code>YYYY-MM-DDTHH:MM:SSZ</code>, <code>DD/MM/YYYY</code>, <code>MM/DD/YYYY</code>, <code>15-Oct-2020</code>, integer/whole-float years (<code>2020</code>, <code>2020.0</code>); fields <code>Date</code>, <code>Year</code>, <code>survey_date</code>, or legacy attributes</td><td>Outputs canonical <code>Date</code> and <code>Uncy_m</code> attributes while silently resolving legacy field names so older shapefiles and geodatabases run with zero manual schema edits.</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="imagery-modes">5. Choose How Imagery Is Loaded</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Extraction Mode</th><th>Data Source</th><th>Account Required?</th><th>When to Use It</th></tr></thead>
        <tbody>
          <tr><td><strong>Cloud STAC (Default)</strong><br/><code>nogee_stac</code></td><td>Element 84 Earth Search (Sentinel-2 L2A, 10 m, 2016+) + Microsoft Planetary Computer (Landsat 5/7/8/9 C2 L2, 30 m, 1996–present with Landsat-7 SLC-off healing)</td><td><strong>None</strong> (100% public; optional PC key boosts rate limits)</td><td>Use for almost all runs. Streams only pixels inside your river corridor via <code>/vsicurl/</code>.</td></tr>
          <tr><td><strong>Direct Download</strong><br/><code>m2m_download</code></td><td>Copernicus Data Space Ecosystem (CDSE) &amp; USGS M2M APIs</td><td>Free CDSE / USGS account</td><td>Use if corporate firewalls block public STAC endpoints or you want local agency scene archives.</td></tr>
          <tr><td><strong>Local Imagery Folder</strong><br/><code>local_tiles</code></td><td>Pre-downloaded multi-band optical GeoTIFFs, 1-band binary water masks (<code>1=water, 0=land</code>), or cached <code>*_masks.tif</code></td><td>None (100% offline)</td><td>Use for offline runs, custom UAV/SAR water masks, or fast re-runs without re-streaming.</td></tr>
        </tbody>
      </table>
    </div>

    <h3 id="stac-decision">How Default Cloud STAC Chooses Pixels</h3>
    <p>Clear 10 m Sentinel-2 pixels are never degraded by 30 m Landsat pixels. Landsat is only blended into pixels where Sentinel-2 clouds or missing tiles exceed the 2% corridor void threshold:</p>
    {stac_mermaid}

    <h2 id="credentials">6. Optional Agency Credentials</h2>
    <p>You can skip this section entirely if you use default <strong>Cloud STAC</strong>. For <strong>Direct Download</strong> (or an optional Planetary Computer rate-limit key), credentials resolve in strict precedence order:</p>
    <ol>
      <li>Explicit Python kwargs or Tool <code>1.1</code> GUI inputs (masked via <code>GPStringHidden</code> in ArcGIS Pro).</li>
      <li>Environment variables: <code>CDSE_CLIENT_ID</code>, <code>CDSE_CLIENT_SECRET</code>, <code>CDSE_USERNAME</code>, <code>CDSE_PASSWORD</code>, <code>USGS_USERNAME</code>, <code>USGS_TOKEN</code> / <code>USGS_APP_TOKEN</code>, <code>PC_SDK_SUBSCRIPTION_KEY</code>.</li>
      <li>Explicit JSON file via <code>credentials_file</code> or <code>RIVER_ANALYSIS_CREDS</code>.</li>
      <li>User config at <code>~/.config/river_analysis/api_credentials.json</code> (copy <code>scripts/api_credentials.json.example</code> outside the repository; never commit secrets).</li>
    </ol>
    <pre><code>river-analysis check-credentials</code></pre>
    """
    return body, toc


def build_workflow_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("architecture-overview", "How Everything Connects (Data Flow)", 2),
        ("why-this-order", "Why Steps Run in This Order", 2),
        ("part1-extraction", "Part 1: Extracting River Geometry (Tool 1.1)", 2),
        ("nine-step-diagram", "The 9-Step Extraction Workflow", 3),
        ("part2-analysis", "Part 2: Measuring Change & Shape (Tools 2.1–2.4)", 2),
        ("part3-forecasting", "Part 3: Forecasting & Reporting (Tools 3.1–3.2)", 2),
        ("troubleshooting", "Common Issues & Fixes", 2),
    ]

    architecture_mermaid = _mermaid_card(
        "End-to-End Data & Layer Flow",
        """
flowchart TB
    G["Guide Polyline (UTM)<br/>+ Target Years"]:::input --> T1["Tool 1.1: Extract<br/>Cloud STAC / Local Rasters"]:::part1
    T1 --> L1["Annual_Left_Banks<br/>Annual_Right_Banks"]:::output
    T1 --> L1B["Annual_River_Polygons<br/>Annual_Centerlines"]:::output

    L1 --> T21["Tool 2.1: Bank Change<br/>Baseline · Transects · Rates"]:::part2
    T21 --> BTI["Baseline · Transects · Intersects"]:::output
    BTI --> T22["Tool 2.2: Custom Periods<br/>Adds Sub-Period NBM / EPR"]:::part2
    BTI --> T23["Tool 2.3: Morphometrics<br/>Adds Shape &amp; Curvature Fields"]:::part2
    T23 --> T24["Tool 2.4: Channel Dynamics<br/>Adds Regimes &amp; Hazard Ratings"]:::part2

    T23 --> T31["Tool 3.1: Migration Forecaster<br/>Coupled C +/- W/2 + CQR Corridors"]:::part3
    T24 --> T31
    T31 --> FC["Forecast Banklines · Centerlines<br/>Polygons · 68%/95% Hazard Corridors"]:::output
    T24 --> T32["Tool 3.2: Summary &amp; Insights<br/>Summary Tables · 300 DPI Charts"]:::part3
    T31 --> T32
""",
        subtitle="Tools 2.2, 2.3, and 2.4 add new fields directly to the Transects layer created by Tool 2.1.",
        legend=[
            ("input", "User Input"),
            ("part1", "Part 1: Extraction"),
            ("part2", "Part 2: Measurement"),
            ("part3", "Part 3: Forecasting & Reporting"),
            ("output", "Saved GIS Layers"),
        ],
    )

    nine_step_mermaid = _mermaid_card(
        "Part 1: 9-Step Extraction Workflow (Metric UTM)",
        """
flowchart TB
    subgraph PH1 ["Phase 1 — Clean the Water Mask"]
      direction LR
      S1["1. Clip Corridor &amp;<br/>Apply Exclusions"]:::part1 --> S2["2. Keep Main Channel<br/>Drop Isolated Ponds"]:::part1
    end

    subgraph PH2 ["Phase 2 — Shape the Channel Polygon"]
      direction LR
      S3["3. Keep Large Islands<br/>Fill Tiny Noise Holes"]:::part2 --> S4["4. Bridge Shadow &amp;<br/>Dam Splits"]:::part2
      S4 --> S5["5. Cut Tributary<br/>Mouths Cleanly"]:::part2 --> S6["6. Prune Side Stubs<br/>&amp; Spikes"]:::part2
    end

    subgraph PH3 ["Phase 3 — Extract Banklines &amp; Centerline"]
      direction LR
      S7["7. Prune Macro-Loops<br/>at Confluences"]:::part3 --> S8["8. Enforce Min Bank<br/>Clearance"]:::part3
      S8 --> S9["9. Snap to Wet Edge &amp;<br/>Build Centerline"]:::output
    end

    PH1 --> PH2 --> PH3
""",
        subtitle="Each phase refines the water polygon before splitting it into non-crossing Left and Right banklines.",
        legend=[
            ("part1", "Phase 1: Mask Filtering"),
            ("part2", "Phase 2: Polygon Cleaning"),
            ("part3", "Phase 3: Topology Guards"),
            ("output", "Final Vector Output"),
        ],
    )

    part23_mermaid = _mermaid_card(
        "Parts 2 & 3: From Historical Banklines to Future Forecasts",
        """
flowchart TB
    BANKS["Multi-Year Left &amp; Right Banklines"]:::input

    subgraph M2 ["Part 2 — Historical Analysis (Tools 2.1–2.4)"]
      direction LR
      T21["2.1 Baseline &amp;<br/>Non-Crossing Transects"]:::part2 --> ENR["2.2 Custom Periods<br/>2.3 29 Shape Metrics<br/>2.4 14 Regimes &amp; Hazard"]:::part2
    end

    subgraph M3 ["Part 3 — Forecasting &amp; Insights (Tools 3.1–3.2)"]
      direction LR
      T31["3.1 Coupled C +/- W/2<br/>Migration Forecast"]:::part3 --> OUT["Future Banklines · 68%/95% Corridors<br/>5 Tables · 8 Charts (300 DPI)"]:::output
    end

    BANKS --> T21
    ENR --> T31
""",
        subtitle="Because Tool 3.1 predicts centerline shift and channel width together, forecasted banks never cross.",
        legend=[
            ("input", "Bankline Input"),
            ("part2", "Part 2: Measurement"),
            ("part3", "Part 3: Forecasting"),
            ("output", "Forecast & Report Outputs"),
        ],
    )

    body = f"""
    <h1 class="page-title">Workflow &amp; Architecture</h1>
    <p class="page-lead">How RiverAnalysisTool moves from raw satellite imagery (or existing banklines) to erosion rates, channel regimes, and calibrated migration forecasts—and what happens at each step.</p>

    <h2 id="architecture-overview">How Everything Connects (Data Flow)</h2>
    <p>Each tool reads the outputs from the stage before it. If you already have multi-year Left and Right banklines, you can skip Part 1 and begin at Tool 2.1.</p>
    {architecture_mermaid}

    <h2 id="why-this-order">Why Steps Run in This Order</h2>
    <ul>
      <li><strong>Closed river polygon before banklines (Part 1):</strong> Cleaning a closed water polygon first keeps permanent islands intact inside the polygon and guarantees Left and Right banklines never cross.</li>
      <li><strong>Local metric UTM everywhere:</strong> Measuring rivers in Web Mercator (<code>EPSG:3857</code>) inflates distances by up to 41% at mid-latitudes. Parts 1 and 2 automatically project to local metric UTM (<code>dynamic_utm</code>) so widths and erosion rates reflect true ground meters.</li>
      <li><strong>Past-only features before forecasting (Part 3):</strong> Tool 3.1 predicts centerline position and log-width together (<code>C &plusmn; W/2</code>) using only historical predictors available before each time step, preventing data leakage and bankline crossings.</li>
    </ul>

    <h2 id="part1-extraction">Part 1: Extracting River Geometry (Tool 1.1)</h2>
    <p><strong>Input:</strong> One guide polyline traced roughly upstream-to-downstream in a projected CRS (such as UTM), plus your target years. Flow direction sets which side is labeled <strong>Left Bank</strong> vs. <strong>Right Bank</strong> when looking downstream.</p>
    <p><strong>How water is detected:</strong> Each year builds a per-pixel <strong>seasonal median composite</strong> of cloud-masked Sentinel-2 and Landsat water masks (default <code>10-15</code> to <code>11-30</code>, with cross-year wrapping and optional <code>exclude_months</code> for wet or ice-bound seasons). An adaptive Otsu threshold automatically adjusts between clear mountain rivers and sediment-heavy plains while staying inside safe min/max bounds (<code>otsu_rail_min</code> / <code>otsu_rail_max</code>). Outputs measure the <strong>bank-to-bank wetted envelope</strong> (similar in spirit to optical wetted-width products such as RivWidth, GRWL, and RivWidthCloud; Pavelsky &amp; Smith, 2008; Allen &amp; Pavelsky, 2018; Yang et al., 2020)—not hydraulic <em>bankfull</em> capacity (Leopold et al., 1964; Williams, 1978), not bare-bar <em>active channel</em> width (Boothroyd et al., 2021), and not island-excluded <em>effective flow width</em> (Yamazaki et al., 2014).</p>

    <h3 id="nine-step-diagram">The 9-Step Extraction Workflow</h3>
    {nine_step_mermaid}

    <div class="table-wrap">
      <table>
        <thead><tr><th>Step</th><th>What Happens</th><th>Why It Matters</th></tr></thead>
        <tbody>
          <tr><td><strong>1</strong></td><td>Clip water mask to guide corridor and erase <code>exclusion_polygons</code></td><td>Removes parallel canals, reservoirs, and ponds before vectorizing.</td></tr>
          <tr><td><strong>2</strong></td><td>Filter connected water components against the guide line</td><td>Keeps the filtered main-channel water and connected braids while dropping isolated floodplain ponds.</td></tr>
          <tr><td><strong>3</strong></td><td>Fill small speckle holes while keeping islands above <code>max_island_area_m2</code> (<code>Step3_HoleFilled_Channel_Polygons</code>)</td><td>Produces a selectively hole-filled seasonal wetted channel polygon without erasing real large river islands.</td></tr>
          <tr><td><strong>4</strong></td><td>Weld narrow bridge shadows, weir breaks, and dam spillways</td><td>Prevents artificial splits in the main channel polygon.</td></tr>
          <tr><td><strong>5</strong></td><td>Cut tributary mouths at the mainstem junction</td><td>Stops side rivers from pulling extracted banklines kilometers up a tributary.</td></tr>
          <tr><td><strong>6</strong></td><td>Prune short side stubs and pixel spikes</td><td>Smooths jagged bank edges caused by drainage ditches or inlets.</td></tr>
          <tr><td><strong>7</strong></td><td>Prune macro-loops on hyper-sinuous bends and confluences</td><td>Prevents tangled loops in the medial-axis centerline skeleton.</td></tr>
          <tr><td><strong>8</strong></td><td>Enforce <code>min_channel_clearance_m</code> between Left and Right banks</td><td>Stops banks from pinching together or crossing at narrow constrictions.</td></tr>
          <tr><td><strong>9</strong></td><td>Snap banklines to the exterior wet water edge and build medial centerline</td><td>Aligns final banklines tightly to the true water boundary with zero self-intersections.</td></tr>
        </tbody>
      </table>
    </div>

    <div class="table-wrap">
      <table>
        <thead><tr><th>Part 1 Output Layer</th><th>Geometry</th><th>Key Attributes</th><th>Used By</th></tr></thead>
        <tbody>
          <tr><td><code>Annual_Left_Banks</code></td><td>Polyline</td><td><code>Year</code>, <code>Date</code> (median scene date or window midpoint)</td><td>Tool 2.1 (<code>in_left_bank</code>)</td></tr>
          <tr><td><code>Annual_Right_Banks</code></td><td>Polyline</td><td><code>Year</code>, <code>Date</code> (median scene date or window midpoint)</td><td>Tool 2.1 (<code>in_right_bank</code>)</td></tr>
          <tr><td><code>Annual_River_Polygons</code></td><td>Polygon (small bars filled, large islands kept)</td><td><code>Year</code>, <code>Area_km2</code></td><td>Mapping, area budgets &amp; IoU checks</td></tr>
          <tr><td><code>Annual_Centerlines</code></td><td>Polyline (<code>is_simple=True</code>)</td><td><code>Year</code>, <code>Length_km</code></td><td>QA checks &amp; profile plots</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="part2-analysis">Part 2: Measuring Change &amp; Shape (Tools 2.1–2.4)</h2>
    <p>Run Tools 2.1 through 2.4 in order on the same <code>Transects</code> layer. Tools 2.2, 2.3, and 2.4 append columns directly without regenerating transect geometry:</p>
    {part23_mermaid}
    <div class="table-wrap">
      <table>
        <thead><tr><th>Tool</th><th>What It Computes</th><th>Why It Matters</th></tr></thead>
        <tbody>
          <tr><td><strong>2.1 Bank Change Analysis</strong></td><td>Width-scaled baseline, non-crossing transects, <code>NBM</code>, <code>EPR</code>, <code>LRR</code>, <code>WLR</code> (with m/yr SE)</td><td>Fixed-width baselines self-intersect on sharp bends; width-scaled baselines work cleanly from 40 m creeks to 10 km braided rivers.</td></tr>
          <tr><td><strong>2.2 Custom Period Change</strong><br/><em>(Optional)</em></td><td>Sub-period <code>NBM</code>, <code>EPR</code>, and Level-of-Detection (<code>LoD</code>) flags</td><td>Isolates abrupt shifts before vs. after dam closure, barrage construction, or a major flood.</td></tr>
          <tr><td><strong>2.3 Morphometrics</strong></td><td>Planform shape &amp; kinematics: <code>Normal_Wetted_Width_m</code> (orthogonal bank-to-bank wetted width), curvature, Hickin–Nanson <code>Rc/W</code>, sinuosity, <code>Asymmetry_Ratio</code>, speed, acceleration, upstream lags</td><td>Separates symmetrical widening from true lateral shift and flags bends in the active outer-bank erosion zone (<code>2.0 &lt;= Rc/W &lt;= 3.2</code>).</td></tr>
          <tr><td><strong>2.4 Channel Dynamics</strong></td><td>Fluvial regime classification + Bank Stability Hazard rating using <code>LoD = hypot(u1, u2)</code></td><td>Prevents sub-pixel sensor noise from being flagged as real erosion or narrowing.</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="part3-forecasting">Part 3: Forecasting &amp; Reporting (Tools 3.1–3.2)</h2>
    <ol>
      <li><strong>Tool 3.1 (Migration Forecaster):</strong> Trains coupled Centerline + Log-Width models (<code>Persistence</code>, <code>Ridge</code>, <code>Random Forest</code>, <code>HistGBR</code>, <code>Kinematic Kalman Filter</code>, <code>MLP</code>) using 5-fold spatial cross-validation. Outputs future banklines, centerlines, channel polygons, 68%/95% <strong>Conformalized Quantile Regression (CQR)</strong> setback corridors, and 3-level risk zones.</li>
      <li><strong>Tool 3.2 (Summary &amp; Visual Insights):</strong> Compiles summary tables and 300 DPI diagnostic charts ready for reports or papers.</li>
    </ol>

    <h2 id="troubleshooting">Common Issues &amp; Fixes</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Symptom</th><th>Likely Cause</th><th>Fix</th></tr></thead>
        <tbody>
          <tr><td>Off-channel ponds or canals pulled into the river polygon</td><td>Monsoon connection or dark wetland</td><td>Supply <code>exclusion_polygons</code> or raise <code>otsu_rail_min</code> slightly (e.g., <code>-0.08 &rarr; -0.04</code>).</td></tr>
          <tr><td>Cloud gaps remain even after Landsat infill</td><td>Monsoon dates selected</td><td>Move <code>season_start</code> / <code>season_end</code> to dry low-flow months, exclude wet months via <code>exclude_months</code>, and raise <code>max_cloud_cover_pct</code> to 70–80%.</td></tr>
          <tr><td>Narrow 30 m channel gets pinched or dropped</td><td>Default clearance or 30 m sensor resolution</td><td>Lower <code>min_channel_clearance_m</code> (e.g., <code>10–15 m</code>) and use Sentinel-2 (10 m) for 2016+.</td></tr>
          <tr><td>Tool 1.1 rejects guide polyline</td><td>Guide polyline is in lat/lon (<code>EPSG:4326</code>)</td><td>Reproject the guide polyline to a metric projected CRS (UTM) before running.</td></tr>
        </tbody>
      </table>
    </div>
    """
    return body, toc


def build_river_config_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("no-yaml", "Native River Configuration (No YAML Required)", 2),
        ("controls", "Native Configuration Controls", 2),
        ("tuning-guide", "Practical Tuning Guide by River Type", 2),
        ("gui-cli-python", "Using River Config in GUI, CLI & Python", 2),
        ("reusable-yaml", "Reusable YAML Export & Override Precedence", 2),
    ]

    precedence_mermaid = _mermaid_card(
        "Settings Precedence Order",
        """
flowchart LR
    DEF["1. Built-in Defaults<br/>10-15 to 11-30 · No exclusions · Cloud &lt;= 60%"]:::output --> YAML["2. Optional YAML File<br/>--config / river_config_yaml"]:::part2
    YAML --> INLINE["3. Dialog / CLI / Python<br/>(Highest Priority)"]:::part1
    INLINE --> OUT["4. Optional YAML Export<br/>--export-config-yaml"]:::part3
""",
        subtitle="Later steps override earlier steps; export the final resolved settings anytime for reuse.",
    )

    body = f"""
    <h1 class="page-title">River Configuration &amp; Tuning</h1>
    <p class="page-lead">Configure dry-season windows, cloud caps, adaptive Otsu water-threshold rails, exclusion polygons, and bank clearance directly in the ArcGIS Pro dialog, CLI, or Python—without writing YAML by hand.</p>

    <h2 id="no-yaml">Native River Configuration (No YAML Required)</h2>
    <div class="calcite-notice">
      <div class="calcite-notice-title">{_icon("information", size=16)} Works Out of the Box</div>
      You only need a projected guide polyline to run Tool 1.1. Every river-specific tuning parameter is exposed natively in the ArcGIS Pro dialog under <strong>River Configuration (Optional)</strong>, as a CLI flag, and as a Python keyword argument.
    </div>

    <h2 id="controls">Native Configuration Controls</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Setting</th><th>ArcGIS Pro Parameter</th><th>CLI Flag</th><th>Default</th><th>What It Controls</th></tr></thead>
        <tbody>
          <tr><td>Dry-Season Start</td><td><code>season_start</code></td><td><code>--season-start</code></td><td><code>10-15</code></td><td>Annual search window start (<code>MM-DD</code>)</td></tr>
          <tr><td>Dry-Season End</td><td><code>season_end</code></td><td><code>--season-end</code></td><td><code>11-30</code></td><td>Annual search window end (<code>MM-DD</code>; supports New Year wrap)</td></tr>
          <tr><td>Exclude Months</td><td><code>exclude_months</code></td><td><code>--exclude-months</code></td><td><code>None</code></td><td>Comma-separated months (<code>1–12</code> or names) skipped by satellite queries and compositing</td></tr>
          <tr><td>Cloud Ceiling</td><td><code>max_cloud_cover_pct</code></td><td><code>--max-cloud-cover-pct</code></td><td><code>60.0</code> (%)</td><td>Maximum scene cloud cover for STAC/agency queries</td></tr>
          <tr><td>Otsu Lower Rail</td><td><code>otsu_rail_min</code></td><td><code>--otsu-rail-min</code></td><td><code>-0.08</code></td><td>Prevents dark wet sand/shadows from classifying as water</td></tr>
          <tr><td>Otsu Upper Rail</td><td><code>otsu_rail_max</code></td><td><code>--otsu-rail-max</code></td><td><code>0.15</code></td><td>Prevents bright sandbars from dropping turbid river water</td></tr>
          <tr><td>Exclusion Mask</td><td><code>exclusion_polygons</code></td><td><code>--exclusion-polygons</code></td><td><code>None</code></td><td>Polygon layer erasing canals, reservoirs, or oxbow lakes</td></tr>
          <tr><td>Bank Clearance</td><td><code>min_channel_clearance_m</code></td><td><code>--min-channel-clearance-m</code></td><td><code>30.0</code> m</td><td>Minimum L/R separation preventing pinches at constrictions</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="tuning-guide">Practical Tuning Guide by River Type</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>River Environment</th><th>Recommended Adjustments</th><th>Rationale</th></tr></thead>
        <tbody>
          <tr><td><strong>South Asian / Monsoon Alluvial</strong><br/>(Ganga, Yamuna, Brahmaputra)</td><td><code>season_start='10-15'</code>, <code>season_end='12-15'</code> (or full year with <code>exclude_months=[6,7,8,9]</code>), <code>otsu_rail_min=-0.08</code>, <code>otsu_rail_max=0.15</code></td><td>Post-monsoon baseflow avoids monsoon floods and clouds while handling bright exposed braid bars.</td></tr>
          <tr><td><strong>East African Bimodal Rains</strong><br/>(Tana, Athi, Jubba)</td><td><code>season_start='01-01'</code>, <code>season_end='12-31'</code>, <code>exclude_months=[3,4,5,10,11,12]</code></td><td>One contiguous window cannot skip both rainy seasons; month exclusion cleanly restricts queries to both dry intervals.</td></tr>
          <tr><td><strong>Arctic / High-Latitude Ice-Bound</strong><br/>(Yukon, Lena, Mackenzie)</td><td><code>season_start='01-01'</code>, <code>season_end='12-31'</code>, <code>exclude_months=[11,12,1,2,3,4]</code></td><td>Excludes frozen winter months and snow-covered channel ice from optical composites.</td></tr>
          <tr><td><strong>Persistently Cloudy Tropical</strong><br/>(Amazon, Ucayali, Mekong)</td><td>Widen window (e.g., 3–4 months), set <code>max_cloud_cover_pct=75</code>, keep Landsat infill enabled</td><td>Captures enough cloud-free composite passes across fragmented dry windows.</td></tr>
          <tr><td><strong>Narrow or Confined Channels</strong><br/>(&lt; 60 m wide)</td><td>Set <code>min_channel_clearance_m=10–15</code>, prefer Sentinel-2 (10 m) for 2016+</td><td>Prevents opposing banks from snapping together at tight bends or bridge piers.</td></tr>
          <tr><td><strong>Canals, Reservoirs or Aquaculture</strong></td><td>Provide <code>exclusion_polygons</code> mask</td><td>Permanently prevents adjacent engineered water bodies from pulling banklines outward.</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="gui-cli-python">Using River Config in GUI, CLI &amp; Python</h2>
    <div class="code-tabs-box">
      <div class="code-tabs-header" role="tablist">
        <button type="button" class="code-tab-btn active" data-tab-target="rc-gui" role="tab" aria-selected="true">ArcGIS Pro GUI</button>
        <button type="button" class="code-tab-btn" data-tab-target="rc-cli" role="tab" aria-selected="false">CLI (river-analysis)</button>
        <button type="button" class="code-tab-btn" data-tab-target="rc-py" role="tab" aria-selected="false">Python API</button>
      </div>
      <div role="tabpanel" class="code-tab-panel active" data-tab-id="rc-gui">
        <p>In Tool <code>1.1 Automated River Bankline, Polygon &amp; Centerline Extractor</code>, expand <strong>River Configuration (Optional)</strong> and fill in only the overrides you need. Leave any box blank to inherit from an optional YAML config or built-in defaults.</p>
      </div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="rc-cli">
        <pre><code>river-analysis extract \\
  --guide my_river_utm.shp --start-year 2022 --end-year 2022 \\
  --season-start 01-01 --season-end 12-31 --exclude-months 6,7,8,9 \\
  --max-cloud-cover-pct 45 \\
  --otsu-rail-min -0.05 --otsu-rail-max 0.15 \\
  --exclusion-polygons lakes.gpkg/reservoirs --min-channel-clearance-m 30 \\
  --export-config-yaml my_river_config.yaml \\
  --out outputs/my_river.gpkg</code></pre>
      </div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="rc-py">
        <pre><code>from river_analysis import extract_banklines

res = extract_banklines(
    guide_polyline="my_river_utm.shp",
    start_year=2022,
    season_start="01-01",
    season_end="12-31",
    exclude_months=[6, 7, 8, 9],
    max_cloud_cover_pct=45.0,
    otsu_rail_min=-0.05,
    otsu_rail_max=0.15,
    exclusion_polygons="lakes.gpkg/reservoirs",
    min_channel_clearance_m=30.0,
    export_config_yaml="my_river_config.yaml",
    out_path="outputs/my_river.gpkg",
)</code></pre>
      </div>
    </div>

    <h2 id="reusable-yaml">Reusable YAML Export &amp; Override Precedence</h2>
    <p>Pass <code>export_config_yaml</code> (CLI <code>--export-config-yaml</code>) to save your resolved settings as a shareable <code>.yaml</code> file. Reload it later via <code>--config</code> (or <code>river_config_yaml</code> in ArcGIS Pro):</p>
    {precedence_mermaid}
    """
    return body, toc


def build_tools_index_page(tb: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("toolset-overview", "ArcGIS Pro Toolset Organization", 2),
        ("arcgis-help-behavior", "How ArcGIS Pro Tool Help Connects Here", 2),
        ("gui-design", "Expanded-by-Default GUI Design", 2),
        ("environments-matrix", "ArcGIS Pro Environments Matrix", 2),
    ]
    cards = []
    for t in tb["tools"]:
        core_count = sum(1 for p in t["params"] if p["is_core"])
        opt_count = len(t["params"]) - core_count
        cards.append(
            f'<div class="calcite-card">'
            f'<div><span class="tool-num-badge">{html.escape(t["number"])}</span> <span class="badge badge-optional">{len(t["params"])} params ({core_count} core / {opt_count} advanced)</span></div>'
            f'<h3><a href="{t["slug"]}.html">{html.escape(t["displayname"])}</a></h3>'
            f'<p>{html.escape(t["summary_text"][:190])}...</p>'
            f'<a href="{t["slug"]}.html">Open Tool Reference &rarr;</a>'
            f'</div>'
        )

    body = f"""
    <h1 class="page-title">ArcGIS Pro Geoprocessing Tool Reference</h1>
    <p class="page-lead">Parameter reference generated directly from <code>toolbox/RiverAnalysisTools.pyt</code> and its synchronized <code>toolbox/RiverAnalysisTools*.pyt.xml</code> help files.</p>

    <h2 id="toolset-overview">ArcGIS Pro Toolset Organization</h2>
    <div class="card-grid">
      {"".join(cards)}
    </div>

    <h2 id="arcgis-help-behavior">How ArcGIS Pro Tool Help Connects Here</h2>
    <div class="calcite-notice">
      <div class="calcite-notice-title">{_icon("information", size=16)} Local Tooltips + Anchored Online Deep Links</div>
      In ArcGIS Pro, clicking the <strong>?</strong> help button on any custom Python toolbox (<code>.pyt</code>) opens ArcGIS Pro's built-in local HTML rendering of the companion <code>.pyt.xml</code> metadata (ArcGIS Pro reserves direct external URL redirection for Esri system tools). RiverAnalysisTool pairs offline <code>.pyt.xml</code> tooltips with direct links in each tool summary and parameter tooltip that jump to the matching section on this site.
    </div>

    <h2 id="gui-design">Expanded-by-Default GUI Design</h2>
    <p>Every tool in <code>RiverAnalysisTools.pyt</code> places essential inputs, target years/horizons, model selection, and primary outputs at the top level (<code>category=None</code>) so users never have to hunt inside collapsed accordions for required fields. Expert controls are grouped into collapsible categories (<code>River Configuration (Optional)</code>, <code>Advanced Options</code>, and <code>API Credentials (Optional)</code>).</p>

    <h2 id="environments-matrix">ArcGIS Pro Environments Matrix</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Environment Setting</th><th>Tool 1.1</th><th>Tools 2.1–2.4</th><th>Tool 3.1</th><th>Tool 3.2</th></tr></thead>
        <tbody>
          <tr><td><code>workspace</code></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td></tr>
          <tr><td><code>scratchGDB</code></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td></tr>
          <tr><td><code>overwriteOutput</code></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td></tr>
          <tr><td><code>outputCoordinateSystem</code></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-honored">Honored</span></td><td><span class="badge badge-ignored">Ignored</span></td></tr>
          <tr><td><code>parallelProcessingFactor</code></td><td><span class="badge badge-honored">Honored (when CPU=-1)</span></td><td><span class="badge badge-ignored">Ignored</span></td><td><span class="badge badge-ignored">Ignored</span></td><td><span class="badge badge-ignored">Ignored</span></td></tr>
          <tr><td><code>extent / mask / cellSize / snapRaster</code></td><td><span class="badge badge-ignored">Ignored</span></td><td><span class="badge badge-ignored">Ignored</span></td><td><span class="badge badge-ignored">Ignored</span></td><td><span class="badge badge-ignored">Ignored</span></td></tr>
        </tbody>
      </table>
    </div>
    """
    return body, toc


def build_tool_page(
    tool: Dict[str, Any],
    prev_tool: Optional[Dict[str, Any]],
    next_tool: Optional[Dict[str, Any]],
) -> Tuple[str, List[Tuple[str, str, int]]]:
    meta = tool["meta"]
    toc: List[Tuple[str, str, int]] = [
        ("summary", "Summary", 2),
        ("usage", "Usage & Rationale", 2),
        ("parameters", f"Parameters ({len(tool['params'])})", 2),
        ("environments", "Environments", 2),
        ("syntax", "CLI & Python Syntax", 2),
        ("code-samples", "Code Samples", 2),
    ]

    cat_order: List[str] = []
    cat_params: Dict[str, List[Dict[str, Any]]] = {}
    for p in tool["params"]:
        c = p["category"]
        if c not in cat_params:
            cat_order.append(c)
            cat_params[c] = []
        cat_params[c].append(p)

    param_blocks: List[str] = []
    for cat in cat_order:
        plist = cat_params[cat]
        is_core_cat = all(p["is_core"] for p in plist)
        open_attr = " open" if is_core_cat else ""
        default_open_attr = "true" if is_core_cat else "false"
        badge_cls = "cat-badge" if is_core_cat else "cat-badge collapsed-default"
        badge_txt = "Expanded by default in ArcGIS Pro" if is_core_cat else "Collapsed by default in ArcGIS Pro"
        rows_html: List[str] = []
        for p in plist:
            req_badge = (
                '<span class="badge badge-required">Required</span>'
                if p["type"] == "Required"
                else '<span class="badge badge-optional">Optional</span>'
            )
            dir_badge = (
                '<span class="badge badge-output">Output</span>'
                if p["direction"] == "Output"
                else ""
            )
            default_repr = "None" if p["default"] in (None, "") else str(p["default"])
            choices_html = ""
            if p["choices"]:
                chips = " ".join(f"<code>{html.escape(str(c))}</code>" for c in p["choices"])
                choices_html = f'<div class="param-choices"><strong>Dropdown Options ({len(p["choices"])}):</strong> {chips}</div>'
            search_blob = html.escape(f"{p['name']} {p['displayname']} {p['datatype']} {cat}")
            pname_esc = html.escape(p["name"])
            rows_html.append(
                f'<tr class="param-row" id="param-{pname_esc}" data-search="{search_blob}">'
                f'<td class="param-name-cell">'
                f'<span class="param-display-name dialog-only">{html.escape(p["displayname"])}</span>'
                f'<span class="param-code-name python-only">{pname_esc}</span>'
                f'<a class="param-anchor-link" href="#param-{pname_esc}" title="Direct link to {pname_esc}">#</a>'
                f'<span class="param-code-name dialog-only">{pname_esc}</span>'
                f'<span class="param-display-name python-only" style="font-size:12px;color:var(--calcite-color-text-3);">{html.escape(p["displayname"])}</span>'
                f'<div class="param-badges">{req_badge}{dir_badge}</div>'
                f'<div style="font-size:11.5px;color:var(--calcite-color-text-3);margin-top:4px;">Default: <code>{html.escape(default_repr)}</code></div>'
                f'</td>'
                f'<td class="param-tooltip-body">{p["dialogReference"]}{choices_html}</td>'
                f'<td><code>{html.escape(p["datatype"])}</code></td>'
                f'</tr>'
            )
        param_blocks.append(
            f'<details class="param-group" data-default-open="{default_open_attr}"{open_attr}>'
            f'<summary class="param-category-header">'
            f'<span class="param-cat-title"><span class="param-cat-caret" aria-hidden="true">&#9662;</span>'
            f'<h3>{html.escape(cat)} ({len(plist)})</h3></span>'
            f'<span class="{badge_cls}">{badge_txt}</span>'
            f'</summary>'
            f'<div class="table-wrap param-table"><table>'
            f'<thead><tr><th>Parameter</th><th>Explanation</th><th>Data Type</th></tr></thead>'
            f'<tbody>{"".join(rows_html)}</tbody>'
            f'</table></div>'
            f'</details>'
        )

    usage_items = "".join(f"<li>{_render_inline_md(u)}</li>" for u in meta["usage"])
    env_rows = []
    for e in meta["environments"]["honored"]:
        env_rows.append(
            f'<tr><td><code>{html.escape(e["name"])}</code></td>'
            f'<td><span class="badge badge-honored">Honored</span></td>'
            f'<td>{html.escape(e["note"])}</td></tr>'
        )
    for e in meta["environments"]["ignored"]:
        env_rows.append(
            f'<tr><td><code>{html.escape(e["name"])}</code></td>'
            f'<td><span class="badge badge-ignored">Ignored</span></td>'
            f'<td>{html.escape(e["note"])}</td></tr>'
        )

    samples_html = "".join(
        f'<h3>{html.escape(s["title"])}</h3><pre><code class="language-{html.escape(s["lang"])}">{html.escape(s["code"])}</code></pre>'
        for s in meta["code_samples"]
    )

    pager_items = []
    if prev_tool:
        pager_items.append(
            f'<a class="step-pager-link prev" href="{html.escape(prev_tool["slug"])}.html">'
            f'<span class="step-pager-dir">&larr; Previous Step (Tool {html.escape(prev_tool["number"])})</span>'
            f'<span class="step-pager-title">{html.escape(prev_tool["short_title"])}</span>'
            f'</a>'
        )
    if next_tool:
        pager_items.append(
            f'<a class="step-pager-link next" href="{html.escape(next_tool["slug"])}.html">'
            f'<span class="step-pager-dir">Next Step (Tool {html.escape(next_tool["number"])}) &rarr;</span>'
            f'<span class="step-pager-title">{html.escape(next_tool["short_title"])}</span>'
            f'</a>'
        )
    pager_html = f'<nav class="step-pager" aria-label="Workflow Navigation">{"".join(pager_items)}</nav>' if pager_items else ""

    body = f"""
    <h1 class="page-title">{html.escape(tool['displayname'])}</h1>
    <div class="tool-meta-bar">
      <span class="meta-chip brand">Tool {html.escape(tool['number'])}</span>
      <span class="meta-chip teal">{html.escape(tool['part'])}</span>
      <span class="meta-chip">Class: <code>{html.escape(tool['class_name'])}</code></span>
      <span class="meta-chip">CLI: <code>{html.escape(meta['cli_command'])}</code></span>
      <span class="meta-chip">{len(tool['params'])} Parameters</span>
    </div>

    <h2 id="summary">Summary</h2>
    <div class="tool-summary-block">{tool['summary_html']}</div>

    <h2 id="usage">Usage &amp; Rationale</h2>
    <ul>{usage_items}</ul>

    <section id="parameters-section" class="view-dialog">
      <h2 id="parameters">Parameters</h2>
      <div class="param-tabs">
        <div class="tab-buttons" role="tablist">
          <button type="button" class="tab-btn active" data-param-view="dialog" role="tab">Dialog (ArcGIS Pro GUI)</button>
          <button type="button" class="tab-btn" data-param-view="python" role="tab">Python / ArcPy</button>
        </div>
        <div class="param-filter-wrap">
          <input id="param-filter-input" class="param-filter-input" type="search" placeholder="Filter {len(tool['params'])} parameters..." aria-label="Filter parameters" />
          <span id="param-filter-count" class="param-filter-count"></span>
        </div>
      </div>
      {"".join(param_blocks)}
    </section>

    <h2 id="environments">Environments</h2>
    <p>ArcGIS Pro geoprocessing environment behavior for <code>{html.escape(tool['class_name'])}</code>:</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Environment</th><th>Status</th><th>Behavior</th></tr></thead>
        <tbody>{"".join(env_rows)}</tbody>
      </table>
    </div>

    <h2 id="syntax">CLI &amp; Python Syntax</h2>
    <div class="code-tabs-box">
      <div class="code-tabs-header" role="tablist">
        <button type="button" class="code-tab-btn active" data-tab-target="syn-cli" role="tab" aria-selected="true">CLI (river-analysis)</button>
        <button type="button" class="code-tab-btn" data-tab-target="syn-py" role="tab" aria-selected="false">Python (Zero ArcPy)</button>
        <button type="button" class="code-tab-btn" data-tab-target="syn-arcpy" role="tab" aria-selected="false">ArcGIS Pro (arcpy)</button>
      </div>
      <div role="tabpanel" class="code-tab-panel active" data-tab-id="syn-cli"><pre><code>{html.escape(meta['syntax_cli'])}</code></pre></div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="syn-py"><pre><code>{html.escape(meta['syntax_python'])}</code></pre></div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="syn-arcpy"><pre><code>{html.escape(meta['syntax_arcpy'])}</code></pre></div>
    </div>

    <h2 id="code-samples">Code Samples</h2>
    {samples_html}

    <div class="issue-banner">
      <div class="issue-banner-text">
        <h3>{_icon("debug", size=16)} Found a Bug or Need a Feature in Tool {html.escape(tool['number'])}?</h3>
        <p>Attach your redacted <code>GpMessages/{html.escape(tool['class_name'])}_*.log</code>, <code>river-analysis doctor</code> output, and screenshots so we can reproduce it quickly.</p>
      </div>
      <div class="issue-banner-actions">
        <a class="btn-outline" href="{GITHUB_ISSUES_URL}?template=bug_report.yml&amp;title=[Bug]%20{html.escape(tool['class_name'])}:%20" target="_blank" rel="noopener">{_icon("debug", size=14)} Report Bug for {html.escape(tool['class_name'])}</a>
        <a class="btn-outline" href="{GITHUB_ISSUES_URL}?template=feature_request.yml" target="_blank" rel="noopener">{_icon("lightbulb", size=14)} Request Feature</a>
        <a class="btn-outline" href="../support-and-issues.html">{_icon("file-text", size=14)} Proofs Guide</a>
      </div>
    </div>

    {pager_html}
    """
    return body, toc


def build_cli_and_python_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("cli-commands", "Open-Source CLI (river-analysis)", 2),
        ("python-pipeline", "RiverPipeline Python API (Zero ArcPy)", 2),
        ("logging", "Structured Logging & Debugging", 2),
        ("headless-pyt", "Headless Toolbox CLI (run_toolbox_cli.py)", 2),
    ]
    body = """
    <h1 class="page-title">CLI &amp; Python API Reference</h1>
    <p class="page-lead">Run every capability in Parts 1–3 without ArcGIS Pro or ArcPy using the <code>river-analysis</code> Click CLI or the <code>river_analysis</code> Python library.</p>

    <h2 id="cli-commands">Open-Source CLI (<code>river-analysis</code>)</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Group</th><th>Command</th><th>Tool Parity</th><th>Description</th></tr></thead>
        <tbody>
          <tr><td>Part 1</td><td><code>river-analysis extract</code></td><td>Tool 1.1</td><td>9-Step Polygon-First river extraction via Cloud STAC, Direct Download, or Local Tiles</td></tr>
          <tr><td>Part 2</td><td><code>river-analysis change</code></td><td>Tool 2.1</td><td>Scale-invariant baseline, non-crossing transects &amp; migration rates</td></tr>
          <tr><td>Part 2</td><td><code>river-analysis custom-period</code></td><td>Tool 2.2</td><td>Pairwise &amp; event-driven sub-period NBM/EPR/LoD change</td></tr>
          <tr><td>Part 2</td><td><code>river-analysis morphometrics</code></td><td>Tool 2.3</td><td>Planform morphodynamic &amp; kinematic fields (Rc/W, Normal_Wetted_Width_m)</td></tr>
          <tr><td>Part 2</td><td><code>river-analysis dynamics</code></td><td>Tool 2.4</td><td>Physical-LoD fluvial regime classification &amp; stability hazards</td></tr>
          <tr><td>Part 3</td><td><code>river-analysis forecast</code></td><td>Tool 3.1</td><td>Strictly causal coupled C&plusmn;W/2 ML/KF forecasting &amp; CQR corridors</td></tr>
          <tr><td>Part 3</td><td><code>river-analysis summarize</code></td><td>Tool 3.2</td><td>Summary tables &amp; 300 DPI diagnostic charts</td></tr>
          <tr><td>Diagnostics</td><td><code>river-analysis doctor</code></td><td>—</td><td>Pre-flight package, GDAL driver, write-access &amp; STAC network checks</td></tr>
          <tr><td>Diagnostics</td><td><code>river-analysis check-credentials</code></td><td>—</td><td>Inspects resolved CDSE/USGS/Planetary Computer credentials (redacted)</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="python-pipeline"><code>RiverPipeline</code> Python API (Zero ArcPy)</h2>
    <p><code>RiverPipeline</code> runs the full workflow into a GeoPackage (<code>.gpkg</code>) or OpenFileGDB (<code>.gdb</code>):</p>
    <div class="code-tabs-box">
      <div class="code-tabs-header" role="tablist">
        <button type="button" class="code-tab-btn active" data-tab-target="py-suite" role="tab" aria-selected="true">One-Call Suite (Parts 2–3)</button>
        <button type="button" class="code-tab-btn" data-tab-target="py-step" role="tab" aria-selected="false">Step-by-Step (Parts 1–3)</button>
      </div>
      <div role="tabpanel" class="code-tab-panel active" data-tab-id="py-suite">
        <pre><code>from river_analysis import RiverPipeline

pipe = RiverPipeline(workspace_dir="./outputs/yamuna_run", output_format="gpkg")
results = pipe.run_post_extraction_suite(
    left_bank="sample_data/left_bank.shp",
    right_bank="sample_data/right_bank.shp",
    date_field="Date",
    transect_spacing=200.0,
    forecast_horizons="2026;2030;2035",
    model_family="Gradient Boosting (HistGBR)",
    strict_causal_features=True,
    uncertainty_method="cqr",
)</code></pre>
      </div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="py-step">
        <pre><code>from river_analysis import RiverPipeline

pipe = RiverPipeline(workspace_dir="./outputs/full_run", output_format="gpkg")
ex = pipe.extract(guide_polyline="guide_utm.shp", start_year=2020, end_year=2023)
ch = pipe.analyze_change(ex.left_bank_path, ex.right_bank_path, transect_spacing=200.0)
pipe.custom_period_change(ch.transects_path, ch.intersects_path, ch.baseline_path)
pipe.morphometrics(ch.transects_path, ch.intersects_path, ch.baseline_path)
pipe.dynamics(ch.transects_path)
fc = pipe.forecast(ch.transects_path, ch.intersects_path, ch.baseline_path, forecast_horizons="2026;2030;2035")
pipe.summarize(ch.transects_path, forecast_result=fc)</code></pre>
      </div>
    </div>

    <h2 id="logging">Logging &amp; Debugging</h2>
    <p>Pass logging flags before any subcommand to record a full debug trace:</p>
    <pre data-lang="Bash"><code class="language-bash">river-analysis --log-level DEBUG --log-file run_debug.log \\
  extract --guide guide_utm.shp \\
  --start-year 2022 --out outputs/river.gpkg</code></pre>

    <h2 id="headless-pyt">Headless Toolbox CLI (<code>scripts/run_toolbox_cli.py</code>)</h2>
    <p>Run any of the 7 <code>RiverAnalysisTools.pyt</code> tools from PowerShell or Bash without opening ArcGIS Pro:</p>
    <pre data-lang="Bash"><code class="language-bash">python scripts/run_toolbox_cli.py --list-tools
python scripts/run_toolbox_cli.py bank-change --use-headless \\
  --in-left-bank sample_data/left_bank.shp \\
  --in-right-bank sample_data/right_bank.shp \\
  --date-field Date --transect-spacing "200 Meters" \\
  --out-baseline outputs/sample.gdb/Baseline \\
  --out-transects outputs/sample.gdb/Transects \\
  --out-intersects outputs/sample.gdb/Intersects</code></pre>
    """
    return body, toc


def build_ai_agents_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("bootstrap-prompt", "1. Quick-Start Prompt", 2),
        ("cli-skill-setup", "2. CLI Install & Global Skill Setup", 2),
        ("task-prompts", "3. Task Prompts", 2),
        ("supported-agents", "4. Supported AI Coding Agents", 2),
        ("skill-references", "5. Skill Reference Files", 2),
    ]
    body = """
    <h1 class="page-title">Getting Started with AI Coding Agents</h1>
    <p class="page-lead">Use <strong>Antigravity</strong>, <strong>Claude Code</strong>, <strong>OpenAI Codex</strong>, <strong>Cursor</strong>, or <strong>GitHub Copilot</strong> to install RiverAnalysisTool, check your Python/GDAL environment, extract banklines, and run migration forecasts.</p>

    <h2 id="bootstrap-prompt">1. Quick-Start Prompt</h2>
    <p>On a fresh machine where the repository is not cloned yet, copy and paste this prompt directly into a new agent session:</p>
    <pre class="wrap-pre" data-lang="Prompt"><code class="language-text">Set up and verify RiverAnalysisTool in this workspace:
1. Clone https://github.com/korporalK/RiverAnalysisTool.git into ./RiverAnalysisTool (or pull latest origin/main if it already exists).
2. Read ./RiverAnalysisTool/AGENTS.md and ./RiverAnalysisTool/.agents/skills/river-analysis/SKILL.md before running commands.
3. Find or create a Python 3.9-3.13 environment with GDAL (`osgeo.gdal`, `osgeo.ogr`), and install `pip install -e "./RiverAnalysisTool[ml]"` (or `conda env create -f ./RiverAnalysisTool/environment.yml`).
4. Run `river-analysis doctor --check-network` and report the output.
5. Run a Part 2-3 test on `./RiverAnalysisTool/sample_data/left_bank.shp` and `right_bank.shp` into `./RiverAnalysisTool/outputs/agent_quickstart.gpkg` and summarize the output layers, migration rates, and forecast horizons.</code></pre>

    <h2 id="cli-skill-setup">2. CLI Install &amp; Global Skill Setup</h2>
    <p>Once cloned locally, agents opened inside the repo automatically pick up <code>AGENTS.md</code>, <code>CLAUDE.md</code>, <code>.github/copilot-instructions.md</code>, and <code>.agents/skills/river-analysis/SKILL.md</code>. To make the skill available in <strong>any folder</strong> on your machine, copy it into your global skills directory:</p>
    <div class="code-tabs-box">
      <div class="code-tabs-header" role="tablist">
        <button type="button" class="code-tab-btn active" data-tab-target="agent-cli-win" role="tab" aria-selected="true">Windows (PowerShell)</button>
        <button type="button" class="code-tab-btn" data-tab-target="agent-cli-unix" role="tab" aria-selected="false">Linux / macOS (Bash)</button>
      </div>
      <div role="tabpanel" class="code-tab-panel active" data-tab-id="agent-cli-win">
        <pre data-lang="PowerShell"><code class="language-powershell">git clone https://github.com/korporalK/RiverAnalysisTool.git
cd RiverAnalysisTool
pip install -e ".[ml,excel]"
river-analysis doctor --check-network

# Optional: install skill globally for Antigravity &amp; Claude Code
New-Item -ItemType Directory -Force "$HOME\\.gemini\\antigravity\\skills" | Out-Null
Copy-Item -Recurse -Force ".agents\\skills\\river-analysis" \\
  "$HOME\\.gemini\\antigravity\\skills\\river-analysis"
New-Item -ItemType Directory -Force "$HOME\\.claude\\skills" | Out-Null
Copy-Item -Recurse -Force ".agents\\skills\\river-analysis" \\
  "$HOME\\.claude\\skills\\river-analysis"</code></pre>
      </div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="agent-cli-unix">
        <pre data-lang="Bash"><code class="language-bash">git clone https://github.com/korporalK/RiverAnalysisTool.git
cd RiverAnalysisTool
pip install -e ".[ml,excel]"
river-analysis doctor --check-network

# Optional: install skill globally for Antigravity &amp; Claude Code
mkdir -p ~/.gemini/antigravity/skills ~/.claude/skills
cp -r .agents/skills/river-analysis ~/.gemini/antigravity/skills/
cp -r .agents/skills/river-analysis ~/.claude/skills/</code></pre>
      </div>
    </div>

    <h2 id="task-prompts">3. Task Prompts</h2>
    <p>Choose a task below and copy the prompt into your agent once installed:</p>
    <div class="code-tabs-box">
      <div class="code-tabs-header" role="tablist">
        <button type="button" class="code-tab-btn active" data-tab-target="prompt-setup" role="tab" aria-selected="true">Environment Check</button>
        <button type="button" class="code-tab-btn" data-tab-target="prompt-extract" role="tab" aria-selected="false">Extract New River (Part 1)</button>
        <button type="button" class="code-tab-btn" data-tab-target="prompt-forecast" role="tab" aria-selected="false">Analyze &amp; Forecast (Parts 2–3)</button>
        <button type="button" class="code-tab-btn" data-tab-target="prompt-debug" role="tab" aria-selected="false">Debug Logs</button>
      </div>
      <div role="tabpanel" class="code-tab-panel active" data-tab-id="prompt-setup">
        <pre class="wrap-pre" data-lang="Prompt"><code class="language-text">Read .agents/skills/river-analysis/SKILL.md and references/troubleshooting.md. Run `river-analysis doctor --check-network` and `river-analysis check-credentials`, and report whether Cloud STAC and OGR vector drivers (GPKG, OpenFileGDB, FlatGeobuf, Shapefile, GeoJSON) are ready.</code></pre>
      </div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="prompt-extract">
        <pre class="wrap-pre" data-lang="Prompt"><code class="language-text">Read .agents/skills/river-analysis/references/extraction.md. Run Tool 1.1 (`river-analysis extract`) using my guide line at &lt;path/to/guide.geojson&gt; for years 2019 to 2024 with dry-season dates 10-15 to 12-15 (or full year with --exclude-months 6,7,8,9), cloud cap 50%, export the resolved YAML config, and save outputs to outputs/my_river.gpkg. Report year coverage and bankline checks.</code></pre>
      </div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="prompt-forecast">
        <pre class="wrap-pre" data-lang="Prompt"><code class="language-text">Read .agents/skills/river-analysis/references/analysis.md and references/forecasting.md. Run Tools 2.1 through 3.2 on sample_data/left_bank.shp and sample_data/right_bank.shp into outputs/yamuna_run.gpkg with 200 m transects, causal features enabled, and CQR corridors for 2026;2030;2035. Summarize top erosion zones and model accuracy.</code></pre>
      </div>
      <div role="tabpanel" class="code-tab-panel" data-tab-id="prompt-debug">
        <pre class="wrap-pre" data-lang="Prompt"><code class="language-text">Read .agents/skills/river-analysis/references/troubleshooting.md. Inspect the newest log file in GpMessages/, run `river-analysis doctor --json`, identify the root cause of the error, and suggest the exact fix.</code></pre>
      </div>
    </div>

    <h2 id="supported-agents">4. Supported AI Coding Agents</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>AI Coding Agent</th><th>Entry File</th><th>How It Works</th></tr></thead>
        <tbody>
          <tr><td><strong>Antigravity</strong></td><td><code>.agents/skills/river-analysis/SKILL.md</code></td><td>Loads the skill and <code>references/</code> files automatically inside the repo or from <code>~/.gemini/antigravity/skills/</code>.</td></tr>
          <tr><td><strong>OpenAI Codex</strong></td><td><code>AGENTS.md</code> &rarr; <code>.agents/skills/river-analysis/SKILL.md</code></td><td>Reads <code>AGENTS.md</code>, which points directly to the skill instructions.</td></tr>
          <tr><td><strong>Claude Code</strong></td><td><code>CLAUDE.md</code> &amp; <code>.claude/skills/river-analysis/SKILL.md</code></td><td>Loads the Claude Code skill link and repository instructions.</td></tr>
          <tr><td><strong>GitHub Copilot</strong></td><td><code>.github/copilot-instructions.md</code></td><td>Applies CLI, Python library, and troubleshooting rules automatically.</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="skill-references">5. Skill Reference Files</h2>
    <p>Topic-specific guides live under <code>.agents/skills/river-analysis/references/</code>:</p>
    <div class="card-grid">
      <div class="calcite-card"><h3><code>extraction.md</code></h3><p>Part 1 Cloud STAC, Direct Download, Local Tiles, River Config, and corridor tiling.</p></div>
      <div class="calcite-card teal"><h3><code>analysis.md</code></h3><p>Part 2 bank change, custom periods, morphometrics, LoD, and channel regimes.</p></div>
      <div class="calcite-card"><h3><code>forecasting.md</code></h3><p>Part 3 coupled ML/Kalman forecasting, CQR corridors, summary tables, and charts.</p></div>
      <div class="calcite-card teal"><h3><code>troubleshooting.md</code></h3><p><code>river-analysis doctor</code>, credentials, GeoPackage layer names, and <code>GpMessages/</code> logs.</p></div>
      <div class="calcite-card"><h3><code>data-packs.md</code></h3><p>Install shared Google Drive Results Packs from Downloads and relink <code>River_Migration.aprx</code> paths.</p></div>
    </div>
    """
    return body, toc


def build_examples_and_benchmarks_page(bm: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("v1-proofs", "Before vs. After Benchmark Results", 2),
        ("ghaghra-ml", "6-Model Forecast Benchmark (Ghaghra)", 2),
        ("case-studies", "River Case Studies", 2),
        ("limitations", "Known Limitations", 2),
    ]

    after = bm["after_json"]
    p1_tiles = after["part1"]["tiles"]
    p2_yamuna = after["part2"]["sample_data_yamuna"]
    p2_narrow = after["part2"]["narrow_river_40m"]
    p2_45n = after["part2"]["high_lat_45n_web_mercator"]
    p3_gh = after["part3"]["ghaghra_ayodhya"]
    p3_narrow = after["part3"]["narrow_river_40m_forecast"]

    def pick_csv_rows(rows: List[Dict[str, str]], wanted: Sequence[Tuple[str, str]]) -> str:
        out = []
        for r in rows:
            for c_sub, m_sub in wanted:
                if c_sub in r["Case"] and r["Metric"] == m_sub:
                    out.append(
                        f"<tr><td>{html.escape(r['Case'])}</td><td>{html.escape(r['Metric'])}</td>"
                        f"<td><code>{html.escape(r['Before_70b18a1'])}</code></td>"
                        f"<td><strong><code>{html.escape(r['After_V1'])}</code></strong></td>"
                        f"<td>{html.escape(r['Delta'])}</td></tr>"
                    )
        return "".join(out)

    p1_table = pick_csv_rows(bm["part1_csv"], [
        ("Brahmaputra", "Area CRS Bias vs UTM (%)"),
        ("Brahmaputra", "LB Wet-Edge P90 (m)"),
        ("Brahmaputra", "Vertices <= 50 m of Water (%)"),
        ("Yangtze", "Area CRS Bias vs UTM (%)"),
        ("Yangtze", "LB Wet-Edge P90 (m)"),
        ("Ucayali", "RB Wet-Edge P90 (m)"),
        ("Unit / Invariant", "Snap 120 m Gap Remaining Offset (m)"),
    ])

    p2_table = pick_csv_rows(bm["part2_csv"], [
        ("High-Latitude 45N", "width_bias_pct"),
        ("High-Latitude 45N", "shift_bias_pct"),
        ("Narrow River", "tight_40m_bend_transects"),
        ("2-Epoch", "fractional_epr_bias_pct"),
        ("2-Epoch", "omega_tool21_vs_22_max_diff_m"),
        ("Yamuna Sample", "narrowing_high_crit_hazard_pct"),
    ])

    p3_table = pick_csv_rows(bm["part3_csv"], [
        ("Ghaghra Ayodhya", "histgbr_centerline_rmse_m"),
        ("Ghaghra Ayodhya", "histgbr_centerline_r2"),
        ("Ghaghra Ayodhya", "uncertainty_2040_2050_delta_m"),
        ("Ghaghra Ayodhya", "cqr_empirical_cov95_pct"),
        ("Ghaghra Ayodhya", "spatial_cv_rmse_m"),
        ("Narrow River Forecast", "width_inflation_pct"),
    ])

    ml_rows = []
    rmse_bars = []
    iou_bars = []
    records = p3_gh["benchmark_records"]
    max_rmse = max(float(r["Centerline_RMSE_m"]) for r in records) or 1.0
    min_rmse = min(float(r["Centerline_RMSE_m"]) for r in records)
    max_iou = max(float(r["Polygon_IoU"]) for r in records)

    for rec in records:
        rmse = float(rec["Centerline_RMSE_m"])
        iou = float(rec["Polygon_IoU"])
        ml_rows.append(
            f"<tr>"
            f"<td><strong>{html.escape(str(rec['Model']))}</strong></td>"
            f"<td>{rmse:.2f} m</td>"
            f"<td>{rec['Centerline_R2']:.4f}</td>"
            f"<td>{rec['Width_RMSE_m']:.2f} m</td>"
            f"<td>{rec['Left_Bank_RMSE_m']:.2f} m</td>"
            f"<td>{rec['Right_Bank_RMSE_m']:.2f} m</td>"
            f"<td>{iou:.4f}</td>"
            f"</tr>"
        )
        rmse_pct = max(8.0, min(100.0, (rmse / max_rmse) * 100.0))
        iou_pct = max(8.0, min(100.0, iou * 100.0))
        rmse_cls = "bar-fill best" if rmse == min_rmse else "bar-fill"
        iou_cls = "bar-fill best" if iou == max_iou else "bar-fill"
        rmse_bars.append(
            f'<div class="bar-chart-row">'
            f'<span class="bar-label">{html.escape(str(rec["Model"]))}</span>'
            f'<div class="bar-track"><div class="{rmse_cls}" style="width:{rmse_pct:.1f}%"></div></div>'
            f'<span class="bar-val">{rmse:.2f} m</span>'
            f'</div>'
        )
        iou_bars.append(
            f'<div class="bar-chart-row">'
            f'<span class="bar-label">{html.escape(str(rec["Model"]))}</span>'
            f'<div class="bar-track"><div class="{iou_cls}" style="width:{iou_pct:.1f}%"></div></div>'
            f'<span class="bar-val">{iou:.4f}</span>'
            f'</div>'
        )

    body = f"""
    <h1 class="page-title">Examples, Benchmarks &amp; Known Limitations</h1>
    <p class="page-lead">Every metric below is read directly from <code>docs/benchmarks/v1_before_after_*.csv</code> and <code>docs/benchmarks/v1_after_results.json</code> at site build time. Click any figure below to inspect it at full resolution.</p>

    <div class="stat-grid">
      <div class="stat-card"><div class="stat-value">{p1_tiles['brahmaputra_tile06']['wet_lb_p50_m']} m</div><div class="stat-label">Brahmaputra LB Wet-Edge P50 (0.0% CRS bias)</div></div>
      <div class="stat-card"><div class="stat-value">{p2_45n['width_bias_pct']}%</div><div class="stat-label">45&deg;N Width Bias (down from +41.72%)</div></div>
      <div class="stat-card"><div class="stat-value">{p3_gh['cqr_empirical_cov95_pct']}%</div><div class="stat-label">Ghaghra CQR 95% Empirical Coverage</div></div>
      <div class="stat-card"><div class="stat-value">{p3_narrow['width_inflation_pct']}%</div><div class="stat-label">40 m River Width Inflation (down from +150%)</div></div>
    </div>

    <h2 id="v1-proofs">Version 1 Before vs. After Quantitative Proofs</h2>

    <h3>Part 1 — Metric CRS, HAND Barrier &amp; Wet-Edge Adherence</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Benchmark Case</th><th>Metric</th><th>Before (70b18a1)</th><th>After (V1)</th><th>Delta</th></tr></thead>
        <tbody>{p1_table}</tbody>
      </table>
    </div>
    <figure class="doc-figure">
      <img src="assets/img/v1_before_after_part1_extraction.png" alt="Version 1 Part 1 Before vs After Proof" />
      <figcaption><strong>Part 1 Proof:</strong> Elimination of Web Mercator area/length bias (Brahmaputra +26.15% &rarr; 0.0%, Yangtze +35.88% &rarr; 0.0%), upgraded flow-conditioned HAND barrier, and exterior-only transverse snapping.</figcaption>
    </figure>

    <h3>Part 2 — Scale-Invariance, 45&deg;N UTM Reprojection &amp; Physical LoD</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Benchmark Case</th><th>Metric</th><th>Before (70b18a1)</th><th>After (V1)</th><th>Delta</th></tr></thead>
        <tbody>{p2_table}</tbody>
      </table>
    </div>
    <figure class="doc-figure">
      <img src="assets/img/v1_before_after_part2_morphometrics.png" alt="Version 1 Part 2 Before vs After Proof" />
      <figcaption><strong>Part 2 Proof:</strong> Zero projection bias at 45&deg;N ({p2_45n['reported_width_m']} m vs true {p2_45n['true_width_m']} m), narrow 40 m tight-bend rescue ({p2_narrow['tight_40m_bend_transects']} transects vs 0), Yamuna physical LoD ({p2_yamuna['lod_2013_2022_m']} m), and 0.0 m Tool 2.1 vs 2.2 Omega parity.</figcaption>
    </figure>

    <h3>Part 3 — Strictly Causal ML, Growing CQR Horizons &amp; Narrow-River Scaling</h3>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Benchmark Case</th><th>Metric</th><th>Before (70b18a1)</th><th>After (V1)</th><th>Delta</th></tr></thead>
        <tbody>{p3_table}</tbody>
      </table>
    </div>
    <figure class="doc-figure">
      <img src="assets/img/v1_before_after_part3_forecasting.png" alt="Version 1 Part 3 Before vs After Proof" />
      <figcaption><strong>Part 3 Proof:</strong> Strictly causal features by default, growing CQR 95% setback corridors (2040&rarr;2050 delta +{p3_gh['uncertainty_2040_2050_delta_m']} m), 5-fold Spatial-Block CV ({p3_gh['spatial_cv_rmse_m']} m), and 0.0% width inflation on 40 m narrow rivers.</figcaption>
    </figure>

    <h2 id="ghaghra-ml">Strict-Causal 6-Model ML Benchmark (Ghaghra Ayodhya, 13 Epochs, {p3_gh['n_training_rows']:,} Rows)</h2>
    <div class="card-grid">
      <div class="bar-chart-card">
        <div class="bar-chart-title">Centerline Forecast RMSE (m) — Lower is Better</div>
        {"".join(rmse_bars)}
      </div>
      <div class="bar-chart-card">
        <div class="bar-chart-title">Predicted Channel Polygon IoU — Higher is Better</div>
        {"".join(iou_bars)}
      </div>
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Model</th><th>Centerline RMSE</th><th>Centerline R&sup2;</th><th>Width RMSE</th><th>Left Bank RMSE</th><th>Right Bank RMSE</th><th>Polygon IoU</th></tr></thead>
        <tbody>{"".join(ml_rows)}</tbody>
      </table>
    </div>
    <figure class="doc-figure">
      <img src="assets/img/v1_before_after_ghaghra_ml_and_scaling.png" alt="Ghaghra Strict-Causal 6-Model Benchmark & Scaling Curves" />
      <figcaption><strong>Ghaghra Benchmark:</strong> Strict-causal 6-model comparison and 25%–100% training data scaling curves with bilateral Left/Right bank RMSE and Polygon IoU evaluation.</figcaption>
    </figure>

    <h2 id="case-studies">Good vs. Challenging &amp; Edge-Case Visual Atlas</h2>
    <p>Empirical case studies from Brahmaputra–Jamuna, Yangtze, Ucayali, and Yamuna illustrating both clean successes and genuine geomorphic edge cases:</p>

    <figure class="doc-figure">
      <img src="assets/img/audit_fig01_step1_step2_ponds_good_vs_edge.png" alt="Steps 1-2 Pond Rejection vs Edge Pockets" />
      <figcaption><strong>Steps 1–2 (Good vs. Edge):</strong> Clean rejection of 844 Jiayu/Honghu aquaculture ponds on the Yangtze vs. an 11.17 km&sup2; Jiujiang floodplain pocket intentionally retained past Step 2 and deferred to Step 5/8 pruning.</figcaption>
    </figure>

    <figure class="doc-figure">
      <img src="assets/img/audit_fig02_step3_step4_islands_bridges_dam_weld.png" alt="Steps 3-4 Majuli Islands and Gezhouba Dam Weld" />
      <figcaption><strong>Steps 3–4 (Good &amp; Engineering Landmark):</strong> Majuli Island negative-control preservation (0 violations) alongside Gezhouba Dam spillway gap welding (12.6 m &amp; 79.7 m) bounded by bedrock topography.</figcaption>
    </figure>

    <figure class="doc-figure">
      <img src="assets/img/audit_fig03_step5_step6_step8_loop_pruning.png" alt="Steps 5-8 Confluence Resection and Ucayali Loop Pruning" />
      <figcaption><strong>Steps 5–8 (Good vs. Edge):</strong> Wuhan–Han River 49.83 km tributary loop cleanly severed across its 305.7 m mouth vs. hyper-sinuous Ucayali oxbow/chute belt where stubs, confluence loops, and macro-loops all fire within 11 km.</figcaption>
    </figure>

    <figure class="doc-figure">
      <img src="assets/img/audit_fig04_step9_wet_edge_good_vs_bad.png" alt="Step 9 Wet-Edge Alignment and Dual-Track Divergence" />
      <figcaption><strong>Step 9 (Wet-Edge Adherence):</strong> Tight bankline alignment along the active wetted perimeter contrasted with braided dual-track divergence zones.</figcaption>
    </figure>

    <figure class="doc-figure">
      <img src="assets/img/audit_fig05_part2_part3_transects_regimes_forecast.png" alt="Parts 2-3 Transects, Regimes and Coupled Forecast" />
      <figcaption><strong>Parts 2–3 End-to-End (Yamuna <code>sample_data/</code>):</strong> Non-crossing orthogonal transects, 14-regime hazard classification, and coupled C&plusmn;W/2 forecast corridors.</figcaption>
    </figure>

    <h2 id="limitations">Known Limitations</h2>
    <div class="calcite-notice warning">
      <div class="calcite-notice-title">{_icon("exclamation-mark-triangle", size=16)} Scope &amp; Physical Limits (v{html.escape(_read_package_version())})</div>
      Where optical satellite extraction and 1D transect forecasting have natural boundaries:
    </div>
    <ul>
      <li><strong>Optical Cloud Penetration:</strong> Sentinel-2 and Landsat are passive optical sensors. Persistently cloudy monsoon windows can still leave voids even after Landsat infill; choose dry-season windows (<code>season_start</code>/<code>season_end</code>) or supply pre-classified SAR water masks via Local Imagery Folder mode.</li>
      <li><strong>Discharge / Stage Normalization &amp; Width Terminology:</strong> Outputs represent a <strong>seasonal median-composite bank-to-bank wetted footprint</strong> (<code>Normal_Wetted_Width_m</code> includes enclosed mid-channel islands/bars; small holes are filled while large islands stay in <code>Annual_River_Polygons</code>). This is <em>not</em> hydraulic <strong>bankfull width</strong> (which requires topographic/field bank-top indicators; Leopold et al., 1964; Williams, 1978), <em>not</em> island-excluded <strong>effective flow width</strong> (Yamazaki et al., 2014), and <em>not</em> bare-bar <strong>active channel width</strong> (Boothroyd et al., 2021). Multi-year wetted width reflects both geomorphic change and river stage <code>Q(t)</code>; use a consistent low-flow window (and <code>exclude_months</code> where needed) across years.</li>
      <li><strong>Hydrologically Merged Floodplains:</strong> If breached levees or monsoon flooding physically connect aquaculture ponds or paddy fields to the mainstem in the water mask, use <code>exclusion_polygons</code> to mask off-channel water cleanly.</li>
      <li><strong>1D Continuous Migration vs. Sudden 2D Avulsions/Cut-offs:</strong> Tool 3.1 models continuous lateral bank migration and width evolution along non-crossing orthogonal rays. Sudden neck cut-offs or multi-kilometer avulsion jumps are outside 1D ray-based extrapolation (captured conservatively as wider CQR uncertainty corridors).</li>
      <li><strong>Copernicus GLO-30 DSM Canopy Bias:</strong> Optional HAND terrain barriers use GLO-30 (a Digital Surface Model, not bare-earth). In densely forested tropical floodplains, tall riparian canopy can elevate DSM pixels; supply a bare-earth DEM via <code>dem_path</code> when available.</li>
    </ul>
    """
    return body, toc


def build_roadmap_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("river-corpus", "Next Major Release: Shared Global River Corpus Server", 2),
        ("corpus-how", "How the Shared Global River Corpus Works", 2),
        ("upcoming-milestones", "Upcoming Release Milestones", 2),
    ]

    corpus_mermaid = _mermaid_card(
        "Shared Global River Corpus Lookup & Sharing Flow",
        """
flowchart TB
    REQ["User Requests River X (2016–2024)<br/>ArcGIS Pro · CLI · Python"]:::input --> Q{"Query Shared Global<br/>River Corpus Server"}:::decision
    Q -- "Cache HIT (e.g. 2016–2022)" --> FETCH["Download Verified Polygons,<br/>Banklines &amp; Centerlines in Seconds"]:::part1
    Q -- "Cache MISS (e.g. 2023–2024)" --> RUN["Run Tool 1.1 Cloud STAC<br/>9-Step Extraction Locally"]:::part2
    RUN -. "Optional Opt-In Upload" .-> Q
    FETCH --> P23["Continue Directly to<br/>Part 2 (Tools 2.1–2.4) &amp; Part 3 (Tools 3.1–3.2)"]:::part3
    RUN --> P23
""",
        subtitle="Reuse verified river-year vectors when available; only process missing years locally.",
    )

    body = f"""
    <h1 class="page-title">Roadmap &amp; Shared Global River Corpus Server</h1>
    <p class="page-lead">Building on v{html.escape(_read_package_version())} Alpha, upcoming releases focus on v1.0.0 stabilization and avoiding duplicate satellite processing through a community-backed <strong>Shared Global River Corpus Server</strong>.</p>

    <h2 id="river-corpus">Next Major Release: Shared Global River Corpus Server</h2>
    <div class="calcite-notice">
      <div class="calcite-notice-title">{_icon("information", size=16)} Vision: Extract Once, Analyze Everywhere</div>
      Today, two researchers studying the same reach of the Ganga, Brahmaputra, Yangtze, or Mississippi for 2016–2024 each stream and process the exact same Sentinel-2 &amp; Landsat tiles independently. The <strong>Shared Global River Corpus Server</strong> solves this permanently.
    </div>
    <p>The Shared Global River Corpus Server is a central spatial catalog and vector service storing verified, version-stamped annual <strong>River Polygons</strong>, <strong>Left Banklines</strong>, <strong>Right Banklines</strong>, and <strong>Centerlines</strong> indexed by <strong>river identifier, reach geometry, and calendar year</strong>.</p>

    <div class="card-grid">
      <div class="calcite-card">
        <h3>1. Never Re-Process the Same River-Year</h3>
        <p>Before streaming Cloud STAC imagery, Tool <code>1.1</code> checks the Shared Global River Corpus for matching river-year + extraction-profile signatures and downloads clean vectors in seconds instead of re-running 9-step raster processing.</p>
      </div>
      <div class="calcite-card teal">
        <h3>2. Instant Part 2 &amp; Part 3 Historical Analysis</h3>
        <p>Tools <code>2.1–2.4</code> and <code>3.1–3.2</code> can query multi-decade bankline series directly from the growing global corpus, turning multi-hour extraction workflows into instant morphometric and forecasting analyses.</p>
      </div>
      <div class="calcite-card">
        <h3>3. Opt-In Community Growth &amp; Provenance</h3>
        <p>Every stored river-year carries full QA metadata (wet-edge P50/P90, sensor mix, seasonal window, CRS, and software version) so teams can opt in to contribute newly extracted reaches and grow global coverage together.</p>
      </div>
    </div>

    <h2 id="corpus-how">How the Shared Global River Corpus Works</h2>
    {corpus_mermaid}

    <h2 id="upcoming-milestones">Upcoming Release Milestones</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Release</th><th>Focus Area</th><th>Key Capabilities</th></tr></thead>
        <tbody>
          <tr><td><strong>v1.1.0</strong></td><td><strong>Shared Global River Corpus Server (Beta)</strong></td><td>Central REST/STAC vector API for annual polygons, banklines &amp; centerlines by river &amp; year; transparent cache-hit lookup in Tool 1.1; instant Part 2/3 loading.</td></tr>
          <tr><td><strong>v1.2.0</strong></td><td><strong>All-Weather SAR Fusion</strong></td><td>Optional Sentinel-1 C-band SAR water mask fusion for persistently cloudy monsoon/tropical basins.</td></tr>
          <tr><td><strong>v1.3.0</strong></td><td><strong>Multi-River Foundation Forecasting</strong></td><td>Cross-basin migration models pre-trained across the Shared Global River Corpus to improve short-record reaches (&lt; 4 epochs).</td></tr>
          <tr><td><strong>v1.4.0</strong></td><td><strong>Cloud-Native Exports &amp; Web Previews</strong></td><td>GeoParquet / FlatGeobuf bulk corpus exports, interactive web map previews, and ArcGIS Online / Enterprise feature service publishing helpers.</td></tr>
        </tbody>
      </table>
    </div>
    """
    return body, toc


def build_changelog_page(repo_root: Path) -> Tuple[str, List[Tuple[str, str, int]]]:
    changelog_md = (repo_root / "CHANGELOG.md").read_text(encoding="utf-8")
    rendered_html, toc = render_markdown_to_html(changelog_md)
    body = f"""
    <h1 class="page-title">Changelog</h1>
    <p class="page-lead">Auto-rendered directly from root <code>CHANGELOG.md</code> following <a href="https://keepachangelog.com/en/1.1.0/" target="_blank" rel="noopener">Keep a Changelog</a> and <a href="https://semver.org/" target="_blank" rel="noopener">Semantic Versioning</a>.</p>
    {rendered_html}
    """
    return body, toc


def build_attribution_and_license_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("branding", "Official Brand & Naming", 2),
        ("dual-license", "Dual License Summary (Commercial Use Allowed)", 2),
        ("data-license", "Attribution & Modification Obligations", 2),
        ("how-to-cite", "How to Cite Tool & Data", 2),
        ("third-party-eo", "Third-Party Satellite & Elevation Credits", 2),
        ("governance", "Reporting Modifications, Contributions & Security", 2),
    ]
    body = f"""
    <h1 class="page-title">Branding, Attribution &amp; Licensing</h1>
    <p class="page-lead"><strong>RiverAnalysisTool</strong> is open-source for both academic research and commercial workflows. Using the tool or bundled datasets requires clear attribution and disclosure of modifications under <strong>GNU AGPL-3.0</strong> and <strong>CC BY-SA 4.0</strong>.</p>

    <h2 id="branding">Official Brand &amp; Naming</h2>
    <p>To keep citations and technical writing unambiguous across papers, GIS toolboxes, and Python packages, always refer to the platform by its full canonical name rather than ad-hoc abbreviations:</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Component</th><th>Official Identifier</th><th>Notes</th></tr></thead>
        <tbody>
          <tr><td><strong>Platform &amp; Brand</strong></td><td><strong>RiverAnalysisTool</strong></td><td>Use the full name in prose, papers, and UI references (avoid informal acronyms).</td></tr>
          <tr><td><strong>ArcGIS Pro Toolbox</strong></td><td><code>toolbox/RiverAnalysisTools.pyt</code></td><td>Toolbox alias <code>RiverAnalysisTools</code> for ArcGIS Pro 3.x+.</td></tr>
          <tr><td><strong>Python Library &amp; CLI</strong></td><td><code>river_analysis</code> / <code>river-analysis</code></td><td>PyPI / PEP 621 package name <code>river-analysis</code> (zero ArcPy).</td></tr>
          <tr><td><strong>Authors</strong></td><td>Aadil Hamid Ganie<br/>Raihan Ahmad Khan</td><td>Contacts: <code>aadilhamid3079@gmail.com</code><br/><code>raihanahmadkhan@gmail.com</code></td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="dual-license">Dual License Summary (Commercial Use Allowed)</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Scope</th><th>License</th><th>Commercial Use?</th><th>Key Requirements</th></tr></thead>
        <tbody>
          <tr>
            <td><strong>Source Code, Toolbox &amp; Scripts</strong><br/>(<code>src/</code>, <code>scripts/</code>, <code>toolbox/</code>, <code>tests/</code>)</td>
            <td><a href="{GITHUB_REPO_URL}/blob/main/LICENSE" target="_blank" rel="noopener"><strong>GNU AGPL-3.0</strong></a></td>
            <td><strong>Allowed</strong></td>
            <td>Preserve copyright &amp; attribution, clearly state modifications, and share derivative source code (including network/SaaS deployments) under AGPL-3.0.</td>
          </tr>
          <tr>
            <td><strong>Datasets, Docs, Figures &amp; Benchmarks</strong><br/>(<code>sample_data/</code>, <code>rivers/</code>, <code>docs/</code>, <code>docs_site/</code>, <code>outputs/</code>)</td>
            <td><a href="{GITHUB_REPO_URL}/blob/main/LICENSE-DATA" target="_blank" rel="noopener"><strong>CC BY-SA 4.0</strong></a></td>
            <td><strong>Allowed</strong></td>
            <td>Credit Aadil Hamid Ganie, Raihan Ahmad Khan, and RiverAnalysisTool, link to CC BY-SA 4.0, indicate any changes made, and distribute adapted data/docs under CC BY-SA 4.0.</td>
          </tr>
        </tbody>
      </table>
    </div>

    <h2 id="data-license">Attribution &amp; Modification Obligations</h2>
    <div class="calcite-notice success">
      <div class="calcite-notice-title">{_icon("check-circle", size=16)} What You Must Do When Using or Modifying RiverAnalysisTool</div>
      <ol style="margin:6px 0 0;padding-left:20px;">
        <li><strong>Attribute Both Tool and Data:</strong> Cite <strong>Aadil Hamid Ganie</strong>, <strong>Raihan Ahmad Khan</strong>, <strong>RiverAnalysisTool</strong>, and the repository URL (<code>{GITHUB_REPO_URL}</code>) in publications, commercial deliverables, maps, and web services.</li>
        <li><strong>Disclose Modifications Clearly:</strong> State prominently that you modified the software or datasets, including the date and summary of changes (see <a href="{GITHUB_REPO_URL}/blob/main/NOTICE" target="_blank" rel="noopener"><code>NOTICE</code></a>).</li>
        <li><strong>Share Derivatives &amp; Report Changes Upstream:</strong> Make modified source code (AGPL-3.0) and adapted datasets/docs (CC BY-SA 4.0) available under the same licenses, and notify the maintainers by opening a Pull Request or submitting the <a href="{GITHUB_REPO_URL}/issues/new?template=downstream_modification.yml" target="_blank" rel="noopener">Report Downstream Modification</a> form.</li>
      </ol>
    </div>

    <h2 id="how-to-cite">How to Cite Tool &amp; Data</h2>
    <p>GitHub also exposes these details directly via the repository's <a href="{GITHUB_REPO_URL}/blob/main/CITATION.cff" target="_blank" rel="noopener"><code>CITATION.cff</code></a> ("Cite this repository").</p>

    <h3>APA / Plain Text Citation</h3>
    <pre class="wrap-pre" data-lang="Citation"><code id="cite-apa-text">Ganie, A. H., &amp; Khan, R. A. (2026). RiverAnalysisTool: River Bankline Extraction, Morphometric Analysis, and Migration Forecasting (Version {html.escape(_read_package_version())}) [Software and Datasets]. GitHub. https://github.com/korporalK/RiverAnalysisTool</code></pre>

    <h3>BibTeX</h3>
    <pre data-lang="BibTeX"><code class="language-bibtex">@software{{ganie2026riveranalysistool,
  author       = {{Ganie, Aadil Hamid and Khan, Raihan Ahmad}},
  title        = {{RiverAnalysisTool: River Bankline Extraction, Morphometric Analysis, and Migration Forecasting}},
  version      = {{{html.escape(_read_package_version())}}},
  year         = {{2026}},
  url          = {{https://github.com/korporalK/RiverAnalysisTool}},
  license      = {{AGPL-3.0-only}}
}}</code></pre>

    <h2 id="third-party-eo">Third-Party Satellite &amp; Elevation Credits</h2>
    <p>When extracting river banklines via Tool 1.1, retain required attributions for upstream Earth-observation providers:</p>
    <ul>
      <li><strong>Copernicus Sentinel-2 L2A &amp; Copernicus DEM GLO-30:</strong> Contains modified Copernicus Sentinel data / Copernicus DEM data processed by ESA / European Union (streamed via Element 84 Earth Search / Copernicus CDSE / OpenTopography / AWS Open Data).</li>
      <li><strong>USGS / NASA Landsat Collection 2 Level-2:</strong> Courtesy of the U.S. Geological Survey (streamed via Microsoft Planetary Computer or USGS M2M).</li>
    </ul>

    <h2 id="governance">Reporting Modifications, Contributions &amp; Security</h2>
    <ul>
      <li><strong>Contributing &amp; PR Workflow:</strong> <a href="{GITHUB_REPO_URL}/blob/main/CONTRIBUTING.md" target="_blank" rel="noopener"><code>CONTRIBUTING.md</code></a></li>
      <li><strong>Report Downstream Modifications:</strong> <a href="{GITHUB_REPO_URL}/issues/new?template=downstream_modification.yml" target="_blank" rel="noopener">Downstream Modification Issue Form</a></li>
      <li><strong>Security Policy (Private Reporting):</strong> <a href="{GITHUB_REPO_URL}/blob/main/SECURITY.md" target="_blank" rel="noopener"><code>SECURITY.md</code></a> — never open public issues for vulnerabilities.</li>
      <li><strong>Code of Conduct:</strong> <a href="{GITHUB_REPO_URL}/blob/main/CODE_OF_CONDUCT.md" target="_blank" rel="noopener"><code>CODE_OF_CONDUCT.md</code></a></li>
    </ul>
    """
    return body, toc


def build_support_and_issues_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("issue-categories", "Choose the Right Issue Category", 2),
        ("issue-flowchart", "Which Issue Form Should I Open?", 2),
        ("proofs-checklist", "What Proofs & Evidence to Attach", 2),
        ("from-arcgis-pro", "Reporting Issues Directly from ArcGIS Pro", 2),
    ]

    issue_mermaid = _mermaid_card(
        "Which Issue Form to Choose",
        """
flowchart LR
    Q{"What are you<br/>reporting?"}:::decision
    Q -- "Security or leak" --> SEC["Private Security Advisory<br/>(Never post publicly)"]:::warn
    Q -- "Crash or wrong output" --> BUG["Bug Report<br/>Attach log + doctor + screenshot"]:::part2
    Q -- "New idea or sensor" --> FEAT["Feature Request"]:::part1
    Q -- "Docs or sample_data" --> DOC["Docs / Dataset Issue"]:::output
    Q -- "Tuning / methodology" --> SCI["Methodology Question"]:::part3
    Q -- "Sharing code/data edits" --> MOD["Downstream Modification<br/>(AGPL-3.0 / CC BY-SA)"]:::input
""",
        subtitle="Use Private Security Advisories for any credential leak or vulnerability.",
    )

    body = f"""
    <h1 class="page-title">Report an Issue &amp; Support Guide</h1>
    <p class="page-lead">Help us fix bugs and improve <strong>RiverAnalysisTool</strong> quickly by picking the right issue category and attaching reproducible proofs (redacted logs, screenshots, and minimal parameters).</p>

    <div class="calcite-notice warning">
      <div class="calcite-notice-title">{_icon("security", size=16)} Never Share API Credentials or Private Tokens in Public Issues</div>
      Before pasting logs or screenshots, verify that <code>api_credentials.json</code> contents, Copernicus CDSE passwords, USGS M2M tokens, and Planetary Computer keys are excluded. For security vulnerabilities, always use <a href="{GITHUB_REPO_URL}/security/advisories/new" target="_blank" rel="noopener">GitHub Private Vulnerability Reporting</a>.
    </div>

    <h2 id="issue-categories">Choose the Right Issue Category</h2>
    <div class="card-grid">
      <div class="calcite-card">
        <h3>{_icon("debug", size=17)} Bug Report</h3>
        <p>Tool failures, crashes, incorrect bankline geometry, CRS errors, or unexpected CLI/Python behavior.</p>
        <div class="issue-card-actions">
          <a class="btn-outline" href="{GITHUB_ISSUES_URL}?template=bug_report.yml" target="_blank" rel="noopener">{_icon("launch", size=14)} Open Bug Report</a>
        </div>
      </div>
      <div class="calcite-card teal">
        <h3>{_icon("lightbulb", size=17)} Feature Request</h3>
        <p>Propose new geomorphic metrics, forecasting models, satellite sensors, or ArcGIS Pro UX improvements.</p>
        <div class="issue-card-actions">
          <a class="btn-outline" href="{GITHUB_ISSUES_URL}?template=feature_request.yml" target="_blank" rel="noopener">{_icon("launch", size=14)} Request Feature</a>
        </div>
      </div>
      <div class="calcite-card">
        <h3>{_icon("book", size=17)} Documentation / Dataset Issue</h3>
        <p>Report unclear instructions, broken anchors, parameter tooltip mismatches, or issues in <code>sample_data/</code> or <code>rivers/</code>.</p>
        <div class="issue-card-actions">
          <a class="btn-outline" href="{GITHUB_ISSUES_URL}?template=documentation_or_data_issue.yml" target="_blank" rel="noopener">{_icon("launch", size=14)} Report Docs / Data Issue</a>
        </div>
      </div>
      <div class="calcite-card teal">
        <h3>{_icon("question", size=17)} Methodology / Tuning Question</h3>
        <p>Ask how to tune seasonal windows, Otsu rails, <code>min_channel_clearance_m</code>, physical <code>LoD</code>, or forecast horizons.</p>
        <div class="issue-card-actions">
          <a class="btn-outline" href="{GITHUB_ISSUES_URL}?template=scientific_question.yml" target="_blank" rel="noopener">{_icon("launch", size=14)} Ask a Question</a>
        </div>
      </div>
      <div class="calcite-card">
        <h3>{_icon("code", size=17)} Report Downstream Modification</h3>
        <p>Disclose modifications made under <strong>AGPL-3.0</strong> / <strong>CC BY-SA 4.0</strong> and link your fork, dataset adaptation, or Pull Request.</p>
        <div class="issue-card-actions">
          <a class="btn-outline" href="{GITHUB_ISSUES_URL}?template=downstream_modification.yml" target="_blank" rel="noopener">{_icon("launch", size=14)} Report Modification</a>
        </div>
      </div>
      <div class="calcite-card teal">
        <h3>{_icon("security", size=17)} Security Vulnerability (Private)</h3>
        <p>Report credential leaks, path traversal, or dependency vulnerabilities privately without exposing users.</p>
        <div class="issue-card-actions">
          <a class="btn-outline" href="{GITHUB_REPO_URL}/security/advisories/new" target="_blank" rel="noopener">{_icon("launch", size=14)} Private Advisory</a>
        </div>
      </div>
    </div>

    <h2 id="issue-flowchart">Which Issue Form Should I Open?</h2>
    {issue_mermaid}

    <h2 id="proofs-checklist">What Proofs &amp; Evidence to Attach</h2>
    <p>Issues with concrete evidence are resolved far faster than descriptions alone. Attach the items below that apply to your environment:</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Proof Item</th><th>How to Capture in ArcGIS Pro</th><th>How to Capture in CLI / Python</th></tr></thead>
        <tbody>
          <tr>
            <td><strong>1. Execution Trace Log</strong></td>
            <td>Open <code>GpMessages/&lt;ToolName&gt;_&lt;timestamp&gt;.log</code> (path is printed at the start and end of Geoprocessing Messages).</td>
            <td>Run with <code>river-analysis --log-level DEBUG --log-file debug.log ...</code> and attach <code>debug.log</code>.</td>
          </tr>
          <tr>
            <td><strong>2. Environment Diagnostics</strong></td>
            <td>Note ArcGIS Pro version, active Conda environment, and the <code>Python:</code> line printed in Geoprocessing Messages.</td>
            <td>Run <code>river-analysis doctor --check-network</code> (or <code>river-analysis doctor --json</code>) and paste the output.</td>
          </tr>
          <tr>
            <td><strong>3. Visual Screenshots</strong></td>
            <td>Screenshot the Geoprocessing tool pane parameters, the History error banner, and map overlay of the output vs. imagery/guide line.</td>
            <td>Attach PNG plots from <code>summarize</code> or a GIS screenshot showing the unexpected bankline/polygon geometry.</td>
          </tr>
          <tr>
            <td><strong>4. Reproducible Config &amp; CRS</strong></td>
            <td>Use <code>export_config_yaml</code> (in Tool 1.1) or copy the Python snippet from Geoprocessing History &rarr; <em>Copy Python Command</em>, plus input CRS (e.g., <code>EPSG:32643</code>).</td>
            <td>Paste the exact CLI command / Python call, <code>river_config.yaml</code>, and input geometry CRS + date field type.</td>
          </tr>
          <tr>
            <td><strong>5. Secret Redaction Check</strong></td>
            <td>Ensure <code>GPStringHidden</code> fields were not manually typed into screenshots.</td>
            <td>Verify no raw tokens or <code>api_credentials.json</code> contents appear before submitting.</td>
          </tr>
        </tbody>
      </table>
    </div>

    <h2 id="from-arcgis-pro">Reporting Issues Directly from ArcGIS Pro</h2>
    <ul>
      <li><strong>From Any Tool Help (<code>?</code>):</strong> Click the <strong>?</strong> icon at the top of any tool dialog in <code>RiverAnalysisTools.pyt</code> and click <em>Report an Issue for this Tool</em> in the summary footer to open a pre-filled Bug Report for that exact tool.</li>
      <li><strong>From Geoprocessing Messages on Failure:</strong> Whenever a tool raises an error, <code>RiverAnalysisTools.pyt</code> automatically prints the saved <code>GpMessages/&lt;ToolName&gt;_*.log</code> path, a pre-filled GitHub Bug Report URL, and a link back to this proofs guide directly inside ArcGIS Pro's Messages pane.</li>
    </ul>
    """
    return body, toc


# =============================================================================
# 5. MAIN SITE BUILDER
# =============================================================================

def build_site(out_dir: Path, repo_root: Path = REPO_ROOT) -> Dict[str, Any]:
    out_dir = out_dir.resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "tools").mkdir(parents=True, exist_ok=True)
    (out_dir / "assets/css").mkdir(parents=True, exist_ok=True)
    (out_dir / "assets/js").mkdir(parents=True, exist_ok=True)
    (out_dir / "assets/img").mkdir(parents=True, exist_ok=True)

    shutil.copy2(DOCS_SITE_DIR / "assets/css/calcite-docs.css", out_dir / "assets/css/calcite-docs.css")
    shutil.copy2(DOCS_SITE_DIR / "assets/js/calcite-docs.js", out_dir / "assets/js/calcite-docs.js")
    favicon_src = DOCS_SITE_DIR / "assets/img/favicon.svg"
    if not favicon_src.exists():
        raise FileNotFoundError(f"Favicon SVG missing: {favicon_src}")
    shutil.copy2(favicon_src, out_dir / "favicon.svg")
    shutil.copy2(favicon_src, out_dir / "assets/img/favicon.svg")

    copied_images: List[str] = []
    for dest_name, src_path in CURATED_IMAGES.items():
        if not src_path.exists():
            raise FileNotFoundError(f"Curated figure missing: {src_path}")
        shutil.copy2(src_path, out_dir / "assets/img" / dest_name)
        copied_images.append(dest_name)

    tb = parse_toolbox_metadata(repo_root)
    bm = load_benchmarks(repo_root)
    tools = tb["tools"]

    search_index: List[Dict[str, str]] = []
    pages_written: List[str] = []

    def write_page(
        rel_url: str,
        title: str,
        description: str,
        breadcrumbs: Sequence[Tuple[str, Optional[str]]],
        body_html: str,
        toc: Sequence[Tuple[str, str, int]],
        badge: str = "Page",
    ) -> None:
        depth = rel_url.count("/")
        site_root = "../" * depth if depth else "./"
        full_html = render_page(
            title=title,
            description=description,
            active_url=rel_url,
            site_root=site_root,
            breadcrumbs=breadcrumbs,
            body_html=body_html,
            toc=toc,
            tools=tools,
        )
        dest = out_dir / rel_url
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(full_html, encoding="utf-8")
        pages_written.append(rel_url)

        plain = _strip_html(body_html)
        search_index.append({
            "kind": "page",
            "badge": badge,
            "title": title,
            "url": rel_url,
            "snippet": description or plain[:160],
            "text": plain[:1200],
            "keywords": f"{title} {badge}",
        })

    # Start Here pages
    idx_body, idx_toc = build_index_page(tb)
    write_page("index.html", "Overview & Quick Entry", tb["purpose"], [("Home", None)], idx_body, idx_toc, "Home")

    gs_body, gs_toc = build_getting_started_page()
    write_page("getting-started.html", "Quick Start & Imagery Setup", "Set up RiverAnalysisTool in ArcGIS Pro or Python, run river-analysis doctor, and stream zero-login Cloud STAC Sentinel-2 & Landsat imagery.", [("Home", "index.html"), ("Quick Start", None)], gs_body, gs_toc, "Guide")

    wf_body, wf_toc = build_workflow_page()
    write_page("workflow.html", "End-to-End Workflow & Rationale", "Step-by-step Part 1 to Part 3 fluvial workflow, rationale behind each stage, layer contracts, and troubleshooting.", [("Home", "index.html"), ("Workflow & Rationale", None)], wf_body, wf_toc, "Workflow")

    rc_body, rc_toc = build_river_config_page()
    write_page("river-config.html", "River Configuration & Tuning", "Native River Configuration across ArcGIS Pro GUI, CLI, and Python without YAML, plus tuning guide and optional YAML export.", [("Home", "index.html"), ("River Configuration", None)], rc_body, rc_toc, "Guide")

    # Tool Reference index & 7 tool pages
    ti_body, ti_toc = build_tools_index_page(tb)
    write_page("tools/index.html", "ArcGIS Pro Tool Reference", "Reference for all ArcGIS Pro geoprocessing tools and their parameters.", [("Home", "index.html"), ("Tool Reference", None)], ti_body, ti_toc, "Toolset")

    for i, tool in enumerate(tools):
        prev_tool = tools[i - 1] if i > 0 else None
        next_tool = tools[i + 1] if i + 1 < len(tools) else None
        tbody, ttoc = build_tool_page(tool, prev_tool=prev_tool, next_tool=next_tool)
        write_page(
            tool["url"],
            tool["displayname"],
            tool["summary_text"][:180],
            [("Home", "index.html"), ("Tool Reference", "tools/index.html"), (f"Tool {tool['number']}", None)],
            tbody,
            ttoc,
            f"Tool {tool['number']}",
        )
        for p in tool["params"]:
            p_plain = _strip_html(p["dialogReference"])
            search_index.append({
                "kind": "parameter",
                "badge": f"Tool {tool['number']} Param",
                "title": f"{p['displayname']} ({p['name']})",
                "url": f"{tool['url']}#param-{p['name']}",
                "snippet": p_plain[:160],
                "text": f"{p['name']} {p['displayname']} {p['datatype']} {p['category']} {p_plain[:300]}",
                "keywords": f"{p['name']} {p['displayname']} {tool['class_name']} {tool['number']} {p['datatype']}",
            })

    # Automation & AI
    cli_body, cli_toc = build_cli_and_python_page()
    write_page("cli-and-python.html", "CLI & Python API", "Complete river-analysis Click CLI and zero-ArcPy RiverPipeline Python API reference.", [("Home", "index.html"), ("CLI & Python API", None)], cli_body, cli_toc, "API")

    ai_body, ai_toc = build_ai_agents_page()
    write_page("ai-agents.html", "AI Coding Agents", "Cross-agent AI Skill package for Antigravity, OpenAI Codex, Claude Code, and GitHub Copilot.", [("Home", "index.html"), ("AI Coding Agents", None)], ai_body, ai_toc, "Agents")

    # Validation, Roadmap & Governance
    ex_body, ex_toc = build_examples_and_benchmarks_page(bm)
    write_page("examples-and-benchmarks.html", "Examples, Benchmarks & Known Limitations", "Before/after benchmark metrics, 6-model forecast accuracy, river case studies, and known limitations.", [("Home", "index.html"), ("Benchmarks & Limits", None)], ex_body, ex_toc, "Benchmarks")

    rm_body, rm_toc = build_roadmap_page()
    write_page("roadmap.html", "Roadmap & Shared Global River Corpus Server", "Planned next release featuring the Shared Global River Corpus Server and upcoming milestones.", [("Home", "index.html"), ("Roadmap", None)], rm_body, rm_toc, "Roadmap")

    cl_body, cl_toc = build_changelog_page(repo_root)
    write_page("changelog.html", "Changelog", "Release history of RiverAnalysisTool auto-rendered from CHANGELOG.md.", [("Home", "index.html"), ("Changelog", None)], cl_body, cl_toc, "Release")

    al_body, al_toc = build_attribution_and_license_page()
    write_page("attribution-and-license.html", "Attribution & Licensing", "Official RiverAnalysisTool branding, AGPL-3.0 code license, CC BY-SA 4.0 data license, citations, and modification disclosure guide.", [("Home", "index.html"), ("Attribution & Licensing", None)], al_body, al_toc, "Governance")

    sup_body, sup_toc = build_support_and_issues_page()
    write_page("support-and-issues.html", "Report an Issue & Support Guide", "How to report bugs, request features, ask methodology questions, and attach logs and screenshots for RiverAnalysisTool.", [("Home", "index.html"), ("Report an Issue", None)], sup_body, sup_toc, "Support")

    (out_dir / "assets/search-index.json").write_text(
        json.dumps(search_index, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "pages": pages_written,
        "tools_count": len(tools),
        "params_count": tb["total_params"],
        "images_copied": len(copied_images),
        "search_entries": len(search_index),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build river-themed Esri Calcite / ArcGIS Pro documentation site.")
    parser.add_argument("--out", default="_site", help="Output directory for generated static site (default: _site)")
    args = parser.parse_args(argv)
    summary = build_site(Path(args.out))
    print(
        f"Built RiverAnalysisTool docs site into {summary['out_dir']}: "
        f"{len(summary['pages'])} pages, {summary['tools_count']} tools, "
        f"{summary['params_count']} parameters, {summary['images_copied']} figures, "
        f"{summary['search_entries']} search entries."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
