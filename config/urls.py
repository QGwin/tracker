from django.contrib import admin
from django.urls import include, path

from accounts import views as accounts_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", accounts_views.home, name="home"),
    path("", include("accounts.urls")),
    path("", include("attendance.urls")),
    path("reports/", include("reports.urls")),
]

admin.site.site_header = "Присутствие — администрирование"
admin.site.site_title = "Присутствие"
admin.site.index_title = "Справочники и пользователи"
