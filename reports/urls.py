from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("", views.index, name="index"),
    path("export.csv", views.export_csv, name="export_csv"),
    path("faculty/", views.faculty, name="faculty"),
    path("notify/", views.notify_now, name="notify"),
]
