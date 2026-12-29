# Multi-Reader Zero-Trust Audit & Dual-Render (PDF / arXiv HTML) Checklist

Use this protocol for comprehensive peer-review simulation, full-page visual verification of compiled PDFs, and arXiv HTML (`LaTeXML` / `ar5iv`) readiness. Adapt the 7 persona briefs to the paper's discipline while keeping their skeptical roles strictly distinct.

---

## Part 1: 7-Persona Zero-Trust Reader Audit & Debate

**Operating stance:** Assume earlier drafting passes missed subtle errors, unverified citations, opaque jargon, internal leaks, and layout defects. During the audit phase, **all readers are strictly read-only**—never edit manuscript files before completing Round 1 and Round 2 synthesis.

> **Epistemic note**: Role separation surfaces blind spots across lenses, but multiple personas run on the same model class do not constitute independent statistical error processes. Always verify factual, numerical, and citation claims against primary sources and raw workspace files.

### The 7 Generalized Seats

| Seat | Role Name | Discipline Adaptation & Core Audit Scope |
|---|---|---|
| 1 | `reader-method` | **Technical / Instrument / Measurement Specialist**: coordinate/unit/scaling math, sensor or experimental physics, calibration, assumptions, numerical stability, edge cases, and whether any technical step is hand-waved. |
| 2 | `reader-nonspec` | **Adjacent-Field Technical Reader (Non-Specialist)**: lists every unexplained domain term/acronym with a 1-phrase plain-English `gloss`; tests algorithmic/experimental self-containment ("could I re-implement this conceptually without reading code?"); flags runtime/reproducibility/version clutter. |
| 3 | `reader-domain` | **Core Subject-Matter Expert & Internal-Docs Scout**: audits physical/theoretical correctness and mechanistic rigor; scans internal notes/benchmarks/diagnostics to catch verified insights accidentally omitted; flags internal bookkeeping masquerading as science. |
| 4 | `reader-prose` | **Journal-Level Prose & Format Editor**: applies [`prose_craft_rubric.md`](prose_craft_rubric.md) sentence by sentence—AI-voice/hype detector, internal-decision `leak` purge (`DELETE` / `CONDENSE` / `REFRAME`), heading/italic/math/tense/punctuation consistency, and paragraph cohesion. |
| 5 | `reader-design` | **Visual Design, Figure, Complete-PDF & arXiv HTML Auditor**: renders and inspects **every single PDF page** (Part 2) and runs full `LaTeXML` / `ar5iv` compatibility + live HTML test check (Part 3). |
| 6 | `reader-curation` | **Data Curation, Citation-Claim & Numeric Fact-Checker**: verifies primary-source **claim faithfulness** (not just DOI existence!) for 15–20+ load-bearing citations; cross-checks every repeated number across text/tables/captions/companion papers and raw CSV/JSON artifacts; checks code/data availability links, paths, and venue-required backmatter. |
| 7 | `reader-phil` | **Philosophy of Science & Skeptical Epistemologist**: audits epistemic demarcation (observation vs operational definition vs algorithmic artifact vs physical reality), circularity, post-hoc rationalization, negative-result over/under-interpretation, and persuasion without salesmanship or excessive defensiveness. |

### Two-Round Execution Protocol

1. **Round 1 — Independent Read-Only Audits**
   - Each seat writes one line-anchored Markdown report with:
     - exact `file:line` references (or PDF page number / figure ID),
     - severity (`CRITICAL` / `MAJOR` / `MINOR`),
     - exact issue and primary-source/raw-file proof where applicable,
     - concrete replacement prose, LaTeX patch, or `DELETE`/`CONDENSE`/`REFRAME` ruling.
   - Each seat also submits **1 cross-persona debate point** where its priority may conflict with another seat (e.g., `reader-nonspec` wanting a shorter gloss vs `reader-domain` demanding full nuance; `reader-prose` wanting to cut a caveat vs `reader-phil` defending epistemic transparency).
