# Sestina

**Web agent planning with reusable workflow templates and pre-execution validation**

Yunbin Sun, Siqi Li and Xinzhe Hou

College of Information, Yunnan University of Chinese Medicine, Kunming 650500, China

Corresponding author: Siqi Li

[GitHub release v1.0.1](https://github.com/Yunbin-Sun/Sestina/releases/tag/v1.0.1) · [Zenodo, all versions, DOI 10.5281/zenodo.25176804](https://doi.org/10.5281/zenodo.25176804)

Sestina binds public task inputs to workflow templates, falls back to model planning when needed, and checks where each action gets its values before execution. This repository contains the offline implementation and evidence for the MiniWoB++ and OpenApps study. The Python package and archived method identifier retain the name `tgvp`.

[Planning code](core/src/tgvp/) · [Prompts and validation](core/docs/prompts_and_rules.md) · [Evidence guide](EVIDENCE.md) · [Offline verifier](scripts/verify.py)

## Run the checks

From the repository root, use Python 3.11 with assertions enabled. The quick check uses only the standard library. It verifies file hashes and runs 55 planning and evaluation tests.

```sh
python3.11 -B scripts/verify.py --quick
```

For the full public verification, install the pinned scientific packages in a virtual environment. Package installation may require internet access. Verification runs offline and needs no browser, account, API key, model service or model weights.

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B scripts/verify.py
```

The last line on success is `PASS: all public offline checks`. The verifier copies materials into a temporary directory and compares regenerated files with the archived versions. Allow at least 500 MB of temporary disk space. The reference environment uses CPython 3.11.16 on macOS. Different numerical libraries can produce last-digit differences in fitted models. If a comparison fails, inspect the reported output and dependency versions before changing any recorded values.

## Reproduce the validator study

To run just this study after installing the dependencies, use

```sh
.venv/bin/python -B scripts/verify.py --semantics
```

The study regenerates all **11,013 evaluation rows** from distributed inputs, including 2,120 [historical event extracts](fixtures/historical_events.jsonl). Two positions produced no first draft and remain in the denominator. Multiple evaluations can reuse one generation.

The verifier removes the eight target CSVs from the temporary working copy before running the frozen study. It then checks the regenerated paired records, metrics, slices, transitions, stages, controls and two retrieval tables against the archived files byte for byte. Neither the original event directories nor a model download is needed. See [coverage and provenance](EVIDENCE.md#coverage-of-the-semantic-checks).

## Try a structural score

Two identical delivered plans and two missing deliveries occupy four scheduled positions. Each missing delivery gets its own class. The resulting entropy is 1.5 bits.

```sh
PYTHONPATH=core/src python3.11 -B - <<'PY'
from collections import Counter
from tgvp.projection import project_openapps, scheduled_entropy

reply = '[{"action":"click","target":"app","label":"OpenShop","note":"extra"}]'
loose, strict = project_openapps(reply, "free_json")
assert loose and strict is None
print(scheduled_entropy(Counter([loose, loose]), 4))
PY
```

This example illustrates the scoring rule. For experimental results see the [replay records](analysis/replay/) and [structural comparisons](analysis/kbs_rev1/). Conditional Plan Structure Entropy uses eligible plans only. A repeated structure can still use the wrong source or fail the task.

## What can be reproduced

- [Core](core/) contains the planner, adapters, templates, validation layers and graph scoring. Use fixed replies for fallback planning. Keep reference answers and terminal judgments on the evaluation side.
- [Analysis](analysis/) contains paired replay records, structural evidence, sensitivity analyses and saved browser traces.
- [Experiments](experiments/) contains the controlled substitutions, prediction study, held-out tasks, local model pilot and semantic checks. Some frozen reports and protocols are in Chinese. The [English evidence guide](EVIDENCE.md) maps every package to its inputs, checks and limitations.

The verifier reproduces analyses from released records. It does not collect new trials. Full service logs, billing records, live applications and external weights are excluded. Some historical scripts describe the original collection environment and require those resources. Use the root verifier for the supported offline workflow.

## Author contributions

- **Yunbin Sun** developed the concept, designed and implemented Sestina, conducted the experiments, analyzed the results, prepared the figures and wrote the original draft.
- **Siqi Li** developed the mathematical model and designed Plan Structure Entropy (PSE), supervised the research and reviewed and edited the manuscript.
- **Xinzhe Hou** verified the experimental results.

## Citation

Yunbin Sun, Siqi Li and Xinzhe Hou. *Sestina: Web agent planning with reusable workflow templates and pre-execution validation*. Version 1.0.1, Zenodo, 2026. All versions are listed under [https://doi.org/10.5281/zenodo.25176804](https://doi.org/10.5281/zenodo.25176804). [CITATION.cff](CITATION.cff) provides machine-readable software citation metadata.

## Licensing and reuse

- [LICENSE](LICENSE) covers original Sestina software, including the offline verification scripts, and its accompanying software documentation under MIT.
- [DATA_LICENSE.md](DATA_LICENSE.md) describes the separate terms for research records, experimental fixtures and model outputs. There is no single license for all data in this repository.
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) records the upstream credits and terms for OpenApps, SkillWeaver and MiniWoB++. Covered OpenApps material carries a noncommercial restriction under CC BY-NC 4.0.
