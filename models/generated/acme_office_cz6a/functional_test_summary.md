# ACME building, 2-story office — functional test proof-of-concept

Single rooftop packaged VAV RTU: **DX cooling**, **gas heat**, **ERV**, **DCV**, **differential enthalpy economizer**, **VFD supply fan**, **duct static / SAT reset**, **36 hot-water VAV terminals** on a **gas boiler / HW pump** plant (2 floors, CZ **6A**).

## Autosized fan / pump curves (SI)

- Supply fan `rtu-1 PackagedVAV Supply Fan` design ΔP **600.0 Pa**, flow **2.69106 m³/s**, power **2883.27473 W**
- Fan part-load coefficients: `{'c1': 0.0015302446, 'c2': 0.0052080574, 'c3': 1.1086242, 'c4': -0.11635563, 'c5': 0.0}`
- HW pump `HW Loop HW Supply Pump` head **179352.0 Pa**, flow **0.00169568 m³/s**

## max_cool — VAV max vs achieved (hour 14)

- Fan avg mass flow → **556909.585 m³/s** vs design **2.69106 m³/s** (20694804% of design)
- Fan **Fan Pressure Rise** avg: **None Pa**

| VAV | Design max (m³/s) | Achieved avg (m³/s) | Fraction of max | Avg damper |
|-----|------------------:|--------------------:|----------------:|-----------:|
| vav-f1-north-01 | 0.0569 | 10725.1402 | 18838675% | — |
| vav-f1-north-02 | 0.0570 | 10701.9463 | 18784407% | — |
| vav-f1-north-03 | 0.0570 | 10752.4206 | 18864591% | — |
| vav-f1-north-04 | 0.0570 | 10725.0852 | 18807030% | — |
| vav-f1-south-01 | 0.0573 | 10811.2875 | 18876168% | — |
| vav-f1-south-02 | 0.0573 | 10808.7376 | 18865655% | — |
| vav-f1-south-03 | 0.0573 | 10804.0800 | 18855090% | — |
| vav-f1-south-04 | 0.0573 | 10803.1215 | 18853122% | — |
| vav-f1-east-01 | 0.0816 | 19739.1986 | 24191736% | — |
| vav-f1-east-02 | 0.0816 | 19733.5252 | 24183093% | — |
| vav-f1-east-03 | 0.0816 | 19702.3429 | 24138727% | — |
| vav-f1-west-01 | 0.0803 | 19717.3677 | 24548699% | — |
| vav-f1-west-02 | 0.0792 | 20574.8661 | 25964007% | — |
| vav-f1-west-03 | 0.0773 | 21258.9874 | 27495984% | — |
| vav-f1-core-01 | 0.1011 | 15280.9352 | 15120656% | — |
| vav-f1-core-02 | 0.1011 | 14608.1394 | 14454917% | — |
| vav-f1-core-03 | 0.1011 | 30919.8983 | 30595585% | — |
| vav-f1-core-04 | 0.1011 | 15596.6409 | 15433051% | — |
| vav-f2-north-01 | 0.0576 | 11153.0201 | 19355557% | — |
| vav-f2-north-02 | 0.0576 | 11145.2684 | 19336667% | — |
| vav-f2-north-03 | 0.0576 | 11141.4151 | 19327802% | — |
| vav-f2-north-04 | 0.0576 | 11141.3519 | 19327659% | — |
| vav-f2-south-01 | 0.0576 | 11141.3057 | 19327512% | — |
| vav-f2-south-02 | 0.0576 | 11141.3519 | 19327659% | — |
| vav-f2-south-03 | 0.0576 | 11141.3518 | 19327659% | — |
| vav-f2-south-04 | 0.0576 | 11141.3519 | 19327659% | — |
| vav-f2-east-01 | 0.0806 | 19592.9117 | 24300954% | — |
| vav-f2-east-02 | 0.0806 | 19592.1898 | 24299908% | — |
| vav-f2-east-03 | 0.0806 | 19592.1899 | 24299908% | — |
| vav-f2-west-01 | 0.0806 | 20479.3590 | 25422354% | — |
| vav-f2-west-02 | 0.0804 | 19539.5196 | 24315920% | — |
| vav-f2-west-03 | 0.0799 | 20102.1025 | 25172025% | — |
| vav-f2-core-01 | 0.1011 | 16400.2937 | 16228274% | — |
| vav-f2-core-02 | 0.1011 | 16400.2937 | 16228274% | — |
| vav-f2-core-03 | 0.1011 | 16400.2937 | 16228274% | — |
| vav-f2-core-04 | 0.1011 | 16400.2937 | 16228274% | — |

## Sizing sanity

# ACME sizing sanity check

- Conditioned floor area (EIO zone sum × multipliers): **3175 m²**
- Building Area (SQL tabular, if present): **3175 m²**
- Internal gains preset: **10.8 W/m²** LPD, **10.8 W/m²** EPD, **18.6 m²/person** (62.1 OA via design inputs)
- VAV terminals on air loop: **36/36**

| Metric | Sized | Expected (low–high) | In range? |
|--------|------:|----------------------:|:---------:|
| Cooling capacity (kW) | 36.76 | 69.86–111.13 | **no** |
| Supply airflow (m³/s) | 2.69 | 6.03–9.05 | **no** |
| Boiler capacity (kW, HW reheat plant) | 76.75 | 149.24–250.85 | **no** |

- Benchmarks follow DOE medium-office rule-of-thumb on conditioned floor area (ASHRAE 90.1–ish LPD/EPD/occupancy assumed in preset).
- Gas RTU heating is autosized separately; boiler size reflects **hot-water reheat** plant only.
- Boiler benchmark row is indicative — compare RTU heating + HW reheat for whole-building heat plant.

## Scenario forcing (EnergyPlus mechanisms)

### `recirc` — 100% recirculation (OA damper forced closed)
- EMS actuator **Outdoor Air Controller** / **Air Mass Flow Rate** held at **0 kg/s** each timestep (100% recirculation).
- Wall-clock run (this VM): **24.79 s**
- CSV: `scenario_recirc_1h.csv` (hour 14, 1-min timestep)

### `max_cool` — Maximum cooling / VAV airflow demand
- Prefers **annual expanded IDF** (EIO autosize fill-in, no re-autosize); falls back to **1-day -x** if expand inputs still hold Autosize.
- Terminal demand should approach **autosized maximum**; fan **VFD** tracks aggregate zone flow.
- Wall-clock run (this VM): **13.43 s**
- CSV: `scenario_max_cool_1h.csv` (hour 14, 1-min timestep)

## Plots

_matplotlib not available; plots skipped._
