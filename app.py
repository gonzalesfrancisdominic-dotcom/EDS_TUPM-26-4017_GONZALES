"""Engineering Data Analytics Web Application - AUT-02 UAV Battery Drain Dynamics.

Flask entry point (continued from Laboratory Activity 10): authentication, protected
research views and routes.  All data processing lives in analysis/pipeline.py.
"""
import logging
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import (Flask, abort, flash, redirect, render_template,
                   send_from_directory, url_for)
from flask_login import LoginManager, current_user, login_required, login_user, logout_user
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import safe_join

from analysis import pipeline
from forms import LoginForm, RegisterForm
from models import User, db

BASE_DIR = Path(__file__).resolve().parent
PROJECT = {
    "title": "UAV Battery Drain Dynamics: Electrical Power, Energy and Voltage Sag of a Quadcopter in Cruise Flight",
    "topic_id": "AUT-02",
    "pillar": "Pillar 7: Autonomous Systems and Robotics",
    "problem": ("A multirotor's endurance is limited by its battery. This project quantifies how "
                "battery voltage, current, electrical power and energy per distance vary with "
                "payload and cruise speed in measured flight logs."),
    "student": "Gonzales",
}

app = Flask(__name__, instance_relative_config=True)

# --- configuration: the secret key is read from the environment, never committed ---
secret = os.environ.get("SECRET_KEY")
if not secret:
    secret = secrets.token_hex(32)  # random per run; sessions reset on restart
    logging.warning("SECRET_KEY not set: using a temporary random key (see README.md).")
os.makedirs(app.instance_path, exist_ok=True)
app.config.update(
    SECRET_KEY=secret,
    SQLALCHEMY_DATABASE_URI="sqlite:///" + os.path.join(app.instance_path, "app.db"),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    REMEMBER_COOKIE_HTTPONLY=True,
)

db.init_app(app)
csrf = CSRFProtect(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please sign in to open the research dashboard."
login_manager.session_protection = "strong"

with app.app_context():  # empty account database is created on first launch
    db.create_all()

CFG = pipeline.Config(base_dir=BASE_DIR)
OUTPUT_SUBDIRS = {"static", "animations", "tables"}


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


@app.context_processor
def inject_globals():
    return {"project": PROJECT}


@app.template_filter("fmt")
def fmt(value, digits=2):
    """Format numbers for tables; None (undefined result) is shown as a dash."""
    if value is None:
        return "\u2014"
    try:
        return f"{value:,.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


# ----------------------------- public pages ---------------------------------
@app.route("/")
def home():
    return render_template("home.html")


@app.route("/about")
def about():
    return render_template("about.html", cfg=CFG)


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    form = RegisterForm()
    if form.validate_on_submit():
        user = User(email=form.email.data, password=generate_password_hash(form.password.data))
        db.session.add(user)
        try:
            db.session.commit()
        except Exception:  # e.g. race on the unique email constraint
            db.session.rollback()
            flash("That email is already registered.", "error")
            return render_template("register.html", form=form), 409
        flash("Account created. You can sign in now.", "success")
        return redirect(url_for("login"))
    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, form.password.data):
            login_user(user)
            return redirect(url_for("dashboard"))
        flash("Invalid email or password.", "error")
        return render_template("login.html", form=form), 401
    return render_template("login.html", form=form)


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()  # session ends BEFORE the confirmation page is shown
    return redirect(url_for("signed_out"))


@app.route("/signed-out")
def signed_out():
    if current_user.is_authenticated:  # direct visit while signed in must not fake a logout
        return redirect(url_for("dashboard"))
    return render_template("signed_out.html")


# ----------------------------- protected pages ------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", r=pipeline.load_cached_results(CFG))


@app.route("/dataset")
@login_required
def dataset():
    return render_template("dataset.html", r=pipeline.load_cached_results(CFG))


@app.route("/run-analysis", methods=["POST"])
@login_required
def run_analysis():
    try:
        results = pipeline.run_pipeline(CFG)
        flash(f"Analysis complete: {results['final_rows']:,} observations from "
              f"{results['final_flights']} flights in {results['timing_s']['total']} s.", "success")
    except pipeline.PipelineError as exc:  # expected data problems: readable message
        app.logger.warning("Pipeline error: %s", exc)
        flash(f"Analysis could not run: {exc}", "error")
    except Exception:  # unexpected: log details, show a generic message (no stack trace page)
        app.logger.exception("Unexpected pipeline failure")
        flash("Unexpected error while running the analysis. Details were written to the server log.", "error")
    return redirect(url_for("dashboard"))


@app.route("/outputs/<kind>/<path:filename>")
@login_required
def protected_output(kind, filename):
    """Research outputs are served only to signed-in users (not from /static)."""
    if kind not in OUTPUT_SUBDIRS:
        abort(404)
    folder = Path(CFG.base_dir) / "outputs" / kind
    safe = safe_join(str(folder), filename)
    if safe is None or not Path(safe).is_file():
        abort(404)
    return send_from_directory(folder, filename)


# ----------------------------- error handling -------------------------------
@login_manager.unauthorized_handler
def unauthorized():
    flash("Your session is missing or has expired. Please sign in again.", "error")
    return redirect(url_for("login"))


@app.errorhandler(CSRFError)
def csrf_error(e):
    flash("Your form expired or was invalid. Please try again.", "error")
    return redirect(url_for("login"))


@app.errorhandler(404)
def page_not_found(e):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(e):
    return render_template("404.html", message="Something went wrong on the server."), 500


if __name__ == "__main__":
    app.run(debug=False)
