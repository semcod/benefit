"""Who uses whom, how sure we are, and how far a change travels."""

from __future__ import annotations

import heapq
from collections import defaultdict
from dataclasses import dataclass, field

from .fleet import Fleet, normalize, public_modules, requirement_name

BOTH, IMPORTED, DECLARED = "declared+imported", "imported", "declared"


@dataclass
class Graph:
    # provider -> consumer -> evidence
    consumers: dict[str, dict[str, str]] = field(default_factory=dict)
    # package names claimed by several projects, reported instead of silently guessed
    ambiguous: dict[str, list[str]] = field(default_factory=dict)

    def reach(self, provider: str, edge_weight: dict[str, float], decay: float) -> dict[str, float]:
        """Best-path strength of every direct and transitive consumer.

        A direct consumer contributes its edge weight; every further hop multiplies by `decay`.
        """
        best: dict[str, float] = {}
        queue = [(-1.0, provider)]
        while queue:
            strength, node = heapq.heappop(queue)
            if node in best:
                continue
            best[node] = -strength
            hop = 1.0 if node == provider else decay
            for consumer, evidence in self.consumers.get(node, {}).items():
                if consumer not in best and (weight := edge_weight[evidence]) > 0:
                    heapq.heappush(queue, (strength * hop * weight, consumer))
        del best[provider]
        return best


def _pick(owners: list[str], consumer: str) -> str:
    organization = consumer.split("/")[0]
    return next((owner for owner in owners if owner.split("/")[0] == organization), owners[0])


def build_graph(fleet: Fleet) -> Graph:
    by_name: dict[str, list[str]] = defaultdict(list)
    by_module: dict[str, list[str]] = defaultdict(list)
    for project in sorted(fleet.projects.values(), key=lambda p: p.id):
        if not project.name:
            continue
        name = normalize(project.name)
        by_name[name].append(project.id)
        for module in public_modules(project):
            if module == name.replace("-", "_"):
                by_module[module].insert(0, project.id)  # the full name beats a name without its prefix
            else:
                by_module[module].append(project.id)

    evidence: dict[tuple[str, str], set[str]] = defaultdict(set)
    ambiguous: dict[str, list[str]] = {}
    for consumer in fleet.projects.values():
        for requirement in consumer.dependencies:
            name = requirement_name(requirement)
            owners = by_name.get(name or "", [])
            if not owners or consumer.id in owners:
                continue
            if len(owners) > 1:
                ambiguous[name] = owners
            evidence[_pick(owners, consumer.id), consumer.id].add(DECLARED)
        for module in fleet.imports.get(consumer.id, ()):
            owners = by_module.get(module, [])
            # A project that carries its own copy of the module is not a consumer of the library.
            if not owners or consumer.id in owners or module in fleet.modules.get(consumer.id, ()):
                continue
            if len(owners) > 1:
                ambiguous[module] = owners
            evidence[_pick(owners, consumer.id), consumer.id].add(IMPORTED)

    consumers: dict[str, dict[str, str]] = defaultdict(dict)
    for (provider, consumer), kinds in sorted(evidence.items()):
        consumers[provider][consumer] = BOTH if len(kinds) == 2 else next(iter(kinds))
    return Graph(dict(consumers), ambiguous)
