"""TEST-ONLY synthetic data generator.

!!! These numbers are INVENTED to exercise the code (schema, cleaning rules,
!!! plots).  They are NOT observations.  Never use anything generated here for
!!! the paper, the dashboard shown to the instructor, or any reported result.
!!! Real results require the real dataset (DOI 10.1184/R1/12683453).
"""
import numpy as np
from pathlib import Path


def write_fixture(raw_dir: Path, seed: int = 0) -> None:
    rng = np.random.default_rng(seed)
    flights = raw_dir / "flights"
    flights.mkdir(parents=True, exist_ok=True)
    fid = 0
    for alt in (25, 50, 75, 100):
        for speed in (4, 6, 8, 10, 12):
            for payload in (0, 250, 500):
                for _ in range(3):
                    fid += 1
                    n = int(300 + 40 * rng.random())
                    t = np.arange(n) * 0.2
                    cruise = (t > 5) & (t < t[-1] - 5)
                    vx = np.where(cruise, speed + rng.normal(0, 0.2, n), rng.normal(0.5, 0.3, n))
                    vy = rng.normal(0, 0.2, n)
                    cur = 18 + 0.9 * speed + 0.012 * payload + rng.normal(0, 1.2, n)
                    volt = 25.0 - 0.003 * t - 0.03 * cur + rng.normal(0, 0.05, n)
                    import pandas as pd
                    df = pd.DataFrame({"flight": fid, "speed": speed, "payload": payload,
                                       "altitude": alt, "time": 1.6e9 + t, "battery_voltage": volt,
                                       "battery_current": cur, "velocity_x": vx, "velocity_y": vy,
                                       "velocity_z": 0.0, "wind_speed": rng.random(n) * 3})
                    if fid % 17 == 0:               # messy rows for cleaning tests
                        df.loc[5, "battery_voltage"] = np.nan
                        df["battery_current"] = df["battery_current"].astype(object)
                        df.loc[9, "battery_current"] = "bad"
                        df = pd.concat([df, df.iloc[[40]]], ignore_index=True)
                        df.loc[12, "battery_voltage"] = -3.0
                    df.to_csv(flights / f"flight_{fid:03d}.csv", index=False)
