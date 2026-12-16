import secrets
import random
import os
import re
import csv
from datetime import date, time, timedelta

from flask import Flask, Response, abort, redirect, render_template, request, url_for, session, flash
import pymysql

from tools.sqlTools import get_connection
from tools.validationTools import clean_text, validate_login

from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ["FLASK_SECRET_KEY"]

# Const
ACCOUNTS_TABLE = "accounts"
ACCOUNT_ROLES = {"Staff", "Admin", "Member", "User"}
MEMBER_MONTHLY_PRICE_GBP = 20
EXPORT_DIR = os.path.join(app.instance_path, "exports")
EXPORT_DATASETS = {
    "overview": {
        "label": "Revenue and overview metrics",
        "filename": "dashboard-overview.csv",
    },
    "bookings": {
        "label": "All bookings",
        "filename": "dashboard-bookings.csv",
    },
    "activities": {
        "label": "Activity catalog",
        "filename": "dashboard-activities.csv",
    },
    "accounts": {
        "label": "User accounts",
        "filename": "dashboard-accounts.csv",
    },
}
SLOT_GENERATION_TIMES = (
    time(8, 0),
    time(10, 0),
    time(12, 0),
    time(15, 0),
    time(17, 0),
)
SLOT_GENERATION_DAYS = frozenset(range(6))
SLOT_GENERATION_HORIZON_DAYS = 14
ACCOUNT_COLORS = ["#5C768D", "#6B8E23", "#8F5B4A", "#7A6888", "#4A7C59", "#9E6B55", "#52796F", "#8C5E58", "#6C757D", "#7F6A93", "#4F6D7A", "#A06CD5", "#85754E", "#5B8266", "#965A6E", "#627264", "#7D7098", "#8E6E53", "#4E8098", "#786452"]


# ---- Tools Internal ----

def authenticate_user(username, password):
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""SELECT account_id, password, role, first_name, last_name, color
                    FROM {ACCOUNTS_TABLE} WHERE username = %s""",
                (username,),
            )
            user = cursor.fetchone()
    finally:
        connection.close()

    if user and check_password_hash(user["password"], password):
        return (
            user["role"],
            user["account_id"],
            user["first_name"],
            user["last_name"],
            user["color"],
        )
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

def ensure_profile_in_session():
    if all(session.get(key) for key in ("first_name", "last_name", "color")):
        return

    account_id = session.get("account_id")
    if account_id is None:
        return

    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT first_name, last_name, color FROM {ACCOUNTS_TABLE} WHERE account_id = %s",
                (account_id,),
            )
            profile = cursor.fetchone()
    finally:
        connection.close()

    if profile:
        session["first_name"] = profile["first_name"]
        session["last_name"] = profile["last_name"]
        session["color"] = profile["color"]

def create_activity_from_form():
    activity_name = clean_text(request.form.get("activity_name", ""))
    try:
        duration_minutes = int(request.form.get("duration_minutes", ""))
    except ValueError:
        return "Enter a valid activity duration in minutes."

    if not activity_name:
        return "Enter an activity name."
    if duration_minutes < 1:
        return "Activity duration must be at least one minute."

    connection = get_connection()
    error = None
    try:
        connection.begin()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT activity_id FROM activities WHERE activity_name = %s LIMIT 1",
                (activity_name,),
            )
            if cursor.fetchone():
                error = "An activity with that name already exists."
            else:
                cursor.execute(
                    """INSERT INTO activities (activity_name, duration_minutes)
                       VALUES (%s, %s)""",
                    (activity_name, duration_minutes),
                )

        if error:
            connection.rollback()
        else:
            connection.commit()
    except pymysql.MySQLError:
        connection.rollback()
        raise
    finally:
        connection.close()

    if not error:
        flash("Activity created successfully.", "success")
    return error

def normalize_database_time(value):
    if not isinstance(value, timedelta):
        return value
    if value.days != 0:
        raise ValueError("Database slot time must be within a single day.")
    return time(
        value.seconds // 3600,
        (value.seconds // 60) % 60,
        value.seconds % 60,
        value.microseconds,
    )

def shift_month(month_start, offset):
    month_index = month_start.year * 12 + month_start.month - 1 + offset
    year, month_index = divmod(month_index, 12)
    return date(year, month_index + 1, 1)

def ensure_future_time_slots():
    today = date.today()
    generated_dates = []
    for offset in range(1, SLOT_GENERATION_HORIZON_DAYS + 1):
        selected_date = today + timedelta(days=offset)
        if selected_date.weekday() in SLOT_GENERATION_DAYS:
            generated_dates.append(selected_date)
    if not generated_dates:
        return None

    connection = get_connection()
    try:
        connection.begin()
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT slot_date, start_time
                   FROM activity_slots
                   WHERE slot_date BETWEEN %s AND %s""",
                (generated_dates[0], generated_dates[-1]),
            )
            existing_slots = {
                (slot["slot_date"], normalize_database_time(slot["start_time"]))
                for slot in cursor.fetchall()
            }
            new_slots = [
                (slot_date, start_time)
                for slot_date in generated_dates
                for start_time in SLOT_GENERATION_TIMES
                if (slot_date, start_time) not in existing_slots
            ]

            if new_slots:
                cursor.executemany(
                    """INSERT INTO activity_slots
                           (activity_id, slot_date, start_time)
                       VALUES (NULL, %s, %s)""",
                    new_slots,
                )

        connection.commit()
    except pymysql.err.IntegrityError as error:
        connection.rollback()
        if error.args and error.args[0] == 1048 and "activity_id" in str(error):
            return (
                "The database still requires an activity for every time slot. "
                "Apply migrations/20261216_allow_unassigned_activity_slots.sql."
            )
        raise
    except pymysql.MySQLError:
        connection.rollback()
        raise
    finally:
        connection.close()

    return None

