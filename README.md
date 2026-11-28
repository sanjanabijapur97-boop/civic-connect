# Civic Connect

Civic Connect is a Flask web application for reporting and resolving civic issues. Citizens submit complaints with a location and optional photo, administrators review and assign them, and department staff record progress and resolution. The citizen dashboard displays the latest status and the complaint's status history.

## Technologies

- Python and Flask
- SQLite for users, departments, complaints, assignments, and status history
- HTML, CSS, and vanilla JavaScript for the responsive role dashboards
- Leaflet and OpenStreetMap tiles for complaint locations
- Chart.js for the optional administrator status chart

The frontend libraries load from their CDNs. The complaint workflow and dashboard counts are stored in SQLite; the map and chart are presentation features.

## Requirements

- Python 3.9 or newer
- Internet access in the browser for Leaflet/OpenStreetMap and Chart.js CDN assets

## Setup (Windows PowerShell)

From the project root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

The app creates `instance/civic_connect.db` and the upload folder on startup. Citizen accounts can be created through the Register page. No administrator or staff passwords are built into the application.

### Create the first administrator

Create the first admin from the local project directory:

```powershell
python -m flask --app app create-admin
```

The command asks for the admin's name, email, and a password (entered without echoing it). It refuses to create an administrator if one already exists and refuses email addresses already used by another role. The password is stored as a hash. This is a local, one-time setup command; there is no public administrator registration page.

Sign in at `/admin/login` using the email and password entered in the command.

### Create department staff

An administrator signs in at `/admin/login`, then uses **Create Department Staff Account** on the Administrator Dashboard. Enter the staff member's name, work email, department, and password. The account is saved in SQLite with the `staff` role and selected department; its password is stored as a hash. The staff member signs in at `/staff/login` using the email and password set by the administrator.

The environment variables below can also provision or update role-account credentials during startup. Keep the values private and out of Git. Existing users and complaint data are preserved.

Generate a random session key and set it in the current PowerShell session:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
$env:SECRET_KEY = "paste-the-generated-value-here"
$env:CIVIC_ADMIN_EMAIL = "admin@example.gov"
$env:CIVIC_ADMIN_PASSWORD = "set-a-unique-password"
$env:CIVIC_STAFF_WATER_EMAIL = "water-team@example.gov"
$env:CIVIC_STAFF_WATER_PASSWORD = "set-a-different-unique-password"
```

Set a matching email and password pair for each staff department you need:

- `CIVIC_STAFF_PUBLIC_TRANSPORT_EMAIL` and `CIVIC_STAFF_PUBLIC_TRANSPORT_PASSWORD`
- `CIVIC_STAFF_SANITATION_EMAIL` and `CIVIC_STAFF_SANITATION_PASSWORD`
- `CIVIC_STAFF_ELECTRICITY_EMAIL` and `CIVIC_STAFF_ELECTRICITY_PASSWORD`
- `CIVIC_STAFF_WATER_EMAIL` and `CIVIC_STAFF_WATER_PASSWORD`
- `CIVIC_STAFF_OTHER_EMAIL` and `CIVIC_STAFF_OTHER_PASSWORD`

Accounts are added to SQLite on startup. If an address is already assigned to an account with another role or department, startup reports a configuration error.

## Run locally

With the virtual environment active and account variables set:

```powershell
python app.py
```

Open `http://127.0.0.1:5000`. `python app.py` uses Flask's development server and debug mode; use a production WSGI server and production configuration when deploying.

## Run tests

Tests use isolated temporary SQLite databases and test-only accounts:

```powershell
python -m unittest discover -s tests -v
```

## Main routes

- `/register` and `/login` - citizen registration and sign-in
- `/admin/login` - administrator sign-in
- `/staff/login` - department staff sign-in
- `/citizen` and `/citizen/complaints` - citizen dashboard and tracking
- `/admin` - complaint review and department assignment
- `/staff` - assigned work and resolution

Role-specific APIs enforce access to complaint details and uploaded photos. Uploaded images are limited to PNG, JPEG, or WebP, checked for size and file signature, and served only to authorized users.
