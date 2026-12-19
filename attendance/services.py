"""Бизнес-логика: сессии, QR-токены, отметки, журнал и отчёты."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.conf import settings
from django.utils import timezone

from academic.models import Student, Subject

from .models import CheckInAttempt, Mark, QRToken, Session

ATTENDED_STATUSES = {Mark.Status.PRESENT, Mark.Status.LATE, Mark.Status.EXCUSED}
STATUS_LABEL = {
    Mark.Status.PRESENT: "Был",
    Mark.Status.LATE: "Опоздал",
    Mark.Status.EXCUSED: "Уваж.",
    Mark.Status.ABSENT: "Нет",
}
STATUS_CODE = {
    Mark.Status.PRESENT: "Б",
    Mark.Status.LATE: "О",
    Mark.Status.EXCUSED: "У",
    Mark.Status.ABSENT: "Н",
}
STATUS_CSS = {
    Mark.Status.PRESENT: "success",
    Mark.Status.LATE: "warning",
    Mark.Status.EXCUSED: "info",
    Mark.Status.ABSENT: "danger",
}


class CheckInError(Exception):
    """Отметка отклонена. Текст исключения показывается студенту."""


def get_or_create_session(lesson, user) -> tuple[Session, bool]:
    session, created = Session.objects.get_or_create(lesson=lesson, defaults={"opened_by": user})
    return session, created


def current_token(session: Session, rotate: bool = False) -> QRToken:
    """Возвращает действующий токен, создавая новый, если срок истёк."""
    token = None if rotate else session.active_token()
    if token:
        return token
    return QRToken.objects.create(
        session=session,
        expires_at=timezone.now() + timedelta(seconds=settings.QR_TTL_SECONDS),
    )


def scan_url(request, token_value: str) -> str:
    from django.urls import reverse
    from urllib.parse import urljoin

    path = f"{reverse('attendance:scan')}?t={token_value}"
    base = settings.PUBLIC_BASE_URL or request.build_absolute_uri("/")
    return urljoin(base, path)


def _log_attempt(session: Session, student: Student | None, success: bool, reason: str, ip: str | None) -> None:
    CheckInAttempt.objects.create(
        session=session,
        student=student,
        success=success,
        reason=reason,
        ip=ip,
    )


def client_ip(request) -> str | None:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def check_in(session: Session, student: Student, token_value: str | None = None, ip: str | None = None) -> Mark:
    """Отмечает студента. Бросает CheckInError с понятной причиной."""
    if not session.is_active:
        _log_attempt(session, student, False, "занятие закрыто", ip)
        raise CheckInError("Занятие уже закрыто преподавателем.")
    if student.group_id != session.lesson.subject.group_id:
        _log_attempt(session, student, False, "чужая группа", ip)
        raise CheckInError("Вы не числитесь в группе этого занятия.")
    if token_value is not None:
        token = QRToken.objects.filter(session=session, token=token_value).first()
        if not token or not token.is_valid:
            _log_attempt(session, student, False, "токен недействителен", ip)
            raise CheckInError("QR-код устарел. Попросите преподавателя обновить экран.")
    if Mark.objects.filter(session=session, student=student).exists():
        _log_attempt(session, student, False, "повторная отметка", ip)
        raise CheckInError("Вы уже отмечены на этом занятии.")

    mark = Mark.objects.create(
        session=session,
        student=student,
        status=Mark.Status.PRESENT,
        source=Mark.Source.QR,
        created_by=student.user,
    )
    _log_attempt(session, student, True, "", ip)
    return mark


@dataclass
class JournalCell:
    lesson: object
    status: str | None
    label: str
    code: str
    css: str
    mark: Mark | None = None


@dataclass
class JournalRow:
    student: Student
    cells: list[JournalCell]
    present: int = 0
    late: int = 0
    excused: int = 0
    absent: int = 0
    total: int = 0
    percent: int = 0

    @property
    def risk(self) -> bool:
        return self.percent < 60


def subject_journal(subject: Subject, upto: date | None = None) -> dict:
    """Матрица «студенты × занятия» с подсчётом посещаемости."""
    upto = upto or timezone.localdate()
    lessons = list(subject.lessons.filter(date__lte=upto, session__isnull=False))
    students = list(subject.group.students.all())
    marks = {
        (mark.student_id, mark.session.lesson_id): mark
        for mark in Mark.objects.filter(session__lesson__in=lessons).select_related("session")
    }

    rows: list[JournalRow] = []
    for student in students:
        row = JournalRow(student=student, cells=[])
        for lesson in lessons:
            mark = marks.get((student.id, lesson.id))
            status = mark.status if mark else None
            if status is None:
                status = Mark.Status.ABSENT
            row.cells.append(
                JournalCell(
                    lesson=lesson,
                    status=status,
                    label=STATUS_LABEL.get(status, "—"),
                    code=STATUS_CODE.get(status, "?"),
                    css=STATUS_CSS.get(status, "secondary"),
                    mark=mark,
                )
            )
            if status == Mark.Status.PRESENT:
                row.present += 1
            elif status == Mark.Status.LATE:
                row.late += 1
            elif status == Mark.Status.EXCUSED:
                row.excused += 1
            else:
                row.absent += 1
        row.total = len(lessons)
        attended = row.present + row.late + row.excused
        row.percent = round(attended * 100 / row.total) if row.total else 0
        rows.append(row)

    return {"subject": subject, "lessons": lessons, "rows": rows, "upto": upto}


def student_subject_summary(student: Student, subject: Subject, upto: date | None = None) -> dict:
    upto = upto or timezone.localdate()
    lessons = list(subject.lessons.filter(date__lte=upto, session__isnull=False))
    marks = {
        mark.session.lesson_id: mark
        for mark in Mark.objects.filter(student=student, session__lesson__in=lessons).select_related("session")
    }
    present = late = excused = absent = 0
    for lesson in lessons:
        mark = marks.get(lesson.id)
        status = mark.status if mark else Mark.Status.ABSENT
        if status == Mark.Status.PRESENT:
            present += 1
        elif status == Mark.Status.LATE:
            late += 1
        elif status == Mark.Status.EXCUSED:
            excused += 1
        else:
            absent += 1
    total = len(lessons)
    attended = present + late + excused
    percent = round(attended * 100 / total) if total else 0
    return {
        "subject": subject,
        "total": total,
        "present": present,
        "late": late,
        "excused": excused,
        "absent": absent,
        "percent": percent,
        "lessons": [
            {
                "lesson": lesson,
                "status": marks[lesson.id].status if lesson.id in marks else Mark.Status.ABSENT,
            }
            for lesson in lessons
        ],
    }


def consecutive_absences(student: Student, subject: Subject, upto: date | None = None) -> int:
    """Сколько последних занятий подряд пропущено (нет отметки = пропуск)."""
    upto = upto or timezone.localdate()
    lessons = subject.lessons.filter(date__lte=upto, session__isnull=False).order_by("-date", "-pair_number")
    marks = {
        mark.session.lesson_id: mark.status
        for mark in Mark.objects.filter(student=student, session__lesson__in=lessons)
    }
    count = 0
    for lesson in lessons:
        status = marks.get(lesson.id, Mark.Status.ABSENT)
        if status == Mark.Status.ABSENT:
            count += 1
        else:
            break
    return count


def build_report(subjects, date_from: date, date_to: date) -> list[dict]:
    """Строки отчёта: по каждому студенту каждой дисциплины за период."""
    rows: list[dict] = []
    for subject in subjects.select_related("group", "teacher"):
        lessons = list(subject.lessons.filter(date__range=(date_from, date_to), session__isnull=False))
        if not lessons:
            continue
        marks: dict[int, dict[int, str]] = defaultdict(dict)
        for mark in Mark.objects.filter(session__lesson__in=lessons).select_related("session"):
            marks[mark.student_id][mark.session.lesson_id] = mark.status
        for student in subject.group.students.all():
            present = late = excused = absent = 0
            for lesson in lessons:
                status = marks[student.id].get(lesson.id, Mark.Status.ABSENT)
                if status == Mark.Status.PRESENT:
                    present += 1
                elif status == Mark.Status.LATE:
                    late += 1
                elif status == Mark.Status.EXCUSED:
                    excused += 1
                else:
                    absent += 1
            total = len(lessons)
            attended = present + late + excused
            percent = round(attended * 100 / total) if total else 0
            rows.append(
                {
                    "group": subject.group.name,
                    "faculty": subject.group.faculty,
                    "subject": subject.name,
                    "teacher": str(subject.teacher),
                    "student": student.full_name,
                    "record_book": student.record_book,
                    "total": total,
                    "present": present,
                    "late": late,
                    "excused": excused,
                    "absent": absent,
                    "percent": percent,
                    "risk": percent < 60,
                }
            )
    rows.sort(key=lambda item: (item["group"], item["subject"], item["student"]))
    return rows


def group_summary(rows: list[dict]) -> list[dict]:
    """Сводка по группам: средняя посещаемость и число студентов ниже порога."""
    buckets: dict[str, dict] = {}
    for row in rows:
        bucket = buckets.setdefault(
            row["group"],
            {"group": row["group"], "faculty": row["faculty"], "students": set(), "percent_sum": 0, "rows": 0, "low": 0},
        )
        bucket["students"].add(row["student"])
        bucket["percent_sum"] += row["percent"]
        bucket["rows"] += 1
        if row["risk"]:
            bucket["low"] += 1

    summary = []
    for bucket in buckets.values():
        summary.append(
            {
                "group": bucket["group"],
                "faculty": bucket["faculty"],
                "students": len(bucket["students"]),
                "percent": round(bucket["percent_sum"] / bucket["rows"]) if bucket["rows"] else 0,
                "low": bucket["low"],
            }
        )
    summary.sort(key=lambda item: item["percent"], reverse=True)
    return summary

