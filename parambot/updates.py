"""Is there newer code to deploy?

Asks the git server which commit its branch is at, and compares that with the
commit the bot is running from.  It only asks: nothing is fetched, merged or
written, not even in .git, so deploying is still an operator's "git pull".
It asks over HTTPS, as "git ls-remote" would, since the git program may not
be installed where the bot runs.
"""

import http.client
import logging
import re
import urllib.request
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit, urlunsplit

from . import ROOT, git_dirs, git_head

__all__ = ['NewCode', 'check', 'new_code']

log = logging.getLogger('parambot')

TIMEOUT = 15            # seconds
MAX_REPLY = 4_000_000   # bytes: room for tens of thousands of branches

# A line of the server's list of refs: its length, the commit and the ref.
# The first follows a "0000", and has the server's capabilities after a NUL.
_REF_RE = re.compile(rb'^(?:0000)?[0-9a-f]{4}([0-9a-f]{40}) ([^\s\0]+)', re.M)


class NewCode(NamedTuple):
    branch: str    # the branch the bot runs from; 'HEAD' if it isn't on one
    latest: str    # the short hash of the commit the server has
    running: str   # the short hash of the commit checked out here


def new_code() -> NewCode | None:
    """The code waiting to be deployed, or None if there is none or the
    check failed.  A failure is only logged: it mustn't stop a run."""
    try:
        return check(ROOT)
    except (OSError, ValueError, http.client.HTTPException) as error:
        log.warning('Could not check for new code: %s', error)
        return None


def check(root: Path) -> NewCode | None:
    """The code waiting for the checkout in root, or None if it's up to
    date.  Any commit but the server's counts as out of date.  Raises
    OSError, ValueError or HTTPException if it can't tell."""
    ref, running = git_head(root)
    latest = _server_refs(_origin(root)).get(ref)
    if latest is None:
        raise ValueError(f'the git server has no {ref}')
    if latest == running:
        return None
    return NewCode(ref.removeprefix('refs/heads/'), latest[:7], running[:7])


def _origin(root: Path) -> str:
    """The URL of the remote called origin."""
    _, common = git_dirs(root)
    section = ''
    for line in (common / 'config').read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line.startswith('['):
            section = line
        elif section == '[remote "origin"]':
            key, _, value = line.partition('=')
            if key.strip().lower() == 'url':
                return value.strip().strip('"')
    raise ValueError('the git checkout has no remote called origin')


def _server_refs(url: str) -> dict[str, str]:
    """{ref: its commit} for every branch and tag the server at url has."""
    parts = urlsplit(url)
    if parts.scheme != 'https':
        raise ValueError("origin isn't an https:// URL")
    # Without any username or password in the URL, which urllib can't use.
    base = urlunsplit(('https', parts.netloc.rpartition('@')[2], parts.path.rstrip('/'), '', ''))
    request = urllib.request.Request(f'{base}/info/refs?service=git-upload-pack',
                                     headers={'User-Agent': 'ParamBot'})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as reply:
        data: bytes = reply.read(MAX_REPLY)
    return {ref.decode('utf-8', 'replace'): commit.decode('ascii')
            for commit, ref in _REF_RE.findall(data)}
