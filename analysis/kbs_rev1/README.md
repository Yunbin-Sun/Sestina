# Sestina revision 1 offline evidence

Run with Python 3.11+ and NumPy 2.x (reference environment 3.11 and 2.4.6). Use a clean extraction. No package installation or external service is required when NumPy is present.

```sh
python -B run_all.py --verify
python -B -m unittest discover -s tests
shasum -a 256 -c SHA256SUMS
```

The verification recomputes every table and the report in memory and compares all file hashes. Running without `--verify` writes the derived tables, report, JSON and manifest here. Do so only in a working copy. Keep assertions enabled. The Chinese SUMMARY.md is a writing brief. Every CSV includes English field names. results.json is a selection of tables with CSV strings preserved. Blank fields mean unavailable or inapplicable.

## Evidence and denominators

* A1 uses the historical full/direct same-draft comparison. Joint risk requires both observed judgments. Confirmed success requires an explicit native 1. The no-revision policy suppresses both revise and reject. Lack of a first verdict preserves the observed validated status. The traces in inputs/search.csv give requested rank, visible count after search and actual stop. A1_overlapping_codes counts a position once per code. A1_attribution groups mutually exclusive first-stage combinations by earliest layer and lexicographic code. No reconstructed run has been added.
* A2 uses extension first and second verdicts, plus separate original A-arm verdicts for the 24 starts reused at M1. inputs/rejected.csv records parse details and the OpenApps pre-validation wire failure. inputs/fences.json preserves all 63 raw fenced strings and public controls. src contains the local validators and their dependencies. The intervention runs in memory only. It does not claim recovered executions.
* A3 uses delivery class digests from both frozen projections. PSE uses the observed frequency distribution. Failed interpretations cannot enter the effective set. Every other scheduled position outside that set has a separate singleton in execution entropy. A3_cells holds all empirical class counts. A3_paired uses proportions for delivery metrics. The A3_bias estimands condition on both methods having two or more encoded plans. Both adjustments are evaluated at fixed observed instance support. OpenApps draws in purchase, order_answer, e1 order from represented strata. Each stratum receives equal weight. Both mappings are checked against the source arm tables, and all 57 published lenient structural contrasts and intervals are checked against the archived reference.
* A4 and A5 reuse the same task and request identities. All30 omits search symmetrically. All40 retains Sestina and ReAct. Original means the five original OpenApps arms. All36 reuses M1 original Sestina, Free JSON and SkillWeaver exactly once, adding E1 and using separate extension Memory and Self-Refinement arms. Within-panel route is always Sestina's route. Wall time includes reset for original OpenApps. A4_protocol uses NumPy workflow bootstrap for every comparison. The original native publication used Python random. Tiny interval differences can result. Only identical-text executed peers supply observed refinement comparisons.
* A5 uses real attempts including retries and unknown costs. inputs/attempts.csv joins by source panel, model, arm, task and repeat. It omits HTTP bodies and provider request IDs. Times refer to observed timestamps in selected batches. The archived rates use USD per million tokens. Cost scenarios impute only missing USD, never token counts. A5_opposite_tails reverses the two arms' quantiles as an additional stress test. Thresholds hold each route's per-run spending fixed in both arms. The all-hit original panel cannot estimate a fallback threshold.

## Optional local reconstruction

The normal check needs only this archive. The following **author-side only** commands read the full TGVP checkout, historical source worktree verified by analysis/extension.py, frozen reader ZIP, historical position ledgers, 19 included batches, original OpenApps events, and their dependencies. Run from the TGVP root. A clean comparison requires the original worktree layout and complete local data. These extraction tools do not create a new collection. They never connect to a service. Batch databases are opened read-only and immutable. The formal central budget database is not an input.

```sh
work=$(mktemp -d)
k=paper_polished/sestina/analysis/kbs_rev1
.venv/bin/python -B "$k/extract_local.py" "$work/inputs"
.venv/bin/python -B "$k/extra_local.py" "$work/inputs"
diff -qr "$k/inputs" "$work/inputs"
```

inputs/sources.json identifies the frozen Phase C manifest, a digest of the read inventory, and source table checksums. The published evidence contains derived class digests and pseudonymous repeat keys. Except for the fence intervention, replay and projection are recomputed from event summaries and stored graph classes. Reconstruction of all raw candidates requires the original archive. The exact graph code and public planner are also available in Sestina-code.zip.
