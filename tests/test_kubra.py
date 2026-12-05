import json
import os
from types import SimpleNamespace

import pytest

import kubra_api as ka
import kubra_nodes

VIEW = "f9accd4d-75d9-4e7a-ad5b-d81abd62b2ed"
OTHER_VIEW = "53f06375-21b5-402f-bffe-9c6c81de478c"
URL = "https://kubra.io/stormcenter/views/%s" % VIEW
OTHER_URL = "https://kubra.io/stormcenter/views/%s" % OTHER_VIEW
INST = "4b4c1b8f-d2fe-4d2a-877d-a704f764db98"
DEP = "c3f913a0-7672-42a7-a635-58ef1b603e7b"
IG = "data/ab03f046-0151-4829-a78d-5d367188d656"
NAME = "Test Electric"


def summary(out=9, served=563494, outages=7):
    return {"fileTitle": "data", "summaryFileData": {"totals": [{"summaryTotalId": "total-1",
            "total_cust_a": {"val": out}, "total_percent_cust_a": {"val": 0.01},
            "total_percent_cust_active": {"val": 99.99}, "total_cust_s": served, "total_outages": outages}],
            "date_generated": "2026-12-05T17:13:45.332079996Z", "overwritten_ca": False,
            "page_mode": {"mode": "BLUESKY"}}}


def muni(name, county, out=0, served=1000, etr=None, mask=False):
    ca = {"val": out}
    if mask:
        ca["mask"] = 5
    return {"key": "muni", "name": name, "cust_a": ca, "cust_s": served,
            "percent_cust_a": {"val": 0}, "etr": etr, "areaId": "ACE|%s|%s|muni" % (county, name),
            "n_out": 1 if out else 0, "county": county}


def report(camden_out=0, berlin_out=0, etr=None, mask=False):
    return {"version": "1", "file_title": "report_muni.json", "file_data": {"totals": {}, "areas": [
        {"key": "county", "name": "CAMDEN", "cust_a": {"val": camden_out}, "cust_s": 72327, "etr": etr,
         "areaId": "ACE|CAMDEN|county", "n_out": 1 if camden_out else 0,
         "areas": [muni("BERLIN BORO", "CAMDEN", berlin_out, 2500, etr, mask),
                   muni("BERLIN TWP", "CAMDEN", 0, 2000),
                   muni("GIBBSBORO BORO", "CAMDEN", 0, 900)]},
        {"key": "county", "name": "CUMBERLAND", "cust_a": {"val": 4, "mask": 5}, "cust_s": 36958,
         "etr": "2026-12-05T21:00:00Z", "areaId": "ACE|CUMBERLAND|county", "n_out": 1,
         "areas": [muni("LAWRENCE TWP", "CUMBERLAND", 4, 1392, "2026-12-05T21:00:00Z", True)]},
    ]}}


def delmarva_report():
    # state > county, as seen live on Delmarva Power's map
    def county(name, st, out):
        return {"key": "county", "name": name, "cust_a": {"val": out}, "cust_s": 100000, "etr": None,
                "areaId": "DMVA|%s|%s|county" % (st, name), "n_out": 1 if out else 0}
    return {"file_title": "report_county.json", "file_data": {"totals": {}, "areas": [
        {"key": "state", "name": "DE", "cust_a": {"val": 24}, "cust_s": 341761, "etr": "2026-12-06T03:00:00Z",
         "areaId": "DMVA|DE|state", "n_out": 7,
         "areas": [county("Sussex", "DE", 10), county("New Castle", "DE", 14), county("Kent", "DE", 0)]},
        {"key": "state", "name": "MD", "cust_a": {"val": 2}, "cust_s": 200000, "etr": None,
         "areaId": "DMVA|MD|state", "n_out": 1, "areas": [county("Cecil", "MD", 2)]},
    ]}}


