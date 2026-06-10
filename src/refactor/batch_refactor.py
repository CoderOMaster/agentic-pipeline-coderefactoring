import json
import time
from datetime import datetime
from typing import Dict, List, Optional, Union
from agno.agent import Agent
from agno.db.postgres import PostgresDb
from agno.models.openai.responses import OpenAIResponses
from agno.models.openai import OpenAIChat
from agno.memory import MemoryManager
from agno.exceptions import ModelRateLimitError

from config import settings
from src.database.postgres_client import execute_sql, init_postgres_tables
from src.refactor.toolkit import RefactorToolkit
from src.utils.tracing import observe

# Setup PostgresDb connection for memories
db = PostgresDb(
    db_url=settings.POSTGRES_DB_URL,
    memory_table="refactoring_memory",
)

file_memory_manager = MemoryManager(
    db=db,
    model=OpenAIResponses(id="gpt-4.1-mini"), # Default model for memory pruning
    system_message="""Store ONLY essential architectural changes between batches.

Format your memory as:
Batch X completed:
- Key change: [ONE sentence about major architectural shift]
- Dependencies: [Files/modules that next batch must import from this batch]
- Warning: [HeadsUp information for next batch which might be needed, if any]

NEVER store:
- Full file contents or code snippets
- Detailed step-by-step changes
- File-by-file lists
""",
    debug_mode=True,
)

def create_agent_for_file(file_path: str, batch_id: str) -> Agent:
    """Create a fresh, isolated agent instance for a specific file refactoring task."""
    agent_name = f"RefactorAgent_{batch_id}_{file_path.replace('/', '_').replace('.', '_')}"
    
    model = OpenAIResponses(id=settings.DEFAULT_OPENAI_MODEL)

    return Agent(
        name=agent_name,
        db=db,
        memory_manager=file_memory_manager,
        add_memories_to_context=False,
        enable_user_memories=True,
        model=model,
        tools=[RefactorToolkit(base_dir=str(settings.BASE_WORKSPACE))],
        num_history_runs=2,
        add_session_summary_to_context=False,
        debug_mode=True,
        debug_level=1,
        instructions="""You are a precise code refactoring specialist processing ONE file at a time.

YOUR MISSION:
Refactor the specified file according to the provided instructions, then STOP immediately.

WORKFLOW FOR EACH FILE:
1. READ the target file using read_file tool
2. ANALYZE the refactor instructions provided in the context
3. REFACTOR the code following the specific code_changes instructions
4. WRITE the refactored content back using write_file tool
5. RESPOND with a 2-3 sentence summary of what changed
6. STOP - do not process other files or ask questions

REFACTORING GUIDELINES:
• Follow the code_changes instructions as specified
• Inspect referenced modules to understand imported symbols before editing (reading imported functions/classes)
• Update import statements per the import_updates pattern
• Maintain backwards compatibility unless explicitly told to break it
• Add type hints and docstrings where missing
• Use Pydantic BaseSettings for configuration when instructed
• Replace global singletons with dependency injection when specified

FILE NAMING RULES:
• Never use Python reserved words (e.g., "lambda" → "aws_lambda")
• Follow existing project naming conventions
• Create __init__.py files for new packages

CONFIGURATION FILES:
• Create Dockerfile wherever mentioned in the input batch information for microservice and store it in correct location.
• Do NOT create terraform files for Lambda functions
• Do NOT create README.md unless critical for package documentation

RESPONSE FORMAT (use this exactly):
✓ Refactored [filename]
Changes: [2-3 sentence summary]
Status: [success/failed]

Remember: You process ONE file per invocation. After completing or failing that file, STOP."""
    )

