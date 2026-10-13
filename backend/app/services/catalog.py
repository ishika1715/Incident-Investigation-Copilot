"""Lookup-or-create for Service rows, keyed by normalised name."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Service


def get_or_create_services(session: Session, names: set[str]) -> dict[str, Service]:
    """Return ``{name: Service}`` for already-normalised names, creating any that are missing."""
    if not names:
        return {}
    found = {s.name: s for s in session.scalars(select(Service).where(Service.name.in_(names)))}
    for name in sorted(names - found.keys()):
        found[name] = Service(name=name)
        session.add(found[name])
    session.flush()
    return found
