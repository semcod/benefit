"""Load open tickets from Planfile and collapse the repeated ones."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .fleet import Project

FINISHED = {"done", "closed", "completed", "canceled", "cancelled"}
_PRIORITY = {"p0": "critical", "p1": "high", "p2": "normal", "p3": "low", "medium": "normal", "urgent": "critical"}
_SCANNER = re.compile(r"scan|discovery|code2llm|analy[sz]er", re.IGNORECASE)
_SCANNER_TITLE = re.compile(
    r"^(address code smell|reduce cyclomatic complexity|resolve \d+ todo|consolidate duplicate|"
    r"repair vallm validation|code2llm refactor|fix package import path)", re.IGNORECASE)
_COMPLEXITY = re.compile(r"Complexity:\s*`?(XS|S|M|L|XL)\b")


@dataclass
class Task:
    project: str
    id: str
    title: str
    status: str = "open"
    priority: str = "normal"
    size: str | None = None
    generated: bool = False
    blocks: int = 0
    copies: int = 1
    updated_at: str = ""
    url: str = ""
    ids: list[str] = field(default_factory=list)


def _read_sprint(path: Path) -> dict:
    """Prefer Planfile's JSON mirror, but only while it matches the YAML it was made from."""
    mirror = path.with_name(path.name + ".fast.json")
    try:
        cached = json.loads(mirror.read_text())
        if cached.get("yaml_mtime_ns") == path.stat().st_mtime_ns:
            return cached["data"]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    return yaml.load(path.read_text(), Loader=loader) or {}


def parse_ticket(project: str, raw: dict) -> Task:
    title = str(raw.get("name") or raw.get("title") or raw.get("id"))
    priority = str(raw.get("priority") or "normal").lower()
    source = raw.get("source")
    tool = str(source.get("tool", "")) if isinstance(source, dict) else str(source or "")
    size = _COMPLEXITY.search(str(raw.get("description") or ""))
    sync = raw.get("sync")
    github = sync.get("github") if isinstance(sync, dict) else None
    return Task(
        project=project,
        id=str(raw.get("id")),
        title=title,
        status=str(raw.get("status") or "open").lower(),
        priority=_PRIORITY.get(priority, priority),
        size=size[1] if size else None,
        generated=bool(_SCANNER.search(tool) or _SCANNER_TITLE.match(title)),
        blocks=len(raw.get("blocks") or ()),
        updated_at=str(raw.get("updated_at") or raw.get("created_at") or ""),
        url=(github.get("url") or "") if isinstance(github, dict) else "",
    )


def load_project_tasks(project: Project) -> tuple[list[Task], list[str]]:
    """All distinct unfinished tickets of one project, and the files that could not be read."""
    latest: dict[str, Task] = {}
    errors: list[str] = []
    for path in sorted((Path(project.path) / ".planfile/sprints").glob("*.yaml")):
        try:
            data = _read_sprint(path)
            sprint = data.get("sprint") or data
            tickets = sprint.get("tickets") or {}
            rows = tickets.values() if isinstance(tickets, dict) else tickets
            parsed = [parse_ticket(project.id, row) for row in rows if isinstance(row, dict)]
        except (OSError, ValueError, AttributeError, yaml.YAMLError) as exc:
            errors.append(f"{path}: {type(exc).__name__}")
            continue
        for task in parsed:
            # The same ticket can sit in several sprint files; the newest record wins, whatever its status.
            if task.id not in latest or task.updated_at >= latest[task.id].updated_at:
                latest[task.id] = task
    return collapse(t for t in latest.values() if t.status not in FINISHED), errors


def collapse(tasks: Iterable[Task]) -> list[Task]:
    """Merge tickets of one project whose titles differ only in numbers."""
    groups: dict[tuple[str, str], list[Task]] = {}
    for task in tasks:
        key = re.sub(r"\d+", "#", " ".join(task.title.lower().split()))
        groups.setdefault((task.project, key), []).append(task)
    result = []
    for group in groups.values():
        keep = max(group, key=lambda t: (t.status != "blocked", t.updated_at))
        keep.copies, keep.ids = len(group), [t.id for t in group]
        result.append(keep)
    return result


def load_tasks(projects: Iterable[Project]) -> tuple[list[Task], list[str]]:
    tasks: list[Task] = []
    errors: list[str] = []
    for project in projects:
        found, failed = load_project_tasks(project)
        tasks += found
        errors += failed
    return tasks, errors
