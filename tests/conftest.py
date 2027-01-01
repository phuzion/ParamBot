import os

import pytest

# Before anything imports Pywikibot: the tests never touch a wiki, so they
# need no user-config.py.
os.environ.setdefault('PYWIKIBOT_NO_USER_CONFIG', '2')


@pytest.fixture(autouse=True)
def no_new_code(monkeypatch):
    """Runs in the tests don't ask the git server for newer code."""
    monkeypatch.setattr('parambot.bot.new_code', lambda: None)
