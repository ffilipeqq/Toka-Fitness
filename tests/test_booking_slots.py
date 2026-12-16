import os
import unittest
from datetime import date, time, timedelta
from unittest.mock import patch

os.environ.setdefault("FLASK_SECRET_KEY", "booking-test-secret")

import pymysql

import app as application


class FakeDatabase:
    def __init__(self):
        self.activities = [
            {"activity_id": 1, "activity_name": "Yoga", "duration_minutes": 45}
        ]
        self.slots = {}
        self.bookings = []
        self.next_activity_id = 2
        self.next_slot_id = 10
        self.fail_null_activity_insert = False
        self.rollbacks = 0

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
        self.database.rollbacks += 1

    def close(self):
        pass


class FakeCursor:
    def __init__(self, database):
        self.database = database
        self.result = None
        self.rows = []
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, parameters=()):
        query = " ".join(query.split())
        self.result = None
        self.rows = []
        self.rowcount = 0

        if query.startswith("SELECT activity_id FROM activities WHERE activity_name"):
            self.result = next(
                (
                    activity
                    for activity in self.database.activities
                    if activity["activity_name"].lower() == parameters[0].lower()
                ),
                None,
            )
        elif query.startswith("INSERT INTO activities"):
            name, duration = parameters
            self.database.activities.append(
                {
                    "activity_id": self.database.next_activity_id,
                    "activity_name": name,
                    "duration_minutes": duration,
                }
            )
            self.database.next_activity_id += 1
        elif query.startswith("SELECT slot_date, start_time FROM activity_slots"):
            self.rows = [
                {
                    "slot_date": slot["slot_date"],
                    "start_time": self._mysql_time(slot["start_time"]),
                }
                for slot in self.database.slots.values()
                if parameters[0] <= slot["slot_date"] <= parameters[1]
            ]
        elif query.startswith("SELECT account_id FROM accounts"):
            self.result = {"account_id": 5}
        elif query.startswith("SELECT activity_id FROM activities WHERE activity_id"):
            self.result = next(
                (
                    {"activity_id": activity["activity_id"]}
                    for activity in self.database.activities
                    if activity["activity_id"] == parameters[0]
                ),
                None,
            )
        elif query.startswith("SELECT slot_id, activity_id FROM activity_slots"):
            slot = self.database.slots.get(parameters[0])
            if slot and slot["slot_date"] == parameters[1]:
                self.result = {
                    "slot_id": parameters[0],
                    "activity_id": slot["activity_id"],
                }
        elif query.startswith("SELECT booking_id FROM bookings WHERE slot_id"):
            self.result = next(
                (
                    {"booking_id": booking["booking_id"]}
                    for booking in self.database.bookings
                    if booking["slot_id"] == parameters[0]
                ),
                None,
            )
        elif query.startswith("UPDATE activity_slots SET activity_id"):
            slot = self.database.slots[parameters[1]]
            if slot["activity_id"] is None:
                slot["activity_id"] = parameters[0]
                self.rowcount = 1
        elif query.startswith("INSERT INTO bookings"):
            self.database.bookings.append(
                {
                    "booking_id": len(self.database.bookings) + 1,
                    "account_id": parameters[0],
                    "slot_id": parameters[1],
                }
            )
        elif query.startswith("SELECT activity_id, activity_name, duration_minutes"):
            self.rows = self.database.activities
        elif query.startswith("SELECT s.slot_id"):
            self.rows = [
                dict(
                    slot,
                    slot_id=slot_id,
                    activity_name=self._activity_name(slot["activity_id"]),
                    start_time=self._mysql_time(slot["start_time"]),
                )
                for slot_id, slot in self.database.slots.items()
                if slot["slot_date"] > date.today()
                and not self._is_booked(slot_id)
            ]
        elif query.startswith("SELECT b.booking_id, a.username"):
            self.rows = [
                {
                    "booking_id": booking["booking_id"],
                    "username": "member",
                    "first_name": "Mia",
                    "last_name": "Member",
                    "activity_name": self._activity_name(
                        self.database.slots[booking["slot_id"]]["activity_id"]
                    ),
                    "slot_date": self.database.slots[booking["slot_id"]]["slot_date"],
                    "start_time": self._mysql_time(
                        self.database.slots[booking["slot_id"]]["start_time"]
                    ),
                }
                for booking in self.database.bookings
                if self.database.slots[booking["slot_id"]]["slot_date"] > date.today()
            ]
        else:
            raise AssertionError("Unexpected SQL: " + query)

    def executemany(self, query, values):
        query = " ".join(query.split())
        if self.database.fail_null_activity_insert:
            raise pymysql.err.IntegrityError(
                1048, "Column 'activity_id' cannot be null"
            )

        assert "VALUES (NULL, %s, %s)" in query
        for selected_date, selected_time in values:
            while self.database.next_slot_id in self.database.slots:
                self.database.next_slot_id += 1
            self.database.slots[self.database.next_slot_id] = {
                "activity_id": None,
                "slot_date": selected_date,
                "start_time": selected_time,
            }
            self.database.next_slot_id += 1

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.rows

    def _activity_name(self, activity_id):
        return next(
            (
                activity["activity_name"]
                for activity in self.database.activities
                if activity["activity_id"] == activity_id
            ),
            "Unassigned time slot",
        )

    @staticmethod
    def _mysql_time(value):
        return timedelta(
            hours=value.hour,
            minutes=value.minute,
            seconds=value.second,
            microseconds=value.microsecond,
        )

    def _is_booked(self, slot_id):
        return any(
            booking["slot_id"] == slot_id
            for booking in self.database.bookings
        )


