"""ParamBot: re-applies template parameter renames that reverts have undone."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # the git checkout, if it's run from one


def commit() -> str | None:
    """The short hash of the git commit the running code is checked out
    at, or None if it isn't running from a git checkout."""
    return git_commit(ROOT)


def git_commit(root: Path) -> str | None:
    """The short hash of the commit checked out in root, or None if root
    isn't a git checkout."""
    try:
        return git_head(root)[1][:7]
    except (OSError, ValueError):
        return None


def git_dirs(root: Path) -> tuple[Path, Path]:
    """Where root's own git files are, and where its branches and config
    are: a worktree shares those with the main checkout."""
    git = root / '.git'
    if git.is_file():   # a worktree's .git says "gitdir: <where its own files are>"
        git = root / git.read_text(encoding='utf-8').partition(':')[2].strip()
    if (git / 'commondir').is_file():
        return git, git / (git / 'commondir').read_text(encoding='utf-8').strip()
    return git, git


def git_head(root: Path) -> tuple[str, str]:
    """The ref checked out in root, such as refs/heads/main, or HEAD if it's
    detached, and the full hash of its commit.  Read from .git itself, since
    the git program may not be installed where the bot runs.  Raises OSError
    or ValueError if root isn't a git checkout with a commit."""
    git, common = git_dirs(root)
    head = (git / 'HEAD').read_text(encoding='utf-8').strip()
    if head and not head.startswith('ref:'):
        return 'HEAD', head   # a detached HEAD is the commit itself
    ref = head.removeprefix('ref:').strip()
    for base in (git, common):
        if ref and (base / ref).is_file():
            found = (base / ref).read_text(encoding='utf-8').strip()
            if found:
                return ref, found
    for line in (common / 'packed-refs').read_text(encoding='utf-8').splitlines():
        found, _, name = line.partition(' ')
        if ref and name == ref:
            return ref, found
    raise ValueError(f'no commit found for {ref or "HEAD"}')
