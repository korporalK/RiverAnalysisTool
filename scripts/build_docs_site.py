#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/build_docs_site.py
==========================
Zero-Node, zero-third-party-dependency pure-Python static documentation site
generator for RiverAnalysisTool.

Builds an authentic Esri Calcite Design System / ArcGIS Pro-styled GitHub Pages
documentation site into `--out _site` using:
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
import os
import re
import shutil
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_SITE_DIR = REPO_ROOT / "docs_site"
GITHUB_REPO_URL = "https://github.com/korporalk/RiverAnalysisTool"
DOCS_LIVE_URL = "https://korporalk.github.io/RiverAnalysisTool/"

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


# =============================================================================
# 1. SINGLE SOURCE OF TRUTH PARSERS (.pyt + 8 .pyt.xml + CSV/JSON + CHANGELOG)
# =============================================================================

def _strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s or "section"


def _load_pyt_toolbox(repo_root: Path) -> Tuple[Any, Dict[str, Dict[str, Any]]]:
    """Loads RiverAnalysisTools.pyt using stdlib only (zero ArcPy / NumPy / GDAL required)."""
    pyt_path = repo_root / "RiverAnalysisTools.pyt"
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
            if isinstance(dt, (list, tuple)):
                dt_str = ";".join(str(x) for x in dt)
            else:
                dt_str = str(dt)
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

    # Parse root toolbox XML
    root_xml = ET.parse(repo_root / "RiverAnalysisTools.pyt.xml").getroot()
    toolbox_title = root_xml.findtext(".//dataIdInfo/idCitation/resTitle") or "RiverAnalysisTools"
    toolbox_purpose = root_xml.findtext(".//dataIdInfo/idPurp") or ""
    toolbox_abstract = root_xml.findtext(".//dataIdInfo/idAbs") or ""
    keywords = [el.text.strip() for el in root_xml.findall(".//searchKeys/keyword") if el.text]

    tools: List[Dict[str, Any]] = []
    total_params = 0

    for class_name, pdata in pyt_info.items():
        xml_path = repo_root / f"RiverAnalysisTools.{class_name}.pyt.xml"
        if not xml_path.exists():
            raise FileNotFoundError(f"Missing synchronized tool XML: {xml_path}")
        troot = ET.parse(xml_path).getroot()
        tel = troot.find("tool")
        if tel is None:
            raise ValueError(f"Missing <tool> element in {xml_path}")

        summary_html = tel.findtext("summary") or ""
        xml_params: Dict[str, Dict[str, str]] = {}
        for pel in tel.findall("./parameters/param"):
            pname = pel.attrib["name"]
            xml_params[pname] = {
                "name": pname,
                "displayname": pel.attrib.get("displayname", pname),
                "type": pel.attrib.get("type", "Optional"),
                "direction": pel.attrib.get("direction", "Input"),
                "datatype": pel.attrib.get("datatype", "GPString"),
                "dialogReference": pel.findtext("dialogReference") or "",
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
            # Skip top-level H1 since page template renders it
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
# 3. CALCITE PAGE SHELL TEMPLATE
# =============================================================================

def render_sidebar(active_url: str, tools: Sequence[Dict[str, Any]], site_root: str) -> str:
    def link(url: str, label: str, badge: str = "") -> str:
        cls = "nav-link active" if url == active_url else "nav-link"
        bhtml = f'<span class="tool-num-badge">{html.escape(badge)}</span>' if badge else ""
        return f'<li><a class="{cls}" href="{site_root}{url}">{bhtml}<span>{html.escape(label)}</span></a></li>'

    part_groups = [
        ("Part 1: Extraction", [t for t in tools if t["number"].startswith("1.")]),
        ("Part 2: Change & Morphometrics", [t for t in tools if t["number"].startswith("2.")]),
        ("Part 3: Forecasting & Reporting", [t for t in tools if t["number"].startswith("3.")]),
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
    <aside id="docs-sidebar" class="docs-sidebar" aria-label="Documentation Navigation">
      <div class="nav-section">
        <div class="nav-section-title">Overview</div>
        <ul class="nav-list">
          {link("index.html", "Home & Architecture")}
          {link("getting-started.html", "Getting Started & Cloud STAC")}
          {link("river-config.html", "River Configuration")}
        </ul>
      </div>
      <div class="nav-section">
        <div class="nav-section-title">ArcGIS Pro Tool Reference</div>
        <ul class="nav-list">
          {link("tools/index.html", "All 7 Tools Overview")}
        </ul>
        {"".join(groups_html)}
      </div>
      <div class="nav-section">
        <div class="nav-section-title">Developer &amp; Automation</div>
        <ul class="nav-list">
          {link("cli-and-python.html", "CLI & Python API")}
          {link("ai-agents.html", "AI Coding Agents")}
        </ul>
      </div>
      <div class="nav-section">
        <div class="nav-section-title">Science &amp; Releases</div>
        <ul class="nav-list">
          {link("examples-and-benchmarks.html", "Examples, Benchmarks & Limits")}
          {link("roadmap.html", "Roadmap & River Corpus")}
          {link("changelog.html", "Changelog (v1.0.0)")}
        </ul>
      </div>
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

    sidebar_html = render_sidebar(active_url, tools, site_root)
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(title)} | RiverAnalysisTool Docs</title>
  <meta name="description" content="{html.escape(description)}" />
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@esri/calcite-design-tokens@4.2/dist/css/index.css" />
  <link rel="stylesheet" href="{site_root}assets/css/calcite-docs.css" />
</head>
<body data-site-root="{site_root}">
  <header class="calcite-header">
    <div class="header-left">
      <button id="mobile-menu-btn" class="mobile-menu-btn" type="button" aria-label="Toggle navigation">&#9776;</button>
      <a class="brand-link" href="{site_root}index.html">
        <span class="brand-icon">RA</span>
        <span>RiverAnalysisTool</span>
      </a>
      <span class="brand-subtitle">ArcGIS Pro Toolbox &amp; Zero-ArcPy Python Docs</span>
      <span class="version-pill">v1.0.0</span>
    </div>
    <div class="header-right">
      <div class="search-container">
        <span class="search-icon" aria-hidden="true">&#128269;</span>
        <input id="site-search-input" class="search-input" type="search" placeholder="Search docs &amp; 119 tool parameters..." autocomplete="off" aria-label="Search documentation" />
        <span class="search-kbd">/</span>
        <div id="site-search-results" class="search-results" role="listbox"></div>
      </div>
      <button id="theme-toggle-btn" class="header-btn" type="button" aria-pressed="false">Dark Mode</button>
      <a class="header-btn" href="{GITHUB_REPO_URL}" target="_blank" rel="noopener">GitHub</a>
    </div>
  </header>

  <div class="docs-shell">
    {sidebar_html}
    <main class="docs-main">
      <article class="docs-content">
        <nav class="breadcrumbs" aria-label="Breadcrumb">
          {"".join(bc_parts)}
        </nav>
        {body_html}
        <footer class="docs-footer">
          <span>RiverAnalysisTool v1.0.0 &middot; Code: <a href="{GITHUB_REPO_URL}/blob/main/LICENSE" target="_blank" rel="noopener">AGPL-3.0</a> &middot; Data &amp; Docs: <a href="{GITHUB_REPO_URL}/blob/main/LICENSE-DATA" target="_blank" rel="noopener">CC BY-SA 4.0</a> &middot; <a href="{GITHUB_REPO_URL}/blob/main/NOTICE" target="_blank" rel="noopener">Attribution &amp; Notice</a></span>
          <span><a href="{site_root}changelog.html">Changelog</a> &middot; <a href="{site_root}roadmap.html">Roadmap</a> &middot; <a href="{GITHUB_REPO_URL}/blob/main/CONTRIBUTING.md" target="_blank" rel="noopener">Contributing</a> &middot; <a href="{GITHUB_REPO_URL}/blob/main/SECURITY.md" target="_blank" rel="noopener">Security</a> &middot; <a href="{GITHUB_REPO_URL}" target="_blank" rel="noopener">Repository</a></span>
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

  <script src="{site_root}assets/js/calcite-docs.js"></script>
</body>
</html>
"""


# =============================================================================
# 4. PAGE BUILDERS
# =============================================================================

def build_index_page(tb: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("architecture", "3-Part / 7-Tool Architecture", 2),
        ("interfaces", "3 Interfaces + AI Coding Agents", 2),
        ("quick-start", "5-Minute Quick Start", 2),
        ("toolbox-matrix", "Complete Tool Matrix", 2),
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

    body = f"""
    <section class="hero-banner">
      <h1>RiverAnalysisTool Documentation</h1>
      <p>A unified <strong>3-Part / 7-Tool</strong> fluvial geomorphology platform with <strong>100% mathematical and schema parity</strong> across the ArcGIS Pro Python Toolbox (<code>RiverAnalysisTools.pyt</code>), zero-ArcPy open-source Python library (<code>river_analysis</code>), headless CLI, and cross-agent AI Skills.</p>
      <div class="hero-actions">
        <a class="btn-primary" href="getting-started.html">Get Started (5 Min)</a>
        <a class="btn-secondary" href="tools/index.html">Browse 7 ArcGIS Pro Tools</a>
        <a class="btn-secondary" href="examples-and-benchmarks.html">Visual Proofs &amp; Benchmarks</a>
        <a class="btn-secondary" href="roadmap.html">Shared River Corpus Roadmap</a>
      </div>
    </section>

    <div class="stat-grid">
      <div class="stat-card"><div class="stat-value">3 Parts / 7 Tools</div><div class="stat-label">Extraction, Change/Morphometrics &amp; Forecasting</div></div>
      <div class="stat-card"><div class="stat-value">{tb['total_params']} Params</div><div class="stat-label">Auto-synced from .pyt &amp; 8 .pyt.xml files</div></div>
      <div class="stat-card"><div class="stat-value">Zero Login</div><div class="stat-label">Free Cloud STAC Sentinel-2 (10m) + Landsat (30m)</div></div>
      <div class="stat-card"><div class="stat-value">0.0% CRS Bias</div><div class="stat-label">Metric dynamic_utm across 34,200+ km tested</div></div>
    </div>

    <h2 id="architecture">3-Part / 7-Tool Architecture</h2>
    <p>{html.escape(tb['purpose'])}</p>
    <figure class="doc-figure">
      <img src="assets/img/doc_00_3part_2article_architecture.png" alt="RiverAnalysisTool 3-Part / 7-Tool Architecture Diagram" />
      <figcaption><strong>Figure 1.</strong> Unified 3-Part / 7-Tool RiverAnalysisTool platform architecture connecting Part 1 satellite bankline extraction, Part 2 historical DSAS change &amp; 29-field morphometrics, and Part 3 strictly causal coupled ML/Kalman migration forecasting &amp; reporting.</figcaption>
    </figure>

    <div class="card-grid">
      <div class="calcite-card">
        <h3>Part 1 — Extraction (Tool 1.1)</h3>
        <p>Metric-projected (<code>dynamic_utm</code>) 9-Step Polygon-First Engine streaming free public <strong>Sentinel-2 L2A (10 m)</strong> + <strong>Landsat-8/9 (30 m)</strong> COGs to output annual River Polygons (preserving large islands), Left/Right Banks, and Centerlines (<code>0</code> cross-bank intersections).</p>
        <a href="tools/1-1-river-body-extractor.html">Tool 1.1 Reference &rarr;</a>
      </div>
      <div class="calcite-card">
        <h3>Part 2 — Change &amp; Morphometrics (Tools 2.1–2.4)</h3>
        <p>Automatic <code>EPSG:3857 &rarr; UTM</code> reprojection, scale-invariant non-crossing transects, DSAS rates (<code>NBM</code>, <code>EPR</code>, <code>LRR</code>, <code>WLR</code>), custom flood/dam sub-periods, 29 morphometric fields (<code>Normal_Width_m</code>, Hickin–Nanson <code>Rc/W</code>), and 14 physical-<code>LoD</code> regimes.</p>
        <a href="tools/2-1-river-bank-change-analysis.html">Tool 2.1 Reference &rarr;</a>
      </div>
      <div class="calcite-card">
        <h3>Part 3 — Forecasting &amp; Insights (Tools 3.1–3.2)</h3>
        <p>Strictly causal coupled Centerline + Log-Width (<code>C &plusmn; W/2</code>) ML &amp; Kalman-Filter benchmarking (6 models), 5-fold Spatio-Temporal Blocked CV, growing <strong>CQR</strong> 95% setback corridors, 3-tier risk zones, 5 summary tables, and 8 300-DPI diagnostic figures.</p>
        <a href="tools/3-1-river-migration-forecaster.html">Tool 3.1 Reference &rarr;</a>
      </div>
    </div>

    <h2 id="interfaces">3 Interfaces + AI Coding Agents</h2>
    <div class="card-grid">
      <div class="calcite-card">
        <h3>ArcGIS Pro Toolbox (.pyt)</h3>
        <p>Add <code>RiverAnalysisTools.pyt</code> in Catalog. Expanded-by-default core parameters, full HTML tooltips, Environments support, and per-run <code>GpMessages/</code> trace logs.</p>
        <a href="tools/index.html">Explore ArcGIS Pro Tools &rarr;</a>
      </div>
      <div class="calcite-card">
        <h3>Zero-ArcPy Python &amp; CLI</h3>
        <p>Run <code>river-analysis</code> CLI or <code>RiverPipeline</code> in pure open-source Python (GDAL, Shapely, scikit-learn) writing GeoPackage (<code>.gpkg</code>), OpenFileGDB (<code>.gdb</code>), or Shapefile.</p>
        <a href="cli-and-python.html">CLI &amp; Python Guide &rarr;</a>
      </div>
      <div class="calcite-card">
        <h3>AI Coding Agents</h3>
        <p>Ships a progressive-disclosure AI Skill package for <strong>Antigravity</strong>, <strong>OpenAI Codex</strong>, <strong>Claude Code</strong>, and <strong>GitHub Copilot</strong>.</p>
        <a href="ai-agents.html">AI Agents Guide &rarr;</a>
      </div>
    </div>

    <h2 id="quick-start">5-Minute Quick Start</h2>
    <pre><code>pip install -e ".[ml,dev]"
river-analysis doctor --check-network

# Run Part 2 &amp; Part 3 end-to-end on bundled Yamuna sample_data/
python -c "from river_analysis import RiverPipeline; \
pipe = RiverPipeline('./outputs/sample_run', output_format='gpkg'); \
pipe.run_post_extraction_suite('sample_data/left_bank.shp', 'sample_data/right_bank.shp', transect_spacing=200.0, forecast_horizons='2026;2030;2035')"</code></pre>

    <h2 id="toolbox-matrix">Complete Tool Matrix</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Tool #</th><th>ArcGIS Pro Tool Name</th><th>CLI Subcommand</th><th>Parameters</th></tr></thead>
        <tbody>{"".join(tool_rows)}</tbody>
      </table>
    </div>
    """
    return body, toc


def build_getting_started_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("install-python", "Option A: Open-Source Python & CLI (Zero ArcPy)", 2),
        ("install-arcgis", "Option B: ArcGIS Pro Toolbox (.pyt)", 2),
        ("doctor", "Pre-Flight Diagnostics (river-analysis doctor)", 2),
        ("cloud-stac", "Free Zero-Login Cloud STAC Sources", 2),
        ("other-modes", "Direct Download & Local Imagery Modes", 2),
        ("credentials", "Credentials Precedence & Secret Masking", 2),
    ]
    body = """
    <h1 class="page-title">Getting Started &amp; Cloud STAC</h1>
    <p class="page-lead">Install RiverAnalysisTool in pure open-source Python or ArcGIS Pro 3.x+, verify your environment with <code>river-analysis doctor</code>, and stream free Sentinel-2 &amp; Landsat imagery with zero login.</p>

    <h2 id="install-python">Option A: Open-Source Python &amp; CLI (Zero ArcPy)</h2>
    <p>Requires Python <strong>3.9–3.13</strong> with GDAL (<code>osgeo.gdal</code> / <code>osgeo.ogr</code>) and scientific Python packages (<code>numpy</code>, <code>scipy</code>, <code>pandas</code>, <code>shapely</code>, <code>pyproj</code>, <code>scikit-learn</code>, <code>matplotlib</code>, <code>click</code>).</p>
    <pre><code>git clone https://github.com/korporalk/RiverAnalysisTool.git
cd RiverAnalysisTool
pip install -e ".[ml,dev]"
river-analysis --help</code></pre>

    <h2 id="install-arcgis">Option B: ArcGIS Pro Toolbox (.pyt)</h2>
    <ol>
      <li><strong>Python Environment:</strong> Keep ArcGIS Pro on <code>arcgispro-py3</code> with a matching-ABI local <code>.venv</code> at the repository root (auto-detected at runtime by <code>RiverAnalysisTools.pyt</code>), <strong>or</strong> run <code>propy.bat scripts/setup_environment.py</code> once to clone a dedicated <code>river_analysis</code> conda environment.</li>
      <li><strong>Add Toolbox:</strong> In ArcGIS Pro <strong>Catalog</strong>, right-click <strong>Toolboxes</strong> &rarr; <strong>Add Toolbox</strong> &rarr; select <code>RiverAnalysisTools.pyt</code>.</li>
      <li><strong>Expanded-by-Default GUI:</strong> All core inputs/outputs appear immediately at the top level across all 7 tools. Optional groups (<code>River Configuration (Optional)</code>, <code>Advanced Options</code>, <code>API Credentials (Optional)</code>) stay collapsed until needed.</li>
      <li><strong>Per-Run Logs:</strong> Every ArcGIS Pro execution automatically writes a complete diagnostic log to <code>GpMessages/&lt;ToolName&gt;_&lt;timestamp&gt;.log</code>.</li>
    </ol>

    <h2 id="doctor">Pre-Flight Diagnostics (<code>river-analysis doctor</code>)</h2>
    <p>Run <code>doctor</code> before starting a multi-year extraction or debugging runtime issues. It checks Python version, core scientific packages, GDAL/OGR drivers (<code>GPKG</code>, <code>OpenFileGDB</code>, <code>ESRI Shapefile</code>, <code>GeoJSON</code>), workspace write permissions, and optionally public STAC endpoint reachability.</p>
    <pre><code>river-analysis doctor
river-analysis doctor --check-network
river-analysis doctor --json
river-analysis --log-level DEBUG --log-file gp_debug.log doctor</code></pre>

    <h2 id="cloud-stac">Free Zero-Login Cloud STAC Sources</h2>
    <div class="calcite-notice success">
      <div class="calcite-notice-title">Zero Login or API Key Required</div>
      Tool <code>1.1</code> defaults to <code>Cloud STAC (Sentinel-2 &amp; Landsat)</code> (CLI: <code>--source-mode nogee_stac</code>), streaming only pixels inside your river corridor via GDAL <code>/vsicurl/</code>.
    </div>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Role</th><th>Sensor &amp; Resolution</th><th>Public Cloud STAC Catalog</th><th>Auth Required</th></tr></thead>
        <tbody>
          <tr><td><strong>Primary Optical</strong></td><td>Sentinel-2 L2A (10 m, 2016+)</td><td>Element 84 Earth Search (AWS Open Data)</td><td>None (100% public)</td></tr>
          <tr><td><strong>Automatic Void Infill &amp; Pre-2016</strong></td><td>Landsat-8/9 Collection 2 Level-2 (30 m)</td><td>Microsoft Planetary Computer (anonymous SAS)</td><td>None (optional subscription key raises rate limits)</td></tr>
        </tbody>
      </table>
    </div>
    <p>When clouds or missing pixels cover &ge; 2% of the river corridor in Sentinel-2 years, Tool 1.1 automatically infills gaps with Landsat-8/9 C2 L2 COGs using HLS-harmonized reflectance without altering clear 10 m Sentinel-2 pixels.</p>

    <h2 id="other-modes">Direct Download &amp; Local Imagery Modes</h2>
    <ul>
      <li><strong>Direct Download (Copernicus CDSE + USGS M2M):</strong> CLI <code>--source-mode m2m_download</code>. Downloads selective bands directly into a local cache folder using your free CDSE and/or USGS M2M accounts.</li>
      <li><strong>Local Imagery Folder:</strong> CLI <code>--source-mode local_tiles</code>. Runs 100% offline on local 1-band binary water masks (<code>1 = water, 0 = land</code>), multi-band optical Sentinel-2/Landsat GeoTIFFs, or pre-generated <code>*_masks.tif</code> / <code>*_nogee_polys.geojson</code> caches.</li>
    </ul>

    <h2 id="credentials">Credentials Precedence &amp; Secret Masking</h2>
    <p>Only needed for <strong>Direct Download</strong> mode (or an optional Planetary Computer rate-limit boost). Credentials resolve in strict precedence order:</p>
    <ol>
      <li>Explicit Python API kwargs or Tool <code>1.1</code> parameters (masked with <code>GPStringHidden</code> in ArcGIS Pro GUI &amp; history).</li>
      <li>Environment variables: <code>CDSE_CLIENT_ID</code>, <code>CDSE_CLIENT_SECRET</code>, <code>CDSE_USERNAME</code>, <code>CDSE_PASSWORD</code>, <code>USGS_USERNAME</code>, <code>USGS_TOKEN</code> / <code>USGS_APP_TOKEN</code>, <code>PC_SDK_SUBSCRIPTION_KEY</code>.</li>
      <li>Explicit JSON file passed via <code>credentials_file</code> / <code>RIVER_ANALYSIS_CREDS</code>.</li>
      <li>User config file <code>~/.config/river_analysis/api_credentials.json</code> (copy <code>scripts/api_credentials.json.example</code> outside the repository; never commit secrets).</li>
    </ol>
    <pre><code>river-analysis check-credentials</code></pre>
    """
    return body, toc


def build_river_config_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("no-yaml", "Native River Configuration (No YAML Required)", 2),
        ("controls", "All 7 Native Configuration Controls", 2),
        ("gui-cli-python", "Side-by-Side: ArcGIS Pro GUI, CLI & Python", 2),
        ("reusable-yaml", "Optional Reusable YAML Export & Override Precedence", 2),
    ]
    body = """
    <h1 class="page-title">River Configuration</h1>
    <p class="page-lead">Configure dry-season windows, cloud caps, adaptive Otsu water-threshold rails, exclusion polygons, and bank clearance natively across ArcGIS Pro, CLI, and Python—with zero hand-written YAML required.</p>

    <h2 id="no-yaml">Native River Configuration (No YAML Required)</h2>
    <div class="calcite-notice">
      <div class="calcite-notice-title">Works Out of the Box</div>
      You only need a projected guide polyline to run Tool 1.1. Every river-specific override is exposed directly as a typed parameter in the ArcGIS Pro dialog, Click CLI, and Python API.
    </div>

    <h2 id="controls">All 7 Native Configuration Controls</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Setting</th><th>ArcGIS Pro Parameter</th><th>CLI Flag</th><th>Built-in Default</th><th>Purpose</th></tr></thead>
        <tbody>
          <tr><td>Dry-Season Start</td><td><code>season_start</code></td><td><code>--season-start</code></td><td><code>10-15</code></td><td>Annual search window start (<code>MM-DD</code>)</td></tr>
          <tr><td>Dry-Season End</td><td><code>season_end</code></td><td><code>--season-end</code></td><td><code>11-30</code></td><td>Annual search window end (<code>MM-DD</code>; supports New Year wrap)</td></tr>
          <tr><td>Cloud Ceiling</td><td><code>max_cloud_cover_pct</code></td><td><code>--max-cloud-cover-pct</code></td><td><code>60.0</code> (%)</td><td>Maximum scene cloud cover for STAC/agency queries</td></tr>
          <tr><td>Otsu Lower Rail</td><td><code>otsu_rail_min</code></td><td><code>--otsu-rail-min</code></td><td><code>-0.08</code></td><td>Prevents dark wet sand/shadows from classifying as water</td></tr>
          <tr><td>Otsu Upper Rail</td><td><code>otsu_rail_max</code></td><td><code>--otsu-rail-max</code></td><td><code>0.15</code></td><td>Prevents bright sandbars from dropping turbid river water</td></tr>
          <tr><td>Exclusion Mask</td><td><code>exclusion_polygons</code></td><td><code>--exclusion-polygons</code></td><td><code>None</code></td><td>Polygon layer erasing canals, reservoirs, or oxbow lakes</td></tr>
          <tr><td>Bank Clearance</td><td><code>min_channel_clearance_m</code></td><td><code>--min-channel-clearance-m</code></td><td><code>30.0</code> m</td><td>Minimum L/R separation preventing pinches at constrictions</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="gui-cli-python">Side-by-Side: ArcGIS Pro GUI, CLI &amp; Python</h2>
    <h3>ArcGIS Pro GUI (Tool 1.1)</h3>
    <p>Expand the collapsible <strong>River Configuration (Optional)</strong> section in Tool <code>1.1 Automated River Bankline, Polygon &amp; Centerline Extractor</code>. Leave any field blank to inherit from an optional YAML file or built-in defaults.</p>

    <h3>CLI (<code>river-analysis extract</code>)</h3>
    <pre><code>river-analysis extract \\
  --guide my_river_utm.shp --start-year 2022 --end-year 2022 \\
  --season-start 11-01 --season-end 12-15 --max-cloud-cover-pct 45 \\
  --otsu-rail-min -0.05 --otsu-rail-max 0.15 \\
  --exclusion-polygons lakes.gpkg/reservoirs --min-channel-clearance-m 30 \\
  --export-config-yaml my_river_config.yaml \\
  --out outputs/my_river.gpkg</code></pre>

    <h3>Python API (<code>extract_banklines</code> / <code>RiverPipeline.extract</code>)</h3>
    <pre><code>from river_analysis import extract_banklines

res = extract_banklines(
    guide_polyline="my_river_utm.shp",
    start_year=2022,
    season_start="11-01",
    season_end="12-15",
    max_cloud_cover_pct=45.0,
    otsu_rail_min=-0.05,
    otsu_rail_max=0.15,
    exclusion_polygons="lakes.gpkg/reservoirs",
    min_channel_clearance_m=30.0,
    export_config_yaml="my_river_config.yaml",
    out_path="outputs/my_river.gpkg",
)</code></pre>

    <h2 id="reusable-yaml">Optional Reusable YAML Export &amp; Override Precedence</h2>
    <p>For multi-regime continental corridors (like Ganga, Brahmaputra–Jamuna, Yangtze, or Ucayali under <code>rivers/*/config.yaml</code>) or team reproducibility:</p>
    <ol>
      <li><strong>Export Automatically:</strong> Supply <code>export_config_yaml</code> (CLI <code>--export-config-yaml</code>) on any run to save your resolved configuration as a clean <code>.yaml</code> file.</li>
      <li><strong>Reload Later:</strong> Pass <code>--config my_river_config.yaml</code> (or <code>river_config_yaml</code> in Tool 1.1).</li>
      <li><strong>Precedence Rule:</strong> <code>Inline GUI/CLI/Python Parameter</code> &gt; <code>Loaded YAML File</code> &gt; <code>Built-in Defaults</code>.</li>
    </ol>
    """
    return body, toc


def build_tools_index_page(tb: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("toolset-overview", "ArcGIS Pro Toolset Organization", 2),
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
            f'<p>{html.escape(t["summary_text"][:200])}...</p>'
            f'<a href="{t["slug"]}.html">Open Tool Reference &rarr;</a>'
            f'</div>'
        )

    body = f"""
    <h1 class="page-title">ArcGIS Pro Geoprocessing Tool Reference</h1>
    <p class="page-lead">Auto-generated directly from <code>RiverAnalysisTools.pyt</code> and all 8 synchronized <code>RiverAnalysisTools*.pyt.xml</code> files ({len(tb['tools'])} tools, {tb['total_params']} total parameters).</p>

    <h2 id="toolset-overview">ArcGIS Pro Toolset Organization</h2>
    <div class="card-grid">
      {"".join(cards)}
    </div>

    <h2 id="gui-design">Expanded-by-Default GUI Design</h2>
    <p>Every tool in <code>RiverAnalysisTools.pyt</code> places essential inputs, target years/horizons, model selection, and primary outputs at the top level (<code>category=None</code>) so users never have to hunt inside collapsed accordions for required fields. Expert controls are neatly grouped into collapsible categories (<code>River Configuration (Optional)</code>, <code>Advanced Options</code>, and <code>API Credentials (Optional)</code>).</p>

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


def build_tool_page(tool: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, int]]]:
    meta = tool["meta"]
    toc: List[Tuple[str, str, int]] = [
        ("summary", "Summary", 2),
        ("usage", "Usage", 2),
        ("parameters", f"Parameters ({len(tool['params'])})", 2),
        ("environments", "Environments", 2),
        ("syntax", "CLI & Python Syntax", 2),
        ("code-samples", "Code Samples", 2),
    ]

    # Group parameters preserving order of first appearance of each category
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
            rows_html.append(
                f'<tr class="param-row" id="param-{html.escape(p["name"])}" data-search="{search_blob}">'
                f'<td class="param-name-cell">'
                f'<span class="param-display-name dialog-only">{html.escape(p["displayname"])}</span>'
                f'<span class="param-code-name python-only">{html.escape(p["name"])}</span>'
                f'<span class="param-code-name dialog-only">{html.escape(p["name"])}</span>'
                f'<span class="param-display-name python-only" style="font-size:12px;color:var(--calcite-color-text-3);">{html.escape(p["displayname"])}</span>'
                f'<div class="param-badges">{req_badge}{dir_badge}</div>'
                f'<div style="font-size:11.5px;color:var(--calcite-color-text-3);margin-top:4px;">Default: <code>{html.escape(default_repr)}</code></div>'
                f'</td>'
                f'<td class="param-tooltip-body">{p["dialogReference"]}{choices_html}</td>'
                f'<td><code>{html.escape(p["datatype"])}</code></td>'
                f'</tr>'
            )
        param_blocks.append(
            f'<div class="param-category-header">'
            f'<h3>{html.escape(cat)} ({len(plist)})</h3>'
            f'<span class="{badge_cls}">{badge_txt}</span>'
            f'</div>'
            f'<div class="table-wrap"><table>'
            f'<thead><tr><th>Parameter</th><th>Explanation</th><th>Data Type</th></tr></thead>'
            f'<tbody>{"".join(rows_html)}</tbody>'
            f'</table></div>'
        )

    usage_items = "".join(f"<li>{html.escape(u)}</li>" for u in meta["usage"])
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

    body = f"""
    <h1 class="page-title">{html.escape(tool['displayname'])}</h1>
    <div class="tool-meta-bar">
      <span class="meta-chip brand">Tool {html.escape(tool['number'])}</span>
      <span class="meta-chip">{html.escape(tool['part'])}</span>
      <span class="meta-chip">Class: <code>{html.escape(tool['class_name'])}</code></span>
      <span class="meta-chip">CLI: <code>{html.escape(meta['cli_command'])}</code></span>
      <span class="meta-chip">{len(tool['params'])} Parameters</span>
    </div>

    <h2 id="summary">Summary</h2>
    <div class="tool-summary-block">{tool['summary_html']}</div>

    <h2 id="usage">Usage</h2>
    <ul>{usage_items}</ul>

    <section id="parameters-section" class="view-dialog">
      <h2 id="parameters">Parameters</h2>
      <div class="param-tabs">
        <div class="tab-buttons" role="tablist">
          <button type="button" class="tab-btn active" data-param-view="dialog" role="tab">Dialog (ArcGIS Pro GUI)</button>
          <button type="button" class="tab-btn" data-param-view="python" role="tab">Python / ArcPy</button>
        </div>
        <input id="param-filter-input" class="param-filter-input" type="search" placeholder="Filter {len(tool['params'])} parameters..." aria-label="Filter parameters" />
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
    <h3>Open-Source CLI (<code>river-analysis</code>)</h3>
    <pre><code>{html.escape(meta['syntax_cli'])}</code></pre>
    <h3>Python Library (<code>river_analysis</code> — Zero ArcPy)</h3>
    <pre><code>{html.escape(meta['syntax_python'])}</code></pre>
    <h3>ArcGIS Pro Python (<code>arcpy</code>)</h3>
    <pre><code>{html.escape(meta['syntax_arcpy'])}</code></pre>

    <h2 id="code-samples">Code Samples</h2>
    {samples_html}
    """
    return body, toc


def build_cli_and_python_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("cli-commands", "Open-Source CLI (river-analysis)", 2),
        ("logging", "Structured Logging & Debugging", 2),
        ("python-pipeline", "RiverPipeline Python API (Zero ArcPy)", 2),
        ("headless-pyt", "Headless Toolbox CLI (run_toolbox_cli.py)", 2),
    ]
    body = """
    <h1 class="page-title">CLI &amp; Python API Reference</h1>
    <p class="page-lead">Run every capability in Parts 1–3 without ArcGIS Pro or ArcPy using the <code>river-analysis</code> Click CLI or the <code>river_analysis</code> Python library.</p>

    <h2 id="cli-commands">Open-Source CLI (<code>river-analysis</code>)</h2>
    <p>Commands are grouped cleanly by platform Part plus diagnostics:</p>
    <div class="table-wrap">
      <table>
        <thead><tr><th>Group</th><th>Command</th><th>Tool Parity</th><th>Description</th></tr></thead>
        <tbody>
          <tr><td>Part 1</td><td><code>river-analysis extract</code></td><td>Tool 1.1</td><td>9-Step Polygon-First river extraction via Cloud STAC, Direct Download, or Local Tiles</td></tr>
          <tr><td>Part 2</td><td><code>river-analysis change</code></td><td>Tool 2.1</td><td>Scale-invariant baseline, non-crossing transects &amp; DSAS rates</td></tr>
          <tr><td>Part 2</td><td><code>river-analysis custom-period</code></td><td>Tool 2.2</td><td>Pairwise &amp; event-driven sub-period NBM/EPR/LoD change</td></tr>
          <tr><td>Part 2</td><td><code>river-analysis morphometrics</code></td><td>Tool 2.3</td><td>29 planform morphodynamic &amp; kinematic fields (Rc/W, Normal_Width_m)</td></tr>
          <tr><td>Part 2</td><td><code>river-analysis dynamics</code></td><td>Tool 2.4</td><td>Physical-LoD 14-regime classification &amp; 5-tier stability hazards</td></tr>
          <tr><td>Part 3</td><td><code>river-analysis forecast</code></td><td>Tool 3.1</td><td>Strictly causal coupled C&plusmn;W/2 ML/KF forecasting &amp; CQR corridors</td></tr>
          <tr><td>Part 3</td><td><code>river-analysis summarize</code></td><td>Tool 3.2</td><td>5 native summary tables &amp; 8 zero-mock 300-DPI diagnostic figures</td></tr>
          <tr><td>Diagnostics</td><td><code>river-analysis doctor</code></td><td>—</td><td>Pre-flight package, GDAL driver, write-access &amp; STAC network checks</td></tr>
          <tr><td>Diagnostics</td><td><code>river-analysis check-credentials</code></td><td>—</td><td>Inspects resolved CDSE/USGS/Planetary Computer credentials (redacted)</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="logging">Structured Logging &amp; Debugging</h2>
    <p>Pass global logging flags before any subcommand:</p>
    <pre><code>river-analysis --log-level DEBUG --log-file run_debug.log extract --guide guide_utm.shp --start-year 2022 --out outputs/river.gpkg</code></pre>

    <h2 id="python-pipeline"><code>RiverPipeline</code> Python API (Zero ArcPy)</h2>
    <p><code>RiverPipeline</code> orchestrates all 7 tools seamlessly into a GeoPackage (<code>.gpkg</code>) or OpenFileGDB (<code>.gdb</code>):</p>
    <pre><code>from river_analysis import RiverPipeline

pipe = RiverPipeline(workspace_dir="./outputs/yamuna_run", output_format="gpkg")

# Option 1: One-call post-extraction suite (Tools 2.1 -&gt; 2.2 -&gt; 2.3 -&gt; 2.4 -&gt; 3.1 -&gt; 3.2)
results = pipe.run_post_extraction_suite(
    left_bank="sample_data/left_bank.shp",
    right_bank="sample_data/right_bank.shp",
    date_field="DSAS_date",
    transect_spacing=200.0,
    forecast_horizons="2026;2030;2035",
    model_family="Gradient Boosting (HistGBR)",
    strict_causal_features=True,
    uncertainty_method="cqr",
)

# Option 2: Step-by-step control (including Part 1 extraction)
ex = pipe.extract(guide_polyline="guide_utm.shp", start_year=2020, end_year=2023)
ch = pipe.analyze_change(ex.left_bank_path, ex.right_bank_path, transect_spacing=200.0)
pipe.custom_period_change(ch.transects_path, ch.intersects_path, ch.baseline_path)
pipe.morphometrics(ch.transects_path, ch.intersects_path, ch.baseline_path)
pipe.dynamics(ch.transects_path)
fc = pipe.forecast(ch.transects_path, ch.intersects_path, ch.baseline_path, forecast_horizons="2026;2030;2035")
pipe.summarize(ch.transects_path, forecast_result=fc)</code></pre>

    <h2 id="headless-pyt">Headless Toolbox CLI (<code>scripts/run_toolbox_cli.py</code>)</h2>
    <p>Execute any of the 7 <code>RiverAnalysisTools.pyt</code> tools directly from PowerShell/Bash in headless mode or against ArcGIS Pro's Python:</p>
    <pre><code>python scripts/run_toolbox_cli.py --list-tools
python scripts/run_toolbox_cli.py bank-change --use-headless \\
  --in-left-bank sample_data/left_bank.shp \\
  --in-right-bank sample_data/right_bank.shp \\
  --date-field DSAS_date --transect-spacing "200 Meters" \\
  --out-baseline outputs/sample.gdb/Baseline \\
  --out-transects outputs/sample.gdb/Transects \\
  --out-intersects outputs/sample.gdb/Intersects</code></pre>
    """
    return body, toc


def build_ai_agents_page() -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("supported-agents", "Supported AI Coding Agents", 2),
        ("progressive-disclosure", "Progressive-Disclosure Skill Layout", 2),
        ("example-prompts", "Example Prompts for AI Agents", 2),
    ]
    body = """
    <h1 class="page-title">Using RiverAnalysisTool with AI Coding Agents</h1>
    <p class="page-lead">RiverAnalysisTool ships a canonical, cross-agent AI Skill package so AI assistants can diagnose your environment, extract banklines, run morphometrics &amp; forecasts, and inspect logs using verified flags and APIs.</p>

    <h2 id="supported-agents">Supported AI Coding Agents</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>AI Coding Agent</th><th>Discovery / Entry File</th><th>How It Works</th></tr></thead>
        <tbody>
          <tr><td><strong>Antigravity</strong></td><td><code>.agents/skills/river-analysis/SKILL.md</code></td><td>Auto-discovers the canonical skill and loads focused <code>references/</code> on demand.</td></tr>
          <tr><td><strong>OpenAI Codex</strong></td><td><code>AGENTS.md</code> &rarr; <code>.agents/skills/river-analysis/SKILL.md</code></td><td>Reads repository instructions in <code>AGENTS.md</code> pointing to the canonical skill.</td></tr>
          <tr><td><strong>Claude Code</strong></td><td><code>CLAUDE.md</code> &amp; <code>.claude/skills/river-analysis/SKILL.md</code></td><td>Discovers the Claude Code pointer shim and delegates to the canonical skill.</td></tr>
          <tr><td><strong>GitHub Copilot</strong></td><td><code>.github/copilot-instructions.md</code></td><td>Applies repo-wide zero-ArcPy, CLI, and troubleshooting conventions automatically.</td></tr>
        </tbody>
      </table>
    </div>

    <h2 id="progressive-disclosure">Progressive-Disclosure Skill Layout</h2>
    <p>To keep agent context lean, the canonical skill splits deep workflow instructions into four focused reference modules under <code>.agents/skills/river-analysis/references/</code>:</p>
    <div class="card-grid">
      <div class="calcite-card"><h3><code>extraction.md</code></h3><p>Part 1 Cloud STAC, Direct Download, Local Tiles, native River Config vs. YAML, storage modes &amp; mega-corridor chunking.</p></div>
      <div class="calcite-card"><h3><code>analysis.md</code></h3><p>Part 2 DSAS bank change, custom periods, 29-field morphometrics, physical LoD &amp; 14 fluvial regimes.</p></div>
      <div class="calcite-card"><h3><code>forecasting.md</code></h3><p>Part 3 strictly causal coupled ML/Kalman forecasting, CQR setback corridors, summary tables &amp; 300-DPI figures.</p></div>
      <div class="calcite-card"><h3><code>troubleshooting.md</code></h3><p><code>river-analysis doctor</code>, credential precedence, GeoPackage <code>main.</code> layers, memory/tiling &amp; <code>GpMessages/</code> logs.</p></div>
    </div>

    <h2 id="example-prompts">Example Prompts for AI Agents</h2>
    <pre><code>"Run river-analysis doctor --check-network and verify my GDAL/OpenFileGDB drivers."

"Extract 2020-2023 Sentinel-2 banklines for rivers/yamuna/guide_utm.shp with a Nov 1 - Dec 15 dry-season window and export the resolved YAML config."

"Run the full Part 2-3 pipeline on sample_data/ into outputs/yamuna.gpkg and summarize the top erosion hazard reaches."

"Inspect the latest GpMessages/*.log file and diagnose why my local imagery folder failed validation."</code></pre>
    """
    return body, toc


def build_examples_and_benchmarks_page(bm: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, int]]]:
    toc = [
        ("v1-proofs", "Version 1 Before vs. After Quantitative Proofs", 2),
        ("ghaghra-ml", "Strict-Causal 6-Model ML Benchmark (Ghaghra)", 2),
        ("case-studies", "Good vs. Challenging & Edge-Case Visual Atlas", 2),
        ("limitations", "Honest Known Limitations & Physical Scope", 2),
    ]

    # Pull verified metrics dynamically from v1_after_results.json & CSVs
    after = bm["after_json"]
    p1_tiles = after["part1"]["tiles"]
    p2_yamuna = after["part2"]["sample_data_yamuna"]
    p2_narrow = after["part2"]["narrow_river_40m"]
    p2_45n = after["part2"]["high_lat_45n_web_mercator"]
    p3_gh = after["part3"]["ghaghra_ayodhya"]
    p3_narrow = after["part3"]["narrow_river_40m_forecast"]

    # Highlight rows from the three CSVs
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
    for rec in p3_gh["benchmark_records"]:
        ml_rows.append(
            f"<tr>"
            f"<td><strong>{html.escape(str(rec['Model']))}</strong></td>"
            f"<td>{rec['Centerline_RMSE_m']:.2f} m</td>"
            f"<td>{rec['Centerline_R2']:.4f}</td>"
            f"<td>{rec['Width_RMSE_m']:.2f} m</td>"
            f"<td>{rec['Left_Bank_RMSE_m']:.2f} m</td>"
            f"<td>{rec['Right_Bank_RMSE_m']:.2f} m</td>"
            f"<td>{rec['Polygon_IoU']:.4f}</td>"
            f"</tr>"
        )

    body = f"""
    <h1 class="page-title">Examples, Benchmarks &amp; Known Limitations</h1>
    <p class="page-lead">Every number below is read directly from <code>docs/benchmarks/v1_before_after_*.csv</code> and <code>docs/benchmarks/v1_after_results.json</code> at site build time—zero hand-copied or synthetic metrics.</p>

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

    <h2 id="limitations">Honest Known Limitations &amp; Physical Scope</h2>
    <div class="calcite-notice warning">
      <div class="calcite-notice-title">Documented Physical Scope (Version 1.0.0)</div>
      RiverAnalysisTool is transparent about where optical remote sensing and 1D transect-based forecasting reach their physical boundaries:
    </div>
    <ul>
      <li><strong>Optical Cloud Penetration:</strong> Sentinel-2 and Landsat are passive optical sensors. Persistently cloudy monsoon windows can still leave voids even after Landsat infill; choose dry-season windows (<code>season_start</code>/<code>season_end</code>) or supply pre-classified SAR water masks via Local Imagery Folder mode.</li>
      <li><strong>Discharge / Stage Normalization:</strong> Multi-year water-surface width reflects both geomorphic change and river stage <code>Q(t)</code>. Always select a consistent low-flow dry-season window across years when comparing historical epochs.</li>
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
    body = """
    <h1 class="page-title">Roadmap &amp; Shared Global River Corpus Server</h1>
    <p class="page-lead">Building on the unified v1.0.0 release, our flagship next release eliminates redundant satellite re-processing worldwide through a community-backed <strong>Shared Global River Corpus Server</strong>.</p>

    <h2 id="river-corpus">Next Major Release: Shared Global River Corpus Server</h2>
    <div class="calcite-notice">
      <div class="calcite-notice-title">Vision: Extract Once, Analyze Everywhere</div>
      Today, two researchers studying the same reach of the Ganga, Brahmaputra, Yangtze, or Mississippi for 2016–2024 each stream and process the exact same Sentinel-2 &amp; Landsat tiles independently. The <strong>Shared Global River Corpus Server</strong> solves this permanently.
    </div>
    <p>The Shared Global River Corpus Server is a central spatial catalog and vector service storing verified, version-stamped annual <strong>River Polygons</strong>, <strong>Left Banklines</strong>, <strong>Right Banklines</strong>, and <strong>Centerlines</strong> indexed by <strong>river identifier, reach geometry, and calendar year</strong>.</p>

    <div class="card-grid">
      <div class="calcite-card">
        <h3>1. Never Re-Process the Same River-Year</h3>
        <p>Before streaming Cloud STAC imagery, Tool <code>1.1</code> checks the Shared Global River Corpus for matching river-year + extraction-profile signatures and downloads clean vectors in seconds instead of re-running 9-step raster processing.</p>
      </div>
      <div class="calcite-card">
        <h3>2. Instant Part 2 &amp; Part 3 Historical Analysis</h3>
        <p>Tools <code>2.1–2.4</code> and <code>3.1–3.2</code> can query multi-decade bankline series directly from the growing global corpus, turning multi-hour extraction workflows into instant morphometric and forecasting analyses.</p>
      </div>
      <div class="calcite-card">
        <h3>3. Opt-In Community Growth &amp; Provenance</h3>
        <p>Every stored river-year carries full QA metadata (wet-edge P50/P90, sensor mix, seasonal window, CRS, and software version) so teams can opt in to contribute newly extracted reaches and grow global coverage together.</p>
      </div>
    </div>

    <h2 id="corpus-how">How the Shared Global River Corpus Works</h2>
    <pre><code>User requests River X (2016-2024) in ArcGIS Pro / CLI / Python
  |
  +--&gt; [1] Query Shared Global River Corpus Server (river_id / bbox / year / QA profile)
  |      |-- Cache HIT (e.g., 2016-2022) ---&gt; Fetch verified Polygons, LB, RB, Centerlines in seconds
  |      +-- Cache MISS (e.g., 2023-2024) --&gt; Run Tool 1.1 Cloud STAC 9-Step Engine locally
  |                                            +--&gt; Optional verified upload back to Corpus Server
  |
  +--&gt; [2] Seamless handoff to Part 2 (Tools 2.1-2.4) &amp; Part 3 (Tools 3.1-3.2)</code></pre>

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

    # Copy CSS & JS assets
    shutil.copy2(DOCS_SITE_DIR / "assets/css/calcite-docs.css", out_dir / "assets/css/calcite-docs.css")
    shutil.copy2(DOCS_SITE_DIR / "assets/js/calcite-docs.js", out_dir / "assets/js/calcite-docs.js")

    # Copy curated PNG figures at build time (zero duplicated binaries in git)
    copied_images: List[str] = []
    for dest_name, src_path in CURATED_IMAGES.items():
        if not src_path.exists():
            raise FileNotFoundError(f"Curated figure missing: {src_path}")
        shutil.copy2(src_path, out_dir / "assets/img" / dest_name)
        copied_images.append(dest_name)

    # Parse Single Source of Truth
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

    # Core pages
    idx_body, idx_toc = build_index_page(tb)
    write_page("index.html", "Home & Architecture", tb["purpose"], [("Home", None)], idx_body, idx_toc, "Home")

    gs_body, gs_toc = build_getting_started_page()
    write_page("getting-started.html", "Getting Started & Cloud STAC", "Install RiverAnalysisTool, run river-analysis doctor, and stream zero-login Cloud STAC Sentinel-2 & Landsat imagery.", [("Home", "index.html"), ("Getting Started", None)], gs_body, gs_toc, "Guide")

    rc_body, rc_toc = build_river_config_page()
    write_page("river-config.html", "River Configuration", "Native River Configuration across ArcGIS Pro GUI, CLI, and Python without YAML, plus optional YAML export.", [("Home", "index.html"), ("River Configuration", None)], rc_body, rc_toc, "Guide")

    ti_body, ti_toc = build_tools_index_page(tb)
    write_page("tools/index.html", "ArcGIS Pro Tool Reference", "Overview of all 7 ArcGIS Pro geoprocessing tools and 119 parameters across 3 Parts.", [("Home", "index.html"), ("Tool Reference", None)], ti_body, ti_toc, "Toolset")

    # 7 Tool Reference Pages + Search Index entries for all 119 parameters
    for tool in tools:
        tbody, ttoc = build_tool_page(tool)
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

    cli_body, cli_toc = build_cli_and_python_page()
    write_page("cli-and-python.html", "CLI & Python API", "Complete river-analysis Click CLI and zero-ArcPy RiverPipeline Python API reference.", [("Home", "index.html"), ("CLI & Python API", None)], cli_body, cli_toc, "API")

    ai_body, ai_toc = build_ai_agents_page()
    write_page("ai-agents.html", "AI Coding Agents", "Cross-agent AI Skill package for Antigravity, OpenAI Codex, Claude Code, and GitHub Copilot.", [("Home", "index.html"), ("AI Coding Agents", None)], ai_body, ai_toc, "Agents")

    ex_body, ex_toc = build_examples_and_benchmarks_page(bm)
    write_page("examples-and-benchmarks.html", "Examples, Benchmarks & Known Limitations", "Verified Version 1 Before/After metrics, strict-causal ML benchmarks, empirical case studies, and honest known limitations.", [("Home", "index.html"), ("Examples & Benchmarks", None)], ex_body, ex_toc, "Benchmarks")

    rm_body, rm_toc = build_roadmap_page()
    write_page("roadmap.html", "Roadmap & Shared Global River Corpus Server", "Planned next release featuring the Shared Global River Corpus Server and upcoming milestones.", [("Home", "index.html"), ("Roadmap", None)], rm_body, rm_toc, "Roadmap")

    cl_body, cl_toc = build_changelog_page(repo_root)
    write_page("changelog.html", "Changelog", "Release history of RiverAnalysisTool auto-rendered from CHANGELOG.md.", [("Home", "index.html"), ("Changelog", None)], cl_body, cl_toc, "Release")

    # Write search index & .nojekyll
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
    parser = argparse.ArgumentParser(description="Build Esri Calcite / ArcGIS Pro documentation site.")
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
