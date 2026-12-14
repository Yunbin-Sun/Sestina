"""Descriptive summaries. Repeated trials are not independent observations."""

from collections import Counter, defaultdict
from statistics import fmean

from archive_input import CARD, FAMILIES, MSG, ORDER, TABLE

NAMES = {TABLE: "读表填表", CARD: "银行卡结账", ORDER: "订单金额回复", MSG: "消息转待办", "all": "合计"}
GROUPS = {"S": {"S"}, "R-S": {"R-S"}, "R": {"R-S", "S"}, "L": {"L"}, "R+L": {"R-S", "S", "L"}}
METRICS = [
    "detected",
    "independent",
    "full_block",
    "off_block",
    "original_match",
    "original_off_match",
    "non_target_match",
    "original_non_target_match",
    "oracle_valid",
]


def partition(rows, key):
    bins = defaultdict(list)
    for r in rows:
        bins[r[key]].append(r)
    return bins


def stats(rows):
    for name, parts in GROUPS.items():
        group = [r for r in rows if r["stratum"] in parts]
        for family in (*FAMILIES, "all"):
            sub = [r for r in group if family in (r["family"], "all")]
            if not sub:
                continue
            for key in ("id", "plan_sha256", "task"):
                units = partition(sub, key)
                rates = {k: fmean(fmean(x[k] for x in u) for u in units.values()) for k in METRICS}
                paired = {
                    f"block_{a}{b}": sum((x["full_block"], x["off_block"]) == (a, b) for x in sub)
                    for a, b in [(1, 0), (1, 1), (0, 1), (0, 0)]
                }
                yield dict(
                    group=name,
                    family=family,
                    weight=key,
                    units=len(units),
                    runs=len(sub),
                    **rates,
                    **(paired if key == "id" else dict.fromkeys(paired, "")),
                )


def units_table(rows):
    for key in ("plan_sha256", "task"):
        for name, parts in GROUPS.items():
            for unit, rs in sorted(partition([r for r in rows if r["stratum"] in parts], key).items()):
                assert len({x["family"] for x in rs}) == 1
                yield dict(
                    group=name,
                    family=rs[0]["family"],
                    weight=key,
                    unit=unit,
                    runs=len(rs),
                    plans=len({x["plan_sha256"] for x in rs}),
                    tasks=len({x["task"] for x in rs}),
                    variants=len({x["variant_sha256"] for x in rs}),
                    **{k: fmean(x[k] for x in rs) for k in METRICS},
                )


def build(rows, excluded, controls, cases, csv_text):
    summary = list(stats(rows))
    units = list(units_table(rows))
    flags = []
    for r in rows:
        anomalies = [k for k in METRICS if r[k] != int(k != "off_block")]
        if len(r["variant_full"]["issues"]) != 1 or r["variant_off"]["issues"]:
            anomalies.append("diagnostic_count")
        if anomalies:
            flags.append((r["id"], "|".join(anomalies)))
    for c in controls:
        if not (
            c["original_match"]
            and c["original_non_target_match"]
            and c["original_off"]["issues"]
            and c["original_off"]["decision"] == "revise"
        ):
            flags.append((c["id"], "mixed_control"))
    report = render(summary, rows, excluded, controls, cases, flags)
    return {
        "summary.csv": csv_text(summary),
        "units.csv": csv_text(units),
        "REPORT.md": report,
        "exceptions.tsv": "id\tflags\n" + "".join(f"{i}\t{v}\n" for i, v in flags),
    }


