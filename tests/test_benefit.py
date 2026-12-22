import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from benefit import Task, build_graph, load_fleet, rank_projects, rank_tasks
from benefit.check import check_project
from benefit.cli import main
from benefit.fleet import IndexUnavailable, Project, public_modules, requirement_name
from benefit.graph import BOTH, DECLARED, IMPORTED
from benefit.match import match_projects
from benefit.routes import route, spread, task_key
from benefit.score import freshness, score_task
from benefit.tasks import collapse, load_project_tasks

NOW = datetime(2026, 12, 22, tzinfo=UTC)


@pytest.fixture
def index(tmp_path):
    """A small index with the same tables semcod/search writes."""
    db = tmp_path / "index.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE projects(id TEXT PRIMARY KEY, path TEXT, indexed_at TEXT, profile TEXT);
        CREATE TABLE documents(id INTEGER PRIMARY KEY, project TEXT, path TEXT, kind TEXT, body TEXT);
        CREATE VIRTUAL TABLE search_fts USING fts5(body, path, project, content=documents, content_rowid=id);
        CREATE TRIGGER doc_insert AFTER INSERT ON documents BEGIN
          INSERT INTO search_fts(rowid, body, path, project) VALUES (new.id, new.body, new.path, new.project); END;
    """)

    def add(pid, name=None, deps=(), code="", description="", readme="", files=("main.py",)):
        profile = {"name": name or pid.split("/")[1], "description": description, "dependencies": list(deps),
                   "facts": [{"key": "name", "value": name}] if name else []}
        path = tmp_path / pid
        path.mkdir(parents=True)
        con.execute("INSERT INTO projects VALUES (?,?,?,?)", (pid, str(path), "2026-12-22", json.dumps(profile)))
        for file in files:
            con.execute("INSERT INTO documents(project, path, kind, body) VALUES (?,?,'code',?)", (pid, file, code))
        con.execute("INSERT INTO documents(project, path, kind, body) VALUES (?,'README.md','docs',?)", (pid, readme))
        return path

    add("org/base", "base-lib", description="Queue index recovery", readme="recover a broken queue index")
    add("org/middle", "middle", ["base-lib>=1"], "from base_lib.api import x\n")
    add("org/leaf", "leaf", ["middle"], "import middle\nimport json\n")
    add("org/dev", "dev", ["base-lib"])
    add("org/copy", "copy", code="import base_lib\n", files=("base_lib/__init__.py", "main.py"))
    add("org/mcp", "org-mcp")
    add("org/server", "server-app", code="from mcp import Server\nimport config\n")
    add("org/config", "thing", files=("config/__init__.py",))
    add("zz-moved/middle", "middle", ["base-lib"])
    add("old-archive/dup", "dup", ["base-lib"])
    con.commit()
    con.close()
    return db


def test_requirement_name():
    assert requirement_name("Foo_Bar[x]>=1; python_version>'3'") == "foo-bar"
    assert requirement_name("@scope/pkg") == "@scope/pkg"


def test_edges_carry_their_evidence(index):
    graph = build_graph(load_fleet(index))
    assert graph.consumers["org/base"] == {"org/middle": BOTH, "org/dev": DECLARED}


def test_vendored_copy_and_archive_are_not_consumers(index):
    consumers = build_graph(load_fleet(index)).consumers["org/base"]
    assert "org/copy" not in consumers and "old-archive/dup" not in consumers


def test_moved_repository_counts_once(index):
    fleet = load_fleet(index)
    assert fleet.duplicates == {"zz-moved/middle": "org/middle"}
    assert "zz-moved/middle" not in build_graph(fleet).consumers["org/base"]


def test_generic_module_names_create_no_edges(index):
    """Regression: the external `mcp` SDK gave semcod/vallm and semcod/mcp 40+ false consumers."""
    graph = build_graph(load_fleet(index))
    assert "org/mcp" not in graph.consumers and "org/config" not in graph.consumers
    assert public_modules(Project("subactor/subllm", "", "subactor-subllm")) == {"subactor_subllm", "subllm"}


def test_reach_decays_and_handles_cycles(index):
    graph = build_graph(load_fleet(index))
    weights = {BOTH: 1.0, IMPORTED: 0.8, DECLARED: 0.4}
    assert graph.reach("org/base", weights, 0.5) == {"org/middle": 1.0, "org/leaf": 0.5, "org/dev": 0.4}
    graph.consumers["org/leaf"] = {"org/base": BOTH}
    assert "org/base" not in graph.reach("org/base", weights, 0.5)


def test_project_ranking(index):
    fleet = load_fleet(index)
    ranked = rank_projects(fleet, build_graph(fleet), top=1)
    assert [r.id for r in ranked] == ["org/base", "org/middle"]
    assert ranked[0].score == 100 and (ranked[0].direct, ranked[0].transitive) == (2, 1)
    assert ranked[0].stability == 1.0 and ranked[1].stability == 0.0


def test_empty_fleet_ranks_nothing(index):
    fleet = load_fleet(index, exclude=("*",))
    assert rank_projects(fleet, build_graph(fleet)) == []


def _task(**kw):
    return Task(**{"project": "p", "id": "1", "title": "t", "updated_at": NOW.isoformat(), **kw})


def test_task_score_factors():
    base = score_task(_task(), 100, now=NOW)
    assert score_task(_task(priority="critical"), 100, now=NOW) == pytest.approx(2 * base, abs=0.2)
    assert score_task(_task(status="blocked"), 100, now=NOW) < base
    assert score_task(_task(generated=True), 100, now=NOW) < base
    assert score_task(_task(size="S"), 100, now=NOW) > score_task(_task(size="L"), 100, now=NOW)
    assert score_task(_task(blocks=2), 100, now=NOW) > base
    assert score_task(_task(), 0, now=NOW) == 0


def test_old_critical_ticket_loses_to_a_fresh_one():
    old = _task(id="old", priority="critical", updated_at="2026-04-04T06:12:21.769030")
    ranked = rank_tasks([old, _task(id="new")], [], now=NOW)
    assert all(r.score == 0 for r in ranked)
    assert score_task(old, 100, now=NOW) < score_task(_task(), 100, now=NOW)
    assert freshness((NOW - timedelta(days=90)).isoformat(), NOW) == pytest.approx(0.5)
    assert freshness("None", NOW) == 0.5


def test_repeated_tickets_collapse():
    merged = collapse([_task(id=str(n), title=f"Reduce complexity: f (CC={n})", status="blocked") for n in range(60)]
                      + [_task(id="x", title="Reduce complexity: g (CC=3)")])
    assert sorted(t.copies for t in merged) == [1, 60]


def test_tickets_latest_record_and_stale_mirror(tmp_path):
    sprints = tmp_path / ".planfile/sprints"
    sprints.mkdir(parents=True)
    row = "sprint:\n  tickets:\n    A-1: {{id: A-1, name: One, status: {}, priority: P1, updated_at: '{}'}}\n"
    (sprints / "history.yaml").write_text(row.format("open", "2026-01-01"))
    current = sprints / "current.yaml"
    current.write_text(row.format("done", "2026-02-01"))
    project = Project("o/p", str(tmp_path))
    assert load_project_tasks(project) == ([], [])

    mirrored = {"sprint": {"tickets": {"B-1": {"id": "B-1", "name": "Mirror", "source": {"tool": "koru-scan"}}}}}
    mirror = sprints / "current.yaml.fast.json"
    mirror.write_text(json.dumps({"yaml_mtime_ns": 1, "data": mirrored}))
    assert load_project_tasks(project)[0] == []  # outdated mirror ignored
    mirror.write_text(json.dumps({"yaml_mtime_ns": os.stat(current).st_mtime_ns, "data": mirrored}))
    tasks, _ = load_project_tasks(project)
    assert {t.id: t.priority for t in tasks} == {"A-1": "high", "B-1": "normal"}
    assert next(t for t in tasks if t.id == "B-1").generated

    (sprints / "broken.yaml").write_text("a: [")
    assert len(load_project_tasks(project)[1]) == 1


def test_match_needs_more_than_one_word(index):
    fleet = load_fleet(index)
    assert [m[0] for m in match_projects(fleet, "Fix queue index", [])] == ["org/base"]
    assert match_projects(fleet, "Fix queue", []) == []
    assert match_projects(fleet, 'odd "quotes" AND (', []) == []


def test_missing_and_invalid_index(tmp_path):
    with pytest.raises(IndexUnavailable, match="pip install find"):
        load_fleet(tmp_path / "none")
    (tmp_path / "bad").write_text("not a database, just text" * 50)
    with pytest.raises(IndexUnavailable):
        load_fleet(tmp_path / "bad")
    assert main(["--db", str(tmp_path / "none"), "projects"]) == 2


def test_cli(index, tmp_path, capsys):
    sprints = tmp_path / "org/base/.planfile/sprints"
    sprints.mkdir(parents=True)
    (sprints / "current.yaml").write_text(
        "sprint: {tickets: {T-1: {id: T-1, name: 'Repair | middle queue', status: open, priority: high}}}")
    assert main(["--db", str(index), "--json", "projects"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["id"] == "org/base"
    assert main(["--db", str(index), "tasks"]) == 0
    assert "T-1" in capsys.readouterr().out
    assert main(["--db", str(index), "--json", "plan"]) == 0
    (entry,) = json.loads(capsys.readouterr().out)
    assert (entry["ticket"], entry["route"], len(entry["key"])) == ("T-1", "agent", 16)
    assert main(["--db", str(index), "plan", "--route", "tool"]) == 0
    assert capsys.readouterr().out == ""
    assert main(["--db", str(index), "report"]) == 0
    assert "Repair \\| middle queue" in capsys.readouterr().out
    assert main(["--db", str(index), "why", "org/base"]) == 0
    assert "2 direct and 1 indirect" in capsys.readouterr().out
    assert main(["--db", str(index), "why", "no/such"]) == 2


@pytest.mark.parametrize("title, expected", [
    ("Fix lint errors in the parser", "tool"),
    ("Remove unused imports", "tool"),
    ("Fix ruff-unused-imports issues in app/main.py [ticket-7f6ea4f4]", "tool"),
    ("code2llm refactor: split 1 high-CC methods", "refactor"),
    ("Publish the first version to PyPI", "tool"),
    ("Reduce cyclomatic complexity: parse_config (CC=18)", "refactor"),
    ("GitEv pilot: simplify one extractor function without changing behaviour", "refactor"),
    ("Release the lock after a crash", "agent"),
    ("Explain why the lint job hangs", "agent"),
    ("Imports from PyPI fail behind a proxy", "agent"),
])
def test_a_route_comes_from_the_title(title, expected):
    chosen = route(Task("a/b", "1", title))
    assert chosen.route == expected and chosen.reason and bool(chosen.command) == (expected != "agent")


def test_copies_of_a_task_share_a_key():
    first = task_key(Task("a/b", "1", "Resolve 12 TODOs"))
    assert first == task_key(Task("a/b", "7", "resolve  9 todos"))
    assert first != task_key(Task("a/c", "1", "Resolve 12 TODOs"))


def test_a_job_repeated_across_projects_is_a_batch():
    waiting = [Task(f"a/p{i}", "1", f"[scan-{i}] Add a LICENSE file to package {i}") for i in range(5)]
    assert route(waiting[0], spread(waiting)).route == "batch"
    assert route(waiting[0], spread(waiting[:4])).route == "agent"
    assert route(waiting[0], spread([Task("a/p", str(i), waiting[0].title) for i in range(9)])).route == "agent"


@pytest.fixture
def workplace(index, tmp_path):
    """A project that needs org/base, with an environment that has some version of it."""
    root = tmp_path / "org/worker"
    site = root / ".venv/lib/python3.12/site-packages"
    site.mkdir(parents=True)
    (root / ".venv/pyvenv.cfg").write_text("version = 3.12.4\n")
    provider = tmp_path / "org/base"
    (provider / "pyproject.toml").write_text('[project]\nname = "base-lib"\nversion = "1.4.0"\n')

    def build(needs, installed):
        (root / "pyproject.toml").write_text(f"[project]\nname = 'worker'\ndependencies = [{needs!r}]\n")
        if installed:
            info = site / f"base_lib-{installed}.dist-info"
            info.mkdir()
            (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: Base_Lib\nVersion: {installed}\n")
        return check_project(root, index)
    build.root, build.provider = root, provider
    return build


@pytest.mark.parametrize("needs, installed, codes, blocked", [
    ("base-lib>=1.2", "1.1", ["VERSION_CONFLICT", "BEHIND_SOURCE"], True),
    ("base-lib>=1.0", "1.1", ["BEHIND_SOURCE"], False),
    ("base-lib>=1.0", "1.4.0", [], False),
    ("base-lib>=1.0", None, ["NOT_INSTALLED"], False),
    ("base-lib>=9; python_version < '3.0'", "1.1", [], False),
    ("base-lib @ git+https://example.invalid/base.git@abc", "1.4.0", [], False),
])
def test_only_a_broken_requirement_blocks_work(workplace, needs, installed, codes, blocked):
    result = workplace(needs, installed)
    assert [f.code for f in result.findings] == codes and result.blocked is blocked


def test_urgent_upstream_defect_is_a_warning(workplace):
    sprints = workplace.provider / ".planfile/sprints"
    sprints.mkdir(parents=True)
    (sprints / "current.yaml").write_text(
        "sprint: {tickets: {B-1: {id: B-1, name: Crash on empty input, status: open, priority: critical},"
        " B-2: {id: B-2, name: Old bug, status: done, priority: critical},"
        " B-3: {id: B-3, name: Fix a typo, status: open, priority: low},"
        " B-4: {id: B-4, name: Adopt the license standard, status: open, priority: high}}}")
    result = workplace("base-lib>=1.0", "1.4.0")
    assert [f.code for f in result.findings] == ["URGENT_UPSTREAM_DEFECT"] and not result.blocked
    assert "Crash on empty input" in result.findings[0].message and "more" not in result.findings[0].message


def test_a_worktree_uses_the_environment_of_its_primary_checkout(workplace):
    workplace("base-lib>=2", "1.1")
    tree = workplace.root / ".worktrees/ticket-001--x"
    tree.mkdir(parents=True)
    (tree / ".git").write_text("gitdir: ../../.git/worktrees/ticket-001--x\n")
    (tree / "pyproject.toml").write_text("[project]\nname = 'worker'\ndependencies = ['base-lib>=2']\n")
    assert check_project(tree, None).blocked


def test_missing_evidence_never_blocks(tmp_path, capsys):
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'x'\ndependencies = ['base-lib>=2', '!!']\n")
    result = check_project(tmp_path, tmp_path / "no-index")
    assert not result.blocked and not result.findings and len(result.skipped) == 3
    assert main(["--db", str(tmp_path / "no-index"), "check", str(tmp_path)]) == 0
    assert "not checked" in capsys.readouterr().out
    assert main(["check", str(tmp_path / "missing")]) == 2


def test_check_cli_fails_only_when_blocked(workplace, index, capsys):
    workplace("base-lib>=1.2", "1.1")
    assert main(["--db", str(index), "--json", "check", str(workplace.root)]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["blocked"] and report["findings"][0]["code"] == "VERSION_CONFLICT"
    assert main(["--db", str(index), "check", str(workplace.root)]) == 1
    assert "FIX FIRST" in capsys.readouterr().out
