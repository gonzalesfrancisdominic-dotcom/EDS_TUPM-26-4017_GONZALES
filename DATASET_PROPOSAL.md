# Dataset verification request (Guideline IV.C)

| Item | Entry |
|---|---|
| Student | Gonzales |
| Topic ID | **AUT-02** (last digit 7 -> Pillar 7 Autonomous Systems and Robotics; surname G -> Concept 02) |
| Proposed title | UAV Battery Drain Dynamics: Electrical Power, Energy and Voltage Sag of a Quadcopter in Cruise Flight |
| Dataset | In-flight positional and energy use data set of a DJI Matrice 100 quadcopter for small package delivery |
| URL / DOI | https://doi.org/10.1184/R1/12683453 (article: https://doi.org/10.1038/s41597-021-00930-x) |
| Provider | Rodrigues et al., Carnegie Mellon University (KiltHub / figshare); *Scientific Data* 8, 155 (2021) |
| License | Article CC BY 4.0; metadata CC0 1.0; confirm data-file licence on the repository page |
| Data type | Measured (not synthetic): 209 flights (195 structured + 14 hover/idle), ~10.75 h, ~5 Hz synchronized |
| Required columns and units | flight (int), time (s), battery_voltage (V), battery_current (A), speed (m/s, programmed), payload (g), altitude (m, programmed), velocity_x/y (m/s) |
| Research question | How do battery electrical power, energy per distance and voltage sag differ between payload groups and cruise speeds during cruise flight at one altitude? |
| Unique filter (Python) | F1 altitude = 75 m; F2 payload in {0 g, 500 g}; F3 cruise phase = horizontal ground speed >= 0.9 x programmed speed. *Proposed values: ask the instructor to confirm they are not already assigned to another AUT-02 student; alternatives: altitude 25/50/100 m, or payload pair 0/250 g.* |
| Comparison groups | Payload 0 g versus payload 500 g (all programmed speeds 4-12 m/s, >= 3 repeats per condition) |
| Static graphs | 1) power histogram by payload; 2) flight-mean power boxplot by payload; 3) speed-vs-power scatter with linear fits (+ extra: energy per km vs speed) |
| Animations | 1) Matplotlib MP4: voltage and current revealed over elapsed flight time, 0 g vs 500 g flight; 2) Matplotlib HTML (Play/Pause): power distribution per programmed cruise speed |
| Interpretation limits | Power P = V x I and energy are derived estimates of battery output, not mechanical power; associations are not causation; a statistical outlier is not a fault |

Dataset column names above come from the data descriptor's variable table; they must be confirmed against the downloaded files (I could not download the files at the time of writing).