class BookingSlotTests(unittest.TestCase):
    def setUp(self):
        self.database = FakeDatabase()
        self.connection_patch = patch.object(
            application, "get_connection", side_effect=self.database.connect
        )
        self.connection_patch.start()
        self.addCleanup(self.connection_patch.stop)
        application.app.config.update(TESTING=True, SECRET_KEY="booking-test-secret")

    def staff_client(self):
        client = application.app.test_client()
        with client.session_transaction() as session:
            session.update(
                account_id=1,
                username="staff",
                role="Staff",
                first_name="Sam",
                last_name="Staff",
                color="#123456",
            )
        return client

    def test_schedule_is_created_once_and_booking_assigns_activity(self):
        client = self.staff_client()
        expected_dates = [
            date.today() + timedelta(days=offset)
            for offset in range(1, application.SLOT_GENERATION_HORIZON_DAYS + 1)
            if (date.today() + timedelta(days=offset)).weekday()
            in application.SLOT_GENERATION_DAYS
        ]
        expected_slots = {
            (selected_date, start_time)
            for selected_date in expected_dates
            for start_time in application.SLOT_GENERATION_TIMES
        }

        response = client.get("/bookings/staff")
        self.assertEqual(response.status_code, 200)
        self.assertLess(
            response.data.index(b'id="booking-date"'),
            response.data.index(b'id="booking-slot"'),
        )
        self.assertLess(
            response.data.index(b'id="booking-slot"'),
            response.data.index(b'id="booking-activity"'),
        )
        self.assertEqual(
            {
                (slot["slot_date"], slot["start_time"])
                for slot in self.database.slots.values()
            },
            expected_slots,
        )
        self.assertNotIn(b"Create time slots", response.data)

        generated_slot_count = len(self.database.slots)
        response = client.get("/bookings/staff")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.database.slots), generated_slot_count)

        response = client.post(
            "/bookings/staff",
            data={
                "action": "create_activity",
                "activity_name": "Pilates",
                "duration_minutes": "30",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Activity created successfully.", response.data)
        self.assertTrue(
            all(slot["activity_id"] is None for slot in self.database.slots.values())
        )
        self.assertIn(b'data-activity-id=""', response.data)

        slot_id = min(self.database.slots)
        selected_slot_date = self.database.slots[slot_id]["slot_date"]
        response = client.post(
            "/bookings/staff",
            data={
                "action": "create_booking",
                "username": "member",
                "activity_id": "2",
                "slot_date": selected_slot_date.isoformat(),
                "slot_id": str(slot_id),
            },
            follow_redirects=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Booking created successfully.", response.data)
        self.assertEqual(self.database.slots[slot_id]["activity_id"], 2)
        self.assertEqual(
            self.database.bookings,
            [{"booking_id": 1, "account_id": 5, "slot_id": slot_id}],
        )

    def test_missing_nullable_column_migration_is_reported(self):
        self.database.fail_null_activity_insert = True
        client = self.staff_client()
        response = client.get("/bookings/staff")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"database still requires an activity", response.data)
        self.assertIn(b"migrations/20261216_allow_unassigned_activity_slots.sql", response.data)
        self.assertIn(b'role="alert"', response.data)
        self.assertEqual(self.database.rollbacks, 1)

    def test_existing_activity_slots_only_accept_the_matching_activity(self):
        selected_date = date.today() + timedelta(days=2)
        self.database.activities.append(
            {"activity_id": 2, "activity_name": "Pilates", "duration_minutes": 30}
        )
        self.database.slots[20] = {
            "activity_id": 1,
            "slot_date": selected_date,
            "start_time": time(9, 0),
        }
        client = self.staff_client()

        response = client.post(
            "/bookings/staff",
            data={
                "action": "create_booking",
                "username": "member",
                "activity_id": "1",
                "slot_date": selected_date.isoformat(),
                "slot_id": "20",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Booking created successfully.", response.data)

        response = client.post(
            "/bookings/staff",
            data={
                "action": "create_booking",
                "username": "member",
                "activity_id": "2",
                "slot_date": selected_date.isoformat(),
                "slot_id": "20",
            },
        )

        self.assertIn(b"assigned to a different activity", response.data)
        self.assertEqual(len(self.database.bookings), 1)

    def test_members_cannot_create_activities(self):
        client = application.app.test_client()
        with client.session_transaction() as session:
            session.update(
                account_id=4,
                username="member",
                role="Member",
                first_name="Mia",
                last_name="Member",
                color="#654321",
            )

        response = client.post("/bookings", data={"action": "create_activity"})
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
