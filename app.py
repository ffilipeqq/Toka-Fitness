import secrets
import random
import os

from flask import Flask, redirect, render_template, request, url_for, session, flash
import pymysql

from tools.sqlTools import get_connection
from tools.validationTools import clean_text, validate_login

from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ["FLASK_SECRET_KEY"]

# Const
ACCOUNTS_TABLE = "accounts"
ACCOUNT_ROLES = {"Staff", "Admin", "Member", "User"}
ACCOUNT_COLORS = ["#5C768D", "#6B8E23", "#8F5B4A", "#7A6888", "#4A7C59", "#9E6B55", "#52796F", "#8C5E58", "#6C757D", "#7F6A93", "#4F6D7A", "#A06CD5", "#85754E", "#5B8266", "#965A6E", "#627264", "#7D7098", "#8E6E53", "#4E8098", "#786452"]


# ---- Tools Internal ----

def authenticate_user(username, password):
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT account_id, password, role FROM {ACCOUNTS_TABLE} WHERE username = %s",
                (username,),
            )
            user = cursor.fetchone()
    finally:
        connection.close()

    if user and check_password_hash(user["password"], password):
        return user["role"], user["account_id"]
    return None

def is_logged_in():
    return session.get("role") in ("user", "admin")

def is_staff():
    staff = False

    if session.get("role") == "Admin":
        staff = True
    elif session.get("role") == "Staff":
        staff = True

    return staff

# ---- Flask Routes ----

# No-Log
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        errors = validate_login(username, password)

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("login.html")

        try:
            authenticated_user = authenticate_user(username, password)
        except pymysql.MySQLError:
            app.logger.exception("Database error during login")
            flash("A database error occurred. Please try again.", "error")
            return render_template("login.html")

        if authenticated_user:
            role, account_id = authenticated_user
            session["account_id"] = account_id
            session["username"] = username
            session["role"] = role
            return redirect(url_for("dashboard"))

        flash("Invalid username or password.", "error")

    return render_template("login.html")

# User

@app.route("/dashboard")
def dashboard():

    if not is_staff():
        return redirect(url_for("login"))

    connection = get_connection()
    with connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""SELECT account_id, first_name, last_name, username, email, role, color
                    FROM {ACCOUNTS_TABLE}
                    ORDER BY account_id"""
            )
            accounts = cursor.fetchall()

    return render_template("user/dashboard.html",
                           accounts=accounts,
                           account_session=session["account_id"],
                           account_username=session["username"])

@app.route("/bookings")
def bookings():
    return render_template("user/bookings.html")

@app.route("/settings")
def settings():
    return render_template("user/settings.html")

# Staff

@app.route("/bookings/staff")
def bookings_staff():
    return render_template("staff/bookings.html")

@app.route("/manage_accounts", methods=["GET", "POST"])
def manage_accounts():
    error = None
    if request.method == "POST":

        if "create" in request.form:
            first_name = clean_text(request.form.get("first_name", ""))
            last_name = clean_text(request.form.get("last_name", ""))
            email = clean_text(request.form.get("email", "")).lower()
            password = request.form.get("password", "")
            role = clean_text(request.form.get("role", ""))

            if not all((first_name, last_name, email, password.strip())):
                error = "Complete all fields before creating the account."
            elif "@" not in email:
                error = "Enter a valid email address."
            elif role not in ACCOUNT_ROLES:
                error = "Choose one of the listed roles."
            else:
                connection = get_connection()
                with connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            f"""INSERT INTO {ACCOUNTS_TABLE}
                                (first_name, last_name, username, email, password, role, color)
                                VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                            (
                                first_name,
                                last_name,
                                secrets.token_hex(8),
                                email,
                                generate_password_hash(password),
                                role,
                                ACCOUNT_COLORS[random.randint(0, 19)],
                            ),
                        )
                        account_id = cursor.lastrowid
                        first_initials = "".join(
                            character for character in first_name.lower() if character.isalnum()
                        )[:3]
                        last_initials = "".join(
                            character for character in last_name.lower() if character.isalnum()
                        )[:3]
                        username = f"{first_initials}{last_initials}{account_id}"
                        cursor.execute(
                            f"UPDATE {ACCOUNTS_TABLE} SET username = %s WHERE account_id = %s",
                            (username, account_id),
                        )
                        connection.commit()
                        return redirect(url_for("manage_accounts"))

        elif "remove" in request.form:
            account_id = request.form.get("account_id")

            connection = get_connection()
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"""DELETE FROM {ACCOUNTS_TABLE}
                            WHERE account_id = %s""",
                        (
                            account_id,
                        ),
                    )
                    connection.commit()
                    return redirect(url_for("manage_accounts"))

        elif "update_role" in request.form:
            account_id = request.form.get("account_id")
            role = request.form.get("role")

            connection = get_connection()
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"""UPDATE {ACCOUNTS_TABLE}
                            SET role = %s
                            WHERE account_id = %s""",
                        (
                            role, account_id
                        ),
                    )
                    connection.commit()
                    return redirect(url_for("manage_accounts"))

    connection = get_connection()
    with connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""SELECT account_id, first_name, last_name, username, email, role, color
                    FROM {ACCOUNTS_TABLE}
                    ORDER BY account_id"""
            )
            accounts = cursor.fetchall()

    return render_template(
        "staff/manage_accounts.html",
        accounts=accounts,
        count=len(accounts),
        error=error,
        ACCOUNT_ROLES=ACCOUNT_ROLES,
    )

# Run

if __name__ == "__main__":
    app.run(debug=True)