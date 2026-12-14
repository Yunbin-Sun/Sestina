"""Optional TGVP-only evidence export. Run at repository root into a NEW directory."""

import argparse, csv, json, sys, sqlite3, shutil
from pathlib import Path
from collections import defaultdict
from hashlib import sha256
from decimal import Decimal
from contextlib import closing
from dataclasses import asdict

root = Path.cwd()
A = root / "paper_polished/sestina/analysis"
sys.path.insert(0, str(A))
import extension

args = argparse.ArgumentParser()
args.add_argument("destination", type=Path)
out = args.parse_args().destination
out.mkdir()
prov, tables = extension.setup(extension.PHASE)
from tgvp import kbs_phase_c_pse as p, kbs_phase_c_records as rec, provider


def read(path):
    return json.loads(Path(path).read_bytes())


def rows(path):
    with Path(path).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def save(name, data):
    with (out / (name + ".csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, list(data[0]))
        w.writeheader()
        w.writerows(data)


def dump(name, x):
    (out / (name + ".json")).write_text(
        json.dumps(x, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    )


def digest(b):
    return sha256(b).hexdigest()


def ids(r):
    return dict(
        panel=r["panel"],
        model=r["model"],
        arm=r["arm"],
        task=r["instance_id"],
        repeat=r["repeat"],
    )


def compact(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"))


stats = root / "runs/formal_four_experiment_statistics.rLRki1"
pairs = {
    (r["task"], int(r["repeat"])): r for r in rows(A / "offline/paired_validation.csv")
}
inventory = {}
main = {}
for cohort in ["main", "replication"]:
    for r in read(stats / (cohort + "_positions.json")):
        if r["temperature"] != 0.7:
            continue
        key = r["instance_id"], r["repeat"]
        main[cohort, r["method"], *key] = r
        if r["method"] != "tgvp":
            continue
        rt = r["retrieval"]["retrieval"]
        inventory[cohort, key[0]] = (
            rt["selected_template_id"],
            (rt["fallback"] or {}).get("code"),
        )
        if cohort != "main":
            continue
        pair = pairs[key]
        for arm, side in [("without_validation", "direct"), ("complete", "full")]:
            a = r["arms"][arm]
            for field, v in [
                ("delivered", a["delivered"]),
                ("native_success", a["native_success"]),
                ("risk", a["judgment"]["error_risk"]),
            ]:
                assert pair[side + "_" + field] == ("" if v is None else str(int(v)))
        for stage in (1, 2):
            v = next((v for v in r["validations"] if v["version"] == stage), {})
            err = [i for i in v.get("issues", []) if i["severity"] == "error"]
            assert "|".join(i["code"] for i in err) == pair["errors" + str(stage)]
            pair["v" + str(stage)] = v.get("decision")
            pair["paths" + str(stage)] = "|".join(i["path"] for i in err)
            if stage == 1:
                assert all(
                    "required_target" in i["evidence"]
                    for i in err
                    if i["code"] == "invalid_order"
                )
        for phase in ["first", "delivery"]:
            pair[phase + "_search"] = ""
            if r["task"] == "search-engine" and r[phase]:
                draft = read(r[phase]["draft_event"])["raw"]
                assert digest(draft.encode()) == r[phase]["raw_sha256"]
                try:
                    steps = json.loads(draft)["steps"]
                    pair[phase + "_search"] = compact(
                        [
                            dict(
                                role=s.get("role"),
                                passed=s.get("outputs", {}).get("passed"),
                                inputs=sorted(s.get("inputs", {})),
                            )
                            for s in steps
                        ]
                    )
                except ValueError:
                    pair[phase + "_search"] = "invalid JSON"
save("replay", list(pairs.values()))
print("Replay OK", flush=True)
for name in [
    "extension/c_memory",
    "extension/c_refine",
    "extension/c_refine_matches",
    "offline/extended_validation",
    "contrasts",
    "outcomes",
    "legacy/arms",
    "extension/arms",
]:
    shutil.copyfile(A / (name + ".csv"), out / (name.replace("/", "_") + ".csv"))
save(
    "pse_check",
    [
        {k: r[k] for k in ["panel", "model", "arm", "task", "n", "graph"]}
        for r in rows(A / "offline/PSE_items.csv")
        if r["mode"] == "encodable"
    ],
)
h = {}
legacy, schedules = p._frozen_mini(h)
orig = p._openapps_slots(h)
slots = []
requests = []
meta = {}
diagnostics = []
fences = []
memory = []
refine = []


def slot(r):
    d = ids(r)
    if r["environment"] == "miniwob":
        tid, reason = inventory[r["panel"], r["instance_id"]]
    else:
        tid = r["family"] if r["route"] == "hit" else None
        reason = None if tid else "no_applicable_template"
    assert bool(tid) == (r["route"] == "hit")
    for mode in ["lenient", "strict"]:
        c = r.get("delivered_" + mode)
        d[mode] = digest(str(c).encode())[:24] if c is not None else ""
    slots.append(
        d
        | dict(
            family=r["family"],
            route=r["route"],
            template=tid,
            fallback=reason,
            success=r["native_success"],
            delivered=int(bool(r["delivered_raw"])),
            failed=int(r["interpretation_failed"]),
            wall=r.get("wall_seconds"),
            requests=r.get("requests", 0),
            unknown=r.get("unknown_cost_requests", 0),
            usd=Decimal(r.get("cost_units", 0)) / 10**12,
        )
    )


def request(r, x, cost, payload, rates, provider_name):
    key = r["batch"]
    params = {k: v for k, v in payload.items() if k != "messages"}
    info = meta.setdefault(
        key,
        dict(
            model=r["model"],
            provider=provider_name,
            rates=rates,
            parameters=[],
            snapshots=[],
            first=x["started_at"],
            last=x["ended_at"],
        ),
    )
    if params not in info["parameters"]:
        info["parameters"].append(params)
    resp = x.get("response_model")
    if resp and resp not in info["snapshots"]:
        info["snapshots"].append(resp)
    if x["started_at"]:
        info["first"] = min(info["first"] or x["started_at"], x["started_at"])
    if x["ended_at"]:
        info["last"] = max(info["last"] or x["ended_at"], x["ended_at"])
    requests.append(
        ids(r)
        | dict(
            route=r["route"],
            batch=key,
            has_start=int(bool(x.get("started_at"))),
            has_end=int(bool(x.get("ended_at"))),
            usd=cost,
            missing=x.get("cost_missing_reason"),
            **{
                k: x.get(k)
                for k in (
                    "prompt_tokens",
                    "cached_tokens",
                    "completion_tokens",
                    "reasoning_tokens",
                )
            },
        )
    )


def historical(r, event):
    x = event["record"]
    u = x["usage"] or {}
    try:
        usage = json.loads(x["response_body"] or "{}").get("usage") or {}
    except ValueError:
        usage = {}
    x.update(
        prompt_tokens=u.get("input_tokens"),
        cached_tokens=(usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
        completion_tokens=u.get("output_tokens"),
        reasoning_tokens=(usage.get("completion_tokens_details") or {}).get(
            "reasoning_tokens"
        ),
    )
    request(
        r,
        x,
        event["estimated_cost_usd"],
        x["request_body"],
        x["rates_version"],
        x["provider"],
    )


lookup = {r["request_id"]: r for r in rows(stats / "requests.csv")}
for r in legacy:
    cohort, i, arm = r["dataset"], r["instance_id"], r["arm"]
    if r["temperature"] != 0.7 or i not in schedules[cohort]["full"]:
        continue
    m = main[cohort, "tgvp" if arm == "without_validation" else arm, i, r["repeat"]]
    r.update(
        environment="miniwob",
        model="M1",
        panel=cohort,
        route="hit" if inventory[cohort, i][0] else "fallback",
        batch=cohort,
    )
    if arm != "without_validation":
        r.update(
            requests=len(m["request_ids"]),
            unknown_cost_requests=m["accounting"]["unknown_requests"],
            cost_units=Decimal(m["accounting"]["known_usd"]) * 10**12,
        )
        for req in m["request_ids"]:
            historical(r, read(lookup[req]["finish_event"]))
    slot(r)
for r in orig:
    r["panel"] = "original"
    slot(r)
    for path in sorted(
        (p.ORIG24 / "events" / r["slot_id"]).glob("*-request_finished.json")
    ):
        e = read(path)
        if e["source"] == "real":
            historical(r, e)
print("Legacy OK", len(slots), flush=True)
shutil.copyfile(
    root / "configs/four-experiment-sampling.json",
    out / "four-experiment-sampling.json",
)
panels = rec.panel_items(root, h)
for item in read(p.PANEL)["instances"]:
    rt = item["routing"]
    inventory["all40", item["instance_id"]] = (
        rt["selected_template_id"],
        rt["fallback_code"],
    )
ext = []
valindex = defaultdict(list)
for x in rows(A / "offline/extended_validation.csv"):
    valindex[x["env"], x["model"], x["task"], x["repeat"]].append(x)

for batch in prov["included"]:
    directory = root / batch
    man = json.loads(rec.read_hashed(directory / "manifest.json", root, h))
    settings = man["settings"]
    model = rec.MODELS[settings["model"], settings["reasoning_effort"]]
    mini = "miniwob" in batch
    env = "miniwob" if mini else "openapps"
    items = panels["miniwob_40"] if mini else panels["orig24"] | panels["e1"]
    ledger = directory / man["ledger"]
    assert ledger.parent == directory
    rec.record_digest(ledger, root, h)
    usage = rec.read_ledger(ledger, man["batch_id"], set(man["slots"]))
    byslot = {}
    for sid in man["slots"]:
        folder = directory / "slots" / sid
        res = json.loads(rec.read_hashed(folder / "result.json", root, h))
        es = list(
            map(
                json.loads,
                rec.read_hashed(
                    folder / ("attempt-%04d.jsonl" % res["attempt"]), root, h
                ).splitlines(),
            )
        )
        r = (
            rec.slot_row(batch, model, env, items[sid.split("__")[0]], sid, res, es)
            | usage[sid]
        )
        r["panel"] = "all40" if mini else "all36"
        ext.append(r)
        byslot[sid] = r
        if r["arm"] == "b1_memory" and mini and r["task"] != "search-engine":
            for e in es:
                if (
                    e["kind"] == "interpretation_issue"
                    and e["code"] == "unsupported_action"
                ):
                    doc = json.loads(r["delivered_raw"])
                    parts = e["path"].split("/")[1:]
                    for part in parts[: 1 if isinstance(doc, list) else 2]:
                        doc = doc[int(part)] if isinstance(doc, list) else doc[part]
                    memory.append(
                        ids(r) | dict(action=doc.get("action"), role=doc.get("role"))
                    )
        if r["arm"] == "b2_refine":
            refine.append(
                ids(r)
                | dict(
                    first=digest(r["first_raw"].encode()) if r["first_raw"] else "",
                    final=digest(r["delivered_raw"].encode())
                    if r["delivered_raw"]
                    else "",
                    success=r["native_success"],
                )
            )
        if r["arm"] != "tgvp":
            continue
        (nr,) = valindex[env, model, r["instance_id"], str(r["repeat"])]
        for v in [1, 2]:
            issues = [
                code
                for stage, dec, sev, code in r["mechanism"]["issues"]
                if stage == "validation_" + str(v) and sev == "error"
            ]
            assert nr["errors" + str(v)] == "|".join(issues) and nr["v" + str(v)] == r[
                "mechanism"
            ]["decisions"].get(v, "")
        assert (
            nr["stop"] == r["stop_reason"] and int(nr["success"]) == r["native_success"]
        )

        raw = None
        stage = 1
        for e in es:
            if e["kind"] in ("first_draft", "revision", "malformed_response"):
                raw = e["raw"]
                stage = 2 if e["kind"] == "revision" else 1
            if e["kind"] not in ("validation", "malformed_response"):
                continue
            if e["kind"] == "validation":
                assert (
                    stage == e["version"]
                    and e["validator_version"] == "tgvp-validator-v4"
                )
                if e["decision"] != "reject":
                    continue
                issue = e["issues"][0]
                detail = issue["evidence"].get("detail", "")
            else:
                issue = dict(code="malformed_response", path="")
                detail = "wire JSON"
            fenced = raw.lstrip().startswith("```")
            diagnostics.append(
                ids(r)
                | dict(
                    stage=stage,
                    code=issue["code"],
                    path=issue["path"],
                    detail=detail,
                    fenced=int(fenced),
                )
            )
            if fenced:
                case = ids(r) | dict(stage=stage, raw=raw)
                if not mini:
                    case.update(
                        goal=es[0]["goal"], controls=es[0]["first_screen"]["controls"]
                    )
                fences.append(case)
    with closing(
        sqlite3.connect(ledger.as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        b = dict(db.execute("select * from batch").fetchone())
        rates = (
            json.loads(b["rates_json"])
            if b.get("rates_json")
            else asdict(provider.standard_rates(settings["model"]))
        )
        rates = {
            k: str(v)
            for k, v in rates.items()
            if k.endswith("_million") or k == "version"
        }
        for row in db.execute("select * from attempts order by slot_id,phase,attempt"):
            x = dict(row)
            cost = x["cost_units"]
            request(
                byslot[x["slot_id"]],
                x,
                None if cost is None else Decimal(cost) / 10**12,
                json.loads(x["request_json"]),
                rates,
                {"M4": "deepseek", "M5": "openrouter"}.get(model, "openai"),
            )
    print(batch, flush=True)
assert len(ext) == 21200
for name, sha in h.items():
    if name in prov["sources_sha256"]:
        assert sha == prov["sources_sha256"][name], name
    elif name.startswith("runs/kbs_"):
        raise ValueError(name)
p.register_pages(ext)
assert p.verify_mini_deliveries(ext) == 14686
for r in ext:
    l, s = p.encode_raw(
        r["environment"], r["instance_id"], r["arm"], r["delivered_raw"]
    )
    if r["environment"] == "openapps" and r["delivered_raw"]:
        assert (l, s) == (r["logged_lenient"], r["logged_strict"])
    r.update(delivered_lenient=l, delivered_strict=s)
    slot(r)
for case in fences:
    if case["panel"] == "all40":
        page = p.PAGES[case["task"]]
        case.update(
            goal=page.instruction,
            controls=[
                dict(role=c.role, label=c.label, value=c.value) for c in page.controls
            ],
        )
save("slots", slots)
save("attempts", requests)
save("rejected", diagnostics)
save("memory", memory)
save("refine", refine)
dump("fences", fences)
dump("models", meta)
print(len(fences), len(memory), len(requests))
audit = []
for name in ["order", "purchase"]:
    f = p.PROTOCOL.parent / (name + "-audit.json")
    for start in read(f)["starts"]:
        audit.append(
            dict(
                task=start["id"],
                seed=start["seed"],
                initial=start["start_reward"],
                cases="|".join(a["case"] for a in start["replays"]),
            )
        )
save("screening", audit)
dump(
    "sources",
    dict(
        phase=extension.PIN,
        files={
            str(f.relative_to(root)): digest(f.read_bytes())
            for f in [
                stats / "main_positions.json",
                stats / "replication_positions.json",
                stats / "requests.csv",
                p.PROTOCOL,
                root / "paper_polished/TGVP-reproduction.zip",
                *sorted(A.glob("offline/*.csv")),
                *sorted(A.glob("extension/*.csv")),
            ]
        },
        source_inventory_sha256=digest(compact(h).encode()),
        n_files=len(h),
    ),
)
