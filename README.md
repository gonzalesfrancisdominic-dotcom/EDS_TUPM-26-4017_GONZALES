# EDS - UAV Battery Drain Dynamics (AUT-02)

Engineering Data Analytics Web Application, Computer Programming 1 Final Project (TUP Manila, AY 2026-2027).
**Topic ID AUT-02** (Pillar 7 Autonomous Systems and Robotics, Concept 02: UAV Battery Drain Dynamics).

## Dataset
Rodrigues et al. (2021), DJI Matrice 100 in-flight positional and energy use data set,
DOI **10.1184/R1/12683453** (article CC BY 4.0, metadata CC0). Variables used: battery voltage (V),
battery current (A), elapsed time (s), programmed speed (m/s), payload (g), altitude (m), velocity (m/s).
**Unique filter:** altitude = 75 m, payload in {0 g, 500 g}, cruise phase (ground speed >= 0.9 x programmed speed).
See `DATASET_PROPOSAL.md` and `data/README.md` (acquisition steps; the data are not committed).

## What was retained from Laboratory Activity 10 and what is new
| Retained | New |
|---|---|
| `app.py`, `models.py`, `forms.py` structure; Flask, Jinja2, Flask-WTF, Flask-SQLAlchemy (SQLite), Flask-Login; hashed passwords; `base.html` + navigation; protected-page pattern (`/students` -> `/dashboard`); CSS and `TUP.png` | Animated Sign Up / Sign In / Sign Out pages; password confirmation and duplicate-account messages; POST + CSRF logout; secret key from environment; `analysis/pipeline.py` (8-stage pipeline, NumPy statistics); dashboard, dataset view, methodology page; protected output routes; 4 static graphs, 2 data animations; tests |

## Setup
```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```
FFmpeg is needed for the MP4 animation (`ffmpeg -version` should work). Without it the pipeline
falls back to an HTML animation with controls and shows a notice.

### Secret key
```bash
export SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"   # PowerShell: $env:SECRET_KEY="..."
```
See `.env.example`. If it is unset a random temporary key is used (sessions reset on restart). Never commit the real key.

### Database initialization
Automatic: the first launch creates an **empty** `instance/app.db` (accounts only). Delete the file to reset accounts.

### Data
Follow `data/README.md` (put `flights.zip` and `parameters.csv` in `data/raw/`).

## Run
```bash
python app.py        # http://127.0.0.1:5000
```
1. **Sign Up** at `/register` (valid email, password >= 8 characters with a letter and a number, matching confirmation).
2. **Sign In** at `/login` -> opens the protected **Dashboard**.
3. Press **Run analysis** (or **Refresh results**) to regenerate everything from `data/raw/`.
4. Press **Sign Out** (POST, CSRF-protected) -> animated confirmation -> link back to Sign In.

## Analysis regeneration and outputs
`Run analysis` calls `analysis.pipeline.run_pipeline`, which writes:
`data/cleaned/cleaned_data.csv`, `outputs/tables/*.csv|json`, `outputs/static/*.png` (4 static graphs),
`outputs/animations/` (`anim1_voltage_current.mp4`, `anim2_power_by_speed.html`). These are served only to
signed-in users through `/outputs/<kind>/<file>`; `static/` holds only CSS and logos.
Command-line run: `python -c "from pathlib import Path; from analysis import pipeline as p; p.run_pipeline(p.Config(Path('.')))"`

## Visualization playback
Static graphs appear as images on the dashboard. Animation 1 plays in an HTML `<video>` with controls;
Animation 2 is a Matplotlib HTML animation with Play/Pause controls inside an iframe.

## Tests
```bash
pip install pytest
python -m pytest tests          # pipeline tests
```
`tests/synthetic_fixture.py` generates **invented** numbers only to test the code. Never use its output for results.

## Known limitations
* Power and energy are derived from V x I (battery output), not mechanical power.
* Results describe one aircraft and one subset; associations are not causal; outliers are flagged, not assumed faults.
* Column names are taken from the data descriptor; verify against the downloaded files.
* Single-process development server; no public deployment.
* Scalability beyond the 209-flight dataset is not measured.

## Credits
Activity 10 manual (TUP Manila) for the Flask foundation; Rodrigues et al. (2021) for the data; Flask, Flask-Login, Flask-WTF, Flask-SQLAlchemy, NumPy, pandas and Matplotlib documentation.
