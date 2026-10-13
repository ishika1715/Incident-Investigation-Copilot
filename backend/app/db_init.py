"""``python -m app.db_init`` creates the SQLite database and tables without starting the server."""

from app.config import get_settings
from app.database import create_db_engine, init_db


def main() -> None:
    settings = get_settings()
    engine = create_db_engine(settings)
    init_db(engine)
    engine.dispose()
    print(f"Database initialised at {settings.database_url}")


if __name__ == "__main__":
    main()
