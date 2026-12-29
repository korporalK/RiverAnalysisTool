#!/usr/bin/env python3
"""Build self-contained arXiv upload tarballs and run standalone AutoTeX smoke tests.

Usage:
    python scripts/paper/package_arxiv.py --test-compile
    python scripts/paper/package_arxiv.py --article 1 --test-compile
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path


ARXIV_LIMIT_MB = 50.0

ARTICLES = {
    "1": {
        "slug": "article1_arxiv",
        "dir": "papers/article1_bankline_extraction",
        "fig_prefix": "../figures/article1/",
        "extra_tex": ["metrics_global_v2.tex"],
        "arxiv_cats": "physics.geo-ph (cross-list: cs.CV, eess.IV)",
    },
    "2": {
        "slug": "article2_arxiv",
        "dir": "papers/article2_brahmaputra_migration",
        "fig_prefix": "../figures/article2/",
        "extra_tex": [],
        "arxiv_cats": "physics.geo-ph (cross-list: stat.AP, cs.LG)",
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_tex_on_path() -> dict[str, str]:
    env = os.environ.copy()
    if shutil.which("pdflatex", path=env.get("PATH")):
        return env
    # Windows MiKTeX fallback (per-user install)
    candidates = [
        Path(env.get("LOCALAPPDATA", "")) / "Programs" / "MiKTeX" / "miktex" / "bin" / "x64",
        Path(env.get("USERPROFILE", "")) / "AppData" / "Local" / "Programs" / "MiKTeX" / "miktex" / "bin" / "x64",
    ]
    for c in candidates:
        if (c / "pdflatex.exe").exists():
            env["PATH"] = str(c) + os.pathsep + env.get("PATH", "")
            break
    return env


def get_pdf_pages(pdf_path: Path, env: dict[str, str]) -> int | None:
    pdfinfo = shutil.which("pdfinfo", path=env.get("PATH"))
    if pdfinfo:
        res = subprocess.run([pdfinfo, str(pdf_path)], capture_output=True, text=True, env=env)
        if res.returncode == 0:
            m = re.search(r"^Pages:\s+(\d+)", res.stdout, re.M)
            if m:
                return int(m.group(1))
    try:
        from pypdf import PdfReader  # type: ignore

        return len(PdfReader(str(pdf_path)).pages)
    except Exception:
        return None


def rewrite_tex_for_arxiv(tex: str, fig_prefix: str) -> tuple[str, list[str]]:
    """Rewrite figure and bibliography paths to a flat self-contained tarball layout."""
    found_figs: list[str] = []

    def _repl_fig(match: re.Match[str]) -> str:
        prefix = match.group(1)
        rel = match.group(2).strip()
        if rel.startswith(fig_prefix):
            fname = rel[len(fig_prefix) :]
        else:
            fname = Path(rel).name
        if fname not in found_figs:
            found_figs.append(fname)
        return f"{prefix}figures/{fname}}}"

    tex_out = re.sub(
        r"(\\includegraphics(?:\[[^\]]*\])?\{)([^}]+)\}",
        _repl_fig,
        tex,
    )
    tex_out = tex_out.replace(r"\bibliography{../shared/references}", r"\bibliography{references}")
    return tex_out, found_figs


def build_tarball(repo_root: Path, key: str, out_dir: Path) -> dict:
    spec = ARTICLES[key]
    art_dir = repo_root / spec["dir"]
    src_tex = art_dir / "main.tex"
    src_bbl = art_dir / "main.bbl"
    src_bib = repo_root / "papers" / "shared" / "references.bib"
    src_pdf = art_dir / "main.pdf"
    if not src_tex.exists() or not src_bbl.exists() or not src_bib.exists():
        raise FileNotFoundError(f"Missing required source files in {art_dir} or papers/shared/")

    raw_tex = src_tex.read_text(encoding="utf-8")
    rewritten_tex, figs = rewrite_tex_for_arxiv(raw_tex, spec["fig_prefix"])

    # Verify all referenced figures exist and copy only those
    fig_dir_src = (art_dir / spec["fig_prefix"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tar_path = out_dir / f"{spec['slug']}.tar.gz"

    with tempfile.TemporaryDirectory(prefix=f"arxiv_pkg_{key}_") as tmp:
        stage = Path(tmp)
        (stage / "figures").mkdir()
        (stage / "main.tex").write_text(rewritten_tex, encoding="utf-8")
        shutil.copy2(src_bbl, stage / "main.bbl")
        shutil.copy2(src_bib, stage / "references.bib")

        for extra in spec["extra_tex"]:
            p = art_dir / extra
            if p.exists():
                shutil.copy2(p, stage / extra)
            else:
                raise FileNotFoundError(f"Missing extra TeX input: {p}")

        for fname in figs:
            fp = fig_dir_src / fname
            if not fp.exists():
                raise FileNotFoundError(f"Referenced figure missing: {fp}")
            shutil.copy2(fp, stage / "figures" / fname)

        # Standard arXiv 00README.XXX: declare top-level file and prevent duplicate hyperref injection
        (stage / "00README.XXX").write_text(
            "main.tex toplevelfile\nnohypertex\n",
            encoding="ascii",
        )

        # Compute uncompressed total
        uncompressed_bytes = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file())
        file_list = sorted(str(p.relative_to(stage)).replace("\\", "/") for p in stage.rglob("*") if p.is_file())

        # Deterministic gzip-tar archive (sorted member names, zero aux junk)
        with tarfile.open(tar_path, "w:gz") as tf:
            for rel in file_list:
                tf.add(stage / rel, arcname=rel)

    tar_bytes = tar_path.stat().st_size
    env = ensure_tex_on_path()
    source_pages = get_pdf_pages(src_pdf, env) if src_pdf.exists() else None
    digest = sha256_file(tar_path)

    return {
        "article": key,
        "slug": spec["slug"],
        "arxiv_cats": spec["arxiv_cats"],
        "tar_path": tar_path,
        "tar_bytes": tar_bytes,
        "tar_mb": tar_bytes / (1024 * 1024),
        "uncompressed_bytes": uncompressed_bytes,
        "uncompressed_mb": uncompressed_bytes / (1024 * 1024),
        "sha256": digest,
        "files": file_list,
        "figures": figs,
        "source_pages": source_pages,
    }


def test_compile_tarball(info: dict, test_root: Path) -> dict:
    """Simulate arXiv AutoTeX: extract tarball into isolated dir and run pdflatex x3 ONLY (NO bibtex)."""
    env = ensure_tex_on_path()
    pdflatex = shutil.which("pdflatex", path=env.get("PATH"))
    if not pdflatex:
        raise RuntimeError("pdflatex not found on PATH (check MiKTeX installation).")

    work = test_root / info["slug"]
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    with tarfile.open(info["tar_path"], "r:gz") as tf:
        tf.extractall(work)

    exit_codes = []
    for _ in range(3):
        proc = subprocess.run(
            [pdflatex, "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
        )
        exit_codes.append(proc.returncode)
        if proc.returncode != 0:
            break

    log_path = work / "main.log"
    log_txt = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    latex_errors = re.findall(r"^!.*$", log_txt, re.M)
    undef_cites = re.findall(r"Citation `[^']+' on page \d+ undefined", log_txt)
    undef_refs = re.findall(r"Reference `[^']+' on page \d+ undefined", log_txt)
    missing_figs = re.findall(r"File `[^']+' not found", log_txt)
    overfull_h = re.findall(r"Overfull \\hbox.*", log_txt)

    compiled_pdf = work / "main.pdf"
    compiled_pages = get_pdf_pages(compiled_pdf, env) if compiled_pdf.exists() else None
    pages_match = (compiled_pages == info["source_pages"]) if (compiled_pages and info["source_pages"]) else False

    ok = (
        all(c == 0 for c in exit_codes)
        and not latex_errors
        and not undef_cites
        and not undef_refs
        and not missing_figs
        and compiled_pages is not None
        and pages_match
        and info["tar_mb"] < ARXIV_LIMIT_MB
        and info["uncompressed_mb"] < ARXIV_LIMIT_MB
    )
    return {
        "ok": ok,
        "exit_codes": exit_codes,
        "compiled_pages": compiled_pages,
        "pages_match": pages_match,
        "latex_errors": len(latex_errors),
        "undef_cites": len(undef_cites),
        "undef_refs": len(undef_refs),
        "missing_figs": len(missing_figs),
        "overfull_hbox": len(overfull_h),
        "work_dir": str(work),
    }


def write_manifest(out_dir: Path, records: list[dict], tests: dict[str, dict]) -> Path:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        "# arXiv Test Packaging Manifest — RiverAnalysisTool",
        "",
        f"- **Generated (UTC):** `{now}`",
        f"- **arXiv Size Limit Check:** `< {ARXIV_LIMIT_MB:.0f} MB` (compressed & uncompressed)",
        "- **AutoTeX Simulation:** Isolated extract + `pdflatex` x3 ONLY (zero `bibtex`, verifying pre-built `main.bbl`)",
        "",
        "| Tarball | arXiv Categories | Files | Tar Size (MB) | Uncompressed (MB) | Pages (Src / Test) | Errors / Undef / Missing | SHA-256 |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for r in records:
        t = tests.get(r["article"])
        if t:
            pg = f"{r['source_pages']} / {t['compiled_pages']}"
            err = f"{t['latex_errors']} / {t['undef_cites'] + t['undef_refs']} / {t['missing_figs']}"
        else:
            pg = f"{r['source_pages']} / —"
            err = "not run"
        lines.append(
            f"| `{r['tar_path'].name}` | {r['arxiv_cats']} | {len(r['files'])} | "
            f"{r['tar_mb']:.2f} | {r['uncompressed_mb']:.2f} | {pg} | {err} | `{r['sha256']}` |"
        )
    lines.append("")
    for r in records:
        lines.append(f"## Contents: `{r['tar_path'].name}`")
        lines.append("")
        for fn in r["files"]:
            lines.append(f"- `{fn}`")
        lines.append("")
    manifest_path = out_dir / "PACKAGING_MANIFEST.md"
    manifest_path.write_text("\n".join(lines), encoding="utf-8")
    return manifest_path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--article", choices=["all", "1", "2"], default="all")
    ap.add_argument("--repo-root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--out-dir", default="papers/dist")
    ap.add_argument("--test-compile", action="store_true")
    ap.add_argument("--test-root", default=None)
    args = ap.parse_args()

    repo_root = Path(args.repo_root).resolve()
    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = repo_root / out_dir

    keys = ["1", "2"] if args.article == "all" else [args.article]
    records = []
    tests = {}
    all_ok = True

    for k in keys:
        info = build_tarball(repo_root, k, out_dir)
        records.append(info)
        print(
            f"PACKAGED {info['tar_path'].name}: {info['tar_mb']:.2f} MB tar / "
            f"{info['uncompressed_mb']:.2f} MB raw | {len(info['files'])} files | "
            f"SHA256={info['sha256']}"
        )
        if args.test_compile:
            troot = Path(args.test_root) if args.test_root else Path(tempfile.gettempdir()) / "river_arxiv_test"
            tres = test_compile_tarball(info, troot)
            tests[k] = tres
            print(
                f"  AUTOTEX TEST [{k}]: ok={tres['ok']} exits={tres['exit_codes']} "
                f"pages={tres['compiled_pages']} (match={tres['pages_match']}) "
                f"err={tres['latex_errors']} undef_c={tres['undef_cites']} "
                f"undef_r={tres['undef_refs']} miss_fig={tres['missing_figs']} "
                f"overfull={tres['overfull_hbox']}"
            )
            if not tres["ok"]:
                all_ok = False

    manifest = write_manifest(out_dir, records, tests)
    print(f"MANIFEST: {manifest}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
