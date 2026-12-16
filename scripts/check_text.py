r"""Check that text files are UTF-8 without BOM, use LF, and that scratch files stay out.

Run it from the repository root:

    python scripts/check_text.py                 # what git would store, from the index
    python scripts/check_text.py --paths .       # every file under a directory

The rule behind it is ``conventions/workspace-file-safety``: a write through a Windows API
silently turns ``\\n`` into ``\\r\\n``, and a BOM breaks the first line of a JSON file for
readers that do not expect it.

The default mode reads the index, not the working copy: ``.gitattributes`` here declares
``* text=auto eol=lf``, so a CRLF in a checked-out file is committed as LF and is not a
problem. What git stores is what CI and a user's clone see.
"""

from __future__ import annotations

import argparse
import fnmatch
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

BOM = b"\xef\xbb\xbf"
SKIP_DIRECTORIES = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    ".worktree",
    "__pycache__",
    "htmlcov",
    "node_modules",
}
SCRATCH_PREFIXES = (".scratch", "scratch-")
BINARY_SUFFIXES = {
    ".gif",
    ".gz",
    ".ico",
    ".jpeg",
    ".jpg",
    ".pdf",
    ".png",
    ".webp",
    ".zip",
}
IGNORE_FILE = ".check-text-ignore"
GIT = shutil.which("git") or "git"


def index_contents(root: Path) -> list[tuple[Path, bytes]]:
    """The content git would store, read from the index instead of the working copy."""
    listed = subprocess.run(  # noqa: S603 - fixed arguments, no user input
        [GIT, "-C", str(root), "ls-files"],
        check=True,
        capture_output=True,
        text=True,
    )
    contents: list[tuple[Path, bytes]] = []
    for name in listed.stdout.splitlines():
        stored = subprocess.run(  # noqa: S603 - fixed arguments, no user input
            [GIT, "-C", str(root), "show", f":{name}"],
            check=False,
            capture_output=True,
        )
        if stored.returncode == 0:
            contents.append((root / name, stored.stdout))
    return contents


def walk_files(root: Path) -> Iterator[tuple[Path, bytes]]:
    """Every file under a directory, skipping the ones no rule applies to."""
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRECTORIES for part in path.parts) or not path.is_file():
            continue
        yield path, path.read_bytes()


def working_tree_contents(root: Path) -> list[tuple[Path, bytes]]:
    """Tracked files as they are on disk, including edits not staged yet."""
    listed = subprocess.run(  # noqa: S603 - fixed arguments, no user input
        [GIT, "-C", str(root), "ls-files"],
        check=True,
        capture_output=True,
        text=True,
    )
    contents: list[tuple[Path, bytes]] = []
    for name in listed.stdout.splitlines():
        path = root / name
        if path.is_file():
            contents.append((path, path.read_bytes()))
    return contents


def is_binary(path: Path, data: bytes) -> bool:
    """Images, PDFs and archives are not text, even when git tracks them."""
    return path.suffix.lower() in BINARY_SUFFIXES or b"\x00" in data


def ignore_patterns(root: Path) -> list[str]:
    """Paths listed in ``.check-text-ignore`` keep their original encoding."""
    ignore = root / IGNORE_FILE
    if not ignore.is_file():
        return []
    return [
        line.strip()
        for line in ignore.read_text("utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def without_ignored(
    items: Iterable[tuple[Path, bytes]], root: Path, patterns: list[str]
) -> list[tuple[Path, bytes]]:
    """Drop files whose repository-relative path matches an ignore pattern."""
    if not patterns:
        return list(items)
    kept: list[tuple[Path, bytes]] = []
    for path, data in items:
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError:
            relative = path.as_posix()
        if any(fnmatch.fnmatch(relative, pattern) for pattern in patterns):
            continue
        kept.append((path, data))
    return kept


def encoding_problems(
    items: Iterable[tuple[Path, bytes]], *, line_endings: bool = True
) -> list[str]:
    """BOM, CRLF, invalid UTF-8 and replacement characters, one line per problem.

    CRLF is skipped for ``--working-tree``: a checkout may materialise it, while git stores LF
    because of ``.gitattributes``. The index and CI still see the real content.
    """
    problems: list[str] = []
    for path, data in items:
        if not data or is_binary(path, data):
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as err:
            problems.append(f"{path}: not valid UTF-8 ({err.reason})")
            continue
        if data.startswith(BOM):
            problems.append(f"{path}: starts with a UTF-8 BOM")
        if line_endings and b"\r\n" in data:
            problems.append(f"{path}: uses CRLF line endings")
        if "\ufffd" in text:
            problems.append(f"{path}: contains U+FFFD")
    return problems


def scratch_problems(items: Iterable[tuple[Path, bytes]]) -> list[str]:
    """Scratch files belong in .scratch/ and never in a commit."""
    return [
        f"{path}: scratch file inside the repository"
        for path, _ in items
        if path.name.startswith(SCRATCH_PREFIXES) or ".scratch" in path.parts
    ]


def main(argv: list[str] | None = None) -> int:
    """Report the problems of the given tree; the exit code says whether there are any."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--paths",
        type=Path,
        default=None,
        help="directory to walk instead of reading the git index",
    )
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--staged",
        action="store_true",
        help="check what git would store (the default; kept for the pre-commit hook)",
    )
    mode.add_argument(
        "--working-tree",
        action="store_true",
        help="check tracked files as they are on disk, including unstaged edits",
    )
    arguments = parser.parse_args(argv)

    root = arguments.paths or arguments.root
    if arguments.paths:
        items = list(walk_files(root))
    elif arguments.working_tree:
        items = working_tree_contents(arguments.root)
    else:
        items = index_contents(arguments.root)
    patterns = ignore_patterns(root)
    before = len(items)
    items = without_ignored(items, root, patterns)
    problems = encoding_problems(items, line_endings=not arguments.working_tree)
    problems += scratch_problems(items)
    for problem in problems:
        print(problem)
    ignored = before - len(items)
    suffix = f", {ignored} ignored" if ignored else ""
    print(f"{len(items)} files checked, {len(problems)} problems{suffix}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
