# Co-simulation HTTP contract (bridge client)

The bridge talks to the EnergyPlus co-sim API through `nf_bridge.cosim_client.DocumentedCosimClient`.
If the live service uses different paths or field names, set `NF_BRIDGE_COSIM_ADAPTER=legacy` and document
the mapping in `nf_bridge/cosim_adapter.py`, or extend that adapter.

All bodies are JSON. Units are SI unless noted.

## `POST /v1/sessions`

Start or resume a simulation session.

**Request**

```json
{
  "model_id": "acme_office_cz6a",
  "timestep_minutes": 1
}
```

**Response**

```json
{
  "session_id": "uuid",
  "simulation_time": "2024-01-01T00:00:00Z"
}
```

## `POST /v1/sessions/{session_id}/actuators`

Write commanded actuator values (Open-FDD role ids).

**Request**

```json
{
  "values": [
    {"role_id": "discharge-air-temp-sp", "value": 12.8, "unit": "C"},
    {"role_id": "supply-airflow-sp", "value": 0.42, "unit": "m3/s"}
  ]
}
```

**Response**

```json
{"accepted": 2}
```

## `POST /v1/sessions/{session_id}/step`

Advance the simulation clock.

**Request**

```json
{"minutes": 1}
```

**Response**

```json
{
  "simulation_time": "2024-01-01T00:01:00Z",
  "completed": true
}
```

## `GET /v1/sessions/{session_id}/outputs?roles=...`

Read sensor outputs for one or more comma-separated Open-FDD role ids.

**Response**

```json
{
  "values": [
    {"role_id": "zone-air-temp-sensor", "value": 22.1, "unit": "C"},
    {"role_id": "supply-air-temp-sensor", "value": 16.2, "unit": "C"}
  ]
}
```

## `DELETE /v1/sessions/{session_id}`

End the session (optional; bridge calls this on shutdown).

**Response:** `204 No Content`