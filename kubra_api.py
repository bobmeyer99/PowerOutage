"""KUBRA Storm Center client and refresh logic for the Power Outage plugin.

Written from scratch against endpoints observed live on real utility maps
(no code copied from any other project). Kubra publishes no official API for
this, so every step is defensive and the plugin shows a notice if the feed
stops matching what it expects.

Flow (all plain HTTPS GET, no login):
  1. /stormcenter/views/<viewId>                 -> page; contains instanceId
  2. /stormcenter/api/v1/stormcenters/<inst>/views/<view>/currentState
        -> stormcenterDeploymentId and data.interval_generation_data (changes
           every update cycle)
  3. /<interval_generation_data>/public/summary-1/data.json   -> utility totals
  4. /stormcenter/api/v1/stormcenters/<inst>/views/<view>/configuration/<dep>
        -> {"config": {...}} saying where the summary / area report files are
  5. /<interval_generation_data>/<report source>              -> area report
        (a tree of areas: ACE is county > town, Delmarva is state > county;
        the parser follows nested 'areas' to any depth)
"""

from __future__ import annotations

import calendar
import hashlib
import json
import os
import re
import threading
import time
from urllib.parse import urlparse

import requests
import udi_interface

import kubra_nodes

LOGGER = udi_interface.LOGGER

BASE = "https://kubra.io"
DEFAULT_SUMMARY = "public/summary-1/data.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (eisy Power Outage plugin)"}
TIMEOUT = 20
FAIL_NOTICE_AFTER = 3
FIRST_REPORT_DELAY = 4
MAX_LEVELS = 3

TEST_ALERT_TITLE = "Power Outage test alert"
TEST_ALERT_BODY = ("This is a test from the Power Outage plugin. If you can read this on your phone, "
                   "outage alerts will reach you.")
TEST_ALERT_OFF_NOTE = (" Note: outage alerts are switched off in the plugin settings, "
                       "so a real outage will not send one until you turn them on.")

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


# ---------------------------------------------------------------- small helpers

def _int(v, default=0):
    try:
        if v is None or isinstance(v, bool):
            return default
        return int(round(float(v)))
    except (TypeError, ValueError):
        return default


def _bool(v, default=True):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off"):
            return False
    return default


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip()).upper()


def pct(out, served):
    """Percent of customers out, worked out from the counts (Kubra's own percent is capped on small outages)."""
    if not served or served <= 0:
        return 0.0
    return round(out * 100.0 / served, 3)


def parse_time(s):
    """ISO-8601 timestamp (Z or offset, optional fractional seconds of any length) -> epoch seconds, or None."""
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?$", str(s).strip())
    if not m:
        return None
    y, mo, d, h, mi, se = (int(x) for x in m.groups()[:6])
    epoch = calendar.timegm((y, mo, d, h, mi, se, 0, 0, 0))
    tz = m.group(7)
    if tz and tz != "Z":
        sign = 1 if tz[0] == "+" else -1
        digits = tz[1:].replace(":", "")
        epoch -= sign * (int(digits[:2]) * 3600 + int(digits[2:4]) * 60)
    return epoch


def fmt_time(epoch):
    """Local (eisy time zone) short time text for alerts."""
    try:
        return time.strftime("%a %I:%M %p", time.localtime(epoch))
    except Exception:
        return "unknown"


def etr_minutes(etr, now=None):
    """Minutes from now until the estimated restoration time; 0 when there is none or it has passed."""
    if not etr:
        return 0
    now = time.time() if now is None else now
    return max(0, int(round((etr - now) / 60.0)))


# ------------------------------------------------------------------- Kubra I/O

def parse_view_id(url):
    """Pull the Kubra view id out of an outage-map link. Returns None if it is not a kubra.io link."""
    s = str(url or "").strip()
    if re.fullmatch(_UUID, s):
        return s.lower()
    try:
        host = (urlparse(s).hostname or "").lower()
    except ValueError:
        return None
    if not (host == "kubra.io" or host.endswith(".kubra.io")):
        return None
    m = re.search(r"/views/(" + _UUID + r")", s)
    return m.group(1).lower() if m else None


def _get(url, as_json=True):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json() if as_json else r.text


def fetch_instance_id(view_id):
    text = _get("%s/stormcenter/views/%s" % (BASE, view_id), as_json=False)
    m = re.search(r"instanceId\s*[:=]\s*['\"](" + _UUID + r")['\"]", text or "")
    if not m:
        raise ValueError("instanceId not found on the Kubra page for this view")
    return m.group(1).lower()


