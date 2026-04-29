#!/usr/bin/env python3
"""Token Count Tool - Count tokens in text files recursively."""

import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Dict, Optional

from tools.binary_extensions import has_binary_extension
from tools.path_security import has_traversal_component, validate_within_dir
from tools.registry import registry, tool_error, tool_result

logger = logging.getLogger(__name__)


def _resolve_path_for_task(filepath: str, task_id: str = "default") -> Path:
    """Resolve *filepath* against the task's live terminal cwd when possible."""
    p = Path(filepath).expanduser()
    if not p.is_absolute():
        try:
            from tools.file_tools import _get_live_tracking_cwd
            base = _get_live_tracking_cwd(task_id) or os.environ.get(
                "TERMINAL_CWD", os.getcwd()
            )
        except Exception:
            base = os.environ.get("TERMINAL_CWD", os.getcwd())
        p = Path(base) / p
    return p.resolve()


def _list_files_using_rg(path: str) -> list[str]:
    """List files using ripgrep (respects .gitignore)."""
    try:
        result = subprocess.run(
            ["rg", "--files", "--no-ignore-parent", path],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0:
            return [line.strip() for line in result.stdout.strip().split("\n") if line.strip()]
    except Exception:
        pass
    return []


def _list_files_manually(path: str, respect_gitignore: bool = True) -> list[str]:
    """List files manually with optional .gitignore filtering."""
    base_path = Path(path)
    if not base_path.exists():
        return []

    gitignore_patterns: set[str] = set()
    if respect_gitignore:
        gitignore_path = base_path / ".gitignore"
        if gitignore_path.exists():
            try:
                with open(gitignore_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#"):
                            gitignore_patterns.add(line)
            except Exception:
                pass

    files: list[str] = []
    for root, dirs, filenames in os.walk(base_path):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for filename in filenames:
            filepath = os.path.join(root, filename)
            rel_path = os.path.relpath(filepath, base_path)
            if respect_gitignore and _matches_gitignore(rel_path, gitignore_patterns):
                continue
            files.append(filepath)

    return files


def _matches_gitignore(path: str, patterns: set[str]) -> bool:
    """Check if a path matches any .gitignore patterns (simplified)."""
    import fnmatch
    for pattern in patterns:
        if fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(path, f"*/{pattern}"):
            return True
        if pattern.endswith("/") and fnmatch.fnmatch(path, f"{pattern}*"):
            return True
    return False


def _count_tokens_in_text(text: str) -> int:
    """Count tokens using tiktoken (cl100k_base)."""
    try:
        import tiktoken
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text, disallowed_special=()))
    except ImportError:
        return len(text) // 4


def _is_likely_binary(filepath: str, sample_bytes: bytes = None) -> bool:
    """Check if a file is likely binary using extension + content check."""
    if has_binary_extension(filepath):
        return True

    if sample_bytes is not None:
        non_printable = sum(1 for b in sample_bytes[:1000] if b < 32 and b not in (9, 10, 13))
        sample_len = min(len(sample_bytes), 1000)
        if sample_len > 0 and non_printable / sample_len > 0.30:
            return True

    return False


def _read_file_safely(filepath: str, max_chars: int = 10_000_000) -> Optional[str]:
    """Read a file safely, handling encoding issues and size limits."""
    try:
        with open(filepath, "rb") as f:
            sample = f.read(1000)
            if _is_likely_binary(filepath, sample):
                return None
            f.seek(0)
            content = f.read(max_chars).decode("utf-8", errors="replace")
            return content
    except Exception:
        return None


def count_tokens_in_path_tool(
    path: str,
    task_id: str = "default",
    respect_gitignore: bool = True,
    max_files: int = 5000,
) -> str:
    """Count tokens in text files recursively under a path.

    Args:
        path: Directory or file path to analyze
        task_id: Task ID for context
        respect_gitignore: Whether to respect .gitignore patterns
        max_files: Maximum number of files to process

    Returns:
        JSON string with total tokens and per-file breakdown
    """
    try:
        if has_traversal_component(path):
            return tool_error(f"Invalid path: contains traversal components: {path}")

        resolved = _resolve_path_for_task(path, task_id)

        if not resolved.exists():
            return tool_error(f"Path not found: {path}")

        base_cwd = Path(os.environ.get("TERMINAL_CWD", os.getcwd())).resolve()
        containment_error = validate_within_dir(resolved, base_cwd)
        if containment_error:
            return tool_error(f"Path escapes allowed directory: {containment_error}")

        if resolved.is_file():
            files_to_process = [str(resolved)]
        elif resolved.is_dir():
            files_to_process = _list_files_using_rg(str(resolved))
            if not files_to_process:
                files_to_process = _list_files_manually(str(resolved), respect_gitignore)
        else:
            return tool_error(f"Path is not a file or directory: {path}")

        per_file: Dict[str, int] = {}
        total_tokens: int = 0
        skipped_binary: int = 0
        skipped_error: int = 0

        for filepath in files_to_process[:max_files]:
            if has_binary_extension(filepath):
                skipped_binary += 1
                continue

            content = _read_file_safely(filepath)
            if content is None:
                skipped_binary += 1
                continue

            try:
                token_count = _count_tokens_in_text(content)
                per_file[filepath] = token_count
                total_tokens += token_count
            except Exception as e:
                logger.debug("Error counting tokens in %s: %s", filepath, e)
                skipped_error += 1

        result = {
            "total": total_tokens,
            "per_file": per_file,
            "files_processed": len(per_file),
            "files_skipped_binary": skipped_binary,
            "files_skipped_error": skipped_error,
            "path": str(resolved),
        }

        return tool_result(result)

    except Exception as e:
        logger.exception("count_tokens_in_path error: %s", e)
        return tool_error(str(e))


COUNT_TOKENS_IN_PATH_SCHEMA = {
    "name": "count_tokens_in_path",
    "description": "Recursively count tokens in all text files under a directory or single file. Uses tiktoken (cl100k_base encoding). Skips binary files. Respects .gitignore by default. Returns total tokens and per-file token counts.",
    "parameters": {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Directory or file path to analyze (absolute, relative, or ~/path)"
            },
            "respect_gitignore": {
                "type": "boolean",
                "description": "Whether to respect .gitignore patterns (default: true)",
                "default": True
            },
            "max_files": {
                "type": "integer",
                "description": "Maximum number of files to process (default: 5000)",
                "default": 5000,
                "minimum": 1
            }
        },
        "required": ["path"]
    }
}


def _handle_count_tokens_in_path(args, **kw):
    tid = kw.get("task_id") or "default"
    return count_tokens_in_path_tool(
        path=args.get("path", ""),
        task_id=tid,
        respect_gitignore=args.get("respect_gitignore", True),
        max_files=args.get("max_files", 5000),
    )


registry.register(
    name="count_tokens_in_path",
    toolset="file",
    schema=COUNT_TOKENS_IN_PATH_SCHEMA,
    handler=_handle_count_tokens_in_path,
    emoji="📊",
    max_result_size_chars=500_000,
)
