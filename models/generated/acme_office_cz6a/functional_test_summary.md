# ACME building, 2-story office — functional test proof-of-concept

Single rooftop packaged VAV RTU: **DX cooling**, **gas heat**, **ERV**, **DCV**, **differential enthalpy economizer**, **VFD supply fan**, **duct static / SAT reset**, **36 hot-water VAV terminals** on a **gas boiler / HW pump** plant (2 floors, CZ **6A**).

## Autosized fan / pump curves (SI)

- Supply fan `rtu-1 PackagedVAV Supply Fan` design ΔP **600.0 Pa**, flow **1.0 m³/s**, power **5000.0 W**
- Fan part-load coefficients: `{'c1': 0.0015302446, 'c2': 0.0052080574, 'c3': 1.1086242, 'c4': -0.11635563, 'c5': 0.0}`
- HW pump `HW Loop HW Supply Pump` head **300000.0 Pa**, flow **0.01 m³/s**

## Scenario forcing (EnergyPlus mechanisms)

### `recirc` — 100% recirculation (OA damper forced closed)
- EMS actuator **Outdoor Air Controller** / **Air Mass Flow Rate** held at **0 kg/s** each timestep (100% recirculation).
- Wall-clock run (this VM): **17.54 s**
- CSV: `scenario_recirc_1h.csv` (hour 14, 1-min timestep)

### `max_cool` — Maximum cooling / VAV airflow demand
- EMS **Fan** / **Fan Air Mass Flow Rate** set to **50 kg/s** (high demand setpoint; autosize caps actual flow).
- Wall-clock run (this VM): **31.22 s**
- CSV: `scenario_max_cool_1h.csv` (hour 14, 1-min timestep)

## Plots

_matplotlib not available; plots skipped._
