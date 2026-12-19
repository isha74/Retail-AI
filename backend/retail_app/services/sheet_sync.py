"""Syncs multi-tenant BranchEntry records to Google Sheets, Apps Script, or Excel."""

from datetime import datetime
from io import BytesIO
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone
import gspread
import httpx
import pandas as pd

from retail_app.models import Branch, BranchEntry, Tenant, UserProfile

COLUMNS = [
    "Date",
    "Tenant",
    "City",
    "Branch Name",
    "Branch Code",
    "Cash Collection (₹)",
    "Online Collection (₹)",
    "Total Orders",
    "Number of Employees",
    "Customer Rating",
    "Customer Feedback",
    "Submitted By",
]


def active_sync_target() -> str:
    """Return which external sheet sync target is active alongside PostgreSQL."""
    mode = getattr(settings, "DATA_MODE", "auto").lower()
    if mode in {"google_sheets", "apps_script", "local_excel", "db_only"}:
        return mode

    creds_file = settings.GOOGLE_CREDENTIALS_FILE
    if creds_file.exists() and (settings.GOOGLE_SHEET_ID or settings.GOOGLE_SHEET_NAME):
        return "google_sheets"
    if settings.APPS_SCRIPT_WEBHOOK_URL:
        return "apps_script"
    return "local_excel"


def storage_label() -> str:
    engine_path = settings.DATABASES["default"]["ENGINE"]
    db_name = "postgresql" if "postgresql" in engine_path else "sqlite"
    target = active_sync_target()
    if target == "db_only":
        return db_name
    return f"{db_name} + {target}"


def seed_sample_entries() -> dict[str, int]:
    """Seed multi-tenant Domino's & Burger Hub branches, users, and entries if empty."""
    if Tenant.objects.exists():
        return {"tenants": 0, "branches": 0, "users": 0, "entries": 0}

    User = get_user_model()
    tz = timezone.get_current_timezone()

    dominos = Tenant.objects.create(name="Domino's", code="dominos")
    burger_hub = Tenant.objects.create(name="Burger Hub", code="burgerhub")

    dominos_branches_spec = [
        ("Nagpur", "Sitabuldi", "NGP-01", 12500, 48000, 145, 18, 5, "Fast delivery and hot pizza"),
        ("Nagpur", "Dharampeth", "NGP-02", 9800, 52000, 132, 20, 4, "Great dine-in ambience"),
        ("Nagpur", "Sadar", "NGP-03", 11200, 41500, 118, 16, 4, "Good weekend rush handling"),
        ("Nagpur", "Manish Nagar", "NGP-04", 8400, 36000, 96, 15, 3, "Needs faster billing"),
        ("Nagpur", "Hingna", "NGP-05", 6100, 22500, 74, 12, 4, "Good student crowd"),
        ("Chandrapur", "Civil Lines", "CHP-01", 8500, 25000, 82, 15, 5, "ALL GOOD"),
        ("Chandrapur", "Tukum", "CHP-02", 7200, 19400, 65, 14, 4, "Very polite staff"),
        ("Pune", "Koregaon Park", "PUN-01", 19500, 88000, 210, 26, 5, "Excellent online order volume"),
        ("Pune", "Hinjewadi", "PUN-02", 16200, 94500, 225, 24, 5, "Peak IT park lunch rush"),
    ]

    branches = {}
    for city, bname, bcode, *_ in dominos_branches_spec:
        branches[bcode] = Branch.objects.create(
            tenant=dominos, city=city, name=bname, branch_code=bcode
        )

    bh_nagpur = Branch.objects.create(
        tenant=burger_hub, city="Nagpur", name="Civil Lines", branch_code="BH-NGP-01"
    )

    # Create Tenant Admin (Owner) + Branch Staff users
    dominos_owner = User.objects.create_user(
        username="dominos_owner", email="owner@dominos.demo", password="Owner@123"
    )
    UserProfile.objects.create(user=dominos_owner, tenant=dominos, role=UserProfile.ROLE_OWNER)

    nagpur_staff = User.objects.create_user(
        username="nagpur_staff", email="sitabuldi@dominos.demo", password="Staff@123"
    )
    UserProfile.objects.create(
        user=nagpur_staff,
        tenant=dominos,
        role=UserProfile.ROLE_STAFF,
        branch=branches["NGP-01"],
    )

    pune_staff = User.objects.create_user(
        username="pune_staff", email="kp@dominos.demo", password="Staff@123"
    )
    UserProfile.objects.create(
        user=pune_staff,
        tenant=dominos,
        role=UserProfile.ROLE_STAFF,
        branch=branches["PUN-01"],
    )

    burger_owner = User.objects.create_user(
        username="burger_owner", email="owner@burgerhub.demo", password="Owner@123"
    )
    UserProfile.objects.create(user=burger_owner, tenant=burger_hub, role=UserProfile.ROLE_OWNER)

    base_dt = timezone.make_aware(datetime(2026, 5, 1, 18, 30, 0), tz)
    entries_created = 0
    for idx, (_city, _bname, bcode, cash, online, orders, emp, rating, fb) in enumerate(dominos_branches_spec):
        submitter = pune_staff if bcode.startswith("PUN") else nagpur_staff
        BranchEntry.objects.create(
            tenant=dominos,
            branch=branches[bcode],
            submitted_by=submitter,
            reported_at=base_dt.replace(hour=10 + (idx % 10)),
            cash_collection=cash,
            online_collection=online,
            total_orders=orders,
            num_employees=emp,
            customer_rating=rating,
            customer_feedback=fb,
        )
        entries_created += 1

    # Second entry for Sitabuldi so multi-day aggregation works out of the box
    BranchEntry.objects.create(
        tenant=dominos,
        branch=branches["NGP-01"],
        submitted_by=nagpur_staff,
        reported_at=base_dt.replace(day=2, hour=21),
        cash_collection=4500,
        online_collection=15000,
        total_orders=55,
        num_employees=19,
        customer_rating=4,
        customer_feedback="Good evening rush",
    )
    entries_created += 1

    # Isolated entry for Burger Hub (must never appear in Domino's queries)
    BranchEntry.objects.create(
        tenant=burger_hub,
        branch=bh_nagpur,
        submitted_by=burger_owner,
        reported_at=base_dt,
        cash_collection=99999,
        online_collection=50000,
        total_orders=320,
        num_employees=10,
        customer_rating=5,
        customer_feedback="Burger Hub exclusive row",
    )
    entries_created += 1

    return {
        "tenants": 2,
        "branches": len(dominos_branches_spec) + 1,
        "users": 4,
        "entries": entries_created,
    }


