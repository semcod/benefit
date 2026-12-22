"""Decide which kind of executor fits a task, using fixed rules and no model."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .tasks import Task


@dataclass(frozen=True)
class Rule:
    route: str
    pattern: str
    command: str
    reason: str


@dataclass(frozen=True)
class Route:
    route: str
    command: str
    reason: str


# The first matching rule wins. A route is a first attempt, not proof that the tool can finish the task.
RULES: tuple[Rule, ...] = (
    Rule("tool", r"\b((unused|sorted)[- ]imports?|import[- ]order|sort imports|"
                 r"fix (all )?(ruff|lint|linter|formatting) (errors?|issues?|warnings?|findings?))\b",
         "ruff check --select F401,I --fix", "a linter can apply this change by itself"),
    Rule("tool", r"\b(publish|release|upload)\b.{0,60}\b(to |on )(pypi|npm)\b",
         "goal --dry-run -a", "the release tool plans every step; a person approves the upload"),
    Rule("refactor", r"\b(cyclomatic complexity|reduce complexity|high cc|long function|split (the )?function|"
                     r"high-cc methods?|god function|simplify (one |the )?.{0,30}function|extract (a |the )?(helper|function|method)s?)\b",
         "python -m gitev.slm plan", "one function changes shape and must keep its behaviour, which can be compared"),
)
BATCH_PROJECTS = 5
AGENT = Route("agent", "", "no fixed rule covers it, so it needs a coding agent or a person")


def _shape(title: str) -> str:
    """The title without leading [tags] and numbers, which differ between copies of one job."""
    return re.sub(r"\d+", "#", " ".join(re.sub(r"^\s*(\[[^\]]*\]\s*)+", "", title).lower().split()))


def spread(tasks: Iterable[Task]) -> dict[str, int]:
    """In how many projects the same job is waiting."""
    projects: dict[str, set[str]] = defaultdict(set)
    for task in tasks:
        projects[_shape(task.title)].add(task.project)
    return {shape: len(found) for shape, found in projects.items()}


def route(task: Task, seen: Mapping[str, int] | None = None, rules: Sequence[Rule] = RULES) -> Route:
    for rule in rules:
        if re.search(rule.pattern, task.title, re.IGNORECASE):
            return Route(rule.route, rule.command, rule.reason)
    copies = (seen or {}).get(_shape(task.title), 0)
    if copies >= BATCH_PROJECTS:
        return Route("batch", "", f"the same job waits in {copies} projects: solve it once, then apply it with a script")
    return AGENT


def task_key(task: Task) -> str:
    """The same for every copy of a task, so a queue can tell that it already has it."""
    title = re.sub(r"\d+", "#", " ".join(task.title.lower().split()))
    return hashlib.sha256(f"{task.project}\0{title}".encode()).hexdigest()[:16]
