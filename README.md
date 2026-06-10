# Agentic Code Refactoring & Dockerization Pipeline

A comprehensive, multi-phase agentic pipeline designed to construct a Knowledge Graph (Neo4j) of a codebase, analyze its structure, partition refactoring tasks into dependency-ordered waves/batches, refactor components for Lambda/Microservices, generate pytest test cases, self-heal tests based on execution errors, and generate & self-heal Dockerfiles.

---

## Restructured Package Layout

```
├── config/
│   └── settings.py              # Centralized configuration (Neo4j, Postgres, OpenAI, API keys)
├── src/
│   ├── database/
│   │   ├── neo4j_client.py      # Neo4j connections and cypher query tools
│   │   └── postgres_client.py   # Postgres batch logs database client
│   ├── kg_pipeline/
│   │   ├── extractor.py         # Language detection, tree-sitter AST, and OpenAI file analysis
│   │   ├── builder.py           # Universal Knowledge Graph builder in Neo4j
│   │   └── exporter.py          # Markdown structure & summaries exporter
│   ├── batching/
│   │   ├── planner.py           # Cluster codebase files into refactoring waves
│   │   └── mapper.py            # Map files to Lambda or Microservice architectures
│   ├── refactor/
│   │   ├── toolkit.py           # Agno tool implementations for filesystem operations
│   │   ├── parallel_refactor.py # Neo4j parallel thread-pool based refactor runner
│   │   └── batch_refactor.py    # Agno wave-based sequential refactor runner with memory
│   ├── docker/
│   │   ├── generator.py         # Dockerfile generator based on Neo4j analysis
│   │   ├── healer.py            # Self-healing Docker build loop
│   │   └── auto_builder.py      # Automated Repomix-to-Docker builder
│   └── testing/
│       ├── generator.py         # Pytest generator agent
│       ├── healer.py            # Test suite executor and self-healer loop
│       └── batch_runner.py      # Concurrent batch test suite generator
├── main.py                      # Unified pipeline CLI orchestrator entrypoint
├── requirements.txt             # Project requirements file
└── .env.example                 # Template for configuration settings
```

---

## Installation & Setup

1. Clone or download this project.
2. Install the python dependencies (preferably inside a virtual environment):
   ```bash
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and configure your API keys and database connections:
   ```bash
   cp .env.example .env
   ```
4. Verify the CLI execution:
   ```bash
   python main.py --help
   ```

---

## Workflow Guide (CLI Commands)

The pipeline is split into distinct subcommands available via the `main.py` orchestrator:

### 1. Build Knowledge Graph (`build-kg`)
Parses the files in the codebase (detects Python, Rust, Go, JS, TS, Bash), extracts their functions, classes, calls, imports using Tree-sitter, and registers them in Neo4j.
```bash
python main.py build-kg --base-dir /path/to/target/codebase
```

### 2. Export Summaries (`export-summaries`)
Generates the directory tree and queries Neo4j to export file path summaries in Markdown.
```bash
python main.py export-summaries --repo /path/to/target/codebase --output file_summaries.md
```

### 3. Plan Batches (`plan-batches`)
Constructs wave plans and orders them based on import dependencies, grouping tasks into logical batches.
```bash
python main.py plan-batches --structure-file repo_structure.md --summary-file file_summaries_with_imports.md --output batch_result.json
```

### 4. Execute Refactoring (`refactor` & `parallel-refactor`)
Refactors the codebase. You can refactor files wave-by-wave utilizing Postgres memory or refactor them in parallel:
```bash
# Wave/Batch refactoring using Agno agent memory:
python main.py refactor --plan-file batch_result.json --batch-id batch_1

# Parallel Neo4j-based refactoring:
python main.py parallel-refactor --repo-name app --workers 5
```

### 5. Generate and Heal Tests (`generate-tests` & `run-tests`)
Generates unit/integration tests for the modified files and automatically runs them, feeding any execution errors back to a healer agent to fix the tests in-place:
```bash
# Generate test files:
python main.py generate-tests --batch-id 1.1

# Run tests and self-heal failing test cases:
python main.py run-tests
```

### 6. Dockerfile Generation & Healing (`docker-gen`, `docker-heal` & `auto-docker`)
Generates Dockerfiles for your microservices, builds them, and heals them based on docker compile outputs:
```bash
# Generate Dockerfile:
python main.py docker-gen --output Dockerfile

# Build and self-heal build issues in-place:
python main.py docker-heal --repo-path .

# Run full automated workflow (Clone -> Repomix -> Dockerfile -> Build & Heal):
python main.py auto-docker --repo-url https://github.com/example/repo
```
