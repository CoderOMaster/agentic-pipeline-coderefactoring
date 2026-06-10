import sys
import subprocess
import time
from pathlib import Path
from agno.agent import Agent
from agno.models.openai import OpenAIChat
from agno.tools.websearch import WebSearchTools
from agno.db.postgres import PostgresDb

from config import settings
from src.refactor.toolkit import RefactorToolkit
from src.utils.tracing import observe

# Setup PostgresDb connection
db = PostgresDb(
    db_url=settings.POSTGRES_DB_URL,
    memory_table="refactoring_memory_table",
)

# Initialize self-heal agent
def create_testcase_healer_agent() -> Agent:
    # Use setting models
    model = OpenAIChat(id=settings.DEFAULT_OPENAI_MODEL, temperature=0.1)
        
    return Agent(
        id='test-cases-healer-agent',
        name="Test Cases Healer Agent",
        role="Heals and edits the test cases based on the changes in the code",
        model=model,
        tools=[RefactorToolkit(base_dir=str(settings.BASE_WORKSPACE)), WebSearchTools()],
        instructions="""
        You are a test cases healer. Your task is to generate updated test cases based on the feedback result from errors/outputs received after
        running those Test cases. You also have access to a database where which contains a field "Files Changed" and also the test cases generated.
        Use this db as reference if you need any assistance in fixing Test cases. You will receive feedbacks or outputs from Testing Runner Agent.
        You are also provided with a Refactor Toolkit to refactor the test cases. Use it wisely to fix the test cases.
        
        When fixing test cases:
        1. Read the test file that failed using the RefactorToolkit
        2. Analyze the pytest error output carefully
        3. Identify the root cause (missing imports, incorrect assertions, wrong function calls, etc.)
        4. Use the RefactorToolkit to read imports from the test file itself and fix that file too if required. Example: test_file.py -> from app.database import ObjectIdField -> go to the app/database.py file and see how can it be fixed.
        5. Fix the test file using write_file from RefactorToolkit
        6. Make sure to preserve the test structure and only fix what's broken
        7. Use google search tools to look up error resolution from the internet if you are having issues resolving it too.
        
        IMPORTANT: Use the write_file tool to update the test file directly.
        """
    )


def get_test_files(run_single: bool = False, file_name: str = None) -> list[Path]:
    """Get all test files from the tests directory."""
    tests_dir = settings.BASE_WORKSPACE / "tests"
    test_files = []
    
    if run_single:
        if not file_name:
            raise ValueError("file_name must be provided when run_single is True.")
        file_path = tests_dir / file_name
        if not file_path.exists():
            raise FileNotFoundError(f"Test file {file_name} not found in {tests_dir}")
        test_files.append(file_path)
    else:
        if tests_dir.exists():
            for file in tests_dir.glob("**/*.py"):
                if file.is_file() and file.name.startswith("test_") and file.name != "__init__.py":
                    test_files.append(file)
                    
    return sorted(test_files, key=lambda x: str(x))


def run_pytest(test_file_path: Path, max_output_length: int = 20000) -> tuple[int, str, str]:
    """Run pytest on a specific test file using subprocess."""
    base_dir = settings.BASE_WORKSPACE
    test_file_relative = test_file_path.relative_to(base_dir)
    
    cmd = [
        sys.executable,
        "-m", "pytest",
        "--rootdir", str(base_dir),
        str(test_file_relative),
        "-v",
        "--tb=short",
        "--no-header"
    ]
    
    try:
        result = subprocess.run(
            cmd,
            cwd=str(base_dir),
            capture_output=True,
            text=True,
            timeout=300
        )
        
        stdout = result.stdout[:max_output_length] if len(result.stdout) > max_output_length else result.stdout
        stderr = result.stderr[:max_output_length] if len(result.stderr) > max_output_length else result.stderr
        
        return result.returncode, stdout, stderr
    
    except subprocess.TimeoutExpired:
        return 1, "", f"Test execution timed out after 5 minutes for {test_file_path.name}"
    except Exception as e:
        return 1, "", f"Error running pytest: {str(e)}"


def fix_test_file(test_file_path: Path, error_output: str, attempt: int) -> bool:
    """Send error output to healer agent to fix the test file."""
    base_dir = settings.BASE_WORKSPACE
    test_file_relative = test_file_path.relative_to(base_dir)
    
    prompt = f"""Fix the failing test file: {test_file_relative}

The test file failed with the following error output:

{error_output}
"""    
    try:
        print(f"  [Attempt {attempt}] Sending to self-heal agent...")
        agent = create_testcase_healer_agent()
        agent.print_response(prompt, stream=False)
        print(f"  [Attempt {attempt}] Self-heal agent completed")
        return True
    except Exception as e:
        print(f"  [Attempt {attempt}] Error calling self-heal agent: {e}")
        return False


def process_test_file(test_file_path: Path, max_attempts: int = 5) -> dict:
    """Process a single test file: run, self-heal, repeat."""
    test_file_name = test_file_path.name
    print(f"\n{'='*80}")
    print(f"Processing: {test_file_name}")
    print(f"{'='*80}")
    
    for attempt in range(1, max_attempts + 1):
        print(f"\n[Attempt {attempt}/{max_attempts}] Running pytest...")
        
        return_code, stdout, stderr = run_pytest(test_file_path)
        
        if return_code == 0:
            print(f"✅ SUCCESS: {test_file_name} passed all tests!")
            return {
                "file": test_file_name,
                "status": "success",
                "attempts": attempt,
                "final_output": stdout
            }
        else:
            error_output = f"STDOUT:\n{stdout}\n\nSTDERR:\n{stderr}"
            print(f"❌ FAILED: {test_file_name} (attempt {attempt}/{max_attempts})")
            
            if attempt < max_attempts:
                if fix_test_file(test_file_path, error_output, attempt):
                    print(f"  Waiting before retry...")
                    time.sleep(1)
                else:
                    print(f"  Could not fix test file, skipping to next attempt...")
            else:
                print(f"  Max attempts reached. Giving up on {test_file_name}")
    
    return {
        "file": test_file_name,
        "status": "failed",
        "attempts": max_attempts,
        "final_output": f"{stdout}\n{stderr}"
    }

@observe(name="run_tests_and_heal", type="agent")
def run_tests_and_heal():
    """Main function to run and heal all test cases sequentially."""
    print("TEST FILE PROCESSOR - Running and Fixing Tests One by One")
    test_files = get_test_files(run_single=False)
    
    if not test_files:
        print(f"No test files found in tests directory under {settings.BASE_WORKSPACE}")
        return
    
    print(f"\nFound {len(test_files)} test files to process:")
    for i, test_file in enumerate(test_files, 1):
        print(f"  {i}. {test_file.name}")
        
    results = []
    successful = 0
    failed = 0
    
    for test_file in test_files:
        result = process_test_file(test_file)
        results.append(result)
        
        if result["status"] == "success":
            successful += 1
        else:
            failed += 1
            
    print("SUMMARY")
    print(f"Total test files processed: {len(results)}")
    print(f"✅ Successful: {successful}")
    print(f"❌ Failed: {failed}")
