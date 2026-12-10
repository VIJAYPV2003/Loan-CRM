from django.urls import path

from . import views

app_name = "staff"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("leads/", views.lead_list, name="leads"),
    path("leads/next/", views.next_lead, name="next_lead"),
    path("leads/<int:pk>/", views.lead_detail, name="lead_detail"),
    path("leads/<int:pk>/call/", views.log_call, name="log_call"),
    path("leads/<int:pk>/document/", views.document_upload, name="document_upload"),
    path("leads/<int:pk>/followup/", views.followup_add, name="followup_add"),
    path("leads/<int:pk>/apply/", views.application_new, name="application_new"),
    path("followups/", views.followup_list, name="followups"),
    path("documents/", views.document_list, name="documents"),
    path("applications/", views.application_list, name="applications"),
    path("applications/<int:pk>/", views.application_detail, name="application_detail"),
    path("performance/", views.performance, name="performance"),
]
