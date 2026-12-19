# Retail AI — Complete API Documentation & Flow

**Base URL:** `http://127.0.0.1:8000`  
**Auth Type:** DRF Token Authentication  
**Protected Headers:**
```http
Authorization: Token <your_token_here>
Content-Type: application/json
```

> **Postman Note:** Inline `// optional ...` comments are included below to show optional fields clearly. Remove `// ...` comments when pasting into Postman's **Body → raw → JSON** tab.

---

## End-to-End Sequence Flow

```text
[0] GET  /api/health/                  (Public check)
 │
 ▼
[1] SUPERADMIN ONBOARDING (is_superuser = true)
    ├── POST /api/auth/login/          ──► Get <SUPERADMIN_TOKEN>
    ├── GET  /api/auth/me/             ──► Verify superadmin session
    ├── POST /api/superadmin/tenants/  ──► Register Franchise + Owner login (+ optional shops)
    ├── POST /api/superadmin/branches/ ──► Add Shop (+ optional Staff login)
    ├── POST /api/superadmin/users/    ──► Add extra Owner or Staff logins
    └── GET  /api/superadmin/...       ──► Inspect tenants / shops / users
 │
 ▼
[2] BRANCH STAFF FLOW (role = "staff")
    ├── POST /api/auth/login/          ──► Get <STAFF_TOKEN>
    ├── GET  /api/branches/            ──► View assigned shop
    ├── POST /api/submit/              ──► Submit daily cash, online, employees & feedback
    └── GET  /api/entries/             ──► View own shop's submitted history
 │
 ▼
[3] TENANT ADMIN / OWNER FLOW (role = "owner")
    ├── POST /api/auth/login/          ──► Get <OWNER_TOKEN>
    ├── GET  /api/branches/            ──► List all shops of their franchise
    ├── GET  /api/summary/             ──► KPIs, city comparison & branch rankings
    ├── POST /api/chat/                ──► Ask AI chatbot questions on tenant data
    ├── GET  /api/entries/             ──► Filter/view entries across tenant shops
    ├── GET/PATCH/DELETE /api/entries/<id>/
    └── GET  /api/export/excel/        ──► Download tenant .xlsx sheet
 │
 ▼
[4] LOGOUT (Any Role)
    └── POST /api/auth/logout/         ──► Revokes active token
```

---

## 0. Health Check (Public)

### `GET /api/health/`
- **Access:** Public (no token required)
- **Headers:** None
- **Payload:** None
- **Sample Response (`200 OK`):**
  ```json
  {
    "status": "ok",
    "storage_backend": "postgresql + local_excel",
    "gemini_configured": false
  }
  ```

---

## 1. Authentication Endpoints

### 1.1 Login — `POST /api/auth/login/`
- **Access:** Public (no self-signup exists; accounts must be created by Superadmin)
- **Headers:** `Content-Type: application/json`
- **Payload:**
  ```jsonc
  {
    "username": "admin",
    "password": "your_password"
  }
  ```
- **Sample Response (`200 OK`):**
  ```json
  {
    "token": "2572fe871f0e30fb2ea961f3e8b8f2dfbe05f093",
    "user": {
      "id": 1,
      "username": "admin",
      "email": "admin@gmail.com",
      "is_superuser": true,
      "is_staff": true,
      "role": "superuser",
      "tenant": null,
      "branch": null
    }
  }
  ```

### 1.2 Current User Profile — `GET /api/auth/me/`
- **Access:** Any authenticated user
- **Headers:** `Authorization: Token <ANY_TOKEN>`
- **Payload:** None

### 1.3 Logout — `POST /api/auth/logout/`
- **Access:** Any authenticated user (deletes token from DB)
- **Headers:** `Authorization: Token <ANY_TOKEN>`
- **Payload:** None

---

## 2. Superadmin Onboarding Endpoints (`is_superuser = true` only)

> Non-superusers (`owner`, `staff`, or anonymous) receive `401` / `403`.

