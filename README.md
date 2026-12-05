# Power Outage

# Power Outage (formerly Kubra Outage)

Shows power-outage status from your utility's public **KUBRA Storm Center** outage map on your eisy, and can send a **UD Mobile alert** when an outage starts and when it ends. No utility login is needed. It reads the same public data the utility's own outage map shows, and it works with any utility whose outage map is a `kubra.io` link.

## What you get

- A **whole-utility** node: outage yes/no, customers out, percent of customers out, customers served, number of outages, and when the data was last updated.
- One node for **each place you choose to watch** with the same values plus **Restoration In** (minutes until the utility's estimated restoration time; 0 means no estimate yet).
- An optional **UD Mobile alert** when an outage starts or ends in a watched place.
- A **Refresh Now** command on the main node.
- A **Send Test Alert** command on the main node, to check that alerts reach your phone.

Data is checked every 10 minutes. The utility's own map only updates about that often, so checking more often would not help.

## Setup

1. Install the plugin and open its settings page. Nothing is shown until you give it your utility's map link.
2. In a browser, open your utility's outage map. If its address is a `kubra.io/stormcenter/views/...` link, copy it into **Kubra outage map link**. The whole-utility node appears.
3. Optional: type your **Utility name**. It is used in the node's name and in alert text. Leave it blank for a plain "Utility Outages" node.
4. Optional: under **Places to watch**, add an entry for each place. Fill the boxes from the biggest area to the smallest. Leave the later boxes blank to watch the whole bigger area.
   - Atlantic City Electric: county, then town. For example *Camden*, then *Berlin Boro*.
   - Delmarva Power: state, then county. For example *DE*, then *Sussex*.
   - Names are not case sensitive, and a partial name works if it matches only one place. If a name does not match, a notice on the settings page lists the valid names.
5. Leave **Send UD Mobile alerts** on to be notified. **Count as an outage at this many customers** lets you ignore tiny outages (1 = any outage).
6. Press **Send Test Alert** on the main node. A test notification should arrive in UD Mobile. If it does not, a notice appears on the settings page and the plugin log has the reason.

Switching to a different utility later is fine: change the link and the places. The old utility's nodes are replaced by the new utility's, and the switch itself sends no alerts.

## What has and has not been tested

- The whole-utility numbers and the area lists were read live from two utilities' maps: Atlantic City Electric (county, then town) and Delmarva Power (state, then county). Both have two levels of areas.
- The place boxes allow up to three levels, and the code follows nested areas to any depth, but no real utility with three levels has been tried. That part is checked only with made-up data.
- The test alert was confirmed to arrive in UD Mobile on a real eisy. A real outage start and end alert has not been seen yet; that part is checked only with made-up data.
- The plugin cannot work out a utility's name from Kubra's data, which is why the name is a setting.
- Utilities that run Kubra behind their own web address (not a `kubra.io` link) are not supported yet.

## Good to know

- This is **area** data from the utility, not your own meter. It cannot tell you whether *your* house has power, and the eisy itself loses power in an outage unless it has battery backup.
- Utilities may hide small outage counts: a small outage can appear as a capped value (for example 4) flagged by Kubra. The plugin passes the value along. The percentage is worked out by the plugin from customers out divided by customers served, because Kubra's own percentage is capped on small outages.
- The first reading after install never sends an alert; alerts happen only when a place changes from no outage to outage or back. The last state is remembered across restarts.
- **Send Test Alert** sends one fixed test message. It does not look at outage data and does not change what the plugin remembers, so it never causes or hides a real alert. It sends even when **Send UD Mobile alerts** is off, and the message says so.
- Kubra publishes no official API for this. If it changes its feed, a notice appears on the settings page after three failed checks and the last values are kept.
- The utility name only applies when the whole-utility node is first created.
- Alerts are for watched places only, not for the whole-utility node (which is almost always above zero).
- This plugin was called **Kubra Outage** in versions up to 0.3.0. Only the display name changed; settings, nodes and the saved outage state are unchanged. An already-created controller node may keep showing its old name until you rename it on the Nodes page.

## Data source and fair use

The plugin makes three small requests every 10 minutes to `kubra.io` (the same files the public map loads). It does not log in, and it identifies itself with a plugin user agent. Kubra's and the utilities' terms of use were not reviewed; use it at your own discretion and please do not lower the polling interval.

## License Notice

This plugin's development referenced the following source(s), whose license is not on the standard permissive allowlist. Review their license terms before relying on or redistributing this plugin:

- [AI Art Frame: uploadImage does not add images to the album that next/previous commands navigate — next stuck until a Mobile-App upload re-syncs the album · Issue #489 · OpenWonderLabs/SwitchBotAPI · GitHub](https://github.com/OpenWonderLabs/SwitchBotAPI/issues/489) -- license: unknown
- [Add support for CRUD image functionality in AI Art Frame in the API · Issue #461 · OpenWonderLabs/SwitchBotAPI · GitHub](https://github.com/OpenWonderLabs/SwitchBotAPI/issues/461) -- license: unknown
- [feat: port pySwitchbot 3.8.3-3.15.1 by donavanbecker · Pull Request #366 · OpenWonderLabs/node-switchbot · GitHub](https://github.com/OpenWonderLabs/node-switchbot/pull/366) -- license: ISC
- [SwitchBotAPI/devices/others/ai-art-frame.md at main · OpenWonderLabs/SwitchBotAPI · GitHub](https://github.com/OpenWonderLabs/SwitchBotAPI/blob/main/devices/others/ai-art-frame.md) -- license: unknown
- [GitHub - OpenWonderLabs/SwitchBotAPI: SwitchBot Open API Documents · GitHub](https://github.com/OpenWonderLabs/SwitchBotAPI) -- license: unknown
- [fgregg/kubra](https://github.com/fgregg/kubra) -- license: NOASSERTION
- [mrcolbyrussell/power-outage-data](https://github.com/mrcolbyrussell/power-outage-data) -- license: unknown
- [GitHub - peterg889/power-tracker · GitHub](https://github.com/peterg889/power-tracker) -- license: unknown
- [power-outage-data/kubra_scraper.py at master · openkentuckiana/power-outage-data · GitHub](https://github.com/codeforkyana/power-outage-data/blob/master/kubra_scraper.py) -- license: unknown
- [GitHub - geoJaSON/em_aggregator · GitHub](https://github.com/geoJaSON/em_aggregator) -- license: unknown

See LICENSE.md for full third-party attribution.
