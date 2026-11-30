# EnergyPlus live co-simulation HTTP

Entry module: `cosim_server.py` (FastAPI + pyenergyplus).

## Model bundles

Each runnable model is described under `models/cosim_bundles/<model_id>/`:

- `bundle.json` — layout/design paths, weather, timestep, topology id
- `role_map.json` — points, actuators, and EnergyPlus bindings (generated via `tools/export_cosim_role_map.py`)

`acme_office_cz6a` is the first bundle instance (packaged VAV + HW reheat); server code does not hardcode ACME names.

## HTTP contract (primary)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` or `/healthz` | Service and EnergyPlus install check |
| POST | `/eplus/cosim/sessions` | Start session (`{"model_id": "<bundle>"}`) |
| GET | `/eplus/cosim/sessions/{id}` | Session metadata |
| GET | `/eplus/cosim/sessions/{id}/io` | Role / I/O catalog for the session |
| PUT | `/eplus/cosim/sessions/{id}/actuators` | Queue actuator writes before next step |
| POST | `/eplus/cosim/sessions/{id}/step` | Release one held zone timestep; returns outputs |
| DELETE | `/eplus/cosim/sessions/{id}` | Stop and remove session |

The same handlers are mirrored under `/v1/cosim/...` for older clients.

## Actuators (honest scope)

- **OA intake:** `Outdoor Air Controller` / `Air Mass Flow Rate` (kg/s)
- **Supply fan:** `Fan` / `Fan Air Mass Flow Rate` (kg/s)
- **VAV minimum flow:** `Schedule:Constant` / `Schedule Value` on per-terminal fraction schedules (0–1). This is **not** a volumetric maximum-flow setpoint.

Synthetic outputs (fan status, duct static, some plant booleans) are labeled `provenance: synthetic` in step responses.