2. **Round 2 — Cross-Persona Debate & Ruling**
   - Adjudicate every raised tension explicitly using this template:
     - **Tension**: `[Seat A] vs [Seat B] — exact topic and line`
     - **Core trade-off**: accuracy / clarity / rigor / scope / space
     - **Ruling**: concrete edit directive (e.g., "Keep canonical term + 8-word gloss; move sensitivity caveat to Table S2; cut redundant Methods restatement.")
3. **Consolidated Action Matrix**
   - Deduplicate overlapping findings into one prioritized edit checklist ordered by:
     1. `CRITICAL` factual, numeric, citation-claim, or epistemic errors,
     2. `MAJOR` structural, leak, jargon, or algorithmic self-containment gaps,
     3. `MAJOR` visual PDF clipping/overlap or arXiv HTML breakage traps,
     4. `MINOR` copyediting, typography, and micro-polish.

---

## Part 2: Complete-Page PDF Visual Inspection Protocol

**Zero-sampling rule**: inspect **every page (`1..N`)** of every compiled PDF. Defects frequently hide on quiet mid-paper tables, continuation floats, or the final References/Appendix page.

1. **Render every page at readable DPI** (150 DPI balances text sharpness and token cost):
   ```bash
   pdftoppm -png -r 150 main.pdf scratch/pdf_pages/page
   ```
   (Use `-r 200` to inspect tiny figure axis labels, subscripts, or crowded tables.)
2. **Inspect every page image visually** and record a page-by-page table (`Page | Status | Defects | Fix`). Check:
   - **Page geometry & flow**: margin bleed/overfull lines, orphan headings at page bottoms, widow lines at page tops, awkward half-empty pages, float pileups drifting sections away from callouts.
   - **Typography & math**: broken glyphs, missing bold/italic contrast, garbled subscripts/superscripts, inconsistent equation spacing, `??` unresolved refs/citations, ugly line breaks around URLs or long identifiers.
   - **Tables**: cramped columns, clipped right edges, misaligned decimals, inconsistent significant digits/units, ungrouped headers, overflowing footnotes.
   - **Figures & maps**: overlapping text labels, unreadable font sizes at print scale, inconsistent color palettes/legends across figures, colorblind-hostile encodings, missing scale bars/north arrows/units/error bars where required, clipped panel letters `(a)/(b)/(c)`, caption clutter.
   - **Front/back matter**: author/affiliation rendering, running headers/footers, page numbering, appendix labeling, clean final bibliography page balance.
3. **Post-edit verification**: after recompiling, re-render and visually inspect **every modified page plus its immediate neighbors** to verify no float shifted into a new defect.

---

## Part 3: arXiv HTML (`LaTeXML` / `ar5iv`) Compatibility Checklist

`arXiv` HTML and `ar5iv` compile LaTeX through **LaTeXML**, which builds a semantic XML/HTML tree instead of running a layout-only PDF engine. Prefer semantic LaTeX over low-level box/spacing hacks.

### Known Breakage Traps & Fixes

