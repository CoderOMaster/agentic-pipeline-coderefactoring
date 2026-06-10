#!/usr/bin/env python3
import os
import sys
import argparse
import asyncio
import json
from pathlib import Path

# Load environment variables from .env file first
from dotenv import load_dotenv
load_dotenv()

# Safe import and initialize of traceroot
_has_traceroot = False
try:
    import traceroot
    from traceroot import Integration
    _has_traceroot = True
except ImportError:
    print("⚠️ Warning: traceroot package is not installed. Tracing is disabled.")

if _has_traceroot:
    api_key = os.getenv("TRACEROOT_API_KEY")
    if not api_key:
        print("⚠️ Warning: TRACEROOT_API_KEY environment variable is missing. Tracing is disabled.")
    else:
        try:
            traceroot.initialize(
                integrations=[
                    Integration.OPENAI,
                    Integration.AGNO,
                    Integration.LANGCHAIN,
                ]
            )
            print("🚀 TraceRoot initialized successfully.")
        except Exception as e:
            print(f"⚠️ Warning: Failed to initialize TraceRoot: {e}")

# Add project root to python path to resolve absolute imports
sys.path.append(str(Path(__file__).resolve().parent))

from config import settings
from src.kg_pipeline import process_repositories, export_summaries_to_file
from src.batching import plan_batches, map_batch_recommendations
from src.refactor import run_batch_refactor, CodeRefactorer
from src.testing import run_concurrent_test_gen, run_tests_and_heal
from src.docker import DockerfileGenerator, DockerSelfHealer, DockerAutoBuilder

def check_keys():
    missing = settings.check_required_keys()
    if missing:
        print(f"⚠️ Warning: Missing environment variables: {', '.join(missing)}")
        print("Please check your .env file or export them in your shell environment.")

def cmd_build_kg(args):
    print(f"🚀 Building Knowledge Graph from base path: {args.base_dir}")
    process_repositories(args.base_dir)

def cmd_export_summaries(args):
    print(f"📄 Exporting summaries for {args.repo} to {args.output}")
    export_summaries_to_file(args.repo, args.output)

def cmd_plan_batches(args):
    print("🧠 Planning refactoring waves & batches...")
    
    struct_path = Path(args.structure_file)
    summary_path = Path(args.summary_file)
    
    if not struct_path.exists():
        print(f"❌ Error: Repository structure file not found at {struct_path}")
        return
    if not summary_path.exists():
        print(f"❌ Error: File summaries markdown file not found at {summary_path}")
        return
        
    structure = struct_path.read_text(encoding="utf-8")
    summaries = summary_path.read_text(encoding="utf-8")
    
    try:
        plan = plan_batches(structure, summaries)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(plan, f, indent=2)
        print(f"✅ Wave plan saved to: {args.output}")
    except Exception as e:
        print(f"❌ Failed to plan batches: {e}")

def cmd_refactor(args):
    print(f"🛠️ Starting batch refactor on plan: {args.plan_file}")
    if args.batch_id:
        print(f"Targeting specific Batch ID: {args.batch_id}")
    run_batch_refactor(args.plan_file, args.batch_id)

def cmd_parallel_refactor(args):
    print(f"⚡ Running parallel refactoring on Neo4j repository: {args.repo_name}")
    refactorer = CodeRefactorer()
    try:
        results = refactorer.refactor_batch(
            repo_name=args.repo_name,
            deployment_types=args.types,
            min_complexity=args.complexity,
            max_workers=args.workers,
            limit=args.limit
        )
        refactorer.update_neo4j_with_refactoring(results.get('results', []))
        print("✅ Parallel refactoring run completed successfully.")
    finally:
        refactorer.close()

def cmd_generate_tests(args):
    print("🧪 Running concurrent test case generator agent...")
    if args.batch_id:
        print(f"Generating tests for files in Batch ID: {args.batch_id}")
    run_concurrent_test_gen(args.batch_id)

def cmd_run_tests(args):
    print("🏃 Running generated tests with self-healing feedback loop...")
    run_tests_and_heal()

def cmd_docker_gen(args):
    print(f"🐳 Generating Dockerfile for deployment files to: {args.output}")
    generator = DockerfileGenerator()
    try:
        generator.generate(args.output)
    finally:
        generator.close()

def cmd_docker_heal(args):
    print(f"🩹 Healing Dockerfile build issues in directory: {args.repo_path}")
    healer = DockerSelfHealer(max_healing_attempts=args.max_attempts)
    
    async def run():
        results = await healer.run_full_workflow(args.repo_path)
        print("\n🏁 Workflow Results:")
        print(f"  Success: {results['success']}")
        print(f"  Build Successful: {results['build_successful']}")
        print(f"  Healing Attempts: {results['healing_attempts']}")
        if results['errors']:
            print(f"  Errors encountered: {len(results['errors'])}")
        await healer.cleanup()
        
    asyncio.run(run())

