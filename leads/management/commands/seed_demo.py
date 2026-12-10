"""Load demo data: 1 admin, 20 call centre staff, banks, schemes, leads and activity."""
import random
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from leads.models import CallLog, FollowUp, Lead, LoanType
from leads.services import STATUS_FOR_OUTCOME
from loans.models import ApplicationUpdate, Bank, Document, LoanApplication, LoanScheme

DEMO_FILE = "documents/demo/sample.pdf"

STAFF_NAMES = ["Anjali Menon", "Rahul Nair", "Sneha Pillai", "Arjun Das", "Divya Krishnan",
               "Vishnu Prasad", "Fathima Rahman", "Akhil Thomas", "Meera Suresh", "Nikhil Joseph",
               "Aswathy Raj", "Sandeep Kumar", "Neethu Mohan", "Jithin George", "Reshma Babu",
               "Gokul Varma", "Parvathy Iyer", "Faisal Ali", "Lakshmi Warrier", "Kiran Mathew"]
FIRST = ["Aarav", "Anil", "Asha", "Binu", "Deepa", "Hari", "Jaya", "Joseph", "Manju", "Manoj",
         "Nisha", "Praveen", "Priya", "Rajesh", "Sajan", "Shaji", "Sindhu", "Suresh", "Vinod", "Sreeja"]
LAST = ["Nair", "Menon", "Pillai", "Varghese", "Kurian", "Das", "Mohan", "Rajan", "Haneefa", "Paul"]
CITIES = ["Kochi", "Thrissur", "Kozhikode", "Thiruvananthapuram", "Kollam", "Palakkad", "Kannur", "Kottayam"]

BANKS = [("State Bank of India", "R. Sharma"), ("HDFC Bank", "P. Iyer"),
         ("ICICI Bank", "S. Khan"), ("Federal Bank", "T. Jacob")]
SCHEMES = [  # bank index, name, type, rate, min, max, months
    (0, "Xpress Personal Credit", "personal", 11.45, 50000, 2000000, 72),
    (1, "Insta Personal Loan", "personal", 10.90, 50000, 4000000, 60),
    (0, "Regular Home Loan", "home", 8.50, 500000, 30000000, 360),
    (3, "Federal Housing Loan", "home", 8.80, 500000, 15000000, 300),
    (2, "Business Instalment Loan", "business", 12.75, 100000, 7500000, 60),
    (1, "New Car Loan", "car", 9.20, 100000, 5000000, 84),
    (3, "Education Loan", "education", 9.95, 100000, 4000000, 180),
    (2, "Loan Against Property", "property", 10.10, 500000, 20000000, 180),
]


