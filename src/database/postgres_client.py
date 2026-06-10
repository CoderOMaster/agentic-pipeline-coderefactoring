import re
import psycopg
from urllib.parse import urlparse
from config import settings

def get_db_config():
    """Parse postgres DB URL and return dict config for psycopg connection."""
    db_url = settings.POSTGRES_DB_URL
    # Handle psycopg vs standard postgresql prefix
    db_url_clean = db_url.replace("postgresql+psycopg2://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")
    parsed = urlparse(db_url_clean)
    
    return {
        "host": parsed.hostname,
        "port": parsed.port or 5432,
        "dbname": parsed.path.lstrip("/"),
        "user": parsed.username,
        "password": parsed.password
    }

def execute_sql(query: str, params: dict = None):
    """Execute SQL query using psycopg and return results as list of dicts or None."""
    db_config = get_db_config()
    with psycopg.connect(**db_config) as conn:
        with conn.cursor() as cur:
            if params:
                # Convert SQLAlchemy-style :name parameters to psycopg's %(name)s format
                psycopg_query = re.sub(r':(\w+)', r'%(\1)s', query)
                cur.execute(psycopg_query, params)
            else:
                cur.execute(query)
            
            conn.commit()
            
            if cur.description:
                columns = [desc[0] for desc in cur.description]
                rows = cur.fetchall()
                return [dict(zip(columns, row)) for row in rows]
            return None

def init_postgres_tables():
    """Initialize custom tables for storing refactoring batch and file results."""
    # Create batch_files table
    execute_sql("""
    CREATE TABLE IF NOT EXISTS batch_files (
        id SERIAL PRIMARY KEY,
        batch_id VARCHAR(50) NOT NULL,
        file_path TEXT NOT NULL,
        status VARCHAR(20) DEFAULT 'pending',
        changes_summary TEXT,
        error_message TEXT,
        started_at TIMESTAMP,
        completed_at TIMESTAMP,
        UNIQUE(batch_id, file_path)
    )
    """)
    
    # Create batch_summary table
    execute_sql("""
    CREATE TABLE IF NOT EXISTS batch_summary (
        batch_id VARCHAR(50) PRIMARY KEY,
        wave INTEGER,
        theme TEXT,
        total_files INTEGER,
        files_completed INTEGER,
        files_failed INTEGER,
        status VARCHAR(20),
        key_changes TEXT,
        notes_for_next_batch TEXT,
        started_at TIMESTAMP,
        completed_at TIMESTAMP
    )
    """)
    print("Postgres tables initialized successfully.")
