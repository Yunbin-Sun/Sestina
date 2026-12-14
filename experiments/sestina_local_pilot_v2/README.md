# Sestina 本地可行性预实验 v2

[结果](REPORT.md) · [统计与历史路径复核](REVIEW.md) · [模型采样前协议](PROTOCOL.md)

本目录只新增实验文件。第一部分读取 v1 和现有归档。第二部分在 OpenApps 临时副本重建 30 个任务并核验来源。第三部分使用本机 Ollama 的 Qwen2.5 14B Instruct Q4_K_M 生成。只有本地回环地址，无云端模型请求或计费账本。原模型回答均保留在 local/ 的 response.json 中，message.content 是唯一判定原文。评测侧内存适配与模型文本分开。没有把原生验收的参考计划当作自然稿。

## 文件和计数

- verified/BA.csv 和 BA_components.csv 是独立反演的置信区间与各层贡献。leakage.csv、overlap.csv 检查调参集重叠，sensitivity/ 只给事后对照。verified/paths.csv 逐条对应旧归档，path_summary.csv 分开统计正式位置与所有历史尝试。历史分析聚焦 Checkout、Order、Message，另列两项早期开发工作流。
- preflight/ 保存每个新起点正向、反向路线的公开输入、结果、控件数和动作数。控件数是相关角色在页面上的总数量。每个实例的两次采样使用相同公开输入。实例生成器 panel.py 只在私有工作副本改应用数据。合成卡仅供本地测试，未导出卡明文。参考答案仅用于验收与评测。订单唯一性指目标行与要求的金额，不要求只有一种合法文本格式。
- local/ 同名 request.json 和 response.json 为原始本机接口请求与回包。generate.py 只转发真实 Free JSON 入口在首次调用边界构造的消息，不回退到远程模型。启动时发现 Ollama 0.40.13 返回的是嵌套 v2 清单摘要，最初校验停止在请求前。launch.py 核对旧清单、内层摘要、模型配置和每个权重、系统、模板与许可层后使用内层摘要，不改变模型或采样规则。LAUNCH.sha256 在第一笔生成前记录这一兼容处理。
- assessment/cases.csv 列出所有目标与干扰标签。truth.json 由独立程序直接追踪原文，diagnostics.json 为验证器结果。drafts.csv、instances.csv、summary.csv 各含 full 和 task_sentence 两次**对同一稿的**判定，不得合并为 120 份。full 使用全部公开指令。task_sentence 从同一公开输入取非撤销行来构造公开来源声明。该分析只定位解析障碍，未向生成器补充信息。
- 独立程序要求存在唯一可追溯的上游动作及目标输入，区分 wrong、aligned 和 unknown。主表按原样传递要求保守分类，非空前缀导致变换时单列。additional/identity.csv 和 details.csv 在观察到前缀后增加“只看来源身份”的分析，单独统计最近应用与写入应用不一致。该检查不推断实际执行结果。仅 wrong_source 是来源报警，适配失败和无任务声明单列。miss_rate 和 false_alarm_rate 的分母分别是证实错源和证实正确，miss_checked 与 fp_checked 只统计能进入来源检查者，无分母为 NA。对未知稿报警不直接算误报。
- FROZEN.sha256 锁定生成前的配置和代码，LAUNCH.sha256 补充本机模型清单校验。验收程序已在采样前启动，锁定前做过代码格式化。独立核查与汇总脚本是在采样期间编写的回顾性分析。SHA256SUMS 是交付清单，不能替代第三方预注册。

## 只检查交付包

在本目录执行 `shasum -a 256 -c SHA256SUMS` 和 `python3 -B verify_outputs.py`。后者只需要标准库，核对原文、来源、报警位置与按实例计数。全流程复算还需要下列本地依赖。包内没有模型、OpenApps 运行时、历史原始事件或上游仓库副本。

## 离线复算

在 TGVP 仓库根目录运行，使用未禁用断言的 Python。v1 的原始 runs/、源码、E2b 文件需要保留在原位。OpenApps 使用本机已缓存的 171e002c65e078405ade1dde2e4ad93243a56309，Python 3.12，SkillWeaver 和离线 o200k_base 缓存。下例基于当次机器路径。临时环境失效时，将 BASE 指向同样布局的本机副本。OpenApps 运行时由 worker_workspace 校验摘要，缺少运行时或依赖不得以 Mock 替代。

```sh
set -eu
D=experiments/sestina_local_pilot_v2
work=$(mktemp -d)
(cd "$D" && shasum -a 256 -c SHA256SUMS && shasum -a 256 -c FROZEN.sha256 && shasum -a 256 -c LAUNCH.sha256)
shasum -a 256 -c "$D/ENGINE.sha256"
PYTHONPATH=src .venv/bin/python -B experiments/sestina_holdout_audit_v1/check_history.py
PYTHONPATH=src .venv/bin/python -B "$D/review.py" "$work/verified"
PYTHONPATH=src .venv/bin/python -B "$D/sensitivity.py" "$work/verified" "$work/sensitivity"
diff -qr "$work/verified" "$D/verified"
diff -qr "$work/sensitivity" "$D/sensitivity"

BASE=/tmp/kbsrev2.AQLiAG9F
export OPENAPPS_CHECKOUT="$BASE/archive"
P="$OPENAPPS_CHECKOUT/.venv/bin/python"
export PYTHONPATH="$PWD/src:$PWD:$BASE/skill:$PWD/paper_polished/新工作流筛选:$OPENAPPS_CHECKOUT/src:$BASE/deps/.venv/lib/python3.12/site-packages"
export TIKTOKEN_CACHE_DIR="$OPENAPPS_CHECKOUT/.venv/lib/python3.12/site-packages/litellm/litellm_core_utils/tokenizers"
export PATH="$OPENAPPS_CHECKOUT/.venv/bin:$PATH" HF_HUB_OFFLINE=1 LITELLM_LOCAL_MODEL_COST_MAP=True PYTHONDONTWRITEBYTECODE=1 NO_PROXY=127.0.0.1,localhost
"$P" -B "$D/test_pilot.py"
.venv/bin/python -B "$D/verify_outputs.py"
"$P" -B "$D/evaluate.py" "$D/preflight" "$D/local" "$work/assessment"
PYTHONPATH=src .venv/bin/python -B "$D/diagnose.py" "$D/local" "$work/assessment" "$work/additional"
diff -qr "$work/assessment" "$D/assessment"
diff -qr "$work/additional" "$D/additional"
```

## 重新构建本地环境与采样

复算原始结论不需要重新生成。下面在新目录做一次新实验。可用 panel.py 的任务 ID 代替 all 切分互不重叠的独立进程。每个进程使用独立的临时应用副本与 Chromium。模型调用仅限预装本机版本，启动器创建并关闭自己的 127.0.0.1:21746 服务。批处理排程和硬件可能影响输出，种子不能保证不同运行逐字节相同。请求已写入但无响应的位置不会自动重发。

```sh
"$P" -B "$D/panel.py" "$work/panel" all
diff -qr "$work/panel" "$D/preflight"
.venv/bin/python -B "$D/launch.py" "$work/panel" "$work/new_local"
"$P" -B "$D/evaluate.py" "$work/panel" "$work/new_local" "$work/new_assessment"
PYTHONPATH=src .venv/bin/python -B "$D/diagnose.py" "$work/new_local" "$work/new_assessment" "$work/new_additional"
```
