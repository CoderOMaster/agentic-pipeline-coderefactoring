import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import List, Dict, Optional
from sqlalchemy import create_engine, text

from config import settings
from src.testing.generator import process_batch_file_row

def get_batch_files(db_url: str = None, batch_id: Optional[str] = None) -> List[Dict]:
    """Fetch rows from batch_files table where status is success."""
    if db_url is None:
        db_url = settings.POSTGRES_DB_URL
        
    # Replace psycopg with psycopg2 for SQLAlchemy compatibility if needed
    db_url_clean = db_url.replace("postgresql+psycopg://", "postgresql+psycopg2://")
    engine = create_engine(db_url_clean)
    
    with engine.connect() as conn:
        if batch_id:
            query = text("""
                SELECT id, batch_id, file_path, status, changes_summary, 
                       error_message, started_at, completed_at
                FROM batch_files 
                WHERE batch_id = :batch_id AND status = 'success'
                ORDER BY id
            """)
            result = conn.execute(query, {"batch_id": batch_id})
        else:
            query = text("""
                SELECT id, batch_id, file_path, status, changes_summary, 
                       error_message, started_at, completed_at
                FROM batch_files 
                WHERE status = 'success'
                ORDER BY id
            """)
            result = conn.execute(query)
        
        return [dict(row._mapping) for row in result]


async def process_all_rows(batch_id: Optional[str] = None):
    """Process all batch_files rows in batches, concurrently."""
    rows = get_batch_files(batch_id=batch_id)
    print(f"Found {len(rows)} files to process for testing\n")
    
    if not rows:
        return

    BATCH_SIZE = 10

    with ThreadPoolExecutor(max_workers=BATCH_SIZE) as executor:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i + BATCH_SIZE]
            print(f"Processing test batch {i // BATCH_SIZE + 1}/{(len(rows) + BATCH_SIZE - 1) // BATCH_SIZE} ({len(batch)} files)")
            print("-" * 40)

            loop = asyncio.get_running_loop()
            tasks = [
                loop.run_in_executor(executor, process_batch_file_row, row)
                for row in batch
            ]
            
            results = await asyncio.gather(*tasks)

            for j, result in enumerate(results):
                print(f"[{i + j + 1}/{len(rows)}] {batch[j]['file_path']}")
                print(result)
                print()
    
    print("\nAll test generation batches processed.")

def run_concurrent_test_gen(batch_id: Optional[str] = None):
    """Entry point to run concurrent test generation."""
    asyncio.run(process_all_rows(batch_id))