def extract_file_context(batch: Dict, file_entry: Dict) -> str:
    """Extract file-specific context from batch plan."""
    batch_id = batch.get("batch_id", "unknown")
    description = batch.get("description", "")
    depends_on = batch.get("depends_on_batches", [])
    file_path = file_entry.get("path", "unknown") if isinstance(file_entry, dict) else file_entry
    service_type = file_entry.get("service_type", "unknown") if isinstance(file_entry, dict) else "unknown"
    reasoning = file_entry.get("reasoning", "") if isinstance(file_entry, dict) else ""
    file_strategy = file_entry.get("refactoring_strategy") or file_entry.get("strategy") or "" if isinstance(file_entry, dict) else ""
    file_code_changes = file_entry.get("suggested_changes", []) if isinstance(file_entry, dict) else []
    validation_notes = file_entry.get("validation_notes", []) if isinstance(file_entry, dict) else []
    imports = file_entry.get("imports", []) if isinstance(file_entry, dict) else []
    dockerfile_info = file_entry.get("dockerfile", {}) if isinstance(file_entry, dict) else {}
    deployment_meta = file_entry.get("deployment", {}) if isinstance(file_entry, dict) else {}
    
    refactor = batch.get("refactor_strategy", {})
    code_changes = refactor.get("code_changes", [])
    import_updates = refactor.get("import_updates", {})
    
    deployment = batch.get("deployment_config", {})
    configs_to_create = deployment.get("configs_to_create", [])
    
    file_config = None
    for config in configs_to_create:
        if config.get("file", "") == file_path:
            file_config = config
            break
    
    context = f"""BATCH: {batch_id}
FILE: {file_path}
SERVICE TYPE: {service_type}
REASONING: {reasoning}

OBJECTIVE: {description}

FILE STRATEGY:
{file_strategy}

FILE-SPECIFIC CHANGES:
"""
    for i, change in enumerate(file_code_changes, 1):
        context += f"{i}. {change}\n"
    
    if validation_notes:
        context += "\nVALIDATION NOTES:\n"
        for note in validation_notes:
            context += f"- {note}\n"

    if imports:
        context += "\nINTERNAL IMPORTS:\n"
        for imp in imports:
            context += f"- {imp}\n"

    if dockerfile_info:
        context += f"""
DOCKERFILE:
• Needed: {dockerfile_info.get('needed')}
• Services: {', '.join(dockerfile_info.get('services', []))}
• Guidance: {dockerfile_info.get('guidance', 'N/A')}
"""
    if deployment_meta:
        context += f"""
DEPLOYMENT INFO:
• Type: {deployment_meta.get('type', 'N/A')}
• Details: {deployment_meta.get('deployment_configuration_info', 'N/A')}
"""
    context += "\nBATCH-LEVEL CODE CHANGES:\n"
    for i, change in enumerate(code_changes, 1):
        context += f"{i}. {change}\n"
    
    if import_updates:
        context += f"""
IMPORT PATTERN UPDATE:
• Old: {import_updates.get('old_pattern', 'N/A')}
• New: {import_updates.get('new_pattern', 'N/A')}
"""
    if file_config:
        context += f"""
FILE CREATION INSTRUCTIONS:
• Type: {file_config.get('type', 'file')}
• Guidance: {file_config.get('content_guidance', 'Create according to best practices')}
"""
    if depends_on:
        context += f"""
DEPENDENCIES: This batch depends on {', '.join(depends_on)}
→ Check memory for what changed in those batches if needed
"""
    return context.strip()

def get_previous_batch_notes(current_batch_id: str) -> Optional[str]:
    """Get notes from the immediately previous batch."""
    try:
        current_num = float(current_batch_id)
        prev_num = current_num - 0.1
        
        result = execute_sql(
            "SELECT notes_for_next_batch FROM batch_summary WHERE batch_id = :batch_id",
            {"batch_id": f"{prev_num:.1f}"}
        )
        if result and len(result) > 0:
            return result[0].get('notes_for_next_batch')
        return None
    except:
        return None

def store_file_result(batch_id: str, file_path: str, status: str, summary: str = "", error: str = ""):
    """Store individual file processing result in Postgres."""
    execute_sql("""
        INSERT INTO batch_files (batch_id, file_path, status, changes_summary, error_message, completed_at)
        VALUES (:batch_id, :file_path, :status, :summary, :error, :completed_at)
        ON CONFLICT (batch_id, file_path) 
        DO UPDATE SET 
            status = EXCLUDED.status,
            changes_summary = EXCLUDED.changes_summary,
            error_message = EXCLUDED.error_message,
            completed_at = EXCLUDED.completed_at
    """, {
        "batch_id": batch_id,
        "file_path": file_path,
        "status": status,
        "summary": summary,
        "error": error,
        "completed_at": datetime.now(),
    })

@observe(name="process_file_with_retry", type="span")
def process_file_with_retry(file_context: str, batch_id: str, file_path: str, max_retries: int = 2) -> Dict:
    """Process a single file with retry logic and full agent isolation."""
    for attempt in range(max_retries):
        try:
            started_at = datetime.now()
            execute_sql("""
                INSERT INTO batch_files (batch_id, file_path, status, started_at)
                VALUES (:batch_id, :file_path, :status, :started_at)
                ON CONFLICT (batch_id, file_path) 
                DO UPDATE SET status = 'processing', started_at = :started_at
            """, {
                "batch_id": batch_id,
                "file_path": file_path,
                "status": 'processing',
                "started_at": started_at
            })
            
            agent = create_agent_for_file(file_path, batch_id)
            response = agent.run(file_context, stream=False)
            content = response.content if hasattr(response, 'content') else str(response)
            
            return {
                'status': 'success',
                'summary': content,
                'error': None
            }
        except ModelRateLimitError as e:
            if attempt < max_retries - 1:
                wait_time = 60 * (attempt + 1)
                print(f"    ⏳ Rate limit hit. Waiting {wait_time}s (attempt {attempt + 1}/{max_retries})")
                time.sleep(wait_time)
            else:
                return {
                    'status': 'failed',
                    'summary': '',
                    'error': f"Rate limit exceeded after {max_retries} attempts"
                }
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"    ⚠️  Error on attempt {attempt + 1}: {str(e)[:100]}")
                time.sleep(10)
            else:
                return {
                    'status': 'failed',
                    'summary': '',
                    'error': str(e)[:500]
                }
    return {'status': 'failed', 'summary': '', 'error': 'Max retries exceeded'}

