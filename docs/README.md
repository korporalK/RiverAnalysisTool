# RiverAnalysisTool Documentation

> **For Users & Contributors:** The primary, searchable manual lives on the **[RiverAnalysisTool Documentation Website](https://korporalk.github.io/RiverAnalysisTool/)**, generated directly from [`toolbox/RiverAnalysisTools.pyt`](../toolbox/RiverAnalysisTools.pyt) and `docs_site/`.

## Directory Layout

| Path | Role |
| :--- | :--- |
| [`agents/`](./agents/operations.md) | Contributor & AI agent guides (operations runbook, domain-doc convention, GitHub issues & triage labels) |
| [`adr/`](./adr/README.md) | Architecture Decision Records chronology (`ADR-001`–`ADR-016` and new `ADR-XXXX-<slug>.md` records) |
| [`benchmarks/`](./benchmarks/v1_after_results.json) | Machine-readable CSV/JSON benchmarks read by the docs site generator and automated parity tests |
| [`figures/`](./figures/doc_00_3part_2article_architecture.png) | Architecture diagrams and validation plots bundled into the docs site |
| [`research/`](./research/README.md) | **Historical archive** of early manuscript blueprints, experiment ledger, river compendium, and peer-review audits (not active runtime instructions) |
| [`VERSIONING.md`](./VERSIONING.md) | Semantic versioning and `0.x.y` Alpha release lifecycle (`v1.0.0` reserved for final publication release) |
| [`REPO_STRUCTURE_AND_DATA_LAYOUT.md`](./REPO_STRUCTURE_AND_DATA_LAYOUT.md) | Tracked codebase tree vs. local untracked datasets, caches, and `GpMessages/` |

## Research Manuscripts (`papers/`)

Active manuscript workspaces live under [`../papers/`](../papers/) (arXiv links will be added here once published):

- [`papers/article1_bankline_extraction/`](../papers/article1_bankline_extraction/) — Automated multi-sensor bankline, polygon, and centerline extraction across continental rivers.
- [`papers/article2_brahmaputra_migration/`](../papers/article2_brahmaputra_migration/) — 30-year Brahmaputra–Yarlung Tsangpo–Jamuna bankline migration, planform budgets, and migration forecasting.
- [`papers/shared/`](../papers/shared/) — Shared BibTeX references and arXiv preprint template.
