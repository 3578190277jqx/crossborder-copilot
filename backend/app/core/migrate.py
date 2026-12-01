"""Prepare database prerequisites and upgrade the schema to Alembic head."""

from alembic import command
from alembic.config import Config

from app.core.config import BACKEND_DIR
from app.core.database import ensure_pgvector


def main() -> None:
    ensure_pgvector()
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(config, "head")


if __name__ == "__main__":
    main()
