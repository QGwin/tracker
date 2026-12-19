from django.urls import path

from . import views

app_name = "attendance"

urlpatterns = [
    path("teacher/", views.teacher_dashboard, name="teacher_dashboard"),
    path("lessons/<int:lesson_id>/open/", views.open_session, name="open_session"),
    path("sessions/<int:session_id>/", views.session_page, name="session_page"),
    path("sessions/<int:session_id>/state/", views.session_state, name="session_state"),
    path("sessions/<int:session_id>/manual/", views.manual_mark, name="manual_mark"),
    path("sessions/<int:session_id>/close/", views.close_session, name="close_session"),
    path("scan/", views.scan_page, name="scan"),
    path("api/checkin/", views.checkin_api, name="checkin_api"),
    path("student/", views.student_dashboard, name="student_dashboard"),
    path("student/<int:subject_id>/", views.student_attendance, name="student_attendance"),
    path("journal/", views.journal_index, name="journal_index"),
    path("journal/<int:subject_id>/", views.journal, name="journal"),
]
