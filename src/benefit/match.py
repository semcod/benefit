"""Find existing projects that may help with a task, using the index's README text."""

from __future__ import annotations

import math
import re

from .fleet import Fleet, connect
from .score import ProjectScore

_STOP = {
    "a", "an", "and", "are", "as", "at", "be", "before", "by", "can", "do", "does", "for", "from", "in", "into",
    "is", "it", "its", "make", "must", "no", "not", "of", "on", "or", "should", "so", "that", "the", "then", "this",
    "to", "use", "when", "with", "without", "add", "fix", "create", "update", "implement", "support", "allow",
    "ensure", "i", "jest", "na", "nie", "od", "po", "przez", "się", "w", "we", "z", "za", "że", "oraz", "aby",
    "dla",
}

MIN_MATCH = 0.15


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_][^\W_]{2,}", text.lower())


def keywords(text: str, limit: int = 8) -> list[str]:
    return list(dict.fromkeys(w for w in _words(text) if w not in _STOP))[:limit]


class Matcher:
    """Scores projects by the task's rare words; a hit in the name or description counts most."""

    def __init__(self, fleet: Fleet, projects: list[ProjectScore]):
        self.fleet = fleet
        self.benefit = {p.id: p.score for p in projects}
        self.headline = {
            p.id: (set(_words(p.id + " " + (p.name or ""))), set(_words(p.description))) for p in fleet.projects.values()
        }
        self.con = connect(fleet.db) if fleet.db else None
        self.sizes: dict[str, int] = {}
        if self.con:
            self.sizes = dict(self.con.execute(
                "SELECT project, count(*) FROM documents WHERE kind = 'docs' AND path = 'README.md' GROUP BY project"))
        self._cache: dict[str, dict[str, float]] = {}

    def close(self) -> None:
        if self.con:
            self.con.close()

    def _hits(self, word: str) -> dict[str, float]:
        if word not in self._cache:
            hits: dict[str, float] = {}
            if self.con:
                sql = ("SELECT DISTINCT d.project FROM search_fts f JOIN documents d ON d.id = f.rowid "
                       "WHERE search_fts MATCH ? AND d.path = 'README.md'")
                for (project,) in self.con.execute(sql, (f'path : "README" AND body : "{word}"',)):
                    if project in self.fleet.projects:
                        # A very long README mentions everything, so each mention says less.
                        hits[project] = 1 / (1 + self.sizes.get(project, 1) / 4)
            for project, (name, description) in self.headline.items():
                if word in name:
                    hits[project] = 3.0
                elif word in description:
                    hits[project] = 2.0
            self._cache[word] = hits
        return self._cache[word]

    def match(self, text: str, limit: int = 5, skip: str | None = None) -> list[tuple[str, float, list[str]]]:
        """(project, match 0..1, matched words). Empty when nothing convincing was found."""
        count = len(self.fleet.projects)
        points: dict[str, float] = {}
        matched: dict[str, list[str]] = {}
        headline: set[str] = set()
        ideal = 0.0
        for word in keywords(text):
            hits = self._hits(word)
            rarity = math.log((1 + count) / (1 + len(hits)))
            ideal += 3 * rarity
            for project, weight in hits.items():
                points[project] = points.get(project, 0.0) + weight * rarity
                matched.setdefault(project, []).append(word)
                if weight >= 2:
                    headline.add(project)
        # One shared word, or words buried in a README, is a coincidence rather than a suggestion.
        convincing = [p for p in headline if len(matched[p]) >= 2 and p != skip and points[p] >= MIN_MATCH * ideal]
        convincing.sort(key=lambda p: (-round(points[p], 1), -self.benefit.get(p, 0.0), p))
        return [(p, round(points[p] / ideal, 2), matched[p]) for p in convincing[:limit]]


def match_projects(fleet: Fleet, text: str, projects: list[ProjectScore], limit: int = 5,
                   skip: str | None = None) -> list[tuple[str, float, list[str]]]:
    matcher = Matcher(fleet, projects)
    try:
        return matcher.match(text, limit, skip)
    finally:
        matcher.close()
