import datetime
import uuid
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from backend.config import ROOT, settings

pool = None

ALLOWED_STATUS = {
    "submitted": ["processing"],
    "processing": ["evaluation_completed", "failed"],
    "evaluation_completed": ["approved", "revision_required"],
    "revision_required": ["processing"],
    "approved": ["publishing"],
    "publishing": ["published", "scheduled", "failed"],
    "scheduled": [],
    "published": [],
    "failed": ["processing", "publishing"],
}


def open_pool():
    global pool
    if pool is None:
        pool = ConnectionPool(
            conninfo=settings.database_url,
            kwargs={"row_factory": dict_row},
            min_size=1,
            max_size=5,
            open=True,
        )


def close_pool():
    global pool
    if pool is not None:
        pool.close()
        pool = None


def split_sql(script):
    statements = []
    current = []
    for line in script.splitlines():
        if line.strip().startswith("--"):
            continue
        current.append(line)
        if line.strip().endswith(";"):
            statement = "\n".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
    return statements


def init_schema():
    script = (ROOT / "database" / "schema.sql").read_text()
    with pool.connection() as conn:
        for statement in split_sql(script):
            conn.execute(statement)
        conn.commit()


def fetch_one(query, params=()):
    with pool.connection() as conn:
        row = conn.execute(query, params).fetchone()
        conn.commit()
        return row


def fetch_all(query, params=()):
    with pool.connection() as conn:
        rows = conn.execute(query, params).fetchall()
        conn.commit()
        return rows


def execute(query, params=()):
    with pool.connection() as conn:
        conn.execute(query, params)
        conn.commit()


@contextmanager
def transaction():
    with pool.connection() as conn:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def change_status(article_id, new_status, failure_reason=None):
    row = fetch_one("SELECT overall_status FROM articles WHERE id = %s", (article_id,))
    if row is None:
        raise ValueError("Article not found")
    current = row["overall_status"]
    if new_status not in ALLOWED_STATUS.get(current, []):
        raise ValueError("Cannot change status from " + current + " to " + new_status)
    execute(
        """
        UPDATE articles
        SET overall_status = %s, failure_reason = %s, updated_at = NOW()
        WHERE id = %s
        """,
        (new_status, failure_reason, article_id),
    )


def clean(value):
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    return value


def clean_row(row):
    if row is None:
        return None
    return {key: clean(value) for key, value in row.items()}


def clean_rows(rows):
    return [clean_row(row) for row in rows]


def as_json(value):
    return Jsonb(value)
