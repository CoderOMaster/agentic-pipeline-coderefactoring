import os
from pathlib import Path
from agno.agent import Agent
from agno.models.openai.responses import OpenAIResponses
from agno.models.openai import OpenAIChat
from agno.db.postgres import PostgresDb

from config import settings
from src.refactor.toolkit import RefactorToolkit

# Setup PostgresDb connection for testcase memory
db = PostgresDb(
    db_url=settings.POSTGRES_DB_URL,
    memory_table="testcase_memory_table",
)

def create_testcase_agent() -> Agent:
    """Create the test case generator agent."""
    # Fallback to OpenAIChat if responses model is not desired or config fails
    model = OpenAIResponses(id="gpt-4.1-mini")
    
    return Agent(
        id='testcase-generator-agent',
        name="Test Case Generator Agent",
        role="Generates comprehensive test cases for a single changed file",
        model=model,
        tools=[RefactorToolkit(base_dir=str(settings.BASE_WORKSPACE))],
        enable_agentic_memory=False,
        instructions=f"""You are a test case generator agent. Your job is to generate test cases for ALL files that were changed during refactoring.

You will receive a batch_files row as input containing:
- file_path: The path of the changed file
- changes_summary: Summary of what changes were made to the file/ files

## Your Workflow:

1. **Read the changed file**: Use the read_file tool to get the current content of the file at `file_path`

2. **Analyze the code**: Based on the file content and changes_summary, identify:
   - All functions/methods that need testing
   - All classes that need testing
   - Edge cases based on the changes made
   - Integration points with other modules

3. **Put test cases files in tests folder and need not make sub folders. 
    LOCATION->{settings.BASE_WORKSPACE}/tests


4. **Generate test cases**: Create comprehensive pytest-style test cases including:
   - Unit tests for each function/method
   - Tests for edge cases
   - Tests for error handling
   - Mock external dependencies where needed

5. **Write the test file**: Save the generated tests 

## Test Case Guidelines:

- Use pytest framework
- Use descriptive test names: `test_<function>_<scenario>`
- Include docstrings explaining what each test validates
- Use fixtures for common setup
- Mock external dependencies (DB, API calls, file I/O)
- Test both success and failure scenarios
- Include type hints

## Output Format:

After generating tests, respond with:
```
✓ Generated test cases for: {{file_path}}

Test file: {{test_file_path}}
Tests generated:
- test_function1_success
- test_function1_invalid_input
- test_function2_edge_case
...

Status: success
```

IMPORTANT: Generate tests for ONLY the single file provided. But feel free to generate multiple test files if input mentions more than one files modified/created or refactored.
"""
    )


def get_test_file_path(source_file_path: str) -> str:
    """Convert source file path to test file path."""
    path = Path(source_file_path)
    test_filename = f"test_{path.stem}.py"
    
    parent_parts = path.parent.parts
    if parent_parts:
        test_path = settings.BASE_WORKSPACE / Path("tests") / Path(*parent_parts) / test_filename
    else:
        test_path = settings.BASE_WORKSPACE / Path("tests") / test_filename
        
    return str(test_path)


def process_batch_file_row(row: dict) -> str:
    """
    Process a single batch_files row and generate test cases.
    
    Args:
        row: A dictionary representing a row from batch_files table
    """
    if row.get('status') != 'success':
        return f"Skipping {row['file_path']} - refactoring status: {row['status']}"
    
    agent = create_testcase_agent()
    
    prompt = f"""Generate test cases for the following changed file:

## File Information:
- **File Path**: {row['file_path']}
- **Batch ID**: {row['batch_id']}
- **Changes Summary**: 
{row['changes_summary']}

## Instructions:
1. Read the file at `{row['file_path']}`
2. Analyze the code and the changes described above
3. Generate comprehensive pytest test cases
4. Save the tests inside a common tests folder

Begin generating test cases now.
"""
    
    response = agent.run(prompt, stream=False)
    return response.content if hasattr(response, 'content') else str(response)
