from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from academic.models import Lesson, Student, Subject

from . import services
from .models import Mark, Session


def _session_for_teacher(request, session_id: int) -> Session:
    session = get_object_or_404(
        Session.objects.select_related("lesson", "lesson__subject", "lesson__subject__group"),
        pk=session_id,
    )
    if not request.user.is_admin_role and session.lesson.subject.teacher_id != request.user.id:
        raise PermissionDenied("Это занятие ведёт другой преподаватель")
    return session


@role_required("teacher")
def teacher_dashboard(request):
    today = timezone.localdate()
    lessons = (
        Lesson.objects.filter(date__range=(today - timedelta(days=30), today + timedelta(days=14)))
        .select_related("subject", "subject__group", "subject__teacher", "session")
        .order_by("-date", "pair_number")
    )
    if not request.user.is_admin_role:
        lessons = lessons.filter(subject__teacher=request.user)

    rows = []
    for lesson in lessons:
        rows.append(
            {
                "lesson": lesson,
                "session": getattr(lesson, "session", None),
                "is_today": lesson.date == today,
            }
        )
    return render(
        request,
        "attendance/teacher_dashboard.html",
        {
            "today_rows": [row for row in rows if row["is_today"]],
            "other_rows": [row for row in rows if not row["is_today"]],
            "today": today,
        },
    )


@require_POST
@role_required("teacher")
def open_session(request, lesson_id: int):
    lesson = get_object_or_404(Lesson.objects.select_related("subject"), pk=lesson_id)
    if not request.user.is_admin_role and lesson.subject.teacher_id != request.user.id:
        raise PermissionDenied("Это занятие ведёт другой преподаватель")
    session, created = services.get_or_create_session(lesson, request.user)
    if not session.is_active:
        messages.warning(request, "Занятие уже закрыто. Отметки недоступны.")
    elif created:
        messages.success(request, "Занятие открыто, QR-код готов.")
    return redirect("attendance:session_page", session_id=session.id)


@role_required("teacher")
def session_page(request, session_id: int):
    session = _session_for_teacher(request, session_id)
    return render(
        request,
        "attendance/session.html",
        {
            "session": session,
            "lesson": session.lesson,
            "subject": session.lesson.subject,
            "statuses": Mark.Status.choices,
            "qr_ttl": settings.QR_TTL_SECONDS,
        },
    )


@role_required("teacher")
def session_state(request, session_id: int):
    """Состояние сессии для live-обновления страницы преподавателя."""
    session = _session_for_teacher(request, session_id)
    if not session.is_active:
        return JsonResponse({"is_active": False})

    token = services.current_token(session)
    marks = list(Mark.objects.filter(session=session).select_related("student").order_by("-marked_at"))
    students = session.lesson.subject.group.students.all()
    marked_ids = {mark.student_id for mark in marks}
    missing = [student for student in students if student.id not in marked_ids]
    total = students.count()

    return JsonResponse(
        {
            "is_active": True,
            "token_url": services.scan_url(request, token.token),
            "seconds_left": token.seconds_left,
            "marked": len(marked_ids),
            "total": total,
            "marks": [
                {
                    "student": mark.student.full_name,
                    "status": mark.get_status_display(),
                    "time": timezone.localtime(mark.marked_at).strftime("%H:%M"),
                    "manual": mark.source == Mark.Source.MANUAL,
                }
                for mark in marks
            ],
            "missing": [{"id": student.id, "name": student.full_name} for student in missing],
        }
    )


@require_POST
@role_required("teacher")
def manual_mark(request, session_id: int):
    session = _session_for_teacher(request, session_id)
    if not session.is_active:
        messages.error(request, "Занятие закрыто, отметки недоступны.")
        return redirect("attendance:session_page", session_id=session.id)

    status = request.POST.get("status")
    if status not in Mark.Status.values:
        messages.error(request, "Неизвестный статус отметки.")
        return redirect("attendance:session_page", session_id=session.id)

    student = get_object_or_404(
        Student,
        pk=request.POST.get("student_id"),
        group=session.lesson.subject.group,
    )
    Mark.objects.update_or_create(
        session=session,
        student=student,
        defaults={
            "status": status,
            "source": Mark.Source.MANUAL,
            "created_by": request.user,
        },
    )
    messages.success(request, f"Отметка для {student.full_name} сохранена.")
    return redirect("attendance:session_page", session_id=session.id)


