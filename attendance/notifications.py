"""Уведомления о пропусках: письмо студенту и куратору, лог отправок."""
from __future__ import annotations

from django.core.mail import send_mail
from django.utils import timezone

from academic.models import Subject

from .models import NotificationLog, NotificationSetting
from .services import consecutive_absences, student_subject_summary

DEFAULT_THRESHOLD_PERCENT = 60
DEFAULT_CONSECUTIVE = 3


def get_setting(subject: Subject) -> NotificationSetting:
    setting = NotificationSetting.objects.filter(subject=subject, enabled=True).first()
    if setting:
        return setting
    setting = NotificationSetting.objects.filter(subject__isnull=True, enabled=True).first()
    if setting:
        return setting
    return NotificationSetting(
        threshold_percent=DEFAULT_THRESHOLD_PERCENT,
        consecutive_absences=DEFAULT_CONSECUTIVE,
    )


def _already_notified(student, subject, kind: str) -> bool:
    return NotificationLog.objects.filter(
        student=student,
        subject=subject,
        kind=kind,
        created_at__date=timezone.localdate(),
    ).exists()


def evaluate_and_notify(subject: Subject | None = None) -> dict:
    """Проверяет пороги и отправляет уведомления. Повтор — не чаще раза в сутки."""
    subjects = Subject.objects.select_related("group", "teacher")
    if subject is not None:
        subjects = subjects.filter(pk=subject.pk)

    result = {"sent": 0, "skipped": 0, "checked": 0}
    for current in subjects:
        setting = get_setting(current)
        if not setting.enabled:
            continue
        for student in current.group.students.all():
            summary = student_subject_summary(student, current)
            if not summary["total"]:
                continue
            result["checked"] += 1
            reasons: list[tuple[str, str]] = []
            if summary["percent"] < setting.threshold_percent:
                reasons.append(
                    (
                        NotificationLog.Kind.PERCENT,
                        f"посещаемость {summary['percent']}% ниже порога {setting.threshold_percent}%",
                    )
                )
            streak = consecutive_absences(student, current)
            if streak >= setting.consecutive_absences:
                reasons.append(
                    (
                        NotificationLog.Kind.CONSECUTIVE,
                        f"пропущено подряд занятий: {streak}",
                    )
                )
            for kind, reason in reasons:
                if _already_notified(student, current, kind):
                    result["skipped"] += 1
                    continue
                message = (
                    f"Уважаемый(ая) {student.full_name}! Дисциплина «{current.name}», группа {current.group.name}: "
                    f"{reason}. Пожалуйста, свяжитесь с преподавателем {current.teacher}."
                )
                log = NotificationLog.objects.create(
                    student=student,
                    subject=current,
                    kind=kind,
                    message=message,
                    status=NotificationLog.Status.SENT,
                )
                email = student.user.email if student.user else ""
                if email:
                    try:
                        send_mail(
                            f"Пропуски: {current.name}",
                            message,
                            None,
                            [email],
                            fail_silently=False,
                        )
                    except Exception as exc:  # noqa: BLE001 — лог важнее деталей
                        log.status = NotificationLog.Status.FAILED
                        log.message = f"{message}\n\nОшибка отправки: {exc}"
                        log.save(update_fields=["status", "message"])
                result["sent"] += 1
    return result
