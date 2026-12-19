"""Tenant-scoped exact analytics over BranchEntry database records."""

from typing import Any
import pandas as pd

from retail_app.models import BranchEntry, Tenant
from retail_app.services.sheet_sync import COLUMNS


def load_entries_dataframe(tenant: Tenant | None = None) -> pd.DataFrame:
    """Load BranchEntry rows from PostgreSQL, strictly scoped to a Tenant when given."""
    qs = BranchEntry.objects.select_related("tenant", "branch", "submitted_by").order_by(
        "reported_at", "id"
    )
    if tenant is not None:
        qs = qs.filter(tenant=tenant)

    rows = [entry.to_sheet_dict() for entry in qs]
    if not rows:
        return pd.DataFrame(columns=COLUMNS)
    return pd.DataFrame(rows, columns=COLUMNS)


def _parse_dates(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, dayfirst=True, format="mixed", errors="coerce")


def _format_inr(amount: float) -> str:
    rounded = round(float(amount), 2)
    is_whole = rounded == int(rounded)
    num_str = f"{int(abs(rounded))}" if is_whole else f"{abs(rounded):.2f}"
    if "." in num_str:
        int_part, dec_part = num_str.split(".")
        dec_suffix = f".{dec_part}"
    else:
        int_part = num_str
        dec_suffix = ""

    if len(int_part) <= 3:
        formatted = int_part
    else:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        formatted = ",".join(groups) + "," + last3

    sign = "-" if rounded < 0 else ""
    return f"{sign}₹{formatted}{dec_suffix}"


def filter_dataframe(
    df: pd.DataFrame,
    city: str | None = None,
    branch_name: str | None = None,
    branch_code: str | None = None,
    date_text: str | None = None,
) -> pd.DataFrame:
    """Filter tenant entries by city, branch name, branch code, or date."""
    if df.empty:
        return df

    filtered = df.copy()

    if city:
        target_city = city.strip().lower()
        filtered = filtered[filtered["City"].str.lower() == target_city]

    if branch_name:
        target_branch = branch_name.strip().lower()
        filtered = filtered[filtered["Branch Name"].str.lower() == target_branch]

    if branch_code:
        target_code = str(branch_code).strip().lower()
        filtered = filtered[filtered["Branch Code"].str.lower() == target_code]

    if date_text:
        target_date = pd.to_datetime(date_text, dayfirst=True, errors="coerce")
        parsed_col = _parse_dates(filtered["Date"])
        if pd.notna(target_date):
            filtered = filtered[parsed_col.dt.date == target_date.date()]
        else:
            filtered = filtered[filtered["Date"].str.contains(date_text.strip(), case=False, na=False)]

    return filtered.reset_index(drop=True)


def get_overall_summary(df: pd.DataFrame) -> dict[str, Any]:
    """Compute tenant-wide KPIs across all cities and branches."""
    if df.empty:
        return {
            "total_entries": 0,
            "cities": [],
            "city_count": 0,
            "branches": [],
            "branch_count": 0,
            "total_cash": 0.0,
            "total_cash_formatted": _format_inr(0),
            "total_online": 0.0,
            "total_online_formatted": _format_inr(0),
            "total_collection": 0.0,
            "total_collection_formatted": _format_inr(0),
            "total_orders": 0,
            "avg_order_value": 0.0,
            "avg_order_value_formatted": _format_inr(0),
            "avg_rating": 0.0,
            "avg_employees": 0.0,
            "latest_date": None,
        }

    total_cash = float(df["Cash Collection (₹)"].sum())
    total_online = float(df["Online Collection (₹)"].sum())
    total_collection = total_cash + total_online
    total_orders = int(df["Total Orders"].sum())
    aov = round(total_collection / total_orders, 2) if total_orders else 0.0
    avg_rating = round(float(df["Customer Rating"].mean()), 2)
    parsed_dates = _parse_dates(df["Date"])
    latest_dt = parsed_dates.max()
    latest_date = latest_dt.strftime("%d/%m/%Y %H:%M:%S") if pd.notna(latest_dt) else df["Date"].iloc[-1]

    return {
        "total_entries": int(len(df)),
        "cities": sorted(df["City"].unique().tolist()),
        "city_count": int(df["City"].str.lower().nunique()),
        "branches": sorted(df["Branch Code"].unique().tolist()),
        "branch_count": int(df["Branch Code"].str.lower().nunique()),
        "total_cash": total_cash,
        "total_cash_formatted": _format_inr(total_cash),
        "total_online": total_online,
        "total_online_formatted": _format_inr(total_online),
        "total_collection": total_collection,
        "total_collection_formatted": _format_inr(total_collection),
        "total_orders": total_orders,
        "avg_order_value": aov,
        "avg_order_value_formatted": _format_inr(aov),
        "avg_rating": avg_rating,
        "avg_employees": round(float(df["Number of Employees"].mean()), 1),
        "latest_date": latest_date,
    }