# AI
def render_bookings_page(template, endpoint):
    ensure_profile_in_session()
    slot_generation_error = ensure_future_time_slots()
    booking_error = None
    activity_error = None
    booking_form = {
        "username": clean_text(request.form.get("username", session.get("username", ""))),
        "activity_id": request.form.get("activity_id", ""),
        "slot_date": request.form.get("slot_date", ""),
        "slot_id": request.form.get("slot_id", ""),
    }
    activity_form = {
        "activity_name": clean_text(request.form.get("activity_name", "")),
        "duration_minutes": request.form.get("duration_minutes", ""),
    }

    if endpoint == "bookings" and session.get("account_id"):
        booking_form["username"] = session.get("username", "")

    if request.method == "POST":
        if not session.get("account_id"):
            return redirect(url_for("login"))
        if endpoint == "bookings_staff" and not is_staff():
            return redirect(url_for("login"))

        action = request.form.get("action", "create_booking")
        if action == "create_activity":
            if endpoint != "bookings_staff" or not is_staff():
                abort(403)

            activity_error = create_activity_from_form()
            if not activity_error:
                return redirect(url_for(endpoint))
        elif action == "create_booking":
            try:
                activity_id = int(booking_form["activity_id"])
                slot_id = int(booking_form["slot_id"])
                selected_date = date.fromisoformat(booking_form["slot_date"])
            except ValueError:
                booking_error = "Choose an activity, future date, and available time."
            else:
                if not booking_form["username"]:
                    booking_error = "Enter the member's username."
                elif selected_date <= date.today():
                    booking_error = "Bookings must be for a future date."
                else:
                    connection = get_connection()
                    try:
                        connection.begin()
                        with connection.cursor() as cursor:
                            if endpoint == "bookings":
                                account = {"account_id": session["account_id"]}
                            else:
                                cursor.execute(
                                    f"SELECT account_id FROM {ACCOUNTS_TABLE} WHERE username = %s",
                                    (booking_form["username"],),
                                )
                                account = cursor.fetchone()

                            cursor.execute(
                                "SELECT activity_id FROM activities WHERE activity_id = %s",
                                (activity_id,),
                            )
                            activity = cursor.fetchone()

                            cursor.execute(
                                """SELECT slot_id, activity_id
                                   FROM activity_slots
                                   WHERE slot_id = %s
                                     AND slot_date = %s
                                     AND slot_date > CURDATE()
                                   FOR UPDATE""",
                                (slot_id, selected_date),
                            )
                            slot = cursor.fetchone()

                            if not account:
                                booking_error = "No account was found for that username."
                            elif not activity:
                                booking_error = "Choose an existing activity."
                            elif not slot:
                                booking_error = "That activity, date, and time is no longer available."
                            elif slot["activity_id"] is not None and slot["activity_id"] != activity_id:
                                booking_error = "That time slot is assigned to a different activity."
                            else:
                                cursor.execute(
                                    "SELECT booking_id FROM bookings WHERE slot_id = %s LIMIT 1",
                                    (slot_id,),
                                )
                                if cursor.fetchone():
                                    booking_error = "That time has already been booked."
                                else:
                                    if slot["activity_id"] is None:
                                        cursor.execute(
                                            """UPDATE activity_slots
                                               SET activity_id = %s
                                               WHERE slot_id = %s
                                                 AND activity_id IS NULL""",
                                            (activity_id, slot_id),
                                        )
                                        if cursor.rowcount != 1:
                                            booking_error = "That time slot is no longer available."

                                    if not booking_error:
                                        cursor.execute(
                                            """INSERT INTO bookings (account_id, slot_id)
                                               VALUES (%s, %s)""",
                                            (account["account_id"], slot_id),
                                        )

                        if booking_error:
                            connection.rollback()
                        else:
                            connection.commit()
                    finally:
                        connection.close()

                    if not booking_error:
                        flash("Booking created successfully.", "success")
                        return redirect(url_for(endpoint))
        else:
            booking_error = "Choose a valid booking action."

    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT activity_id, activity_name, duration_minutes
                   FROM activities
                   ORDER BY activity_name"""
            )
            activities = cursor.fetchall()

            cursor.execute(
                """SELECT s.slot_id, s.activity_id, s.slot_date, s.start_time,
                          COALESCE(a.activity_name, 'Unassigned time slot') AS activity_name
                   FROM activity_slots AS s
                   LEFT JOIN activities AS a ON a.activity_id = s.activity_id
                   WHERE s.slot_date > CURDATE()
                     AND NOT EXISTS (
                         SELECT 1 FROM bookings AS b WHERE b.slot_id = s.slot_id
                     )
                   ORDER BY s.slot_date, s.start_time"""
            )
            available_slots = cursor.fetchall()
            for slot in available_slots:
                slot["start_time"] = normalize_database_time(slot["start_time"])

            appointments_query = """SELECT b.booking_id, a.username, a.first_name, a.last_name,
                                           activity.activity_name, slot.slot_date, slot.start_time
                                    FROM bookings AS b
                                    JOIN accounts AS a ON a.account_id = b.account_id
                                    JOIN activity_slots AS slot ON slot.slot_id = b.slot_id
                                    JOIN activities AS activity
                                      ON activity.activity_id = slot.activity_id
                                    WHERE (slot.slot_date > CURDATE()
                                       OR (slot.slot_date = CURDATE() AND slot.start_time > CURTIME()))"""
            appointment_parameters = ()
            if endpoint == "bookings":
                appointments_query += " AND b.account_id = %s"
                appointment_parameters = (session["account_id"],)
            appointments_query += " ORDER BY slot.slot_date, slot.start_time"
            cursor.execute(appointments_query, appointment_parameters)
            appointments = cursor.fetchall()
            for appointment in appointments:
                appointment["start_time"] = normalize_database_time(
                    appointment["start_time"]
                )
    finally:
        connection.close()

    next_booking_label = "None scheduled"
    if appointments:
        next_booking = appointments[0]
        next_booking_label = (
            f"{next_booking['slot_date'].strftime('%d %b')} "
            f"{next_booking['start_time'].strftime('%H:%M')}"
        )

    return render_template(
        template,
        activities=activities,
        available_slots=available_slots,
        appointments=appointments,
        activity_count=len(activities),
        available_slot_count=len(available_slots),
        upcoming_count=len(appointments),
        next_booking_label=next_booking_label,
        minimum_date=(date.today() + timedelta(days=1)).isoformat(),
        today_label=date.today().strftime("%A, %d %B %Y"),
        booking_error=booking_error,
        booking_form=booking_form,
        slot_generation_error=slot_generation_error,
        activity_error=activity_error,
        activity_form=activity_form,
    )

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
            role, account_id, first_name, last_name, color = authenticated_user
            session["account_id"] = account_id
            session["username"] = username
            session["role"] = role
            session["first_name"] = first_name
            session["last_name"] = last_name
            session["color"] = color
            destination = "dashboard" if role in ("Admin", "Staff") else "bookings"
            return redirect(url_for(destination))

        flash("Invalid username or password.", "error")

    return render_template("login.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    signup_form = {
        "first_name": "",
        "last_name": "",
        "username": "",
        "email": "",
    }

    if request.method == "POST":
        signup_form = {
            "first_name": clean_text(request.form.get("first_name", "")),
            "last_name": clean_text(request.form.get("last_name", "")),
            "username": clean_text(request.form.get("username", "")),
            "email": clean_text(request.form.get("email", "")).lower(),
        }
        password = request.form.get("password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()
        error = None

        if not all((*signup_form.values(), password, confirm_password)):
            error = "Complete all fields to create your account."
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", signup_form["email"]):
            error = "Enter a valid email address."
        elif password != confirm_password:
            error = "Your passwords do not match."
        else:
            connection = None
            try:
                connection = get_connection()
                with connection.cursor() as cursor:
                    cursor.execute(
                        f"""SELECT account_id FROM {ACCOUNTS_TABLE}
                            WHERE username = %s OR email = %s
                            LIMIT 1""",
                        (signup_form["username"], signup_form["email"]),
                    )
                    if cursor.fetchone():
                        error = "That username or email is already in use."
                    else:
                        cursor.execute(
                            f"""INSERT INTO {ACCOUNTS_TABLE}
                                (first_name, last_name, username, email, password, role, color)
                                VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                            (
                                signup_form["first_name"],
                                signup_form["last_name"],
                                signup_form["username"],
                                signup_form["email"],
                                generate_password_hash(password),
                                "User",
                                secrets.choice(ACCOUNT_COLORS),
                            ),
                        )
                        connection.commit()
            except pymysql.MySQLError:
                if connection is not None:
                    connection.rollback()
                app.logger.exception("Database error during signup")
                error = "We couldn't create your account right now. Please try again."
            finally:
                if connection is not None:
                    connection.close()

        if error:
            flash(error, "error")
        else:
            flash("Your account has been created. You can sign in now.", "success")
            return redirect(url_for("login"))

    return render_template("signup.html", signup_form=signup_form)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# User

