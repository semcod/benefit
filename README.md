# benefit


## AI Cost Tracking

![PyPI](https://img.shields.io/badge/pypi-costs-blue) ![Version](https://img.shields.io/badge/version-0.1.1-blue) ![Python](https://img.shields.io/badge/python-3.9+-blue) ![License](https://img.shields.io/badge/license-Apache--2.0-green)
![AI Cost](https://img.shields.io/badge/AI%20Cost-$0.03-orange) ![Human Time](https://img.shields.io/badge/Human%20Time-1.0h-blue) ![Model](https://img.shields.io/badge/Model-openrouter%2Fqwen%2Fqwen3--coder--next-lightgrey)

- 🤖 **LLM usage:** $0.0321 (1 commits)
- 👤 **Human dev:** ~$100 (1.0h @ $100/h, 30min dedup)

Generated on 2026-12-22 using [openrouter/qwen/qwen3-coder-next](https://openrouter.ai/qwen/qwen3-coder-next)

---



`benefit` answers one question about a group of repositories: **which work helps the most other libraries?**
It reads the local [semcod search](https://pypi.org/project/find/) index and Planfile tickets, both read-only,
and ranks projects and open tasks. It uses no LLM and sends nothing over the network.

```sh
pip install benefit find
subactor-search index --root ~/github       # build or refresh the index

benefit projects                            # projects that help the most others
benefit tasks --helpers 3                   # tasks to do first, and existing projects that may help
benefit why semcod/planfile                 # who depends on it, and how we know
benefit match "recover a broken queue index"
benefit plan --route refactor                # tasks that may not need a coding agent
benefit check path/to/project                # is a known cause of errors waiting there?
benefit report > ranking.md
```

Options before the command: `--json`, `--db PATH`, `--exclude 'org/*'`.

## How the benefit is calculated

**1. Links.** Project B uses project A when B declares A as a dependency or imports it.

| Evidence | Weight |
|---|--:|
| declared and imported | 1.0 |
| imported only | 0.8 |
| declared only (often a development tool) | 0.4 |

Several checkouts of the same package count as one project.

**2. Reach.** `reach(A)` adds up the strongest path from A to every direct and indirect consumer.
Each step after the first is multiplied by 0.5.

**3. Project score.** `100 × ln(1 + reach) / ln(1 + highest reach)`. It is relative to the projects in your index.

**4. Task score.**

    project score × priority × status × (1 + 0.25 × tasks it blocks) × freshness × origin / size

| Factor | Values |
|---|---|
| priority | critical 4, high 3, normal 2, low 1 |
| status | open 1, failed 0.8, blocked or in progress 0.5, review 0.3 |
| freshness | halves every 90 days without an update |
| origin | written by a scanner 0.25, otherwise 1 |
| size | XS 0.7, S 1, M 1.5, L 2.5, XL 4; unknown 1.5 |

Tickets of one project whose titles differ only in numbers count as one.

**5. Stability.** The weights are judgement, not measurement. The project ranking is therefore repeated with 16
combinations of link weights and decay, the default one included. `stable` is the share of them in which the project stays in the top 20.
Treat a low value as "depends on your assumptions".

## Choosing who does the work

`benefit plan` adds a route to every task, from fixed rules over its title and without a model:

| Route | Meaning |
|---|---|
| `tool` | an existing command may do it: `ruff` for imports, `goal` for a release |
| `refactor` | one function changes shape and keeps its behaviour, so a small model can draft it and a comparison can check it |
| `batch` | the same job waits in at least 5 projects, so solve it once and apply it with a script |
| `agent` | everything else |

A route is a first attempt, not proof that the tool can finish. The command runs nothing and refers to the tickets
that already exist. `--json` adds a `key` that stays the same for repeated copies of a task.

## Checking a project before work

`benefit check` looks for known causes of errors in one project, in under a second and without network access.

| Finding | Level |
|---|---|
| `VERSION_CONFLICT`: the environment has a version that the project's own requirement excludes | fix first, exit code 1 |
| `NOT_INSTALLED`: a declared dependency is missing from the environment | warning |
| `BEHIND_SOURCE`: the installed version is older than the library's own checkout | warning |
| `URGENT_UPSTREAM_DEFECT`: a library it needs has an open critical or high task whose title describes a defect | warning |

Only the first one blocks, because the project itself says that the version does not fit. Anything that cannot be
checked, for example without a `.venv` or an index, is listed as `not checked` and never blocks.

To use your own weights:

```python
from benefit import Weights, build_graph, load_fleet, load_tasks, rank_projects, rank_tasks

fleet = load_fleet()
weights = Weights(decay=0.25)
projects = rank_projects(fleet, build_graph(fleet), weights)
tasks, unreadable = load_tasks(fleet.projects.values())
best = rank_tasks(tasks, projects, weights)
```

## Limits

- Use through a command line, HTTP or a container is not visible, so tools such as `goal` score too low.
- Imports are read from Python only. Other languages count through declared dependencies.
- Module names used everywhere (`config`, `mcp`, `tools`...) are ignored, because an import of them proves nothing.
- A task in a project without consumers scores 0. It can still matter to users; it just does not help other libraries.
- `match` compares words. A task and a README in different languages rarely match, and a match is only a hint.

The [2026-12-22 analysis](https://github.com/semcod/benefit/blob/main/docs/analysis/fleet-benefit.md) (Polish) shows a real result.

Licensed under Apache-2.0.
