"""Cross-check source-only counts, pair coverage, and alarm location on saved drafts."""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path

D = Path(__file__).resolve().parent


def rows(name):
    with (D / name).open() as f:
        return list(csv.DictReader(f))


def read(name):
    return json.loads((D / name).read_bytes())


def audit():
    truth = {r["tag"]: r for r in read("assessment/truth.json")}
    checks = {r["tag"]: r for r in read("assessment/diagnostics.json") if r["mode"] == "full"}
    details = {r["tag"]: r for r in rows("additional/details.csv") if r["mode"] == "full"}
    assert set(truth) == set(checks) == set(details) and len(truth) == 60
    for ext in ("response", "request"):
        assert {p.name.split(".")[0] for p in (D / "local").glob("*." + ext + ".json")} == set(truth)
    assert len({r["prompt_sha"] for r in rows("assessment/cases.csv")}) == 30
    pairs = defaultdict(list)
    for tag, row in details.items():
        reply = read("local/" + tag + ".response.json")
        assert reply["done_reason"] == "stop"
        raw = json.loads(reply["message"]["content"])
        edges = truth[tag]["bindings"]
        pairs[tag.rsplit("-", 1)[0]].append(row)
        flags = {int(v["path"].split("/")[2]) for v in checks[tag]["issues"]
                 if v["code"] == "wrong_source" and v["severity"] == "error"}
        assert bool(flags) == bool(int(row["alarm"]))
        if row["identity"] == "aligned":
            assert all(e["status"] in ("aligned", "transformed") for e in edges)
            for e in edges:
                src, sink = raw["steps"][e["read"]], raw["steps"][e["sink"]]
                assert src["save_as"] == sink["text"]["from"]
                assert src["label"] == e["expected"]
                assert (e["sink"] in flags) == bool(sink["text"].get("prefix"))
            assert flags == {e["sink"] for e in edges if e["status"] == "transformed"}
    assert len(pairs) == 30 and all(len(v) == 2 for v in pairs.values())
    for f in ["Checkout", "Order", "Message", "all"]:
        group = [v for v in pairs.values() if f in ("all", v[0]["workflow"])]
        for key in ("identity", "exact"):
            counts = Counter(sum(r[key] == "aligned" for r in v) for v in group)
            print(f, key, "instances with 0, 1, 2 aligned drafts", *(counts[i] for i in range(3)))


if __name__ == "__main__":
    audit()
