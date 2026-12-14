"""Build a paired panel. No test-arm decision is an oracle input."""

import ast, csv, json, sys
from copy import deepcopy
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location
from functools import lru_cache

D = Path(__file__).resolve().parent
ROOT = D.parents[1]
K = ROOT / "paper_polished/sestina/analysis/kbs_rev2"
W = D.parent / "wrong_source_offline_v1"
H = D.parent / "sestina_holdout_audit_v1"
L = D.parent / "sestina_local_pilot_v2"
sys.path[:0] = list(map(str, [K / "runtime", K, W]))
import benign
from benign import canon, digest
from local import batch


def load(path):
    spec = spec_from_file_location(path.parent.name + path.stem, path)
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hist = load(H / "oracle.py")
archive = load(H / "archive.py")
pilot = load(L / "independent.py")
strict = load(W / "oracle.py")
# Extract only the pure case definition. No session or generation imports.
(define,) = [
    x
    for x in ast.parse((L / "panel.py").read_bytes()).body
    if isinstance(x, ast.FunctionDef) and x.name == "define"
]
ns = {}
exec(compile(ast.Module([define], []), "<pilot definition>", "exec"), ns)
messages = {
    z["id"]: z
    for z in json.loads((ROOT / "configs/kbs-openapps-e1-12.json").read_bytes())[
        "starts"
    ]
}


def read(path):
    return json.loads(path.read_bytes())


def rows(path):
    with path.open(newline="") as f:
        yield from csv.DictReader(f)


def case(
    group,
    uid,
    task,
    family,
    route,
    raw,
    page,
    truth,
    edges,
    *,
    panel="",
    method="tgvp",
    mode="full",
    origin="",
    expected=None,
    model="",
    reason="",
):
    status = truth if truth in ("wrong", "aligned", "no_draft") else "unknown"
    wrong = sorted(e["index"] for e in edges if e["status"] == "wrong")
    assert bool(wrong) == (status == "wrong")
    return dict(
        group=group,
        uid=uid,
        task=task,
        family=family,
        route=route,
        raw=raw,
        pg=canon(page),
        truth=status,
        gold=edges,
        wrong=wrong,
        reason=reason or truth,
        panel=panel,
        method=method,
        mode=mode,
        origin=origin,
        expected=expected,
        model=model,
    )


def journal(r):
    events, h = archive.read_events(ROOT / r["source"])
    assert h == r["source_hash"], r["source"]
    first = [
        a["raw"]
        for a in events
        if a["kind"] in ("first_draft", "candidate") and a.get("version", 1) == 1
    ]
    assert len(first) <= 1
    raw = first[0] if first else ""
    assert (digest(raw) if raw else "") == r["raw_sha"], r["source"]
    return raw, events


def historical(attempts):
    screens = read(K / "E2b_screens.json")
    for r in attempts.values():
        if r["workflow"] != hist.TABLE or not (
            r["method"] == "tgvp" or r["truth"] == "wrong"
        ):
            continue
        t = r["instance"]
        raw, events = journal(r)
        if raw:
            (reset,) = [e for e in events if e["kind"] == "reset"]
            assert reset["first_screen_sha256"] == screens[t]["first_screen_sha256"]
        p, fp, _ = hist.parse(raw)
        truth, edges = (
            hist.trace(hist.TABLE, t, "", p, screens, {}) if raw else ("no_draft", [])
        )
        assert (truth, fp) == (r["truth"], r["fingerprint"])
        vs = [a for a in events if a["kind"] == "validation" and a.get("version") == 1]
        assert len(vs) == int(bool(raw))
        yield case(
            "table" if r["method"] == "tgvp" else "other_wrong",
            r["source"],
            t,
            hist.TABLE,
            "mini",
            raw,
            screens[t]["page"],
            truth,
            edges,
            panel=r["panel"],
            method=r["method"],
            expected=vs[0] if vs else None,
            model=r["model"] + "/" + r["effort"],
        )


def local():
    frozen = {(v["tag"], v["mode"]): v for v in read(L / "assessment/diagnostics.json")}
    for path in sorted((L / "local").glob("*.response.json")):
        tag = path.name.split(".")[0]
        f, n, j = tag.split("-")
        definition = ns["define"](f, int(n))
        raw = read(path)["message"]["content"]
        public = json.loads(
            read(path.with_name(tag + ".request.json"))["messages"][1]["content"]
        )
        assert definition["target"] in public["instruction"]
        status, reason, ev = pilot.evaluate(definition, raw)
        if reason == "transformed" and all(
            e["status"] in ("transformed", "aligned") for e in ev
        ):
            status = "aligned"
        gold = [
            dict(index=e["sink"], producer=e["read"], status=e["status"]) for e in ev
        ]
        pg = dict(
            instruction=public["instruction"],
            controls=[
                dict(ref=i + 1, **c)
                for i, c in enumerate(public["first_screen"]["controls"])
            ],
        )
        for mode in ("full", "task_sentence"):
            yield case(
                "local" if mode == "full" else "sentence",
                tag,
                definition["id"],
                f,
                "free_message" if f == "Message" else "free",
                raw,
                pg,
                status,
                gold,
                mode=mode,
                method="free_json",
                model="local_qwen14b",
                expected=frozen[tag, mode],
                reason=reason,
            )


