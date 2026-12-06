"""Pipeline tests. Run: python -m pytest tests  (or python tests/test_pipeline.py)"""
import tempfile
from pathlib import Path
import numpy as np
import pandas as pd

from analysis import pipeline as P
from tests.synthetic_fixture import write_fixture


def _cfg(tmp):
    return P.Config(base_dir=Path(tmp))


def test_describe_matches_numpy():
    x = [1, 2, 3, 4, 100]
    d = P.describe(x, ddof=1)
    assert d["n"] == 5 and abs(d["std"] - np.std(x, ddof=1)) < 1e-12
    assert d["outliers_high"] == 1


def test_describe_needs_data():
    try:
        P.describe([1.0], ddof=1)
    except P.InsufficientDataError:
        return
    raise AssertionError("expected InsufficientDataError")


def test_correlate_constant():
    assert P.correlate([1, 1, 1, 1], [1, 2, 3, 4], "x")["pearson_r"] is None


def test_missing_data_message():
    with tempfile.TemporaryDirectory() as tmp:
        try:
            P.run_pipeline(_cfg(tmp))
        except P.DataFileError as e:
            assert "flights.zip" in str(e)
            return
    raise AssertionError("expected DataFileError")


def test_missing_columns():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "data" / "raw" / "flights"; d.mkdir(parents=True)
        pd.DataFrame({"flight": [1], "time": [0.0]}).to_csv(d / "f1.csv", index=False)
        try:
            P.run_pipeline(_cfg(tmp))
        except P.MissingColumnsError as e:
            assert "battery_voltage" in str(e)
            return
    raise AssertionError("expected MissingColumnsError")


def test_clean_rules():
    df = pd.DataFrame({
        "flight": [1] * 6, "elapsed_s": [0, 1, 2, 2, 3, 4],
        "battery_voltage": [24.0, np.nan, 24.1, 24.1, -3.0, 24.2],
        "battery_current": [20.0, 20.0, 21.0, 21.0, 20.0, 400.0]})
    out, rep = P.clean(df)
    assert rep["rows_dropped_missing"] == 1      # NaN voltage dropped, not imputed
    assert rep["duplicates_removed"] == 1        # exact duplicate record
    assert rep["invalid_values_removed"] == 2    # negative voltage, 400 A
    assert rep["rows_in"] - rep["rows_excluded_total"] == len(out) == 2


def test_empty_subset():
    with tempfile.TemporaryDirectory() as tmp:
        write_fixture(Path(tmp) / "data" / "raw")
        cfg = P.Config(base_dir=Path(tmp), altitude_m=999.0)
        try:
            P.run_pipeline(cfg)
        except P.EmptySubsetError:
            return
    raise AssertionError("expected EmptySubsetError")


def test_full_run_and_traceable_counts():
    with tempfile.TemporaryDirectory() as tmp:
        write_fixture(Path(tmp) / "data" / "raw")
        res = P.run_pipeline(_cfg(tmp))
        c = res["cleaning"]
        assert c["rows_in"] - c["rows_excluded_total"] == res["final_rows"]
        assert len(list((Path(tmp) / "outputs" / "static").glob("*.png"))) >= 3
        assert len(res["animations"]) == 2
        assert (Path(tmp) / "outputs" / "tables" / "results.json").is_file()
        assert P.load_cached_results(_cfg(tmp))["final_rows"] == res["final_rows"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
