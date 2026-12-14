# Sestina 离线实验复现

先看 [结果与证据缺口](REPORT.md)、[冻结协议](PROTOCOL.md)、[小样本与完整区间](scores/metrics.csv)、[自然错源汇总](natural/summary.csv)。本目录含新首屏、评分特征和不含原始回包的派生审计记录。原始历史日志、MiniLM、浏览器和仓库实现不随包分发。审计脚本仅在本机读取历史数据，不加载验证器，不调用模型。未上传任何数据。

## 环境与运行

在原 TGVP 仓库根目录使用 Python 3.11.16，禁用字节码写入，保持断言开启。运行环境为 MiniWoB++ 1.1.0、Selenium 4.53.0、Chrome 158.0.8127.108、ChromeDriver 158.0.8127.107、torch 2.15.0、NumPy 2.4.6、SciPy 1.17.1、sentence-transformers 5.1.2、transformers 4.57.6、tokenizers 0.22.2、safetensors 0.8.0。依赖已在本机安装。MiniLM 权重由仓库代码校验。

下列命令使用全新临时目录。若只复算评分，可跳过浏览器步骤，将 score.py 的首参数改为 "$D/sample"。如需复建历史表，可将 history.py 和相邻文件复制到新目录，在副本删除派生 history.json 后运行副本 history.py 并与本目录比对。冻结时间是本机 UTC 标记，未在第三方登记。

```sh
set -eu
D=experiments/sestina_holdout_audit_v1
P=.venv/bin/python
export PYTHONPATH=src
export SE_OFFLINE=true SE_AVOID_STATS=true HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export MINIWOB_CHROME_BINARY='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
export MINIWOB_CHROMEDRIVER="$HOME/.cache/selenium/chromedriver/mac-arm64/158.0.8127.107/chromedriver"
MODEL="$HOME/.cache/huggingface/hub/models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2/snapshots/e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
work=$(mktemp -d)
(cd "$D" && shasum -a 256 -c SHA256SUMS && shasum -a 256 -c FROZEN.sha256)
shasum -a 256 -c "$D/ENGINE.sha256"
"$P" -B "$D/check_history.py"
"$P" -B "$D/sample.py" "$work/sample"
"$P" -B "$D/score.py" "$work/sample" "$work/scores" "$MODEL"
diff -qr "$D/sample" "$work/sample"
diff -qr "$D/scores" "$work/scores"
"$P" -B "$D/audit.py" "$work/natural"
"$P" -B "$D/summarize.py" "$work/natural"
diff -qr "$D/natural" "$work/natural"
"$P" -B "$D/test_evidence.py"
```

sample.py 和 score.py 先核对哈希，输出目录必须尚不存在。历史复核依赖 runs/ 原始事件、configs/kbs-openapps-e1-12.json、paper_polished/sestina/analysis/kbs_rev2/E2b_screens.json。audit.py 从实际目录清点，后续新增采集会改变结果。缺档或差异须先按清单定位，不能把缺失项按零计数。工作流来源判据在取样前写入协议，历史审计的解析器在回顾性核查中完善了数组、plan 包装和常量拼接支持。冻结评分规则未修改。

## 文件与口径

- [FROZEN.sha256](FROZEN.sha256) 锁定协议、历史表、库、留出采样和评分代码，[ENGINE.sha256](ENGINE.sha256) 锁定关键仓库实现与原生任务文件。[SAMPLE.sha256](sample/SAMPLE.sha256) 在评分前生成。SHA256SUMS 为交付后校验清单，不代表预注册。
- [筛选流水](sample/screening.jsonl)和[公开首屏](sample/pages.json)可按任务、种子复核。候选的 [S/C/R 分数](scores/features.csv)为精确分数字符串。意图无候选的 soft 在[逐例预测](scores/predictions.csv)中保留空入选 ID。metrics.csv 的 BA 分子和分母均以斜线分开列出覆盖、回退两个分量，NA 表示无对应样本。
- [目录清单](natural/inventory.csv)的 events 行按 started 事件计，slots 行按物理槽位计，real 列为真实尝试数。原始事件目录以 001-started.json 及真实标记识别，KBS 取真实非 smoke 清单下的 attempt 日志。[副本清单](natural/copies.csv)按实际使用的事件摘要去重。[输入摘要](natural/inputs.json)记录清单、结果及核查材料。其余原始日志的摘要见 [attempts.csv](natural/attempts.csv) 的 source_hash，JSONL 为整文件摘要，分文件事件为读取文件名及其摘要序列的摘要。未复制原始提示、回包、服务凭据或账本。
- [全部尝试](natural/attempts.csv)按 source 连接 [逐输入证据](natural/edges.csv)和[错源或报警案例](natural/findings.csv)。索引从 0 起。OpenApps 标签用哈希，读表列出已知字段。truth 为独立判断，aligned 只表示要求的来源可追溯且一致，partial 指部分来源证据成立，wrong 指至少一处可证的错源。decision 为空表示无首轮判定。gate 标记外层门禁未产生正式初稿事件但留有文本，delivered 表示该尝试最终有交付，可包含修订。mixed 指 wrong_source 以外还报了其他错误，multiple_errors 包括多条同类错误。没有显式传值的工作流记为 outside，逐步方法无整案稿记为 no_draft。用 [coverage.csv](natural/coverage.csv) 核查其他工作流和方法。
- [分模型](natural/models.csv)、[分起点](natural/instances.csv)、[分规范化初稿](natural/drafts.csv)、[分批次及温度](natural/panels.csv)使用相同 scope。historical 包含四项传值任务的全部 Sestina 尝试，formal 只保留正式有效批次，matched_3120 将主实验限制到 0.7，all_arms 包含四项任务的所有方法，other_arms 排除 Sestina。各层不可相加。legacy 指早期 Luna 配置，模板直出的 model 只是所属批次。模型字段为归档请求配置，未重新鉴定供应商模型。卡片只核标签与账户，订单只核订单视图和标签，消息核会话和时间。独立性来自不以诊断判真值的程序核查，未进行第二位人工盲评。
