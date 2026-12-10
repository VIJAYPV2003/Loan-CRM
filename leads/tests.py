import shutil
import tempfile
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from loans import services as loan_services
from loans.models import Bank, Document, LoanApplication, LoanScheme

from . import services
from .models import CallLog, FollowUp, Lead

MEDIA = tempfile.mkdtemp()


@override_settings(
    MEDIA_ROOT=MEDIA,
    STORAGES={"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
              "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
)
class CrmTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = User.objects.create_user("boss", password="x-Secret-123", role="admin")
        self.staff = User.objects.create_user("s1", password="x-Secret-123", first_name="A")
        self.other = User.objects.create_user("s2", password="x-Secret-123", first_name="B")

    def make_leads(self, count):
        return [Lead.objects.create(name=f"L{i}", phone=f"90000{i:05d}") for i in range(count)]

    def test_import_skips_bad_and_duplicate_rows(self):
        Lead.objects.create(name="Old", phone="9847000000")
        data = ("name,phone,amount_required\nA,+91 98470 12345,1e999\nB,9847000000,5\n"
                "C,123,5\n,9847011111,5\nD,9847012345,5\n")
        created, skipped = services.import_leads(SimpleUploadedFile("a.csv", data.encode()))
        self.assertEqual((created, len(skipped)), (1, 4))

    def test_import_rejects_wrong_file(self):
        with self.assertRaises(ValueError):
            services.import_leads(SimpleUploadedFile("a.xlsx", b"not excel"))

    def test_distribution_is_fair_and_tops_up(self):
        self.make_leads(5)
        given = services.distribute_leads([self.staff, self.other], 100)
        self.assertEqual(sorted(given.values()), [2, 3])
        Lead.objects.create(name="N", phone="9111111111")
        given = services.distribute_leads([self.staff, self.other], 2)
        self.assertEqual(sum(given.values()), 0)  # both queues already hold 2 or more

    def test_call_updates_status_and_follow_up(self):
        lead = self.make_leads(1)[0]
        when = timezone.now() + timedelta(days=1)
        services.record_call(lead, self.staff, "callback", "later", when)
        self.assertEqual(lead.status, "follow_up")
        self.assertEqual(FollowUp.objects.filter(is_done=False).count(), 1)

    def test_loan_workflow_rules(self):
        lead = self.make_leads(1)[0]
        bank = Bank.objects.create(name="Bank")
        scheme = LoanScheme.objects.create(
            bank=bank, name="S", loan_type="personal", interest_rate=10,
            min_amount=1000, max_amount=100000, max_tenure_months=60)
        app = loan_services.create_application(
            LoanApplication(lead=lead, scheme=scheme, amount_requested=5000, tenure_months=12),
            self.staff)
        with self.assertRaises(ValidationError):  # documents not verified
            loan_services.change_status(app, "submitted", self.staff)
        for doc_type in Document.REQUIRED:
            Document.objects.create(lead=lead, doc_type=doc_type, file="x.pdf", status="verified")
        app = loan_services.change_status(app, "submitted", self.staff)
        app = loan_services.change_status(app, "under_review", self.staff)
        with self.assertRaises(ValidationError):  # staff cannot approve
            loan_services.change_status(app, "approved", self.staff, amount=5000)
        app = loan_services.change_status(app, "approved", self.admin, amount=5000)
        with self.assertRaises(ValidationError):
            loan_services.change_status(app, "disbursed", self.admin, amount=9000)
        app = loan_services.change_status(app, "disbursed", self.admin)
        app = loan_services.change_status(app, "closed", self.admin)
        self.assertEqual(app.status, "closed")
        lead.refresh_from_db()
        self.assertEqual(lead.status, "converted")

    def test_access_control(self):
        lead = self.make_leads(1)[0]
        lead.assigned_to = self.other
        lead.save()
        self.assertEqual(self.client.get("/panel/").status_code, 302)
        self.assertIn("/m/login/", self.client.get("/m/").url)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get("/panel/").status_code, 403)
        self.assertEqual(self.client.get("/m/").status_code, 403)
        self.assertEqual(self.client.get(reverse("staff:lead_detail", args=[lead.pk])).status_code, 404)
        response = self.client.post(reverse("staff:log_call", args=[lead.pk]), {"outcome": "busy"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(CallLog.objects.count(), 0)
        document = Document.objects.create(lead=lead, doc_type="pan", file="x.pdf")
        self.assertEqual(self.client.get(f"/documents/{document.pk}/file/").status_code, 404)

    def test_mobile_portal_keeps_links_and_redirects_inside_mobile(self):
        lead = self.make_leads(1)[0]
        self.client.force_login(self.admin)
        page = self.client.get("/m/leads/")
        self.assertContains(page, f'href="/m/leads/{lead.pk}/"')
        self.assertNotContains(page, "/panel/")
        response = self.client.post("/m/leads/bulk/", {"lead": [lead.pk], "employee": self.staff.pk})
        self.assertEqual(response.url, "/m/leads/")

    def test_admin_cannot_lock_themselves_out(self):
        self.client.force_login(self.admin)
        self.client.post(f"/panel/employees/{self.admin.pk}/", {
            "first_name": "B", "username": "boss", "role": "staff", "daily_target": 100})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active and self.admin.is_admin_role)
