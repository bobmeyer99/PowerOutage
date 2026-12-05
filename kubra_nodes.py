"""Node classes for the Power Outage plugin: one whole-utility node and one node per watched place."""

from __future__ import annotations

import time

import udi_interface

LOGGER = udi_interface.LOGGER


def _local_text(epoch):
    try:
        return time.strftime("%a %I:%M %p", time.localtime(epoch))
    except Exception:
        return None


def _send_driver(self, driver, value, force=False, text=None):
    """Set one driver; text= shows a readable string next to the number (falls back on an older udi_interface)."""
    try:
        if text is not None:
            self.setDriver(driver, value, force=force, text=text)
        else:
            self.setDriver(driver, value, force=force)
    except TypeError:
        self.setDriver(driver, value, force=force)


def _apply_common(self, v, force=False):
    """Push the readings both node types share."""
    self.last = v
    self._send("ST", 1 if v.get("active") else 0, force)
    self._send("CUST_OUT", int(v.get("out", 0)), force)
    self._send("CUST_PCT", float(v.get("pct", 0.0)), force)
    self._send("CUST_SRV", int(v.get("served", 0)), force)
    self._send("OUT_CNT", int(v.get("count", 0)), force)
    updated = int(v.get("updated") or time.time())
    self._send("TIME", updated, force, text=_local_text(updated))


class UtilityNode(udi_interface.Node):
    id = "utility"
    drivers = [
        {"driver": "ST", "value": 0, "uom": 25, "name": "Outage Active"},
        {"driver": "CUST_OUT", "value": 0, "uom": 56, "name": "Customers Out"},
        {"driver": "CUST_PCT", "value": 0, "uom": 51, "name": "Percent of Customers Out"},
        {"driver": "CUST_SRV", "value": 0, "uom": 56, "name": "Customers Served"},
        {"driver": "OUT_CNT", "value": 0, "uom": 56, "name": "Number of Outages"},
        {"driver": "TIME", "value": 0, "uom": 151, "name": "Data Updated"},
    ]
    last = None
    _send = _send_driver

    def apply(self, v, force=False):
        _apply_common(self, v, force)


class AreaNode(udi_interface.Node):
    id = "area"
    drivers = [
        {"driver": "ST", "value": 0, "uom": 25, "name": "Outage Active"},
        {"driver": "CUST_OUT", "value": 0, "uom": 56, "name": "Customers Out"},
        {"driver": "CUST_PCT", "value": 0, "uom": 51, "name": "Percent of Customers Out"},
        {"driver": "CUST_SRV", "value": 0, "uom": 56, "name": "Customers Served"},
        {"driver": "OUT_CNT", "value": 0, "uom": 56, "name": "Number of Outages"},
        {"driver": "TIMEREM", "value": 0, "uom": 45, "name": "Restoration In"},
        {"driver": "TIME", "value": 0, "uom": 151, "name": "Data Updated"},
    ]
    last = None
    _send = _send_driver

    def apply(self, v, force=False):
        _apply_common(self, v, force)
        self._send("TIMEREM", int(v.get("etr_min", 0)), force)
