# 受控错源实验审查包

先读 [实验报告](REPORT.md) 和 [预先写定的协议](PROTOCOL.md)。报告只适用于这里定义的四类受控错源。

## 两级复核

仅核对审查包可直接在解压后的本目录执行以下命令。使用 Python 3.11 标准库，无第三方依赖。

```sh
python3 -B -S review.py
```

脚本核对 SHA-256、样本分组与排除、每个改动的种子哈希、错误定位、两臂判定和 48 行指标。它是针对提交结果的回归检查，不能替代原始页面和计划的重建。

从原始归档重做核验，需在原 TGVP 仓库根目录执行以下命令。该路径使用 CPython 3.11.16 验证。保持断言启用，无需凭据或浏览器。

```sh
.venv/bin/python -B -S experiments/wrong_source_offline_v1/run.py --verify
```

完整复算从本地 runs、configs、src/tgvp 和 paper_polished/新工作流筛选读取，重建候选、变体、独立核验、配对判定、汇总以及报告，逐文件比对字节。优先核对既有 Phase C 工作树中的 provenance.json。若工作树缺失，使用包内 inputs.json 已锁定的同一批次和文件指纹。原始归档不随审查包分发。初次生成使用 --build，只覆盖本实验目录内的生成物。--verify 不写文件。脚本在加载生产模块前使用 Python 审计钩子拦截网络、外部进程、SQLite 及越界写入。

## 文件与字段

- archive_input.py 读取冻结位置、首稿、原决定和动作证据。inputs.json 保存批次及 8,790 个输入文件指纹，包括实际载入的生产模块。初始面板使用 A 臂，扩展批次按 result 指定尝试读取。目录形式的 source 指向按序排列的事件集合，JSONL 形式指向唯一尝试。
- inject.py 按固定规则选择并生成单字段变体。oracle.py 单独核实语义、数据类型和顺序。validators.py 加载三条验证路径并构造内存消融副本。ablation.json 记录函数哈希、报告语句和行号。summarize.py 生成统计及报告。
- samples.csv 与 excluded.csv 逐位置互斥，以 id 联结。stratum 取 S、R-S 或 L，in_R 包含 S。declared_first 对应该次抽到的两个读取步骤，any_declared_first 表示备选集中存在声明顺序也满足要求的组合。eligible 是抽取前可选改动数，strict_options 为其中严格合格数。
- patches.jsonl 给出原计划规范指纹、从根开始的键或零基下标数组 path、旧值和新值，以及变体规范指纹。依据 samples.csv 的 source 提取原始首稿，核对 raw_sha256 后解析 JSON，在指定路径将 old 替换为 new 即可复原。无须保留第二份完整的原计划与页面数据。
- results.csv 包含单个样本的来源、目标、诊断预期路径、独立核验和四次决定。original 与 variant 分别代表原稿和变体，full 与 off 为完整和仅抑制 wrong_source 两臂。诊断以 JSON 保留全部证据。evidence_sha256 对来源标签、替代标签、两项值或句柄及原日志序号组成的列表取哈希。mixed_controls.csv 的 11 条对照属于已排除首稿，不进入主分母。
- summary.csv 的 weight 分别为 id、plan_sha256 和 task，率取 0 至 1。block_10、block_11、block_01、block_00 依次编码完整臂与抑制臂是否拦截，只在运行描述行列计数。units.csv 给出逐计划及逐任务的平均值，各分组有重叠。exceptions.tsv 仅包含实验异常，空表只有标题。
- SHA256SUMS 覆盖报告、协议、脚本和数据文件，不包含自身。

## 实现复核记录

开发时发现主队列统计索引比事件多一个指向验证日志的 evidence 路径。读取脚本比对时只剔除该顶层索引路径，仍完整核对各条诊断内部的 evidence。独立审查脚本首次预估汇总 45 行，遗漏只有读表一族的 R-S 仍同时保留家族和合计。现按 16 个分组与家族组合乘三种权重，逐一核对 48 个键。复核分母时还纠正了审查脚本重建 R 时漏并 R-S 的判断，现与汇总脚本分别重建 R = S ∪ (R-S)。以上均为读取或审查脚本修正，不涉及排除变体、改变注入规则或修改归档。
