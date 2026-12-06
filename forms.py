"""Validated forms (continued from Laboratory Activity 10)."""
import re

from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import EqualTo, Email, InputRequired, Length, ValidationError

from models import User


class RegisterForm(FlaskForm):
    email = StringField("Email", validators=[
        InputRequired(message="Email is required."),
        Email(message="Enter a valid email address."),
        Length(max=120, message="Email must be 120 characters or fewer.")])
    password = PasswordField("Password", validators=[
        InputRequired(message="Password is required."),
        Length(min=8, max=64, message="Password must be 8-64 characters.")])
    confirm = PasswordField("Confirm password", validators=[
        InputRequired(message="Please confirm the password."),
        EqualTo("password", message="Passwords do not match.")])
    submit = SubmitField("Create account")

    def validate_email(self, field):
        field.data = (field.data or "").strip().lower()
        if User.query.filter_by(email=field.data).first():
            raise ValidationError("That email is already registered. Try signing in instead.")

    def validate_password(self, field):
        pw = field.data or ""
        if not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
            raise ValidationError("Password must contain at least one letter and one number.")


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[
        InputRequired(message="Email is required."), Email(message="Enter a valid email address.")])
    password = PasswordField("Password", validators=[InputRequired(message="Password is required.")])
    submit = SubmitField("Sign in")
