# Sestina

Offline research code for *Sestina: Web agent planning with reusable workflow templates and pre-execution validation*. The Python package and recorded method ID retain the historical name `tgvp`. This release supports inspection of the planning and scoring mechanisms behind the Knowledge-Based Systems revision.

## Quick start

Extract Sestina-code.zip into an empty directory. Run from the directory containing this file with Python 3.11 or newer. The audit and tests use only the standard library. No installation, network access, browser, credentials, model weights or historical run tree is needed.

```sh
python -B -m unittest discover -s tests
python -B verify_release.py
# With the original ZIP outside the extraction directory, compare every byte too
python -B verify_release.py ../Sestina-code.zip
```

For interactive imports set `PYTHONPATH=src`. A minimal example checks which actions survive a projection and computes delivery entropy in bits.

```sh
PYTHONPATH=src python -B - <<'PY'
from collections import Counter
from tgvp.projection import project_openapps, scheduled_entropy
raw = '[{"action":"click","target":"app","label":"OpenShop","note":"extra"}]'
loose, strict = project_openapps(raw, "free_json")
assert loose and strict is None
print(scheduled_entropy(Counter([loose, loose]), 4))  # 1.5
PY
```

The example uses two matching deliveries and two distinct missing positions. The example and test fixtures are engineering checks only.

## Repository map

* **src/tgvp** contains the public task interface, template selection and binding, plan parsers, baseline adapters, validation, graph canonicalization and evaluation. `provider.Message` is a value type. The release omits network transports, billing and browser launch code. Supply fixed replies to `kbs_plans.plan` or `kbs_openapps_plans.collect`. See `tests/test_release.py` for hit, fallback, protocol and encoding examples.
* **templates** holds the frozen library and gate, plus five expanded JSON skeletons. Load the library and settings with `template_retrieval`. A callable supplies semantic scores. Tests inject exact scores. Optional live semantic embedding needs a separately supplied local Sentence Transformers environment and the matching MiniLM snapshot specified by retrieval.json. No weights are distributed.
* **configs** contains public task identifiers, sampling settings and observed decoding parameters. Route assignments are for evaluation. Pass only instructions, observations and public actions to planners.
* **docs/prompts_and_rules.md** records the message strings, placeholder layout, workflow sizes, baseline differences and field-level checks. The SkillWeaver text adapter provides prompt construction and a registered-call interpreter. The upstream runtime is outside this package.
* **tests** covers parsing, retrieval, source errors, admission decisions, structure, entropy and the opt-in fence intervention. **verify_release.py** checks file names, text patterns, archive paths, membership and byte equality. Run it on a clean extraction, before creating local caches.

The original OpenApps source checks and the extended declarations are separate in `original_validation` and `kbs_openapps_validation`. The historical MiniWoB projection parser omits the later concat operator. `projection` returns lenient and strict class keys. `entropy` requires two eligible plans. For full-schedule entropy put only effective classes into the counter and pass the scheduled repeat count separately. Stepwise agents have no complete-plan score. A low entropy never establishes task success. Only the evaluation side receives reference and terminal evidence in `delivery_assessment`.

## Companion archives

Each archive is independent. Extract each into a separate empty directory. Run the commands below from the folder containing its entry point. Keep Python assertions enabled.

| Archive | Evidence and link to this code | Offline check |
|---|---|---|
| Sestina-analysis.zip | Paired replay, admission and graph features corresponding to delivery assessment, validation and projection | `python -B verify.py` in a writable copy with NumPy 2.x |
| wrong_source_offline_v1.zip | Controlled field and record substitutions testing source attribution | `python -B -S review.py` |
| sestina_cb_v1.zip | Missingness, leave-out checks and predictive analyses using overlapping records | `python -B review.py` with its pinned dependencies |
| sestina_kbs_rev1_offline.zip | Revision analyses, per-position projection keys, fence cases, performance, token coverage and cost scenarios | `python -B run_all.py --verify` with NumPy 2.x |
| sestina_kbs_rev2_zeroapi.zip | De-identified browser traces, verification inputs, scripts and checksums for fence removal, direct replay, Free JSON source checks, equivalent rewrites and competitive retrieval (1a–2b) | `python -B run_verify.py` with NumPy 2.x in `kbs_rev2/`. Uses archived similarities by default. |

The analysis packages include data for numerical reproduction. This code ZIP supplies the offline implementation and tests. Shared runs and direct/validated branches remain paired. Never sum sample sizes across these archives. The release is licensed under MIT. External software, models, datasets and upstream prompt material remain subject to their respective terms.
