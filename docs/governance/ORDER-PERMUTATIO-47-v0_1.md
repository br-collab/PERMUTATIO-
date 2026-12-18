# ORDER PERMUTATIO-47 v0.1: Agent control plane on PRAETORIUM

SIMULATOR, NO REAL MONEY, NOT A BANK.

## What was built

1. A read only panel, "Agent control plane", on PRAETORIUM (`ui/praetorium.html`, nav link "Agents"). It shows, for the demo day: every registered agent with status, mandate summary, key version and due date; notices with state (open, acknowledged, overdue); alerts; scheduled key rotations.
2. `scripts/export_snapshot.py` gains `agent_control(now)`, written into `ui/data/snapshot.js` under `agent_control`. It reads the query views, the registry replica and the notice board. No key material is copied. The client file (`client-orvane.js`) is unchanged, because `client_view` is a whitelist.
3. Query layer: view `v_agent_quarantines` and worked example `agent-quarantines`.

## Defect fixed (from order 46)

`v_agents` ignored `KYA_QUARANTINED`, so the live query view showed a quarantined agent as active while the registry replica showed it quarantined. `v_agents_base.status` now takes the latest of `KYA_DISABLED` or `KYA_QUARANTINED` by sequence number. A human disable that comes after a quarantine wins, as in the replica. Tests: `tests/order_47/`.

## What it does not do

- No buttons, inputs or forms. The panel cannot acknowledge a notice, lift a quarantine or rotate a key. The page says so.
- Demo day only. It does not read a live store.
- There is still no path to lift a quarantine (order 46 limit).
- Overdue notices are shown, not escalated.

## Tests

`tests/order_47/test_agent_control_screen.py`: view and replica agree on every agent; quarantine queryable; snapshot content and determinism; no key or secret strings; client file has no agent control data; panel has no controls, states it is read only, is linked from the nav, carries the marker.