def get_scope_summary(
    df: pd.DataFrame,
    city: str | None = None,
    branch_name: str | None = None,
    branch_code: str | None = None,
    date_text: str | None = None,
) -> dict[str, Any]:
    """Compute totals and per-branch breakdown for a city, branch, or branch code."""
    subset = filter_dataframe(
        df, city=city, branch_name=branch_name, branch_code=branch_code, date_text=date_text
    )
    if subset.empty:
        return {
            "found": False,
            "city": city,
            "branch_name": branch_name,
            "branch_code": branch_code,
            "available_cities": sorted(df["City"].unique().tolist()) if not df.empty else [],
            "available_branches": (
                sorted({f"{r['City']} - {r['Branch Name']} ({r['Branch Code']})" for _, r in df.iterrows()})
                if not df.empty
                else []
            ),
        }

    total_cash = float(subset["Cash Collection (₹)"].sum())
    total_online = float(subset["Online Collection (₹)"].sum())
    total_collection = total_cash + total_online
    total_orders = int(subset["Total Orders"].sum())
    aov = round(total_collection / total_orders, 2) if total_orders else 0.0
    avg_rating = round(float(subset["Customer Rating"].mean()), 2)

    by_branch = []
    for bcode, grp in subset.groupby("Branch Code", sort=False):
        c = float(grp["Cash Collection (₹)"].sum())
        o = float(grp["Online Collection (₹)"].sum())
        b_orders = int(grp["Total Orders"].sum())
        b_aov = round((c + o) / b_orders, 2) if b_orders else 0.0
        by_branch.append(
            {
                "city": grp["City"].iloc[0],
                "branch_name": grp["Branch Name"].iloc[0],
                "branch_code": bcode,
                "entries": int(len(grp)),
                "cash": c,
                "cash_formatted": _format_inr(c),
                "online": o,
                "online_formatted": _format_inr(o),
                "total": c + o,
                "total_formatted": _format_inr(c + o),
                "total_orders": b_orders,
                "avg_order_value_formatted": _format_inr(b_aov),
                "avg_rating": round(float(grp["Customer Rating"].mean()), 2),
                "latest_employees": int(grp["Number of Employees"].iloc[-1]),
            }
        )

    by_branch.sort(key=lambda item: item["total"], reverse=True)

    return {
        "found": True,
        "city": subset["City"].iloc[0] if subset["City"].nunique() == 1 else "Multiple Cities",
        "branch_count": int(subset["Branch Code"].nunique()),
        "entries": int(len(subset)),
        "total_cash": total_cash,
        "total_cash_formatted": _format_inr(total_cash),
        "total_online": total_online,
        "total_online_formatted": _format_inr(total_online),
        "total_collection": total_collection,
        "total_collection_formatted": _format_inr(total_collection),
        "total_orders": total_orders,
        "avg_order_value": aov,
        "avg_order_value_formatted": _format_inr(aov),
        "avg_rating": avg_rating,
        "avg_employees": round(float(subset["Number of Employees"].mean()), 1),
        "latest_employees": int(subset["Number of Employees"].iloc[-1]),
        "breakdown_by_branch": by_branch,
        "feedbacks": [
            {
                "date": row["Date"],
                "city": row["City"],
                "branch_name": row["Branch Name"],
                "branch_code": row["Branch Code"],
                "rating": int(row["Customer Rating"]),
                "feedback": row["Customer Feedback"],
            }
            for _, row in subset.iterrows()
        ],
    }


def compare_cities(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Compare all cities sorted by total collection."""
    if df.empty:
        return []

    results = []
    temp = df.copy()
    temp["_city_key"] = temp["City"].str.lower()
    for _, grp in temp.groupby("_city_key", sort=False):
        cash = float(grp["Cash Collection (₹)"].sum())
        online = float(grp["Online Collection (₹)"].sum())
        total = cash + online
        orders = int(grp["Total Orders"].sum())
        results.append(
            {
                "city": grp["City"].iloc[0],
                "branch_count": int(grp["Branch Code"].nunique()),
                "entries": int(len(grp)),
                "total_cash": cash,
                "total_cash_formatted": _format_inr(cash),
                "total_online": online,
                "total_online_formatted": _format_inr(online),
                "total_collection": total,
                "total_collection_formatted": _format_inr(total),
                "total_orders": orders,
                "avg_rating": round(float(grp["Customer Rating"].mean()), 2),
            }
        )

    results.sort(key=lambda item: item["total_collection"], reverse=True)
    return results


def compare_branches(df: pd.DataFrame, city: str | None = None) -> list[dict[str, Any]]:
    """Rank individual branches (optionally filtered to one city) by total collection."""
    subset = filter_dataframe(df, city=city)
    if subset.empty:
        return []

    results = []
    for bcode, grp in subset.groupby("Branch Code", sort=False):
        cash = float(grp["Cash Collection (₹)"].sum())
        online = float(grp["Online Collection (₹)"].sum())
        total = cash + online
        orders = int(grp["Total Orders"].sum())
        results.append(
            {
                "city": grp["City"].iloc[0],
                "branch_name": grp["Branch Name"].iloc[0],
                "branch_code": bcode,
                "entries": int(len(grp)),
                "total_cash": cash,
                "total_cash_formatted": _format_inr(cash),
                "total_online": online,
                "total_online_formatted": _format_inr(online),
                "total_collection": total,
                "total_collection_formatted": _format_inr(total),
                "total_orders": orders,
                "avg_rating": round(float(grp["Customer Rating"].mean()), 2),
                "avg_employees": round(float(grp["Number of Employees"].mean()), 1),
            }
        )

    results.sort(key=lambda item: item["total_collection"], reverse=True)
    return results


def get_feedback_entries(
    df: pd.DataFrame, city: str | None = None, branch_name: str | None = None
) -> list[dict[str, Any]]:
    """Return customer feedback entries filtered by city or branch."""
    subset = filter_dataframe(df, city=city, branch_name=branch_name)
    if subset.empty:
        return []
    return [
        {
            "date": row["Date"],
            "city": row["City"],
            "branch_name": row["Branch Name"],
            "branch_code": row["Branch Code"],
            "rating": int(row["Customer Rating"]),
            "feedback": row["Customer Feedback"],
        }
        for _, row in subset.iterrows()
    ]
