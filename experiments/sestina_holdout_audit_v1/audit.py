from pathlib import Path
from collections import Counter
import sys, json
import archive as a
import oracle as o


def main(out):
    screens = a.load(Path("paper_polished/sestina/analysis/kbs_rev2/E2b_screens.json"))
    messages = {
        x["id"]: x for x in a.load(Path("configs/kbs-openapps-e1-12.json"))["starts"]
    }
    rows = []
    edges = []
    for r, raw, goal, screen, v in a.records():
        f, t = r["workflow"], r["instance"]
        if f == o.TABLE and raw:
            assert screen
        if f == o.TABLE and screen:
            assert screen == screens[t]["first_screen_sha256"], r["source"]
        obj, fp, fmt = o.parse(raw)
        truth, ev = o.trace(f, t, goal, obj, screens, messages)
        if not raw:
            truth = "no_draft"
        issues = [z for z in v.get("issues", []) if z["severity"] == "error"]
        flags = [z["path"] for z in issues if z["code"] == "wrong_source"]
        other = [z["code"] for z in issues if z["code"] != "wrong_source"]
        for e in ev:
            path = "/steps/" + str(e["index"]) + "/inputs/text"
            matched = any(x == path or x.startswith(path + "/") for x in flags)
            edges.append(dict(source=r["source"], **e, flag=int(matched)))
        wrong = [e for e in ev if e["status"] == "wrong"]
        missed = sum(
            not any(
                x == f"/steps/{e['index']}/inputs/text"
                or x.startswith(f"/steps/{e['index']}/inputs/text/")
                for x in flags
            )
            for e in wrong
        )
        r.update(
            format=fmt,
            fingerprint=fp,
            truth=truth,
            states="|".join(e["status"] for e in ev),
            wrong_edges=len(wrong),
            decision=v.get("decision", ""),
            flags=len(flags),
            missed_edges=missed if v else "",
            other_errors="|".join(other),
            errors=len(issues),
            mixed=int(bool(flags and other)),
            outcome=("no_decision" if not v else "miss" if missed else "detected")
            if wrong
            else "",
        )
        rows.append(r)
    out.mkdir()
    a.save(out / "attempts.csv", rows)
    a.save(out / "edges.csv", edges)
    a.save(out / "inventory.csv", a.inventory)
    a.save(out / "copies.csv", a.aliases)
    a.save(
        out / "findings.csv",
        [
            r
            for r in rows
            if r["flags"] or r["wrong_edges"] or "literal_other_value" in r["states"]
        ],
    )
    (out / "inputs.json").write_text(
        json.dumps(a.files, sort_keys=True, indent=1) + "\n"
    )
    print(len(rows), len(edges), len(a.aliases))
    print(
        Counter(
            (r["workflow"], r["truth"], r["outcome"])
            for r in rows
            if r["flags"] or r["wrong_edges"]
        )
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
