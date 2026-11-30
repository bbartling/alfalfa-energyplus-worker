# EnergyPlus live co-simulation HTTP contract

Contract id: **`cosim-http/1.0`** (see `GET /v1/health` → `contract_version`).

Canonical server: `sim-device/eplus/cosim_server.py` (`app.cosim_main:app`). A mirror for NF bridge clients lives in `nf_bridge/docs/cosim-http-contract.md` (PR #17); keep both in sync when the contract changes.

Implementations MUST use these paths only (no parallel `/v1/cosim/…` API).

## Health

`GET /health`, `GET /healthz`, or **`GET /v1/health`** — service OK, `engine: energyplus`, `contract_version`, listed `bundles`, and `capabilities` (null release, correlation fields, declared unsupported/synthetic outputs).

`GET /v1/capabilities` — capability discovery only. `capabilities.model_download: true` advertises NF-compatible model download (alias of the artifact routes below). The `capabilities.model_artifacts` map lists the same read-only download paths for experts and automation (no secrets in files).

## Model artifacts (read-only)

Discover and download bundle maps and the **exact prepared IDF/EPW** a live session runs (post layout build, version transition, ExpandObjects, and co-sim patches).

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/v1/models` | List co-sim bundles with `sha256` and download links for static bundle files. |
| `GET` | `/v1/models/{model_id}` | Bundle metadata, run period, weather kind, and `files` (`bundle.json`, `role_map.json`, `energyplus_object_map.json`, `idf_prep.json` when present). |
| `GET` | `/v1/models/{model_id}/files/{filename}` | Download a whitelisted bundle file (`filename` one of the names above). |
| `GET` | `/v1/models/{model_id}/idf` | Bundle **base/source IDF** when shipped (`bundle.json` → `idf`, or `prepared.idf` in the bundle dir). A bundle without one serves the **newest live session's** prepared IDF; 404 when no session of that model is live. |
| `GET` | `/v1/models/{model_id}/idf?session_id=` | Optional: that session’s **prepared** IDF (`cosim_expanded.idf`); `session_id` must match `model_id`. |
| `GET` | `/v1/sessions/{session_id}/model` | JSON manifest (NF plugin): `model_id`, `bundle`, `energyplus_version`, `idf_version`, `idf_sha256`, `idf_bytes`, `idf_url` (same bytes as `idf_url`), plus nested `idf` / `epw` / `effective_role_map` / `bundle_files`. |
| `GET` | `/v1/sessions/{session_id}/model/idf` | Prepared IDF body (`application/x-idf`). |
| `GET` | `/v1/sessions/{session_id}/model/epw` | Weather file used for the session. |
| `GET` | `/v1/sessions/{session_id}/model/role_map` | Effective role map after expanded-IDF binding patches (JSON + `X-Cosim-Sha256`). |

Binary/JSON download responses include headers `X-Cosim-Sha256`, `X-Cosim-Filename`, and `X-EnergyPlus-Version` when known. IDF responses also include **`X-IDF-SHA256`** (same digest as `X-Cosim-Sha256`); session manifest `idf_sha256` must match the SHA-256 of the bytes returned at `idf_url`.

## Sessions

### Create

`POST /v1/sessions`

```json
{ "model_id": "<bundle_id>", "begin_month": 7, "begin_day": 21 }
```

`201` → `{ "session_id", "model_id", "status", "timestep_minutes", "engine", "capabilities", "warmup_typical_steps", … }`

Session `capabilities` include:

- `run_period_calendar_start` — simulation clock at weather run-period start (typically `MM-DDT00:00` on the bundle day).
- `operational_start_simulation_time` — documented functional-test start (e.g. `07-21T12:00` noon on the run-period day, after fast-forward).
- `writable_roles` — bundle `role_id`s with live EnergyPlus actuators (includes per-VAV `min_flow_fraction`, RTU coil availability, OA damper, supply fan, optional `supply_air_temp_setpoint`, etc.).
- `vav_airflow_output_unit` / `vav_airflow_source_variable` — volumetric airflow outputs use **`System Node Standard Density Volume Flow Rate`** (m³/s), not raw mass flow.

Session create may exceed 120s wall clock: one-time IDF build, official `IDFVersionUpdater` transitions (when needed), ExpandObjects sizing, then live startup. Clients should treat `warmup_typical_steps` (~15840 zone steps to `operational_start_simulation_time`) as documented fast-forward cost, not a hidden timeout failure.

### Step (release one held timestep)

`POST /v1/sessions/{session_id}/step`

Optional body:

```json
{
  "request_command_id": "client-step-token",
  "actuators": [
    { "role_id": "rtu-1.oa_damper_command", "value": 0.0 }
  ]
}
```

`request_command_id` is echoed on the response when supplied; the server generates a UUID only when omitted. **One step request advances exactly one zone timestep** (the held clock releases once).

Actuator queues: `PUT`/`POST` … `/actuators` **merge** into the pending batch per `role_id` (later writes override the same role). Step body actuators merge with any pending queue for that step only.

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

`source` is one of: `energyplus_live`, `energyplus_report`, `synthetic`, `missing`.

`quality` is one of: `valid`, `missing`, `invalid`, `unsupported`. Null/unresolved variables MUST NOT use `source: energyplus_live`.

Step responses include command correlation: `command_id` (observation command), `request_command_id` (client step token), `commands_applied`, `applied_at_step_index`, `completed_at_step_index`, `actuator_resets_acknowledged`, and `simulation_time` (`MM-DDTHH:MM`).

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

**Null release:** `value: null` calls EnergyPlus `reset_actuator` for that `role_id` (do not write defaults).

**Unknown `role_id`:** HTTP **422** with `rejected` entries (`unknown_role_id`); commands are not silently accepted.

**Partial unknown batch:** entire write is rejected with 422 (no silent drop of unknown ids).

**Unresolved actuator:** a writable role whose EnergyPlus actuator handle did not resolve in this session is listed in `GET /v1/sessions/{id}/io` → `unresolved_actuators`. Writes to it are rejected with 422 (`unresolved_actuator`) once handles are initialized, and it is never reported in a step's `commands_applied`.

**Supply air temperature setpoint (`<ahu>.supply_air_temp_setpoint`):** bound to the EMS `System Node Setpoint` / `Temperature Setpoint` actuator on the node the air loop's warmest-zone SAT manager controls (resolved from the expanded IDF). A value overrides that manager's setpoint for the step; `null` hands control back to the manager. EnergyPlus has no EMS actuator on the manager itself.

`role_id` in both envelopes refers to **this server’s bundle `role_map.json` ids** (e.g. `rtu-1.oa_damper_command`), not necessarily the Open-FDD command name strings the plugin uses internally when talking to its own reference server. The bridge (`nf_bridge/cosim_adapter.py`) translates station/Open-FDD names to the live API shape.

### Outputs (last completed step)

`GET /v1/sessions/{session_id}/outputs` — same `outputs` array as the latest step response, plus non-null `simulation_time` (`MM-DDTHH:MM`) from the last completed step when available.

### Stop

`DELETE /v1/sessions/{session_id}` → **204** (releases owned actuators, then stops). Legacy JSON body available at `DELETE .../legacy-json` for older clients.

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