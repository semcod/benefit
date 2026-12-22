"""Command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .fleet import DEFAULT_EXCLUDE, IndexUnavailable, load_fleet
from .graph import build_graph
from .match import Matcher, match_projects
from .report import markdown
from .score import Weights, rank_projects, rank_tasks
from .tasks import load_tasks


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="benefit", description="Rank work by its benefit to other libraries")
    root.add_argument("--version", action="version", version=f"benefit {__version__}")
    root.add_argument("--db", type=Path, help="semcod/search index (default: the user's index)")
    root.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="also ignore these projects")
    root.add_argument("--json", action="store_true", help="machine-readable output")
    commands = root.add_subparsers(dest="command", required=True)
    for name, text in (("projects", "projects that help the most other projects"),
                       ("tasks", "open tasks worth doing first"),
                       ("report", "both rankings as Markdown")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--limit", type=int, default=20)
        if name != "projects":
            command.add_argument("--helpers", type=int, default=0 if name == "tasks" else 3,
                                 help="suggest this many existing projects for each task")
            command.add_argument("--generated", action="store_true", help="include tasks written by scanners")
    why = commands.add_parser("why", help="show who depends on a project and how we know")
    why.add_argument("project")
    match = commands.add_parser("match", help="existing projects that may help with a described task")
    match.add_argument("text")
    match.add_argument("--limit", type=int, default=10)
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        fleet = load_fleet(args.db, DEFAULT_EXCLUDE + tuple(args.exclude))
    except IndexUnavailable as exc:
        print(f"benefit: {exc}", file=sys.stderr)
        return 2
    graph = build_graph(fleet)
    projects = rank_projects(fleet, graph)

    if args.command == "projects":
        rows = projects[: args.limit]
        if args.json:
            print(json.dumps([asdict(r) for r in rows], ensure_ascii=False, indent=2))
            return 0
        print(f"{'score':>5}  {'reach':>6}  {'direct':>6}  {'indirect':>8}  {'stable':>6}  project")
        for r in rows:
            print(f"{r.score:5.1f}  {r.reach:6.1f}  {r.direct:6}  {r.transitive:8}  {r.stability:6.0%}  {r.id}")
        return 0

    if args.command == "why":
        if args.project not in fleet.projects:
            print(f"benefit: unknown project {args.project}", file=sys.stderr)
            return 2
        weights = Weights()
        direct = graph.consumers.get(args.project, {})
        reach = graph.reach(args.project, weights.edge, weights.decay) if direct else {}
        if args.json:
            print(json.dumps({"project": args.project, "direct": direct, "reach": reach}, indent=2))
            return 0
        print(f"{args.project}: {len(direct)} direct and {len(reach) - len(direct)} indirect consumers")
        for consumer, strength in sorted(reach.items(), key=lambda r: (-r[1], r[0])):
            print(f"  {strength:4.2f}  {direct.get(consumer, 'indirect'):<18} {consumer}")
        return 0

    if args.command == "match":
        found = match_projects(fleet, args.text, projects, args.limit)
        if args.json:
            print(json.dumps([{"project": p, "match": s, "words": w} for p, s, w in found], ensure_ascii=False, indent=2))
        else:
            for project, share, words in found:
                print(f"{share:4.0%}  {project}  ({', '.join(words)})")
        return 0

    everything, errors = load_tasks(fleet.projects.values())
    for error in errors:
        print(f"benefit: skipped {error}", file=sys.stderr)
    chosen = [t for t in everything if args.generated or not t.generated]
    tasks = [t for t in rank_tasks(chosen, projects) if t.score > 0][: args.limit]
    helpers = {}
    if args.helpers:
        matcher = Matcher(fleet, projects)
        for t in tasks:
            helpers[t.task.project, t.task.id] = matcher.match(t.task.title, args.helpers, t.task.project)
        matcher.close()
    if args.command == "report":
        print(markdown(fleet, graph, projects[: args.limit], tasks, everything, helpers))
    elif args.json:
        print(json.dumps([{**asdict(t), "helpers": [h[0] for h in helpers.get((t.task.project, t.task.id), [])]}
                          for t in tasks], ensure_ascii=False, indent=2))
    else:
        for t in tasks:
            print(f"{t.score:6.1f}  {t.task.priority:<8} {t.task.status:<11} {t.task.project}  {t.task.id}  {t.task.title}")
            for project, share, _ in helpers.get((t.task.project, t.task.id), []):
                print(f"{'':8}may help: {project} ({share:.0%})")
    return 0
