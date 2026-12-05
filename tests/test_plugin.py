import threading
from types import SimpleNamespace

import kubra_api
import plugin


class InlineThread:
    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self.target, self.args, self.kwargs = target, args, kwargs or {}

    def start(self):
        self.target(*self.args, **self.kwargs)


def make(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(kubra_api, "refresh", lambda ctrl, force=False: calls.append(force))
    monkeypatch.setattr(threading, "Thread", InlineThread)
    c = plugin.Controller.__new__(plugin.Controller)
    c.poly = SimpleNamespace()
    c.persist_dir = str(tmp_path)
    c.CustomTypedData = SimpleNamespace(load=lambda data: None)
    return c, calls


def test_start_marks_started_and_refreshes(monkeypatch, tmp_path):
    c, calls = make(monkeypatch, tmp_path)
    c.start()
    assert c.ko["started"] is True and calls == [True]


def test_settings_before_start_do_not_refresh(monkeypatch, tmp_path):
    c, calls = make(monkeypatch, tmp_path)
    c.customTypedDataHandler({"places": [{"level1": "Camden", "level2": ""}], "send_alerts": False})
    assert calls == [] and c.ko["cfg"]["places"] == [{"levels": ["Camden"]}]
    assert c.ko["cfg"]["send_alerts"] is False
    assert c.ko["cfg"]["kubra_url"] == ""


def test_settings_after_start_refresh(monkeypatch, tmp_path):
    c, calls = make(monkeypatch, tmp_path)
    c.start()
    calls.clear()
    c.customTypedDataHandler({"min_customers": 5})
    assert calls == [True] and c.ko["cfg"]["min_customers"] == 5


def test_poll_refreshes_only_after_start(monkeypatch, tmp_path):
    c, calls = make(monkeypatch, tmp_path)
    c.shortPoll()
    assert calls == []
    c.start()
    calls.clear()
    c.shortPoll()
    assert calls == [False]


def test_refresh_command_forces(monkeypatch, tmp_path):
    c, calls = make(monkeypatch, tmp_path)
    c.refresh()
    assert calls == [True]


def test_stop_sets_flag(monkeypatch, tmp_path):
    c, calls = make(monkeypatch, tmp_path)
    c.stop()
    assert c.ko["stopping"] is True
