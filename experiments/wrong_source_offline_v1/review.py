"""Read-only result audit without the original workspace. Python standard library only."""

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

BASE = Path(__file__).resolve().parent
if not __debug__:
    raise RuntimeError("Enable assertions")


def parse(name):
    with (BASE / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def index(rows):
    d = {x["id"]: x for x in rows}
    assert len(rows) == len(d)
    return d


def main():
    for line in (BASE / "SHA256SUMS").read_text().splitlines():
        checksum, name = line.split("  ", 1)
        assert Path(name).name == name
        assert hashlib.sha256((BASE / name).read_bytes()).hexdigest() == checksum, name
    samples = index(parse("samples.csv"))
    rejected = index(parse("excluded.csv"))
    patches = index(list(map(json.loads, (BASE / "patches.jsonl").read_text().splitlines())))
    results = index(parse("results.csv"))
    assert results.keys() == samples.keys() == patches.keys()
    assert len(samples) == 2402 and len(rejected) == 718 and samples.keys().isdisjoint(rejected)
    assert Counter(x["reason"] for x in rejected.values()) == {
        "no_draft": 64,
        "not_accepted": 542,
        "no_direct_transfer": 112,
    }
    assert Counter(x["stratum"] for x in results.values()) == {"S": 504, "R-S": 1063, "L": 835}
    for k, r in results.items():
        s = samples[k]
        p = patches[k]
        assert all(r[f] == s[f] for f in ("plan_sha256", "family", "task", "stratum", "panel", "sink"))
        assert r["plan_sha256"] == p["plan_sha256"] and r["variant_sha256"] == p["variant_sha256"]
        assert p["path"] == json.loads(s["path"]) and p["old"] == s["old"] != s["new"] == p["new"]
        key = [7102, r["family"], r["plan_sha256"], p["path"], p["new"]]
        assert (
            hashlib.sha256(json.dumps(key, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
            == s["rank_sha256"]
        )
        assert int(s["in_R"]) + int(s["in_L"]) == 1 and int(s["in_S"]) <= int(s["in_R"])
        assert int(r["closure_same"]) == (r["stratum"] != "R-S")
        assert r["oracle_valid"] == r["order_valid"] == "1" and r["expected"] != r["wrong"]
        assert r["type_pair"] == "text/text"
        for field in ("original_full", "original_off", "variant_off"):
            assert json.loads(r[field]) == {"decision": "accept", "issues": []}
        assert s["archive_decision"] == "accept" and not s["archive_codes"]
        full = json.loads(r["variant_full"])
        assert full["decision"] == "revise"
        (issue,) = full["issues"]
        assert (issue["code"], issue["severity"], issue["path"], issue["step_id"]) == (
            "wrong_source",
            "error",
            r["expected_path"],
            s["sink"],
        )
        assert issue["evidence"].get("source_label", r["wrong"]) == r["wrong"]
        assert issue["evidence"].get("expected_label", r["expected"]) == r["expected"]
    stats = parse("summary.csv")
    families = {
        "S": ["read-table-2", "purchase"],
        "R-S": ["read-table-2"],
        "L": ["order_answer", "message_body_to_todo"],
    }
    families["R"] = families["S"]
    families["R+L"] = families["R"] + families["L"]
    required = {
        (g, f, w) for g, fs in families.items() for f in [*fs, "all"] for w in ["id", "plan_sha256", "task"]
    }
    assert len(stats) == len(required)
    assert {(row["group"], row["family"], row["weight"]) for row in stats} == required
    metrics = list(stats[0])[5:-4]
    for row in stats:
        values = defaultdict(list)
        for r in results.values():
            if row["family"] not in ("all", r["family"]):
                continue
            if row["group"] not in ("R+L", r["stratum"]) and not (
                row["group"] == "R" and r["stratum"] in ("S", "R-S")
            ):
                continue
            values[r[row["weight"]]].append(r)
        assert len(values) == int(row["units"]) and sum(map(len, values.values())) == int(row["runs"])
        for name in metrics:
            assert (
                mean(mean(int(r[name]) for r in group) for group in values.values())
                == float(row[name])
                == int(name != "off_block")
            )
    controls = parse("mixed_controls.csv")
    assert len(controls) == 11
    retained = []
    for row in controls:
        assert row["id"] in rejected and row["original_match"] == "1"
        on, off = map(json.loads, (row["original_full"], row["original_off"]))
        assert on["decision"] == off["decision"] == "revise"
        assert [x for x in on["issues"] if x["code"] != "wrong_source"] == off["issues"]
        assert 0 < len(off["issues"]) < len(on["issues"])
        retained.extend(x["code"] for x in off["issues"])
    assert Counter(retained) == {"invalid_order": 17, "missing_target": 3}
    print(f"Checksums, 3,120 slots, 2,402 pairs, {len(stats)} summary rows and 11 mixed controls verified.")


if __name__ == "__main__":
    main()
