# TimeTracker – Smart Attendance & Time Logging System

**TimeTracker** is a full-stack Django web application designed to digitize attendance and time logging for teachers and employees in schools and small organizations. It replaces manual paper logbooks, DTRs, and inaccurate punch cards with a tamper-aware digital attendance system that eliminates buddy-punching and automates hours computation.

## Technology Stack
- **Backend & Frontend:** Full Stack Django 6.1 (Python 3.15) with Django Templates
- **Styling:** Bootstrap 5.3, Bootstrap Icons, Custom CSS
- **Database:** PostgreSQL / Supabase (configured via `dj-database-url` and `psycopg`)
- **Authentication:** Django Built-in Authentication with Custom User Model (`CustomUser`)

---

## Core Feature – Attendance Clock-In / Clock-Out (Project Development 2)

The core feature of TimeTracker is **digital attendance logging**: employees clock in and out through the web UI, the system records exact timestamps, computes total hours rendered, determines punctuality against a configurable work shift, and maintains a full audit trail of all clock events.

### Feature Capabilities
| Capability | Details |
|---|---|
| **Clock In** | Employee selects a work shift, work mode (On-Site / Remote / Official Business), and optional notes. The system records the exact server-side timestamp and automatically sets the status to **On Time** or **Late** based on shift grace period. |
| **Clock Out** | Employee submits a clock-out form; total hours are computed and stored in decimal format. |
| **My Attendance Log** | Full filterable/searchable list of personal records (by status, date range, keyword). |
| **Record Detail & Audit Trail** | View clock-in time, clock-out time, total hours, work mode, shift, and a chronological audit log of all events. |
| **Edit Record** | Employee can update work mode and notes on any unverified record. |
| **Delete Record** | Employee can delete their own unverified record (with confirmation page). |
| **Admin Oversight** | Admin dashboard shows live counts: total employees, present today, still on shift. |
| **Role-Based Access** | Only `EMPLOYEE` role users can access clock-in/out endpoints. Admins can read all records. |
| **One Record Per Day** | Database-level `UniqueConstraint` prevents duplicate daily records. |

### Models (ERD)
```
CustomUser (accounts)
    └─< AttendanceRecord (attendance)
            ├─> WorkShift (attendance)
            ├─> AttendanceAuditLog (attendance)
            └─> verified_by → CustomUser
```

---

## Standard Features (Project Development 1)

### 1. Account Registration
- Required fields, unique username, unique and valid email, matching password confirmation.
- Password hashing using Django's built-in PBKDF2SHA256.
- Role assignment (Administrator or Employee).
- Success and error feedback via the Django messages framework.

### 2. Login / Logout
- Supports username **and** email login.
- Safe logout terminating active sessions.
- View protection with `@login_required`.

### 3. Role-Based User Dashboards
- **Admin Dashboard** (`/accounts/dashboard/admin/`): live attendance counts, recent records table, quick actions.
- **Employee Dashboard** (`/accounts/dashboard/employee/`): functional clock-in/out terminal with live clock, today's status, and recent log.
- `@role_required` decorator prevents cross-role URL access.

### 4. User Profile
- View (`/accounts/profile/`) and edit (`/accounts/profile/edit/`) personal details and profile photo.
- Strict ownership: users can only view and edit their own profile.

---

## Getting Started

### 1. Clone the Repository
```bash
git clone https://github.com/sairaarias/TimeTracker-Arias-SairaMariz-G7.git
cd TimeTracker-Arias-SairaMariz-G7
```

### 2. Set Up Virtual Environment
```bash
# Windows
python -m venv venv
.\venv\Scripts\activate

# macOS / Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env   # or: copy .env.example .env  (Windows)
```
Update your database in `.env`:
```env
SECRET_KEY=your-django-secret-key-here
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
DATABASE_URL=postgresql://postgres:[PASSWORD]@[HOST]:5432/postgres
```
> Leave `DATABASE_URL` blank or unset to use the SQLite fallback for local development.

### 5. Run Migrations & Create Superuser
```bash
python manage.py makemigrations
python manage.py migrate
python manage.py createsuperuser
```
> Migrations automatically seed 3 default work shifts (Regular Office, Faculty Morning, Mid-Day Support).

### 6. Run the Development Server
```bash
python manage.py runserver
```
Visit `http://127.0.0.1:8000/` in your browser.

---

## Hardening & Reliability (Project Development 3)

The existing **Attendance Clock-In / Clock-Out** core feature and **Standard Features** have been hardened for production reliability, security, and data integrity:

- **Validation & Error Handling:** Server-side validation across all core and account forms (`ClockInForm`, `ClockOutForm`, `EmployeeAttendanceUpdateForm`, `AttendanceFilterForm`, `RegistrationForm`, `UserProfileUpdateForm`); graceful handling of malformed query parameters and non-existent IDs (`get_object_or_404`); custom branded `403.html`, `404.html`, and standalone `500.html` error pages with `DEBUG` controlled via `.env` (safe-by-default `False`).
- **Security & Access Control:** `@login_required` and view-level role checks (`@employee_required`, `@admin_required`); strict ownership enforcement returning **HTTP 403 Forbidden** on cross-user record URL tampering (IDOR protection); CSRF-protected `@require_POST` on all state-changing actions (`clock_in`, `clock_out`, `logout`, `edit`, `delete`); open-redirect validation on login `next` parameter; Django ORM only with zero raw SQL or `|safe` on user input.
- **Data Integrity & Database:** Field validators and database-level `UniqueConstraint` and `CheckConstraint` rules (`0003_hardening_constraints`); deliberate ForeignKey `on_delete` policies (`CASCADE`, `PROTECT`, `SET_NULL`); `transaction.atomic()` + `select_for_update()` on multi-step attendance + audit log writes; PRG redirects after POST; `select_related` and single-query aggregates on list pages; confirmation screen before deletion.