def _get_google_worksheet():
    client = gspread.service_account(filename=str(settings.GOOGLE_CREDENTIALS_FILE))
    if settings.GOOGLE_SHEET_ID:
        spreadsheet = client.open_by_key(settings.GOOGLE_SHEET_ID)
    else:
        spreadsheet = client.open(settings.GOOGLE_SHEET_NAME)

    try:
        worksheet = spreadsheet.worksheet(settings.GOOGLE_WORKSHEET_NAME)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.sheet1

    if not worksheet.row_values(1):
        worksheet.append_row(COLUMNS, value_input_option="USER_ENTERED")
    return worksheet


def sync_entry_to_sheet(entry: BranchEntry) -> tuple[bool, str | None]:
    """Push a newly created BranchEntry to Google Sheets, Apps Script, or local Excel."""
    target = active_sync_target()
    if target == "db_only":
        return False, None

    record = entry.to_sheet_dict()

    try:
        if target == "google_sheets":
            worksheet = _get_google_worksheet()
            worksheet.append_row([record[col] for col in COLUMNS], value_input_option="USER_ENTERED")
        elif target == "apps_script":
            resp = httpx.post(
                settings.APPS_SCRIPT_WEBHOOK_URL,
                json=record,
                follow_redirects=True,
                timeout=15.0,
            )
            resp.raise_for_status()
        else:
            excel_path = settings.LOCAL_EXCEL_PATH
            excel_path.parent.mkdir(parents=True, exist_ok=True)
            rows = [
                item.to_sheet_dict()
                for item in BranchEntry.objects.select_related("tenant", "branch", "submitted_by").all()
            ]
            pd.DataFrame(rows, columns=COLUMNS).to_excel(excel_path, index=False, engine="openpyxl")

        entry.synced_to_sheet = True
        entry.save(update_fields=["synced_to_sheet"])
        return True, None
    except Exception as exc:
        return False, str(exc)


def build_excel_bytes(tenant: Tenant | None = None) -> bytes:
    """Export BranchEntry rows (scoped by tenant if provided) as an .xlsx workbook."""
    qs = BranchEntry.objects.select_related("tenant", "branch", "submitted_by").all()
    if tenant is not None:
        qs = qs.filter(tenant=tenant)
    rows = [item.to_sheet_dict() for item in qs]
    df = pd.DataFrame(rows, columns=COLUMNS)
    buffer = BytesIO()
    df.to_excel(buffer, index=False, engine="openpyxl")
    return buffer.getvalue()