def current_state(inst, view):
    return _get("%s/stormcenter/api/v1/stormcenters/%s/views/%s/currentState?preview=false" % (BASE, inst, view))


def state_ids(cs):
    dep = cs["stormcenterDeploymentId"]
    ig = cs["data"]["interval_generation_data"]
    if not dep or not ig:
        raise ValueError("currentState has no deployment id / data path")
    return dep, str(ig).strip("/")


def configuration(inst, view, dep):
    return _get("%s/stormcenter/api/v1/stormcenters/%s/views/%s/configuration/%s?preview=false" % (BASE, inst, view, dep))


def config_sources(conf):
    """(summary file path, area report file path or None) from the configuration document.

    The real document is {"version":..., "config": {"summary":..., "reports":...}}; a flat
    document with summary/reports at the top level is accepted too.
    """
    if isinstance(conf, dict) and isinstance(conf.get("config"), dict):
        conf = conf["config"]
    summary = DEFAULT_SUMMARY
    report = None
    try:
        src = conf["summary"]["data"]["interval_generation_data"]["source"]
        if src:
            summary = str(src).strip("/")
    except (KeyError, TypeError):
        pass
    try:
        items = conf["reports"]["data"]["interval_generation_data"]
        if isinstance(items, dict):
            items = [items]
        srcs = [str(i.get("source")).strip("/") for i in (items or []) if isinstance(i, dict) and i.get("source")]
        if srcs:
            report = next((s for s in srcs if s.endswith("_report.json")), srcs[0])
    except (KeyError, TypeError, AttributeError):
        pass
    return summary, report


# --------------------------------------------------------------------- parsing

def parse_summary(js):
    sf = js["summaryFileData"]
    t = sf["totals"][0]
    out = _int((t.get("total_cust_a") or {}).get("val"))
    served = _int(t.get("total_cust_s"))
    return {
        "name": "", "path": [], "area_id": "",
        "out": out, "served": served, "pct": pct(out, served),
        "count": _int(t.get("total_outages")), "etr": None, "masked": False,
        "updated": parse_time(sf.get("date_generated")),
    }


def _area_info(node, path):
    ca = node.get("cust_a") if isinstance(node.get("cust_a"), dict) else {}
    out = _int(ca.get("val"))
    served = _int(node.get("cust_s"))
    return {
        "name": path[-1], "path": path,
        "area_id": str(node.get("areaId") or ""),
        "out": out, "served": served, "pct": pct(out, served),
        "count": _int(node.get("n_out")),
        "etr": parse_time(node.get("etr")),
        "masked": "mask" in ca,
    }


def _build(nodes, parent_path):
    out = []
    for a in nodes or []:
        if not isinstance(a, dict):
            continue
        path = list(parent_path) + [str(a.get("name") or "").strip()]
        info = _area_info(a, path)
        info["children"] = _build(a.get("areas"), path)
        out.append(info)
    return out


def parse_report(rep):
    """Area report -> tree: a list of top-level areas, each with 'children' (the areas inside it, to any depth).

    Every area carries its 'path' (names from the top level down to itself).
    """
    return _build(rep["file_data"]["areas"], [])


def match_name(want, names):
    """Match a typed name against valid names. Returns (match or None, candidates).

    Exact (ignoring case/extra spaces) wins; otherwise a unique 'contains' match;
    several 'contains' matches come back as candidates (ambiguous); none -> (None, []).
    """
    w = _norm(want)
    if not w:
        return None, []
    for n in names:
        if _norm(n) == w:
            return n, []
    cands = [n for n in names if w in _norm(n)]
    if len(cands) == 1:
        return cands[0], []
    return None, sorted(cands)


def title(s):
    """Title-case a name, but leave short all-capital codes such as DE or MD alone."""
    s = str(s or "").strip()
    return s if (s.isupper() and len(s) <= 3) else s.title()


def label_for(area):
    """'Berlin Boro (Camden)' for a two-level path, 'Camden (all)' for a top-level one, 'Cherry Hill (Camden, NJ)' for three."""
    path = area["path"]
    if len(path) <= 1:
        return "%s (all)" % title(path[0] if path else area.get("name"))
    return "%s (%s)" % (title(path[-1]), ", ".join(title(p) for p in reversed(path[:-1])))


def node_address(area, view=""):
    key = "%s|%s" % (view, area.get("area_id") or "|".join(area.get("path") or []))
    return "a" + hashlib.md5(key.encode("utf-8")).hexdigest()[:10]


