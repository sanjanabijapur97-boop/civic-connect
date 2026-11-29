# Civic Connect

Civic Connect is an intelligent civic complaint management platform. Citizens submit complaints with an interactive map location and optional photo, administrators review complaints, assign departments, and authorize team accounts, and department staff update progress and record official resolution notes.

## Role & Account Policy

Civic Connect enforces a **one-email, one-account, one-role** policy:

- Every email address is normalized (trimmed and lowercased) and is unique across the entire `users` table.
- One email cannot be registered under multiple roles.
- **Citizen** accounts register publicly via `/register` and sign in via `/login`.
- **Administrator** and **Department Staff** accounts can submit registration requests via `/admin/register` and `/staff/register`, which remain `pending` until approved by an existing authorized Administrator.

## Technologies

- Python and Flask
- SQLite for `users`, `departments`, `complaints`, `assignments`, and `complaint_status_history`
- HTML, CSS, and vanilla JavaScript for the three dedicated role dashboards
- Leaflet.js + OpenStreetMap tiles + Browser Geolocation API for interactive complaint locations
- Chart.js for the administrator status overview chart

## Setup (Windows PowerShell)

From the project root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### Create the First Administrator Account

Public registration cannot directly grant administrator access. Create the very first administrator from your local terminal:

```powershell
python -m flask --app app create-admin
```

Follow the prompts for name, email, and password (minimum 10 characters). Once created, sign in at `/admin/login`.

Additional administrators and department staff can be:
1. **Requested** through `/admin/register` or `/staff/register` (pending approval), then **Approved** inside the Administrator Dashboard (`/admin`) under **Manage Pending Requests & Authorized Team**, or
2. **Created directly** by an already signed-in Administrator on `/admin`, or
3. **Provisioned via environment variables** at startup (`CIVIC_ADMIN_EMAIL` / `CIVIC_ADMIN_PASSWORD`, and `CIVIC_STAFF_<DEPARTMENT>_EMAIL` / `CIVIC_STAFF_<DEPARTMENT>_PASSWORD`).

## Run Locally

```powershell
.\.venv\Scripts\python.exe app.py
```

Open `http://127.0.0.1:5000`:
- `/` — Civic Connect welcome screen
- `/portals` — Choose Your Portal (Citizen, Administrator, Department Staff)
- `/login` and `/register` — Citizen login and registration
- `/admin/login` and `/admin/register` — Administrator login and access request
- `/staff/login` and `/staff/register` — Department Staff login and registration
- `/citizen`, `/citizen/complaints`, `/admin`, `/staff` — Role-protected dashboards

## Run Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
