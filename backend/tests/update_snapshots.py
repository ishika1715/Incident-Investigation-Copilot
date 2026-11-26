"""Full-result engine snapshots for the bundled sample scenarios.

Importing this module has no side effects; ``compute_scenario_results`` is shared with the tests.
Regenerate the stored snapshots (only after an intentional engine change and ENGINE_VERSION bump):

    python -m tests.update_snapshots

Snapshots are regression guards: they record what the engine currently does, not proof that it is correct.
"""

import json
from pathlib import Path

from sqlalchemy import select

import app.engine as engine_pkg
from app.config import Settings
from app.database import create_db_engine, create_session_factory, init_db
from app.engine.engine import analyze
from app.models import Incident
from app.seed import seed_scenarios
from app.services.analysis import load_engine_input

SNAPSHOT_DIR = Path(__file__).resolve().parent / "snapshots"


def compute_scenario_results() -> dict[str, dict]:
    """Seed every scenario into a private in-memory database and return ``{scenario: engine result}``.

    Uses only production code paths; nothing is written to disk and no analysis run is stored.
    Each result is passed through a JSON round-trip so it compares exactly like the stored file.
    """
    settings = Settings(_env_file=None, database_url="sqlite://")
    engine = create_db_engine(settings)
    init_db(engine)
    results: dict[str, dict] = {}
    try:
        with create_session_factory(engine)() as session:
            for seeded in seed_scenarios(session, settings, analyze=False):
                incident = session.scalars(select(Incident).where(Incident.reference == seeded.reference)).one()
                result = analyze(load_engine_input(session, incident))
                results[seeded.name] = json.loads(json.dumps(result, sort_keys=True))
    finally:
        engine.dispose()
    return results


def snapshot_payload(name: str, result: dict) -> dict:
    return {"scenario": name, "engine_version": engine_pkg.ENGINE_VERSION, "result": result}


def render_snapshot(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def main() -> None:
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    for name, result in sorted(compute_scenario_results().items()):
        path = SNAPSHOT_DIR / f"{name}.json"
        path.write_text(render_snapshot(snapshot_payload(name, result)), encoding="utf-8")
        print(f"wrote {path.relative_to(SNAPSHOT_DIR.parent.parent)} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