def utility_address(view):
    """Each utility gets its own whole-utility node address, so switching utilities replaces the node cleanly."""
    return "u" + hashlib.md5(str(view).encode("utf-8")).hexdigest()[:10]


def _bad(kind, typed, cands, valid):
    if cands:
        return "%s '%s' matches more than one: %s." % (kind, typed, ", ".join(cands))
    return "%s '%s' is not one of: %s." % (kind, typed, ", ".join(sorted(valid)))


def resolve_places(places, tops, view=""):
    """Match the customer's places against the utility's report tree. Returns (resolved, problems)."""
    resolved, problems, seen = [], [], set()
    for p in places:
        levels = list(p.get("levels") or [])
        if not levels or not _norm(levels[0]):
            problems.append("A place has nothing in the first box.")
            continue
        if any(not _norm(x) for x in levels):
            problems.append("A place has an empty box before a filled one: %s."
                            % " > ".join(x if _norm(x) else "(blank)" for x in levels))
            continue
        choices, area, trail, failed = tops, None, [], False
        for i, want in enumerate(levels):
            names = [c["name"] for c in choices]
            if not names:
                problems.append("Box %d ('%s'): there are no areas inside %s." % (i + 1, want, ", ".join(reversed(trail))))
                failed = True
                break
            m, cands = match_name(want, names)
            if not m:
                typed = want + "".join(", " + t for t in reversed(trail))
                problems.append(_bad("Box %d" % (i + 1), typed, cands, names))
                failed = True
                break
            area = next(c for c in choices if c["name"] == m)
            trail.append(m)
            choices = area["children"]
        if failed:
            continue
        addr = node_address(area, view)
        if addr in seen:
            continue
        seen.add(addr)
        resolved.append({"address": addr, "label": label_for(area), "area": area})
    return resolved, problems


# ---------------------------------------------------------------------- config

def _levels(it):
    """One place entry -> its list of names, trailing blanks dropped. Old county/town keys are still read."""
    vals = [it.get("level1") or it.get("county"), it.get("level2") or it.get("town"), it.get("level3")]
    out = [str(v or "").strip() for v in vals[:MAX_LEVELS]]
    while out and not out[-1]:
        out.pop()
    return out


def normalize_config(data):
    d = {str(k).lower(): v for k, v in data.items()} if isinstance(data, dict) else {}
    places = []
    raw = d.get("places")
    if isinstance(raw, dict):
        raw = [raw]
    for item in raw or []:
        if isinstance(item, dict):
            levels = _levels({str(k).lower(): v for k, v in item.items()})
            if levels:
                places.append({"levels": levels})
    return {
        "kubra_url": str(d.get("kubra_url") or "").strip(),
        "utility_name": str(d.get("utility_name") or "").strip(),
        "places": places,
        "min_customers": max(1, _int(d.get("min_customers"), 1)),
        "send_alerts": _bool(d.get("send_alerts"), True),
    }


def _state_path(ctrl):
    d = getattr(ctrl, "persist_dir", None)
    return os.path.join(d, "state.json") if d else None


def _load(ctrl):
    out = {"nodes": {}, "outage": {}, "view": None}
    p = _state_path(ctrl)
    if not p:
        return out
    try:
        with open(p) as fh:
            data = json.load(fh)
        for k in ("nodes", "outage"):
            if isinstance(data.get(k), dict):
                out[k] = data[k]
        if isinstance(data.get("view"), str):
            out["view"] = data["view"]
    except (OSError, ValueError, AttributeError):
        pass
    return out


def _save(ctrl, st):
    p = _state_path(ctrl)
    if not p:
        return
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(st["saved"], fh)
        os.replace(tmp, p)
    except OSError:
        LOGGER.exception("Could not save plugin state")


def ensure_state(ctrl):
    st = getattr(ctrl, "ko", None)
    if st is None:
        st = {
            "cfg": normalize_config({}), "started": False, "stopping": False,
            "lock": threading.Lock(), "again": False, "fails": 0,
            "view": None, "inst": None, "dep": None, "conf": None, "conf_dep": None,
            "uaddr": None, "nodes": {}, "saved": _load(ctrl),
        }
        ctrl.ko = st
    return st


def set_config(ctrl, data):
    st = ensure_state(ctrl)
    st["cfg"] = normalize_config(data)
    LOGGER.info("Settings: %d place(s), alerts %s, min customers %d",
                len(st["cfg"]["places"]), st["cfg"]["send_alerts"], st["cfg"]["min_customers"])


