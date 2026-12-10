"""Aggregations shared by the dashboards, performance pages and reports."""
from datetime import date, timedelta

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from accounts.models import User
from loans.models import LoanApplication

from .models import CallLog


def parse_date(value, default):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return default


def employee_performance(start, end, employees=None):
    """One row per employee for the date range (inclusive)."""
    if employees is None:
        employees = User.objects.filter(role=User.Role.STAFF, is_active=True).order_by("first_name")

    calls = {
        row["employee"]: row
        for row in CallLog.objects.filter(called_at__date__range=(start, end))
        .values("employee")
        .annotate(
            total=Count("id"),
            connected=Count("id", filter=Q(outcome__in=CallLog.CONNECTED)),
            interested=Count("id", filter=Q(outcome=CallLog.Outcome.INTERESTED)),
        )
    }
    disbursed = {
        row["lead__assigned_to"]: row
        for row in LoanApplication.objects.filter(disbursed_at__date__range=(start, end))
        .values("lead__assigned_to")
        .annotate(count=Count("id"), amount=Sum("amount_disbursed"))
    }
    days = max((end - start).days + 1, 1)

    rows = []
    for employee in employees:
        c, d = calls.get(employee.id, {}), disbursed.get(employee.id, {})
        target = employee.daily_target * days
        total = c.get("total", 0)
        rows.append({
            "employee": employee,
            "calls": total,
            "connected": c.get("connected", 0),
            "interested": c.get("interested", 0),
            "target": target,
            "percent": round(total * 100 / target) if target else 0,
            "disbursed": d.get("count", 0),
            "amount": d.get("amount") or 0,
        })
    return sorted(rows, key=lambda r: (-r["calls"], r["employee"].display_name))


def bars(pairs):
    """[(label, value)] -> bar chart rows with a width relative to the largest value."""
    top = max((value for _, value in pairs), default=0) or 1
    return [{"label": label, "value": value, "width": round(value * 100 / top)} for label, value in pairs]


def daily_calls(days=7, employee=None):
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    calls = CallLog.objects.filter(called_at__date__range=(start, today))
    if employee:
        calls = calls.filter(employee=employee)
    counts = {
        row["day"]: row["n"]
        for row in calls.annotate(day=TruncDate("called_at")).values("day").annotate(n=Count("id"))
    }
    return bars([
        ((start + timedelta(i)).strftime("%d %b"), counts.get(start + timedelta(i), 0))
        for i in range(days)
    ])


def count_by(queryset, field, choices):
    counts = dict(queryset.order_by().values_list(field).annotate(n=Count("id")))
    return bars([(label, counts.get(value, 0)) for value, label in choices])
