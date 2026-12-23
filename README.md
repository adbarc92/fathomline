# Fathomline

[![CI](https://img.shields.io/github/actions/workflow/status/adbarc92/fathomline/ci.yml?branch=main&label=CI)](https://github.com/adbarc92/fathomline/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**An evaluation harness for learned robot policies.** A fathom line is the marked line a crew drops
to measure depth before trusting the water. This measures whether a policy actually works, rather
than reporting that it does.

> **Status: early build.** `eval` and `sweep` run the pinned fixture (SmolVLA on LIBERO
> `libero_object` task 0, replanning every 10 actions per D1a) under its declared D10 monitors
> inside the container image; outside the image, where the Linux-only LeRobot stack is absent, they
> say so and exit **3**. `sweep` runs a seed set declared in [`tests.lock`](tests.lock) and persists
> a run directory ([format](docs/run-directory.md)); `gate` and `report` work on persisted results;
> `reproduce` re-runs a persisted run directory and verifies bit-exact reproduction.
> No real result is published yet (exact-digest local pull awaits public GHCR visibility on
> `ghcr.io/adbarc92/fathomline`, and cross-vendor reproduction scope awaits owner ruling D9c).
> Current state: [`docs/STATUS.md`](docs/STATUS.md).
> The nightly full published sweep ([`.github/workflows/nightly.yml`](.github/workflows/nightly.yml))
> activates once the first result is committed under `results/`; until then it skips and proves nothing.

**Every claim below has a command that proves it.** A claim without one does not belong in this
file. That rule is the point of the project, so it applies to the project's own README first.

| Claim | Proving command |
|---|---|
| The suite passes with 100% line and branch coverage of the core. `adapter.py` (Linux-only LeRobot stack) and `__main__.py` are omitted with stated reasons (ruling D11); the container job runs the adapter end to end | `uv run pytest --cov=fathomline --cov-report=term-missing` |
| Lint and strict type checking are clean | `uv run ruff check . && uv run ruff format --check . && uv run mypy` |
| It runs on a clean container | `docker build -t fathomline . && docker run --rm fathomline --version` |
| `eval` runs one real episode in the image, offline, and prints a schema-v1 result | `docker run --rm --network none fathomline eval --episodes 1; echo $?` → JSON on stdout, exits **0** |
| Without the fixture, `eval` refuses rather than printing a result | `uv run fathomline eval; echo $?` (on a machine without `lerobot`) → prints the reason, exits **3** |
| The gate fails closed: too small a sample, a low lower bound, or a monitor flag each fail it | `uv run fathomline gate tests/fixtures/report/flagged-run/result.json --threshold 0.8 --min-episodes 30; echo $?` → lists all three reasons, exits **1** |
| The report is regenerated from a saved result, with no re-run, and surfaces flags | `uv run fathomline report tests/fixtures/report/flagged-run` → a Markdown report headed **FLAGGED** |
| `sweep` runs a declared seed set in the image and persists a run directory that `report` reads with no re-run | `docker run --rm --network none -v "$PWD/runs:/app/runs" fathomline sweep --seed-set smoke --run-dir runs/smoke && uv run fathomline report runs/smoke` |
| Two sweeps of one seed set are equal on per-episode metrics and the action hash, and the check fails when the seed is removed (on the fake fixture, on one host) | `uv run pytest tests/test_determinism.py -v` |
| `sweep` refuses to run off the determinism pin (ruling D9b): wrong torch thread count or kernel instruction set → exit **2**, nothing run (on the fake fixture, with a stand-in torch) | `uv run pytest tests/test_sweep_cli.py -k pin -v` |
| `eval` and `sweep` run under the declared D10 monitors, surface flags, and fail the gate even at 100% episode success (on the fake fixture) | `uv run pytest tests/test_cli.py tests/test_sweep_cli.py -k fixture_monitors -v` |
| `reproduce` re-runs a persisted run and verifies bit-exact equality on outcomes, action hashes, monitor flags, and gate verdict (proved on the committed fake run; live cross-host container verification awaits GHCR write permission) | `uv run fathomline reproduce tests/fixtures/persist/week2-run --fake; echo $?` → prints `reproduce MATCH`, exits **0** (`uv run pytest tests/test_reproduce.py -v` proves mismatch detection and exit **3** without `lerobot`) |

## What it does, and what it will do

Four capabilities. Each is a claim this README only makes once a command proves it.

1. **A fail-closed gate** (built): the Clopper-Pearson exact lower bound on the success rate,
   compared with a declared threshold, plus a declared minimum *n*, returned as a CI exit code. Too
   small a sample fails; it does not pass. The bound is the lower end of a two-sided 95% interval,
   i.e. a one-sided 97.5% lower confidence bound (ruling D6).
2. **A structured report** (built): machine-readable first, human-readable second, regenerable
   from saved results without re-running.
3. **Out-of-envelope flagging** (built; D10 monitors wired into `eval`, `sweep`, and `reproduce`):
   the conditions a run was tested for are written down first (ruling D10: loaded pipeline
   provenance, ±1.1 arm action bound, third-person frame brightness/noise band, exact task
   instruction; see [`docs/MONITORS.md`](docs/MONITORS.md)), and a run outside them is **flagged,
   never silently reported**. The gate never passes a flagged run.
4. **Determinism** (pinned; cross-host evidence pending): each episode records an
   action-trajectory hash, and every persisted run records the host it ran on, so a run can be
   compared with a re-run. The hash depends on torch's thread count and kernel instruction set, so
   the image pins both, and `sweep` and `reproduce` refuse to run off the pin (ruling D9b). D9b scopes the
   cross-host claim to bit-exact reproduction on any x86_64 host with AVX2 under that pin, but
   the claim is not made yet: no second host has shown a matching hash. Run-to-run equality is
   tested on one host.

The harness is the product; the policy is a fixture. It evaluates a small pretrained policy from the
[LeRobot](https://github.com/huggingface/lerobot) ecosystem on a benchmark task that ecosystem
already ships. No training runs, no ROS dependency.

## Getting started

```bash
uv sync --group dev          # create the environment
uv run pytest                # run the suite
uv run fathomline --version  # the CLI
```

Contributing: [`CONTRIBUTING.md`](CONTRIBUTING.md). Security reports:
[`SECURITY.md`](SECURITY.md).

## Scope and non-goals

- **Not** a policy, a model, or a training run. Nothing here tries to make a robot better at a task.
- **Not** a benchmark leaderboard. The measurement apparatus is the subject.
- **Not** a claim about real hardware. Everything here runs in simulation, and any result says which.

## License

MIT. See [LICENSE](LICENSE).
