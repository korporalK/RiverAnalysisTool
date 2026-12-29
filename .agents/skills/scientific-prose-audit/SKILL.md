---
name: scientific-prose-audit
description: Write, edit, or audit peer-reviewed scientific manuscripts for top-journal prose craft, jargon-free rigor, zero-trust multi-reader review, full-page PDF layout, and arXiv HTML (LaTeXML/ar5iv) compatibility. Use when drafting or revising academic papers, stripping AI-voice/marketing/internal-decision leaks, explaining specialist jargon without losing mathematical precision, running a 7-persona manuscript audit and debate, or preparing LaTeX sources for clean dual PDF and HTML rendering.
---

# Scientific Prose Audit

Produce scientific manuscripts that read like top human-edited journals: persuasive through evidence and structure rather than hype, clear to intelligent non-specialists without diluting technical or mathematical rigor, free of internal engineering chatter, and clean in both PDF and arXiv HTML (`dual-render`).

## Reference Routing

Load only the reference needed for your current step:

- **Drafting, rewriting, pruning, or jargon translation**: [`references/prose_craft_rubric.md`](references/prose_craft_rubric.md)
- **7-persona audit, cross-persona debate, full-page PDF check, or arXiv LaTeXML HTML audit**: [`references/multi_reader_and_html_audit.md`](references/multi_reader_and_html_audit.md)

## Workflow

Execute steps in order. Keep audits read-only until all findings are synthesized; apply edits only inside the authorized manuscript scope.

### 1. Map the Narrative Arc & Inclusion Boundaries

Read the target manuscript end-to-end and build a one-line-per-paragraph **reverse outline** before touching prose.

- Confirm each major section executes an **OCAR** arc (Opening, Challenge, Action, Resolution) and answers the reader's section-level "So What?".
- Tag each paragraph as *load-bearing* (removing breaks the argument), *supporting* (context only; keep tight), or *redundant/leak* (candidate for deletion or consolidation).
- **Done when**: every paragraph has a single core claim, a structural tag, and zero duplicated purposes across sections.

### 2. Rewrite for Prose Craft, Rigor & Jargon Clarity

Read [`references/prose_craft_rubric.md`](references/prose_craft_rubric.md) and pass through the manuscript sentence by sentence.

- Align sentences to **topic-stress** flow (familiar context first, new takeaway at syntactic closure), keep subjects close to active verbs, and place action in verbs rather than nominalizations.
- Enforce **anti-hype calibration**: earn persuasion from the knowledge gap, effect sizes, and honest boundaries instead of promotional adjectives or apologetic repetition.
- Purge every **internal-decision leak** (version-changelog narration, dev/agent history, defensive meta-commentary) via explicit disposition: `DELETE`, `CONDENSE`, or `REFRAME`.
- Attach a concise plain-English **gloss** at first use of every specialist term or acronym while preserving exact symbols, equations, units, and formal definitions.
- Standardize notation, italics, equation punctuation, tense, and heading hierarchy.
- **Done when**: every sentence passes the inclusion filter, zero unexplained acronyms remain at first use, zero internal leaks remain, and every quantitative claim stays numerically exact.

### 3. Run the 7-Persona Zero-Trust Audit & Debate

When performing a comprehensive pre-submission review (or when requested), read [`references/multi_reader_and_html_audit.md`](references/multi_reader_and_html_audit.md).

- Run Round 1 independently across all 7 roles (method specialist, non-specialist technical reader, domain expert & internal-docs scout, prose/format editor, visual/PDF/HTML auditor, citation-claim & numeric fact-checker, and epistemologist). Anchor every finding to `file:line`.
- Run Round 2 to resolve cross-persona tensions explicitly (e.g., nuance vs. accessibility, completeness vs. pruning, caveat honesty vs. confident framing) and emit one prioritized edit plan.
- Treat role separation as a coverage tool rather than independent proof; verify load-bearing citations and numbers against primary sources and raw workspace artifacts.
- **Done when**: all 7 audit files/sections are line-anchored, every Round 2 conflict has an explicit ruling, and every factual/numeric discrepancy is traced to a primary source or raw file.

### 4. Verify Dual-Render Output (PDF + arXiv HTML)

Follow the visual and LaTeXML sections of [`references/multi_reader_and_html_audit.md`](references/multi_reader_and_html_audit.md).

- Render **every page** of the compiled PDF (`pdftoppm -png -r 150`) and inspect every page visually for clipping, cramping, orphans/widows, float pileups, math/font glitches, figure readability, and caption clarity. Never sample a subset of pages.
- Run a static LaTeXML/ar5iv trap scan across all `.tex` inputs and run a live HTML test conversion when `latexml`, `pandoc`, or `make4ht` is installed.
- **Done when**: every PDF page (`1..N`) is logged with pass/defect status, every high-risk LaTeXML trap has a concrete fix, and any test HTML output builds without fatal errors or unparsed-math losses.

### 5. Apply Minimal Fixes, Re-Verify & Report

- Apply approved edits cleanly without altering verified empirical values, citations, or scope.
- Recompile the PDF (and HTML test build if applicable), visually re-inspect every modified page plus its neighbors, and confirm zero new layout or cross-reference warnings (`??`, undefined citations, overfull boxes beyond tolerance).
- **Done when**: clean rebuild succeeds, modified pages pass visual check, all cited numbers still match primary data, and the final summary lists edits, resolved conflicts, and any remaining limitations requiring author judgment.

## Hard Guardrails

- **Preserve evidence verbatim**: never round away precision, soften supported findings, fabricate citations, or alter reported numbers to smooth prose.
- **Respect source boundaries**: keep raw data, code, and unrelated files untouched during a prose audit.
- **Single-pass discipline**: fix real clarity, rigor, leak, or rendering defects; leave sound, accurate passages intact.
