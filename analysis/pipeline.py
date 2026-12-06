"""Research data pipeline for AUT-02: UAV Battery Drain Dynamics.

Dataset: Rodrigues et al. (2021), DJI Matrice 100 in-flight positional and
energy-use data set (DOI 10.1184/R1/12683453).  Measured battery voltage and
current for 209 flights.

Stages (Final Project guideline VI.B):
    1 load  2 standardize  3 filter  4 clean  5 analyze  6 visualize
    7 present (Flask views, see app.py)  8 export

This module contains NO Flask or authentication code.
"""
from __future__ import annotations

import json
import re
import time
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # headless backend, safe inside a web server
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import animation  # noqa: E402

# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class PipelineError(Exception):
    """Base class: message is safe to show to the user."""


class DataFileError(PipelineError):
    pass


class MissingColumnsError(PipelineError):
    pass


class EmptySubsetError(PipelineError):
    pass


class InsufficientDataError(PipelineError):
    pass


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------

REQUIRED_COLUMNS = [
    "flight", "time", "battery_voltage", "battery_current",
    "speed", "payload", "altitude", "velocity_x", "velocity_y",
]
PARAM_COLUMNS = ["speed", "payload", "altitude"]
OPTIONAL_NUMERIC = ["velocity_z", "wind_speed"]

# Loose physical plausibility limits used only to FLAG/REMOVE impossible
# sensor values (the aircraft uses a ~6-cell LiPo pack, nominal ~22.8 V).
VOLTAGE_RANGE_V = (0.0, 60.0)
CURRENT_RANGE_A = (-50.0, 200.0)
MAX_SAMPLE_GAP_S = 1.0     # synchronized rate is ~5 Hz; larger gaps are not integrated
MIN_SAMPLES_PER_FLIGHT = 10


@dataclass(frozen=True)
class Config:
    base_dir: Path
    altitude_m: float = 75.0                    # unique filter, condition 1
    payload_groups_g: tuple = (0.0, 500.0)      # unique filter, condition 2 + comparison groups
    cruise_fraction: float = 0.9                # unique filter, condition 3
    min_flights_per_group: int = 3
    ddof: int = 1                               # sample statistics

    @property
    def raw_dir(self) -> Path:
        return Path(self.base_dir) / "data" / "raw"

    @property
    def cleaned_path(self) -> Path:
        return Path(self.base_dir) / "data" / "cleaned" / "cleaned_data.csv"

    @property
    def static_dir(self) -> Path:
        return Path(self.base_dir) / "outputs" / "static"

    @property
    def anim_dir(self) -> Path:
        return Path(self.base_dir) / "outputs" / "animations"

    @property
    def tables_dir(self) -> Path:
        return Path(self.base_dir) / "outputs" / "tables"


_trapezoid = getattr(np, "trapezoid", None) or np.trapz  # numpy 1.x / 2.x


