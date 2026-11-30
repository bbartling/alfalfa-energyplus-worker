# EnergyPlus live co-simulation HTTP contract

Canonical server: `sim-device/eplus/cosim_server.py` (`app.cosim_main:app`). A mirror for NF bridge clients lives in `nf_bridge/docs/cosim-http-contract.md` (PR #17); keep both in sync when the contract changes.

Implementations MUST use these paths only (no parallel `/v1/cosim/…` API).

## Health

`GET /health` or `GET /healthz` — service OK and listed `bundles`.

## Sessions

### Create

`POST /v1/sessions`

```json
{ "model_id": "<bundle_id>", "begin_month": 7, "begin_day": 21 }
```

`201` → `{ "session_id", "model_id", "status", "timestep_minutes", … }`

### Step (release one held timestep)

`POST /v1/sessions/{session_id}/step`

Optional body: same shape as **documented** actuators (`actuators` array), applied for this step only.

`200` → simulation timestamp fields plus:

```json
{
  "outputs": [
    {
      "equipment_id": "rtu-1",
      "role_id": "rtu-1.mat",
      "value": 24.1,
      "unit": "°C",
      "source": "energyplus_live"
    }
  ]
}
```

`source` is one of: `energyplus_live`, `energyplus_report`, `synthetic`.

### Actuators (two bodies — do not conflate)

This server accepts **both** shapes. They are not interchangeable JSON; clients must use the method and envelope their stack expects.

| | **Documented (this repo, examples, unit tests)** | **Plugin (nf-hvac-functional-test sim-device)** |
|---|---|---|
| Method | `PUT` | `POST` |
| Path | `/v1/sessions/{session_id}/actuators` | same path |
| Body key | `actuators` | `values` |
| Item fields | `role_id`, `value`, optional `equipment_id` | `role_id`, `value`, optional `equipment_id`, optional `unit` |
| Response | `{ "session_id", "pending": [<role_id>, …] }` | `{ "accepted": N, "rejected": [] }` |

**PUT (documented)**

```json
{
  "actuators": [
    { "role_id": "rtu-1.oa_damper_command", "equipment_id": "rtu-1", "value": 0.0 }
  ]
}
```

**POST (plugin)**

```json
{
  "values": [
    { "role_id": "rtu-1.oa_damper_command", "equipment_id": "rtu-1", "value": 0.0 }
  ]
}
```

Queued values apply at the next `step` (or on the same request if actuators are included in the step body).

`role_id` in both envelopes refers to **this server’s bundle `role_map.json` ids** (e.g. `rtu-1.oa_damper_command`), not necessarily the Open-FDD command name strings the plugin uses internally when talking to its own reference server. The bridge (`nf_bridge/cosim_adapter.py`) translates station/Open-FDD names to the live API shape.

### Outputs (last completed step)

`GET /v1/sessions/{session_id}/outputs` — same `outputs` array as the latest step response.

### Stop

`DELETE /v1/sessions/{session_id}`

## Role / naming differences (not unified)

These stacks intentionally use different identifiers. This server does **not** remap plugin Open-FDD names into bundle `role_id`s at the HTTP layer.

| Topic | nf-hvac-functional-test plugin (sim-device) | This server (`role_map.json`) | NF bridge YAML (`nfft-sim` BACnet) |
|---|---|---|---|
| RTU outdoor air temp (sensor) | Output role `outdoor_air_intake_temperature` | `role_id` `rtu-1.oat`, `openfdd_role` `outside_air_temperature` | `nfft-sim.rtu-1.outside-air-temp` (kebab path; see `nf_bridge/config/acme_office.yaml`) |
| RTU discharge air temp (sensor) | `discharge_air_temperature` | `rtu-1.dat` | `nfft-sim.rtu-1.supply-air-temp` |
| OA damper command (actuator) | `outdoor_air_intake_damper_position_command` (Open-FDD snake_case in plugin bundle) | `rtu-1.oa_damper_command` | `nfft-sim.rtu-1.oa-damper-position-cmd` |
| VAV zone equipment id | `vav-f1-north-01`, … (layout id) | same `equipment_id` in outputs | same equipment id in YAML |
| VAV min-flow actuator | `discharge_air_volume_flow_rate_setpoint` / schedule mapping in plugin | `vav-f1-north-01.min_flow_fraction` | per-terminal YAML entries |

## Model bundle (server-side)

Each `model_id` resolves `models/cosim_bundles/<model_id>/`:

- `bundle.json` — layout/design paths, EPW policy, timestep
- `role_map.json` — `equipment_id`, `role_id`, EnergyPlus variable/actuator bindings (object-name map)
- `energyplus_object_map.json` — IDF prep hooks (e.g. VAV terminal ↔ schedule names)

Runtime code loads the bundle only; it does not embed building-specific EnergyPlus names.