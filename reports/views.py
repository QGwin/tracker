from datetime import timedelta

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from academic.models import Group, Subject
from attendance import services
from attendance.models import NotificationLog
from attendance.notifications import evaluate_and_notify


def _parse_filters(request) -> tuple:
    today = timezone.localdate()
    date_from = parse_date(request.GET.get("date_from", "")) or (today - timedelta(days=90))
    date_to = parse_date(request.GET.get("date_to", "")) or today
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    subjects = Subject.objects.select_related("group", "teacher").order_by("group__name", "name")
    group_id = request.GET.get("group", "")
    subject_id = request.GET.get("subject", "")
    faculty = request.GET.get("faculty", "")
    if group_id:
        subjects = subjects.filter(group_id=group_id)
    if subject_id:
        subjects = subjects.filter(pk=subject_id)
    if faculty:
        subjects = subjects.filter(group__faculty=faculty)

    filters = {
        "date_from": date_from,
        "date_to": date_to,
        "group": group_id,
        "subject": subject_id,
        "faculty": faculty,
        "groups": Group.objects.all(),
        "subjects": Subject.objects.select_related("group").order_by("name"),
        "faculties": Group.objects.exclude(faculty="").values_list("faculty", flat=True).distinct(),
    }
    return subjects, date_from, date_to, filters


@role_required("dean")
def index(request):
    subjects, date_from, date_to, filters = _parse_filters(request)
    rows = services.build_report(subjects, date_from, date_to)
    summary = services.group_summary(rows)
    students = {(row["group"], row["student"]) for row in rows}
    average = round(sum(row["percent"] for row in rows) / len(rows)) if rows else 0
    return render(
        request,
        "reports/index.html",
        {
            "rows": rows,
            "summary": summary,
            "filters": filters,
            "totals": {
                "rows": len(rows),
                "students": len(students),
                "average": average,
                "risk": sum(1 for row in rows if row["risk"]),
            },
            "logs": NotificationLog.objects.select_related("student", "subject")[:8],
        },
    )


@role_required("dean")
def export_csv(request):
    subjects, date_from, date_to, filters = _parse_filters(request)
    rows = services.build_report(subjects, date_from, date_to)
    header = [
        "Факультет",
        "Группа",
        "Дисциплина",
        "Преподаватель",
        "Студент",
        "Зачётка",
        "Занятий",
        "Был",
        "Опоздал",
        "Уваж.",
        "Пропуск",
        "Посещаемость, %",
    ]
    lines = [";".join(header)]
    for row in rows:
        lines.append(
            ";".join(
                str(value)
                for value in (
                    row["faculty"],
                    row["group"],
                    row["subject"],
                    row["teacher"],
                    row["student"],
                    row["record_book"],
                    row["total"],
                    row["present"],
                    row["late"],
                    row["excused"],
                    row["absent"],
                    row["percent"],
                )
            )
        )
    content = "\ufeff" + "\r\n".join(lines) + "\r\n"
    response = HttpResponse(content, content_type="text/csv; charset=utf-8")
    filename = f"attendance_{date_from:%Y%m%d}_{date_to:%Y%m%d}.csv"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@role_required("dean")
def faculty(request):
    subjects, date_from, date_to, filters = _parse_filters(request)
    rows = services.build_report(subjects, date_from, date_to)
    summary = services.group_summary(rows)
    return render(
        request,
        "reports/faculty.html",
        {"summary": summary, "filters": filters, "rows": rows},
    )


@require_POST
@role_required("dean")
def notify_now(request):
    subjects, _date_from, _date_to, _filters = _parse_filters(request)
    result = {"sent": 0, "skipped": 0, "checked": 0}
    for subject in subjects:
        partial = evaluate_and_notify(subject)
        for key in result:
            result[key] += partial[key]
    messages.success(
        request,
        f"Проверено студентов: {result['checked']}. Отправлено уведомлений: {result['sent']}. "
        f"Пропущено повторов: {result['skipped']}.",
    )
    return redirect("reports:index")