def three_level_report(out=0):
    # made-up data: no real utility seen so far has three levels, this only exercises the code path
    town = {"key": "muni", "name": "CHERRY HILL", "cust_a": {"val": out}, "cust_s": 1000, "etr": None,
            "areaId": "X|NJ|CAMDEN|CHERRY HILL|muni", "n_out": 1 if out else 0}
    county = {"key": "county", "name": "CAMDEN", "cust_a": {"val": out}, "cust_s": 5000, "etr": None,
              "areaId": "X|NJ|CAMDEN|county", "n_out": 0, "areas": [town]}
    state = {"key": "state", "name": "NJ", "cust_a": {"val": out}, "cust_s": 9000, "etr": None,
             "areaId": "X|NJ|state", "n_out": 0, "areas": [county]}
    return {"file_title": "report_x.json", "file_data": {"totals": {}, "areas": [state]}}


# The real configuration document nests everything under "config" (found by live testing).
CONF = {"version": "1", "config": {
    "summary": {"data": {"interval_generation_data": {"source": "public/summary-1/data.json", "field": "summaryFileData"}}},
    "reports": {"data": {"interval_generation_data": [
        {"reportName": "693f8267-5a6f-4c94-908e-a13175d4b1cd",
         "source": "public/reports/693f8267-5a6f-4c94-908e-a13175d4b1cd_report.json"}]}}}}
CONF_NO_REPORTS = {"version": "1", "config": {"summary": CONF["config"]["summary"], "reports": None}}


class Resp:
    def __init__(self, data=None, text="", status=200):
        self._d, self.text, self.status_code = data, text, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise ka.requests.HTTPError("HTTP %d" % self.status_code)

    def json(self):
        return self._d


class World:
    """A fake kubra.io whose answers the tests can change between refreshes (same answers for any view id)."""

    def __init__(self):
        self.summary, self.report, self.conf = summary(), report(), CONF
        self.down = False
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append(url)
        if self.down:
            raise ka.requests.ConnectionError("boom")
        if url.endswith("/views/" + VIEW) or url.endswith("/views/" + OTHER_VIEW):
            return Resp(text="<script>window.c={ instanceId: '%s', loginRequired: false }</script>" % INST)
        if "/currentState" in url:
            return Resp({"stormcenterDeploymentId": DEP, "data": {"interval_generation_data": IG}})
        if "/configuration/" in url:
            return Resp(self.conf)
        if url.endswith("summary-1/data.json"):
            return Resp(self.summary)
        if url.endswith("_report.json"):
            return Resp(self.report)
        return Resp(status=404)


class Notices(dict):
    def delete(self, key):
        self.pop(key, None)


class FakePoly:
    def __init__(self):
        self.Notices = Notices()
        self.added, self.deleted, self.alerts = [], [], []

    def getValidAddress(self, a):
        return a[:14]

    def getValidName(self, n):
        return n

    def addNode(self, node):
        self.added.append(node)

    def delNode(self, address):
        self.deleted.append(address)

    def udm_alert(self, title, body, group=None, sound=None):
        self.alerts.append((title, body))


class FakeNode:
    def __init__(self, poly, primary, address, name):
        self.address, self.name, self.last, self.applied = address, name, None, []

    def apply(self, v, force=False):
        self.last = v
        self.applied.append((v, force))


@pytest.fixture
def env(monkeypatch, tmp_path):
    w = World()
    monkeypatch.setattr(ka.requests, "get", w.get)
    monkeypatch.setattr(kubra_nodes, "UtilityNode", FakeNode)
    monkeypatch.setattr(kubra_nodes, "AreaNode", FakeNode)
    monkeypatch.setattr(ka, "FIRST_REPORT_DELAY", 3600)   # never fire during a test
    ctrl = SimpleNamespace(poly=FakePoly(), address="ctl", persist_dir=str(tmp_path))
    return w, ctrl


def cfg(ctrl, **kw):
    d = {"kubra_url": URL, "utility_name": NAME, "places": [], "min_customers": 1, "send_alerts": True}
    d.update(kw)
    ka.set_config(ctrl, d)


