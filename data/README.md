# Data folder

* `raw/`      original, unmodified dataset files (never edited by the pipeline)
* `cleaned/`  `cleaned_data.csv`, written by the pipeline after filtering and cleaning

## Dataset (not bundled: download it yourself)

Rodrigues, T. A., Patrikar, J., Choudhry, A., et al., "In-flight positional and energy use data set
of a DJI Matrice 100 quadcopter for small package delivery," *Scientific Data* 8, 155 (2021).
Repository DOI: **10.1184/R1/12683453** (Carnegie Mellon University KiltHub / figshare).
Licensing: article CC BY 4.0, metadata CC0 1.0. Confirm the licence of the data files on the
repository page before redistributing them; if redistribution is not permitted, keep them out of
Git and follow the steps below.

### Acquisition
1. Open https://doi.org/10.1184/R1/12683453 and download `flights.zip` and `parameters.csv`.
2. Put them here **without unzipping**:
   ```
   data/raw/flights.zip
   data/raw/parameters.csv
   ```
   (Alternatively place the per-flight CSV files in `data/raw/flights/`.)
3. Start the app and press **Run analysis**.

### Columns the pipeline requires (names are lower-cased automatically)
`flight, time, battery_voltage, battery_current, speed, payload, altitude, velocity_x, velocity_y`
Optional: `velocity_z, wind_speed`. If `speed`, `payload` or `altitude` are not inside the per-flight
CSVs they are merged from `parameters.csv` using the `flight` column. If your files use different
column names, edit the rename step in `analysis/pipeline.py` (`_norm_cols`) and tell your instructor.
