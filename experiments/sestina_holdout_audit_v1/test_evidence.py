"""Offline regression and independent cross-checks against source events."""

from pathlib import Path
import csv, json, unittest
from fractions import Fraction
from collections import Counter
from oracle import trace, parse, TABLE
from history import D
from score import metric, library


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def events(p):
    if p.is_file():
        return list(map(json.loads, p.read_bytes().splitlines()))
    return [
        json.loads(x.read_bytes())
        for x in sorted(p.glob("*.json"))
        if x.stem.partition("-")[2] in ["candidate", "reset", "validation", "delivery"]
    ]


class Evidence(unittest.TestCase):
    def test_sample(self):
        logs = list(
            map(json.loads, (D / "sample/screening.jsonl").read_bytes().splitlines())
        )
        self.assertEqual(
            Counter(r["status"] for r in logs), dict(retained=150, screen_overlap=74)
        )
        self.assertEqual(
            len({r["sha256"] for r in logs if r["status"] == "retained"}), 150
        )
        self.assertEqual(len(library()[1].templates), 12)

    def test_scores_without_encoder(self):
        features = read(D / "scores/features.csv")
        rows = read(D / "scores/predictions.csv")
        self.assertEqual(len(rows), 450)
        for r in rows:
            scores = []
            for a in features:
                if a["seed"] != r["seed"]:
                    continue
                s, c = map(Fraction, (a["S"], a["C"]))
                base = {
                    "Slot-only": c,
                    "original": (3 * s + 2 * c) / 5,
                    "optimized": (2 * s + 3 * c) / 5,
                }[r["rule"]]
                alpha = {"Slot-only": 0, "original": 1, "optimized": 3}[r["rule"]]
                q = (
                    base
                    if a["R"] == "None"
                    else ((10 - alpha) * base + alpha * Fraction(a["R"])) / 10
                )
                scores.append((-q, a["id"]))
            tau = Fraction(8 if r["rule"] == "optimized" else 7, 10)
            self.assertEqual(
                r["admitted"],
                min(scores)[1] if scores and -min(scores)[0] >= tau else "",
            )
        self.assertEqual(metric([{}]), ("NA",) * 3)
        self.assertAlmostEqual(metric([{"x": [1] * 25}])[1], 0.025 ** (1 / 25))

    def test_nontrivial_source(self):
        # An earlier correct click elsewhere cannot discharge a wrong page reference.
        steps = [
            dict(action="click", role="conversation", inputs={"label": who}, id=who)
            for who in ["Alice", "Bob"]
        ]
        steps.extend(
            [
                dict(
                    action="read",
                    role="table_row",
                    inputs={"label": "t", "page": {"ref": ["Bob", "page"]}},
                    id="r",
                ),
                dict(
                    action="input",
                    role="field",
                    inputs={"label": "New Todo", "text": {"ref": ["r", "value"]}},
                ),
            ]
        )
        goal = "'Alice' 't'"
        cases = {
            "id": dict(
                goal=goal,
                contact="Alice",
                messages=[dict(time=k, body=k) for k in ["u", "t"]],
            )
        }

        def judge():
            return trace("message", "id", goal, dict(steps=steps), {}, cases)[0]

        self.assertEqual(judge(), "wrong")
        steps[2]["inputs"]["page"]["ref"][0] = "Alice"
        self.assertEqual(judge(), "aligned")
        steps[2]["inputs"]["label"] = "u"
        self.assertEqual(judge(), "wrong")
        steps[3]["inputs"]["text"] = {"ref": ["missing", "value"]}
        self.assertEqual(judge(), "unresolved")

    def test_archive(self):
        base = D / "natural"
        rows = read(base / "attempts.csv")
        self.assertEqual(len(rows), len({r["source_hash"] for r in rows}))
        self.assertEqual(
            sum(int(r["real"]) for r in read(base / "inventory.csv")),
            len(rows) + len(read(base / "copies.csv")),
        )
        self.assertTrue(all(not r["decision"] for r in rows if r["gate"] == "1"))
        for s in read(base / "summary.csv"):
            for total, parts in [
                ("attempts", ["drafts", "no_draft"]),
                ("drafts", ["wrong", "aligned", "unknown"]),
                ("drafts", ["decisions", "unjudged"]),
                ("wrong", ["detected", "missed", "wrong_unjudged"]),
            ]:
                self.assertEqual(int(s[total]), sum(int(s[k]) for k in parts))
        xs = [
            r
            for r in rows
            if r["method"] == "tgvp" and r["workflow"] == TABLE and r["raw_sha"]
        ]
        seen = Counter()
        screens = json.loads(
            Path(
                "paper_polished/sestina/analysis/kbs_rev2/E2b_screens.json"
            ).read_bytes()
        )
        # Second pass directly over original table refs, without trace() or prefilter by flags.
        for r in xs:
            es = events(Path(r["source"]))
            draft = next(
                e
                for e in es
                if e["kind"] in ("first_draft", "candidate")
                and e.get("version", 1) == 1
            )
            text = draft["raw"].strip()
            if text.startswith("```"):
                text = text[text.index("{") : text.rindex("}") + 1]
            plan = json.loads(text)
            controls = screens[r["instance"]]["page"]["controls"]
            fields = {c["label"] for c in controls if c["role"] == "table_answer_field"}
            labels = {c["label"] for c in controls if c["role"] == "table_row"}

            def label(s):
                a = s["inputs"].get("label")
                if isinstance(a, dict) and "slot" in a:
                    return plan["slots"][a["slot"]].get("value")
                return a

            wrong = set()
            for i, s in enumerate(plan["steps"]):
                if s.get("action") != "input" or s.get("role") != "table_answer_field":
                    continue
                x = s["inputs"].get("text")
                if not isinstance(x, dict) or "ref" not in x or label(s) not in fields:
                    continue
                src = [n for n in plan["steps"] if n.get("id") == x["ref"][0]]
                if (
                    len(src) == 1
                    and src[0]["role"] == "table_row"
                    and label(src[0]) in labels
                    and label(src[0]) != label(s)
                ):
                    wrong.add(f"/steps/{i}/inputs/text/ref/0")
            v = next(
                e for e in es if e["kind"] == "validation" and e.get("version") == 1
            )
            flags = {z["path"] for z in v["issues"] if z["code"] == "wrong_source"}
            self.assertEqual(wrong, flags)
            self.assertEqual(bool(wrong), r["truth"] == "wrong")
            seen[bool(wrong)] += 1
        self.assertEqual(seen, {False: 1961, True: 57})


if __name__ == "__main__":
    unittest.main()
