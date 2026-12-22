"""The scoring model. Every number that expresses an opinion lives in Weights."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from .fleet import Fleet
from .graph import BOTH, DECLARED, IMPORTED, Graph
from .tasks import Task


@dataclass(frozen=True)
class Weights:
    edge: dict[str, float] = field(default_factory=lambda: {BOTH: 1.0, IMPORTED: 0.8, DECLARED: 0.4})
    decay: float = 0.5
    priority: dict[str, float] = field(
        default_factory=lambda: {"critical": 4.0, "high": 3.0, "normal": 2.0, "low": 1.0})
    # Value of starting now: blocked work cannot start, work in progress is already being done.
    status: dict[str, float] = field(
        default_factory=lambda: {"open": 1.0, "blocked": 0.5, "in_progress": 0.5, "review": 0.3, "failed": 0.8})
    size: dict[str, float] = field(
        default_factory=lambda: {"XS": 0.7, "S": 1.0, "M": 1.5, "L": 2.5, "XL": 4.0})
    unknown_size: float = 1.5
    generated: float = 0.25
    per_blocked_task: float = 0.25
    # A ticket nobody touched for this long is worth half: old alerts and demo entries keep "critical" forever.
    half_life_days: float = 90.0
    undated: float = 0.5


@dataclass(frozen=True)
class ProjectScore:
    id: str
    score: float  # 0..100, relative to the best project of this fleet
    reach: float
    direct: int
    transitive: int
    evidence: dict[str, int]
    stability: float = 0.0  # share of alternative weightings that keep the project in the same top N


@dataclass(frozen=True)
class TaskScore:
    task: Task
    score: float
    project_score: float


def _reach_table(graph: Graph, weights: Weights) -> dict[str, dict[str, float]]:
    return {p: graph.reach(p, weights.edge, weights.decay) for p in graph.consumers}


def variants(weights: Weights) -> list[Weights]:
    """Reasonable people would pick other numbers; these are the ones the ranking must survive."""
    edges = [
        weights.edge,
        {BOTH: 1.0, IMPORTED: 1.0, DECLARED: 1.0},
        {BOTH: 1.0, IMPORTED: 0.8, DECLARED: 0.1},
        {BOTH: 1.0, IMPORTED: 0.4, DECLARED: 0.8},
    ]
    return [replace(weights, edge=e, decay=d) for e in edges for d in (0.0, 0.25, 0.5, 0.75)]


def rank_projects(fleet: Fleet, graph: Graph, weights: Weights = Weights(), top: int = 20) -> list[ProjectScore]:
    table = _reach_table(graph, weights)
    totals = {p: sum(r.values()) for p, r in table.items()}
    ceiling = math.log1p(max(totals.values(), default=0.0)) or 1.0

    kept: dict[str, int] = dict.fromkeys(totals, 0)
    alternatives = variants(weights)
    for variant in alternatives:
        sums = {p: sum(r.values()) for p, r in _reach_table(graph, variant).items()}
        for project in sorted(sums, key=lambda p: (-sums[p], p))[:top]:
            kept[project] += 1

    scores = []
    for project, total in totals.items():
        evidence = list(graph.consumers[project].values())
        scores.append(ProjectScore(
            id=project,
            # Log scale: the first ten consumers matter more than the difference between 80 and 90.
            score=round(100 * math.log1p(total) / ceiling, 1),
            reach=round(total, 2),
            direct=len(evidence),
            transitive=len(table[project]) - len(evidence),
            evidence={kind: evidence.count(kind) for kind in (BOTH, IMPORTED, DECLARED)},
            stability=round(kept[project] / len(alternatives), 2),
        ))
    return sorted(scores, key=lambda s: (-s.reach, s.id))


def freshness(updated_at: str, now: datetime, weights: Weights = Weights()) -> float:
    try:
        updated = datetime.fromisoformat(updated_at)
    except ValueError:
        return weights.undated
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    return 0.5 ** (max((now - updated).total_seconds(), 0) / 86400 / weights.half_life_days)


def score_task(task: Task, project_score: float, weights: Weights = Weights(), now: datetime | None = None) -> float:
    value = project_score * weights.priority.get(task.priority, weights.priority["normal"])
    value *= weights.status.get(task.status, 1.0)
    value *= 1 + weights.per_blocked_task * task.blocks
    value *= freshness(task.updated_at, now or datetime.now(UTC), weights)
    if task.generated:
        value *= weights.generated
    return round(value / weights.size.get(task.size or "", weights.unknown_size), 1)


def rank_tasks(tasks: Iterable[Task], projects: Iterable[ProjectScore], weights: Weights = Weights(),
               now: datetime | None = None) -> list[TaskScore]:
    """Tasks of projects nobody depends on score 0: they may matter, but not to other libraries."""
    by_id = {p.id: p.score for p in projects}
    now = now or datetime.now(UTC)
    ranked = []
    for task in tasks:
        base = by_id.get(task.project, 0.0)
        ranked.append(TaskScore(task, score_task(task, base, weights, now), base))
    return sorted(ranked, key=lambda s: (-s.score, s.task.project, s.task.id))
