# 验证器语义消融 v1 的复现说明

[结果与证据边界](REPORT.md) · [设计](PROTOCOL.md) · [逐例评分](results/checkbox_trace.csv) · [配对证据](results/paired.csv)

此目录独立保存实验代码和派生结果。复算需要原 TGVP 仓库，压缩包不分发运行日志、模型、本地服务凭据或旧包副本。解包时保留 `experiments/validator_semantics_v1/` 层级。以下在仓库根目录运行，实测 Python 3.11.16 及仓库现有 .venv。必须开启断言并禁用字节码写入。沿用[留出实验环境](../sestina_holdout_audit_v1/README.md)，默认路径需要 NumPy、SciPy 和已安装的 MiniWoB 任务文件。无浏览器、模型生成或联网步骤。offline.py 在实验入口拒绝 Python 网络连接和 DNS 请求。

```sh
D=experiments/validator_semantics_v1
# 默认核对冻结特征并复算排序、全部案例、三臂决定和指标
.venv/bin/python -B "$D/verify.py"

# 全量重算特征，使用已有本地快照
MODEL="$HOME/.cache/huggingface/hub/models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2/snapshots/e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
.venv/bin/python -B "$D/verify.py" --model-dir "$MODEL"

# 只校验本次交付内容
(cd "$D" && shasum -a 256 -c SHA256SUMS)
```

默认在临时目录复算，逐字节比较 8 份 CSV。需要保留复算件时给 verify.py 加 `--out` 和一个尚不存在的目录。出现缺档、哈希差异、冻结 V0 对账不符或浮点差异时停止并报告，不替换原件。验证脚本会核对本次与输入清单，再运行 test_controls.py 和 study.py。留出评分在子进程加载原仓库检索实现，配对实验进程只使用冻结 runtime。全量模式再校验旧包的 features、predictions 和 metrics。默认复算不重新计算语义向量。

## 输入和独立判定

[INPUTS.sha256](INPUTS.sha256) 锚定四包清单与消息起点配置。[DESIGN.sha256](DESIGN.sha256) 记录配对计算前的协议、独立构造测试前的 arms.py 摘要，均为本地记录，没有外部时间戳。SHA256SUMS 为交付清单。包内路径按本目录解释，INPUTS 与 DESIGN 的路径按仓库根解释。

- [留出与历史审计](../sestina_holdout_audit_v1/) 提供样本、意图规则、历史尝试索引、独立 oracle 与只读日志解析器。cases.py 用 attempts.csv 的 source 取原始日志，核对事件摘要、首稿 SHA、首屏和规范指纹。读表全取 tgvp，有稿时按原始 JSON 解析消费者、生产者、槽、标签和公开行。其他方法只重验已列为错源的个案，不能估计这些方法的总体误报率。对独立已判身份一致但无法解析为 DSL 的稿保留提前拦截。
- [严格错源包](../wrong_source_offline_v1/) 提供 S 的样本、单叶补丁、静态依赖闭包和原判。重建前后及删除消费引用后的闭包必须相同。双方读取均须是消费前置。按独立 oracle 验证改错的位置。以同一位置和相同变体摘要配对。
- [KBS rev2](../../paper_polished/sestina/analysis/kbs_rev2/) 提供 V0、原计划、首屏、E2a 与 E1c。B 逐一重建并核对变体 SHA 及依赖排序、读取页、消费映射和副作用序列。B1 重命名、B2 交换无依赖声明、B3 变更 JSON 拼写、B4 插入无消费读取。B2 不合格的 1339 个位置不充作通过。历史前缀取 E1c 的订单位置，回查 runs/openapps_transfer_formal_main_20261202/events 和 runs/kbs_b4_m5_or2_qwen72b_openapps_all36/slots，核实首稿与交付内容摘要一致。独立追溯目标订单、订单页、实付行和写入，另验非空前缀。
- [本地预实验](../sestina_local_pilot_v2/) 提供已存请求与原文。仅抽取纯实例定义，调用 independent.py 对原始 Free JSON 追踪 app、账户、揭卡、订单或会话、句柄和写入。只因非空前缀偏离精确复制且所有输入均追溯正确时，来源身份记一致。未从值、报警或原生奖励推断来源。

## 实现和字段

[arms.py](arms.py) 以 sys.settrace 只读观察冻结 V0 的模块入口、目标位置及读取边。V1/V2 共用独立的来源分析器，按不同策略生成诊断和决定。读表的非来源门禁在内存私有副本中只跳过原错源循环。OpenApps 重用端口门禁，单独重建目标选择和缺字段约束。逐稿断言非来源问题与 V0 完全相同，不以 V0 报警决定 V1/V2。仅对相同原文、首屏、验证路径、意图模式复用计算。

- [paired.csv](results/paired.csv) 用 group 和 uid 唯一定位。11013 行含 60 行同稿敏感性、2 行无稿。table 包含自然正例，统计的 natural_wrong、formal_wrong 和 formal_table 均为子集。B 汇总 B1–B4。不得对这些面板求和。v0_reconciled 表示存在历史判定或适配异常可核对，前缀旁路无旧决定。gold 与 wrong 是独立判定的输入和错接索引。sinks 是访问的目标，refs0 与 refs12 是走到至少一条引用的目标索引。bindings 是新来源分析器的逐目标证据。common 是共享的非来源诊断。codes0–2 按诊断列出从 0 起的步骤位置。v0–2 单列决定，NA 表示无决定。
- [metrics.csv](results/metrics.csv) 和 [slices.csv](results/slices.csv) 按面板、版本及工作流、批次、方法、模型或路径分报。coverage、checked_rate、ref_rate 分别以有稿为分母，记录进入模块、至少访问一个目标、至少沿一条引用检查。fpr_checked 与 tpr_checked 为主要条件比例。fpr_all 与 tpr_all 表示全体已知相应真值中实际发生的系统报警与检出比例，不能把系统未报警解释为验证通过。unknown_rate 为真值未知稿占有稿，unknown_checked_rate 为受检中的未知占比。空分母 NA。诊断列按稿计，带 fields 的列按输入计。
- [stages.csv](results/stages.csv) 按真值拆分无稿、适配失败、提前停止、无意图、缺目标和受检。[transitions.csv](results/transitions.csv) 列出 V0/V1、V0/V2、V1/V2 决策与诊断变化。[controls.csv](results/controls.csv) 为另行构造的 16 个单测，不进入实验分母。
- [checkbox_trace.csv](results/checkbox_trace.csv) 每个首屏每条规则一行，ranked 为按总分降序和 ID 升序排列的精确分数列表。[retrieval.csv](results/retrieval.csv) 对照复选框贡献和全体指标分母。
