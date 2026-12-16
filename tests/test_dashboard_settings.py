import os
import unittest
import csv
from io import StringIO
from datetime import date, time, timedelta
from unittest.mock import patch

os.environ.setdefault("FLASK_SECRET_KEY", "dashboard-test-secret")

from werkzeug.security import check_password_hash, generate_password_hash

import app as application


class FakeDatabase:
    def __init__(self):
        self.accounts = {
            1: {
                "account_id": 1,
                "first_name": "Ada",
                "last_name": "Admin",
                "username": "ada1",
                "email": "ada@example.com",
                "role": "Admin",
                "color": "#123456",
                "password": generate_password_hash("old-password"),
            },
            2: {
                "account_id": 2,
                "first_name": "Mia",
                "last_name": "Member",
                "username": "miam2",
                "email": "mia@example.com",
                "role": "Member",
                "color": "#456789",
                "password": generate_password_hash("member-password"),
            },
            3: {
                "account_id": 3,
                "first_name": "Uma",
                "last_name": "User",
                "username": "umau3",
                "email": "uma@example.com",
                "role": "User",
                "color": "#654321",
                "password": generate_password_hash("user-password"),
            },
            4: {
                "account_id": 4,
                "first_name": "Sam",
                "last_name": "Staff",
                "username": "sams4",
                "email": "sam@example.com",
                "role": "Staff",
                "color": "#789abc",
                "password": generate_password_hash("staff-password"),
            },
        }
        today = date.today()
        previous_month = application.shift_month(today.replace(day=1), -1)
        self.activities = [
            {"activity_id": 1, "activity_name": "Yoga", "duration_minutes": 45},
            {"activity_id": 2, "activity_name": "Walking", "duration_minutes": 30},
        ]
        self.slots = {
            11: {"slot_date": today, "start_time": time(8, 0), "activity_id": 1},
            12: {"slot_date": today, "start_time": time(10, 0), "activity_id": 2},
            13: {
                "slot_date": previous_month + timedelta(days=2),
                "start_time": time(12, 0),
                "activity_id": 1,
            },
        }
        self.bookings = [
            {"booking_id": 1, "account_id": 2, "slot_id": 11},
            {"booking_id": 2, "account_id": 3, "slot_id": 12},
            {"booking_id": 3, "account_id": 2, "slot_id": 13},
        ]

    def connect(self):
        return FakeConnection(self)


class FakeConnection:
    def __init__(self, database):
        self.database = database

    def cursor(self):
        return FakeCursor(self.database)

    def begin(self):
        pass

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class FakeCursor:
    def __init__(self, database):
        self.database = database
        self.result = None
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, parameters=()):
        query = " ".join(query.split())
        self.result = None
        self.rows = []

        if query.startswith("SELECT first_name, last_name, color FROM accounts"):
            account = self.database.accounts.get(parameters[0])
            self.result = (
                {key: account[key] for key in ("first_name", "last_name", "color")}
                if account
                else None
            )
        elif query.startswith("SELECT role, COUNT(*) AS account_count"):
            counts = {}
            for account in self.database.accounts.values():
                counts[account["role"]] = counts.get(account["role"], 0) + 1
            self.rows = [
                {"role": role, "account_count": count}
                for role, count in counts.items()
            ]
        elif query.startswith("SELECT COUNT(*) AS activity_count"):
            self.result = {"activity_count": len(self.database.activities)}
        elif query.startswith("SELECT YEAR(slot.slot_date)"):
            start_date, end_date = parameters
            counts = {}
            for booking in self.database.bookings:
                slot_date = self.database.slots[booking["slot_id"]]["slot_date"]
                if start_date <= slot_date < end_date:
                    month = (slot_date.year, slot_date.month)
                    counts[month] = counts.get(month, 0) + 1
            self.rows = [
                {
                    "booking_year": year,
                    "booking_month": month,
                    "booking_count": count,
                }
                for (year, month), count in counts.items()
            ]
        elif query.startswith("SELECT booking.booking_id, account.account_id"):
            bookings = sorted(
                self.database.bookings,
                key=lambda booking: booking["booking_id"],
                reverse=True,
            )[:6]
            self.rows = []
            for booking in bookings:
                account = self.database.accounts[booking["account_id"]]
                slot = self.database.slots[booking["slot_id"]]
                activity = next(
                    item
                    for item in self.database.activities
                    if item["activity_id"] == slot["activity_id"]
                )
                self.rows.append(
                    {
                        "booking_id": booking["booking_id"],
                        "account_id": account["account_id"],
                        "first_name": account["first_name"],
                        "last_name": account["last_name"],
                        "username": account["username"],
                        "role": account["role"],
                        "color": account["color"],
                        "slot_date": slot["slot_date"],
                        "start_time": self._mysql_time(slot["start_time"]),
                        "activity_name": activity["activity_name"],
                        "duration_minutes": activity["duration_minutes"],
                    }
                )
        elif query.startswith("SELECT first_name, last_name, username, email, role, color, password"):
            account = self.database.accounts.get(parameters[0])
            self.result = dict(account) if account else None
        elif query.startswith("SELECT account_id FROM accounts"):
            account_id, username, email = parameters
            self.result = next(
                (
                    {"account_id": account["account_id"]}
                    for account in self.database.accounts.values()
                    if account["account_id"] != account_id
                    and (account["username"] == username or account["email"] == email)
                ),
                None,
            )
        elif query.startswith("UPDATE accounts SET first_name"):
            first_name, last_name, username, email, color, account_id = parameters
            self.database.accounts[account_id].update(
                first_name=first_name,
                last_name=last_name,
                username=username,
                email=email,
                color=color,
            )
        elif query.startswith("UPDATE accounts SET password"):
            password, account_id = parameters
            self.database.accounts[account_id]["password"] = password
        else:
            raise AssertionError("Unexpected SQL: " + query)

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.rows

    @staticmethod
    def _mysql_time(value):
        return timedelta(
            hours=value.hour,
            minutes=value.minute,
            seconds=value.second,
            microseconds=value.microsecond,
        )