def P(*levels):
    """A place entry the way the settings page delivers it."""
    d = {}
    for i, v in enumerate(levels):
        d["level%d" % (i + 1)] = v
    return d


def uaddr(ctrl):
    return ctrl.ko["uaddr"]


def area_nodes(ctrl):
    st = ctrl.ko
    return {a: n for a, n in st["nodes"].items() if a != st["uaddr"]}


# ------------------------------------------------------------------ pure helpers

def test_parse_view_id():
    assert ka.parse_view_id("https://kubra.io/stormcenter/views/%s/reports/693f8267-5a6f-4c94-908e-a13175d4b1cd" % VIEW) == VIEW
    assert ka.parse_view_id(URL) == VIEW
    assert ka.parse_view_id(VIEW.upper()) == VIEW
    assert ka.parse_view_id("https://outagemap.example.com/stormcenter/views/%s" % VIEW) is None
    assert ka.parse_view_id("https://kubra.io/stormcenter/") is None
    assert ka.parse_view_id("") is None and ka.parse_view_id(None) is None


def test_parse_time_variants():
    assert ka.parse_time("2026-12-05T17:03:30Z") == 1796490210
    assert ka.parse_time("2026-12-05T17:13:45.332079996Z") == 1796490825
    assert ka.parse_time("2026-12-05T12:03:30-05:00") == 1796490210
    assert ka.parse_time(None) is None and ka.parse_time("soon") is None


def test_etr_minutes():
    assert ka.etr_minutes(None, 100) == 0
    assert ka.etr_minutes(1000 + 3600, 1000) == 60
    assert ka.etr_minutes(1000, 5000) == 0       # already passed


def test_pct_from_counts():
    assert ka.pct(9, 563494) == 0.002
    assert ka.pct(5, 0) == 0.0
    assert ka.pct(1392, 1392) == 100.0


def test_parse_summary_real_shape():
    s = ka.parse_summary(summary())
    assert (s["out"], s["served"], s["count"]) == (9, 563494, 7)
    assert s["updated"] == 1796490825


def test_parse_report_tree():
    tops = ka.parse_report(report(camden_out=3))
    assert [t["name"] for t in tops] == ["CAMDEN", "CUMBERLAND"]
    camden = tops[0]
    assert camden["out"] == 3 and camden["served"] == 72327 and camden["path"] == ["CAMDEN"]
    assert [t["name"] for t in camden["children"]] == ["BERLIN BORO", "BERLIN TWP", "GIBBSBORO BORO"]
    lawrence = tops[1]["children"][0]
    assert lawrence["masked"] is True and lawrence["out"] == 4
    assert lawrence["etr"] == ka.parse_time("2026-12-05T21:00:00Z")
    assert lawrence["path"] == ["CUMBERLAND", "LAWRENCE TWP"] and lawrence["children"] == []


def test_parse_report_any_depth():
    tops = ka.parse_report(three_level_report(out=2))
    cherry = tops[0]["children"][0]["children"][0]
    assert cherry["path"] == ["NJ", "CAMDEN", "CHERRY HILL"] and cherry["out"] == 2


def test_parse_report_rejects_wrong_shape():
    with pytest.raises(KeyError):
        ka.parse_report({"unexpected": True})


def test_config_sources_real_nested_shape():
    assert ka.config_sources(CONF) == ("public/summary-1/data.json",
                                       "public/reports/693f8267-5a6f-4c94-908e-a13175d4b1cd_report.json")
    assert ka.config_sources(CONF_NO_REPORTS)[1] is None


def test_config_sources_flat_shape_and_empty():
    flat = CONF["config"]
    assert ka.config_sources(flat)[1].endswith("_report.json")
    assert ka.config_sources({}) == (ka.DEFAULT_SUMMARY, None)
    assert ka.config_sources(None) == (ka.DEFAULT_SUMMARY, None)


