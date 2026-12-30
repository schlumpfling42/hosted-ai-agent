"""Copies everything from the SQLite database into the one in DATABASE_URL, such as a new PostgreSQL.

Stop the service first, then run: python -m hosted_agent.copy_database [path of the SQLite file]
"""

import asyncio
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from sqlalchemy import func, insert, select

from .config import Settings
from .db import Base, Database, User

BATCH = 200


async def copy(source: Path, target_url: str) -> dict[str, int]:
    """Copies all or nothing, and returns the number of rows in each table. The source stays as it is."""
    if not source.is_file():
        raise ValueError(f"There is no database at {source}")
    if target_url.startswith("sqlite"):
        raise ValueError("DATABASE_URL still points to SQLite")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        # Work on a copy, because the source may first need the newest tables.
        working = Path(directory) / "copy.db"
        with closing(sqlite3.connect(source)) as original, closing(sqlite3.connect(working)) as duplicate:
            original.backup(duplicate)
        old, new = Database(f"sqlite+aiosqlite:///{working.as_posix()}"), Database(target_url)
        try:
            await old.migrate()
            await new.migrate()
            return await _copy_rows(old, new)
        finally:
            await old.close()
            await new.close()


async def _copy_rows(old: Database, new: Database) -> dict[str, int]:
    counts = {}
    async with old.engine.connect() as reader, new.engine.begin() as writer:
        if await writer.scalar(select(func.count()).select_from(User)):
            raise ValueError("The new database already has data in it, so nothing was copied")
        for table in Base.metadata.sorted_tables:
            rows = await reader.stream(select(table))
            async for batch in rows.mappings().partitions(BATCH):
                await writer.execute(insert(table), [dict(row) for row in batch])
            count = select(func.count()).select_from(table)
            counts[table.name] = await reader.scalar(count)
            if await writer.scalar(count) != counts[table.name]:
                raise ValueError(f"Not every row of {table.name} arrived, so nothing was copied")
    return counts


def main() -> None:
    settings = Settings()
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else settings.sqlite_file
    try:
        counts = asyncio.run(copy(source, settings.database_url))
    except ValueError as error:
        sys.exit(f"Error: {error}")
    for name, count in counts.items():
        print(f"{count:8} {name}")
    print(f"Copied. {source} is unchanged, so you can go back to it.")


if __name__ == "__main__":
    main()
