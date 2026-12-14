"""带标签有向多重图的精确规范化。"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from functools import cache

Edge = tuple[int, int, tuple]
Partition = tuple[tuple[int, ...], ...]


def json_key(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def canonical_bytes(labels: list[tuple], edges: list[Edge]) -> bytes:
    node_labels = tuple(map(json_key, labels))
    arcs = [(source, target, json_key(label)) for source, target, label in edges]
    incoming: list[Counter[tuple[int, str]]] = [Counter() for _ in labels]
    outgoing: list[Counter[tuple[int, str]]] = [Counter() for _ in labels]
    for source, target, label in arcs:
        outgoing[source][target, label] += 1
        incoming[target][source, label] += 1

    groups: dict[str, list[int]] = defaultdict(list)
    for node, label in enumerate(node_labels):
        groups[label].append(node)
    initial = tuple(tuple(groups[label]) for label in sorted(groups))

    def refine(partition: Partition) -> Partition:
        while True:
            colors = {node: color for color, cell in enumerate(partition) for node in cell}
            refined = []
            for cell in partition:
                if len(cell) == 1:
                    refined.append(cell)
                    continue
                by_profile = defaultdict(list)
                for node in cell:
                    profile = tuple(
                        tuple(sorted((colors[neighbor], label) for neighbor, label in adjacency.elements()))
                        for adjacency in (incoming[node], outgoing[node])
                    )
                    by_profile[profile].append(node)
                refined.extend(tuple(by_profile[key]) for key in sorted(by_profile))
            if len(refined) == len(partition):
                return partition
            partition = tuple(refined)

    @cache
    def interchangeable(left: int, right: int) -> bool:
        # 只剪掉两点互换后连方向、标签及重数都相同的搜索分支。
        swap = {left: right, right: left}
        return all(
            Counter({(swap.get(neighbor, neighbor), label): count
                     for (neighbor, label), count in adjacency[left].items()}) == adjacency[right]
            for adjacency in (incoming, outgoing)
        )

    def search(partition: Partition) -> bytes:
        partition = refine(partition)
        for index, cell in enumerate(partition):
            if len(cell) == 1:
                continue
            seen = []
            best = None
            for node in cell:
                if any(interchangeable(other, node) for other in seen):
                    continue
                seen.append(node)
                rest = tuple(other for other in cell if other != node)
                candidate = search((*partition[:index], (node,), rest, *partition[index + 1:]))
                if best is None or candidate < best:
                    best = candidate
            assert best is not None
            return best

        order = [node for (node,) in partition]
        position = {node: index for index, node in enumerate(order)}
        return json_key([
            [node_labels[node] for node in order],
            sorted((position[source], position[target], label) for source, target, label in arcs),
        ]).encode("utf-8")

    return search(initial)