### 2.1 Register Franchise + Tenant Admin (+ Optional Shops) — `POST /api/superadmin/tenants/`
- **Headers:**
  - `Authorization: Token <SUPERADMIN_TOKEN>`
  - `Content-Type: application/json`
- **Payload:**
  ```jsonc
  {
    "tenant_name": "KFC",
    "tenant_code": "kfc",                  // optional: auto-generated slug from tenant_name if omitted
    "admin_username": "kfc_owner",
    "admin_password": "KfcOwner@123",      // required, min 6 characters
    "admin_email": "owner@kfc.com",        // optional (default "")
    "branches": [                          // optional (default []): initial shops to create
      {
        "city": "Nagpur",
        "name": "Dharampeth",
        "branch_code": "KFC-NGP-01"
      },
      {
        "city": "Nagpur",
        "name": "Sitabuldi",
        "branch_code": "KFC-NGP-02"
      }
    ]
  }
  ```
- **Response (`201 Created`):** Returns created `tenant`, `admin_user`, and `branches`.

### 2.2 List All Franchises — `GET /api/superadmin/tenants/`
- **Headers:** `Authorization: Token <SUPERADMIN_TOKEN>`
- **Payload:** None

### 2.3 Register Shop (+ Optional Staff Login) — `POST /api/superadmin/branches/`
- **Headers:**
  - `Authorization: Token <SUPERADMIN_TOKEN>`
  - `Content-Type: application/json`
- **Payload:**
  ```jsonc
  {
    "tenant_id": 3,
    "city": "Pune",
    "name": "FC Road",
    "branch_code": "KFC-PUN-01",
    "staff_username": "kfc_pune_staff",    // optional: creates a staff user for this shop if provided
    "staff_password": "KfcStaff@123",      // optional (required if staff_username is set, min 6 chars)
    "staff_email": "pune@kfc.com"          // optional (default "")
  }
  ```
- **Response (`201 Created`):** Returns created `branch` and `staff_user` (or `null` if omitted).

### 2.4 List All Shops — `GET /api/superadmin/branches/`
- **Headers:** `Authorization: Token <SUPERADMIN_TOKEN>`
- **Query Params (optional):** `?tenant_id=3`
- **Payload:** None

### 2.5 Create Extra Owner or Staff User — `POST /api/superadmin/users/`
- **Headers:**
  - `Authorization: Token <SUPERADMIN_TOKEN>`
  - `Content-Type: application/json`
- **Payload (Branch Staff):**
  ```jsonc
  {
    "tenant_id": 3,
    "role": "staff",                       // "owner" or "staff"
    "branch_id": 11,                       // required when role = "staff" (must belong to tenant_id)
    "username": "kfc_ngp_staff",
    "password": "KfcStaff@123",            // min 6 characters
    "email": "ngp@kfc.com"                 // optional (default "")
  }
  ```
- **Payload (Additional Tenant Admin / Owner):**
  ```jsonc
  {
    "tenant_id": 3,
    "role": "owner",
    "branch_id": null,                     // optional / omit for role = "owner"
    "username": "kfc_co_owner",
    "password": "KfcOwner@123",
    "email": "coowner@kfc.com"             // optional (default "")
  }
  ```

### 2.6 List Registered Users — `GET /api/superadmin/users/`
- **Headers:** `Authorization: Token <SUPERADMIN_TOKEN>`
- **Query Params (optional):** `?tenant_id=3&role=staff` (or `role=owner`)
- **Payload:** None

---

## 3. Branch & Shop Submission Endpoints

### 3.1 List Visible Branches — `GET /api/branches/`
- **Access:** Authenticated `staff` (sees only assigned branch), `owner` (sees all branches in their tenant), or `superuser`
- **Headers:** `Authorization: Token <TOKEN>`
- **Query Params (optional, Superuser only):** `?tenant_id=3`
- **Payload:** None

### 3.2 Create Branch (Alternate Direct Endpoint) — `POST /api/branches/`
- **Access:** Superadmin only (`403` for Owner/Staff)
- **Headers:**
  - `Authorization: Token <SUPERADMIN_TOKEN>`
  - `Content-Type: application/json`
