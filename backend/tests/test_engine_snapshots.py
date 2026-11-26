"""Full-result regression snapshots for the bundled scenarios (regression guards, not proof of correctness)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import app.engine as engine_pkg
from app.engine.engine import result_digest
from app.seed import SAMPLE_DATA_DIR
from tests.update_snapshots import SNAPSHOT_DIR, compute_scenario_results

BACKEND_DIR = Path(__file__).resolve().parent.parent
SCENARIOS = sorted(p.parent.name for p in SAMPLE_DATA_DIR.glob("*/scenario.json"))
MAX_DIFFS = 20
REGENERATE = "python -m tests.update_snapshots"


@pytest.fixture(scope="module")
def current_results() -> dict[str, dict]:
    return compute_scenario_results()


def _short(value) -> str:
    text = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return text if len(text) <= 80 else text[:77] + "..."


def _diff(expected, actual, path: str = "", out: list[str] | None = None) -> list[str]:
    """Readable list of differing JSON paths, ``path: expected -> actual``."""
    out = [] if out is None else out
    if len(out) >= MAX_DIFFS:
        return out
    where = path or "<root>"
    if type(expected) is not type(actual):
        out.append(f"{where}: {_short(expected)} -> {_short(actual)}")
    elif isinstance(expected, dict):
        for key in sorted(expected.keys() | actual.keys()):
            child = f"{path}.{key}" if path else key
            if key not in actual:
                out.append(f"{child}: {_short(expected[key])} -> <missing>")
            elif key not in expected:
                out.append(f"{child}: <missing> -> {_short(actual[key])}")
            else:
                _diff(expected[key], actual[key], child, out)
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            out.append(f"{where}: length {len(expected)} -> {len(actual)}")
        for index, (left, right) in enumerate(zip(expected, actual)):
            _diff(left, right, f"{path}[{index}]", out)
    elif expected != actual:
        out.append(f"{where}: {_short(expected)} -> {_short(actual)}")
    return out[:MAX_DIFFS]


@pytest.mark.parametrize("name", SCENARIOS)
def test_snapshot_matches(name, current_results):
    path = SNAPSHOT_DIR / f"{name}.json"
    assert path.exists(), f"missing snapshot {path.name}; run `{REGENERATE}`"
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["scenario"] == name
    current = current_results[name]
    if stored["result"] != current:
        if stored["engine_version"] == engine_pkg.ENGINE_VERSION:
            reason = (
                f"Engine output for {name} changed without an ENGINE_VERSION bump "
                f"(still {engine_pkg.ENGINE_VERSION}). Bump the version, regenerate with `{REGENERATE}`, "
                "and review the diff."
            )
        else:
            reason = (
                f"ENGINE_VERSION changed ({stored['engine_version']} -> {engine_pkg.ENGINE_VERSION}); "
                f"regenerate with `{REGENERATE}` and review the diff."
            )
        pytest.fail(reason + "\nFirst differences (snapshot -> current):\n  " + "\n  ".join(_diff(stored["result"], current)))
    assert stored["engine_version"] == engine_pkg.ENGINE_VERSION


def test_every_scenario_has_exactly_one_snapshot():
    assert SCENARIOS, "no sample scenarios found"
    assert sorted(p.stem for p in SNAPSHOT_DIR.glob("*.json")) == SCENARIOS


def test_results_identical_across_hash_seeds(current_results):
    """Check A as a test: separate interpreters with different hash seeds produce identical results."""
    expected = {name: result_digest(result) for name, result in current_results.items()}
    code = (
        "import json\n"
        "from app.engine.engine import result_digest\n"
        "from tests.update_snapshots import compute_scenario_results\n"
        "print(json.dumps({k: result_digest(v) for k, v in compute_scenario_results().items()}))\n"
    )
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"}
        completed = subprocess.run(
            [sys.executable, "-c", code], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=120
        )
        assert completed.returncode == 0, completed.stderr
        assert json.loads(completed.stdout.strip().splitlines()[-1]) == expected, f"PYTHONHASHSEED={seed}"