| Construct / Package | LaTeXML / ar5iv Risk | Safe Dual-Render Fix |
|---|---|---|
| **`authblk`** | Low-level `\author`/`\affil` token rewrites can drop affiliations or leak macro names in HTML headers. | Prefer native class author blocks (`\author{...\and...}`, `amsart`/`acmart` macros). If `authblk` is required, avoid nesting `\textbf`, `\color`, or custom macros inside `\author`/`\affil`. |
| **`lineno` / `\linenumbers`** | Injects PDF vertical-list margin boxes that overlap text or break block HTML structure. | Strip for arXiv submission, or guard behind a non-HTML conditional / omit in camera-ready and arXiv sources. |
| **`tcolorbox`, `\fbox{\parbox{...}}`, nested boxes** | Heavy TikZ/PGF box registers degrade poorly, clip content, or fail with verbatim/tables inside. | Avoid decorative framing boxes for prose; use standard semantic environments (`quote`, `theorem`, `remark`, `itemize`) or minimal unnested boxes without verbatim/tabular payloads. |
| **`\resizebox`, `\adjustbox`, table wrappers** | Forces rigid pt-based scaling or throws undefined/poor-rendering warnings in fluid HTML; wrapping `threeparttable` breaks box-width calculation. | Remove `\resizebox`/`\adjustbox` around tables; tune column layout cleanly with `tabularx`, `p{...}`, `\small`, or `\setlength{\tabcolsep}`. Keep `threeparttable` flat and unnested directly around `tabular` + `tablenotes`. |
| **Complex tables (`\multicolumn`, `\multirow`, `@{\extracolsep}`, `longtable`)** | Misaligned spans, collapsed widths, or lost headers in responsive HTML. | Use `booktabs` (`\toprule`, `\midrule`, `\bottomrule`) with explicit column specifiers, clean `<caption>` + `\label`, and minimal spanning. |
| **Custom macros (`\def`, `\let`, `\futurelet`, box registers)** | Primitive TeX black boxes cause `unparsed_math`, `ambiguous_math`, or missing tokens. | Use standard `\newcommand` / `\renewcommand`; avoid redefining core operators (`+`, `-`, `\section`); keep math macros expanding to standard `amsmath` tokens. |
| **Macros in `\section{}` / `hyperref` PDF-string warnings** | Math or custom macros inside headings trigger `Token not allowed in a PDF string` and mangled HTML/TOC anchors. | Wrap heading math/symbols with `\texorpdfstring{$E_{\mathrm{max}}$}{E_max}`. |
| **Raw Unicode & smart punctuation** | Curly quotes (`“”‘’`), non-breaking spaces (`U+00A0`), raw minus (`−`), `×`, `°`, `²`, `—` trigger encoding warnings or mojibake. | Replace with ASCII/LaTeX equivalents: `` `` '' ``, `~`, `$-1$`, `$\times$`, `$^{\circ}$`, `$^{2}$`, `--` / `---`. |
| **Images (`graphicx`) & accessibility** | Missing alternative text breaks HTML accessibility. | Supply `\includegraphics[alt={Concise description of figure}]{fig.pdf}` (note: avoid unsupported macros/braces inside `alt={}`). |
| **Conditional files (`\IfFileExists{...}`) & missing `.sty`** | Unbundled generated metric files or niche `.sty` files yield silently omitted data or missing-binding errors. | Verify every `\input`/`\IfFileExists` target is bundled in the submission tarball; avoid niche packages lacking LaTeXML bindings. |
| **`00README.XXX` & legacy `nohypertex`** | `nohypertex` is a deprecated DVI-era flag that conflicts with web-native hyperlinking; `00README` is ignored by LaTeXML. | Remove `nohypertex`; load `hyperref` cleanly with no legacy driver option. Name the entry file clearly (`main.tex` or `ms.tex`). |

### HTML Verification Procedure

1. **Probe available local converters**:
   - Prefer `latexml` + `latexmlpost` if installed (closest match to arXiv HTML):
     ```bash
     latexml --destination=scratch/html_test/paper.xml main.tex
     latexmlpost --destination=scratch/html_test/paper.html scratch/html_test/paper.xml
     ```
   - Otherwise fall back to `pandoc` or `make4ht` for a smoke test of semantic structure, tables, refs, and math (noting clearly in the report that it is *not* full LaTeXML parity):
     ```bash
     pandoc main.tex -s --mathjax -o scratch/html_test/paper.html
     ```
2. **Run a static trap scan** over every `.tex` file (even when a live converter runs) checking for:
   - `\\usepackage.*(authblk|lineno|tcolorbox|adjustbox|multirow|longtable)`,
   - `\\(fbox|parbox|resizebox|def\b|let\b|futurelet|nohypertex|IfFileExists)`,
   - non-ASCII codepoints (`ord(ch) > 127`) outside intended bibliography entries,
   - `\\includegraphics` lines missing `alt=`,
   - `\section{...}` / `\subsection{...}` containing raw `$...$` without `\texorpdfstring`.
3. **Inspect build logs & output**: flag every `Error:`, `Warning:unparsed_math`, `Warning:ambiguous_math`, `Missing binding`, undefined control sequence, broken table span, or missing figure/equation anchor. Record the exact `.tex` line and concrete fix.
