# Toka-Fitness
20-Hour Practical Revision Project. Small fitness activity tracker from an empty folder.



### PowerShell Commands
Create a Python virtual environment:
```powershell
py -m venv .venv
```

Install the required packages:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Set the database connection details:
```powershell
$env:db_host = "localhost"
$env:DB_PORT = "3306"
$env:DB_NAME = "toka_fitness"
$env:DB_USER = "root"
$env:DB_PASSWORD = ""
```

Generate and set the Flask secret key:
```powershell
$packagingKey = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
$env:FLASK_SECRET_KEY = $packagingKey
```