@app.route("/dashboard")
def dashboard():

    if not is_staff():
        return redirect(url_for("login"))

    selected_export = request.args.get("export", "overview")
    if selected_export not in EXPORT_DATASETS:
        abort(404)
    download_dataset = request.args.get("download")
    if download_dataset is not None and download_dataset not in EXPORT_DATASETS:
        abort(404)

    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""SELECT first_name, last_name, color
                    FROM {ACCOUNTS_TABLE}
                    WHERE account_id = %s""",
                (session["account_id"],),
            )
            current_user = cursor.fetchone()

            cursor.execute(
                f"SELECT role, COUNT(*) AS account_count FROM {ACCOUNTS_TABLE} GROUP BY role"
            )
            role_counts = {
                row["role"]: row["account_count"] for row in cursor.fetchall()
            }

            cursor.execute("SELECT COUNT(*) AS activity_count FROM activities")
            activity_count = cursor.fetchone()["activity_count"]

            current_month_start = date.today().replace(day=1)
            chart_start = shift_month(current_month_start, -5)
            next_month_start = shift_month(current_month_start, 1)
            cursor.execute(
                """SELECT YEAR(slot.slot_date) AS booking_year,
                          MONTH(slot.slot_date) AS booking_month,
                          COUNT(*) AS booking_count
                   FROM bookings AS booking
                   JOIN activity_slots AS slot ON slot.slot_id = booking.slot_id
                   WHERE slot.slot_date >= %s AND slot.slot_date < %s
                   GROUP BY YEAR(slot.slot_date), MONTH(slot.slot_date)""",
                (chart_start, next_month_start),
            )
            monthly_booking_counts = {
                (row["booking_year"], row["booking_month"]): row["booking_count"]
                for row in cursor.fetchall()
            }

            cursor.execute(
                """SELECT booking.booking_id, account.account_id,
                          account.first_name, account.last_name, account.username,
                          account.color, slot.slot_date, slot.start_time,
                          activity.activity_name, activity.duration_minutes
                   FROM bookings AS booking
                   JOIN accounts AS account ON account.account_id = booking.account_id
                   JOIN activity_slots AS slot ON slot.slot_id = booking.slot_id
                   JOIN activities AS activity
                     ON activity.activity_id = slot.activity_id
                   ORDER BY booking.booking_id DESC
                   LIMIT 6"""
            )
            recent_bookings = cursor.fetchall()
            for booking in recent_bookings:
                booking["start_time"] = normalize_database_time(booking["start_time"])
    finally:
        connection.close()

    if not current_user:
        session.clear()
        return redirect(url_for("login"))

    session["first_name"] = current_user["first_name"]
    session["last_name"] = current_user["last_name"]
    session["color"] = current_user["color"]

    member_count = role_counts.get("Member", 0)
    free_user_count = role_counts.get("User", 0)
    staff_count = role_counts.get("Staff", 0)
    admin_count = role_counts.get("Admin", 0)

    chart_months = []
    for offset in range(-5, 1):
        month_start = shift_month(current_month_start, offset)
        count = monthly_booking_counts.get(
            (month_start.year, month_start.month), 0
        )
        chart_months.append({"label": month_start.strftime("%b"), "count": count})

    chart_maximum = max((month["count"] for month in chart_months), default=0)
    chart_points = []
    for index, month in enumerate(chart_months):
        x = index * 640 / (len(chart_months) - 1)
        y = 180 if not chart_maximum else 180 - month["count"] / chart_maximum * 150
        chart_points.append(f"{x:.1f} {y:.1f}")
    chart_line_path = "M " + " L ".join(chart_points)
    chart_area_path = f"{chart_line_path} L 640 200 L 0 200 Z"

    current_booking_count = chart_months[-1]["count"]
    previous_booking_count = chart_months[-2]["count"]
    if previous_booking_count == 0:
        booking_trend = (
            "First bookings this month"
            if current_booking_count
            else "No bookings last month"
        )
    elif current_booking_count == previous_booking_count:
        booking_trend = "No change vs last month"
    else:
        difference = round(
            abs(current_booking_count - previous_booking_count)
            / previous_booking_count
            * 100
        )
        direction = "up" if current_booking_count > previous_booking_count else "down"
        booking_trend = f"{difference}% {direction} vs last month"

    return render_template(
        "user/dashboard.html",
        current_user=current_user,
        account_username=session["username"],
        member_count=member_count,
        free_user_count=free_user_count,
        staff_count=staff_count,
        admin_count=admin_count,
        revenue_estimate=member_count * MEMBER_MONTHLY_PRICE_GBP,
        activity_count=activity_count,
        current_booking_count=current_booking_count,
        booking_trend=booking_trend,
        chart_months=chart_months,
        chart_line_path=chart_line_path,
        chart_area_path=chart_area_path,
        recent_bookings=recent_bookings,
        export_datasets=EXPORT_DATASETS,
        selected_export=selected_export,
        download_dataset=download_dataset,
    )

def build_export_rows(dataset):
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            if dataset == "overview":
                cursor.execute(
                    f"SELECT role, COUNT(*) AS account_count FROM {ACCOUNTS_TABLE} GROUP BY role"
                )
                role_counts = {
                    row["role"]: row["account_count"] for row in cursor.fetchall()
                }
                cursor.execute("SELECT COUNT(*) AS activity_count FROM activities")
                activity_count = cursor.fetchone()["activity_count"]

                current_month_start = date.today().replace(day=1)
                previous_month_start = shift_month(current_month_start, -1)
                next_month_start = shift_month(current_month_start, 1)
                monthly_counts = []
                for start_date, end_date in (
                    (current_month_start, next_month_start),
                    (previous_month_start, current_month_start),
                ):
                    cursor.execute(
                        """SELECT COUNT(*) AS booking_count
                           FROM bookings AS booking
                           JOIN activity_slots AS slot
                             ON slot.slot_id = booking.slot_id
                           WHERE slot.slot_date >= %s AND slot.slot_date < %s""",
                        (start_date, end_date),
                    )
                    monthly_counts.append(cursor.fetchone()["booking_count"])

                cursor.execute(
                    """SELECT COUNT(*) AS slot_count
                       FROM activity_slots AS slot
                       WHERE slot.slot_date > CURDATE()
                         AND NOT EXISTS (
                             SELECT 1 FROM bookings AS booking
                             WHERE booking.slot_id = slot.slot_id
                         )"""
                )
                available_slot_count = cursor.fetchone()["slot_count"]
                member_count = role_counts.get("Member", 0)
                headers = ("metric", "value")
                rows = (
                    ("estimated_monthly_revenue_gbp", member_count * MEMBER_MONTHLY_PRICE_GBP),
                    ("member_accounts", member_count),
                    ("free_user_accounts", role_counts.get("User", 0)),
                    ("staff_accounts", role_counts.get("Staff", 0)),
                    ("admin_accounts", role_counts.get("Admin", 0)),
                    ("activity_types", activity_count),
                    ("bookings_scheduled_this_month", monthly_counts[0]),
                    ("bookings_scheduled_last_month", monthly_counts[1]),
                    ("available_future_slots", available_slot_count),
                )
            elif dataset == "activities":
                cursor.execute(
                    """SELECT activity_id, activity_name, duration_minutes
                       FROM activities
                       ORDER BY activity_name"""
                )
                headers = ("id", "name", "activity", "duration_minutes")
                rows = (
                    (
                        activity["activity_id"],
                        activity["activity_name"],
                        activity["activity_name"],
                        activity["duration_minutes"],
                    )
                    for activity in cursor.fetchall()
                )
            elif dataset == "accounts":
                cursor.execute(
                    f"""SELECT account_id, first_name, last_name, username,
                              email, role, color
                       FROM {ACCOUNTS_TABLE}
                       ORDER BY account_id"""
                )
                headers = (
                    "id",
                    "first_name",
                    "last_name",
                    "username",
                    "email",
                    "role",
                    "color",
                )
                rows = (
                    (
                        account["account_id"],
                        account["first_name"],
                        account["last_name"],
                        account["username"],
                        account["email"],
                        account["role"],
                        account["color"],
                    )
                    for account in cursor.fetchall()
                )
            elif dataset == "bookings":
                cursor.execute(
                    """SELECT booking.booking_id, account.account_id,
                              account.first_name, account.last_name,
                              account.username, account.role, slot.slot_date,
                              slot.start_time, activity.activity_name,
                              activity.duration_minutes
                       FROM bookings AS booking
                       JOIN accounts AS account
                         ON account.account_id = booking.account_id
                       JOIN activity_slots AS slot ON slot.slot_id = booking.slot_id
                       JOIN activities AS activity
                         ON activity.activity_id = slot.activity_id
                       ORDER BY booking.booking_id DESC"""
                )
                headers = (
                    "booking_id",
                    "account_id",
                    "first_name",
                    "last_name",
                    "username",
                    "role",
                    "session_date",
                    "start_time",
                    "activity",
                    "duration_minutes",
                )
                booking_rows = cursor.fetchall()
                for booking in booking_rows:
                    booking["start_time"] = normalize_database_time(
                        booking["start_time"]
                    )
                rows = (
                    (
                        booking["booking_id"],
                        booking["account_id"],
                        booking["first_name"],
                        booking["last_name"],
                        booking["username"],
                        booking["role"],
                        booking["slot_date"].isoformat(),
                        booking["start_time"].strftime("%H:%M"),
                        booking["activity_name"],
                        booking["duration_minutes"],
                    )
                    for booking in booking_rows
                )
            else:
                raise ValueError("Unsupported dashboard export dataset.")
    finally:
        connection.close()

    return headers, rows


def export_file_path(dataset):
    if dataset not in EXPORT_DATASETS:
        raise ValueError("Unsupported dashboard export dataset.")
    return os.path.join(EXPORT_DIR, EXPORT_DATASETS[dataset]["filename"])


def write_dashboard_export(dataset):
    headers, rows = build_export_rows(dataset)
    os.makedirs(EXPORT_DIR, exist_ok=True)
    path = export_file_path(dataset)
    with open(path, "w", newline="", encoding="utf-8") as export_file:
        writer = csv.writer(export_file)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(
                [
                    "'" + value
                    if isinstance(value, str)
                    and value.lstrip().startswith(("=", "+", "-", "@"))
                    else value
                    for value in row
                ]
            )
    return path


@app.route("/dashboard/exports", methods=["POST"])
def dashboard_exports():
    if not is_staff():
        return redirect(url_for("login"))

    dataset = request.form.get("dataset", "")
    if dataset not in EXPORT_DATASETS:
        abort(400)

    action = request.form.get("action")
    if action == "download":
        write_dashboard_export(dataset)
        flash(f"{EXPORT_DATASETS[dataset]['label']} CSV is downloading.", "success")
        return redirect(
            url_for("dashboard", export=dataset, download=dataset)
        )
    if action == "generate":
        write_dashboard_export(dataset)
        flash(f"{EXPORT_DATASETS[dataset]['label']} CSV generated.", "success")
    elif action == "delete":
        if session.get("role") != "Admin":
            abort(403)
        try:
            os.remove(export_file_path(dataset))
        except FileNotFoundError:
            flash("There is no saved CSV to delete.", "error")
        else:
            flash(f"{EXPORT_DATASETS[dataset]['label']} CSV deleted.", "success")
    else:
        abort(400)

    return redirect(url_for("dashboard", export=dataset))


def dashboard_export_response(dataset):
    try:
        with open(export_file_path(dataset), "rb") as export_file:
            content = export_file.read()
    except FileNotFoundError:
        flash("Generate this CSV before downloading it.", "error")
        return redirect(url_for("dashboard", export=dataset))

    filename = EXPORT_DATASETS[dataset]["filename"]
    return Response(
        content,
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/dashboard/exports/<dataset>/download")
def dashboard_export_download(dataset):
    if not is_staff():
        return redirect(url_for("login"))
    if dataset not in EXPORT_DATASETS:
        abort(404)
    return dashboard_export_response(dataset)

@app.route("/bookings", methods=["GET", "POST"])
def bookings():
    if not session.get("account_id"):
        return redirect(url_for("login"))
    return render_bookings_page("user/bookings.html", "bookings")

@app.route("/settings", methods=["GET", "POST"])
def settings():
    if not session.get("account_id"):
        return redirect(url_for("login"))

    account_id = session["account_id"]
    error = None
    active_tab = "profile"
    profile_form = None
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""SELECT first_name, last_name, username, email, role, color, password
                    FROM {ACCOUNTS_TABLE}
                    WHERE account_id = %s""",
                (account_id,),
            )
            account = cursor.fetchone()

            if not account:
                session.clear()
                return redirect(url_for("login"))

            if request.method == "POST":
                action = request.form.get("action")
                if action == "save_profile":
                    active_tab = "profile"
                    profile_form = {
                        "first_name": clean_text(request.form.get("first_name", "")),
                        "last_name": clean_text(request.form.get("last_name", "")),
                        "username": clean_text(request.form.get("username", "")),
                        "email": clean_text(request.form.get("email", "")).lower(),
                        "color": request.form.get("color", ""),
                    }
                    if not all(
                        profile_form[field]
                        for field in ("first_name", "last_name", "username", "email", "color")
                    ):
                        error = "Complete all profile fields."
                    elif len(profile_form["username"]) > 25 or any(
                        character.isspace() for character in profile_form["username"]
                    ):
                        error = "Username must be 25 characters or fewer and contain no spaces."
                    elif not re.fullmatch(
                        r"[^@\s]+@[^@\s]+\.[^@\s]+", profile_form["email"]
                    ):
                        error = "Enter a valid email address."
                    elif not re.fullmatch(r"#[0-9A-Fa-f]{6}", profile_form["color"]):
                        error = "Choose a valid account color."
                    else:
                        cursor.execute(
                            f"""SELECT account_id FROM {ACCOUNTS_TABLE}
                                WHERE account_id <> %s
                                  AND (username = %s OR email = %s)
                                LIMIT 1""",
                            (
                                account_id,
                                profile_form["username"],
                                profile_form["email"],
                            ),
                        )
                        if cursor.fetchone():
                            error = "That username or email is already in use."
                        else:
                            try:
                                connection.begin()
                                cursor.execute(
                                    f"""UPDATE {ACCOUNTS_TABLE}
                                        SET first_name = %s, last_name = %s,
                                            username = %s, email = %s, color = %s
                                        WHERE account_id = %s""",
                                    (
                                        profile_form["first_name"],
                                        profile_form["last_name"],
                                        profile_form["username"],
                                        profile_form["email"],
                                        profile_form["color"],
                                        account_id,
                                    ),
                                )
                                connection.commit()
                            except pymysql.err.IntegrityError:
                                connection.rollback()
                                error = "That username or email is already in use."
                            except pymysql.MySQLError:
                                connection.rollback()
                                raise
                            else:
                                session["first_name"] = profile_form["first_name"]
                                session["last_name"] = profile_form["last_name"]
                                session["username"] = profile_form["username"]
                                session["color"] = profile_form["color"]
                                flash("Profile updated successfully.", "success")
                                return redirect(url_for("settings"))
                elif action == "change_password":
                    active_tab = "security"
                    current_password = request.form.get("current_password", "")
                    new_password = request.form.get("new_password", "")
                    confirm_password = request.form.get("confirm_password", "")
                    if not current_password or not new_password or not confirm_password:
                        error = "Complete all password fields."
                    elif not check_password_hash(account["password"], current_password):
                        error = "Current password is incorrect."
                    elif new_password != confirm_password:
                        error = "New passwords do not match."
                    else:
                        try:
                            connection.begin()
                            cursor.execute(
                                f"UPDATE {ACCOUNTS_TABLE} SET password = %s WHERE account_id = %s",
                                (generate_password_hash(new_password), account_id),
                            )
                            connection.commit()
                        except pymysql.MySQLError:
                            connection.rollback()
                            raise
                        flash("Password updated successfully.", "success")
                        return redirect(url_for("settings"))
                else:
                    error = "Choose a valid settings action."
    finally:
        connection.close()

    if profile_form is None:
        profile_form = {
            "first_name": account["first_name"],
            "last_name": account["last_name"],
            "username": account["username"],
            "email": account["email"],
            "color": account["color"],
        }

    account_profile = {
        field: account[field]
        for field in ("first_name", "last_name", "username", "email", "role", "color")
    }
    return render_template(
        "user/settings.html",
        account=account_profile,
        profile_form=profile_form,
        error=error,
        active_tab=active_tab,
    )

# Staff

@app.route("/bookings/staff", methods=["GET", "POST"])
def bookings_staff():
    if not is_staff():
        return redirect(url_for("login"))
    return render_bookings_page("staff/bookings.html", "bookings_staff")

@app.route("/manage_accounts", methods=["GET", "POST"])
def manage_accounts():
    ensure_profile_in_session()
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