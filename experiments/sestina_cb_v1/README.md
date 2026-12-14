# Sestina 主 C 与副 B 审查包 v1

先读 [报告](REPORT.md) 与 [协议](PROTOCOL.md)。2026-12-13 18:42:45（上海）本地锁定协议和来源清单，见 FROZEN_UTC、FROZEN.sha256 与 SOURCES.sha256。该锁定可校验内容，未使用第三方时间戳。正式估计基于封存记录，之前已做描述性可行性审计。

## 在独立目录离线复算

解压后进入 sestina_cb_v1。使用已有 Python 3.11 环境和 requirements.txt 所列依赖。原环境为 CPython 3.11.16、NumPy 2.4.6、scikit-learn 1.9.1。所有脚本均不调用网络、模型服务或浏览器。保留断言，不加 -O。独立复算只需包内文件。

```sh
shasum -a 256 -c SHA256SUMS
python -B review.py
work=$(mktemp -d)
python -B run.py --out "$work/results"
diff -rq results "$work/results"
```

review.py 从逐次输入和保存的拟合参数独立检查时间边界、任务折号、样本归属、熵计算、训练折内插补、标准化、预测概率、L2 目标梯度、折外损失和重抽样区间，并按每对原始状态复核副 B。脚本不调用 predict.py 或 replay.py。run.py 在新目录重新生成全部数值产物，拒绝覆盖已有目录。跨平台浮点库可能带来末位差异。报告为人工撰写的结果说明，不由 run.py 覆写。

## 从作者归档核对输入

此步需要作者本地原始归档和 Phase C 来源清单。独立包未附完整运行日志。将下列路径变量设为各自的仓库根目录。SOURCES.sha256 中 phase-c/ 指向第二个根目录。extract.py 只读取指定位置并在新目录写入。

```sh
work=$(mktemp -d)
python -B extract.py --root "$TGVP_ROOT" --phase "$PHASE_C_ROOT" --out "$work/inputs"
diff -rq inputs "$work/inputs"
```

extract.py 校验两张特征及配对表、两份位置账本和 Phase C 来源清单。扩展批次使用清单登记的 manifest、result 指定尝试和事件日志并核对哈希。原始批次对照开始、复位、终局事件。配对两臂检查首稿摘要与状态。结构投影沿用现有 plan_features.csv 的 graph 及 roles，不重新解析原始模型文本。inputs/source_check.json 保存实际读取的 27,369 份事件、结果及批次文件的路径与摘要映射总指纹。INPUTS.sha256 锁定三个提取文件。

## 文件索引

| 文件 | 用途 |
|---|---|
| inputs/runs.csv | 12,320 次运行。success 为空表示初始批次终态未知。graph、actions 空白表示缺少可编码交付。初始时钟为毫秒折算纳秒，扩展为单调时钟纳秒，仅在单元内比较 |
| inputs/pairs.csv | 1,200 个回放位置，direct 和 full 表示直接执行和经验证分支。空白表示未裁定或未知，risk 为 1 表示确认错误 |
| results/folds.csv、split.csv | 固定折号、原始 repeat、实际起始排序 rank、切点和 history / overlap / target |
| results/features.csv、membership.csv | 三种历史和目标定义下的特征，12 个分析中的纳入情况与剔除原因。targets、failures、target_unknown 是结局审计列，均不作输入 |
| results/fits.json | 各分析、折和模型的训练统计量、列顺序、系数、截距与迭代数 |
| results/predictions.csv | 主键为 analysis、cell、repeat。y 为未确认成功，四列为折外概率。12 个方案共 56,364 行，方案间重叠 |
| results/task_losses.csv、brier.csv、contrasts.csv | 逐题损失、48 个分数、72 个配对差和条件区间。ΔBS 为 ref 减 candidate |
| results/replay_tasks.csv、replay.csv、max_influence.csv | 逐题配对、全部子集结果及最大影响实例。diff_pp 为实例等权差，pooled_pp 为位置合并差，change_pp 相对同人群同情景未删除值 |
| common.py、extract.py、predict.py、replay.py、run.py、review.py | 完整读取、处理、估计及复核代码 |

cell 由面板、模型配置、方法和实例 ID 用竖线连接。主方案为 generated_complete_scheduled。其他编码与协议一致。副 B 的 observed、lower、upper 分别表示主要口径及差值的两种极端补值。每一行区间均单独计算。CSV 数值保留计算精度，绝对值接近 10 的负 15 次方的零附近数值可能来自浮点舍入。

## 复核记录

作者环境中已从正式归档再次提取，三个输入文件逐字节一致。基于封装输入再次拟合，12 份结果文件逐字节一致。独立检查覆盖 240 次拟合及 534 项配对估计，最大绝对归一化梯度为 9.19 × 10⁻⁸。无收敛失败，未删除不利模型或调整已冻结协议。
