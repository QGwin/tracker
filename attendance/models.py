import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from academic.models import Lesson, Student, Subject


def generate_token() -> str:
    return secrets.token_urlsafe(16)


class QRToken(models.Model):
    """Одноразовый токен QR-кода, живёт ограниченное время (по умолчанию 90 с)."""

    session = models.ForeignKey("Session", on_delete=models.CASCADE, related_name="tokens", verbose_name="занятие")
    token = models.CharField("токен", max_length=64, unique=True, default=generate_token)
    created_at = models.DateTimeField("создан", auto_now_add=True)
    expires_at = models.DateTimeField("действует до")

    class Meta:
        verbose_name = "QR-токен"
        verbose_name_plural = "QR-токены"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.token[:8]}… до {self.expires_at:%H:%M:%S}"

    @property
    def is_valid(self) -> bool:
        return self.expires_at > timezone.now()

    @property
    def seconds_left(self) -> int:
        return max(0, int((self.expires_at - timezone.now()).total_seconds()))


class Session(models.Model):
    """Сессия отметки для занятия: пока открыта, студенты могут отметиться."""

    lesson = models.OneToOneField(Lesson, on_delete=models.CASCADE, related_name="session", verbose_name="занятие")
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="opened_sessions", verbose_name="открыл"
    )
    opened_at = models.DateTimeField("открыта", auto_now_add=True)
    closed_at = models.DateTimeField("закрыта", null=True, blank=True)

    class Meta:
        verbose_name = "сессия отметки"
        verbose_name_plural = "сессии отметки"
        ordering = ["-opened_at"]

    def __str__(self) -> str:
        return f"Сессия {self.lesson}"

    @property
    def is_active(self) -> bool:
        return self.closed_at is None

    def close(self) -> None:
        if self.is_active:
            self.closed_at = timezone.now()
            self.save(update_fields=["closed_at"])

    def active_token(self) -> QRToken | None:
        now = timezone.now()
        return self.tokens.filter(expires_at__gt=now).order_by("-created_at").first()


class Mark(models.Model):
    """Отметка студента на занятии."""

    class Status(models.TextChoices):
        PRESENT = "present", "Был"
        LATE = "late", "Опоздал"
        EXCUSED = "excused", "Уважительная"
        ABSENT = "absent", "Нет"

    class Source(models.TextChoices):
        QR = "qr", "QR-код"
        MANUAL = "manual", "Вручную"

    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="marks", verbose_name="сессия")
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="marks", verbose_name="студент")
    status = models.CharField("статус", max_length=16, choices=Status.choices, default=Status.PRESENT)
    source = models.CharField("источник", max_length=16, choices=Source.choices, default=Source.QR)
    marked_at = models.DateTimeField("отмечен", auto_now_add=True)
    updated_at = models.DateTimeField("изменён", auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_marks",
        verbose_name="поставил",
    )

    class Meta:
        verbose_name = "отметка"
        verbose_name_plural = "отметки"
        ordering = ["marked_at"]
        constraints = [
            models.UniqueConstraint(fields=["session", "student"], name="unique_mark_per_session"),
        ]

    def __str__(self) -> str:
        return f"{self.student} — {self.get_status_display()}"

    @property
    def counts_as_attended(self) -> bool:
        return self.status in {self.Status.PRESENT, self.Status.LATE, self.Status.EXCUSED}


class CheckInAttempt(models.Model):
    """Журнал попыток отметки — для разбора спорных случаев."""

    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="attempts", verbose_name="сессия")
    student = models.ForeignKey(
        Student, on_delete=models.SET_NULL, null=True, blank=True, related_name="attempts", verbose_name="студент"
    )
    success = models.BooleanField("успешно", default=False)
    reason = models.CharField("причина отказа", max_length=200, blank=True)
    ip = models.GenericIPAddressField("IP", null=True, blank=True)
    created_at = models.DateTimeField("время", auto_now_add=True)

    class Meta:
        verbose_name = "попытка отметки"
        verbose_name_plural = "попытки отметки"
        ordering = ["-created_at"]


class NotificationSetting(models.Model):
    """Пороги уведомлений о пропусках. Одна запись без дисциплины — значение по умолчанию."""

    subject = models.OneToOneField(
        Subject,
        on_delete=models.CASCADE,
        related_name="notification_setting",
        null=True,
        blank=True,
        verbose_name="дисциплина",
    )
    threshold_percent = models.PositiveSmallIntegerField("порог посещаемости, %", default=60)
    consecutive_absences = models.PositiveSmallIntegerField("пропусков подряд", default=3)
    enabled = models.BooleanField("включено", default=True)

    class Meta:
        verbose_name = "настройка уведомлений"
        verbose_name_plural = "настройки уведомлений"

    def __str__(self) -> str:
        return f"Уведомления: {self.subject or 'по умолчанию'}"


class NotificationLog(models.Model):
    """Отправленное или пропущенное уведомление."""

    class Kind(models.TextChoices):
        PERCENT = "percent", "Низкая посещаемость"
        CONSECUTIVE = "consecutive", "Пропуски подряд"

    class Status(models.TextChoices):
        SENT = "sent", "Отправлено"
        FAILED = "failed", "Ошибка"
        SKIPPED = "skipped", "Пропущено (повтор)"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="notifications", verbose_name="студент")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="notifications", verbose_name="дисциплина")
    kind = models.CharField("тип", max_length=20, choices=Kind.choices)
    message = models.TextField("сообщение")
    status = models.CharField("статус", max_length=16, choices=Status.choices, default=Status.SENT)
    created_at = models.DateTimeField("создано", auto_now_add=True)

    class Meta:
        verbose_name = "уведомление"
        verbose_name_plural = "уведомления"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.student} · {self.get_kind_display()}"


def token_expiry(ttl_seconds: int | None = None):
    ttl = ttl_seconds or settings.QR_TTL_SECONDS
    return timezone.now() + timedelta(seconds=ttl)
