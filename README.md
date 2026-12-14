# Sestina

**Web agent planning with reusable workflow templates and pre-execution validation**

Yunbin Sun and Siqi Li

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

The verifier reproduces analyses from released records. It does not collect new trials. Original service logs, billing records, live applications and external weights are excluded. Some historical scripts describe the original collection environment and require those resources. Use the root verifier for the supported offline workflow.

## Attribution and reuse

The [MIT license](core/LICENSE) applies to the core software and accompanying documentation. The experimental records, benchmark content, model outputs and third-party materials are separate from that grant. Respect applicable upstream terms. No blanket license is granted here for the data.

For attribution, cite Yunbin Sun and Siqi Li, *Sestina: Web agent planning with reusable workflow templates and pre-execution validation*, and identify the exact revision or archive used.
