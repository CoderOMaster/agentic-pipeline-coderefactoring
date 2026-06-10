import json
import re
from openai import OpenAI
from config import settings
from src.utils.tracing import observe

MIGRATION_PROMPT = """
You are creating migration batches for a monolithic codebase.

### INPUT
- Repository structure
- Per-file imports (internal dependencies)
- Per-file summaries

### TASK
Analyze imports to create dependency-ordered batches. Each batch contains files that:
1. Have their dependencies already refactored in previous batches
2. Can be migrated together (similar deployment needs)

### BATCHING LOGIC

**Step 1: Build dependency layers from imports**
- Layer 0: Files with NO internal imports (pure utilities or empty imports)
- Layer 1: Files importing only Layer 0
- Layer 2: Files importing Layer 0-1
- Continue until all files are layered

**Step 2: Classify each file**
- Lambda if: stateless, <50MB deps, event-driven, <5min runtime
- Microservice if: persistent state, >5 importers, >250MB deps

**Step 3: Create batches per layer**
- Group files in same layer with similar deployment needs
- Flag import refactoring if circular deps exist
- When a batch contains microservices, you must specify how a shared Dockerfile should be built and which services consume it; for Lambdas, explicitly mark that no Dockerfile is required.

### OUTPUT SCHEMA
```json
{
  "batches": [
    {
      "batch_id": "batch_1",
      "theme": "Foundation utilities - no dependencies",
      "files": [
        {
          "path": "app/utils/logger.py",
          "service_type": "shared_library",
          "refactoring_strategy": "Extract pure logging utilities, add type hints, remove side effects from import time",
          "reasoning": "reasoning here",
          "dockerfile": {
            "needed": false,
            "services": [],
            "guidance": "Libraries do not require Dockerfiles"
          },
          "imports": [
            {
              "import_path": "os",
              "refactoring_needed": null
            }
          ],
          "deployment": {
            "type": "library",
            "deployment_configuration_info": "Shared across all services"
          }
        }
      ]
    }
  ],
  "summary": {
    "total_batches": 1,
    "total_files": 1,
    "lambda_count": 0,
    "microservice_count": 0,
    "dockerfiles_needed" : 0,
    "shared_library_count": 1
  }
}
```

### CRITICAL RULES
1. **Use imports to determine batch order** - files with fewer internal imports come first
2. **For each import, specify refactoring if needed** - especially for circular deps
3. **Service type per file or batch** - one file = one service type
4. **Microservice Dockerfiles:** when service_type is microservice, set dockerfile.needed = true and describe build guidance. Lambdas must keep dockerfile.needed = false.
5. **Detailed refactoring strategy** - actionable code changes
6. **Flag circular dependencies** - these block migration

Output ONLY valid JSON.
"""

def extract_json(text: str):
    """Extract valid JSON from LLM response."""
    try:
        return json.loads(text)
    except Exception:
        pass

    code_block = re.search(r"```json(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if code_block:
        candidate = code_block.group(1).strip()
        try:
            return json.loads(candidate)
        except Exception:
            pass

    bracket_json = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
    if bracket_json:
        candidate = bracket_json.group(1)
        try:
            return json.loads(candidate)
        except Exception:
            pass

    raise ValueError("No valid JSON could be extracted from LLM response.")

@observe(name="plan_batches", type="agent")
def plan_batches(repo_structure: str, file_summaries: str) -> dict:
    """Send repository data to OpenAI to compute waves and batches."""
    client = OpenAI(api_key=settings.OPENAI_API_KEY)
    
    user_query = f"""
    REPOSITORY STRUCTURE:
    {repo_structure}

    FILE PATH_IMPORTS_SUMMARY:
    {file_summaries}
    """
    
    response = client.chat.completions.create(
        model=settings.DEFAULT_OPENAI_MODEL,
        messages=[
            {"role": "system", "content": MIGRATION_PROMPT},
            {"role": "user", "content": user_query}
        ],
        response_format={"type": "json_object"}
    )
    
    raw_content = response.choices[0].message.content
    return extract_json(raw_content)
