Audit and fix the channel-pruning logic in the Ganga bankline extraction workflow to retain genuine river features (anabranches, braid plain slivers, confluence water bodies) while excluding external water bodies. Do this in two phases, with no code changes until Phase 1 is reported and confirmed.

Working directory: c:\Attic\Projects\Spatial\RiverAnalysisTool
Integrity mode: [OPEN: Which of these should the team NOT be allowed to do?]

## Requirements

### R1. Phase 1: Diagnose and Explain (No Code Changes)
Locate every step in the pipeline (`scripts/RiverBodyExtractor.py` and related scripts) that removes, filters, or disconnects water polygons or pixels.
For each step, report in plain language:
- The rule applied and exact parameter values.
- The design rationale and targeted canal/irrigation case.
- Why it wrongly removes secondary channels, braid plain slivers, or confluence bodies.
Produce a diagnostic output for 2022-10-15:
- A polygon layer of all removed water features with attributes: feature ID, area, max/mean width, length, sinuosity, distance to main centerline, connectivity (connected / disconnected), and REASON_CODE.
- A summary table of removed area and count per reason code.
Identify the cause of straight-line shortcuts in banklines (e.g., bridging gaps between disjoint components, simplification, convex hull, snapping) and confirm or rule it out.
Report all findings and wait for user confirmation before beginning Phase 2.

### R2. Bankline Definition Clarification
Establish the bankline definition before Phase 2 implementation:
[OPEN: Is the bankline definition the outer limit of the active channel belt (including mid-channel bars and islands), the edge of the water polygon only, or decided after Phase 1?]

### R3. Phase 2: Redesign Pruning Logic (Default to Keep)
Prune water features only on positive evidence that they are artificial or external; never merely because they are small, narrow, secondary, or not the largest component.
Treat a feature as part of the main river if ANY of these hold:
- Hydrologic connectivity (connected by water at mapped stage or within tolerance along a bifurcation; anabranches rejoining downstream are always kept).
- Inside the active channel belt (within morphological closing envelope of water plus bar/sand mask).
- Natural planform (sinuous, variable width, tapering, bar-associated geometry).
- Multi-temporal persistence (present as water across other dates/years).
- Confluence logic (tributaries kept up to confluence zone and clipped at defined distance upstream).
Treat a feature as artificial/external only if it meets multiple positive criteria (rectilinear geometry/constant width, sharp-angle offtake/regulators, outside active belt along field boundaries, matching external canal datasets [OPEN: Are external canal datasets available?], or disconnected water body outside the belt).
Replace single-threshold pruning with a scored or rule-based classification assigning CLASS (MAIN_RIVER, ARTIFICIAL, UNCERTAIN), REASON_CODE, and SCORE.
Keep UNCERTAIN features in the river mask and flag them for review.
Remove gap-bridging that creates straight-line shortcuts. Where banklines must cross a gap, use a documented tolerance and tag those segments.
Make all thresholds configurable parameters in one commented configuration block.
Write CLASS, REASON_CODE, and SCORE into output attributes.

### R4. Validation and Generalization
Re-run for 2022-10-15 and provide before/after overlays of the five failure locations, plus metrics: water area removed before vs. after, and count of features changed class.
Test the logic on at least two other dates or reaches (including a non-braided, single-thread reach) to confirm generalization without letting irrigation canals back in [OPEN: Which two dates or reaches should be used?].
Provide a list of remaining UNCERTAIN features with screenshots and IDs.

## Acceptance Criteria

### Phase 1 Diagnosis
- [ ] All pruning, filtering, and disconnecting steps in `scripts/RiverBodyExtractor.py` and related scripts identified with exact parameter values and failure causes, with no code modified.
- [ ] Diagnostic polygon layer of all removed water features generated for 2022-10-15 with fields: feature ID, area, max/mean width, length, sinuosity, distance to main centerline, connectivity, and REASON_CODE.
- [ ] Summary table of removed area and count per reason code generated.
- [ ] Root cause of straight-line shortcuts identified and verified.
- [ ] Diagnostic report delivered and explicit user confirmation obtained before starting Phase 2.

### Phase 2 Implementation
- [ ] Multi-criteria classification implemented outputting MAIN_RIVER, ARTIFICIAL, and UNCERTAIN with REASON_CODE and SCORE.
- [ ] UNCERTAIN features remain in the river mask and are flagged for review.
- [ ] Straight-line gap bridging removed; necessary gap crossings adhere to documented tolerance and are tagged.
- [ ] All pruning thresholds consolidated in a single commented configuration block.
- [ ] Output attributes contain CLASS, REASON_CODE, and SCORE.

### Validation
- [ ] Before/after comparison for 2022-10-15 across the five failure locations demonstrates retention of secondary channels, braid plain slivers, and confluence water bodies, with quantitative before/after area and class change metrics.
- [ ] Successful validation runs on two additional dates/reaches (including one non-braided reach) demonstrating stability and canal exclusion.
- [ ] Complete catalog of UNCERTAIN features delivered with IDs and screenshots.
