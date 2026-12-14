# Evidence guide

Run [the verifier](scripts/verify.py) from the repository root. It places each frozen package in a disposable working copy. This preserves the original files even for scripts that rewrite derived CSVs. Embedded instructions referring to a private checkout, local browsers or historical runs describe provenance. The checks below use only the distributed evidence.

## Locate an analysis

| Source archive | Directory | What the public check establishes |
|---|---|---|
| Sestina-code.zip | [core](core/) | Exercises template hits and fallback, parsing, source attribution, validation, projection and entropy with fixed inputs. |
| Sestina-analysis.zip | [replay](analysis/replay/) | Regenerates derived CSVs and checks paired admission, replay judgments, layer 4 source decisions and graph features. |
| sestina_kbs_rev1_offline.zip | [kbs_rev1](analysis/kbs_rev1/) | Recomputes 35 outputs covering replay policies, fence handling, structural comparisons, coverage and cost scenarios. |
| sestina_kbs_rev2_zeroapi.zip | [kbs_rev2](analysis/kbs_rev2/) | Rebuilds 20 outputs from traces, saved plans and similarities. Covers fence removal, direct replay, Free JSON source checks, equivalent rewrites and retrieval. |
| wrong_source_offline_v1.zip | [controlled substitutions](experiments/wrong_source_offline_v1/) | Reviews 3,120 scheduled slots, including 2,402 eligible pairs. The strict subset uses 504 edits. |
| sestina_cb_v1.zip | [retrospective prediction](experiments/sestina_cb_v1/) | Checks time boundaries, folds, fitted parameters, out-of-fold results and paired contrasts. Refits the models and compares all saved results. |
| sestina_holdout_audit_v1.zip | [held-out tasks and historical audit](experiments/sestina_holdout_audit_v1/) | Checks 150 retained screens and 450 retrieval decisions from saved scores. Recomputes seven tables from the historical attempt index. |
| sestina_local_pilot_v2.zip | [local pilot](experiments/sestina_local_pilot_v2/) | Cross-checks 60 saved local generations on 30 starts against the recorded independent judgments and diagnostics. |
| validator_semantics_v1.zip | [validator semantics](experiments/validator_semantics_v1/) | Replays accessible plans, runs controls and recomputes diagnostic and retrieval summaries. See the coverage details below. |

## Read the records

- **Replay.** In [paired_validation.csv](analysis/replay/paired_validation.csv), match direct and validated branches by task and repeat. Native success uses all 1,200 scheduled pairs. The paired risk comparison uses 1,188 jointly judged pairs. Blank or unknown judgments must remain distinct from confirmed failures.
- **Representation.** The [main analysis guide](analysis/replay/README.md) describes the eligibility rules and CSV columns. Report delivery, structural variation and native success separately. Stepwise agents without complete plans have no conditional plan score.
- **Repeated use.** The archives reuse trials, drafts and starting states. Never add their sample sizes. Keep shared branches paired and follow each protocol's weighting. The original protocols retain historical table numbering and method identifiers.
- **Privacy and provenance.** Historical paths and digests identify source records. The raw historical event tree is excluded. Local pilot request and response files contain benchmark prompts and local generations. The [message fixture](fixtures/message_oracle.json) retains only synthetic task identifiers, goals, contacts and message rows for the evaluation oracle. It excludes account handles, conversation numbers and seeds. Do not feed this fixture to the planner.

## Coverage of the semantic checks

[The replay adapter](scripts/semantic_replay.py) runs the original evaluators on 8,893 rows. These comprise 8,269 equivalent rewrites, 504 strict substitutions and 120 local evaluations across two input modes. It compares each regenerated row with [paired.csv](experiments/validator_semantics_v1/results/paired.csv). The two modes reuse 60 generations.

The remaining 2,120 rows comprise 89 historical prefix cases, 2,020 table positions and 11 other wrong-source cases. Their raw source events are unavailable here. The verifier uses their saved diagnostics together with the regenerated-and-checked rows to recompute metrics, slices, transitions and stages across 11,013 rows. It also reconstructs controls and checkbox retrieval tables. Re-encoding screens requires external MiniLM weights. Rebuilding historical judgments from scratch requires the original event logs.

## Integrity

[SHA256SUMS](SHA256SUMS) covers the distributed files except itself. [SOURCE_ARCHIVES.sha256](SOURCE_ARCHIVES.sha256) records the nine original ZIP digests for provenance. Their contents are distributed unpacked, so readers do not need those ZIPs. Inner manifests are preserved byte for byte. Some engine and input manifests refer to files outside the public release. The root verifier checks the public copies without claiming equivalence to the entire original environment.

Use a fresh checkout and Python without the optimization flag. Preserve mixed line endings as specified in [.gitattributes](.gitattributes). A failed comparison should be investigated against the recorded source and environment before updating a checksum.
