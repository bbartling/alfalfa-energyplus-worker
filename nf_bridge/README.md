# NF ↔ EnergyPlus co-sim bridge

Sibling Docker service for **ACME** functional-test workflows: HVAC test hooks keep using ordinary `nfft-sim.<equip>.<point>` BACnet locals on a Normal Framework station while **EnergyPlus** supplies physics through a separate co-simulation HTTP API.

Run this on a **VM or desktop** with enough resources for co-simulation. It is not sized for a 1 GB embedded host.

## What it does

1. Loads `nf_bridge/config/*.yaml` — Open-FDD **5.0.22** role ids, equipment ids (`rtu-1`, `hw-plant-1`, VAV terminals), and NF point names (SI units).
2. Each cycle (when enabled): **read** actuator present values from NF → **write** co-sim actuators → **step** 1 minute → **read** co-sim outputs → **PATCH** sensor present values on NF local BACnet only.

Safety defaults:

- Loop **off** (`NF_BRIDGE_ENABLE_LOOP=0`).
- PATCH **off** until `NF_BRIDGE_CONFIRM_PATCH=1`.
- `NF_BRIDGE_DRY_RUN=1` logs actions without HTTP writes.

The bridge **never** `POST`s to `/api/v1/bacnet/local`, never deletes points, and never writes remote BACnet devices.

## Co-sim HTTP contract

Documented in [docs/cosim-http-contract.md](docs/cosim-http-contract.md). If the live co-sim API differs, set `NF_BRIDGE_COSIM_ADAPTER=legacy` or extend `cosim_adapter.py`.

## Opt-in on a local NF station

1. Start the NF stack and note its Docker network name (e.g. `nf_default`).
2. Ensure functional-test points already exist as **local BACnet** objects named like `nfft-sim.rtu-1.supply-air-temp` (created by your plugin or commissioning — not by this bridge).
3. Bring up co-simulation (separate service / parallel PR) on the same network.
4. Merge overlay:

```bash
export NF_EXTERNAL_NETWORK=nf_default
export NF_BRIDGE_NF_URL=http://nf-station:8080
export NF_BRIDGE_COSIM_URL=http://energyplus-cosim:8090
export NF_BRIDGE_NF_TOKEN=…   # if the station requires auth; never commit tokens
export NF_BRIDGE_CONFIRM_PATCH=1
export NF_BRIDGE_ENABLE_LOOP=1
docker compose -f compose.yaml -f compose.nf-sibling.yaml --profile nf-bridge up --build -d
```

Without `NF_BRIDGE_CONFIRM_PATCH`, the bridge reads and steps but **does not** PATCH sensor values.

## Map-file mode (tests / BACnet sim)

Set `NF_BRIDGE_MAP_PATH` to a JSON file (`present` + optional `by_bacnet`) to avoid a live station. Used by unit tests.

## Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt PyYAML==6.0.2
pytest tests/test_nf_bridge.py -q
```