# LoanDesk - Loan Sales & Call Centre CRM

A CRM for a company that sits between customers and banks. Each morning the admin hands out
leads, employees work towards 100 calls a day, and interested customers move through
documents, bank submission, approval, disbursal and closure.

## Technology stack
- Python 3.13, Django 5.2 (server-rendered templates)
- HTML, CSS and a little vanilla JavaScript
- SQLite for local use, PostgreSQL in production
- openpyxl (Excel upload), WhiteNoise, Gunicorn

## Run locally
```bash
python -m venv venv
venv\Scripts\activate          # Windows   (Linux/macOS: source venv/bin/activate)
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```
Open http://127.0.0.1:8000/

## Test credentials
| Role  | Username | Password  |
|-------|----------|-----------|
| Admin | admin    | Admin@123 |
| Staff | staff1 (to staff20) | Staff@123 |

## URLs
| Page | Path |
|------|------|
| Sign in | `/login/` |
| Admin portal | `/panel/` |
| Staff portal | `/staff/` |
| Mobile admin portal | `/m/` |
| Mobile admin in a phone frame (for desktop testing) | `/mobile-preview/` |

## Features
**Admin:** dashboard, lead management, CSV/Excel bulk upload, lead distribution and
reassignment, employee accounts and roles, daily targets, customers and follow-ups, document
verification, banks and schemes, application tracking, approval/disbursal/closure, reports
with CSV export.

**Staff:** assigned leads, "call next lead" queue, daily target progress, call status and
remarks, interested / not interested, follow-up scheduling, document upload and tracking,
application follow-ups, personal performance.

## Project structure
```
config/     settings and root URLs
accounts/   custom user with roles, login, access control, private file serving
leads/      Lead, CallLog, FollowUp; import, distribution, call rules; statistics
loans/      Bank, LoanScheme, Document, LoanApplication; loan workflow rules
portal/     admin views (shared by desktop and mobile)
staff/      call centre staff views
templates/  layouts/desktop.html and layouts/mobile.html wrap the same pages
```

## Database design
- `User` (role, phone, daily_target)
- `Lead` -> assigned `User`; one record follows the customer from lead to disbursal
- `CallLog`, `FollowUp` -> `Lead`, `User`
- `Document` -> `Lead` (pending / verified / rejected)
- `Bank` -> `LoanScheme` -> `LoanApplication` <- `Lead`
- `ApplicationUpdate` -> `LoanApplication` (history trail)

## Key rules
- Loan flow: draft -> submitted -> under review -> approved -> disbursed -> closed
  (rejection possible before disbursal).
- An application cannot go to the bank until Aadhaar, PAN, income proof and bank statement
  are verified.
- Only admins approve, reject, disburse or close.
- Staff can see only their own leads and documents. Uploaded files are never public.
- Distribution tops each employee's un-called queue up to the chosen number.

## Mobile UI approach
The admin views are mounted twice (`/panel/` and `/m/`) using Django URL namespaces. The
`/m/` routes use an app-style layout with a top bar, bottom tabs and card lists, so every
admin feature works on mobile without duplicated logic.

## Deploy on Render (free)
1. Push this folder to a public GitHub repository.
2. On render.com choose **New > Blueprint** and select the repository.
3. Apply. `render.yaml` creates the web service and database and loads the demo data.

To reload fresh demo data, set the environment variable `RESEED=True`, redeploy, then remove it.

## Tests
```bash
python manage.py test
```

## Known limitations
- On Render's free plan the service sleeps when idle, so the first visit is slow.
- Files uploaded on the free plan are lost on restart; real use needs object storage (e.g. S3).
- Calls are logged by the employee; there is no telephony integration.
