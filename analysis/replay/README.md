# Sestina supplementary analyses

Extract the archive to a writable directory. With Python 3.11 or later and NumPy 2.x installed, run the following command from that directory. The calculations run offline and require no credentials.

```sh
python -B verify.py
```

The script invokes `metrics.py`, regenerates four CSV files and checks the paired replay, the Layer 4 source-row comparison and the plan representations. A successful run ends with “Replay, admission and representation checks passed.” Assertions must be enabled. The archive contains derived records. Reconstructing graphs and validation logs from raw responses and rerunning browser trials are outside its scope.

## Replay and source-row decisions

- `paired_validation.csv` contains 1,200 scheduled pairs. Match on task and repeat. The prefixes `direct` and `full` identify direct execution and Sestina with validation and at most one revision. Blank judgments are unavailable. A risk of 1 indicates an established delivery error. Risk 0 includes confirmed withholding. Confirmed native success requires an explicit 1 and uses all scheduled runs.
- Table 10 uses all 1,200 pairs for delivery status. The risk contrast uses 1,188 pairs with judgments on both sides. The pooled change weights each judged pair equally. The inferential analysis averages differences within task instance and then across instances. The verification uses 10,000 paired instance bootstrap samples with seed 7102. The exact two-sided signed-rank calculation uses the fact that all eight nonzero differences favor validation.
- `extended_validation.csv` contains the extension validation records. It has no direct-execution comparator. Error codes are separated by vertical bars. The suffixes 1 and 2 denote first drafts and revisions.
- `L4_decisions.csv` contains one row per archived table draft, keyed by panel, model, task, repeat and version. Table 11 compares the observed decision with the decision after suppressing only the wrong_source diagnostic. Flags count affected references. Changed counts affected drafts. Revisions are held fixed, so the two stages cannot be added to estimate a run-level effect.
- `L4_cases.csv` is regenerated from the error lists and collects runs flagged at either stage. A first draft marked v1_only_source had no other error code.

## Controlled source errors

Table 12 and Appendix E use the separate `wrong_source_offline_v1.zip` archive. Extract it and run `python -B -S review.py` from the directory containing that script. The read-only check verifies the recorded edits and decisions, exclusions, mixed-error controls and three weighting schemes. Rebuilding variants from scratch requires the original run logs. The 504 strict cases are included in the 1,567 reference changes. The 835 changes to source records form a disjoint set.

## Plan representations

- `plan_features.csv` records the scheduled runs for Sestina (tgvp) and Free JSON (free_json). Appendix A maps the model codes. The graph field contains the first 24 hexadecimal characters of a SHA-256 digest of the structural class. A blank graph indicates no encodable delivery. The roles field lists action and role pairs in declaration order. Wires and control edges use zero-based step indices.
- The initial panels are main, replication and original. The extension comparisons use all30 and all36. The script excludes search_only for cross-method comparisons and reuses original for the first 24 starts of the Luna no-effort OpenApps extension. The panels overlap.
- Each instance must have at least two eligible plans per method. The encodable mode uses the lenient projection. Effective also excludes interpretation failures. Successful further requires confirmed success. MiniWoB++ averages instances equally. OpenApps averages within workflows and then over represented workflows.
- `PSE_items.csv` reports entropy in bits by method, configuration and instance. The seq, bag and graph columns give ASE, AME and conditional PSE. The roles and rolebag columns preserve role labels. The split and merge columns count pairs of plans within an instance.
- `PSE_summary.csv` reports means for Table D.17 and counts for Table D.18. Each eligible combination contributes at most once per count. Use split_roles and split_rolebag for shared action and role representations with different graphs, and merge_seq for different action-name sequences with the same graph.
- `PSE_examples.csv` lists encodable pairs whose action and role multisets match but whose graphs differ.
- `contrasts.csv` provides the reference contrasts for Sestina (left) and Free JSON (right). The script checks all 38 conditional PSE means and their paired sample sizes. `outcomes.csv` gives additional archived outcome summaries. These two reference files are supplied as inputs and are not regenerated.

## Post hoc analyses in Appendices C and F

The companion file **sestina_cb_v1.zip** contains the protocol, supporting data and code. The frozen protocol and audit report in that file are in Chinese. The manuscript and the guide below give the analysis details in English. The protocol was fixed after reviewing the archived data and before fitting prediction models or estimating the additional intervals. These analyses reuse earlier records. Do not add their sample sizes to the original totals.

Extract the file and enter the sestina_cb_v1 directory. Use Python 3.11 with the versions in requirements.txt. The following commands verify the package, check the recorded results and reproduce the numerical outputs in a new directory. No network or browser is needed.

    shasum -a 256 -c SHA256SUMS
    python -B review.py
    python -B run.py --out reproduced

- Tables C.14 and C.15 use inputs/pairs.csv and results/replay.csv. The direction is validated minus direct in percentage points. The diff_pp field gives the instance-weighted difference and pooled_pp the pooled difference. The observed, lower and upper scenarios implement the definitions in Appendix C. The 534 rows retain every omission for both populations, endpoints and all scenarios. See results/max_influence.csv for maximum changes. Table C.16 describes a separate extension cohort.
- Table F.19 draws denominators from results/brier.csv. G denotes model-generated plans and T includes template hits. Sets 1–3 use estimable histories. Sets 4–6 add the missingness indicator and training-fold imputation. Within each block, the order is scheduled outcomes, known outcomes, then scheduled outcomes excluding table lookup. The main set G1 is generated_complete_scheduled.
- Table F.20 uses results/brier.csv. B, P, A and D correspond to base, pse, ase and both. Tables F.21–F.22 use results/contrasts.csv. Positive differences favor the candidate. These three tables multiply the scores, paired differences and conditional limits by 1,000. The main text reports unscaled scores.
- inputs/runs.csv contains only MiniWoB++ records. Link cell and repeat in results/split.csv and results/predictions.csv. The probabilities refer to lack of confirmed success, including nondelivery. Rank records start order. Only completed history rows inform predictors. The split excludes overlapping runs. The remaining files in results document eligibility, training and scoring. The bootstrap conditions on the saved out-of-fold predictions. The 12 analyses overlap.