- **Payload:**
  ```jsonc
  {
    "tenant_id": 3,
    "city": "Nagpur",
    "name": "Wardha Road",
    "branch_code": "KFC-NGP-03"
  }
  ```

### 3.3 Submit Daily Shop Report — `POST /api/submit/`
- **Access:** Authenticated `staff`, `owner`, or `superuser`
- **Headers:**
  - `Authorization: Token <STAFF_OR_OWNER_TOKEN>`
  - `Content-Type: application/json`
- **Payload:**
  ```jsonc
  {
    "branch_id": 11,                       // optional for staff (ignored; server forces assigned branch) | REQUIRED for owner/superuser
    "cash_collection": 7700,               // required, >= 0
    "online_collection": 12300,            // required, >= 0
    "num_employees": 14,                   // required, integer 1..5000
    "customer_feedback": "Good rush"       // optional (default "")
  }
  ```
- **Response (`201 Created`):** Saves to PostgreSQL, syncs to Google Sheets / Apps Script / local Excel, and returns `record`.

### 3.4 List Entries — `GET /api/entries/`
- **Access:** `staff` (own branch only), `owner` (own tenant only), `superuser` (all)
- **Headers:** `Authorization: Token <TOKEN>`
- **Query Params (all optional):**
  - `?city=Nagpur`
  - `?branch_name=Dharampeth`
  - `?branch_code=KFC-NGP-01`
- **Payload:** None

---

## 4. Tenant Owner / Admin Endpoints (`role = "owner"` or Superuser)

> Branch Staff (`role = "staff"`) receive `403 Forbidden` on all endpoints in this section.

### 4.1 Dashboard KPIs & Branch Rankings — `GET /api/summary/`
- **Headers:** `Authorization: Token <OWNER_TOKEN>`
- **Query Params (optional, Superuser only):** `?tenant_id=3`
- **Payload:** None

### 4.2 Owner AI Chatbot — `POST /api/chat/`
- **Headers:**
  - `Authorization: Token <OWNER_TOKEN>`
  - `Content-Type: application/json`
- **Payload:**
  ```jsonc
  {
    "question": "Nagpur cash collection?", // required, 1..1000 characters
    "tenant_id": 3                         // optional, Superuser only (ignored for regular Owner)
  }
  ```
- **Sample Response (`200 OK`):**
  ```json
  {
    "tenant": "Domino's",
    "question": "Nagpur cash collection?",
    "answer": "...",
    "engine": "local_analytics",
    "storage_backend": "postgresql + local_excel",
    "row_count": 10
  }
  ```

### 4.3 Retrieve Single Entry — `GET /api/entries/<id>/`
- **Headers:** `Authorization: Token <OWNER_TOKEN>`
- **Payload:** None *(returns `404` if `<id>` belongs to another tenant)*

### 4.4 Update Entry — `PATCH /api/entries/<id>/`
- **Headers:**
  - `Authorization: Token <OWNER_TOKEN>`
  - `Content-Type: application/json`
- **Payload (all fields optional for `PATCH`):**
  ```jsonc
  {
    "reported_at": "2026-05-01T18:30:00+05:30", // optional
    "branch": 11,                               // optional (branch PK in same tenant)
    "cash_collection": 8000,                    // optional
    "online_collection": 15000,                 // optional
    "num_employees": 16,                        // optional
    "customer_feedback": "Updated feedback"     // optional
  }
  ```

### 4.5 Delete Entry — `DELETE /api/entries/<id>/`
- **Headers:** `Authorization: Token <OWNER_TOKEN>`
- **Payload:** None

### 4.6 Export Tenant Excel Workbook — `GET /api/export/excel/`
- **Headers:** `Authorization: Token <OWNER_TOKEN>`
- **Query Params (optional, Superuser only):** `?tenant_id=3`
- **Payload:** None
- **Response:** Downloads `<tenant_code>_RetailAI_Data.xlsx`.
