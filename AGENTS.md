# alfalfa-energyplus-worker — agent notes

- Default integration branch for EnergyPlus co-sim work: `energyplus-prototype` (not `develop`).
- Live stepping server: `sim-device/eplus/cosim_server.py` (`uvicorn app.cosim_main:app`).
- Qualified stack: EnergyPlus **26.1.0-6f2e40d102** (see `Dockerfile.cosim`, CI `cosim-live` job).
- HTTP contract: `docs/cosim-http-contract.md` (`cosim-http/1.0`).
- Keep `nf_bridge` disabled for co-sim corrective work; no BACnet station writes.
- Regenerate bundle maps: `python tools/export_cosim_role_map.py <model_id>` (ACME); `python tools/export_plant_cosim_maps.py <model_id> <idf>` (example plant).
- Unit tests: `pytest -m 'not cosim_live and not energyplus'`.
- Live integration: `pytest -m cosim_live` with `ENERGYPLUS_ROOT` set.
- Co-sim defect fixes (2025-11): coil availability IDF prep must wire **TwoSpeed** DX coils (not only `SingleSpeed`); `PUT` actuators merge; one `step` = one zone timestep; `GET …/outputs` returns `simulation_time`; VAV airflow reads standard-density volumetric flow (m³/s).
- Model artifacts / NF `model_download`: `GET /v1/models`, session `…/model` (manifest includes `idf_url`, `idf_sha256`, …), `…/model/idf`, and `GET /v1/models/{id}/idf` (see `docs/cosim-http-contract.md`); logic in `app/cosim/model_artifacts.py`.