def test_match_name():
    names = ["BERLIN BORO", "BERLIN TWP", "GIBBSBORO BORO"]
    assert ka.match_name("berlin boro", names) == ("BERLIN BORO", [])
    assert ka.match_name("  Gibbs ", names) == ("GIBBSBORO BORO", [])
    assert ka.match_name("berlin", names) == (None, ["BERLIN BORO", "BERLIN TWP"])
    assert ka.match_name("nowhere", names) == (None, [])
    assert ka.match_name("", names) == (None, [])


def test_title_keeps_state_codes():
    assert ka.title("DE") == "DE" and ka.title("MD") == "MD"
    assert ka.title("BERLIN BORO") == "Berlin Boro"
    assert ka.title("CAPE MAY") == "Cape May"


def test_resolve_places_two_levels():
    tops = ka.parse_report(report())
    res, prob = ka.resolve_places([{"levels": ["camden", "berlin boro"]}, {"levels": ["Cumberland"]},
                                   {"levels": ["CAMDEN", "Berlin Boro"]}], tops, VIEW)
    assert prob == []
    assert [r["label"] for r in res] == ["Berlin Boro (Camden)", "Cumberland (all)"]   # duplicate dropped
    assert all(len(r["address"]) <= 14 for r in res)


def test_resolve_places_state_then_county_like_delmarva():
    tops = ka.parse_report(delmarva_report())
    res, prob = ka.resolve_places([{"levels": ["de", "sussex"]}, {"levels": ["MD"]},
                                   {"levels": ["de", "new castle"]}], tops, OTHER_VIEW)
    assert prob == []
    assert [r["label"] for r in res] == ["Sussex (DE)", "MD (all)", "New Castle (DE)"]
    assert res[0]["area"]["out"] == 10 and res[1]["area"]["out"] == 2
    assert len({r["address"] for r in res}) == 3


def test_resolve_places_three_levels():
    tops = ka.parse_report(three_level_report())
    res, prob = ka.resolve_places([{"levels": ["nj", "camden", "cherry"]}, {"levels": ["nj", "camden"]}], tops, VIEW)
    assert prob == []
    assert [r["label"] for r in res] == ["Cherry Hill (Camden, NJ)", "Camden (NJ)"]


def test_resolve_places_too_deep_and_gaps():
    tops = ka.parse_report(report())
    res, prob = ka.resolve_places([{"levels": ["camden", "berlin boro", "x"]}, {"levels": ["camden", "", "x"]}], tops, VIEW)
    assert res == []
    assert "no areas inside" in prob[0]
    assert "empty box before a filled one" in prob[1]


def test_resolve_places_problems_list_valid_names():
    tops = ka.parse_report(report())
    res, prob = ka.resolve_places([{"levels": ["Atlantis"]}, {"levels": ["Camden", "Berlin"]},
                                   {"levels": ["Camden", "Nope"]}, {"levels": ["", "x"]}], tops, VIEW)
    assert res == []
    assert "CAMDEN, CUMBERLAND" in prob[0]
    assert "more than one: BERLIN BORO, BERLIN TWP" in prob[1]
    assert "GIBBSBORO BORO" in prob[2]
    assert "nothing in the first box" in prob[3]


def test_addresses_differ_between_utilities():
    area = ka.parse_report(report())[0]
    assert ka.node_address(area, VIEW) != ka.node_address(area, OTHER_VIEW)
    assert ka.utility_address(VIEW) != ka.utility_address(OTHER_VIEW)
    assert len(ka.utility_address(VIEW)) <= 14


def test_normalize_config_is_blank_by_default():
    c = ka.normalize_config({})
    assert c["kubra_url"] == "" and c["utility_name"] == ""
    assert c["places"] == [] and c["min_customers"] == 1 and c["send_alerts"] is True
    assert ka.normalize_config(None)["kubra_url"] == ""


