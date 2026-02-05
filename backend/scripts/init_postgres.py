import os
from datetime import datetime

import psycopg2
from psycopg2.extras import Json
from dotenv import load_dotenv


def init_schema(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                current_node TEXT,
                created_at TIMESTAMPTZ NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL,
                messages JSONB NOT NULL,
                tool_calls JSONB NOT NULL,
                approvals JSONB NOT NULL,
                errors JSONB NOT NULL,
                data JSONB NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS run_snapshots (
                id SERIAL PRIMARY KEY,
                run_id TEXT NOT NULL,
                node TEXT NOT NULL,
                state JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs (
                id SERIAL PRIMARY KEY,
                run_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor TEXT,
                detail JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS timeline_events (
                id SERIAL PRIMARY KEY,
                run_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor TEXT,
                payload JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL
            )
            """
        )


def seed_data(conn) -> None:
    now = datetime.utcnow().isoformat()
    run_id = "run_seed_0001"
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM runs WHERE run_id = %s", (run_id,))
        if cur.fetchone():
            print("Seed run already exists.")
            return
        cur.execute(
            """
            INSERT INTO runs
            (run_id, status, current_node, created_at, updated_at, messages,
             tool_calls, approvals, errors, data)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                run_id,
                "awaiting_approval",
                "approval",
                now,
                now,
                Json([]),
                Json([]),
                Json([]),
                Json([]),
                Json(
                    {
                        "source": "seed",
                        "metadata": {},
                        "orchestration_state": {"intent": "create_ticket"},
                    }
                ),
            ),
        )
        cur.execute(
            """
            INSERT INTO run_snapshots (run_id, node, state, created_at)
            VALUES (%s, %s, %s, %s)
            """,
            (run_id, "intent_router", Json({"intent": "create_ticket"}), now),
        )
        cur.execute(
            """
            INSERT INTO audit_logs (run_id, event_type, actor, detail, created_at)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (run_id, "seed_created", "system", Json({"note": "seed run"}), now),
        )
    print("Seed data inserted.")


def main() -> None:
    load_dotenv()
    conn = psycopg2.connect(
        dbname=os.getenv("POSTGRES_DB"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        host=os.getenv("POSTGRES_SERVER"),
        port=os.getenv("POSTGRES_PORT", "5432"),
    )
    conn.autocommit = True
    init_schema(conn)
    seed_data(conn)
    conn.close()


if __name__ == "__main__":
    main()
