# Warehouse Management API

Django REST Framework backend for the warehouse management assessment.

## Requirements

- Python 3.11 or 3.12
- pip and virtual environments
- SQLite for local evaluation

PostgreSQL configuration is present for hosted deployments, but a hosted
PostgreSQL instance was not available for verification.

## Setup

```powershell
cd warehouse-api
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate --noinput
```

Copy `.env.example` to `.env` for local development. Do not commit real secrets
or hosted passwords.

Environment variables include `SECRET_KEY`, `DEBUG`,
`DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `SQLITE_PATH`,
`DATABASE_URL`, and the six `EVAL_*` username/password variables documented in
`.env.example`.

`SQLITE_PATH` takes priority over `DATABASE_URL`.

## Seed data

```powershell
python manage.py seed_demo
```

This idempotent command creates or preserves:

- 25 locations, with A1 as the transfer point
- A single shuttle
- Reproducible sample pallets
- Seven occupancy snapshots including today
- Demo users for admin, auditor and technician roles

Existing pallets and passwords are not deleted or reset by the command.

## Run

```powershell
python manage.py runserver 127.0.0.1:8000 --noreload
```

Public readiness endpoint: `GET /health/`

## Authentication

JWT access tokens are sent as `Authorization: Bearer <access_token>`.

- `POST /api/auth/login/`
- `POST /api/auth/refresh/`
- `POST /api/auth/logout/`
- `GET /api/auth/me/`

## User management

Admin only:

- `GET /api/users/`
- `POST /api/users/`
- `GET /api/users/<id>/`
- `PATCH /api/users/<id>/`
- `DELETE /api/users/<id>/`
- `POST /api/users/<id>/set-password/`

## Warehouse endpoints

All warehouse endpoints require authentication.

### Read endpoints

- `GET /api/warehouse/map/`
- `GET /api/warehouse/shuttle/`
- `GET /api/warehouse/dashboard/`
- `GET /api/warehouse/dashboard/history/`

Map response fields include `locations`, `capacity`, `occupied` and `free`.
Each location includes `code`, `row`, `column`, `location_type`, `occupied`,
`status` and `pallet`.

Shuttle response fields are `identifier`, `status` and
`battery_percentage`.

Dashboard response fields are `capacity`, `occupied` and `free`.

History response fields are `history`; each row has `date`, `occupied` and
`free`.

### Load

Admin or technician only:

`POST /api/warehouse/pallets/load/`

```json
{
  "pallet_number": "PAL-2001",
  "barcode": "BC-2001",
  "product_name": "Bearing Kit",
  "quantity": 12,
  "destination_location": "B3"
}
```

Success: HTTP 201. A pallet contains a `pallet` object and the response
contains `location`.

`destination_location`, `destination`, and `location_code` are accepted.

### Unload

Admin or technician only:

`POST /api/warehouse/pallets/unload/`

```json
{"pallet_number": "PAL-2001"}
```

One of `pallet_number`, `barcode`, `pallet_id`, `id`, or
`pallet_identifier` may identify the pallet.

Success: HTTP 200. The pallet record remains in the database with no location
and a populated `unloaded_at` value.

API errors use a JSON body shaped as `{"error": "...", "code": "..."}`.

## Permissions

| API | Admin | Auditor | Technician |
|---|---|---|---|
| Warehouse reads | Allowed | Allowed | Allowed |
| Load/unload | Allowed | Denied | Allowed |
| User management | Allowed | Denied | Denied |

## Tests

```powershell
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```