@require_POST
@role_required("teacher")
def close_session(request, session_id: int):
    session = _session_for_teacher(request, session_id)
    session.close()
    messages.success(request, "Занятие закрыто. Отметки зафиксированы в журнале.")
    return redirect("attendance:teacher_dashboard")


@role_required("student")
def scan_page(request):
    student = getattr(request.user, "student_profile", None)
    return render(
        request,
        "attendance/scan.html",
        {"token": request.GET.get("t", "").strip(), "student": student},
    )


@require_POST
@role_required("student")
def checkin_api(request):
    student = getattr(request.user, "student_profile", None)
    if student is None:
        return JsonResponse({"ok": False, "error": "К учётной записи не привязан профиль студента."}, status=403)

    token_value = (request.POST.get("token") or "").strip()
    if not token_value:
        return JsonResponse({"ok": False, "error": "Не передан код отметки."}, status=400)

    session = Session.objects.filter(tokens__token=token_value).select_related("lesson__subject").first()
    if session is None:
        return JsonResponse({"ok": False, "error": "Код не распознан. Отсканируйте QR-код заново."}, status=400)

    try:
        mark = services.check_in(session, student, token_value=token_value, ip=services.client_ip(request))
    except services.CheckInError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    subject = session.lesson.subject
    summary = services.student_subject_summary(student, subject)
    return JsonResponse(
        {
            "ok": True,
            "message": f"Отмечено: {subject.name}, {session.lesson.date:%d.%m.%Y}",
            "time": timezone.localtime(mark.marked_at).strftime("%H:%M"),
            "percent": summary["percent"],
        }
    )


@role_required("student")
def student_dashboard(request):
    student = getattr(request.user, "student_profile", None)
    if student is None:
        messages.error(request, "К учётной записи не привязан профиль студента. Обратитесь к администратору.")
        return render(request, "attendance/student_dashboard.html", {"student": None, "subjects": []})

    subjects = Subject.objects.filter(group=student.group).select_related("teacher")
    summaries = [services.student_subject_summary(student, subject) for subject in subjects]
    recent = (
        Mark.objects.filter(student=student)
        .select_related("session__lesson__subject")
        .order_by("-marked_at")[:10]
    )
    return render(
        request,
        "attendance/student_dashboard.html",
        {"student": student, "subjects": summaries, "recent": recent},
    )


@role_required("student")
def student_attendance(request, subject_id: int):
    student = getattr(request.user, "student_profile", None)
    if student is None:
        raise PermissionDenied("Профиль студента не найден")
    subject = get_object_or_404(Subject, pk=subject_id, group=student.group)
    summary = services.student_subject_summary(student, subject)
    return render(request, "attendance/student_attendance.html", {"summary": summary, "student": student})


@role_required("teacher", "dean")
def journal_index(request):
    subjects = Subject.objects.select_related("group", "teacher").order_by("group__name", "name")
    if request.user.role == "teacher" and not request.user.is_admin_role:
        subjects = subjects.filter(teacher=request.user)
    return render(request, "attendance/journal_index.html", {"subjects": subjects})


@role_required("teacher", "dean")
def journal(request, subject_id: int):
    subject = get_object_or_404(Subject.objects.select_related("group", "teacher"), pk=subject_id)
    if request.user.role == "teacher" and not request.user.is_admin_role and subject.teacher_id != request.user.id:
        raise PermissionDenied("Это дисциплину ведёт другой преподаватель")
    data = services.subject_journal(subject)
    return render(request, "attendance/journal.html", data)
