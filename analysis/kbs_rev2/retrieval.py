"""Score-only experiment. Competitors are descriptors, never executable templates."""

import json
import os
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

from stats_io import D, get, group, save

from tgvp import template_retrieval as tr
from tgvp.miniwob_env import Control, PageView, PointerControl, catalog_screen
from tgvp.native_task_catalog import screen_sha256
from tgvp.template_planning import RequiredSlot, Template, understand_task


def libraries():
    lib = tr.load_library(D / "E2b_frozen.json")
    assert (
        lib.sha256 == "5ea2448b99f8db32338446b671e7408b3bb75bf0991d57322bf3b6e2c55f10b9"
    )
    extra = []
    for x in get("E2b_competitors.json"):
        t = Template(
            x["id"],
            "probe1",
            x["intent"],
            x["description"],
            tuple(RequiredSlot(k, v) for k, v in x["slots"].items()),
            tuple(x["capabilities"]),
            x["output"],
            (),
            None,
            None,
        )
        extra.append(tr.LibraryTemplate(t, (), ""))
    return lib, replace(lib, templates=lib.templates + tuple(extra))


def features(out, model_dir):
    lib, large = libraries()
    if model_dir:
        os.environ.update(
            HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false"
        )
        import torch

        torch.set_num_threads(1)
        model = tr.MiniLMSemantic(Path(model_dir), lib)
        texts = tuple(
            t.template.description for t in large.templates[len(lib.templates) :]
        )
        model.embeddings.update(zip(texts, model._embeddings(texts), strict=True))
        cache = {}
    else:
        cache = get("E2b_semantics.json")
    records = []
    cases = []
    screens = get("E2b_screens.json")
    assert [
        sum(c in x["cohorts"] for x in screens.values())
        for c in ["main", "replication", "extension"]
    ] == [60, 12, 40]
    for key, x in screens.items():
        p = x["page"]
        page = PageView(
            0,
            p["instruction"],
            tuple(
                PointerControl(**(c | {"center": tuple(c["center"])}))
                if "center" in c
                else Control(**c)
                for c in p["controls"]
            ),
        )
        assert (
            screen_sha256(catalog_screen(x["task"], page)) == x["first_screen_sha256"]
        )
        context = understand_task(page)

        def semantic(g, candidates, key=key):
            if model_dir:
                cache[key] = [str(v) for v in model(g, candidates)]
            return tuple(map(F, cache[key]))

        scores = tr.score_candidates(context, large, semantic)
        orig = tuple(
            s
            for s in scores.candidates
            if s.template_id in {e.template.id for e in lib.templates}
        )
        gold = {
            "click-checkboxes-large": "checkbox-select-and-submit",
            "use-spinner": "adjust-spinner-and-submit",
        }.get(x["task"])
        frozen = tr.accepted_candidate(
            tr.rank_candidates(replace(scores, candidates=orig), F(1, 10)), F(7, 10)
        )
        assert (frozen.template_id if frozen else None) == gold
        if frozen:
            entry = next(e for e in lib.templates if e.template.id == gold)
            assert tr._instantiate(entry, context)[0] is not None
        cases.append((key, gold, orig, scores.candidates))
        for s in scores.candidates or (None,):
            records.append(
                {
                    "instance": key,
                    "cohorts": "|".join(x["cohorts"]),
                    "gold": gold or "fallback",
                    "intent": scores.intent,
                    "candidate": s.template_id if s else "",
                    "frozen": int(s in orig),
                    "S": float(s.semantic) if s else "",
                    "C": float(s.slot) if s else "",
                    "R": float(s.structure) if s else "",
                    "requirements": "|".join(scores.required_capabilities),
                }
            )
    assert len(cases) == 86 and sum(bool(c[1]) for c in cases) == 50
    save(out, "E2b_features", records)
    (out / "E2b_semantics.json").write_text(
        json.dumps(cache, sort_keys=True, indent=2) + "\n"
    )
    return cases


def run(out, model_dir=None):
    cases = features(out, model_dir)
    rows = []
    tops = []
    summ = []
    for library in ["frozen", "expanded"]:
        for scorer in ["S_only", "C_only", "B_only", "Full"]:
            for w in (
                [10] if scorer == "S_only" else [0] if scorer == "C_only" else [4, 6, 8]
            ):
                for alpha in [0, 1, 2, 3] if scorer == "Full" else [0]:

                    def score(s, w=w, alpha=alpha):
                        base = (w * s.semantic + (10 - w) * s.slot) / 10
                        return (
                            base
                            if s.structure is None
                            else ((10 - alpha) * base + alpha * s.structure) / 10
                        )

                    results = []
                    for key, gold, orig, large in cases:
                        pool = large if library == "expanded" else orig
                        ranked = sorted(pool, key=lambda s: (-score(s), s.template_id))
                        sel = ranked[0].template_id if ranked else None
                        val = score(ranked[0]) if ranked else F(-1)
                        tie = len(ranked) > 1 and score(ranked[1]) == val
                        results.append((gold, sel, val, len(pool), tie))
                        if (scorer in ("S_only", "C_only") or w == 6) and alpha == int(
                            scorer == "Full"
                        ):
                            tops.append(
                                {
                                    "library": library,
                                    "scorer": scorer,
                                    "instance": key,
                                    "gold": gold or "fallback",
                                    "candidates": len(pool),
                                    "top": sel,
                                    "score": float(val) if sel else "",
                                    "tie": int(tie),
                                    "admitted": sel if val >= F(7, 10) else "fallback",
                                }
                            )
                    for tau in range(50, 91, 5):
                        thr = F(tau, 100)
                        hit = sum(
                            bool(g and g == s and v >= thr) for g, s, v, n, t in results
                        )
                        fp = sum(not g and v >= thr for g, s, v, n, t in results)
                        compete = [
                            (g, s, t) for g, s, v, n, t in results if g and n > 1
                        ]
                        correct = sum(g == s for g, s, t in compete)
                        rows.append(
                            {
                                "library": library,
                                "scorer": scorer,
                                "wS": w / 10,
                                "wC": 1 - w / 10 if w != 8 else 0.2,
                                "alpha": alpha / 10,
                                "tau": tau / 100,
                                "covered": 50,
                                "hits": hit,
                                "top1": hit / 50,
                                "uncovered": 36,
                                "rejected": 36 - fp,
                                "rejection": 1 - fp / 36,
                                "false_admit": fp,
                                "false_rate": fp / 36,
                                "competing": len(compete),
                                "ordered": correct,
                                "ranking": correct / len(compete) if compete else "",
                                "ties": sum(t for g, s, t in compete),
                                "strict_wins": sum(
                                    g == s and not t for g, s, t in compete
                                ),
                                "balanced": (hit / 50 + 1 - fp / 36) / 2,
                            }
                        )
    for (library, scorer), rr in group(rows, "library", "scorer").items():
        default = [
            x
            for x in rr
            if (scorer in ("S_only", "C_only") or x["wS"] == 0.6)
            and x["alpha"] == (0.1 if scorer == "Full" else 0)
        ]
        for selection, subset in [
            ("default", [r for r in default if r["tau"] == 0.7]),
            ("best_tau", default),
            ("grid_best", rr),
        ]:
            best = max(r["balanced"] for r in subset)
            for r in subset:
                if r["balanced"] == best:
                    summ.append(dict(selection=selection, **r))
    save(out, "E2b_top", tops)
    save(out, "E2b_grid", rows)
    save(out, "E2b_summary", summ)


if __name__ == "__main__":
    run(D, os.environ.get("MINILM_PATH"))