class Command(BaseCommand):
    help = "Load demo data for testing."

    def add_arguments(self, parser):
        parser.add_argument("--if-empty", action="store_true", help="Skip if users already exist.")
        parser.add_argument("--reset", action="store_true", help="Delete CRM data first.")

    def handle(self, *args, **options):
        self._write_demo_file()
        if options["reset"]:
            for model in (ApplicationUpdate, LoanApplication, Document, FollowUp, CallLog,
                          Lead, LoanScheme, Bank, User):
                model.objects.all().delete()
        if User.objects.exists():
            if not options["if_empty"]:
                self.stdout.write("Data already present. Use --reset to reload.")
            return
        with transaction.atomic():
            self._seed()
        self.stdout.write(self.style.SUCCESS("Demo data loaded. admin/Admin@123, staff1/Staff@123"))

    def _write_demo_file(self):
        path = settings.MEDIA_ROOT / DEMO_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]>>endobj\n"
            b"trailer<</Root 1 0 R>>\n%%EOF\n"
        )

    def _seed(self):
        rng = random.Random(42)
        now = timezone.now()

        admin = User.objects.create_user(
            "admin", password="Admin@123", role="admin", first_name="Office", last_name="Admin")
        staff_password = make_password("Staff@123")  # hash once, reuse for all 20
        staff = [
            User.objects.create(
                username=f"staff{i}", password=staff_password, first_name=name.split()[0],
                last_name=name.split()[1], phone=f"98950{i:05d}")
            for i, name in enumerate(STAFF_NAMES, start=1)
        ]

        banks = [Bank.objects.create(name=n, contact_person=p, phone=f"484200{i:04d}")
                 for i, (n, p) in enumerate(BANKS, start=1)]
        schemes = [
            LoanScheme.objects.create(
                bank=banks[b], name=name, loan_type=kind, interest_rate=rate, min_amount=low,
                max_amount=high, max_tenure_months=months, processing_fee_percent=1,
                eligibility="Age 21-60 with regular income and a good credit history.")
            for b, name, kind, rate, low, high, months in SCHEMES
        ]

        # Leads: 130 per employee, plus 600 left unassigned for the morning allocation.
        leads = []
        for i in range(20 * 130 + 600):
            owner = staff[i % 20] if i < 20 * 130 else None
            kind = rng.choice(LoanType.values)
            scheme = next(s for s in schemes if s.loan_type == kind)
            leads.append(Lead(
                name=f"{rng.choice(FIRST)} {rng.choice(LAST)}", phone=str(9000000000 + i * 37),
                city=rng.choice(CITIES), loan_type=kind,
                amount_required=rng.randrange(scheme.min_amount, min(scheme.max_amount, 3000000), 25000),
                monthly_income=rng.randrange(20000, 150000, 5000),
                source=rng.choice(["Website", "Referral", "Campaign", "Bulk upload"]),
                assigned_to=owner, assigned_at=now - timedelta(days=6) if owner else None))
        Lead.objects.bulk_create(leads, batch_size=500)

        outcomes = CallLog.Outcome.values
        weights = [6, 30, 10, 28, 10, 13, 3]
        calls, followups = [], []
        for index, employee in enumerate(staff):
            mine = list(Lead.objects.filter(assigned_to=employee).order_by("id"))
            done_today = rng.randint(15, 45)
            for n, lead in enumerate(mine[:85]):  # the rest stay "new" in the queue
                today_call = n < done_today
                when = now - (timedelta(seconds=n * 20) if today_call
                              else timedelta(days=1 + n % 6, minutes=n))
                outcome = rng.choices(outcomes, weights)[0]
                lead.status = STATUS_FOR_OUTCOME[outcome]
                lead.last_called_at = when
                calls.append(CallLog(lead=lead, employee=employee, outcome=outcome,
                                     called_at=when, remarks=""))
                if outcome == "callback":
                    followups.append(FollowUp(
                        lead=lead, employee=employee, note="Customer asked to call back",
                        scheduled_at=now + timedelta(days=rng.randint(-1, 3), hours=1)))
            Lead.objects.bulk_update(mine[:85], ["status", "last_called_at"])
        CallLog.objects.bulk_create(calls, batch_size=1000)
        FollowUp.objects.bulk_create(followups, batch_size=500)

        self._seed_pipeline(rng, now, admin, schemes)

    def _seed_pipeline(self, rng, now, admin, schemes):
        interested = list(Lead.objects.filter(status="interested").select_related("assigned_to")[:90])
        rng.shuffle(interested)
        stages = ["draft", "submitted", "under_review", "approved", "disbursed", "closed", "rejected"]

        for n, lead in enumerate(interested[:60]):
            stage = stages[n % len(stages)] if n < 42 else None  # others: documents only
            verified = stage not in (None, "draft")
            for doc_type in Document.REQUIRED[: 4 if stage else rng.randint(1, 3)]:
                Document.objects.create(
                    lead=lead, doc_type=doc_type, file=DEMO_FILE, uploaded_by=lead.assigned_to,
                    status="verified" if verified else "pending",
                    verified_by=admin if verified else None, verified_at=now if verified else None)
            if not stage:
                lead.status = "documents"
                lead.save(update_fields=["status"])
                continue

            scheme = next(s for s in schemes if s.loan_type == lead.loan_type)
            amount = max(lead.amount_required, scheme.min_amount)
            application = LoanApplication.objects.create(
                lead=lead, scheme=scheme, amount_requested=amount, status=stage,
                tenure_months=min(60, scheme.max_tenure_months), created_by=lead.assigned_to,
                bank_reference=f"REF{10000 + n}" if stage != "draft" else "")
            if stage in ("approved", "disbursed", "closed"):
                application.amount_approved, application.approved_at = amount, now - timedelta(days=2)
            if stage in ("disbursed", "closed"):
                application.amount_disbursed = amount
                application.disbursed_at = now - timedelta(days=rng.randint(0, 5))
            if stage in ("closed", "rejected"):
                application.closed_at = now
            application.save()
            ApplicationUpdate.objects.create(
                application=application, status=stage, note="Demo record", user=admin)
            lead.status = {"disbursed": "converted", "closed": "converted",
                           "rejected": "interested"}.get(stage, "application")
            lead.save(update_fields=["status"])
