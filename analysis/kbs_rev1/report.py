"""Generate the writing brief and a machine-readable index of main comparisons."""

import csv, io, json
from common import OUTPUT, MODELS


def rows(name):
    return list(csv.DictReader(io.StringIO(OUTPUT[name + ".csv"])))


def report():
    parts = []

    def md(text):
        parts.append(text.strip() + "\n")

    def table(header, body):
        data = [header, ["---"] * len(header), *body]
        md(
            "\n".join(
                "| " + " | ".join(str(x).replace("|", " / ") for x in r) + " |"
                for r in data
            )
        )

    def fmt(x):
        return f"{float(x):.3f}" if x else "NA"

    def pct(x):
        return f"{100 * float(x):.2f}%" if x else "NA"

    def ci(r, p=""):
        return f"[{fmt(r[p + 'low'])}, {fmt(r[p + 'high'])}]"

    md("""# Sestina KBS 第一阶段离线复核

本次为事后机制与敏感性分析。所有计数来自封存位置、事件或账本。没有发起模型请求、启动浏览器或产生新执行结果。tgvp 指 Sestina，FJ 指 Free JSON。主集、复现、格式、扩展、复用起点及同稿分叉彼此重叠，各表不得相加。所有区间为 10,000 次配对整实例百分位 95% 区间，未经多重比较校正。未知不算确认成功。空白/NA 表示不可估或无记录。

## A1　同稿回放

全排程有 1,200 对，首稿 1,194 份。R0 沿用验证分支，在首判 revise 或 reject 时直接扣留，否则保留原分支记录。没有首判的 7 个位置保留原状态，含 6 个无稿和 1 个环境故障。没有假定省下时间可以改变执行结果。下表风险只用共同裁定，成功按全排程，未交付为已确认，另列交付未知。每臂自身裁定分母见 A1_rates，绝对率区间见 A1_intervals。""")
    table(
        [
            "范围",
            "策略",
            "错误/共同裁定",
            "风险",
            "确认成功/排程",
            "成功率",
            "未交付",
            "交付未知",
        ],
        [
            [
                r["scope"],
                r["arm"],
                r["errors"] + "/" + r["common_n"],
                pct(r["risk"]),
                r["success"] + "/" + r["n"],
                pct(r["success_rate"]),
                r["no_delivery"],
                r["unknown_delivery"],
            ]
            for r in rows("A1_rates")
        ],
    )
    md("""R0 拦截 82 稿（78 revise、4 reject），其中共同裁定错误 75 稿，另有 2 稿虽触发提交顺序检查但直接成功。R1 相对 R0 新交付 52 稿，27 成功、25 错误。对照 direct，25 次原生失败转为成功，1 次成功转未知，净增 24。共同裁定的 50 次避错中，24 次修订成功、26 次扣留。另一次修订成功的直接稿未裁定。不能将两组 24 视为相同事件。

按首稿最早层归因，同层按码名排序，每个位置计一次。invalid_order 的首稿证据均为 required_target，归 L5。unknown_source 表示未解析的依赖，归 L3。A1_overlapping_codes 为可重叠码计数，A1_attribution 保留复合和重复码，A1_cases 保留逐例路径。""")
    attr = rows("A1_attribution")
    table(
        ["层", "首稿码", "避错", "其中救回", "其中扣留", "成功净增"],
        [
            [
                level,
                ", ".join(
                    sorted(set(r["primary"] for r in attr if r["layer"] == level))
                ),
                *[
                    sum(int(r[k]) for r in attr if r["layer"] == level)
                    for k in ["avoided", "rescued", "withheld", "net"]
                ],
            ]
            for level in ["L1", "L2", "L3", "L4", "L5", "NA"]
        ],
    )
    md("""L2 避错全有 invalid_output，其中 7 稿同时 missing_input。L3 的 incompatible_binding 与 unknown_source 分别避免 3 和 1 次错误。L4 为 5 次 wrong_source。L5 的 5 次均有 missing_target，其中 1 次并有 invalid_order。无首判的损失不归因于验证器。

按题内共同裁定比例或全排程成功比例求差后等权平均，单位为百分点。两种重抽均用 seed 7102，分层保持各族原题数。精确双侧检验枚举所有非零实例差的符号翻转，以均差绝对值作统计量。小样本中区间与检验可能不同。下表为 R1 减 direct，全部三组对照见 A1_effects。""")
    table(
        ["范围", "终点", "逐位置差", "等题差", "非分层", "按族分层", "精确 p"],
        [
            [
                r["scope"],
                r["endpoint"],
                fmt(r["pooled_pp"]),
                fmt(r["instance_pp"]),
                ci(r),
                ci(r, "strata_"),
                r["exact_p"],
            ]
            for r in rows("A1_effects")
            if r["left"] == "full" and r["right"] == "direct"
        ],
    )
    md("""搜索族直接原生失败 60/60。风险已裁定 57/57，全部是 L2 的 passed 计算输出缺 value，执行记录为 wrong_type，其中 9 份还缺 page。其余 3 份为 L1 invalid_dsl，直接风险未裁定。6001/6002/6003 分别有 19/18/20 次已判错。前两题要求第 4 项，修订交付的 10/11 稿都只看到 3 项，没有翻页，均 missing_target。6003 只需第 3 项，18 次交付均成功，15 稿给 passed 补 0，3 稿省去该声明，另 2 次耗尽。原动作摘要见 inputs/search.csv。

已交付且两种标签都明确时，direct 的风险 0 成功、风险 1 失败分别为 1,088 和 101，full 为 1,112 和 51，两者均无反例。纳入明确未交付后，full 另有 30 个风险 0 且原生成功标志为 0 的位置，一致率 1,163/1,193（97.49%）。A1_discordant 逐项列出。扣留没有错误交付，也没有任务成功。此交叉核对使用同一批执行证据，不能证明独立判错准确度。

## A2　扩展回退和围栏

每档 25 个 MiniWoB++ 回退实例各 20 次，含搜索。触发数等于救回交付、修订后 L1 和耗尽之和。其余终止为 M2 网络重试耗尽 1、M4 空输出 2。""")
    table(
        [
            "配置",
            "首过",
            "触发",
            "救回",
            "救回成功",
            "首稿 L1",
            "改稿 L1",
            "耗尽",
            "其他",
        ],
        [
            [
                r[k]
                for k in (
                    "model",
                    "first_accept",
                    "trigger",
                    "rescued",
                    "rescued_success",
                    "first_L1",
                    "revision_L1",
                    "exhausted",
                    "other",
                )
            ]
            for r in rows("A2_funnel")
        ],
    )
    md("""L1 跨稿合计为 900 次，其中首稿 884 次、改稿 16 次。输出端口需要对象却收到其他类型，Luna 从 2 增至 107 次，Sol 从 65 增至 154 次，解释两组 L1 增量的大部分。这里同时改变了采样参数与输出上限，不能将差异全归于推理强度。M3 的 181 次触发全在搜索，其中 178 次首判含 invalid_reference。177 次耗尽中，第二稿 137 次含 invalid_reference，40 次含 invalid_output。另 2 次改稿 L1，2 次虽交付却因 missing_target 失败。Qwen 的 493 次 MiniWoB++ 拒收中，487 次缺 role。A2_codes 区分码出现次数和受影响位置。

OpenApps 每档每工作流 60 个排程位置。购买、订单、消息分别有 479、480、419 份首稿判定，消息另有 64 份改稿。共 1,440 个位置，1,378 次首判和 64 次改判。三类工作流各档的自然 wrong_source 和由此改变的决策均为 0。M1 购买有一次超时，P3a 消息有一次请求耗尽，M5 消息 60 份先被协议 JSON 门禁拦截，未进入原验证器。未触发诊断不能排除潜在错源。

63 份外层围栏均属 M5 首稿。仅移除外围 Markdown 行，保留内部字符和重复键，用公开页面和原端口规则重验。消息 60/60 接受（100%），0 修订，0 拒收。MiniWoB++ 0 接受，0 修订，3/3 仍缺槽 role（100% 拒收）。其余配置无围栏分母。未重新执行任何计划。

## A3　交付稿投影和熵偏置

以可编码交付稿为 A，有效集合另排除解释失败。条件 PSE 要求两侧各至少两稿。H_exec 保留全排程，每个无效位置独占一类。MiniWoB++ 等题权重，OpenApps 在有共同支持的工作流内等起点、工作流等权，按工作流重抽，seed 781231。逐臂见 A3_arms，配对均值、差和区间见 A3_paired，受影响位置见 A3_success_exclusions。ReAct 和 SkillWeaver 无整稿指标。

主集 FJ 的宽松/严格可编码数为 1,117/554，有效数 1,055/490，投影不可编码却成功为 0/531。Sestina 均为 1,124 份有效交付，成功排除为 0。复现集 FJ 严格排除 89 份成功稿，OpenApps 扩展 M2 排除 2 份。主集 H_exec 差从 −0.325 变为 −2.712 bit，条件差从 −0.042（57 题）变为 −0.025（52 题），两个条件区间均覆盖零。

下表为 Sestina 减 FJ，单位 bit。MM 对每实例加 (观测类数−1)/(2n ln 2)。等量校验固定 m 为双方可编码数较小者，对每类大小 a 精确求 X ~ Hypergeom(n,a,m) 下 −(X/m)log₂(X/m) 的期望，再跨类求和。区间反映整题抽样，降采样已积分。星号表示区间不含零。""")
    bias = [
        r
        for r in rows("A3_bias")
        if r["left"] == "tgvp"
        and r["right"] == "free_json"
        and r["panel"] != "formats_joint"
    ]
    assert len(bias) == 38
    for r in bias:
        for k in ["mm", "rarefied"]:
            assert (
                r[k + "_excludes_zero"] == r["conditional_excludes_zero"]
                and float(r[k + "_delta"]) * float(r["conditional_delta"]) >= 0
            )

    def value(r, k):
        return fmt(r[k + "_delta"]) + ("*" if r[k + "_excludes_zero"] == "1" else "")

    table(
        ["面板", "配置", "配对数", "宽松", "MM", "等量", "严格", "严格 MM", "严格等量"],
        [
            [
                a["panel"],
                a["model"],
                a["pairs"] + "/" + b["pairs"],
                *[
                    value(r, k)
                    for r in (a, b)
                    for k in ["conditional", "mm", "rarefied"]
                ],
            ]
            for a, b in zip(bias[::2], bias[1::2])
        ],
    )
    md("""19 组主比较两种映射的方向和区间过零结论均保持。其他比较存在例外。扩展 M1 对 Workflow Memory 的等量区间排除零，M2 Memory 对 Self-Refinement 的 MM 区间下界约 0.000006。主集去槽约束减去模板的微小差异经等量校验变号，区间仍含零。详见 A3_bias。M5 消息没有可估 Sestina 条件熵，跨工作流解释受限。

## A4　任务构成和基线

OpenApps 36 起点含两个命中工作流各 12 个和 12 个回退消息起点。下表单元顺序为成功数 / 全五次成功起点数 / 请求 / 墙钟中位秒 / 已知 USD / 未结请求。分母依次为 180、120、60。精确比例、计时分母及所有基线见 A4_performance。""")
    perf = rows("A4_performance")

    def cell(r):
        return " / ".join(
            [
                r["successes"],
                r["all_k"],
                r["requests"],
                fmt(r["median_wall_s"]),
                f"{float(r['known_usd']):.6f}",
                r["unknown"],
            ]
        )

    table(
        ["配置", "方法", "全部", "命中", "回退"],
        [
            [
                m,
                a,
                *[
                    cell(
                        next(
                            r
                            for r in perf
                            if (r["panel"], r["model"], r["arm"], r["route"])
                            == ("all36", m, a, route)
                        )
                    )
                    for route in ["all", "hit", "fallback"]
                ],
            ]
            for m in MODELS
            for a in ["tgvp", "free_json"]
        ],
    )
    md("""M1 的原 24 起点沿用允许公开诊断证据的协议。Sestina、FJ、去模板、模板引导、SkillWeaver 分别为 119、91、117、119、109 /120。另采的 Memory 和 Self-Refinement 为 120、119。后 12 起点使用精简诊断，Sestina、FJ、Memory、Self-Refinement、SkillWeaver 分别为 60、59、59、59、38 /60。Sestina 减 FJ 分别为 +23.33 与 +1.67 个百分点。A4_protocol 的分层区间按本次统一 NumPy 实现复算，原协议主比较是 Sestina 减去模板。合并的 36 起点只作描述。

transfer_starts.py 的 HELD_SEEDS 为 29100–29111、29400–29411。check_transfer_panel.py、两个 audit 文件与冻结清单对应，固定候选 24、纳入 24、此阶段淘汰 0。检索 runs、正式设计和新工作流筛选后，未发现更大候选池的逐起点淘汰清单，早期总数、淘汰数和原因未知。其他开发工作流的准入记录不并入这 24 个起点。

主集 49 个复选框中 35 个 large 命中，14 个 soft 因 unrecognized_instruction 回退。旋钮 5 命中。读表 3 低于阈值，搜索 3 无适用模板。主集、复验、格式、扩展 40 和共享 30 的命中数依次为 40、8、11、15、15。段落模板未参测。详见 A4_tasks 和 A4_inventory。按二空格缩进 JSON 计，五模板分别为复选框 n+1 节点/n 槽/43 行、段落 3/1/47、旋钮 4/1/180、购买 17/4/383、订单 5/1/108。按来源到目标字段计，MiniWoB++ 有 1 条参数化行来源规则，另有字面值核对。OpenApps 购买 4、订单 1、消息 1，另查选择器及字段完整性。

Memory 的 unsupported_action 对应未注册的动作与角色组合。M1 的 input/check 分别 171/53，M2 为 92/6，见 A4_memory。Self-Refinement 在 M1 采纳 164 稿，最终成功 68。其他重复实际交付同文首稿时，96 次参照成功而改稿失败、66 次均成功、2 次无匹配。一对一为 61 次损失、55 次均成功、48 次未配对、0 次挽救。M2 采纳 2 稿均成功，均无匹配。OpenApps 两档变更 7/3 稿，仅 M1 的 5 稿有同文参照且均成功。没有同位置首稿执行反事实。

## A5　用量和费用

A5_models 按批次列出 UTC 范围、提供方、接口、实际请求字段、响应标识及每百万 token 的输入、缓存读写与输出费率。M1/M2 为 Luna none/medium，M3/P3a 为 Sol none/medium，P3bc/P4 为 Astra low/high，M4 为 DeepSeek Flash Thinking，M5 为 OpenRouter Qwen 2.5 72B。请求中没有 JSON mode 或结构化输出开关。M4 的清单 effort 为 none，实发 thinking 为 enabled。未显式发送的采样参数不推断默认值。时间范围只用有记录的时间戳。M3 MiniWoB++ 账本有 4 条请求的起止时间均缺失。原始及复验 MiniWoB++ 用量限正文默认温度 0.7。

A5_tokens 分项报告观测数、缺失数、均值、中位数。请求含重试。零请求时统计留空。M2 MiniWoB++ Sestina 回退 423 请求中 114 未结（26.95%），309 条有用量，平均输入/输出/推理 507.51/369.69/180.27。FJ 共 780 请求中 183 未结，597 条有用量，对应 215.50/214.77/103.69。推理计数为输出明细。原 24 起点全方法 746 请求中 110 未结，已知 USD 0.147600785。

按面板、配置、方法和路由，在已知请求中取 P10、均值、P90 给缺失成本定价。三档为敏感性情景，无法保证未结请求分布相同，也不代表实付金额。固定路由内每排程成本，令 d 为 Sestina 减 FJ。最低覆盖率解 (1−h)d回退 + h d命中 ≤ 0。两个方法使用同一任务构成。原始 24 起点无回退，阈值不可识别。下表为各档总 USD 差和均价情景最低覆盖率。""")
    sens = rows("A5_sensitivity")
    table(
        ["面板", "配置", "已知", "P10", "均价", "P90", "均价平衡覆盖率"],
        [
            [p, m, *[f"{float(x['delta']):+.6f}" for x in g], pct(g[2]["min_coverage"])]
            for p, m in dict.fromkeys((x["panel"], x["model"]) for x in sens)
            for g in [[x for x in sens if x["model"] == m and x["panel"] == p]]
        ],
    )
    md("""MiniWoB++ 共享 30 题实际覆盖 50%。P3a、P4 三档均更省，M2 在 P90 转为更贵，其余五档均更贵。若两臂按相反尾部分别定价，M5 也会变号。OpenApps 36 起点覆盖 66.67%，八档在三种情景和相反尾部下均更省。M1 原始 24 起点 Sestina 为零请求，FJ 三档分别为 0.026756、0.028006、0.029629 USD。

## 证据边界

inputs/sources.json 给出原始批次索引和参考文件指纹。归档内按唯一面板、模型、方法、实例和重复连接位置与请求。扩展候选中被替代的批次不进入统计。分析包可从脱敏逐位置记录复算，并对全部围栏原稿重新验证。整批原文重编码需原仓及固定 Phase C 工作树。所有任务成功均来自既有执行。""")
    OUTPUT["SUMMARY.md"] = "\n".join(parts)
    OUTPUT["results.json"] = (
        json.dumps(
            {
                k: rows(k)
                for k in [
                    "A1_rates",
                    "A1_effects",
                    "A2_funnel",
                    "A2_fences",
                    "A3_bias",
                    "A4_protocol",
                    "A5_sensitivity",
                ]
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
