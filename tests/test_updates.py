"""Whether there's newer code to deploy."""

import io
import logging
import urllib.error

import pytest

from parambot import updates
from parambot.updates import NewCode

OLD = '24cef13a0b1c2d3e4f5061728394a5b6c7d8e9f0'
NEW = 'b67845560dedab91d4f54d035e11daefab4f4154'
URL = 'https://github.com/phuzion/ParamBot.git'


def checkout(root, head='ref: refs/heads/main', url=URL):
    git = root / '.git'
    (git / 'refs' / 'heads').mkdir(parents=True)
    (git / 'HEAD').write_text(head + '\n', encoding='utf-8')
    (git / 'refs' / 'heads' / 'main').write_text(OLD + '\n', encoding='utf-8')
    (git / 'config').write_text(
        '[core]\n\tbare = false\n[remote "fork"]\n\turl = https://example.org/fork\n'
        f'[remote "origin"]\n\turl = {url}\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n',
        encoding='utf-8')
    return root


@pytest.fixture
def server(monkeypatch):
    """A git server whose refs the test sets; it notes the URLs asked for."""
    class Server:
        def __init__(self):
            self.refs = {'refs/heads/main': NEW}
            self.asked = []

        def urlopen(self, request, timeout):
            self.asked.append(request.full_url)
            lines = [f'{NEW} HEAD\0multi_ack symref=HEAD:refs/heads/main\n',
                     *(f'{commit} {ref}\n' for ref, commit in self.refs.items())]
            packets = ''.join(f'{len(line) + 4:04x}{line}' for line in lines)
            return io.BytesIO(f'001e# service=git-upload-pack\n0000{packets}0000'.encode())

    fake = Server()
    monkeypatch.setattr('urllib.request.urlopen', fake.urlopen)
    return fake


def test_new_code(tmp_path, server):
    assert updates.check(checkout(tmp_path)) == NewCode('main', 'b678455', '24cef13')
    assert server.asked == [f'{URL}/info/refs?service=git-upload-pack']


def test_up_to_date(tmp_path, server):
    # Other branches don't matter.
    server.refs = {'refs/heads/feature': NEW, 'refs/heads/main': OLD, 'refs/heads/main2': NEW}
    assert updates.check(checkout(tmp_path)) is None


def test_a_detached_head_is_compared_with_the_default_branch(tmp_path, server):
    assert updates.check(checkout(tmp_path, head=OLD)) == NewCode('HEAD', 'b678455', '24cef13')


def test_the_check_changes_nothing(tmp_path, server):
    def files():
        return {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    checkout(tmp_path)
    before = files()
    updates.check(tmp_path)
    assert files() == before


def test_a_password_in_the_url_is_not_sent(tmp_path, server):
    updates.check(checkout(tmp_path, url='https://me:secret@github.com/phuzion/ParamBot.git'))
    assert server.asked == [f'{URL}/info/refs?service=git-upload-pack']


@pytest.mark.parametrize(('url', 'refs', 'why'), [
    ('git@github.com:phuzion/ParamBot.git', {}, "origin isn't an https:// URL"),
    (URL, {'refs/heads/other': NEW}, 'the git server has no refs/heads/main'),
])
def test_when_it_cannot_tell_it_only_says_so_in_the_log(tmp_path, server, monkeypatch, caplog,
                                                         url, refs, why):
    server.refs = refs
    monkeypatch.setattr(updates, 'ROOT', checkout(tmp_path, url=url))
    with caplog.at_level(logging.WARNING):
        assert updates.new_code() is None
    assert f'Could not check for new code: {why}' in caplog.text


def test_no_origin(tmp_path, server):
    (checkout(tmp_path) / '.git' / 'config').write_text('[core]\n', encoding='utf-8')
    with pytest.raises(ValueError, match='no remote called origin'):
        updates.check(tmp_path)


def test_not_a_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, 'ROOT', tmp_path)
    assert updates.new_code() is None


def test_the_server_is_down(tmp_path, monkeypatch):
    def urlopen(request, timeout):
        raise urllib.error.URLError('down')
    monkeypatch.setattr('urllib.request.urlopen', urlopen)
    monkeypatch.setattr(updates, 'ROOT', checkout(tmp_path))
    assert updates.new_code() is None
