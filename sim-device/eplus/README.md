# EnergyPlus live co-simulation HTTP

Entry module: `cosim_server.py` (FastAPI + pyenergyplus).

HTTP contract: [docs/cosim-http-contract.md](../../docs/cosim-http-contract.md) (aligned with `nf_bridge/docs/cosim-http-contract.md`).

## Routes

| Method | Path |
|--------|------|
| POST | `/v1/sessions` |
| GET | `/v1/sessions/{id}` |
| PUT or POST | `/v1/sessions/{id}/actuators` — PUT `{actuators:[…]}`, POST `{values:[…]}` (plugin) |
| POST | `/v1/sessions/{id}/step` |
| GET | `/v1/sessions/{id}/outputs` |
| GET | `/v1/sessions/{id}/io` |
| DELETE | `/v1/sessions/{id}` |

Step and outputs responses use `equipment_id`, `role_id`, `value`, `unit`, `source`.

## Model bundles

`models/cosim_bundles/<model_id>/`:

- `bundle.json` — layout/design, weather, timestep
- `energyplus_object_map.json` — building-specific EnergyPlus names (committed data)
- `role_map.json` — full I/O catalog (regenerate: `tools/export_cosim_role_map.py`)

Writable actuators in this repo: OA mass flow, supply fan mass flow, VAV min-flow fraction schedules (not volumetric max-flow SP).