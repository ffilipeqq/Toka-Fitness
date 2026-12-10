from flask import Flask, render_template

app = Flask(__name__)

# User

@app.route("/dashboard")
def dashboard():
    return render_template("user/dashboard.html")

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

@app.route("/manage_accounts")
def manage_accounts():
    return render_template("staff/manage_accounts.html")

# Run

if __name__ == "__main__":
    app.run(debug=True)