class DashboardSettingsTests(unittest.TestCase):
    def setUp(self):
        self.database = FakeDatabase()
        self.connection_patch = patch.object(
            application, "get_connection", side_effect=self.database.connect
        )
        self.connection_patch.start()
        self.addCleanup(self.connection_patch.stop)
        application.app.config.update(TESTING=True, SECRET_KEY="dashboard-test-secret")

    def admin_client(self):
        client = application.app.test_client()
        with client.session_transaction() as session:
            session.update(
                account_id=1,
                username="ada1",
                role="Admin",
                first_name="Ada",
                last_name="Admin",
                color="#123456",
            )
        return client

    def test_overview_uses_database_counts_and_booking_history(self):
        response = self.admin_client().get("/dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Hi, Ada", response.data)
        self.assertIn(b"Estimated monthly revenue", response.data)
        self.assertIn("£20".encode("utf-8"), response.data)
        self.assertIn(b"Bookings this month", response.data)
        self.assertIn(b">2</b>", response.data)
        self.assertIn(b"Activity types", response.data)
        self.assertIn(b">2</b>", response.data)
        self.assertIn(b"Recent bookings", response.data)
        self.assertIn(b"Yoga", response.data)
        self.assertIn(b"Mia Member", response.data)
        self.assertIn(b"/dashboard/export.csv", response.data)

    def test_dashboard_csv_exports_all_booking_rows_with_headers(self):
        self.database.accounts[2]["first_name"] = "=Mia"
        response = self.admin_client().get("/dashboard/export.csv")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/csv")
        self.assertIn(
            'attachment; filename="toka-fitness-bookings-',
            response.headers["Content-Disposition"],
        )

        rows = list(csv.reader(StringIO(response.get_data(as_text=True))))
        self.assertEqual(
            rows[0],
            [
                "Booking ID",
                "Account ID",
                "First name",
                "Last name",
                "Username",
                "Role",
                "Session date",
                "Start time",
                "Activity",
                "Duration (minutes)",
            ],
        )
        self.assertEqual(len(rows), len(self.database.bookings) + 1)
        self.assertEqual(rows[1][4], "miam2")
        self.assertEqual(rows[1][2], "'=Mia")
        self.assertEqual(rows[1][7], "12:00")
        self.assertEqual(rows[1][8], "Yoga")

    def test_members_cannot_download_dashboard_csv(self):
        client = application.app.test_client()
        with client.session_transaction() as session:
            session.update(account_id=2, username="miam2", role="Member")

        response = client.get("/dashboard/export.csv")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.location)

    def test_profile_settings_load_and_save_database_fields_without_changing_role(self):
        client = self.admin_client()
        response = client.get("/settings")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'value="ada1"', response.data)
        self.assertIn(b'value="ada@example.com"', response.data)
        self.assertIn(b'value="Admin" readonly', response.data)

        response = client.post(
            "/settings",
            data={
                "action": "save_profile",
                "first_name": "Adele",
                "last_name": "Admin",
                "username": "adele1",
                "email": "adele@example.com",
                "color": "#abcdef",
                "role": "User",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.database.accounts[1]["first_name"], "Adele")
        self.assertEqual(self.database.accounts[1]["username"], "adele1")
        self.assertEqual(self.database.accounts[1]["email"], "adele@example.com")
        self.assertEqual(self.database.accounts[1]["color"], "#abcdef")
        self.assertEqual(self.database.accounts[1]["role"], "Admin")

        with client.session_transaction() as session:
            self.assertEqual(session["username"], "adele1")
            self.assertEqual(session["color"], "#abcdef")

    def test_password_change_checks_current_password_and_confirmation(self):
        client = self.admin_client()
        response = client.post(
            "/settings",
            data={
                "action": "change_password",
                "current_password": "old-password",
                "new_password": "new-password",
                "confirm_password": "new-password",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            check_password_hash(
                self.database.accounts[1]["password"], "new-password"
            )
        )

        response = client.post(
            "/settings",
            data={
                "action": "change_password",
                "current_password": "wrong-password",
                "new_password": "another-password",
                "confirm_password": "another-password",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Current password is incorrect.", response.data)


if __name__ == "__main__":
    unittest.main()