def _notice(ctrl, key, text):
    try:
        if text:
            ctrl.poly.Notices[key] = text
        else:
            ctrl.poly.Notices.delete(key)
    except Exception:
        LOGGER.debug("notice %s not changed", key)


# ------------------------------------------------------------------ node work

def _first_report(ctrl, node):
    """A status sent right after addNode can be lost before the system has saved the node; send again, forced."""
    try:
        if ensure_state(ctrl)["stopping"]:
            return
        if getattr(node, "last", None):
            node.apply(node.last, True)
    except Exception:
        LOGGER.exception("first report failed")


def _get_node(ctrl, st, address, cls, name):
    node = st["nodes"].get(address)
    if node is not None:
        return node
    poly = ctrl.poly
    node = cls(poly, ctrl.address, poly.getValidAddress(address), poly.getValidName(name))
    poly.addNode(node)
    st["nodes"][address] = node
    st["saved"]["nodes"][address] = name
    t = threading.Timer(FIRST_REPORT_DELAY, _first_report, args=(ctrl, node))
    t.daemon = True
    t.start()
    return node


def _drop_node(ctrl, st, address):
    try:
        ctrl.poly.delNode(ctrl.poly.getValidAddress(address))
    except Exception:
        LOGGER.exception("could not delete node %s", address)
    st["nodes"].pop(address, None)
    st["saved"]["nodes"].pop(address, None)
    st["saved"]["outage"].pop(address, None)


def _switch_utility(ctrl, st, view):
    """If the customer pointed the plugin at a different utility, remove the old utility's nodes (new ones get new addresses)."""
    saved = st["saved"]
    if saved.get("view") == view:
        return
    if saved.get("view"):
        LOGGER.info("Kubra link changed to a different utility; replacing its nodes")
        for addr in list(saved["nodes"]):
            _drop_node(ctrl, st, addr)
        saved["outage"].clear()
        _notice(ctrl, "places", None)
    saved["view"] = view
    _save(ctrl, st)


def _values(info, thr, updated):
    v = dict(info)
    v["active"] = info["out"] >= thr
    v["etr_min"] = etr_minutes(info.get("etr"))
    v["updated"] = updated
    return v


def _alert(ctrl, st, address, label, v):
    """Send a UD Mobile alert on an outage start/end. Returns True if the remembered state changed."""
    outage = st["saved"]["outage"]
    prev = outage.get(address)
    now = bool(v["active"])
    outage[address] = now
    if prev is None:
        return True          # first time seen: remember, never alert
    if prev == now:
        return False
    if not st["cfg"]["send_alerts"]:
        return True
    util = st["cfg"]["utility_name"]
    if now:
        who = ("A small number of customers (reported as %d)" % v["out"]) if v.get("masked") else \
              ("%d customer%s" % (v["out"], "" if v["out"] == 1 else "s"))
        body = "%s without power in %s (%g%% of customers)." % (who, label, v["pct"])
        if v.get("etr"):
            body += " Estimated restoration %s." % fmt_time(v["etr"])
        else:
            body += " No restoration estimate yet."
        if util:
            body += " Source: %s." % util
        title_text = "Power outage: %s" % label
    else:
        title_text = "Power restored: %s" % label
        if util:
            body = "%s reports power is back on in %s." % (util, label)
        else:
            body = "Power is back on in %s, according to the outage map." % label
    try:
        ctrl.poly.udm_alert(title_text, body)
        LOGGER.info("Alert sent: %s", title_text)
    except Exception:
        LOGGER.exception("UD Mobile alert failed")
    return True


def send_test_alert(ctrl):
    """Send one fixed UD Mobile test notification. Returns True if it was handed to the system.

    Never reads Kubra and never touches the remembered outage state, so it cannot cause or hide a real alert.
    It sends even when outage alerts are switched off in the settings, and says so in the text.
    """
    st = ensure_state(ctrl)
    body = TEST_ALERT_BODY
    if not st["cfg"]["send_alerts"]:
        body += TEST_ALERT_OFF_NOTE
    try:
        ctrl.poly.udm_alert(TEST_ALERT_TITLE, body)
    except Exception as ex:
        LOGGER.exception("UD Mobile test alert failed")
        _notice(ctrl, "testalert", "The test alert could not be sent (%s). See the plugin log for details." % ex)
        return False
    LOGGER.info("Test alert sent")
    _notice(ctrl, "testalert", None)
    return True


