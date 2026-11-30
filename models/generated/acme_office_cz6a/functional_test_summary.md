# ACME building, 2-story office — functional test proof-of-concept

Single rooftop packaged VAV RTU: **DX cooling**, **gas heat**, **ERV**, **DCV**, **differential enthalpy economizer**, **VFD supply fan**, **duct static / SAT reset**, **36 hot-water VAV terminals** on a **gas boiler / HW pump** plant (2 floors, CZ **6A**).

## Autosized fan / pump curves (SI)

- Supply fan `rtu-1 PackagedVAV Supply Fan` design ΔP **600.0 Pa**, flow **7.19348 m³/s**, power **7707.30365 W**
- Fan part-load coefficients: `{'c1': 0.0015302446, 'c2': 0.0052080574, 'c3': 1.1086242, 'c4': -0.11635563, 'c5': 0.0}`
- HW pump `HW Loop HW Supply Pump` head **179352.0 Pa**, flow **0.000893225 m³/s**

## max_cool — VAV max vs achieved (hour 14)

- Fan avg mass flow → **6.998 m³/s** vs design **7.19348 m³/s** (97% of design)
- Fan **Fan Pressure Rise** avg: **600.0 Pa**

| VAV | Design max (m³/s) | Achieved avg (m³/s) | Fraction of max | Avg damper |
|-----|------------------:|--------------------:|----------------:|-----------:|
| vav-f1-north-01 | 0.1527 | 0.1486 | 97% | — |
| vav-f1-north-02 | 0.1527 | 0.1485 | 97% | — |
| vav-f1-north-03 | 0.1527 | 0.1486 | 97% | — |
| vav-f1-north-04 | 0.1528 | 0.1487 | 97% | — |
| vav-f1-south-01 | 0.1527 | 0.1485 | 97% | — |
| vav-f1-south-02 | 0.1527 | 0.1485 | 97% | — |
| vav-f1-south-03 | 0.1527 | 0.1485 | 97% | — |
| vav-f1-south-04 | 0.1527 | 0.1485 | 97% | — |
| vav-f1-east-01 | 0.1505 | 0.1464 | 97% | — |
| vav-f1-east-02 | 0.1505 | 0.1464 | 97% | — |
| vav-f1-east-03 | 0.1505 | 0.1464 | 97% | — |
| vav-f1-west-01 | 0.1491 | 0.1450 | 97% | — |
| vav-f1-west-02 | 0.1474 | 0.1434 | 97% | — |
| vav-f1-west-03 | 0.1450 | 0.1411 | 97% | — |
| vav-f1-core-01 | 0.3732 | 0.3631 | 97% | — |
| vav-f1-core-02 | 0.3738 | 0.3636 | 97% | — |
| vav-f1-core-03 | 0.3734 | 0.3633 | 97% | — |
| vav-f1-core-04 | 0.3739 | 0.3637 | 97% | — |
| vav-f2-north-01 | 0.1513 | 0.1472 | 97% | — |
| vav-f2-north-02 | 0.1513 | 0.1472 | 97% | — |
| vav-f2-north-03 | 0.1513 | 0.1472 | 97% | — |
| vav-f2-north-04 | 0.1513 | 0.1472 | 97% | — |
| vav-f2-south-01 | 0.1513 | 0.1472 | 97% | — |
| vav-f2-south-02 | 0.1513 | 0.1472 | 97% | — |
| vav-f2-south-03 | 0.1513 | 0.1472 | 97% | — |
| vav-f2-south-04 | 0.1513 | 0.1472 | 97% | — |
| vav-f2-east-01 | 0.1490 | 0.1450 | 97% | — |
| vav-f2-east-02 | 0.1490 | 0.1450 | 97% | — |
| vav-f2-east-03 | 0.1490 | 0.1450 | 97% | — |
| vav-f2-west-01 | 0.1489 | 0.1449 | 97% | — |
| vav-f2-west-02 | 0.1486 | 0.1445 | 97% | — |
| vav-f2-west-03 | 0.1479 | 0.1439 | 97% | — |
| vav-f2-core-01 | 0.3703 | 0.3602 | 97% | — |
| vav-f2-core-02 | 0.3703 | 0.3602 | 97% | — |
| vav-f2-core-03 | 0.3703 | 0.3602 | 97% | — |
| vav-f2-core-04 | 0.3703 | 0.3602 | 97% | — |

## Sizing sanity

# ACME sizing sanity check

- Conditioned floor area (EIO zone sum × multipliers): **3175 m²**
- Building Area (SQL tabular, if present): **3175 m²**
- Internal gains preset: **10.8 W/m²** LPD, **10.8 W/m²** EPD, **18.6 m²/person** (62.1 OA via design inputs)
- VAV terminals on air loop: **36/36**
- Cooling sizing design day(s): **MADISON DANE CO REGIONAL ARPT ANN CLG .4% CONDNS DB=>MWB**
- Fenestration: **374 m²** total window area (EIO), WWR **0.32**, U **2.3 W/m²K**, SHGC **0.4**

| Metric | Sized | Expected (low–high) | In range? |
|--------|------:|----------------------:|:---------:|
| Cooling capacity (kW) | 100.99 | 69.86–111.13 | yes |
| Supply airflow (m³/s) | 7.19 | 6.03–9.05 | yes |
| Boiler capacity (kW, HW reheat plant) | 40.43 | 149.24–250.85 | **no** |

- Benchmarks follow DOE medium-office rule-of-thumb on conditioned floor area (ASHRAE 90.1–ish LPD/EPD/occupancy assumed in preset).
- Gas RTU heating is autosized separately; boiler size reflects **hot-water reheat** plant only.
- Boiler benchmark row is indicative — compare RTU heating + HW reheat for whole-building heat plant.

## Scenario forcing (EnergyPlus mechanisms)

### `recirc` — 100% recirculation (OA damper forced closed)
- EMS actuator **Outdoor Air Controller** / **Air Mass Flow Rate** held at **0 kg/s** each timestep (100% recirculation).
- Wall-clock run (this VM): **16.92 s**
- CSV: `scenario_recirc_1h.csv` (hour 14, 1-min timestep)

### `max_cool` — Maximum cooling / VAV airflow demand
- **Hard-sized** annual expanded IDF (`eio_hard_size`); **VAV min = 1.0 × max**; **no sizing** simulation.
- Terminal demand should approach **autosized maximum**; fan **VFD** tracks aggregate zone flow.
- Wall-clock run (this VM): **10.04 s**
- CSV: `scenario_max_cool_1h.csv` (hour 14, 1-min timestep)

## Plots

_matplotlib not available; plots skipped._
