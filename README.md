# Retail-AI (Multi-Tenant Django REST API + PostgreSQL)

A role-based, multi-tenant **Shop Staff Form + Tenant Owner AI Chatbot** system built with **Django REST Framework**, **DRF Token Auth**, and **PostgreSQL**.

## Roles & Multi-Tenancy

- **Tenant (`Tenant`)**: Franchise brand (e.g. `Domino's`, `Burger Hub`). Data is strictly isolated per tenant.
- **Branches (`Branch`)**: Individual shops grouped by `city` (e.g. 5 branches in `Nagpur`, 2 in `Chandrapur`, 2 in `Pune`).
- **Tenant Admin / Owner (`role="owner"`)**: Can chat with AI (`/api/chat/`), view tenant KPIs (`/api/summary/`), manage branches (`/api/branches/`), and export Excel (`/api/export/excel/`) across all cities/branches of their own tenant.
- **Branch Staff (`role="staff"`)**: Locked to their assigned branch; can submit daily reports (`/api/submit/`) and view their branch's entries (`/api/entries/`). Blocked from Owner analytics and chatbot.
- **Superuser**: Full access via Django Admin (`/admin/`) to create tenants, owners, staff, and branches.

## Demo Accounts (Seeded by `seed_retail_data`)

| Username | Password | Role | Tenant / Scope |
|---|---|---|---|
| `dominos_owner` | `Owner@123` | `owner` | Domino's (Nagpur 5, Chandrapur 2, Pune 2) |
| `nagpur_staff` | `Staff@123` | `staff` | Domino's → Nagpur — Sitabuldi (`NGP-01`) |
| `pune_staff` | `Staff@123` | `staff` | Domino's → Pune — Koregaon Park (`PUN-01`) |
| `burger_owner` | `Owner@123` | `owner` | Burger Hub (Nagpur — Civil Lines `BH-NGP-01`) |

## Quick Start (Mac / PostgreSQL)

From inside `Retail-AI` with `(myenv)` active:

```zsh
python backend/manage.py migrate
python backend/manage.py seed_retail_data
python backend/manage.py runserver
```

Open `http://127.0.0.1:8000/` to sign in.

## Postman Auth Flow & Full API Docs

See **[API_DOCS.md](./API_DOCS.md)** for the full endpoint sequence, headers, required vs. optional payload fields, and sample responses.

1. `POST http://127.0.0.1:8000/api/auth/login/` with `{"username": "...", "password": "..."}`
2. Pass `Authorization: Token <token>` on:
   - `GET /api/auth/me/`
   - `POST /api/chat/` (`{"question": "Nagpur cash collection?"}`)
   - `GET /api/summary/`
   - `GET/POST /api/branches/`
   - `POST /api/submit/`
   - `GET /api/entries/`
   - `GET /api/export/excel/`

## Run Tests

```zsh
DB_ENGINE=sqlite python backend/manage.py test retail_app -v 2
```
