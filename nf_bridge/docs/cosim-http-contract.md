# Co-simulation HTTP contract (bridge client)

Mirror of the live server contract in [`docs/cosim-http-contract.md`](../../docs/cosim-http-contract.md). Update both files together.

The bridge talks to EnergyPlus through `nf_bridge.cosim_client` and `nf_bridge/cosim_adapter.py`. Adapters exist because **documented** vs **legacy** shapes differ; the live FastAPI server (PR #18) implements:

- **`PUT`** `/v1/sessions/{session_id}/actuators` with `{ "actuators": […] }` — documented in-repo examples and tests
- **`POST`** `/v1/sessions/{session_id}/actuators` with `{ "values": […] }` — proven **nf-hvac-functional-test** sim-device client

`DocumentedAdapter.actuators_body()` emits the **plugin** `values` envelope (POST). Clients that target PUT/`actuators` should call the server directly or extend the adapter.

All bodies are JSON. Units are SI unless noted in the bridge YAML.

## `POST /v1/sessions`

See canonical doc. Bridge may pass `timestep_minutes` when the server supports it.

## Actuators

**Plugin shape (default for functional-test sim-device)**

`POST /v1/sessions/{session_id}/actuators`

```json
{
  "values": [
    {"role_id": "rtu-1.oa_damper_command", "value": 0.0, "equipment_id": "rtu-1"}
  ]
}
```

Response: `{ "accepted": 1, "rejected": [] }`

**Documented shape (in-repo cosim client)**

`PUT /v1/sessions/{session_id}/actuators` with `{ "actuators": […] }` — response `{ "session_id", "pending": […] }`.

`role_id` values must match the target server’s `role_map.json`, not necessarily Open-FDD strings in isolation. The bridge YAML maps NF BACnet points ↔ Open-FDD ↔ cosim `role_id`.

## `POST /v1/sessions/{session_id}/step`

Advance the simulation clock. Optional actuator body on the live server uses the **PUT/actuators** `actuators` array when included on step.

## `GET /v1/sessions/{session_id}/outputs`

Read sensor outputs from the last completed step (live server). The plugin reference server may use query `roles=` and a `values` response key — see role naming table in the canonical doc.

## `DELETE /v1/sessions/{session_id}`

End the session.