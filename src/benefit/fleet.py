"""Read the project map, imports and READMEs from a semcod/search index (read-only)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

# Archives and clones repeat the same code, so they would count one consumer many times.
DEFAULT_EXCLUDE = ("*-archive/*", "*-clones/*", "*-adopt/*", "planfile-12h-*/*")

_IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+(\w+)[\w.]*[ \t]+import\b|import[ \t]+(\w+))", re.MULTILINE)
_REQUIREMENT = re.compile(r"\s*(@[\w.-]+/[\w.-]+|[A-Za-z0-9][\w.-]*)")
_TOP_MODULE = re.compile(r"^(?:src/|python/|packages/[^/]+/(?:src/)?)?([A-Za-z_]\w*)(?:/.+)?\.py$")
GENERIC = {
    "api", "app", "backend", "benchmarks", "bot", "cli", "client", "clients", "common", "config", "contracts",
    "core", "data", "docs", "examples", "frontend", "generator", "history", "lib", "logo", "mcp", "models",
    "platform", "project", "proto", "registry", "scripts", "sdk", "server", "service", "services", "shared",
    "simulator", "src", "studio", "test", "tests", "tools", "utils", "web", "www",
}


class IndexUnavailable(RuntimeError):
    """The search index is missing or does not have the expected tables."""


@dataclass(frozen=True)
class Project:
    id: str
    path: str
    name: str | None = None  # package name declared in a manifest; None when undeclared
    description: str = ""
    dependencies: tuple[str, ...] = ()


@dataclass
class Fleet:
    projects: dict[str, Project]
    imports: dict[str, set[str]] = field(default_factory=dict)  # project -> imported top-level modules
    modules: dict[str, set[str]] = field(default_factory=dict)  # project -> top-level modules it contains
    db: Path | None = None
    indexed_at: str = ""
    duplicates: dict[str, str] = field(default_factory=dict)  # dropped checkout -> the project kept


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def requirement_name(requirement: str) -> str | None:
    match = _REQUIREMENT.match(requirement)
    return normalize(match[1]) if match else None


def public_modules(project: Project) -> set[str]:
    """Module names that identify this package: its own name, with or without the organization prefix.

    Other top-level folders (`config`, `mcp`, `cli`...) are not used: the same names occur in many
    projects and in external packages, so an import of them proves nothing.
    """
    if not project.name:
        return set()
    name = normalize(project.name)
    short = name.removeprefix(normalize(project.id.split("/")[0]) + "-")
    return {n.replace("-", "_") for n in (name, short)} - GENERIC


def find_duplicates(projects: dict[str, Project]) -> dict[str, str]:
    """Checkouts that declare the same package, for example after a repository moved between organizations.

    A package name is unique in its registry, so these are copies. The one whose folder carries the package
    name is kept, then the first alphabetically.
    """
    same: dict[str, list[Project]] = defaultdict(list)
    for project in projects.values():
        if project.name and normalize(project.name).replace("-", "_") not in GENERIC:
            same[normalize(project.name)].append(project)
    result = {}
    for name, copies in same.items():
        keep, *rest = sorted(copies, key=lambda p: (normalize(p.id.split("/")[-1]) != name, p.id))
        result.update({copy.id: keep.id for copy in rest})
    return result


def default_index() -> Path:
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "subactor-search/index.sqlite"
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "subactor-search/index.sqlite"
    return cache if cache.exists() else state


def connect(db: Path) -> sqlite3.Connection:
    if not db.is_file():
        raise IndexUnavailable(
            f"No search index at {db}. Build one with: pip install find && subactor-search index --root <projects>"
        )
    return sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)


def load_fleet(db: Path | None = None, exclude: tuple[str, ...] = DEFAULT_EXCLUDE) -> Fleet:
    db = Path(db) if db else default_index()
    con = connect(db)
    try:
        return _load(con, db, exclude)
    except sqlite3.DatabaseError as exc:
        raise IndexUnavailable(f"{db} is not a readable semcod/search index: {exc}") from exc
    finally:
        con.close()


def load_projects(db: Path, exclude: tuple[str, ...] = DEFAULT_EXCLUDE) -> dict[str, Project]:
    """Only the project list, which is much faster than the whole fleet."""
    con = connect(db)
    try:
        projects, _ = _read_projects(con, exclude)
    finally:
        con.close()
    for copy in find_duplicates(projects):
        del projects[copy]
    return projects


def _read_projects(con: sqlite3.Connection, exclude: tuple[str, ...]) -> tuple[dict[str, Project], str]:
    projects: dict[str, Project] = {}
    newest = ""
    for pid, path, indexed_at, raw in con.execute("SELECT id, path, indexed_at, profile FROM projects"):
        if any(fnmatch(pid, pattern) for pattern in exclude):
            continue
        profile = json.loads(raw)
        # The index falls back to the directory name; only a manifest fact is a real package name.
        declared = any(fact.get("key") == "name" for fact in profile.get("facts", []))
        projects[pid] = Project(
            pid, path, profile.get("name") if declared else None,
            profile.get("description") or "", tuple(profile.get("dependencies") or ()),
        )
        newest = max(newest, indexed_at)
    return projects, newest


def _load(con: sqlite3.Connection, db: Path, exclude: tuple[str, ...]) -> Fleet:
    projects, newest = _read_projects(con, exclude)
    duplicates = find_duplicates(projects)
    for copy in duplicates:
        del projects[copy]

    modules: dict[str, set[str]] = defaultdict(set)
    imports: dict[str, set[str]] = defaultdict(set)
    rows = con.execute("SELECT project, path, body FROM documents WHERE kind = 'code' AND path LIKE '%.py'")
    for pid, path, body in rows:
        if pid in projects:
            if match := _TOP_MODULE.match(path):
                modules[pid].add(match[1])
            imports[pid].update(m[1] or m[2] for m in _IMPORT.finditer(body))
    for pid in imports:
        imports[pid] -= sys.stdlib_module_names
    return Fleet(projects, dict(imports), dict(modules), db, newest, duplicates)
