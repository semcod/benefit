"""Markdown report."""

from __future__ import annotations

from .fleet import Fleet
from .graph import BOTH, DECLARED, IMPORTED, Graph
from .score import ProjectScore, TaskScore
from .tasks import Task


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def markdown(fleet: Fleet, graph: Graph, projects: list[ProjectScore], tasks: list[TaskScore],
             everything: list[Task], helpers: dict) -> str:
    tickets = sum(t.copies for t in everything)
    generated = sum(t.copies for t in everything if t.generated)
    edges = sum(len(c) for c in graph.consumers.values())
    lines = [
        "## Data", "",
        f"- {len(fleet.projects)} projects, {len(graph.consumers)} of them used by another project, {edges} direct links.",
        f"- {len(fleet.duplicates)} further checkouts hold a package that is already counted, and are ignored.",
        f"- Index snapshot: {fleet.indexed_at or 'unknown'}.",
        f"- {tickets} unfinished tickets, {len(everything)} distinct after merging repeats.",
        f"- {generated} tickets were written by scanners.",
        "", "## Projects", "",
        "| Project | Score | Direct | Indirect | Declared and imported | Imported only | Declared only | Stability |",
        "|---|--:|--:|--:|--:|--:|--:|--:|",
    ]
    lines += [
        f"| {p.id} | {p.score:.1f} | {p.direct} | {p.transitive} | {p.evidence[BOTH]} | {p.evidence[IMPORTED]} "
        f"| {p.evidence[DECLARED]} | {p.stability:.0%} |" for p in projects
    ]
    lines += ["", "## Tasks", "", "| Score | Project | Ticket | Priority | Status | Task | May help |",
              "|--:|---|---|---|---|---|---|"]
    for t in tasks:
        ticket = f"[{t.task.id}]({t.task.url})" if t.task.url else t.task.id
        useful = ", ".join(h[0] for h in helpers.get((t.task.project, t.task.id), []))
        lines.append(f"| {t.score:.1f} | {t.task.project} | {ticket} | {t.task.priority} | {t.task.status} "
                     f"| {_cell(t.task.title)} | {useful} |")
    if graph.ambiguous:
        lines += ["", "## Names claimed by several projects", ""]
        lines += [f"- `{name}`: {', '.join(owners)}" for name, owners in sorted(graph.ambiguous.items())]
    return "\n".join(lines) + "\n"
