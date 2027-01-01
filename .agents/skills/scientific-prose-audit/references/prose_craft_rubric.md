# Scientific Prose Craft Rubric

Domain-agnostic editing standard for peer-reviewed scientific articles. Use this guide to turn accurate technical drafts into clear, persuasive, human-grade journal prose without losing mathematical or empirical rigor.

## 1. Persuasion Without Marketing or Condescension

Credible scientific persuasion comes from **narrative structure and calibrated evidence**, never from promotional adjectives or defensive lecturing.

- **Use OCAR narrative architecture** (Schimel, *Writing Science*) at paper and section scale:
  - **Opening**: frame the physical, theoretical, or practical system and its stakes in accessible terms.
  - **Challenge**: sharpen the specific knowledge gap, contradiction, or bottleneck. Without a crisp challenge, results read like unmotivated logging.
  - **Action**: describe the method and present the evidence that tests the challenge.
  - **Resolution**: state what changed in understanding, returning to the opening scale at a higher level of precision.
- **Earn significance through contrast and magnitude**: pair the gap with exact quantified deltas (effect sizes, error reductions, uncertainty bounds, failure modes) instead of claiming work is *groundbreaking*, *novel*, *unprecedented*, *remarkable*, or *transformative*.
- **Calibrate claim strength to evidence**:
  - Empirical results *show*, *indicate*, *support*, or *bound*—reserve *prove* for formal mathematical proofs.
  - Report factual measurements and methods flatly without timid hedging (*"achieved 84% recall"*, not *"appeared to achieve"*).
  - State limitations once, crisply, with quantitative bounds and concrete consequences; confident naming of scope boundaries builds reviewer trust far more than apologetic repetition.
- **Match respectful peer register**: assume an intelligent, time-pressed scientist from an adjacent field. Explain specialist conventions cleanly without lecturing basic concepts or talking down (*"obviously"*, *"simply"*, *"it is easy to see"*, *"as any researcher knows"*).

## 2. Gopen–Swan Reader-Expectation Architecture

Complex science feels hard mainly when sentence structure fights how readers parse information (Gopen & Swan, *The Science of Scientific Writing*).

| Principle | Target Structure | Diagnostic Failure |
|---|---|---|
| **Topic Position (opening)** | Put familiar context, backward links, or the sentence's grammatical "character" first. | Opening with an unannounced acronym or nested prepositional phrase that hides whose story the sentence tells. |
| **Stress Position (closure)** | Place the single most important *new* finding, parameter, or implication at the very end. | Trailing throwaway qualifiers (*"in the present study"*, *"as noted earlier"*) at the end, diluting the takeaway. |
| **Old-to-New Chain** | Feed the stress-position concept of Sentence A into the topic position of Sentence B. | Jumping between unrelated subjects from sentence to sentence so readers must re-index the paragraph mentally. |
| **Subject–Verb Proximity** | Follow the grammatical subject with its main verb within a few words. | Burying the verb 12–20 words after the subject inside long modifying clauses. |
| **Action in Verbs** | Express processes as concrete verbs (*"estimates"*, *"converges"*, *"partitions"*). | Packing action into nominalizations (*"performs an estimation of"*, *"achieves convergence in"*). |
| **One Unit, One Job** | Give each sentence, paragraph, and section one coherent function. | Cramming method setup, caveat, and interpretation into one 60-word sentence. |

**Before / After (generic ML/physics example):**
- *Weak*: "The reduction of variance in gradient estimation across heterogeneous batches, which is a well-known challenge when training distributed models, was achieved by our method through stratified resampling, as shown in Table 2."
- *Strong*: "Distributed training across heterogeneous batches inflates gradient-estimation variance. Stratified resampling lowers that variance by 28% (Table 2)."

## 3. Sticky Prose Without Oversimplifying

Memorable scientific prose balances elegance with accuracy:
- **Simple, not simplistic**: strip redundant words and decorative clauses while keeping every necessary qualifier, boundary condition, and equation.
- **Concrete anchors**: ground abstract claims in observable quantities, mechanisms, regimes, or concrete cases rather than stacked abstract nouns (*"cross-scale spatiotemporal generalization framework"* -> name what varies across which scales).
- **Knowledge-gap tension**: highlight where observations diverge from standard expectation; readers remember mechanisms that explain surprises.
- **Read-aloud rhythm**: read dense passages aloud (mentally or literally). Split sentences where breath or attention stalls; mix crisp takeaway sentences with well-paced explanatory ones rather than writing uniform monotone blocks.

## 4. Sentence-Level Inclusion & Pruning Filter

Run every paragraph and borderline sentence through this filter before finalizing:

| Test Question | Disposition | Action |
|---|---|---|
| Does removing this break an argument, method reproducibility, or claim calibration? | **KEEP** | Tighten wording to load-bearing core; invest revision effort here. |
| Does it supply essential context or transition that isn't obvious? | **CONDENSE** | Trim to one direct clause or sentence; combine with an adjacent paragraph if stubby. |
| Is the underlying fact useful, but framed as self-justification or process history? | **REFRAME** | Express solely as a scientific property, trade-off, or assumption (see Section 5). |
| Does it repeat what a figure, table, or adjacent sentence already states—or add zero testable content? | **DELETE** | Cut cleanly. Let figures/tables carry raw cell values; prose interprets patterns and mechanisms. |

**Section-level "So What?" check:**
- **Title**: core mechanism/finding in dense, neutral words—free of hype.
- **Abstract**: context/gap, approach, primary quantified evidence, boundary/implication; minimal acronyms, zero citations.
- **Introduction**: broad stakes -> narrow bottleneck -> exact open question -> concise un-hyped preview of contribution.
- **Methods**: sufficient for independent conceptual re-implementation without opening the codebase.
- **Results**: lead with the finding/pattern, then point to test/statistic/figure.
- **Discussion**: interpret mechanisms against prior work, state negative results and limits plainly, delineate what remains unresolved.
- **Conclusion**: one sharp takeaway grounded strictly in demonstrated evidence.

