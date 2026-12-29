"""Write a migration for the difference between the current migrations and the tables in db.py."""

import sys
import tempfile
from pathlib import Path

import sqlalchemy as sa
from alembic import command

from hosted_agent.db import alembic_config

with tempfile.TemporaryDirectory() as directory:
    engine = sa.create_engine(f"sqlite:///{(Path(directory) / 'schema.db').as_posix()}")
    with engine.begin() as connection:
        config = alembic_config()
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    with engine.begin() as connection:
        config = alembic_config()
        config.attributes["connection"] = connection
        number = len(list((Path(config.get_main_option("script_location")) / "versions").glob("*.py"))) + 1
        command.revision(config, sys.argv[1], autogenerate=True, rev_id=f"{number:04}")
    engine.dispose()
