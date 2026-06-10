from agno.tools import Toolkit
from pathlib import Path
from config import settings

class RefactorToolkit(Toolkit):
    """
    Toolkit for refactor agents — supports file search, read, modify, and generic file creation
    within a specified base directory.
    """

    def __init__(self, base_dir: str = None):
        super().__init__(name="refactor_toolkit")
        if base_dir is None:
            self.base_dir = settings.BASE_WORKSPACE
        else:
            self.base_dir = Path(base_dir).resolve()
        
        # Register methods as tools
        self.register(self.find_files)
        self.register(self.read_file)
        self.register(self.write_file)
        self.register(self.append_file)
        self.register(self.create_file)

    def _safe_path(self, relative_path: str) -> Path:
        """Ensure all file operations stay within base_dir."""
        path = (self.base_dir / relative_path).resolve()
        if not str(path).startswith(str(self.base_dir)):
            raise PermissionError(f"Access outside base_dir not allowed: {relative_path}")
        return path

    def find_files(self, pattern: str = "*", recursive: bool = True) -> list[str]:
        """Find files matching a pattern (e.g. *.py, *.tf, *.yml)."""
        paths = self.base_dir.rglob(pattern) if recursive else self.base_dir.glob(pattern)
        return [str(p.relative_to(self.base_dir)) for p in paths if p.is_file()]

    def read_file(self, relative_path: str) -> str:
        """Read file content (useful for feeding to an LLM)."""
        path = self._safe_path(relative_path)
        if not path.exists():
            return f"File not found: {relative_path}"
        return path.read_text(encoding="utf-8")

    def write_file(self, relative_path: str, content: str, overwrite: bool = True) -> str:
        """Write content to a file (creates parent dirs if missing)."""
        path = self._safe_path(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and not overwrite:
            return f"File already exists: {relative_path}"
        path.write_text(content, encoding="utf-8")
        return f"File written: {relative_path}"

    def append_file(self, relative_path: str, content: str) -> str:
        """Append content to an existing file."""
        path = self._safe_path(relative_path)
        if not path.exists():
            return f"File not found: {relative_path}"
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" + content)
        return f"Appended: {relative_path}"

    def create_file(self, relative_path: str, content: str = "", overwrite: bool = False) -> str:
        """Create any new file with optional content."""
        path = self._safe_path(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and not overwrite:
            return f"File already exists: {relative_path}"
        path.write_text(content, encoding="utf-8")
        return f"Created: {relative_path}"
