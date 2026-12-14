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
| validator_semantics_v1.zip | [validator semantics](experiments/validator_semantics_v1/) | Rebuilds all 11,013 rows, runs controls and recomputes diagnostic and retrieval summaries. See the coverage details below. |

## Read the records

- **Replay.** In [paired_validation.csv](analysis/replay/paired_validation.csv), match direct and validated branches by task and repeat. Native success uses all 1,200 scheduled pairs. The paired risk comparison uses 1,188 jointly judged pairs. Blank or unknown judgments must remain distinct from confirmed failures.
- **Representation.** The [main analysis guide](analysis/replay/README.md) describes the eligibility rules and CSV columns. Report delivery, structural variation and native success separately. Stepwise agents without complete plans have no conditional plan score.
- **Repeated use.** The archives reuse trials, drafts and starting states. Never add their sample sizes. Keep shared branches paired and follow each protocol's weighting. The original protocols retain historical table numbering and method identifiers.
- **Privacy and provenance.** Historical paths and digests identify source records. The raw historical event tree is excluded. Local pilot request and response files contain benchmark prompts and local generations. The [message fixture](fixtures/message_oracle.json) retains only synthetic task identifiers, goals, contacts and message rows for the evaluation oracle. It excludes account handles, conversation numbers and seeds. Do not feed this fixture to the planner.

## Coverage of the semantic checks

Run `python -B scripts/verify.py --semantics` with the pinned dependencies. The [adapter](scripts/semantic_replay.py) supplies the frozen study with historical inputs in memory. The output directory of the original semantic study is absent in the temporary copy during execution. The parent process compares all eight regenerated CSVs, including [paired.csv](experiments/validator_semantics_v1/results/paired.csv), against the reference files after the child process exits.

| Evaluation group | Rows | Inputs |
|---|---:|---|
| Equivalent rewrites B1–B4 | 8,269 | Original plans and controlled transformations |
| Strict substitutions S | 504 | Single-field source edits |
| Local and sentence modes | 120 | Two evaluations per local generation |
| Historical prefix cases | 89 | Order task goals, initial controls and first drafts |
| Sestina table positions | 2,020 | 2,018 first drafts and two recorded absences |
| Other methods' selected wrong-source cases | 11 | Table drafts selected by the historical audit |
| **Total** | **11,013** | **Evaluation rows, with repeated underlying plans** |

### Historical event extracts

[historical_events.jsonl](fixtures/historical_events.jsonl) has one object per historical position. At export, the event reader checked every source digest and every available first-draft digest against [attempts.csv](experiments/sestina_holdout_audit_v1/natural/attempts.csv). The public check recomputes each draft digest, matches the source digest to the index and consumes each record once. The complete event streams are excluded, so the stream hashes remain provenance identifiers and cannot be recalculated from the extracts.

- `source` is the relative benchmark record identifier. `source_hash` refers to the original event input. `raw` preserves the first draft exactly, including malformed plans. The two empty values represent positions without a draft.
- Prefix records include the public goal, the first screen's controls and, where multiple attempts were possible, the selected attempt number. Table drafts reference shared [first screens](analysis/kbs_rev2/E2b_screens.json) by digest. The historical validation decision and issues serve as consistency checks on the original validator. The study reruns all three validator versions and derives diagnostic tables from the new evaluations.
- The subset and historical labels come from the frozen audit. The independent source checks must agree with the archived judgments. The 11 selected cases cannot establish other methods' population error rates.
- The export excludes request envelopes, billing and retry metadata, machine paths, process identifiers, later drafts and unrelated execution events. A new browser trial, full source inventory audit or MiniLM re-encoding remains outside this check. Retrieval uses saved features.

## Integrity

[SHA256SUMS](SHA256SUMS) covers the distributed files except itself. [SOURCE_ARCHIVES.sha256](SOURCE_ARCHIVES.sha256) records the nine original ZIP digests for provenance. Their contents are distributed unpacked, so readers do not need those ZIPs. Inner manifests are preserved byte for byte. Some engine and input manifests refer to files outside the public release. The root verifier checks the public copies without claiming equivalence to the entire original environment.

Use a fresh checkout and Python without the optimization flag. Preserve mixed line endings as specified in [.gitattributes](.gitattributes). A failed comparison should be investigated against the recorded source and environment before updating a checksum.
