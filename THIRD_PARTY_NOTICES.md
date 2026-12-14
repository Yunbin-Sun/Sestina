# Third-party notices

This file accompanies the [Sestina software license](LICENSE) and [research data terms](DATA_LICENSE.md). Retain the applicable notices when redistributing the corresponding materials.

## OpenApps

[OpenApps](https://github.com/facebookresearch/OpenApps/tree/171e002c65e078405ade1dde2e4ad93243a56309) · [Upstream license](https://github.com/facebookresearch/OpenApps/blob/171e002c65e078405ade1dde2e4ad93243a56309/LICENSE) · [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)

Copyright © Meta Platforms, Inc.

Karen Ullrich, Jingtong Su, Claudia Shi, Arjun Subramonian, Amir Bar, Ivan Evtimov, Nikolaos Tsilivis, Randall Balestriero, Julia Kempe and Mark Ibrahim. [OpenApps: Simulating Environment Variations to Measure UI-Agent Reliability](https://arxiv.org/abs/2511.20766).

The study uses selected task instructions, public control descriptions and observations from OpenApps. Sestina adapts scenarios, projects screens into structured records, removes operational metadata and adds evaluation labels. Examples include the [message fixture](fixtures/message_oracle.json), [historical extracts](fixtures/historical_events.jsonl) and [local pilot](experiments/sestina_local_pilot_v2/). The upstream noncommercial license applies to covered OpenApps content. The full application and product catalog are excluded. See the [upstream acknowledgments](https://github.com/facebookresearch/OpenApps/blob/171e002c65e078405ade1dde2e4ad93243a56309/README.md) for component credits.

## SkillWeaver

[SkillWeaver](https://github.com/OSU-NLP-Group/SkillWeaver/tree/f2a63d65d0f6ff46ac30e817cede8797f8f25b97) · [Upstream license](https://github.com/OSU-NLP-Group/SkillWeaver/blob/f2a63d65d0f6ff46ac30e817cede8797f8f25b97/LICENSE) · [Paper](https://arxiv.org/abs/2504.07079)

The [adapter](core/src/tgvp/skill_adapter.py) and [prompt documentation](core/docs/prompts_and_rules.md) incorporate upstream prompt text. Sestina restricts interpretation to registered calls and supplies benchmark-specific actions.

```text
MIT License

Copyright (c) 2025 OSU Natural Language Processing

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

```

## MiniWoB++

[MiniWoB++](https://github.com/Farama-Foundation/miniwob-plusplus) · [Python distribution 1.1.0](https://pypi.org/project/miniwob/1.1.0/)

The study records task instructions and screen observations, including [held-out samples](experiments/sestina_holdout_audit_v1/sample/). The release includes structured representations of task screens and derived scores. The following notice comes from the installed MiniWoB++ 1.1.0 distribution.

```text
The MIT License

Copyright 2016 OpenAI (as part of https://github.com/openai/universe)
Copyright 2018 The Board of Trustees of The Leland Stanford Junior University
Copyright 2022 Farama Foundation

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.

```
