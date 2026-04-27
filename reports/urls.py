from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("drena/", views.drena_report_page, name="drena_report_page"),
]
