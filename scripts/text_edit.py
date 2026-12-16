"""Safe text edits: strict UTF-8, LF, atomic writes, explicit match counts.

The shell is not a text editor: ``Get-Content``/``Set-Content`` decode a UTF-8 file as ANSI on
Windows and turn Cyrillic into mojibake. This tool exists so bulk edits have a safe path:

    python scripts/text_edit.py replace docs/file.md "old" "new" --write
    python scripts/text_edit.py toggle-tasks openspec/changes/x/tasks.md --write
    python scripts/text_edit.py verify docs/file.md
    python scripts/text_edit.py recover docs/file.md --from cp1251 --write

Every command is a dry run until ``--write`` is given. A file that is not valid UTF-8, starts with
a BOM or uses CRLF is refused unless ``--normalize`` says to rewrite it as UTF-8 with LF.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from collections.abc import Sequence

BOM = b"\xef\xbb\xbf"
TASK_DONE = "- [x]"
TASK_TODO = "- [ ]"


class TextEditError(Exception):
    """The file cannot be edited safely as requested."""


def _fail(message: str) -> NoReturn:
    """Raise a refusal with one message; keeps f-strings out of ``raise``."""
    raise TextEditError(message)


def _digest(data: bytes) -> str:
    """A short hash for the before/after line, so a change can be spotted in a log."""
    return hashlib.sha256(data).hexdigest()[:12]


def _read(path: Path, *, normalize: bool) -> tuple[str, bytes]:
    """Read a file as strict UTF-8, refusing BOM and CRLF unless normalisation is allowed."""
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as err:
        message = f"{path}: not valid UTF-8 ({err.reason})"
        raise TextEditError(message) from err
    if text.startswith("\ufeff"):
        if not normalize:
            _fail(f"{path}: starts with a UTF-8 BOM, use --normalize to remove it")
        text = text.lstrip("\ufeff")
    if "\r\n" in text:
        if not normalize:
            _fail(f"{path}: uses CRLF, use --normalize to rewrite it with LF")
        text = text.replace("\r\n", "\n")
    if "\ufffd" in text:
        _fail(f"{path}: contains U+FFFD, the file is already damaged")
    return text, data


def _write(path: Path, text: str) -> None:
    """Write UTF-8 without BOM with LF, replacing the target atomically."""
    data = text.encode("utf-8")
    if b"\r\n" in data:
        _fail(f"{path}: the new text still contains CRLF")
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _report(path: Path, before: bytes, text: str, *, write: bool) -> None:
    """Print what happened; the hash is taken from the text that will be on disk."""
    after = text.encode("utf-8")
    action = "written" if write else "dry run"
    print(f"{path}: {action}, {_digest(before)} -> {_digest(after)}")
    if not write:
        print("  pass --write to apply")


def _replace_once(text: str, old: str, new: str) -> str:
    """Replace exactly one occurrence, keeping the rest of the file intact."""
    index = text.find(old)
    return text[:index] + new + text[index + len(old) :]


def command_replace(arguments: argparse.Namespace) -> int:
    """Replace literal text with an explicit count check."""
    if not arguments.old:
        _fail("the old text must not be empty")
    path = Path(arguments.path)
    text, before = _read(path, normalize=arguments.normalize)
    count = text.count(arguments.old)
    if arguments.expect is not None:
        if count != arguments.expect:
            _fail(f"{path}: expected {arguments.expect} matches, found {count}")
    elif not arguments.all and count != 1:
        _fail(f"{path}: found {count} matches, pass --all or --expect")
    if count == 0:
        _fail(f"{path}: no matches")
    new_text = (
        text.replace(arguments.old, arguments.new)
        if arguments.all or arguments.expect is not None
        else _replace_once(text, arguments.old, arguments.new)
    )
    if arguments.write:
        _write(path, new_text)
    _report(path, before, new_text, write=arguments.write)
    print(f"  {count} match(es) replaced")
    return 0


def command_toggle_tasks(arguments: argparse.Namespace) -> int:
    """Mark or unmark OpenSpec checklist items without touching the rest of the file."""
    path = Path(arguments.path)
    text, before = _read(path, normalize=arguments.normalize)
    source, target = (TASK_TODO, TASK_DONE) if arguments.to == "done" else (TASK_DONE, TASK_TODO)
    count = sum(1 for line in text.splitlines() if line.startswith(source))
    if count == 0:
        _fail(f"{path}: no {source!r} lines")
    new_text = "\n".join(
        target + line[len(source) :] if line.startswith(source) else line
        for line in text.splitlines()
    )
    if text.endswith("\n"):
        new_text += "\n"
    if arguments.write:
        _write(path, new_text)
    _report(path, before, new_text, write=arguments.write)
    print(f"  {count} task(s) set to {arguments.to}")
    return 0


def command_normalize(arguments: argparse.Namespace) -> int:
    """Rewrite BOM/CRLF files as UTF-8 with LF, keeping their text."""
    for name in arguments.paths:
        path = Path(name)
        text, before = _read(path, normalize=True)
        if arguments.write:
            _write(path, text)
        _report(path, before, text, write=arguments.write)
    return 0


def command_verify(arguments: argparse.Namespace) -> int:
    """Check every given file for UTF-8, BOM, CRLF and U+FFFD."""
    problems: list[str] = []
    for name in arguments.paths:
        path = Path(name)
        try:
            data = path.read_bytes()
        except OSError as err:
            problems.append(f"{path}: {err}")
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as err:
            problems.append(f"{path}: not valid UTF-8 ({err.reason})")
            continue
        if data.startswith(BOM):
            problems.append(f"{path}: starts with a UTF-8 BOM")
        if b"\r\n" in data:
            problems.append(f"{path}: uses CRLF line endings")
        if "\ufffd" in text:
            problems.append(f"{path}: contains U+FFFD")
    for problem in problems:
        print(problem)
    print(f"{len(arguments.paths)} file(s) checked, {len(problems)} problem(s)")
    return 1 if problems else 0


def command_recover(arguments: argparse.Namespace) -> int:
    """Undo the cp1251 round trip that turns UTF-8 bytes into mojibake."""
    if arguments.source != "cp1251":
        _fail(f"{arguments.source}: unsupported source encoding")
    path = Path(arguments.path)
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as err:
        message = f"{path}: not valid UTF-8 ({err.reason})"
        raise TextEditError(message) from err
    text = text.removeprefix("\ufeff")
    try:
        recovered = text.encode("cp1251").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError) as err:
        message = f"{path}: not a cp1251 round trip ({err})"
        raise TextEditError(message) from err
    if arguments.write:
        _write(path, recovered)
    _report(path, data, recovered, write=arguments.write)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """The command line: one subcommand per safe operation."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    replace = commands.add_parser("replace", help="replace literal text")
    replace.add_argument("path")
    replace.add_argument("old")
    replace.add_argument("new")
    replace.add_argument("--all", action="store_true", help="replace every match")
    replace.add_argument("--expect", type=int, default=None, help="require this many matches")
    replace.add_argument("--write", action="store_true")
    replace.add_argument("--normalize", action="store_true")
    replace.set_defaults(handler=command_replace)

    tasks = commands.add_parser("toggle-tasks", help="mark or unmark checklist items")
    tasks.add_argument("path")
    tasks.add_argument("--to", choices=("done", "todo"), default="done")
    tasks.add_argument("--write", action="store_true")
    tasks.add_argument("--normalize", action="store_true")
    tasks.set_defaults(handler=command_toggle_tasks)

    verify = commands.add_parser("verify", help="check encoding and line endings")
    verify.add_argument("paths", nargs="+")
    verify.set_defaults(handler=command_verify)

    normalize = commands.add_parser("normalize", help="rewrite BOM/CRLF as UTF-8 with LF")
    normalize.add_argument("paths", nargs="+")
    normalize.add_argument("--write", action="store_true")
    normalize.set_defaults(handler=command_normalize)

    recover = commands.add_parser("recover", help="undo a cp1251 round trip")
    recover.add_argument("path")
    recover.add_argument("--from", dest="source", default="cp1251")
    recover.add_argument("--write", action="store_true")
    recover.set_defaults(handler=command_recover)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and turn a refusal into a non-zero exit, not a traceback."""
    arguments = build_parser().parse_args(argv)
    try:
        return int(arguments.handler(arguments))
    except TextEditError as err:
        print(err, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
