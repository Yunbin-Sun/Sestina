"""Disjoint draft-level judgments, plus counts of unique tasks and canonical drafts."""

from collections import defaultdict, Counter
import sys, csv
from pathlib import Path
from archive import save
from oracle import CORE


def group(rows, keys):
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in keys)].append(r)
    for k, v in sorted(groups.items()):
        yield dict(zip(keys, k)), v


def stats(rr):
    drafts = [r for r in rr if r["raw_sha"]]
    decided = [r for r in drafts if r["decision"]]
    wrong = [r for r in drafts if r["truth"] == "wrong"]
    known = [r for r in drafts if r["truth"] in ("wrong", "aligned")]
    unknown = [r for r in drafts if r["truth"] not in ("wrong", "aligned")]

    def distinct(a, k):
        return len({r[k] for r in a})

    return dict(
        attempts=len(rr),
        no_draft=len(rr) - len(drafts),
        drafts=len(drafts),
        model_drafts=sum(r["origin"] == "model" for r in drafts),
        template_drafts=sum(r["origin"] == "template" for r in drafts),
        gate_failed=sum(int(r["gate"]) for r in drafts),
        decisions=len(decided),
        unjudged=len(drafts) - len(decided),
        undelivered_drafts=sum(r["delivered"] == "0" for r in drafts),
        multiple_errors=sum(int(r["errors"]) > 1 for r in drafts),
        no_flag_decisions=sum(r["flags"] == "0" for r in decided),
        flagged=sum(r["flags"] != "0" for r in drafts),
        flag_aligned=sum(r["flags"] != "0" and r["truth"] == "aligned" for r in drafts),
        aligned=len(known) - len(wrong),
        unknown=len(unknown),
        partial=sum(r["truth"] == "partial" for r in unknown),
        unknown_with_decision=sum(bool(r["decision"]) for r in unknown),
        unknown_unflagged_decisions=sum(
            bool(r["decision"]) and not int(r["flags"]) for r in unknown
        ),
        known_decided=sum(bool(r["decision"]) for r in known),
        wrong=len(wrong),
        wrong_mixed=sum(int(r["mixed"]) for r in wrong),
        wrong_multiple_errors=sum(int(r["errors"]) > 1 for r in wrong),
        wrong_undelivered=sum(r["delivered"] == "0" for r in wrong),
        detected=sum(r["outcome"] == "detected" for r in wrong),
        missed=sum(r["outcome"] == "miss" for r in wrong),
        wrong_unjudged=sum(not r["decision"] for r in wrong),
        wrong_inputs=sum(int(r["wrong_edges"]) for r in wrong),
        missed_inputs=sum(int(r["missed_edges"] or 0) for r in wrong),
        instances=distinct(rr, "instance"),
        draft_instances=distinct(drafts, "instance"),
        known_instances=distinct(known, "instance"),
        wrong_instances=distinct(wrong, "instance"),
        canonical=distinct(drafts, "fingerprint"),
        known_canonical=distinct(known, "fingerprint"),
        wrong_canonical=distinct(wrong, "fingerprint"),
        wrong_raw=distinct(wrong, "raw_sha"),
        wrong_instance_draft=len({(r["instance"], r["fingerprint"]) for r in wrong}),
    )


def run(out):
    with (out / "attempts.csv").open() as f:
        rows = list(csv.DictReader(f))
    save(
        out / "coverage.csv",
        [
            dict(
                **k,
                attempts=len(v),
                drafts=sum(bool(r["raw_sha"]) for r in v),
                decisions=sum(bool(r["decision"]) for r in v),
                flags=sum(int(r["flags"]) > 0 for r in v),
            )
            for k, v in group(
                rows, ["panel", "workflow", "method", "model", "effort", "truth"]
            )
        ],
    )
    transfer = [r for r in rows if r["workflow"] in CORE]
    sestina = [r for r in transfer if r["method"] in ("tgvp", "A")]
    formal = [
        r
        for r in sestina
        if r["panel"] in ["main", "replication", "original", "extension"]
    ]
    linked = [r for r in formal if r["panel"] != "main" or r["temperature"] == "0.7"]
    assert len(formal) == 3240 and len(linked) == 3120
    scopes = {
        "formal": formal,
        "historical": sestina,
        "matched_3120": linked,
        "all_arms": transfer,
        "other_arms": [r for r in transfer if r["method"] not in ("tgvp", "A")],
    }
    save(
        out / "summary.csv",
        [
            dict(scope=name, workflow=k, **stats(rr))
            for name, items in scopes.items()
            for k in ["all", *CORE]
            if (rr := [r for r in items if k in ["all", r["workflow"]]])
        ],
    )
    for filename, keys in [
        ("models", ["workflow", "model", "effort"]),
        ("instances", ["workflow", "instance"]),
        ("panels", ["workflow", "panel", "method", "model", "effort", "temperature"]),
        ("drafts", ["workflow", "fingerprint"]),
    ]:
        save(
            out / (filename + ".csv"),
            [
                dict(scope=name, **k, **stats(v))
                for name, items in scopes.items()
                for k, v in group(items, keys)
                if k.get("fingerprint", True)
            ],
        )
    save(
        out / "unresolved.csv",
        [
            dict(**k, n=len(v))
            for k, v in group(
                [r for r in sestina if r["truth"] not in ("wrong", "aligned")],
                [
                    "workflow",
                    "panel",
                    "model",
                    "effort",
                    "truth",
                    "states",
                    "decision",
                    "flags",
                ],
            )
        ],
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