---

## Branching Strategy
| Branch | Purpose |
|---|---|
| `main` | Stable, production-ready code only (no direct commits) |
| `develop` | Integration branch — merges from work branches via Pull Requests |
| `feature/attendance-clock-in-out` | PD2 core attendance feature vertical slice |
| `feature/docs-and-tests` | PD2 completion report and initial test suite |
| `feature/render-deployment` | Render deployment configuration (Gunicorn, WhiteNoise, `build.sh`) |
| `fix/pd3-validation-and-error-pages` | PD3 custom 403/404/500 error pages, form validation, and filter crash fixes |
| `hardening/security-and-data-integrity` | PD3 HTTP 403 IDOR, POST-only mutations, `transaction.atomic()`, `PROTECT` FK, and DB check constraints |
| `test/pd3-hardening-tests` | PD3 automated hardening test suite and README test documentation |
| `hardening/pd3-report-and-docs` | PD3 Hardening Report PDF (`docs/TimeTracker-Arias-SairaMariz-G7-PD3.pdf`) |

---

## Running Tests

Activate your virtual environment and run the full Django test suite:

```bash
python manage.py test
```

For detailed per-test output:

```bash
python manage.py test -v 2
```

To run tests for a specific app:

```bash
python manage.py test attendance
python manage.py test accounts
```

The test suite runs **75 automated tests** across `accounts` (20 tests) and `attendance` (55 tests) covering:
- Valid and invalid input handling on every core and account form
- Business rules (one record per day, active shift checks, temporal bounds, verified record locks, date range filters)
- Authentication (`@login_required`) and role-based access control (`@admin_required`, `@employee_required`)
- Cross-user record access blocking (IDOR protection returning HTTP 403 on detail, edit, and delete)
- POST-only enforcement (`405 Method Not Allowed` on GET), CSRF verification, and open-redirect protection
- Custom 404 and 500 error pages (`DEBUG=False`) and `get_object_or_404`
- Atomic transaction rollbacks (`transaction.atomic()`), `PROTECT` / `CASCADE` ForeignKey behavior, and database `CheckConstraint` / `UniqueConstraint` enforcement

---

## Project Structure
```
TimeTracker-Arias-SairaMariz-G7/
├── accounts/           # CustomUser model, auth views, role dashboards, profile
├── attendance/         # WorkShift, AttendanceRecord, AttendanceAuditLog, clock-in/out views
├── timetracker_project/# Settings, URLs, WSGI/ASGI, custom 403/404/500 handlers
├── templates/
│   ├── base.html
│   ├── home.html
│   ├── 403.html        # Custom Access Denied error page
│   ├── 404.html        # Custom Page Not Found error page
│   ├── 500.html        # Standalone Internal Server Error page
│   ├── accounts/       # login, register, dashboards, profile templates
│   └── attendance/     # clock, leave_requests, attendance list, detail, edit, delete templates
├── static/css/
├── docs/               # PD2, PD3, and Final SRS PDFs
├── build.sh            # Render deployment build script
├── manage.py
├── requirements.txt
└── .env.example
```

---

## Deployment & Live Access

- **Deployment Link:** `https://<your-render-service>.onrender.com` *(update with your live Render URL after service creation)*
- **GitHub Repository:** `https://github.com/sairaarias/TimeTracker-Arias-SairaMariz-G7`

### Test Accounts (Demo Credentials)

| Role | Username | Email | Password | Department |
|---|---|---|---|---|
| **Administrator** | `hr_admin` | `hr_admin@timetracker.edu` | `Password123!` | `HR` |
| **Employee (Staff)** | `hr_staff` | `hr_staff@timetracker.edu` | `Password123!` | `HR` |
| **Employee (Staff)** | `math_staff` | `math_staff@timetracker.edu` | `Password123!` | `Mathematics` |

### Deployment Steps (Render + Supabase PostgreSQL)

1. **Create Supabase PostgreSQL Database:**
   - Create a new project in [Supabase](https://supabase.com/).
   - Copy the PostgreSQL connection string (Transaction Pooler or Direct URI with `?sslmode=require`).
2. **Create Render Web Service:**
   - Connect the public GitHub repository (`sairaarias/TimeTracker-Arias-SairaMariz-G7`) and set the branch to `main`.
   - **Runtime:** Python 3
   - **Build Command:** `./build.sh` (installs dependencies, runs `collectstatic --noinput`, applies `migrate`, and runs `seed_demo_data`).
   - **Start Command:** `gunicorn timetracker_project.wsgi:application`
3. **Configure Environment Variables on Render:**
   - `DEBUG=False`
   - `SECRET_KEY=<strong-random-secret-key>`
   - `DATABASE_URL=<supabase-postgresql-connection-string>`
   - `ALLOWED_HOSTS=.onrender.com` (Render also injects `RENDER_EXTERNAL_HOSTNAME`)
   - `CSRF_TRUSTED_ORIGINS=https://<your-render-service>.onrender.com`
4. **Verify Live Deployment:**
   - Open the HTTPS deployment URL in an incognito window, test invalid URLs to confirm the custom `404.html` page renders, and test login + Clock In/Out + Leave + Department-Filtered Admin Panel with the demo accounts above.

---

## IM2 Project Information
- **System:** TimeTracker – Smart Attendance and Time Logging System
- **Student:** Arias, Saira Mariz C.
- **Section:** G7
- **Course:** IT317 – Project Development
- **Repository:** [TimeTracker-Arias-SairaMariz-G7](https://github.com/sairaarias/TimeTracker-Arias-SairaMariz-G7)
