# Warehouse Management API

Django REST Framework backend for the Warehouse Management System assessment.

## Requirements

- Python 3.11 is the locally verified runtime.
- Python 3.10 or later is required by the Django 5.2 dependency.
- pip and Python `venv`.
- SQLite for local evaluation.
- PostgreSQL is configurable through `DATABASE_URL`; an actual PostgreSQL
  service has not been used to verify this project.

## Setup

From the project directory:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate --noinput
```

On macOS/Linux, activate with:

```sh
source venv/bin/activate
```

The evaluator can run `python manage.py migrate --noinput` and then start the
API with:

```sh
python manage.py runserver 127.0.0.1:<port> --noreload
```

## Configuration

Copy `.env.example` to `.env` for local work. Shell variables override values
from `.env`. Never commit real passwords or keys.

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Django/JWT signing secret; set a unique value outside local development |
| `DEBUG` | Debug mode; default is `True` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names |
| `CORS_ALLOWED_ORIGINS` | Comma-separated browser origins permitted to call the API |
| `SQLITE_PATH` | SQLite file path; takes priority over `DATABASE_URL` |
| `DATABASE_URL` | Optional PostgreSQL connection URL, used when `SQLITE_PATH` is unset |
| `EVAL_ADMIN_USERNAME`, `EVAL_ADMIN_PASSWORD` | Admin demo user credentials for seed setup |
| `EVAL_AUDITOR_USERNAME`, `EVAL_AUDITOR_PASSWORD` | Auditor demo user credentials |
| `EVAL_TECHNICIAN_USERNAME`, `EVAL_TECHNICIAN_PASSWORD` | Technician demo user credentials |

### SQLite

If `SQLITE_PATH` is set, the API uses that exact SQLite file. Otherwise it uses
`db.sqlite3` in the API project root unless a `DATABASE_URL` is supplied.
SQLite is the database used by local automated tests.

### PostgreSQL

When `SQLITE_PATH` is not set and `DATABASE_URL` is set, `dj-database-url`
configures the connection and Django uses the installed PostgreSQL adapter.
The application constraints are written using Django database constraints,
but running migrations and concurrency behavior on PostgreSQL have not been
verified here. Treat PostgreSQL support as configured, not certified.

## Demo data

Set all six `EVAL_*` variables and run:

```powershell
python manage.py seed_demo
```

The assessment evaluator supplies these values. The command creates the grid,
sample pallets, `SH-001`, snapshots and demo roles on a fresh database. A
password must be configured to create a missing demo user; the command refuses
to create an account with an unknown random password. Passwords are validated
and hashed before storage. For an existing demo account, an unset password
variable leaves its current password unchanged. If a configured password
differs, the seed command updates that demo account to match the explicit
configuration and reports the change without printing the password. Re-running
with the same value does not rewrite the password hash.

The seed command preserves existing records and is intended to be repeatable.
On an already populated database it does not guarantee there is exactly one
shuttle or exactly the six sample pallets; it does not delete extra data.

## Start the API

```powershell
python manage.py runserver 127.0.0.1:8000 --noreload
```

Unauthenticated readiness endpoint: `GET /health/`, returns
`{"status":"ok"}`.

## Authentication

Use the access token as:

```text
Authorization: Bearer <access-token>
```

| Method | Path | Body / result |
|---|---|---|
| POST | `/api/auth/login/` | `{"username":"...","password":"..."}`; returns `access`, `refresh`, and `{id, username, role}` user |
| POST | `/api/auth/refresh/` | `{"refresh":"..."}`; returns `access` and `refresh` |
| POST | `/api/auth/logout/` | Authenticated; body `{"refresh":"..."}`; blacklists the token where valid |
| GET | `/api/auth/me/` | Returns user profile fields, excluding password |

Access tokens last 60 minutes and refresh tokens 7 days. The custom refresh
view currently returns the submitted refresh token unchanged; it does not
perform the rotation configured in settings.

## User management (Admin only)

| Method | Path | Behavior |
|---|---|---|
| GET | `/api/users/` | List safe user records |
| POST | `/api/users/` | Create using `username`, `email`, `password`, `role` |
| GET | `/api/users/<id>/` | Retrieve a safe user record |
| PATCH | `/api/users/<id>/` | Change `role` and/or boolean `is_active` |
| DELETE | `/api/users/<id>/` | Soft-deactivate; self-deactivation is rejected |
| POST | `/api/users/<id>/set-password/` | Set a validated password using `{"password":"..."}` |

Password hashes are not included in API responses.

## Warehouse endpoints

All warehouse read routes require authentication. The dashboard API currently
allows every authenticated role, although the frontend exposes the dashboard
navigation to Admin and Auditor only.

| Method | Path | Behavior |
|---|---|---|
| GET | `/api/warehouse/map/` | Locations with status and active pallet information |
| GET | `/api/warehouse/shuttle/` | First shuttle by database ID; 404 if none exists |
| GET | `/api/warehouse/dashboard/` | Current occupied/free counts and capacity 24 |
| GET | `/api/warehouse/dashboard/history/` | Up to seven snapshots in ascending date order |
| POST | `/api/warehouse/pallets/load/` | Admin/Technician only |
| POST | `/api/warehouse/pallets/unload/` | Admin/Technician only |

Example map fields:

```json
{
  "locations": [
    {
      "code": "A1",
      "row": 1,
      "column": "A",
      "location_type": "transfer",
      "occupied": false,
      "status": "transfer_point",
      "pallet": null
    }
  ],
  "capacity": 24,
  "occupied": 6,
  "free": 18
}
```

Occupied pallets expose `id`, `pallet_number`, `barcode`, `product_name`,
`quantity`, and `loaded_at`.

Load body:

```json
{
  "pallet_number": "PAL-2001",
  "barcode": "BC-2001",
  "product_name": "Bearing Kit",
  "quantity": 12,
  "destination_location": "B3"
}
```

Success is HTTP 201. `destination` and `location_code` are accepted as
alternate destination keys. The API rejects invalid fields/quantities,
duplicate pallet numbers/barcodes, missing destinations, A1 and occupied
storage locations.

Unload body:

```json
{"pallet_number": "PAL-2001"}
```

One of `pallet_identifier`, `pallet_number`, `barcode`, `pallet_id`, or `id`
may be supplied. Success is HTTP 200. Unloading clears the location and sets
`unloaded_at`; the record remains in the database.

Warehouse operation errors use `{"error":"...","code":"..."}` with HTTP 400,
404 or 409 as appropriate. Other DRF permission/authentication errors use DRF
responses.

## Roles

| Feature | Admin | Auditor | Technician |
|---|---|---|---|
| Warehouse map, shuttle, dashboard API | Read | Read | Read |
| Load/unload | Yes | No | Yes |
| User management | Yes | No | No |

The public health route is not protected by authentication.

## Tests

```powershell
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```

Latest verified local backend run: `python manage.py test` — 83 tests passed.
Re-run the commands to verify the current checkout.

## Troubleshooting

- **CORS/network error from UI:** confirm API `CORS_ALLOWED_ORIGINS` contains
  the exact UI origin, including `localhost` versus `127.0.0.1`.
- **401 from protected APIs:** login again and send the current access token
  in an Authorization Bearer header.
- **Empty map:** run migrations and `python manage.py seed_demo`.
- **Demo credentials do not work:** check that the matching
  `EVAL_<ROLE>_USERNAME` and `EVAL_<ROLE>_PASSWORD` are set in the shell or
  loaded `.env`. Re-run `seed_demo` to update that demo account to an explicitly
  configured password; without that password variable, an existing account's
  password is preserved.
- **PostgreSQL connection issue:** confirm `SQLITE_PATH` is unset and
  `DATABASE_URL` is valid; PostgreSQL operation has not been verified by this
  project run.
