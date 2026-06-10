import os
from datetime import datetime
from src.database.neo4j_client import Neo4jClient

def get_directory_tree(rootdir, prefix="", output_lines=None):
    """Recursively builds directory tree in Markdown list."""
    if output_lines is None:
        output_lines = []

    ignore_dirs = {'.git', '.github', '.idea', '__pycache__', '.vscode', '.venv', 'venv'}
    ignore_files = {'.DS_Store', '.gitignore'}

    try:
        contents = sorted(
            [item for item in os.listdir(rootdir)
             if not item.startswith('.') and
             item not in ignore_dirs and
             item not in ignore_files]
        )
    except PermissionError:
        return output_lines

    for index, name in enumerate(contents):
        path = os.path.join(rootdir, name)
        connector = "└── " if index == len(contents) - 1 else "├── "
        output_lines.append(prefix + connector + name)
        if os.path.isdir(path):
            extension = "    " if index == len(contents) - 1 else "│   "
            get_directory_tree(path, prefix + extension, output_lines)

    return output_lines


def fetch_file_summaries():
    client = Neo4jClient()
    query = """
    MATCH (f:File)
    RETURN
        f.path AS path,
        COALESCE(f.summary, '') AS summary,
        COALESCE(f.internal_imports, []) AS internal_imports
    ORDER BY path;
    """
    try:
        with client.driver.session() as session:
            result = session.run(query)
            return [r.data() for r in result]
    finally:
        client.close()


def to_markdown(records, title: str) -> str:
    lines = []
    lines.append(f"\n# {title}")
    lines.append("")
    lines.append(f"Generated: {datetime.now().isoformat(timespec='seconds')}")
    lines.append("")

    lines.append("| File Path | Internal Imports | Summary |")
    lines.append("|---|---|---|")

    for r in records:
        path = r.get("path", "") or ""
        internal_imports = r.get("internal_imports") or []
        if isinstance(internal_imports, (list, tuple)):
            imports_str = ", ".join(sorted(set(map(str, internal_imports))))
        else:
            imports_str = str(internal_imports)
        imports_str = imports_str.replace("|", "\\|")
        summary = r.get("summary", "") or ""
        summary = summary.replace("|", "\\|")
        lines.append(f"| `{path}` | {imports_str} | {summary} |")

    if not records:
        lines.append("| - | - | No files found. |")

    return "\n".join(lines) + "\n"


def export_summaries_to_file(repo_path: str, output_path: str = "file_summaries.md"):
    print("📁 Generating directory tree...")
    tree_lines = get_directory_tree(repo_path)
    tree_md = "# Repository Directory Structure\n\n```\n" + "\n".join(tree_lines) + "\n```\n"

    print("🧠 Fetching file summaries from Neo4j...")
    try:
        records = fetch_file_summaries()
    except Exception as e:
        print(f"❌ Error querying Neo4j: {e}")
        return False

    summaries_md = to_markdown(records, title="Repository File Summaries")

    try:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(tree_md)
            f.write("\n---\n\n")
            f.write(summaries_md)
        print(f"✅ Directory tree and {len(records)} summaries written to {output_path}")
        return True
    except Exception as e:
        print(f"❌ Error writing output file: {e}")
        return False
