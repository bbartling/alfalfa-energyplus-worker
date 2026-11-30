# EnergyPlus live co-simulation HTTP contract

Canonical copy also lives in `nf_bridge/docs/cosim-http-contract.md`. Implementations MUST use these paths only (no parallel `/v1/cosim/…` API).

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

Optional body: same shape as actuators (applied for this step).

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

### Actuators

`PUT /v1/sessions/{session_id}/actuators`

```json
{
  "actuators": [
    { "role_id": "rtu-1.oa_damper_command", "equipment_id": "rtu-1", "value": 0.0 }
  ]
}
```

Queued until the next `step`.

### Outputs (last completed step)

`GET /v1/sessions/{session_id}/outputs` — same `outputs` array as the latest step response.

### Stop

`DELETE /v1/sessions/{session_id}`

## Model bundle (server-side)

Each `model_id` resolves `models/cosim_bundles/<model_id>/`:

- `bundle.json` — layout/design paths, EPW policy, timestep
- `role_map.json` — `equipment_id`, `role_id`, EnergyPlus variable/actuator bindings (object-name map)
- `energyplus_object_map.json` — IDF prep hooks (e.g. VAV terminal ↔ schedule names)

Runtime code loads the bundle only; it does not embed building-specific EnergyPlus names.