"""Cross-check additional D3 selections, whole registries and each retained public screen."""

from pathlib import Path
import json, hashlib
from history import D, family
from sample import verify


def run():
    verify(D / "FROZEN.sha256", D)
    verify(D / "sample/SAMPLE.sha256", D / "sample")
    hist = json.loads((D / "history.json").read_bytes())
    for name, h in hist["files"].items():
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == h
    old = hist["starts"]
    known = {(t, s) for t, s, h, p in old if h}
    assert known == {(t, s) for t, s, h, p in old}
    screens = {(family(t), h) for t, s, h, p in old if h}
    more = {}
    for p in sorted(Path("runs").rglob("selection.json")):
        b = p.read_bytes()
        x = json.loads(b)
        if isinstance(x, dict) and "rows" in x:
            more[str(p)] = hashlib.sha256(b).hexdigest()
            for r in x["rows"]:
                if r.get("first_screen_sha256"):
                    known.add((r["task"], r["seed"]))
                    screens.add((family(r["task"]), r["first_screen_sha256"]))
    accepted = []
    for r in map(json.loads, (D / "sample/screening.jsonl").read_text().splitlines()):
        t, s, h = r["task"], r["seed"], r.get("sha256")
        if r["status"] == "retained":
            assert (t, s) not in known and (family(t), h) not in screens
            screens.add((family(t), h))
            known.add((t, s))
            accepted.append((t, s, h))
        else:
            assert r["status"] == "screen_overlap" and (family(t), h) in screens
    assert accepted == [
        (r["task"], r["seed"], r["sha256"])
        for r in json.loads((D / "sample/pages.json").read_bytes())
    ]
    print(len(hist["files"]), len(more), len(accepted))


if __name__ == "__main__":
    run()
