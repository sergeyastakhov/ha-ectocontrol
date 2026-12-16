"""Install a pre-commit hook that runs the repository text check.

    python scripts/install_hooks.py
    python scripts/install_hooks.py --force

The hook runs ``scripts/check_text.py`` before every commit, so a BOM, CRLF or a file that
stopped being UTF-8 is stopped locally instead of in CI. The hook file is not committed: each
clone installs it once.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

MARKER = "installed by scripts/install_hooks.py"
HOOK = f"""#!/bin/sh
# {MARKER}
set -e
root=$(git rev-parse --show-toplevel)
cd "$root"
if command -v python >/dev/null 2>&1; then
    py=python
elif command -v py >/dev/null 2>&1; then
    py=py
else
    echo "pre-commit: python not found, cannot check text files" >&2
    exit 1
fi
if [ -f scripts/check_text.py ]; then
    exec "$py" scripts/check_text.py
fi
exit 0
"""


def git_path(root: Path, *arguments: str) -> Path:
    """Resolve a path inside the repository, as git sees it."""
    git = shutil.which("git") or "git"
    result = subprocess.run(  # noqa: S603 - fixed arguments, no user input
        [git, "-C", str(root), *arguments],
        check=True,
        capture_output=True,
        text=True,
    )
    return (root / result.stdout.strip()).resolve()


def install(root: Path, *, force: bool) -> Path:
    """Write the hook, refusing to replace a hook installed by someone else."""
    hook = git_path(root, "rev-parse", "--git-dir") / "hooks" / "pre-commit"
    foreign = hook.exists() and MARKER not in hook.read_text("utf-8", errors="replace")
    if foreign and not force:
        message = f"{hook} already exists; pass --force to replace it"
        raise SystemExit(message)
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_bytes(HOOK.encode("utf-8"))
    hook.chmod(0o755)
    return hook


def main(argv: Sequence[str] | None = None) -> int:
    """Install the hook in the current repository."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--force", action="store_true", help="replace a foreign hook")
    arguments = parser.parse_args(argv)
    try:
        hook = install(arguments.root.resolve(), force=arguments.force)
    except subprocess.CalledProcessError:
        print("not a git repository", file=sys.stderr)
        return 2
    print(f"installed {hook}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