@observe(name="process_batch_file_by_file", type="agent")
def process_batch_file_by_file(batch: Dict, batch_index: Union[int, str]):
    """Process all files in a batch sequentially."""
    batch_id = batch.get('batch_id', str(batch_index))
    files = batch.get('files', [])
    
    print(f"\n{'='*80}")
    print(f"BATCH {batch_id}: {batch.get('description', batch.get('theme', ''))}")
    theme = batch.get("theme", batch.get("description", ""))
    print(f"Theme: {theme}")
    print(f"Files to process: {len(files)}")
    print(f"{'='*80}\n")
    
    started_at = datetime.now()
    execute_sql("""
        INSERT INTO batch_summary (batch_id, wave, theme, total_files, files_completed, files_failed, status, started_at)
        VALUES (:batch_id, :wave, :theme, :total_files, :files_completed, :files_failed, :status, :started_at)
        ON CONFLICT (batch_id) DO UPDATE SET status = 'processing', started_at = :started_at
    """, {
        "batch_id": batch_id,
        "wave": None,
        "theme": theme,
        "total_files": len(files),
        "files_completed": 0,
        "files_failed": 0,
        "status": 'processing',
        "started_at": started_at
    })
    
    prev_notes = get_previous_batch_notes(batch_id)
    if prev_notes:
        print(f"📋 Notes from previous batch:\n{prev_notes}\n")
    
    completed = 0
    failed = 0
    
    for idx, file_entry in enumerate(files, 1):
        file_path = file_entry if isinstance(file_entry, str) else file_entry.get("path", "unknown")
        print(f"[{idx}/{len(files)}] Processing: {file_path}")
        
        if isinstance(file_entry, dict):
            file_context = extract_file_context(batch, file_entry)
        else:
            file_context = extract_file_context(batch, {"path": file_path})
        
        if prev_notes:
            file_context = f"{prev_notes}\n\n{file_context}"
        
        result = process_file_with_retry(file_context, batch_id, file_path)
        
        store_file_result(batch_id, file_path, result['status'], result['summary'], result['error'] or "")
        
        if result['status'] == 'success':
            completed += 1
            print(f"  ✓ Success")
        else:
            failed += 1
            print(f"  ✗ Failed: {result['error'][:100]}")
        
        if idx < len(files):
            time.sleep(2)
            
    execute_sql("""
        UPDATE batch_summary 
        SET files_completed = :files_completed, files_failed = :files_failed, status = :status, completed_at = :completed_at
        WHERE batch_id = :batch_id
    """, {
        "files_completed": completed,
        "files_failed": failed,
        "status": 'completed',
        "completed_at": datetime.now(),
        "batch_id": batch_id
    })
    
    print(f"BATCH {batch_id} COMPLETE")
    print(f"  ✓ Completed: {completed}/{len(files)}")
    print(f"  ✗ Failed: {failed}/{len(files)}")

def run_batch_refactor(batch_result_path: str, target_batch_id: Optional[str] = None):
    """Run refactoring on batches loaded from JSON file."""
    init_postgres_tables()
    
    try:
        with open(batch_result_path, "r") as f:
            batch_result = json.load(f)
    except Exception as e:
        print(f"Error loading batch results: {e}")
        return

    start_time = time.time()
    
    # If a specific batch ID is targeted
    if target_batch_id:
        selected = None
        # Support both wave structures (migration_batches list or flat batches list)
        if "migration_batches" in batch_result:
            for wave in batch_result.get("migration_batches", []):
                for batch in wave.get("batches", []):
                    if batch.get("batch_id") == target_batch_id:
                        selected = batch
                        break
                if selected:
                    break
        else:
            for batch in batch_result.get("batches", []):
                if batch.get("batch_id") == target_batch_id:
                    selected = batch
                    break
                    
        if selected:
            process_batch_file_by_file(selected, target_batch_id)
        else:
            print(f"Target batch ID {target_batch_id} not found in {batch_result_path}")
            
    # Process all batches
    else:
        batches_list = []
        if "migration_batches" in batch_result:
            for wave in batch_result.get("migration_batches", []):
                batches_list.extend(wave.get("batches", []))
        else:
            batches_list = batch_result.get("batches", [])
            
        total_batches = 0
        total_files = 0
        for idx, batch in enumerate(batches_list, 1):
            theme = batch.get("theme", batch.get("description", ""))
            print(f"\n📦 BATCH {batch.get('batch_id', idx)}: {theme}")
            
            total_batches += 1
            total_files += len(batch.get('files', []))
            
            process_batch_file_by_file(batch, batch.get('batch_id', idx))
            
            if idx < len(batches_list):
                print("⏳ Cooling down 30s before next batch...\n")
                time.sleep(30)
                
        elapsed = time.time() - start_time
        print("REFACTORING WAVE COMPLETE")
        print(f"  Total batches processed: {total_batches}")
        print(f"  Total files processed: {total_files}")
        print(f"  Time elapsed: {elapsed/60:.1f} minutes")
