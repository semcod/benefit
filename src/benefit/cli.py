"""Command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__
from .check import check_project
from .fleet import DEFAULT_EXCLUDE, IndexUnavailable, load_fleet
from .graph import build_graph
from .match import Matcher, match_projects
from .report import markdown
from .routes import route, spread, task_key
from .score import TaskScore, Weights, rank_projects, rank_tasks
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
                       ("plan", "the same tasks with the cheapest executor that may fit"),
                       ("report", "both rankings as Markdown")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--limit", type=int, default=20)
        if name == "plan":
            command.add_argument("--route", choices=("tool", "refactor", "batch", "agent"), help="show only this route")
        if name in ("tasks", "report"):
            command.add_argument("--helpers", type=int, default=0 if name == "tasks" else 3,
                                 help="suggest this many existing projects for each task")
        if name != "projects":
            command.add_argument("--generated", action="store_true", help="include tasks written by scanners")
    why = commands.add_parser("why", help="show who depends on a project and how we know")
    why.add_argument("project")
    check = commands.add_parser("check", help="known causes of errors in one project; exit code 1 means: fix this first")
    check.add_argument("root", nargs="?", type=Path, default=Path())
    match = commands.add_parser("match", help="existing projects that may help with a described task")
    match.add_argument("text")
    match.add_argument("--limit", type=int, default=10)
    return root


def show_plan(ranked: list[TaskScore], seen: dict[str, int], only: str | None, limit: int, as_json: bool) -> int:
    planned = [(t, route(t.task, seen)) for t in ranked]
    planned = [(t, r) for t, r in planned if only in (None, r.route)][:limit]
    if as_json:
        print(json.dumps([{"key": task_key(t.task), "project": t.task.project, "ticket": t.task.id,
                           "title": t.task.title, "url": t.task.url, "score": t.score, **asdict(r)}
                          for t, r in planned], ensure_ascii=False, indent=2))
        return 0
    for t, r in planned:
        print(f"{t.score:6.1f}  {r.route:<8} {t.task.project}  {t.task.id}  {t.task.title}")
        if r.route != "agent":
            print(f"{'':18}{r.command + '  ' if r.command else ''}({r.reason})")
    return 0


def show_check(root: Path, db: Path | None, as_json: bool) -> int:
    if not root.is_dir():
        print(f"benefit: no such folder: {root}", file=sys.stderr)
        return 2
    result = check_project(root, db)
    if as_json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
        return int(result.blocked)
    for f in result.findings:
        print(f"{'FIX FIRST' if f.level == 'must' else 'warning':<9}  {f.code}  {f.message}")
        if f.fix:
            print(f"{'':11}{f.fix}")
    for reason in result.skipped:
        print(f"not checked: {reason}")
    if not result.findings:
        print("no known causes of errors found")
    return int(result.blocked)


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "check":
        return show_check(args.root, args.db, args.json)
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
    ranked = [t for t in rank_tasks(chosen, projects) if t.score > 0]
    if args.command == "plan":
        return show_plan(ranked, spread(everything), args.route, args.limit, args.json)
    tasks = ranked[: args.limit]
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