def test_normalize_config_shapes_and_legacy_keys():
    c = ka.normalize_config({"kubra_url": " " + OTHER_URL + " ", "send_alerts": "false", "min_customers": "0",
                             "places": [{"Level1": " Camden ", "level2": None}, {"county": "de", "town": "Sussex"},
                                        {"level1": "", "level2": ""}, "junk",
                                        {"level1": "a", "level2": "b", "level3": "c", "level4": "d"}]})
    assert c["kubra_url"] == OTHER_URL and c["utility_name"] == ""
    assert c["send_alerts"] is False and c["min_customers"] == 1
    assert c["places"] == [{"levels": ["Camden"]}, {"levels": ["de", "Sussex"]}, {"levels": ["a", "b", "c"]}]
    one = ka.normalize_config({"places": {"level1": "X"}})
    assert one["places"] == [{"levels": ["X"]}]


# ---------------------------------------------------------------- refresh flows

def test_blank_link_asks_for_it_and_does_nothing(env):
    w, ctrl = env
    cfg(ctrl, kubra_url="")
    ka.refresh(ctrl, True)
    assert "Paste your utility's Kubra outage map link" in ctrl.poly.Notices["url"]
    assert w.calls == [] and ctrl.ko["nodes"] == {} and ctrl.poly.added == []


def test_untouched_settings_do_nothing(env):
    w, ctrl = env
    ka.ensure_state(ctrl)           # settings never arrived
    ka.refresh(ctrl, True)
    assert "url" in ctrl.poly.Notices and w.calls == [] and ctrl.poly.added == []


def test_bad_link_shows_notice_and_makes_no_requests(env):
    w, ctrl = env
    cfg(ctrl, kubra_url="https://outagemap.example.com/foo")
    ka.refresh(ctrl, True)
    assert "not a kubra.io link" in ctrl.poly.Notices["url"] and w.calls == [] and ctrl.ko["nodes"] == {}
    cfg(ctrl)
    ka.refresh(ctrl, True)
    assert "url" not in ctrl.poly.Notices and uaddr(ctrl) in ctrl.ko["nodes"]


def test_utility_node_only_when_no_places(env):
    w, ctrl = env
    cfg(ctrl)
    ka.refresh(ctrl, True)
    assert list(ctrl.ko["nodes"]) == [ka.utility_address(VIEW)]
    node = ctrl.ko["nodes"][uaddr(ctrl)]
    v = node.last
    assert v["out"] == 9 and v["served"] == 563494 and v["count"] == 7 and v["active"] is True
    assert node.name == "Test Electric Outages"
    assert not any("/configuration/" in u or "_report" in u for u in w.calls)   # not needed without places
    assert ctrl.poly.Notices == {}


def test_blank_name_gives_plain_node_name_and_alerts_without_source(env):
    w, ctrl = env
    cfg(ctrl, utility_name="", places=[P("camden", "berlin boro")])
    ka.refresh(ctrl, True)
    assert ctrl.ko["nodes"][uaddr(ctrl)].name == "Utility Outages"
    w.report = report(berlin_out=7)
    ka.refresh(ctrl)
    assert "Source" not in ctrl.poly.alerts[0][1] and "7 customers" in ctrl.poly.alerts[0][1]
    w.report = report(berlin_out=0)
    ka.refresh(ctrl)
    assert ctrl.poly.alerts[1][1] == "Power is back on in Berlin Boro (Camden), according to the outage map."


