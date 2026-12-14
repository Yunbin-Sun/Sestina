"""计划候选的公共接口与离线检查命令。"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from .plan_dsl import (
    ACTION_SPECS,
    CASE_SOURCE,
    DSL_VERSION,
    PAGE_FIELDS,
    CandidateError,
    CandidateIssue,
    CandidatePlan,
    JSONValue,
    parse_candidate,
)
from .plan_graph import GRAPH_VERSION, StructureGraph, encode_graph, graph_version_for_dsl, structure_class

__all__ = [
    "ACTION_SPECS",
    "CASE_SOURCE",
    "DSL_VERSION",
    "GRAPH_VERSION",
    "PAGE_FIELDS",
    "CandidateIssue",
    "CandidatePlan",
    "EncodedCandidate",
    "StructureGraph",
    "encode_candidate",
]


@dataclass(frozen=True, slots=True)
class EncodedCandidate:
    raw: str
    dsl_version: str
    graph_version: str = GRAPH_VERSION
    metadata: dict[str, JSONValue] | None = None
    candidate: CandidatePlan | None = None
    graph: StructureGraph | None = None
    structure_class: str | None = None
    issue: CandidateIssue | None = None


def encode_candidate(
    raw: str,
    *,
    dsl_version: str,
    metadata: dict[str, JSONValue] | None = None,
    classify: bool = True,
) -> EncodedCandidate:
    """解析候选、提取结构证据，可将同构编号留给终局后的统计。"""
    candidate = None
    try:
        candidate = parse_candidate(raw, dsl_version)
        graph = encode_graph(candidate)
    except CandidateError as error:
        return EncodedCandidate(raw, dsl_version, graph_version=graph_version_for_dsl(dsl_version),
                                metadata=metadata, candidate=candidate, issue=error.issue)
    return EncodedCandidate(
        raw,
        dsl_version,
        graph_version=graph.version,
        metadata=metadata,
        candidate=candidate,
        graph=graph,
        structure_class=structure_class(graph) if classify else None,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", metavar="CANDIDATE.json", type=Path, nargs="+")
    args = parser.parse_args()

    results = []
    for path in args.paths:
        try:
            raw = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeError) as error:
            parser.error(f"{path}: {error}")
        result = encode_candidate(raw, dsl_version=DSL_VERSION)
        results.append({"file": str(path), **asdict(result)})
    json.dump(results, sys.stdout, indent=2, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
