# ACME building, 2-story office — functional test proof-of-concept

Single rooftop packaged VAV RTU: **DX cooling**, **gas heat**, **ERV**, **DCV**, **differential enthalpy economizer**, **VFD supply fan**, **duct static / SAT reset**, **36 hot-water VAV terminals** on a **gas boiler / HW pump** plant (2 floors, CZ **6A**).

## Autosized fan / pump curves (SI)

- Supply fan `rtu-1 PackagedVAV Supply Fan` design ΔP **600.0 Pa**, flow **2.64388 m³/s**, power **2832.72851 W**
- Fan part-load coefficients: `{'c1': 0.0015302446, 'c2': 0.0052080574, 'c3': 1.1086242, 'c4': -0.11635563, 'c5': 0.0}`
- HW pump `HW Loop HW Supply Pump` head **179352.0 Pa**, flow **0.00172818 m³/s**

## Scenario forcing (EnergyPlus mechanisms)

### `recirc` — 100% recirculation (OA damper forced closed)
- EMS actuator **Outdoor Air Controller** / **Air Mass Flow Rate** held at **0 kg/s** each timestep (100% recirculation).
- Wall-clock run (this VM): **26.28 s**
- CSV: `scenario_recirc_1h.csv` (hour 14, 1-min timestep)

### `max_cool` — Maximum cooling / VAV airflow demand
- **VAV minimum flow fraction** set to **1.0** on all terminals (minimum = maximum cooling airflow setpoint).
- **Internal gains** bumped (~2× lighting/equipment, higher occupant density) on the summer test day so terminal demand is near **maximum cooling airflow**; the RTU **VFD** and duct static respond.
- No forced fan override—the RTU **VFD** tracks aggregate terminal demand.
- Wall-clock run (this VM): **19.05 s**
- CSV: `scenario_max_cool_1h.csv` (hour 14, 1-min timestep)

## Plots

_matplotlib not available; plots skipped._
