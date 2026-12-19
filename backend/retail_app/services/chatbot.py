"""Tenant-scoped Owner AI chatbot with Gemini function calling + local fallback."""

import re
from typing import Any
from django.conf import settings
import pandas as pd

from retail_app.services import analytics


SYSTEM_INSTRUCTION = """You are Retail AI Assistant for a franchise Tenant Admin (Owner).
You answer questions about ONLY the logged-in owner's brand/tenant branches using ONLY the data returned by your tools.
Rules:
1. ALWAYS call a tool before answering any question about numbers, cities, branches, collections, employees, or feedback.
2. Never invent or estimate numbers. Quote exact ₹ figures from tool results.
3. A city (e.g., Nagpur) may contain multiple branches (e.g., Sitabuldi, Dharampeth, Sadar). Mention the city total and list the branch breakdown cleanly.
4. Keep answers clear, concise, and natural.
"""


def _extract_date_token(question: str) -> str | None:
    match = re.search(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b", question)
    return match.group(1).replace("-", "/") if match else None


def _match_known_value(question: str, values: list[str]) -> str | None:
    q_lower = question.lower()
    for val in sorted({v.strip() for v in values if v and v.strip()}, key=len, reverse=True):
        if re.search(rf"\b{re.escape(val.lower())}\b", q_lower):
            return val
    return None


def local_fallback_answer(question: str, df: pd.DataFrame, tenant_name: str = "Your Franchise") -> str:
    """Deterministic human-like answers computed directly via tenant-scoped analytics."""
    if df.empty:
        return (
            f"No entries are recorded yet for **{tenant_name}**. "
            "Ask your branch staff to submit a daily report first!"
        )

    q_lower = question.lower()
    city = _match_known_value(question, df["City"].tolist())
    branch_name = _match_known_value(question, df["Branch Name"].tolist())
    branch_code = _match_known_value(question, df["Branch Code"].tolist())
    date_text = _extract_date_token(question)

    wants_cash = "cash" in q_lower
    wants_online = any(k in q_lower for k in ("online", "upi", "digital", "card"))
    wants_orders = any(k in q_lower for k in ("order", "bill", "invoice", "aov", "average order"))
    wants_rating = any(k in q_lower for k in ("rating", "star", "score"))
    wants_employees = any(k in q_lower for k in ("employee", "staff", "worker", "people"))
    wants_feedback = any(k in q_lower for k in ("feedback", "review", "comment")) or (
        "customer" in q_lower and not wants_rating
    )
    wants_city_compare = any(k in q_lower for k in ("cit", "nagpur vs", "compare cit"))
    wants_compare = any(
        k in q_lower for k in ("compare", "highest", "top", "best", "ranking", "which branch", "all branch")
    )

    if city or branch_name or branch_code:
        if wants_compare and city and not branch_name:
            ranked = analytics.compare_branches(df, city=city)
            lines = [
                f"{idx}. **{b['branch_name']} ({b['branch_code']})** — Total {b['total_collection_formatted']} "
                f"(Cash: {b['total_cash_formatted']}, Online: {b['total_online_formatted']})"
                for idx, b in enumerate(ranked, start=1)
            ]
            top = ranked[0]
            return (
                f"In **{city}**, **{top['branch_name']} ({top['branch_code']})** leads with "
                f"**{top['total_collection_formatted']}**.\n\n" + "\n".join(lines)
            )

        summary = analytics.get_scope_summary(
            df, city=city, branch_name=branch_name, branch_code=branch_code, date_text=date_text
        )
        if not summary["found"]:
            cities = ", ".join(summary["available_cities"]) or "none"
            return f"I couldn't find matching records for {tenant_name}. Available cities: {cities}."

        if branch_name or branch_code:
            b = summary["breakdown_by_branch"][0]
            label = f"{b['city']} — {b['branch_name']} ({b['branch_code']})"
        else:
            label = f"{summary['city']} ({summary['branch_count']} branches)"

        parts = []
        if wants_cash and not wants_online:
            parts.append(
                f"**{label}** has a total cash collection of **{summary['total_cash_formatted']}** "
                f"across {summary['entries']} {'entry' if summary['entries'] == 1 else 'entries'}."
            )
        elif wants_online and not wants_cash:
            parts.append(
                f"**{label}** has a total online collection of **{summary['total_online_formatted']}** "
                f"across {summary['entries']} {'entry' if summary['entries'] == 1 else 'entries'}."
            )
        elif wants_orders and not (wants_cash or wants_online):
            parts.append(
                f"**{label}** recorded **{summary['total_orders']} orders** "
                f"(average order value: **{summary['avg_order_value_formatted']}**)."
            )
        elif wants_rating and not (wants_cash or wants_online):
            parts.append(
                f"**{label}** has an average customer rating of **{summary['avg_rating']} / 5** "
                f"across {summary['entries']} {'entry' if summary['entries'] == 1 else 'entries'}."
            )
        elif wants_employees and not (wants_cash or wants_online):
            parts.append(
                f"**{label}** reports **{summary['latest_employees']} employees** in its latest entry "
                f"(average across entries: {summary['avg_employees']})."
            )
        elif wants_feedback and not (wants_cash or wants_online):
            fb_lines = [
                f"- {item['branch_name']} ({item['branch_code']}, {item['date']}, {item['rating']}/5): \"{item['feedback'] or 'No feedback'}\""
                for item in summary["feedbacks"]
            ]
            return f"Customer feedback for **{label}**:\n" + "\n".join(fb_lines)
        else:
            parts.append(
                f"**{label}** summary ({summary['entries']} {'entry' if summary['entries'] == 1 else 'entries'}):\n"
                f"- **Cash Collection:** {summary['total_cash_formatted']}\n"
                f"- **Online Collection:** {summary['total_online_formatted']}\n"
                f"- **Total Collection:** {summary['total_collection_formatted']}\n"
                f"- **Total Orders (AOV):** {summary['total_orders']} ({summary['avg_order_value_formatted']})\n"
                f"- **Avg Customer Rating:** {summary['avg_rating']} / 5\n"
                f"- **Avg Employees:** {summary['avg_employees']}"
            )

        if len(summary["breakdown_by_branch"]) > 1:
            breakdown = [
                f"- **{b['branch_name']}** (`{b['branch_code']}`): Cash {b['cash_formatted']}, Online {b['online_formatted']} (Total {b['total_formatted']})"
                for b in summary["breakdown_by_branch"]
            ]
            parts.append("Branch breakdown:\n" + "\n".join(breakdown))

        return "\n\n".join(parts)

    if wants_city_compare:
        cities = analytics.compare_cities(df)
        lines = [
            f"{idx}. **{c['city']}** ({c['branch_count']} branches) — Total {c['total_collection_formatted']} "
            f"(Cash: {c['total_cash_formatted']}, Online: {c['total_online_formatted']})"
            for idx, c in enumerate(cities, start=1)
        ]
        return f"**{tenant_name}** city comparison:\n" + "\n".join(lines)

    if wants_compare:
        ranked = analytics.compare_branches(df)
        lines = [
            f"{idx}. **{b['city']} — {b['branch_name']} ({b['branch_code']})**: {b['total_collection_formatted']} "
            f"(Cash: {b['total_cash_formatted']}, Online: {b['total_online_formatted']})"
            for idx, b in enumerate(ranked, start=1)
        ]
        top = ranked[0]
        return (
            f"**{top['city']} — {top['branch_name']}** leads **{tenant_name}** with **{top['total_collection_formatted']}**.\n\n"
            + "\n".join(lines)
        )

    if wants_feedback:
        items = analytics.get_feedback_entries(df)
        lines = [
            f"- **{item['city']} — {item['branch_name']}** ({item['date']}, {item['rating']}/5): \"{item['feedback'] or 'No feedback'}\""
            for item in items[-10:]
        ]
        return f"Recent customer feedback for **{tenant_name}**:\n" + "\n".join(lines)

    overall = analytics.get_overall_summary(df)
    if wants_cash and not wants_online:
        return (
            f"Across all **{overall['branch_count']} branches** of **{tenant_name}**, total cash collection is "
            f"**{overall['total_cash_formatted']}**."
        )
    if wants_online and not wants_cash:
        return (
            f"Across all **{overall['branch_count']} branches** of **{tenant_name}**, total online collection is "
            f"**{overall['total_online_formatted']}**."
        )

    if wants_orders and not wants_cash and not wants_online:
        return (
            f"Across all **{overall['branch_count']} branches** of **{tenant_name}**, total orders are "
            f"**{overall['total_orders']}** (average order value: **{overall['avg_order_value_formatted']}**)."
        )
    if wants_rating:
        ranked = sorted(analytics.compare_branches(df), key=lambda b: b["avg_rating"], reverse=True)
        lines = [
            f"- **{b['city']} — {b['branch_name']} ({b['branch_code']})**: {b['avg_rating']} / 5"
            for b in ranked
        ]
        return (
            f"**{tenant_name}** overall average rating is **{overall['avg_rating']} / 5**.\n\n"
            + "\n".join(lines)
        )

    return (
        f"**{tenant_name}** overall summary ({overall['city_count']} cities, {overall['branch_count']} branches, {overall['total_entries']} entries):\n"
        f"- **Cities:** {', '.join(overall['cities'])}\n"
        f"- **Total Cash Collection:** {overall['total_cash_formatted']}\n"
        f"- **Total Online Collection:** {overall['total_online_formatted']}\n"
        f"- **Combined Revenue:** {overall['total_collection_formatted']}\n"
        f"- **Total Orders (AOV):** {overall['total_orders']} ({overall['avg_order_value_formatted']})\n"
        f"- **Avg Customer Rating:** {overall['avg_rating']} / 5\n"
        f"- **Average Employees per Report:** {overall['avg_employees']}"
    )


def _ask_with_gemini(question: str, df: pd.DataFrame, tenant_name: str) -> str:
    from google import genai
    from google.genai import types

    def get_overall_summary() -> dict[str, Any]:
        """Get tenant-wide totals across all cities and branches."""
        return analytics.get_overall_summary(df)

    def get_scope_summary(
        city: str | None = None,
        branch_name: str | None = None,
        branch_code: str | None = None,
        date_text: str | None = None,
    ) -> dict[str, Any]:
        """Get exact cash, online, employee, and branch breakdown for a city, branch name, or branch code."""
        return analytics.get_scope_summary(
            df, city=city, branch_name=branch_name, branch_code=branch_code, date_text=date_text
        )

    def compare_cities() -> list[dict[str, Any]]:
        """Compare all cities for this tenant ranked by total collection."""
        return analytics.compare_cities(df)

    def compare_branches(city: str | None = None) -> list[dict[str, Any]]:
        """Compare individual branches (optionally filtered to one city) ranked by total collection."""
        return analytics.compare_branches(df, city=city)

    def get_feedback_entries(city: str | None = None, branch_name: str | None = None) -> list[dict[str, Any]]:
        """Get customer feedback entries filtered by city or branch name."""
        return analytics.get_feedback_entries(df, city=city, branch_name=branch_name)

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    response = client.models.generate_content(
        model=settings.GEMINI_MODEL,
        contents=f"Tenant: {tenant_name}\nOwner Question: {question}",
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            tools=[
                get_overall_summary,
                get_scope_summary,
                compare_cities,
                compare_branches,
                get_feedback_entries,
            ],
            temperature=0.2,
        ),
    )
    text = (response.text or "").strip()
    if not text:
        raise ValueError("Empty response from Gemini API")
    return text


def answer_owner_question(
    question: str, df: pd.DataFrame, tenant_name: str = "Your Franchise"
) -> dict[str, str]:
    """Answer an owner question using Gemini (if configured) with exact local fallback."""
    cleaned = question.strip()
    if not cleaned:
        return {
            "answer": "Please ask a question about your cities, branches, collections, employees, or feedback.",
            "engine": "validation",
        }

    if settings.GEMINI_API_KEY:
        try:
            answer = _ask_with_gemini(cleaned, df, tenant_name)
            return {"answer": answer, "engine": f"gemini ({settings.GEMINI_MODEL})"}
        except Exception as exc:
            fallback = local_fallback_answer(cleaned, df, tenant_name)
            return {
                "answer": f"{fallback}\n\n*(Note: Gemini API unavailable right now — answered using local analytics: {exc})*",
                "engine": "local_fallback",
            }

    return {
        "answer": local_fallback_answer(cleaned, df, tenant_name),
        "engine": "local_analytics",
    }
