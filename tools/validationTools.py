def clean_text(value):
    return " ".join(value.strip().split())

def validate_login(username, password):
    errors = []

    if not username:
        errors.append("Username cannot be empty.")

    if not password:
        errors.append("Password cannot be empty.")

    return errors