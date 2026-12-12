from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import User

bp = Blueprint("auth", __name__)


@bp.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    user = User.query.filter_by(username=username).first()
    if not user or not check_password_hash(user.password, password):
        return jsonify({"ok": False, "error": "invalid_credentials"}), 401
    session.clear()
    session["user_id"] = user.id
    session["username"] = user.username
    return jsonify({"ok": True, "username": user.username, "user_id": user.id})


@bp.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if len(username) < 8 or len(username) > 50 or len(password) < 8 or len(password) > 128:
            flash("Username must be 8-50 characters and password 8-128 characters.", "error")
        elif password != confirm:
            flash("Passwords don't match.", "error")
        else:
            try:
                user = User(
                    username=username,
                    password=generate_password_hash(password),
                )
                db.session.add(user)
                db.session.commit()
                flash("Account created successfully.", "success")
                return redirect(url_for("auth.login"))
            except IntegrityError:
                db.session.rollback()
                flash("Username already exists.", "error")

    return render_template("register.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        user = User.query.filter_by(username=username).first()

        if user and check_password_hash(user.password, password):
            session.clear()
            session["user_id"] = user.id
            session["username"] = user.username
            flash("Login successful.", "success")
            return redirect(url_for("books.index"))

        flash("Login failed.", "error")

    return render_template("login.html")


@bp.route("/logout")
def logout():
    session.clear()
    flash("Logout successful.", "success")
    return redirect(url_for("books.index"))
