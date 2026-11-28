"""Offline tests must not silently consult live Nyaa when a mock is missing."""
import sys
import os
import tempfile
from pathlib import Path
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import search_nyaa_releases as nyaa


@pytest.fixture
def denied_evidence_cache(tmp_path, monkeypatch):
    """Reproduce denied child creation under the tracking cache on every OS."""
    temp = tmp_path / 'system-temp'
    temp.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(temp))
    cache = tmp_path / '.cache'
    mkdir = os.mkdir

    def deny_cache(path, *args, **kwargs):
        if Path(path).is_relative_to(cache):
            error = PermissionError('Access is denied')
            error.winerror = 5
            raise error
        return mkdir(path, *args, **kwargs)

    monkeypatch.setattr(os, 'mkdir', deny_cache)
    return temp


@pytest.fixture(autouse=True)
def block_unintended_nyaa_transport(request,monkeypatch):
    if request.node.get_closest_marker('live'):
        return
    def blocked(*_,**__):
        pytest.fail('Unmocked live Nyaa transport attempted by an offline test')
    monkeypatch.setattr(nyaa._TRANSPORT_CLIENT,'_request',blocked)
    import anime_release.workflow as workflow
    def no_delivery(*_, **__):
        pytest.fail('Unmocked client delivery attempted by a refactor test')
    monkeypatch.setattr(workflow, 'submit_magnet', no_delivery)
    import urllib.request
    monkeypatch.setattr(urllib.request, 'urlopen', blocked)