## 5. Internal-Decision Leak Filter

Public scientific articles report durable knowledge, not project history. Flag and resolve every **leak**—text revealing internal development chatter, version churn, agent workflows, or defensive self-justification:

| Leak Pattern | Example (Leak) | Disposition & Clean Rewrite |
|---|---|---|
| **Git / version changelog narration** | "Unlike v1, which had artifacts, our v2 pipeline adds Step 4 and reprocessed the baseline in v3." | **REFRAME** as current scientific design (or report a controlled ablation without repo version tags): "Including Step 4 removes boundary artifacts across 9 of 10 test sites (ablation, Table 4)." |
| **Defensive meta-justification** | "We chose X instead of Y because reviewers might complain / Y was too slow in our earlier script / to avoid overclaiming." | **CONDENSE / REFRAME**: "We adopt X because it bounds variance in O(n) time without assuming stationarity (unlike Y)." |
| **Apologetic caveat loops** | Repeating the same limitation in Abstract, Intro, Methods, Results, Discussion, and Conclusion. | **CONDENSE**: Name the boundary once sharply in Methods/Discussion (plus a brief clause in Abstract if scope-critical). |
| **Tooling / agent / repo artifacts** | Referencing internal scratch paths, prompt rules, temporary branch names, or unreferenced helper scripts. | **DELETE** (or replace with public DOI/archived release path in Data & Code Availability). |
| **Empty process commentary** | "This section will now proceed to discuss our findings in detail." | **DELETE**. Start immediately with the finding or method (keep only high-level Introduction roadmap sentences when venue style expects them). |

## 6. Precision-Preserving Jargon Translation

Accessible prose never trades away accuracy. Apply the **first-use `gloss` rule**:

1. **Keep the canonical term and symbol** whenever the discipline relies on it (e.g., exact statistical test, physical index, domain noun, mathematical operator).
2. **Attach a 1-phrase intuitive anchor at first use**—plain English describing *what it measures, does, or represents*, not a textbook paragraph.
   - *Pattern*: `[Canonical Term] ([plain-English operational meaning], [symbol/unit if relevant])`.
   - *Generic example*: "heteroskedasticity-consistent standard errors (uncertainty estimates that remain valid when error variance changes across observations, HAC SE)"
   - *Generic example*: "conformal prediction interval (a distribution-free range calibrated on held-out residuals to meet a target coverage rate)"
3. **Never substitute vague synonyms to avoid repetition**: keep one exact term per construct across the manuscript. Define near-synonyms once if the distinction matters; avoid synonym cycling (*"model"* -> *"framework"* -> *"engine"* -> *"pipeline"* in one paragraph).
4. **Control acronym density**: introduce an acronym only if used 3+ times after definition; write short phrases out in full when rare. If >12 specialist symbols/acronyms persist, add a compact Nomenclature/Glossary table in the manuscript or appendix.
5. **Preserve algorithmic self-containment**: if an adjacent-field engineer could not trace the pipeline's input -> transformation -> edge-case handling -> output from prose and equations alone, name the missing step explicitly instead of gesturing at "standard preprocessing" or source code.

## 7. High-Signal Anti-AI-Voice Diagnostic

Check for structural and lexical tics that make scientific drafts feel synthetic—treat as editorial prompts, not mechanical bans:

- **Throat-clearing**: cut *"It is important to note that"*, *"It is worth mentioning"*, *"In today's rapidly evolving..."*, *"As a matter of fact"*, *"When it comes to"*.
- **Empty promotional verbs/adjectives**: scrutinize *delve, underscore, showcase, foster, leverage, harness, streamline, pivot(al), crucial, tapestry, realm, multifaceted, nuanced, holistic, robust* (keep *robust* only for formal statistical/control robustness, and literal domain terms like *landscape* in ecology).
- **Rule-of-three compulsion**: let evidence dictate list length (2 or 4 items beat 3 padded ones).
- **Formulaic binary contrasts**: replace repetitive *"not just X, but Y"* / *"rather than X, it is Y"* framing with direct statements of the real relationship.
- **Mirror paragraphs & colon-list fragmentation**: vary paragraph shape to match content needs (procedural Methods vs exploratory Discussion); integrate short enumerations into flowing prose when lists chop the argument.
- **Excessive em dashes & semicolons**: use periods when a clause carries a distinct thought; reserve em dashes and semicolons for genuine tightening.

## 8. Formal Formatting & Notation Consistency

- **Heading hierarchy**: parallel grammatical style at each level; match target venue numbering/section labels (e.g., IMRaD vs Earth-science vs CS conventions).
- **Mathematics & units**: italicize scalar variables (`$x$`, `$k$`, `$p$`), set units, chemical/species formulas, multi-letter operators, and descriptive subscripts upright (`$\mathrm{m\,s^{-1}}$`, `$E_{\mathrm{max}}$`), and use thin spaces between number and SI unit.
- **Equation punctuation**: treat displayed equations as grammatical parts of the enclosing sentence (trailing comma before *"where ..."*, period at sentence end; explain every newly introduced symbol directly below).
- **Typographic italics**: apply venue convention consistently for Latin phrases (*in situ*, *a priori*, *et al.*, *sensu stricto*), foreign technical terms, and genus/species names.
- **Tense discipline**: past tense for specific study actions and observed results (plus past literature findings); present tense for established theory, model definitions, figure descriptions, and enduring interpretations.