def test_places_make_nodes_and_first_reading_never_alerts(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro"), P("cumberland")])
    ka.refresh(ctrl, True)
    assert len(area_nodes(ctrl)) == 2
    assert ctrl.poly.alerts == []
    names = sorted(n.name for n in area_nodes(ctrl).values())
    assert names == ["Berlin Boro (Camden)", "Cumberland (all)"]
    cum = [n for n in area_nodes(ctrl).values() if n.name.startswith("Cumberland")][0]
    assert cum.last["out"] == 4 and cum.last["masked"] is True
    assert ctrl.poly.Notices == {}


def test_three_level_place_through_refresh(env):
    w, ctrl = env
    w.report = three_level_report()
    cfg(ctrl, places=[P("nj", "camden", "cherry hill")])
    ka.refresh(ctrl, True)
    assert [n.name for n in area_nodes(ctrl).values()] == ["Cherry Hill (Camden, NJ)"]
    w.report = three_level_report(out=40)
    ka.refresh(ctrl)
    assert ctrl.poly.alerts[0][0] == "Power outage: Cherry Hill (Camden, NJ)"


def test_legacy_county_town_settings_still_work(env):
    w, ctrl = env
    cfg(ctrl, places=[{"county": "camden", "town": "berlin boro"}])
    ka.refresh(ctrl, True)
    assert [n.name for n in area_nodes(ctrl).values()] == ["Berlin Boro (Camden)"]


def test_alert_on_start_and_end(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro")])
    ka.refresh(ctrl, True)
    w.report = report(berlin_out=120, etr="2099-12-05T21:00:00Z")
    ka.refresh(ctrl)
    assert len(ctrl.poly.alerts) == 1
    title, body = ctrl.poly.alerts[0]
    assert title == "Power outage: Berlin Boro (Camden)"
    assert "120 customers" in body and "Estimated restoration" in body and "Source: Test Electric" in body
    ka.refresh(ctrl)                                  # still out: no second alert
    assert len(ctrl.poly.alerts) == 1
    w.report = report(berlin_out=0)
    ka.refresh(ctrl)
    assert len(ctrl.poly.alerts) == 2
    assert ctrl.poly.alerts[1][0] == "Power restored: Berlin Boro (Camden)"
    assert ctrl.poly.alerts[1][1] == "Test Electric reports power is back on in Berlin Boro (Camden)."


def test_alert_text_without_etr_and_masked(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro")])
    ka.refresh(ctrl, True)
    w.report = report(berlin_out=4, mask=True)
    ka.refresh(ctrl)
    body = ctrl.poly.alerts[0][1]
    assert "small number of customers (reported as 4)" in body and "No restoration estimate yet" in body


def test_alerts_off_still_tracks_state(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro")], send_alerts=False)
    ka.refresh(ctrl, True)
    w.report = report(berlin_out=50)
    ka.refresh(ctrl)
    assert ctrl.poly.alerts == []
    assert list(ctrl.ko["saved"]["outage"].values()) == [True]


def test_min_customers_threshold(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro")], min_customers=10)
    ka.refresh(ctrl, True)
    w.report = report(berlin_out=3)
    ka.refresh(ctrl)
    assert ctrl.poly.alerts == []
    node = [n for n in area_nodes(ctrl).values()][0]
    assert node.last["active"] is False and node.last["out"] == 3
    w.report = report(berlin_out=30)
    ka.refresh(ctrl)
    assert len(ctrl.poly.alerts) == 1


def test_state_survives_restart_without_duplicate_alert(env, monkeypatch):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro")])
    ka.refresh(ctrl, True)
    w.report = report(berlin_out=50)
    ka.refresh(ctrl)
    assert len(ctrl.poly.alerts) == 1
    # plugin restarts: new controller object, same persist dir, outage still going
    ctrl2 = SimpleNamespace(poly=FakePoly(), address="ctl", persist_dir=ctrl.persist_dir)
    cfg(ctrl2, places=[P("camden", "berlin boro")])
    ka.refresh(ctrl2, True)
    assert ctrl2.poly.alerts == [] and ctrl2.poly.deleted == []      # same utility: nothing replaced
    w.report = report(berlin_out=0)
    ka.refresh(ctrl2)
    assert [a[0] for a in ctrl2.poly.alerts] == ["Power restored: Berlin Boro (Camden)"]


def test_switching_utility_replaces_nodes_and_never_alerts(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro")])
    ka.refresh(ctrl, True)
    old = set(ctrl.ko["nodes"])
    old_util = uaddr(ctrl)
    assert len(old) == 2
    w.report = delmarva_report()
    cfg(ctrl, kubra_url=OTHER_URL, utility_name="Other Power", places=[P("de", "sussex")])
    ka.refresh(ctrl, True)
    assert set(ctrl.poly.deleted) == old
    assert uaddr(ctrl) != old_util and set(ctrl.ko["nodes"]).isdisjoint(old) and len(ctrl.ko["nodes"]) == 2
    assert ctrl.ko["nodes"][uaddr(ctrl)].name == "Other Power Outages"
    assert ctrl.poly.alerts == [] and ctrl.ko["saved"]["view"] == OTHER_VIEW
    assert set(ctrl.ko["saved"]["nodes"]) == set(ctrl.ko["nodes"])


def test_places_from_another_utility_show_notice_after_switch(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro")])
    ka.refresh(ctrl, True)
    w.report = delmarva_report()
    cfg(ctrl, kubra_url=OTHER_URL, places=[P("camden", "berlin boro")])   # forgot to change the places
    ka.refresh(ctrl, True)
    assert "DE, MD" in ctrl.poly.Notices["places"]
    assert list(ctrl.ko["nodes"]) == [uaddr(ctrl)]


def test_ambiguous_town_shows_notice_and_keeps_other_places(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin"), P("camden", "gibbs")])
    ka.refresh(ctrl, True)
    assert len(area_nodes(ctrl)) == 1
    assert "BERLIN BORO, BERLIN TWP" in ctrl.poly.Notices["places"]
    # fixing the entry clears the notice
    cfg(ctrl, places=[P("camden", "berlin boro"), P("camden", "gibbs")])
    ka.refresh(ctrl, True)
    assert "places" not in ctrl.poly.Notices and len(area_nodes(ctrl)) == 2


def test_removed_place_deletes_node_but_typo_does_not(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden", "berlin boro"), P("cumberland")])
    ka.refresh(ctrl, True)
    assert len(area_nodes(ctrl)) == 2
    cfg(ctrl, places=[P("camden", "berlin boro"), P("cumberlnd")])   # typo
    ka.refresh(ctrl, True)
    assert ctrl.poly.deleted == [] and "places" in ctrl.poly.Notices
    cfg(ctrl, places=[P("camden", "berlin boro")])
    ka.refresh(ctrl, True)
    assert len(ctrl.poly.deleted) == 1 and len(area_nodes(ctrl)) == 1
    cfg(ctrl, places=[])
    ka.refresh(ctrl, True)
    assert len(ctrl.poly.deleted) == 2 and area_nodes(ctrl) == {}
    assert uaddr(ctrl) in ctrl.ko["nodes"]


def test_utility_without_area_report(env):
    w, ctrl = env
    w.conf = CONF_NO_REPORTS
    cfg(ctrl, places=[P("camden")])
    ka.refresh(ctrl, True)
    assert list(ctrl.ko["nodes"]) == [uaddr(ctrl)]
    assert "no area report" in ctrl.poly.Notices["places"]


def test_feed_failure_notice_after_three_and_clears(env):
    w, ctrl = env
    cfg(ctrl)
    ka.refresh(ctrl, True)
    w.down = True
    node = ctrl.ko["nodes"][uaddr(ctrl)]
    before = len(node.applied)
    ka.refresh(ctrl)
    ka.refresh(ctrl)
    assert "feed" not in ctrl.poly.Notices
    ka.refresh(ctrl)
    assert "feed" in ctrl.poly.Notices
    assert len(node.applied) == before           # last values kept, nothing overwritten
    w.down = False
    ka.refresh(ctrl)
    assert "feed" not in ctrl.poly.Notices and ctrl.ko["fails"] == 0


def test_malformed_feed_counts_as_failure(env):
    w, ctrl = env
    cfg(ctrl)
    w.summary = {"unexpected": True}
    for _ in range(3):
        ka.refresh(ctrl)
    assert "feed" in ctrl.poly.Notices and ctrl.ko["nodes"] == {}


def test_malformed_report_counts_as_failure_and_keeps_nodes(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden")])
    ka.refresh(ctrl, True)
    n = len(ctrl.ko["nodes"])
    w.report = {"unexpected": True}
    for _ in range(3):
        ka.refresh(ctrl)
    assert "feed" in ctrl.poly.Notices and len(ctrl.ko["nodes"]) == n and ctrl.poly.deleted == []


def test_deployment_change_refetches_configuration_only_then(env):
    w, ctrl = env
    cfg(ctrl, places=[P("camden")])
    ka.refresh(ctrl, True)
    ka.refresh(ctrl)
    assert sum("/configuration/" in u for u in w.calls) == 1
    assert sum(u.endswith("/views/" + VIEW) for u in w.calls) == 1


def test_overlapping_refresh_is_merged(env):
    w, ctrl = env
    cfg(ctrl)
    st = ka.ensure_state(ctrl)
    st["lock"].acquire()
    ka.refresh(ctrl)
    assert st["again"] is True and w.calls == []
    st["lock"].release()


def test_first_report_resends_forced(env):
    w, ctrl = env
    cfg(ctrl)
    ka.refresh(ctrl, False)
    node = ctrl.ko["nodes"][uaddr(ctrl)]
    node.applied.clear()
    ka._first_report(ctrl, node)
    assert len(node.applied) == 1 and node.applied[0][1] is True
    ctrl.ko["stopping"] = True
    ka._first_report(ctrl, node)
    assert len(node.applied) == 1


# ----------------------------------------------------------------- node classes

def bare(cls):
    n = cls.__new__(cls)
    n.last = None
    n.calls = []
    n.setDriver = lambda d, v, *a, **k: n.calls.append((d, v, k.get("force", False), k.get("text")))
    return n


VALS = {"active": True, "out": 4, "pct": 0.17, "served": 2500, "count": 1, "etr_min": 95, "updated": 1796490825}


def test_area_node_sends_every_driver():
    n = bare(kubra_nodes.AreaNode)
    n.apply(VALS, True)
    sent = {d: v for d, v, f, t in n.calls}
    assert sent == {"ST": 1, "CUST_OUT": 4, "CUST_PCT": 0.17, "CUST_SRV": 2500, "OUT_CNT": 1, "TIME": 1796490825, "TIMEREM": 95}
    assert all(f for d, v, f, t in n.calls)
    assert [t for d, v, f, t in n.calls if d == "TIME"][0]


def test_utility_node_has_no_restoration_driver():
    n = bare(kubra_nodes.UtilityNode)
    n.apply(VALS)
    assert "TIMEREM" not in {d for d, *_ in n.calls}
    assert all(not f for d, v, f, t in n.calls)


def test_text_keyword_falls_back_on_old_interface():
    n = kubra_nodes.AreaNode.__new__(kubra_nodes.AreaNode)
    sent = []

    def old_set(driver, value, force=False):
        sent.append(driver)
    n.setDriver = old_set
    n._send("TIME", 5, False, text="x")
    assert sent == ["TIME"]


@pytest.mark.parametrize("nodedef,cls", [("utility", kubra_nodes.UtilityNode), ("area", kubra_nodes.AreaNode)])
def test_profile_and_node_drivers_match(nodedef, cls):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profile.json")
    with open(path) as fh:
        prof = json.load(fh)
    nd = [n for n in prof["nodedefs"] if n["id"] == nodedef][0]
    assert cls.id == nodedef
    assert {p["id"] for p in nd["properties"]} == {d["driver"] for d in cls.drivers}
    editors = {e["id"]: e for e in prof["editors"]}
    uoms = {d["driver"]: str(d["uom"]) for d in cls.drivers}
    for p in nd["properties"]:
        assert editors[p["editor"]]["ranges"][0]["uom"] == uoms[p["id"]]