def _norm_cols(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [re.sub(r"\s+", "_", str(c).strip().lower()) for c in df.columns]
    return df


# --------------------------------------------------------------------------
# Stage 1: Load
# --------------------------------------------------------------------------


def _iter_flight_files(raw_dir: Path):
    """Yield (name, bytes) for every per-flight CSV (zip archive or folder)."""
    zip_path = raw_dir / "flights.zip"
    folder = raw_dir / "flights"
    found = False
    if zip_path.is_file():
        try:
            with zipfile.ZipFile(zip_path) as zf:
                for name in sorted(zf.namelist()):
                    base = name.rsplit("/", 1)[-1].lower()
                    if (name.lower().endswith(".csv") and not name.startswith("__MACOSX")
                            and not base.startswith(".") and base != "parameters.csv"):
                        found = True
                        yield name, zf.read(name)
        except zipfile.BadZipFile as exc:
            raise DataFileError(f"{zip_path.name} is not a valid zip archive.") from exc
    if folder.is_dir():
        for p in sorted(folder.rglob("*.csv")):
            if p.name.lower() != "parameters.csv":
                found = True
                yield p.name, p.read_bytes()
    if not found:
        raise DataFileError(
            "No flight CSV files found. Download flights.zip (and parameters.csv) from "
            "DOI 10.1184/R1/12683453 and place them in data/raw/ (see README.md).")


def load_raw(cfg: Config) -> tuple[pd.DataFrame, dict]:
    """Stage 1. Read every flight CSV, verify required columns exist."""
    frames, skipped = [], []
    for name, raw in _iter_flight_files(cfg.raw_dir):
        try:
            df = pd.read_csv(BytesIO(raw), low_memory=False)
        except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as exc:
            skipped.append({"file": name, "reason": type(exc).__name__})
            continue
        if df.empty:
            skipped.append({"file": name, "reason": "empty file"})
            continue
        df = _norm_cols(df)
        if "flight" not in df.columns:
            digits = re.findall(r"\d+", name.rsplit("/", 1)[-1])
            df["flight"] = int(digits[0]) if digits else np.nan
        df["source_file"] = name.rsplit("/", 1)[-1]
        frames.append(df)
    if not frames:
        raise DataFileError("All flight files were empty or unreadable.")
    data = pd.concat(frames, ignore_index=True)

    params_note = "not used"
    params_path = cfg.raw_dir / "parameters.csv"
    if params_path.is_file():
        try:
            params = _norm_cols(pd.read_csv(params_path))
        except (pd.errors.EmptyDataError, pd.errors.ParserError) as exc:
            raise DataFileError("parameters.csv could not be parsed.") from exc
        data["flight"] = pd.to_numeric(data["flight"], errors="coerce")
        params["flight"] = pd.to_numeric(params.get("flight"), errors="coerce")
        need = [c for c in PARAM_COLUMNS if c not in data.columns and c in params.columns]
        if need:
            data = data.merge(params[["flight"] + need].drop_duplicates("flight"),
                              on="flight", how="left")
            params_note = "merged columns: " + ", ".join(need)
        else:
            params_note = "present but not needed"

    missing = [c for c in REQUIRED_COLUMNS if c not in data.columns]
    if missing:
        raise MissingColumnsError(
            "Required columns missing from the dataset: " + ", ".join(missing)
            + ". Columns found: " + ", ".join(sorted(data.columns)))
    report = {"files_read": len(frames), "files_skipped": skipped,
              "rows_loaded": int(len(data)), "parameters_csv": params_note}
    return data, report


# --------------------------------------------------------------------------
# Stage 2: Standardize
# --------------------------------------------------------------------------


def standardize(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Stage 2. Numeric conversion, elapsed time, derived ground speed and power.

    Units follow the data descriptor (Table 1): time s, voltage V, current A,
    payload g, altitude m, speed and velocity m/s.  No unit conversion is
    required; conversion failures (non-numeric text) are counted per column.
    """
    out = df.copy()
    failures = {}
    for col in REQUIRED_COLUMNS + [c for c in OPTIONAL_NUMERIC if c in out.columns]:
        before = int(out[col].isna().sum())
        out[col] = pd.to_numeric(out[col], errors="coerce")
        failures[col] = int(out[col].isna().sum()) - before
    out["flight"] = out["flight"].round().astype("Int64")
    # elapsed time restarts at 0 for each flight
    out["elapsed_s"] = out["time"] - out.groupby("flight")["time"].transform("min")
    out["ground_speed_ms"] = np.hypot(out["velocity_x"], out["velocity_y"])
    out["power_w"] = out["battery_voltage"] * out["battery_current"]  # derived estimate
    return out, {"conversion_failures": failures,
                 "units": {"time": "s", "battery_voltage": "V", "battery_current": "A",
                           "power_w": "W (derived = V x I)", "payload": "g",
                           "altitude": "m", "speed": "m/s", "ground_speed_ms": "m/s"}}


# --------------------------------------------------------------------------
# Stage 3: Filter (unique filter)
# --------------------------------------------------------------------------


def apply_filter(df: pd.DataFrame, cfg: Config) -> tuple[pd.DataFrame, list[dict]]:
    """Stage 3. Apply the approved unique filter and log every condition.

    F1  programmed altitude == cfg.altitude_m
    F2  payload in cfg.payload_groups_g (these are also the two comparison groups)
    F3  cruise phase: horizontal ground speed >= cruise_fraction x programmed speed
        (rows with missing velocity fail this test and are excluded here).
    """
    log = []

    def record(label, cond, frame):
        log.append({"condition": label, "rows_after": int(len(frame)),
                    "flights_after": int(frame["flight"].nunique())})

    log.append({"condition": "Start (standardized data)", "rows_after": int(len(df)),
                "flights_after": int(df["flight"].nunique())})
    s = df[np.isclose(df["altitude"], cfg.altitude_m)]
    record(f"F1 altitude = {cfg.altitude_m:g} m", None, s)
    s = s[s["payload"].isin(cfg.payload_groups_g)]
    record("F2 payload in {" + ", ".join(f"{g:g}" for g in cfg.payload_groups_g) + "} g", None, s)
    s = s[(s["speed"] > 0) & (s["ground_speed_ms"] >= cfg.cruise_fraction * s["speed"])]
    record(f"F3 cruise phase (ground speed >= {cfg.cruise_fraction:g} x programmed speed)", None, s)
    if s.empty:
        raise EmptySubsetError(
            "The filter retained 0 rows. Check altitude/payload values in the dataset "
            "or relax the filter in analysis/pipeline.py (Config).")
    return s.copy(), log


# --------------------------------------------------------------------------
# Stage 4: Clean
# --------------------------------------------------------------------------


def clean(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Stage 4. Justified cleaning rules; the original files are never modified.

    * Missing voltage/current/time rows are dropped, not imputed: interpolating a
      battery measurement would create values that were never measured.
    * Exact duplicate records (identical in every column) are dropped.
    * Physically impossible values (outside loose sensor limits) are removed.
    * Statistical outliers are only FLAGGED (see analysis) and are NOT removed.
    """
    rep = {"rows_in": int(len(df))}
    key = ["battery_voltage", "battery_current", "elapsed_s"]
    rep["missing_by_column"] = {c: int(df[c].isna().sum()) for c in key}
    out = df.dropna(subset=key)
    rep["rows_dropped_missing"] = rep["rows_in"] - len(out)

    n = len(out)
    out = out.drop_duplicates()
    rep["duplicates_removed"] = n - len(out)
    # repeated timestamps with *different* values are not true duplicates: report only
    rep["repeated_timestamps_kept"] = int(out.duplicated(["flight", "elapsed_s"]).sum())

    n = len(out)
    v_ok = out["battery_voltage"].between(*VOLTAGE_RANGE_V, inclusive="neither")
    i_ok = out["battery_current"].between(*CURRENT_RANGE_A)
    out = out[v_ok & i_ok]
    rep["invalid_values_removed"] = n - len(out)
    rep["rows_out"] = int(len(out))
    rep["rows_excluded_total"] = rep["rows_in"] - rep["rows_out"]
    if out.empty:
        raise EmptySubsetError("No valid rows remain after cleaning.")
    return out.sort_values(["flight", "elapsed_s"]).reset_index(drop=True), rep


# --------------------------------------------------------------------------
# Stage 5: Analyze
# --------------------------------------------------------------------------


def flight_summary(df: pd.DataFrame) -> pd.DataFrame:
    """One row per flight from cleaned cruise-phase samples.

    energy_wh        trapezoidal integral of P = V*I over cruise samples (derived)
    energy_per_km_wh energy / horizontal distance covered during the same samples
    v_slope_v_min    least-squares slope of voltage vs elapsed time (voltage sag rate)
    Segments with a time gap > MAX_SAMPLE_GAP_S are not integrated.
    """
    rows = []
    for fid, g in df.groupby("flight"):
        g = g.sort_values("elapsed_s")
        if len(g) < MIN_SAMPLES_PER_FLIGHT:
            continue
        t = g["elapsed_s"].to_numpy(float)
        p = g["power_w"].to_numpy(float)
        s = g["ground_speed_ms"].to_numpy(float)
        dt = np.diff(t)
        ok = (dt > 0) & (dt <= MAX_SAMPLE_GAP_S)
        if not ok.any():
            continue
        dt_ok = np.where(ok, dt, 0.0)
        energy_j = float(np.sum(0.5 * (p[1:] + p[:-1]) * dt_ok))
        dist_m = float(np.sum(0.5 * (s[1:] + s[:-1]) * dt_ok))
        slope = np.nan
        if np.ptp(t) > 0:
            slope = float(np.polyfit(t, g["battery_voltage"].to_numpy(float), 1)[0] * 60.0)
        rows.append({
            "flight": int(fid), "payload_g": float(g["payload"].iloc[0]),
            "speed_ms": float(g["speed"].iloc[0]), "altitude_m": float(g["altitude"].iloc[0]),
            "n_samples": int(len(g)), "cruise_time_s": float(dt_ok.sum()),
            "mean_voltage_v": float(g["battery_voltage"].mean()),
            "mean_current_a": float(g["battery_current"].mean()),
            "mean_power_w": float(np.mean(p)),
            "energy_wh": energy_j / 3600.0,
            "distance_m": dist_m,
            "energy_per_km_wh": (energy_j / 3600.0) / (dist_m / 1000.0) if dist_m > 0 else np.nan,
            "v_slope_v_min": slope,
        })
    if not rows:
        raise InsufficientDataError(
            f"No flight has at least {MIN_SAMPLES_PER_FLIGHT} valid cruise samples.")
    return pd.DataFrame(rows)


def describe(x, ddof: int = 1) -> dict:
    """Descriptive statistics with NumPy.  ddof=1 -> sample variance / std.

    skewness is the moment coefficient g1 = m3 / m2**1.5 (population moments,
    scipy.stats.skew with bias=True).  IQR uses linear-interpolation quartiles.
    """
    a = np.asarray(x, dtype=float)
    a = a[np.isfinite(a)]
    if a.size <= ddof:
        raise InsufficientDataError(f"Need more than {ddof} observation(s); got {a.size}.")
    q1, med, q3 = np.percentile(a, [25, 50, 75])
    iqr = q3 - q1
    m2 = np.mean((a - a.mean()) ** 2)
    skew = float(np.mean((a - a.mean()) ** 3) / m2 ** 1.5) if m2 > 0 else None
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    return {
        "n": int(a.size), "mean": float(a.mean()), "median": float(med),
        "std": float(a.std(ddof=ddof)), "variance": float(a.var(ddof=ddof)),
        "min": float(a.min()), "max": float(a.max()), "range": float(np.ptp(a)),
        "q1": float(q1), "q3": float(q3), "iqr": float(iqr), "skewness": skew,
        "outlier_low_fence": float(lo), "outlier_high_fence": float(hi),
        "outliers_low": int((a < lo).sum()), "outliers_high": int((a > hi).sum()),
        "outliers_total": int(((a < lo) | (a > hi)).sum()),
    }


def correlate(x, y, label: str) -> dict:
    """Pearson (linear) and Spearman (rank, monotonic) coefficients; None if undefined."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    res = {"pair": label, "n": int(x.size), "pearson_r": None, "spearman_rho": None,
           "note": ""}
    if x.size < 3:
        res["note"] = "Fewer than 3 paired observations."
        return res
    if np.std(x) == 0 or np.std(y) == 0:
        res["note"] = "One variable is constant: correlation undefined."
        return res
    res["pearson_r"] = float(np.corrcoef(x, y)[0, 1])
    rx, ry = pd.Series(x).rank().to_numpy(), pd.Series(y).rank().to_numpy()
    res["spearman_rho"] = float(np.corrcoef(rx, ry)[0, 1])
    return res


def _strength(r) -> str:
    if r is None:
        return "undefined"
    a = abs(r)
    return ("very weak" if a < 0.2 else "weak" if a < 0.4 else "moderate" if a < 0.6
            else "strong" if a < 0.8 else "very strong")


def analyze(df: pd.DataFrame, cfg: Config) -> tuple[dict, pd.DataFrame]:
    """Stage 5. All numbers come from the cleaned, filtered data."""
    fs = flight_summary(df)
    d = cfg.ddof
    res: dict = {"ddof": d, "statistics_basis": "sample (ddof=1)" if d == 1 else f"ddof={d}"}
    res["descriptive"] = {
        "Battery voltage (V), samples": describe(df["battery_voltage"], d),
        "Battery current (A), samples": describe(df["battery_current"], d),
        "Electrical power P=V*I (W), samples": describe(df["power_w"], d),
        "Flight-mean power (W), flights": describe(fs["mean_power_w"], d),
        "Energy per km (Wh/km), flights": describe(fs["energy_per_km_wh"].dropna(), d),
    }
    res["correlation"] = [
        correlate(fs["speed_ms"], fs["mean_power_w"], "Programmed speed vs flight-mean power (flights)"),
        correlate(fs["payload_g"], fs["mean_power_w"], "Payload vs flight-mean power (flights)"),
        correlate(df["battery_current"], df["battery_voltage"], "Current vs voltage (samples)"),
    ]

    groups = {}
    for g in cfg.payload_groups_g:
        sub = df[df["payload"] == g]
        fsub = fs[fs["payload_g"] == g]
        if len(fsub) < cfg.min_flights_per_group:
            raise InsufficientDataError(
                f"Payload group {g:g} g has {len(fsub)} flight(s); at least "
                f"{cfg.min_flights_per_group} are required for a comparison.")
        groups[f"{g:g} g"] = {
            "payload_g": g, "n_flights": int(len(fsub)), "n_samples": int(len(sub)),
            "power_w": describe(sub["power_w"], d),
            "flight_mean_power_w": describe(fsub["mean_power_w"], d),
            "energy_per_km_wh": describe(fsub["energy_per_km_wh"].dropna(), d),
            "mean_voltage_v": float(sub["battery_voltage"].mean()),
            "v_slope_v_min_mean": float(np.nanmean(fsub["v_slope_v_min"])),
        }
    res["groups"] = groups

    lo_g, hi_g = sorted(cfg.payload_groups_g)[0], sorted(cfg.payload_groups_g)[-1]
    a = fs[fs["payload_g"] == lo_g]["mean_power_w"].to_numpy(float)
    b = fs[fs["payload_g"] == hi_g]["mean_power_w"].to_numpy(float)
    va, vb = a.var(ddof=1), b.var(ddof=1)
    se = np.sqrt(va / a.size + vb / b.size)
    diff = float(b.mean() - a.mean())
    welch_t = float(diff / se) if se > 0 else None
    dof = None
    if se > 0:
        dof = float((va / a.size + vb / b.size) ** 2 /
                    ((va / a.size) ** 2 / (a.size - 1) + (vb / b.size) ** 2 / (b.size - 1)))
    pooled = np.sqrt(((a.size - 1) * va + (b.size - 1) * vb) / (a.size + b.size - 2))
    res["comparison"] = {
        "low_group": f"{lo_g:g} g", "high_group": f"{hi_g:g} g",
        "mean_diff_w": diff, "percent_diff": float(diff / a.mean() * 100) if a.mean() else None,
        "welch_t": welch_t, "welch_df": dof,
        "cohens_d": float(diff / pooled) if pooled > 0 else None,
        "note": "Flight-mean power compared across all programmed speeds in the subset; "
                "association within this sample, not a controlled causal estimate.",
    }

    # findings text is generated from the computed numbers (never hard-coded)
    p0 = groups[f"{lo_g:g} g"]["flight_mean_power_w"]["mean"]
    p1 = groups[f"{hi_g:g} g"]["flight_mean_power_w"]["mean"]
    cs = res["correlation"][0]
    pw = res["descriptive"]["Electrical power P=V*I (W), samples"]
    epk = {k: v["energy_per_km_wh"]["mean"] for k, v in groups.items()}
    best = fs.groupby("speed_ms")["energy_per_km_wh"].mean()
    f = {}
    f["distribution"] = (
        f"Cruise power has mean {pw['mean']:.0f} W and median {pw['median']:.0f} W "
        f"(skewness {pw['skewness']:.2f}); IQR is {pw['iqr']:.0f} W and "
        f"{pw['outliers_total']} of {pw['n']} samples ({pw['outliers_total']/pw['n']*100:.1f}%) "
        f"lie outside the 1.5xIQR fences. Outliers are flagged, not removed; they may reflect "
        f"manoeuvres or gusts rather than sensor faults.") if pw["skewness"] is not None else "Power is constant."
    f["groups"] = (
        f"The {hi_g:g} g payload flights drew {p1:.0f} W on average versus {p0:.0f} W for "
        f"{lo_g:g} g ({diff:+.0f} W, {res['comparison']['percent_diff']:+.1f}%). "
        f"Group sizes: {groups[f'{lo_g:g} g']['n_flights']} and {groups[f'{hi_g:g} g']['n_flights']} flights.")
    f["correlation"] = (
        f"Programmed speed and flight-mean power show a {_strength(cs['pearson_r'])} "
        f"{'positive' if (cs['pearson_r'] or 0) > 0 else 'negative'} linear association "
        f"(Pearson r = {cs['pearson_r']:.2f}, Spearman rho = {cs['spearman_rho']:.2f}, n = {cs['n']} flights). "
        f"This is an association between programmed settings and measured power, not proof of causation."
    ) if cs["pearson_r"] is not None else "Speed-power correlation is undefined for this subset."
    f["energy_per_km"] = (
        f"Mean energy per kilometre is lowest at {best.idxmin():g} m/s ({best.min():.1f} Wh/km) and "
        f"highest at {best.idxmax():g} m/s ({best.max():.1f} Wh/km) in this subset. Group means: "
        + ", ".join(f"{k}: {v:.1f} Wh/km" for k, v in epk.items()) + ". Energy values are derived estimates (integral of V x I).")
    res["findings"] = f
    return res, fs


# --------------------------------------------------------------------------
# Stage 6: Visualize
# --------------------------------------------------------------------------

COLORS = ["#2a9d8f", "#e76f51", "#264653", "#e9c46a"]


def _gcolor(groups):
    return {g: COLORS[i % len(COLORS)] for i, g in enumerate(groups)}


def static_graphs(df, fs, cfg) -> list[dict]:
    """Stage 6a. Four static PNGs (3 required + 1 additional)."""
    cfg.static_dir.mkdir(parents=True, exist_ok=True)
    groups = sorted(cfg.payload_groups_g)
    col = {g: c for g, c in zip(groups, COLORS)}
    out = []
    sub = f"altitude {cfg.altitude_m:g} m, cruise phase"

    # 1 histogram
    fig, ax = plt.subplots(figsize=(7.5, 4.6))
    lo, hi = np.percentile(df["power_w"], [0.5, 99.5])
    bins = np.linspace(lo, hi, 50)
    for g in groups:
        x = df.loc[df["payload"] == g, "power_w"]
        ax.hist(x, bins=bins, density=True, alpha=0.6, color=col[g],
                label=f"{g:g} g payload (n = {len(x)} samples)")
    ax.set_xlabel("Electrical power P = V x I (W)")
    ax.set_ylabel("Probability density (1/W)")
    ax.set_title(f"Distribution of battery power draw by payload\n({sub})")
    ax.legend(); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(cfg.static_dir / "fig1_power_histogram.png", dpi=150); plt.close(fig)
    out.append({"file": "fig1_power_histogram.png", "title": "Power distribution by payload",
                "question": "How is battery power draw distributed during cruise, and does payload shift it?",
                "finding_key": "distribution"})

    # 2 boxplot
    fig, ax = plt.subplots(figsize=(6.5, 4.6))
    data = [fs.loc[fs["payload_g"] == g, "mean_power_w"] for g in groups]
    bp = ax.boxplot(data, tick_labels=[f"{g:g} g\n(n = {len(d)} flights)" for g, d in zip(groups, data)],
                    patch_artist=True, widths=0.5)
    for patch, g in zip(bp["boxes"], groups):
        patch.set_facecolor(col[g]); patch.set_alpha(0.55)
    rng = np.random.default_rng(0)
    for i, d in enumerate(data, start=1):
        ax.scatter(rng.normal(i, 0.05, len(d)), d, s=10, color="k", alpha=0.45, zorder=3)
    ax.set_ylabel("Flight-mean cruise power (W)")
    ax.set_xlabel("Payload mass")
    ax.set_title(f"Flight-mean power by payload group\n({sub})")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout(); fig.savefig(cfg.static_dir / "fig2_power_boxplot.png", dpi=150); plt.close(fig)
    out.append({"file": "fig2_power_boxplot.png", "title": "Flight-mean power by payload",
                "question": "Do the payload groups differ in average power per flight?",
                "finding_key": "groups"})

    # 3 scatter
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    for g in groups:
        s = fs[fs["payload_g"] == g]
        ax.scatter(s["speed_ms"], s["mean_power_w"], s=28, color=col[g], alpha=0.75,
                   label=f"{g:g} g (n = {len(s)})")
        if s["speed_ms"].nunique() > 1:
            k = np.polyfit(s["speed_ms"], s["mean_power_w"], 1)
            xs = np.linspace(s["speed_ms"].min(), s["speed_ms"].max(), 20)
            ax.plot(xs, np.polyval(k, xs), color=col[g], lw=1.5)
    ax.set_xlabel("Programmed cruise speed (m/s)")
    ax.set_ylabel("Flight-mean cruise power (W)")
    ax.set_title(f"Cruise speed vs battery power with linear fits\n({sub})")
    ax.legend(); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(cfg.static_dir / "fig3_speed_power_scatter.png", dpi=150); plt.close(fig)
    out.append({"file": "fig3_speed_power_scatter.png", "title": "Speed vs power",
                "question": "How is programmed cruise speed associated with mean power draw?",
                "finding_key": "correlation"})

    # 4 additional: energy per km vs speed
    fig, ax = plt.subplots(figsize=(7.2, 4.6))
    for g in groups:
        s = fs[fs["payload_g"] == g].groupby("speed_ms")["energy_per_km_wh"].agg(["mean", "std"])
        ax.errorbar(s.index, s["mean"], yerr=s["std"].fillna(0), marker="o", capsize=3,
                    color=col[g], label=f"{g:g} g payload")
    ax.set_xlabel("Programmed cruise speed (m/s)")
    ax.set_ylabel("Energy per distance (Wh/km)")
    ax.set_title(f"Energy per kilometre vs cruise speed (mean +/- 1 SD)\n({sub})")
    ax.legend(); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(cfg.static_dir / "fig4_energy_per_km.png", dpi=150); plt.close(fig)
    out.append({"file": "fig4_energy_per_km.png", "title": "Energy per km vs speed (additional)",
                "question": "At which cruise speed is the energy cost per distance lowest?",
                "finding_key": "energy_per_km"})
    return out


def animation_voltage_current(df, fs, cfg) -> dict:
    """Stage 6b. Animation 1: voltage and current revealed over elapsed flight time
    for one representative flight per payload group (same programmed speed)."""
    cfg.anim_dir.mkdir(parents=True, exist_ok=True)
    groups = sorted(cfg.payload_groups_g)
    speeds = sorted(set.intersection(*[set(fs.loc[fs["payload_g"] == g, "speed_ms"]) for g in groups]))
    if not speeds:
        raise InsufficientDataError("No programmed speed is flown by every payload group.")
    target = speeds[len(speeds) // 2]
    chosen = {}
    for g in groups:
        c = fs[(fs["payload_g"] == g) & (fs["speed_ms"] == target)].sort_values("n_samples")
        chosen[g] = int(c.iloc[len(c) // 2]["flight"])
    col = {g: c for g, c in zip(groups, COLORS)}
    series = {g: df[df["flight"] == chosen[g]].sort_values("elapsed_s") for g in groups}
    tmax = max(s["elapsed_s"].max() for s in series.values())
    allv = pd.concat([s["battery_voltage"] for s in series.values()])
    alli = pd.concat([s["battery_current"] for s in series.values()])
    n_frames = 120

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(7.2, 5.6), sharex=True)
    pad = lambda s: 0.05 * (s.max() - s.min() + 1e-9)
    a1.set_xlim(0, tmax); a1.set_ylim(allv.min() - pad(allv), allv.max() + pad(allv))
    a2.set_ylim(alli.min() - pad(alli), alli.max() + pad(alli))
    a1.set_ylabel("Battery voltage (V)"); a2.set_ylabel("Battery current (A)")
    a2.set_xlabel("Elapsed flight time (s)")
    fig.suptitle(f"Battery voltage and current during cruise at {target:g} m/s\n"
                 f"(frame variable: elapsed flight time; scales fixed across frames)", fontsize=10)
    lines = {}
    for g in groups:
        l1, = a1.plot([], [], color=col[g], lw=1.4, label=f"{g:g} g (flight {chosen[g]})")
        l2, = a2.plot([], [], color=col[g], lw=1.4)
        lines[g] = (l1, l2)
    a1.legend(loc="upper right", fontsize=8)
    for a in (a1, a2):
        a.grid(alpha=0.3)
    stamp = a2.text(0.02, 0.9, "", transform=a2.transAxes, fontsize=9)
    times = np.linspace(0, tmax, n_frames)

    def update(k):
        tk = times[k]
        for g in groups:
            s = series[g]; s = s[s["elapsed_s"] <= tk]
            lines[g][0].set_data(s["elapsed_s"], s["battery_voltage"])
            lines[g][1].set_data(s["elapsed_s"], s["battery_current"])
        stamp.set_text(f"t = {tk:5.1f} s")
        return [x for pair in lines.values() for x in pair] + [stamp]

    anim = animation.FuncAnimation(fig, update, frames=n_frames, interval=50, blit=False)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    info = {"title": "Voltage and current reveal over flight time",
            "explanation": (f"One representative flight per payload group at {target:g} m/s "
                            f"(flights {', '.join(str(v) for v in chosen.values())}). Each frame "
                            f"adds the samples up to that elapsed time (s); voltage (V) and "
                            f"current (A) axes are fixed so the groups stay comparable.")}
    mp4 = cfg.anim_dir / "anim1_voltage_current.mp4"
    if animation.writers.is_available("ffmpeg"):
        try:
            anim.save(mp4, writer=animation.FFMpegWriter(
                fps=20, codec="libx264", extra_args=["-pix_fmt", "yuv420p", "-preset", "veryfast"]))
            info.update(file=mp4.name, kind="mp4")
        except Exception as exc:  # ffmpeg runtime failure -> HTML fallback
            info["warning"] = f"MP4 export failed ({type(exc).__name__}); HTML fallback used."
    else:
        info["warning"] = "ffmpeg not found on PATH; HTML animation fallback used."
    if "file" not in info:
        html = cfg.anim_dir / "anim1_voltage_current.html"
        _write_jshtml(anim, html, fps=20)
        info.update(file=html.name, kind="html")
    plt.close(fig)
    return info


def _write_jshtml(anim, path: Path, fps: int):
    frag = anim.to_jshtml(fps=fps, default_mode="loop")
    path.write_text("<!doctype html><html><head><meta charset='utf-8'>"
                    "<style>body{font-family:sans-serif;margin:8px;text-align:center}</style>"
                    "</head><body>" + frag + "</body></html>", encoding="utf-8")


def animation_speed_groups(df, fs, cfg) -> dict:
    """Stage 6c. Animation 2: power distribution per programmed-speed group
    (frame variable = programmed cruise speed, m/s) with Play/Pause controls (HTML)."""
    cfg.anim_dir.mkdir(parents=True, exist_ok=True)
    groups = sorted(cfg.payload_groups_g)
    col = {g: c for g, c in zip(groups, COLORS)}
    speeds = sorted(df["speed"].unique())
    lo, hi = np.percentile(df["power_w"], [0.5, 99.5])
    bins = np.linspace(lo, hi, 40)
    ymax = 0.0
    for sp in speeds:
        for g in groups:
            x = df.loc[(df["speed"] == sp) & (df["payload"] == g), "power_w"]
            if len(x):
                ymax = max(ymax, np.histogram(x, bins=bins, density=True)[0].max())
    fig, ax = plt.subplots(figsize=(7.2, 4.6))

    def update(k):
        ax.clear()
        sp = speeds[k]
        for g in groups:
            x = df.loc[(df["speed"] == sp) & (df["payload"] == g), "power_w"]
            if len(x):
                ax.hist(x, bins=bins, density=True, alpha=0.6, color=col[g],
                        label=f"{g:g} g (n = {len(x)}, mean {x.mean():.0f} W)")
        ax.set_xlim(lo, hi); ax.set_ylim(0, ymax * 1.1)
        ax.set_xlabel("Electrical power P = V x I (W)")
        ax.set_ylabel("Probability density (1/W)")
        ax.set_title(f"Power distribution at programmed cruise speed {sp:g} m/s\n"
                     f"(frame {k + 1}/{len(speeds)}; axes fixed across frames)", fontsize=10)
        ax.legend(loc="upper right", fontsize=8); ax.grid(alpha=0.3)

    anim = animation.FuncAnimation(fig, update, frames=len(speeds), interval=1200)
    html = cfg.anim_dir / "anim2_power_by_speed.html"
    _write_jshtml(anim, html, fps=1)
    plt.close(fig)
    return {"title": "Power distribution across programmed speeds", "file": html.name, "kind": "html",
            "explanation": ("Each frame is one programmed cruise speed (m/s) and shows the cruise-phase "
                            "power distribution (W) of both payload groups. Histogram bins and axes are "
                            "identical in every frame, so the shift of the distributions with speed is real.")}


# --------------------------------------------------------------------------
# Stage 8: Export + orchestration
# --------------------------------------------------------------------------


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    return o


def run_pipeline(cfg: Config) -> dict:
    """Run all stages and export results.  Raises PipelineError subclasses with
    user-readable messages; never substitutes zeros for failed calculations."""
    t0 = time.perf_counter()
    timing = {}

    def stamp(name, t_start):
        timing[name] = round(time.perf_counter() - t_start, 3)

    t = time.perf_counter(); raw, load_rep = load_raw(cfg); stamp("1_load", t)
    t = time.perf_counter(); std, std_rep = standardize(raw); stamp("2_standardize", t)
    t = time.perf_counter(); filt, filt_log = apply_filter(std, cfg); stamp("3_filter", t)
    t = time.perf_counter(); cln, clean_rep = clean(filt); stamp("4_clean", t)
    t = time.perf_counter(); res, fs = analyze(cln, cfg); stamp("5_analyze", t)
    t = time.perf_counter()
    figs = static_graphs(cln, fs, cfg)
    anims = [animation_voltage_current(cln, fs, cfg), animation_speed_groups(cln, fs, cfg)]
    stamp("6_visualize", t)

    t = time.perf_counter()
    cfg.tables_dir.mkdir(parents=True, exist_ok=True)
    cfg.cleaned_path.parent.mkdir(parents=True, exist_ok=True)
    keep = ["flight", "payload", "speed", "altitude", "elapsed_s", "battery_voltage",
            "battery_current", "power_w", "ground_speed_ms"]
    cln[keep].to_csv(cfg.cleaned_path, index=False)
    fs.to_csv(cfg.tables_dir / "flight_summary.csv", index=False)
    pd.DataFrame(res["descriptive"]).T.to_csv(cfg.tables_dir / "descriptive_statistics.csv")
    pd.DataFrame(res["correlation"]).to_csv(cfg.tables_dir / "correlations.csv", index=False)
    summary = [{"stage": "3 Filter", "item": r["condition"], "rows_after": r["rows_after"],
                "flights_after": r["flights_after"]} for r in filt_log]
    for k in ("rows_in", "rows_dropped_missing", "duplicates_removed", "invalid_values_removed",
              "rows_out"):
        summary.append({"stage": "4 Clean", "item": k, "rows_after": clean_rep[k], "flights_after": ""})
    pd.DataFrame(summary).to_csv(cfg.tables_dir / "cleaning_summary.csv", index=False)
    stamp("8_export", t)
    timing["total"] = round(time.perf_counter() - t0, 3)

    results = {
        "generated_utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
        "dataset": {"name": "DJI Matrice 100 in-flight positional and energy use data set",
                    "doi": "10.1184/R1/12683453", "citation": "Rodrigues et al., Sci. Data 8, 155 (2021)"},
        "filter": {"altitude_m": cfg.altitude_m, "payload_groups_g": list(cfg.payload_groups_g),
                   "cruise_fraction": cfg.cruise_fraction, "log": filt_log},
        "load": load_rep, "standardize": std_rep, "cleaning": clean_rep,
        "final_rows": int(len(cln)), "final_flights": int(fs.shape[0]),
        "analysis": res, "figures": figs, "animations": anims, "timing_s": timing,
        "preview": _jsonable(cln[keep].head(15).round(4).to_dict(orient="records")),
        "source_signature": {"raw_rows": load_rep["rows_loaded"], "filter": [cfg.altitude_m, list(cfg.payload_groups_g), cfg.cruise_fraction]},
    }
    results = _jsonable(results)
    (cfg.tables_dir / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def load_cached_results(cfg: Config) -> dict | None:
    p = cfg.tables_dir / "results.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
