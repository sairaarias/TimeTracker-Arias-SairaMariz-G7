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

## Branching Strategy
| Branch | Purpose |
|---|---|
| `main` | Stable, production-ready code only |
| `develop` | Integration branch — merges from feature branches |
| `feature/attendance-clock-in-out` | Core attendance feature vertical slice |
| `feature/docs-and-tests` | PD2 completion report and additional tests |

---

## Running Tests
```bash
python manage.py test
```
Runs 39 automated tests across the `accounts` and `attendance` apps covering registration, login, role access control, user profile, clock-in/out CRUD, audit logging, ownership enforcement, and input validation.

---

## Project Structure
```
TimeTracker-Arias-SairaMariz-G7/
├── accounts/           # CustomUser model, auth views, role dashboards, profile
├── attendance/         # WorkShift, AttendanceRecord, AttendanceAuditLog, clock-in/out views
├── templates/
│   ├── base.html
│   ├── home.html
│   ├── accounts/       # login, register, dashboards, profile templates
│   └── attendance/     # attendance list, detail, edit, delete templates
├── static/css/
├── docs/               # PD2 Completion Report PDF
├── manage.py
├── requirements.txt
└── .env.example
```

---

## IM2 Project Information
- **System:** TimeTracker – Smart Attendance and Time Logging System
- **Student:** Arias, Saira Mariz C.
- **Section:** G7
- **Course:** IT317 – Project Development
- **Repository:** [TimeTracker-Arias-SairaMariz-G7](https://github.com/sairaarias/TimeTracker-Arias-SairaMariz-G7)
