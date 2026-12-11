"""Business rules for leads: bulk import, distribution and call recording."""
import csv
import io
import re
from zipfile import BadZipFile

from django.db import transaction
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import timezone
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .models import CallLog, FollowUp, Lead, LoanType, phone_validator

IMPORT_COLUMNS = ["name", "phone", "email", "city", "loan_type", "amount_required", "monthly_income", "source"]
MAX_IMPORT_ROWS = 5000


def normalize_phone(value):
    """'+91 98470-12345' -> '9847012345'. Excel may give a float, so drop '.0'."""
    text = re.sub(r"\.0$", "", str(value or "").strip())
    digits = re.sub(r"\D", "", text)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def _read_rows(upload):
    name = upload.name.lower()
    if name.endswith(".csv"):
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("Save the CSV with UTF-8 encoding and try again.")
        rows = list(csv.reader(io.StringIO(text)))
    elif name.endswith(".xlsx"):
        try:
            sheet = load_workbook(upload, read_only=True, data_only=True).active
        except (BadZipFile, InvalidFileException, KeyError):
            raise ValueError("This is not a valid .xlsx file.")
        rows = [["" if c is None else c for c in row] for row in sheet.iter_rows(values_only=True)]
    else:
        raise ValueError("Upload a .csv or .xlsx file.")

    if not rows:
        raise ValueError("The file is empty.")
    header = [str(h).strip().lower().replace(" ", "_") for h in rows[0]]
    if "name" not in header or "phone" not in header:
        raise ValueError("The first row must have at least 'name' and 'phone' columns.")
    if len(rows) - 1 > MAX_IMPORT_ROWS:
        raise ValueError(f"Upload at most {MAX_IMPORT_ROWS} rows at a time.")
    return [dict(zip(header, row)) for row in rows[1:]]


def _to_int(value):
    try:
        number = int(float(str(value).replace(",", "").strip()))
    except (ValueError, OverflowError):
        return None
    return number if 0 <= number <= 2_000_000_000 else None


def _match_loan_type(value):
    text = str(value or "").strip().lower()

    if not text:
        return LoanType.PERSONAL

    for code, label in LoanType.choices:
        if text in (code.lower(), label.lower()):
            return code

    return None

def import_leads(upload):
    """Create leads from a file. Returns (created_count, [(row_number, reason), ...])."""
    rows = _read_rows(upload)
    existing = set(Lead.objects.values_list("phone", flat=True))
    new_leads, skipped = [], []

    for number, row in enumerate(rows, start=2):
        if not any(str(v).strip() for v in row.values()):
            continue
        name = str(row.get("name", "")).strip()
        phone = normalize_phone(row.get("phone"))
        email = str(row.get("email", "") or "").strip()

        if email:
            try:
                validate_email(email)
            except ValidationError:
                skipped.append((number, "Invalid email address"))
                continue
        loan_type = _match_loan_type(row.get("loan_type"))

        if loan_type is None:
            skipped.append((number, "Invalid loan type"))
            continue

        if not name:
            skipped.append((number, "Name is missing"))
        elif not phone_validator.regex.match(phone):
            skipped.append((number, f"Invalid phone number '{row.get('phone', '')}'"))
        elif phone in existing:
            skipped.append((number, f"Duplicate phone {phone}"))
        else:
            existing.add(phone)
            new_leads.append(Lead(
                name=name[:100],
                phone=phone,
                email=email,
                city=str(row.get("city", "")).strip()[:60],
                loan_type=loan_type,
                amount_required=_to_int(row.get("amount_required", "")),
                monthly_income=_to_int(row.get("monthly_income", "")),
                source=str(row.get("source", "")).strip()[:60] or "Bulk upload",
            ))

    Lead.objects.bulk_create(new_leads, batch_size=500)
    return len(new_leads), skipped


@transaction.atomic
def distribute_leads(employees, per_employee, loan_type=""):
    """Morning allocation.

    Tops up every selected employee's queue of un-called leads to `per_employee`,
    dealing one lead at a time so a short pool is still shared fairly.
    Returns {employee: number_assigned}.
    """
    employees = list(employees)
    pool = Lead.objects.select_for_update().filter(assigned_to__isnull=True, status=Lead.Status.NEW)
    if loan_type:
        pool = pool.filter(loan_type=loan_type)
    pool = list(pool.order_by("created_at", "id")[: per_employee * len(employees)])

    need = {
        e: max(per_employee - Lead.objects.filter(assigned_to=e, status=Lead.Status.NEW).count(), 0)
        for e in employees
    }
    given = {e: 0 for e in employees}
    now = timezone.now()
    index = 0
    while index < len(pool) and any(need.values()):
        for employee in employees:
            if index >= len(pool):
                break
            if need[employee]:
                lead = pool[index]
                lead.assigned_to, lead.assigned_at = employee, now
                need[employee] -= 1
                given[employee] += 1
                index += 1

    Lead.objects.bulk_update(pool[:index], ["assigned_to", "assigned_at"], batch_size=500)
    return given


@transaction.atomic
def assign_leads(lead_ids, employee):
    """Manually (re)assign leads, or return them to the pool when employee is None."""
    leads = Lead.objects.filter(pk__in=lead_ids)
    count = leads.update(assigned_to=employee, assigned_at=timezone.now() if employee else None)
    pending = FollowUp.objects.filter(lead_id__in=lead_ids, is_done=False)
    if employee:
        pending.update(employee=employee)
    return count


STATUS_FOR_OUTCOME = {
    CallLog.Outcome.INTERESTED: Lead.Status.INTERESTED,
    CallLog.Outcome.NOT_INTERESTED: Lead.Status.NOT_INTERESTED,
    CallLog.Outcome.CALLBACK: Lead.Status.FOLLOW_UP,
    CallLog.Outcome.NO_ANSWER: Lead.Status.CONTACTED,
    CallLog.Outcome.BUSY: Lead.Status.CONTACTED,
    CallLog.Outcome.SWITCHED_OFF: Lead.Status.CONTACTED,
    CallLog.Outcome.WRONG_NUMBER: Lead.Status.INVALID,
}


@transaction.atomic
def record_call(lead, employee, outcome, remarks="", follow_up_at=None):
    now = timezone.now()
    call = CallLog.objects.create(
        lead=lead, employee=employee, outcome=outcome, remarks=remarks, called_at=now
    )
    # A lead already in the loan pipeline keeps its stage; a routine call must not reset it.
    in_pipeline = lead.status in [Lead.Status.DOCUMENTS, Lead.Status.APPLICATION, Lead.Status.CONVERTED]
    if not in_pipeline:
        lead.status = STATUS_FOR_OUTCOME[outcome]
    lead.last_called_at = now
    lead.save(update_fields=["status", "last_called_at", "updated_at"])

    # This call completes any follow-up that was due today or earlier.
    # Complete follow-ups that are already due.
    FollowUp.objects.filter(
        lead=lead,
        employee=employee,
        is_done=False,
        scheduled_at__lte=now
    ).update(is_done=True, done_at=now)

    if follow_up_at:
        FollowUp.objects.create(
            lead=lead, employee=employee, scheduled_at=follow_up_at, note=remarks[:255]
        )
    return call
