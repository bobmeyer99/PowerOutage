import threading
from types import SimpleNamespace

import pytest

import kubra_api as ka
import plugin


class Notices(dict):
    def delete(self, key):
        self.pop(key, None)


class Poly:
    def __init__(self, fail=False):
        self.Notices = Notices()
        self.alerts = []
        self.fail = fail

    def udm_alert(self, title, body, group=None, sound=None):
        if self.fail:
            raise RuntimeError("no mobile service")
        self.alerts.append((title, body))


def ctrl_for(tmp_path, fail=False, send_alerts=True):
    c = SimpleNamespace(poly=Poly(fail), address="ctl", persist_dir=str(tmp_path))
    ka.set_config(c, {"send_alerts": send_alerts})
    return c


def test_test_alert_sends_one_fixed_message(tmp_path):
    c = ctrl_for(tmp_path)
    assert ka.send_test_alert(c) is True
    assert len(c.poly.alerts) == 1
    title, body = c.poly.alerts[0]
    assert title == ka.TEST_ALERT_TITLE and body == ka.TEST_ALERT_BODY
    assert "switched off" not in body
    assert "testalert" not in c.poly.Notices


def test_test_alert_does_not_touch_remembered_outage_state(tmp_path):
    c = ctrl_for(tmp_path)
    st = ka.ensure_state(c)
    st["saved"]["outage"]["abc"] = False
    before = {k: (dict(v) if isinstance(v, dict) else v) for k, v in st["saved"].items()}
    ka.send_test_alert(c)
    assert st["saved"] == before
    assert not (tmp_path / "state.json").exists()     # nothing written to disk either


def test_test_alert_still_sends_when_alerts_are_off_and_says_so(tmp_path):
    c = ctrl_for(tmp_path, send_alerts=False)
    assert ka.send_test_alert(c) is True
    body = c.poly.alerts[0][1]
    assert body.startswith(ka.TEST_ALERT_BODY) and "switched off" in body


def test_test_alert_failure_shows_notice_and_next_success_clears_it(tmp_path):
    c = ctrl_for(tmp_path, fail=True)
    assert ka.send_test_alert(c) is False
    assert "could not be sent" in c.poly.Notices["testalert"] and "no mobile service" in c.poly.Notices["testalert"]
    c.poly.fail = False
    assert ka.send_test_alert(c) is True
    assert "testalert" not in c.poly.Notices and len(c.poly.alerts) == 1


def test_test_alert_works_before_any_settings_arrive(tmp_path):
    c = SimpleNamespace(poly=Poly(), address="ctl", persist_dir=str(tmp_path))
    assert ka.send_test_alert(c) is True and len(c.poly.alerts) == 1


class InlineThread:
    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self.target, self.args, self.kwargs = target, args, kwargs or {}

    def start(self):
        self.target(*self.args, **self.kwargs)


def test_controller_command_is_wired_to_the_test_alert(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(ka, "send_test_alert", lambda ctrl: calls.append(ctrl))
    monkeypatch.setattr(threading, "Thread", InlineThread)
    c = plugin.Controller.__new__(plugin.Controller)
    c.poly = SimpleNamespace()
    c.persist_dir = str(tmp_path)
    c.testalert()
    assert calls == [c]
    assert set(plugin.Controller.commands) == {"REFRESH", "TESTALERT"}
    assert plugin.Controller.commands["TESTALERT"] is plugin.Controller.testalert


def test_profile_declares_the_command():
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profile.json")
    with open(path) as fh:
        prof = json.load(fh)
    ctl = [n for n in prof["nodedefs"] if n["id"] == "controller"][0]
    assert {c["id"] for c in ctl["cmds"]["accepts"]} == {"REFRESH", "TESTALERT"}