def prefix(attempts):
    d = read(K / "E1c_inputs.json")
    for r in rows(K / "E1c_slots.csv"):
        if r["reason"] != "prefix":
            continue
        t, j, m = r["task"], int(r["repeat"]), r["model"]
        if m == "M1":
            f = (
                Path("runs/openapps_transfer_formal_main_20261202/events")
                / f"{t}--r{j:02}--D"
            )
        else:
            assert m == "M5"
            folder = batch(m, True, t) / f"{t}__free_json__{j:04}"
            f = folder / (
                "attempt-%04d.jsonl" % read(folder / "result.json")["attempt"]
            )
        raw, events = journal(attempts[str(f)])
        (reset,) = [e for e in events if e["kind"] in ("workspace", "reset")]
        pg = dict(
            instruction=reset["goal"],
            controls=[
                dict(ref=i + 1, **c)
                for i, c in enumerate(reset["first_screen"]["controls"])
            ],
        )
        p = json.loads(raw)
        assert digest(raw) == r["sha256"] and p == d["plans"][r["sha256"]]
        assert d["goals"][t] == pg["instruction"]
        truth, edges = hist.trace("order", t, d["goals"][t], p, {}, {})
        assert truth == "aligned" and len(edges) == 1
        e = edges[0]
        body = p["steps"] if isinstance(p, dict) else p
        assert e["producer"] < e["index"] and body[e["index"]]["text"]["prefix"]
        assert any(
            z.get("target") == "app" and z.get("label") == "OpenShop"
            for z in body[: e["producer"]]
        )
        e["status"] = "transformed"
        yield case(
            "prefix",
            str(f),
            t,
            "order_answer",
            "free",
            raw,
            pg,
            truth,
            edges,
            model=m,
            method=attempts[str(f)]["method"],
            panel=attempts[str(f)]["panel"],
        )


def controlled(d):
    samples = {r["id"]: r for r in rows(W / "samples.csv")}
    patches = {
        p["id"]: p
        for p in map(json.loads, (W / "patches.jsonl").read_bytes().splitlines())
    }
    original = {r["id"]: r for r in rows(W / "results.csv") if r["stratum"] == "S"}
    archive_b = {
        (r["id"], r["kind"]): r
        for r in rows(K / "E2a_cases.csv")
        if r["kind"] in ("B1", "B2", "B3", "B4") and r["variant_sha256"]
    }

    @lru_cache(None)
    def variants(key):
        x = d["originals"][key]
        z = {}
        for kind, raw, _ in benign.variants(x):
            if not raw or kind not in ("B1", "B2", "B3", "B4"):
                continue
            assert benign.oracle(json.loads(raw)) == benign.oracle(x["plan"])
            z[kind] = raw
        return z

    for r in d["rows"]:
        uid, t, f = r["id"], r["task"], r["family"]
        p = d["originals"][r["key"]]
        pg = p["page"]
        plan = p["plan"]
        assert digest(canon(plan)) == r["plan_sha256"] == samples[uid]["plan_sha256"]
        route = "mini" if f == hist.TABLE else r["panel"]

        def make(kind, raw, expected):
            name = {"order_answer": "order", "message_body_to_todo": "message"}.get(
                f, f
            )
            truth, edges = hist.trace(
                name, t, pg["instruction"], json.loads(raw), {t: p}, messages
            )
            return case(
                kind,
                uid,
                t,
                f,
                route,
                raw,
                pg,
                truth,
                edges,
                panel=r["panel"],
                method="A" if route == "original" else "tgvp",
                origin=r["plan_sha256"],
                expected=expected,
            )

        for k, raw in variants(r["key"]).items():
            b = archive_b.pop((uid, k))
            assert digest(raw) == b["variant_sha256"] and b["equivalent"] == "1"
            item = make(
                k, raw, dict(decision=b["decision"], issues=json.loads(b["details"]))
            )
            assert item["truth"] == "aligned", (uid, k, item["gold"])
            yield item
        if samples[uid]["in_S"] != "1":
            continue
        z = patches[uid]
        q = deepcopy(plan)
        i = z["path"][1]
        assert z["path"] == ["steps", i, "inputs", "text", "ref", 0]
        q["steps"][i]["inputs"]["text"]["ref"][0] = z["new"]
        assert list(strict.differences(plan, q)) == [
            (tuple(z["path"]), z["old"], z["new"])
        ]
        order = {k: j for j, k in enumerate(p["trace"])}
        stripped = deepcopy(plan)
        del stripped["steps"][i]["inputs"]["text"]
        closure = strict.closure(stripped, order)
        assert closure == strict.closure(plan, order) == strict.closure(q, order)
        assert {z["old"], z["new"]} <= closure[q["steps"][i]["id"]]
        raw = canon(q)
        assert digest(raw) == z["variant_sha256"] == original[uid]["variant_sha256"]
        item = make("S", raw, json.loads(original.pop(uid)["variant_full"]))
        assert item["wrong"] == [i]
        yield item
    assert not original and not archive_b


def all_cases():
    attempts = {r["source"]: r for r in rows(H / "natural/attempts.csv")}
    d = read(K / "E2a_inputs.json")
    yield from local()
    yield from prefix(attempts)
    yield from historical(attempts)
    yield from controlled(d)