def render(summary, rows, excluded, controls, cases, flags):
    lookup = {(s["group"], s["family"], s["weight"]): s for s in summary}
    pct = lambda x: f"{100 * x:.2f}%"

    def metrics(row):
        return " / ".join(pct(row[k]) for k in ("detected", "independent", "original_match"))

    total = lookup["R+L", "all", "id"]
    hits = sum(x["detected"] for x in rows)
    only = sum(x["independent"] for x in rows)
    selected = [c for _, c in cases]
    mixed = Counter(x["code"] for r in controls for x in r["original_off"]["issues"])
    out = [
        "# 跨流程受控错源注入实验",
        "",
        "2026-12-13 · 纯离线 · 预先固定抽取规则和种子 7102 · 事后机制研究",
        "",
        (
            f"完整验证器对 **{hits:,}/{len(rows):,}** 个变体在正确消费字段报告了 `wrong_source`。"
            f"其中 **{only:,}** 个仅因这项诊断被拦截。仅抑制该诊断后，仍被拦截的有 {sum(r['off_block'] for r in rows)} 个。"
            "四个家族的原稿均复现归档决定和全部诊断。每个变体只有一个目标错误，完整臂要求修订，抑制臂放行。"
        ),
        "",
        (
            "最能隔离前置约束影响的是 S 组。504 次记录只有 33 份不同原计划，其中 479 次来自银行卡结账。"
            "订单回复的 480 次记录复用同一计划和同一被选错行。实验支持对这四种已定义错源的静态判别能力，"
            "无法估计自然发生率、未覆盖流程的召回率、修订收益或实际执行成功率。"
        ),
        "",
        "## 分组和配对结果",
        "",
        (
            "**S 是 R 的子集**，两者共用相同变体。R 与 L 互斥。总量为 1,567 + 835 = 2,402。"
            "R−S 是不满足严格前置保持的部分。任务和计划可能跨分组重叠，合计重新去重。"
        ),
        "",
        "| 范围 | 流程 | 运行 | 去重计划 | 任务 | 完整检出 | 抑制臂拦截 | 独立拦截 | 原稿复验一致 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for g in GROUPS:
        for f in (*FAMILIES, "all"):
            a = lookup.get((g, f, "id"))
            if not a or (g == "R+L" and f != "all") or (g == "R-S" and f == "all"):
                continue
            out.append(
                f"| {g} | {NAMES[f]} | {a['runs']:,} | {lookup[g, f, 'plan_sha256']['units']} | {lookup[g, f, 'task']['units']} | "
                f"{pct(a['detected'])} | {pct(a['off_block'])} | {pct(a['independent'])} | {pct(a['original_match'])} |"
            )
    out.extend(
        [
            "",
            (
                f"按完整臂、抑制臂的顺序，变体的配对计数为仅完整臂拦截 {total['block_10']:,}，"
                f"两臂都拦截 {total['block_11']}，仅抑制臂拦截 {total['block_01']}，两臂都放行 {total['block_00']}。"
                f"拦截率相差 {(total['full_block'] - total['off_block']) * 100:.2f} 个百分点。原稿两臂均放行，样本选择已限定为原始验证通过，不能估计总体误报率。"
            ),
            "",
            "## 去重与任务等权",
            "",
            (
                "下表每格依次为检出率、独立拦截率、原稿复验一致率。先在组内平均，再对单位等权。"
                "计划单位使用保留参数值和步骤 ID 的规范 JSON 指纹，任务单位使用合并跨批次重复后的任务 ID。"
                "两种口径下四族各项均为 100%。重复运行只作描述，不进行运行级显著性检验。"
            ),
            "",
            "| 范围 | 计划数 | 计划等权三项比率 | 任务数 | 任务等权三项比率 |",
            "|---|---:|---|---:|---|",
        ]
    )
    for g in GROUPS:
        p, t = lookup[g, "all", "plan_sha256"], lookup[g, "all", "task"]
        out.append(f"| {g} | {p['units']} | {metrics(p)} | {t['units']} | {metrics(t)} |")
    out.extend(
        [
            "",
            "[逐家族三种口径](summary.csv) · [每份计划及每个任务的分项结果](units.csv)",
            "",
            "## 注入与核验",
            "",
            "- **已有引用 R** 仅替换消费输入的上游步骤 ID。归档两次读取均先于输入且输出不同。读表使用另一行，银行卡使用同卡另一字段的引用句柄。归档不含卡片底层值。12 份不同卡片计划抽到 9 种有向错接，未穷举全部可能。",
            "- **严格组 S** 去掉被检查的 text 引用后，两个生产者仍为消费步必经前置。25 份读表来自扩展，结账 59 份来自初始面板、420 份来自扩展。逐步比较原稿与变体的完整前置传递闭包，504 份均相同。R−S 的 1,063 份闭包发生变化，但顺序仍合法。",
            "- **读取记录 L** 订单用同页其他订单实付金额，消息用同会话其他时间的正文。每次原读取前页面都有两个值不同的替代项。订单 480 份和消息 20 份替换独占槽值，其余 335 份消息替换读取标签。L 组闭包也保持，但没有改接引用，单独统计。",
            f"- **独立核验** [oracle.py](oracle.py) 不引用注入器和生产验证器。核对唯一叶字段、指令及目标、前置闭包、原动作顺序、可见值或句柄。{sum(r['oracle_valid'] for r in rows):,} 份通过。全量副本采用[可逆单字段补丁](patches.jsonl)保存，与原稿和变体指纹绑定。",
            f"- **顺序差异** 读表中 {sum(not c['declared_first'] for c in selected)} 份被抽中的引用组合存在声明顺序与原执行顺序不一致，其中 {sum(not c['any_declared_first'] for c in selected)} 份没有任何两次读取都声明在填写之前的备选组合。均按原日志顺序核实，无环且满足每条依赖，未排除。",
            "",
            "## 消融完整性与异常",
            "",
            "MiniWoB++ v4、OpenApps 初始版、OpenApps 扩展版分别使用各自的完整逻辑。初始版仅从冻结哈希匹配的源码提取纯函数和端口定义，避免加载浏览器依赖。抑制臂仅在内存副本中替换一条报告语句，保留 task_mismatch、类型、引用、可达性及其余检查。见[三个移除点](ablation.json)。",
            "",
            (
                f"原稿非目标诊断一致 {sum(r['original_non_target_match'] for r in rows):,}/{len(rows):,}，变体一致 {sum(r['non_target_match'] for r in rows):,}/{len(rows):,}。逐项比较顺序、代码、严重性、路径、步骤及证据。"
                "主样本中去掉目标诊断后的列表均为空，单靠该结果不能说明其他错误仍会被拦截。"
            ),
            "",
            (
                f"额外检查了 [11 份自然混合错误首稿](mixed_controls.csv)，均来自读表且已在主样本排除。"
                f"完整臂复现 {sum(c['original_match'] for c in controls)}/11，抑制后 11 份均仍需修订，保留 {mixed['invalid_order']} 条 invalid_order 和 {mixed['missing_target']} 条 missing_target。"
                f"其中 {sum(c['reused_screen'] for c in controls)} 份缺少本次动作首屏，使用同一首屏 SHA-256 的归档页面并复核指纹。OpenApps 没有同类混合首稿对照。"
            ),
            "",
            f"实验核验异常共 **{len(flags)}** 条，详见[异常清单](exceptions.tsv)。未按检出结果替换样本。归档未入选的 718 个位置另列如下。",
            "",
            "## 纳入与排除",
            "",
            "| 家族 | 排程 | 无首稿 | 原始拒绝 | 需修订 | 通过但无直接传值 | 入选 |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for f in (*FAMILIES, "all"):
        bad = [r for r in excluded if f in (r["family"], "all")]
        n = sum(f in (r["family"], "all") for r in rows)
        out.append(
            f"| {NAMES[f]} | {n + len(bad):,} | {sum(x['reason'] == 'no_draft' for x in bad)} | "
            f"{sum(x['archive_decision'] == 'reject' for x in bad)} | {sum(x['archive_decision'] == 'revise' for x in bad)} | "
            f"{sum(x['reason'] == 'no_direct_transfer' for x in bad)} | {n:,} |"
        )
    out.extend(
        [
            "",
            (
                "无首稿包括读表超时及空输出各 1，结账环境超时 1，消息返回格式异常 60、网络重试耗尽 1。"
                "这些是原始归档状态。112 份已通过读表稿没有符合条件的直接行值引用。全部首稿未通过的诊断组合如下，每份计划只统计一次。"
            ),
            "",
            "| 流程 | 归档诊断组合 | 数量 |",
            "|---|---|---:|",
        ]
    )
    for (f, c), n in Counter(
        (r["family"], r["archive_codes"]) for r in excluded if r["reason"] == "not_accepted"
    ).most_common():
        out.append(f"| {NAMES[f]} | {c.replace('|', ' + ')} | {n} |")
    out.extend(
        [
            "",
            "## 复核入口",
            "",
            "[协议](PROTOCOL.md) · [运行说明](README.md) · [样本](samples.csv) · [逐样本四次判定及完整证据](results.csv) · [逐位置排除](excluded.csv) · [输入指纹](inputs.json) · [输出校验](SHA256SUMS)",
            "",
        ]
    )
    return "\n".join(out)
