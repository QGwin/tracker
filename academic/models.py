from django.conf import settings
from django.db import models


class Group(models.Model):
    """Учебная группа."""

    name = models.CharField("название", max_length=20, unique=True)
    faculty = models.CharField("факультет", max_length=100, blank=True)
    course = models.PositiveSmallIntegerField("курс", default=1)

    class Meta:
        verbose_name = "группа"
        verbose_name_plural = "группы"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Student(models.Model):
    """Студент. Может быть связан с учётной записью для входа."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="student_profile",
        verbose_name="учётная запись",
    )
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="students", verbose_name="группа")
    full_name = models.CharField("ФИО", max_length=150)
    record_book = models.CharField("номер зачётки", max_length=20, blank=True)

    class Meta:
        verbose_name = "студент"
        verbose_name_plural = "студенты"
        ordering = ["full_name"]

    def __str__(self) -> str:
        return self.full_name


class Subject(models.Model):
    """Дисциплина, которую преподаватель ведёт у одной группы."""

    name = models.CharField("дисциплина", max_length=150)
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="subjects",
        verbose_name="преподаватель",
        limit_choices_to={"role": "teacher"},
    )
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="subjects", verbose_name="группа")
    semester = models.CharField("семестр", max_length=20, default="2026/2027-1")

    class Meta:
        verbose_name = "дисциплина"
        verbose_name_plural = "дисциплины"
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} · {self.group}"


class Lesson(models.Model):
    """Занятие: пара в конкретный день."""

    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="lessons", verbose_name="дисциплина")
    date = models.DateField("дата")
    pair_number = models.PositiveSmallIntegerField("пара", default=1)
    room = models.CharField("аудитория", max_length=30, blank=True)

    class Meta:
        verbose_name = "занятие"
        verbose_name_plural = "занятия"
        ordering = ["date", "pair_number"]
        constraints = [
            models.UniqueConstraint(fields=["subject", "date", "pair_number"], name="unique_lesson_slot"),
        ]

    def __str__(self) -> str:
        return f"{self.subject} · {self.date:%d.%m.%Y} · {self.pair_number} пара"
