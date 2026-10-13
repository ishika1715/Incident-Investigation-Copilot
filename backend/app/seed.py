"""Load the fictional scenarios in ``sample_data/`` through the same code paths as the API.

    python -m app.seed            # refuses to run if incidents already exist
    python -m app.seed --reset    # drops and recreates every table first
"""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.config import BACKEND_DIR, Settings, get_settings
from app.database import create_db_engine, create_session_factory, init_db
from app.errors import AppError
from app.models import Base, Incident
from app.schemas import IncidentCreate
from app.services.analysis import run_analysis
from app.services.incidents import create_incident
from app.services.ingestion import format_from_filename, import_evidence

SAMPLE_DATA_DIR = BACKEND_DIR.parent / "sample_data"


@dataclass
class SeededScenario:
    name: str
    reference: str
    imported: int
    duplicates: int
    outcome: str | None = None
    leading_hypothesis: str | None = None


def seed_scenarios(
    session: Session, settings: Settings, sample_dir: Path = SAMPLE_DATA_DIR, *, analyze: bool = True
) -> list[SeededScenario]:
    results = []
    for scenario_file in sorted(sample_dir.glob("*/scenario.json")):
        scenario = json.loads(scenario_file.read_text(encoding="utf-8"))
        incident = create_incident(session, IncidentCreate(**scenario["incident"]))
        imported = duplicates = 0
        for evidence in scenario.get("evidence", []):
            path = scenario_file.parent / evidence["file"]
            outcome = import_evidence(
                session,
                incident,
                path.read_bytes(),
                format_from_filename(path.name),
                filename=path.name,
                timezone_name=evidence.get("timezone"),
                max_records=settings.max_import_records,
            )
            imported += outcome.evidence_import.imported_count
            duplicates += outcome.evidence_import.duplicate_count
        seeded = SeededScenario(scenario_file.parent.name, incident.reference, imported, duplicates)
        if analyze:
            result = run_analysis(session, incident).run.result
            seeded.outcome = result["outcome"]
            if result["outcome"] == "hypotheses_ranked":
                seeded.leading_hypothesis = result["hypotheses"][0]["title"]
        results.append(seeded)
    return results


def _reset(engine: Engine) -> None:
    Base.metadata.drop_all(engine)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="drop all tables before seeding")
    args = parser.parse_args(argv)

    settings = get_settings()
    engine = create_db_engine(settings)
    if args.reset:
        _reset(engine)
    init_db(engine)
    with create_session_factory(engine)() as session:
        if session.scalar(select(func.count(Incident.id))):
            print("Database already contains incidents; re-run with --reset to start over.", file=sys.stderr)
            return 1
        try:
            results = seed_scenarios(session, settings)
        except AppError as exc:
            session.rollback()
            print(f"Seeding failed: {exc.detail}", file=sys.stderr)
            for error in exc.errors[:20]:
                print(f"  record {error.record} {error.field or ''}: {error.message}", file=sys.stderr)
            return 1
        session.commit()
    engine.dispose()
    for r in results:
        print(f"{r.reference}  {r.name:<24} {r.imported:>3} events imported, {r.duplicates} duplicates skipped")
        print(f"           analysis: {r.outcome}" + (f" -> {r.leading_hypothesis}" if r.leading_hypothesis else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
