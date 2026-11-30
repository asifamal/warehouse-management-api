# Warehouse Management API

## Overview

This Django REST Framework application provides authentication, role-based user
management and warehouse operations for a 5x5 warehouse. A1 is the transfer
point; B1 through E5 and A2 through A5 are storage locations.

## Requirements

- Python 3.11 or 3.12
- pip and venv
- SQLite for local evaluation
- PostgreSQL is supported when `DATABASE_URL` is configured, but this
  environment has not verified a hosted PostgreSQL deployment

## Installation

```powershell
cd warehouse-api
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate --noinput
```

## Environment

Copy `.env.example` to `.env` for local development. The evaluator supplies
these variables directly.

Supported database variables:

- `SQLITE_PATH`: use this exact SQLite database file; it takes priority
- `DATABASE_URL`: hosted PostgreSQL connection string
- `SECRET_KEY`: required in production
- `DEBUG`: `True` or `False`
- `DJANGO_ALLOWED_HOSTS`: comma-separated allowed hosts
- `CORS_ALLOWED_ORIGINS`: comma-separated frontend origins

Demo setup variables:

- `EVAL_ADMIN_USERNAME`, `EVAL_ADMIN_PASSWORD`
- `EVAL_AUDITOR_USERNAME`, `EVAL_AUDITOR_PASSWORD`
- `EVAL_TECHNICIAN_USERNAME`, `EVAL_TECHNICIAN_PASSWORD`

Never commit real passwords.

## Seed Demo Data

```powershell
python manage.py seed_demo
```

The command is idempotent. It creates:

- 25 locations
- Reproducible sample pallets and a single shuttle
- Seven occupancy-history snapshots, including today
- Demo users with the roles supplied by the environment variables

Existing account passwords are preserved when their password environment
variable is unset. An explicitly configured password updates that account;
passwords must be distinct. Production seeding requires all three demo
passwords to be provided. Existing warehouse records are not deleted.

## Run the API

```powershell
python manage.py runserver 127.0.0.1:8000 --noreload
```

The public readiness check is `GET /health/`. It returns HTTP 200 only when the
database is reachable and migrations are applied; otherwise it returns a
generic HTTP 503 response.

## Authentication Endpoints

| Method | Route | Description |
|---|---|---|
| POST | `/api/auth/login/` | Login; returns access and refresh JWTs |
| POST | `/api/auth/refresh/` | Rotate a refresh token |
| POST | `/api/auth/logout/` | Blacklist a refresh token |
| GET | `/api/auth/me/` | Return the authenticated user |
| GET | `/api/users/` | List users; admin only |
| POST | `/api/users/` | Create a user; admin only |
| PATCH | `/api/users/<id>/` | Change role or active state; admin only |
| DELETE | `/api/users/<id>/` | Soft-deactivate a user; admin only |
| POST | `/api/users/<id>/set-password/` | Reset a password; admin only |

Send JWT access tokens using `Authorization: Bearer <access_token>`.

## Warehouse Endpoints

All endpoints below require authentication.

### Warehouse map

`GET /api/warehouse/map/`

Example success response:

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

### Shuttle

`GET /api/warehouse/shuttle/`

```json
{
  "identifier": "SH-001",
  "status": "idle",
  "battery_percentage": 82
}
```

### Dashboard

`GET /api/warehouse/dashboard/`

```json
{"capacity": 24, "occupied": 6, "free": 18}
```

### Dashboard history

`GET /api/warehouse/dashboard/history/`

```json
{
  "history": [
    {"date": "2026-11-29", "occupied": 6, "free": 18}
  ]
}
```

History contains up to the last seven snapshot rows in ascending date order.

### Load pallet

`POST /api/warehouse/pallets/load/`

Admin and technician roles only.

```json
{
  "pallet_number": "PAL-2001",
  "barcode": "BC-2001",
  "product_name": "Bearing Kit",
  "quantity": 12,
  "destination_location": "B3"
}
```

`destination_location`, `destination`, and `location_code` are accepted as
compatible destination field names. `destination_location` is recommended.

Successful response: HTTP 201. Errors use HTTP 400, 404 or 409 with
`{"error": "...", "code": "..."}`.

### Unload pallet

`POST /api/warehouse/pallets/unload/`

Admin and technician roles only.

```json
{"pallet_number": "PAL-2001"}
```

The `pallet_number`, `barcode`, `pallet_id`/`id`, or `pallet_identifier`
fields are accepted. The pallet record is preserved with `location = null`
and `unloaded_at` set.

## Permission Matrix

| API | Admin | Auditor | Technician |
|---|---|---|---|
| Warehouse map | Read | Read | Read |
| Shuttle | Read | Read | Read |
| Dashboard/history | Read | Read | Denied |
| Load pallet | Allowed | Denied | Allowed |
| Unload pallet | Allowed | Denied | Allowed |
| User management | Allowed | Denied | Denied |

Dashboard/history access is enforced by the API, not only hidden in the UI.
Admins cannot demote or deactivate their own account through the user
management API. Refresh requests reject inactive accounts, rotate refresh
tokens and blacklist the previous token. Load requests reject non-string or
blank identifiers and non-integer quantities instead of stringifying or
truncating them.

## Tests

```powershell
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```

The test suite uses Django's isolated test database and DRF's APIClient.
