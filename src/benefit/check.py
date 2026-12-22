"""Find known causes of errors in one project before somebody starts working on it.

Only a broken requirement blocks work: the project says which version it needs and the environment has
another one. A library that is merely behind, or that has an urgent open defect, is a warning.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tomllib
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from email.parser import HeaderParser
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import InvalidVersion, Version

from .fleet import DEFAULT_EXCLUDE, IndexUnavailable, Project, default_index, load_projects, normalize
from .tasks import load_project_tasks

SCHEMA = "semcod.benefit/check/v1"
URGENT = {"critical", "high"}
# Titles that describe a defect. Adoption, setup and feature work does not make a dependent project fail.
_DEFECT = re.compile(
    r"\b(fix(es)?|bugs?|crash\w*|errors?|fail\w*|broken|breaks|regress\w*|corrupt\w*|leaks?|hangs?|deadlock|race|loses?|"
    r"wrong|incorrect|napraw\w*|błęd\w*|błąd|awari\w*|usterk\w*|nie działa)\b", re.IGNORECASE)
WAITING = {"open", "failed", "in_progress", "blocked", "review"}


@dataclass(frozen=True)
class Finding:
    level: str  # "must" stops new work, "should" is a warning
    code: str
    package: str
    message: str
    fix: str = ""


@dataclass
class Check:
    project: str
    findings: list[Finding] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # what could not be checked, and why

    @property
    def blocked(self) -> bool:
        return any(f.level == "must" for f in self.findings)

    def as_dict(self) -> dict:
        return {"schema": SCHEMA, "project": self.project, "blocked": self.blocked,
                "findings": [asdict(f) for f in self.findings], "skipped": self.skipped}


def primary_checkout(root: Path) -> Path:
    """The checkout that owns a linked Git worktree, or the folder itself."""
    marker = root / ".git"
    try:
        if marker.is_file():
            gitdir = Path(os.path.normpath(root / marker.read_text().removeprefix("gitdir:").strip()))
            if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                return gitdir.parent.parent.parent
    except OSError:
        pass
    return root


def find_environment(root: Path) -> Path | None:
    for base in dict.fromkeys((root, primary_checkout(root))):
        if (base / ".venv/pyvenv.cfg").is_file():
            return base / ".venv"
    return None


def installed_versions(environment: Path) -> dict[str, str]:
    """Installed distributions, read from metadata so that nothing in the environment is executed."""
    found: dict[str, str] = {}
    folders = [*environment.glob("lib/python*/site-packages"), environment / "Lib/site-packages"]
    for folder in folders:
        for metadata in [*folder.glob("*.dist-info/METADATA"), *folder.glob("*.egg-info/PKG-INFO")]:
            try:
                headers = HeaderParser().parsestr(metadata.read_text(errors="replace"), headersonly=True)
            except OSError:
                continue
            if headers["Name"] and headers["Version"]:
                found[normalize(headers["Name"])] = headers["Version"].strip()
    return found


def marker_environment(environment: Path) -> dict[str, str]:
    values = dict(default_environment(), extra="")
    match = re.search(r"^version(?:_info)?\s*=\s*(\d+\.\d+)(\.\d+)?", (environment / "pyvenv.cfg").read_text(), re.MULTILINE)
    if match:
        values["python_version"], values["python_full_version"] = match[1], match[1] + (match[2] or ".0")
    return values


def _version(text: str | None) -> Version | None:
    try:
        return Version(text or "")
    except InvalidVersion:
        return None


def _requirements(root: Path, result: Check) -> list[Requirement]:
    path = root / "pyproject.toml"
    if not path.is_file():
        result.skipped.append("no pyproject.toml, so there are no Python requirements to check")
        return []
    try:
        declared = tomllib.loads(path.read_text()).get("project", {}).get("dependencies", [])
    except (OSError, tomllib.TOMLDecodeError) as error:
        result.skipped.append(f"pyproject.toml cannot be read: {error}")
        return []
    requirements = []
    for text in declared:
        try:
            requirements.append(Requirement(text))
        except InvalidRequirement:
            result.skipped.append(f"requirement cannot be read: {text}")
    return requirements


def source_version(project: Project) -> Version | None:
    """The version in the library's own checkout; None when it is not declared in plain text."""
    try:
        declared = tomllib.loads((Path(project.path) / "pyproject.toml").read_text())
        return _version(str(declared.get("project", {}).get("version", "")))
    except (OSError, tomllib.TOMLDecodeError):
        return None


def _urgent_defects(provider: Project) -> Iterable[str]:
    tasks, _ = load_project_tasks(provider)
    for task in tasks:
        if task.priority in URGENT and task.status in WAITING and not task.generated and _DEFECT.search(task.title):
            yield f"{task.id} {task.title}"


def check_project(root: Path, db: Path | None = None) -> Check:
    root = Path(root).resolve()
    result = Check(root.name)
    requirements = _requirements(root, result)
    providers: dict[str, Project] = {}
    try:
        for project in load_projects(db or default_index(), DEFAULT_EXCLUDE).values():
            if project.name:
                providers.setdefault(normalize(project.name), project)
    except (IndexUnavailable, sqlite3.DatabaseError, json.JSONDecodeError) as error:
        result.skipped.append(f"own libraries were not checked: {error}")

    environment = find_environment(root)
    installed = installed_versions(environment) if environment else {}
    markers = marker_environment(environment) if environment else dict(default_environment(), extra="")
    if requirements and not environment:
        result.skipped.append("no .venv, so installed versions were not checked")

    for requirement in requirements:
        if requirement.marker and not requirement.marker.evaluate(markers):
            continue
        name = normalize(requirement.name)
        current = _version(installed.get(name))
        needs = f"{requirement.name}{requirement.specifier}"
        repair = f"install the declared version: pip install '{needs}'"
        if environment and name not in installed:
            result.findings.append(Finding("should", "NOT_INSTALLED", name, f"{needs} is declared but not installed",
                                           repair))
        elif current and not requirement.specifier.contains(current, prereleases=True):
            result.findings.append(Finding(
                "must", "VERSION_CONFLICT", name, f"needs {needs}, but {current} is installed", repair))

        provider = providers.get(name)
        if provider is None or Path(provider.path).resolve() == primary_checkout(root):
            continue
        source = source_version(provider)
        if current and source and current < source:
            result.findings.append(Finding(
                "should", "BEHIND_SOURCE", name,
                f"{requirement.name} {current} is installed, while {provider.id} is at {source}", "upgrade, if that version is released"))
        urgent = list(_urgent_defects(provider))
        if urgent:
            more = f" and {len(urgent) - 1} more" if len(urgent) > 1 else ""
            result.findings.append(Finding(
                "should", "URGENT_UPSTREAM_DEFECT", name, f"{provider.id} has an urgent open defect: {urgent[0]}{more}",
                f"look there first when {name} misbehaves"))
    result.findings.sort(key=lambda f: (f.level != "must", f.code, f.package))
    return result