def _apply_places(ctrl, st, summary_updated, tops, force):
    cfg = st["cfg"]
    resolved, problems = resolve_places(cfg["places"], tops, st["view"])
    _notice(ctrl, "places", ("Check Places to watch in the settings. " + " ".join(problems)) if problems else None)
    changed = False
    for r in resolved:
        node = _get_node(ctrl, st, r["address"], kubra_nodes.AreaNode, r["label"])
        v = _values(r["area"], cfg["min_customers"], summary_updated)
        node.apply(v, force)
        if _alert(ctrl, st, r["address"], r["label"], v):
            changed = True
    if not problems:
        wanted = {r["address"] for r in resolved}
        for addr in [a for a in st["saved"]["nodes"] if a != st["uaddr"] and a not in wanted]:
            _drop_node(ctrl, st, addr)
            changed = True
    if changed:
        _save(ctrl, st)


# --------------------------------------------------------------------- refresh

def _fail(ctrl, st, ex):
    st["fails"] += 1
    LOGGER.warning("Kubra refresh failed (%d in a row): %s", st["fails"], ex)
    st["inst"] = None
    st["conf"] = None
    st["conf_dep"] = None
    if st["fails"] >= FAIL_NOTICE_AFTER:
        _notice(ctrl, "feed", "Could not read outage data from Kubra (%s). The last values are kept and the plugin keeps trying. "
                              "If this lasts, Kubra may have changed its feed." % ex)


def _refresh_once(ctrl, st, force):
    if st["stopping"]:
        return
    cfg = st["cfg"]
    view = parse_view_id(cfg["kubra_url"])
    if not view:
        if not cfg["kubra_url"]:
            _notice(ctrl, "url", "Paste your utility's Kubra outage map link into the settings. Open your utility's outage map "
                                 "in a browser and copy its kubra.io address (it contains /stormcenter/views/).")
        else:
            _notice(ctrl, "url", "The Kubra outage map link in the settings is not a kubra.io link with /views/<id>. "
                                 "Open your utility's outage map and paste its kubra.io address.")
        return
    _notice(ctrl, "url", None)
    if view != st["view"]:
        st.update(view=view, inst=None, dep=None, conf=None, conf_dep=None)
    counties = None
    no_report = False
    try:
        if not st["inst"]:
            st["inst"] = fetch_instance_id(view)
        cs = current_state(st["inst"], view)
        dep, ig = state_ids(cs)
        if cfg["places"] and (st["conf"] is None or st["conf_dep"] != dep):
            st["conf"] = configuration(st["inst"], view, dep)
            st["conf_dep"] = dep
        st["dep"] = dep
        summary_src, report_src = config_sources(st["conf"]) if st["conf"] else (DEFAULT_SUMMARY, None)
        summary = parse_summary(_get("%s/%s/%s" % (BASE, ig, summary_src)))
        if cfg["places"]:
            if report_src:
                counties = parse_report(_get("%s/%s/%s" % (BASE, ig, report_src)))
            else:
                no_report = True
    except Exception as ex:  # network, JSON or shape problems all end up here on purpose
        _fail(ctrl, st, ex)
        return
    st["fails"] = 0
    _notice(ctrl, "feed", None)
    updated = summary.get("updated") or int(time.time())

    _switch_utility(ctrl, st, view)
    st["uaddr"] = utility_address(view)
    uname = ("%s Outages" % cfg["utility_name"]) if cfg["utility_name"] else "Utility Outages"
    unode = _get_node(ctrl, st, st["uaddr"], kubra_nodes.UtilityNode, uname)
    unode.apply(_values(summary, cfg["min_customers"], updated), force)

    if not cfg["places"]:
        _notice(ctrl, "places", None)
        stale = [a for a in st["saved"]["nodes"] if a != st["uaddr"]]
        for addr in stale:
            _drop_node(ctrl, st, addr)
        if stale:
            _save(ctrl, st)
    elif no_report:
        _notice(ctrl, "places", "This utility's Kubra map has no area report the plugin can read, "
                                "so only the whole-utility node is shown.")
    else:
        _apply_places(ctrl, st, updated, counties, force)


def refresh(ctrl, force=False):
    """Read Kubra and update every node. Safe to call from any thread; overlapping calls are merged."""
    st = ensure_state(ctrl)
    if not st["lock"].acquire(blocking=False):
        st["again"] = True
        return
    try:
        while True:
            st["again"] = False
            try:
                _refresh_once(ctrl, st, force)
            except Exception:
                LOGGER.exception("unexpected error during refresh")
            if not st["again"] or st["stopping"]:
                break
            force = True
    finally:
        st["lock"].release()