def cmd_auto_docker(args):
    print(f"🤖 Running full Repomix-to-Docker auto builder workflow for: {args.repo_url}")
    builder = DockerAutoBuilder()
    
    async def run():
        results = await builder.run_full_workflow(args.repo_url)
        print("\n🏁 Summary:")
        print(f"  Success: {results['success']}")
        print(f"  Build Successful: {results['build_successful']}")
        print(f"  Run Successful: {results.get('run_successful', False)}")
        print(f"  Dockerfile Path: {results['dockerfile_path']}")
        print(f"  Docker Run Command: {results['docker_run_command']}")
        await builder.cleanup()
        
    asyncio.run(run())

def main():
    check_keys()
    
    parser = argparse.ArgumentParser(description="Unified Agentic Refactoring & Docker Pipeline CLI")
    subparsers = parser.add_subparsers(dest="command", required=True, help="Workflow command to execute")
    
    # build-kg
    parser_kg = subparsers.add_parser("build-kg", help="Build Neo4j Knowledge Graph from source codes")
    parser_kg.add_argument("--base-dir", default="ai-chatbot-framework", help="Base directory containing code repos")
    parser_kg.set_defaults(func=cmd_build_kg)
    
    # export-summaries
    parser_exp = subparsers.add_parser("export-summaries", help="Export repository directory tree and file summaries to Markdown")
    parser_exp.add_argument("--repo", required=True, help="Path to the repository to map directory structure")
    parser_exp.add_argument("--output", default="file_summaries.md", help="Path to write the markdown summaries output")
    parser_exp.set_defaults(func=cmd_export_summaries)
    
    # plan-batches
    parser_plan = subparsers.add_parser("plan-batches", help="Plan dependency-ordered refactoring waves & batches")
    parser_plan.add_argument("--structure-file", default="repo_structure.md", help="Markdown repository structure file")
    parser_plan.add_argument("--summary-file", default="file_summaries_with_imports.md", help="Markdown file summaries with imports")
    parser_plan.add_argument("--output", default="batch_result.json", help="Path to save the generated batch JSON")
    parser_plan.set_defaults(func=cmd_plan_batches)
    
    # refactor
    parser_ref = subparsers.add_parser("refactor", help="Execute refactoring batch-by-batch using Agno agents & Postgres memory")
    parser_ref.add_argument("--plan-file", default="batch_result.json", help="Path to the batch JSON plan file")
    parser_ref.add_argument("--batch-id", help="Target specific batch ID (e.g. '1.1')")
    parser_ref.set_defaults(func=cmd_refactor)
    
    # parallel-refactor
    parser_pref = subparsers.add_parser("parallel-refactor", help="Refactor files in parallel using Neo4j directly")
    parser_pref.add_argument("--repo-name", default="app", help="Repository name in Neo4j to filter")
    parser_pref.add_argument("--types", nargs="+", default=["Lambda", "Microservice"], help="Target deployment types")
    parser_pref.add_argument("--complexity", choices=["Low", "Medium", "High"], help="Filter by minimum complexity")
    parser_pref.add_argument("--workers", type=int, default=5, help="Number of parallel thread workers")
    parser_pref.add_argument("--limit", type=int, help="Limit maximum files to refactor")
    parser_pref.set_defaults(func=cmd_parallel_refactor)
    
    # generate-tests
    parser_gent = subparsers.add_parser("generate-tests", help="Generate comprehensive pytest test cases for refactored files")
    parser_gent.add_argument("--batch-id", help="Generate tests for a specific Batch ID only")
    parser_gent.set_defaults(func=cmd_generate_tests)
    
    # run-tests
    parser_runt = subparsers.add_parser("run-tests", help="Run pytest and heal failing tests using self-heal feedback loops")
    parser_runt.set_defaults(func=cmd_run_tests)
    
    # docker-gen
    parser_dgen = subparsers.add_parser("docker-gen", help="Generate production-ready Dockerfile based on Neo4j deployment analysis")
    parser_dgen.add_argument("--output", default="Dockerfile", help="Output path for the generated Dockerfile")
    parser_dgen.set_defaults(func=cmd_docker_gen)
    
    # docker-heal
    parser_dheal = subparsers.add_parser("docker-heal", help="Build Docker image and self-heal build issues in-place")
    parser_dheal.add_argument("--repo-path", default=".", help="Repository directory containing the Dockerfile")
    parser_dheal.add_argument("--max-attempts", type=int, default=3, help="Max healing attempts before giving up")
    parser_dheal.set_defaults(func=cmd_docker_heal)
    
    # auto-docker
    parser_autod = subparsers.add_parser("auto-docker", help="Clone repository, repomix, generate Dockerfile, build & self-heal container")
    parser_autod.add_argument("--repo-url", required=True, help="Git URL of the target repository")
    parser_autod.set_defaults(func=cmd_auto_docker)
    
    try:
        args = parser.parse_args()
        args.func(args)
    finally:
        if _has_traceroot and os.getenv("TRACEROOT_API_KEY"):
            try:
                traceroot.flush()
                print("🧹 TraceRoot traces flushed.")
            except Exception as e:
                print(f"⚠️ Warning: Failed to flush TraceRoot: {e}")

if __name__ == "__main__":
    main()
