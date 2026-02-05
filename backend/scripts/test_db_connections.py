import os

import psycopg2
from dotenv import load_dotenv


def test_postgres() -> None:
    try:
        conn = psycopg2.connect(
            dbname=os.getenv("POSTGRES_DB"),
            user=os.getenv("POSTGRES_USER"),
            password=os.getenv("POSTGRES_PASSWORD"),
            host=os.getenv("POSTGRES_SERVER"),
            port=os.getenv("POSTGRES_PORT", "5432"),
        )
        print("✅ PostgreSQL connection successful!")
        conn.close()
    except Exception as exc:
        print(f"❌ PostgreSQL connection failed: {exc}")


def main() -> None:
    dotenv_loaded = load_dotenv()
    print(f".env loaded: {dotenv_loaded}")
    print("POSTGRES_SERVER:", os.getenv("POSTGRES_SERVER"))
    print("POSTGRES_DB:", os.getenv("POSTGRES_DB"))
    test_postgres()


if __name__ == "__main__":
    main()
