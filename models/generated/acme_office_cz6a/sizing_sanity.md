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

