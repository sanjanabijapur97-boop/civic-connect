# civic-connect
CivicTrack is an intelligent civic complaint management platform that enables citizens to report public issues, track complaint status, and connect with the appropriate departments. It provides complaint ID generation, department assignment, status updates, and analytics to improve transparency, accountability, and efficient complaint resolution.

## Administrator and department sign-in

Administrator and department accounts must exist in SQLite before they can sign in. The development seed accounts are:

- Administrator: `admin@civicconnect.local` / `Admin@123`
- Department staff: `staff.<department>@civicconnect.local` / `Staff@123` (for example, `staff.water@civicconnect.local`)

For a deployment, set account values in the environment before starting the app. These settings provision accounts during database initialization; public staff registration remains disabled.

- Administrator: `CIVIC_ADMIN_EMAIL`, `CIVIC_ADMIN_PASSWORD`
- Staff: `CIVIC_STAFF_WATER_EMAIL`, `CIVIC_STAFF_WATER_PASSWORD`, `CIVIC_STAFF_SANITATION_EMAIL`, `CIVIC_STAFF_SANITATION_PASSWORD`, `CIVIC_STAFF_ELECTRICITY_EMAIL`, `CIVIC_STAFF_ELECTRICITY_PASSWORD`, `CIVIC_STAFF_PUBLIC_TRANSPORT_EMAIL`, `CIVIC_STAFF_PUBLIC_TRANSPORT_PASSWORD`, `CIVIC_STAFF_OTHER_EMAIL`, `CIVIC_STAFF_OTHER_PASSWORD`

Restart the app after setting the environment. Provisioned addresses must be unique and must use the matching role's login page.
