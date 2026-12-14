from flask import session, flash
from werkzeug.security import check_password_hash, generate_password_hash
from tools.sqlTools import get_connection
import pymysql


def sql_fetch(execution, values=(), fetch_type="all"):
    try:
        connection = get_connection()
        with connection.cursor() as cursor:
            cursor.execute(execution, values)

            if fetch_type == "all":
                return cursor.fetchall()
            if fetch_type == "one":
                return cursor.fetchone()
            flash("A database error occurred. Please try again.", "error")
            return None
    except pymysql.MySQLError:
        flash("A database error occurred. Please try again.", "error")
        return None
    finally:
        # in locals just incase it isn't active, as it would make the program attempt to close a never opened connection.
        if "connection" in locals():
            connection.close()

def authenticate_user(username, password):
    user = sql_fetch(
        "SELECT username, password, role FROM users WHERE username = %s",
        (username,),
        fetch_type="one",
    )
    if not user:
        return None

    stored_password = user["password"]
    if check_password_hash(stored_password, password):
        return user["role"]

    return None