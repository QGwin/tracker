"""Демо-данные для показа MVP: пользователи, группы, занятия и отметки."""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from academic.models import Group, Lesson, Student, Subject
from accounts.models import User
from attendance.models import Mark, NotificationSetting, Session

STUDENTS_IS21 = [
    ("Петров Алексей Сергеевич", "21-001"),
    ("Сидорова Мария Игоревна", "21-002"),
    ("Козлов Дмитрий Павлович", "21-003"),
    ("Новикова Анна Викторовна", "21-004"),
    ("Морозов Илья Андреевич", "21-005"),
    ("Волкова Екатерина Олеговна", "21-006"),
]

STUDENTS_IS22 = [
    ("Орлов Никита Валерьевич", "22-001"),
    ("Зайцева Полина Дмитриевна", "22-002"),
    ("Соколов Артём Сергеевич", "22-003"),
    ("Лебедева Дарья Максимовна", "22-004"),
]


class Command(BaseCommand):
    help = "Создаёт демо-данные: пользователей, группы, дисциплины, занятия и отметки."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Удалить сессии, отметки, попытки и уведомления перед загрузкой демо-данных",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            self._reset()
        admin = self._user("admin", "admin12345", User.Role.ADMIN, "Администратор системы", is_staff=True, is_superuser=True)
        teacher = self._user("teacher", "teacher12345", User.Role.TEACHER, "Иванов Иван Иванович")
        self._user("teacher2", "teacher12345", User.Role.TEACHER, "Смирнова Ольга Петровна")
        self._user("dean", "dean12345", User.Role.DEAN, "Методист деканата ФИТ")

        group_21 = Group.objects.get_or_create(name="ИС-21", defaults={"faculty": "ФИТ", "course": 2})[0]
        group_22 = Group.objects.get_or_create(name="ИС-22", defaults={"faculty": "ФИТ", "course": 1})[0]

        students_21 = self._students(group_21, STUDENTS_IS21)
        students_22 = self._students(group_22, STUDENTS_IS22)

        subject_db = Subject.objects.get_or_create(
            name="Базы данных", teacher=teacher, group=group_21, defaults={"semester": "2026/2027-1"}
        )[0]
        subject_web = Subject.objects.get_or_create(
            name="Веб-технологии", teacher=teacher, group=group_22, defaults={"semester": "2026/2027-1"}
        )[0]

        self._lessons_and_marks(subject_db, students_21, pair_number=1)
        self._lessons_and_marks(subject_web, students_22, pair_number=2)

        NotificationSetting.objects.get_or_create(
            subject=None,
            defaults={"threshold_percent": 60, "consecutive_absences": 3, "enabled": True},
        )

        self.stdout.write(self.style.SUCCESS("Демо-данные готовы."))
        self.stdout.write("  admin / admin12345 — администратор")
        self.stdout.write("  teacher / teacher12345 — преподаватель")
        self.stdout.write("  dean / dean12345 — деканат")
        self.stdout.write("  student1 … student6 / student12345 — студенты группы ИС-21")
        self.stdout.write("  student7 … student10 / student12345 — студенты группы ИС-22")

    def _reset(self) -> None:
        from attendance.models import CheckInAttempt, Mark, NotificationLog, QRToken, Session

        NotificationLog.objects.all().delete()
        CheckInAttempt.objects.all().delete()
        Mark.objects.all().delete()
        QRToken.objects.all().delete()
        Session.objects.all().delete()
        self.stdout.write("  очищены сессии, отметки, попытки и уведомления (--reset)")

    def _user(self, username: str, password: str, role: str, full_name: str, **extra) -> User:
        user, _ = User.objects.get_or_create(username=username)
        user.role = role
        user.full_name = full_name
        user.email = f"{username}@example.local"
        for key, value in extra.items():
            setattr(user, key, value)
        user.set_password(password)
        user.save()
        return user

    def _students(self, group: Group, rows: list[tuple[str, str]]) -> list[Student]:
        students = []
        start = 1 if group.name == "ИС-21" else 7
        for offset, (full_name, record_book) in enumerate(rows):
            username = f"student{start + offset}"
            user = self._user(username, "student12345", User.Role.STUDENT, full_name)
            student, _ = Student.objects.get_or_create(
                user=user,
                defaults={"group": group, "full_name": full_name, "record_book": record_book},
            )
            student.group = group
            student.full_name = full_name
            student.record_book = record_book
            student.save()
            students.append(student)
        return students

    def _lessons_and_marks(self, subject: Subject, students: list[Student], pair_number: int) -> None:
        today = timezone.localdate()
        for index in range(8):
            lesson_date = today - timedelta(days=(7 - index) * 7)
            lesson, _ = Lesson.objects.get_or_create(
                subject=subject,
                date=lesson_date,
                pair_number=pair_number,
                defaults={"room": f"{pair_number}0{index % 3 + 1}"},
            )
            if lesson_date == today:
                # сегодняшнее занятие оставляем без сессии — открываем вживую на демо
                Session.objects.filter(lesson=lesson).delete()
                continue

            session, _ = Session.objects.get_or_create(
                lesson=lesson,
                defaults={"opened_by": subject.teacher, "closed_at": timezone.now()},
            )
            if session.closed_at is None:
                session.closed_at = timezone.now()
                session.save(update_fields=["closed_at"])

            for student_index, student in enumerate(students):
                if student_index == 3 and index % 3 != 0:
                    continue  # стабильно низкая посещаемость для демонстрации риска
                if (student_index + index) % 6 == 0:
                    continue
                status = Mark.Status.PRESENT
                if (student_index + index) % 7 == 0:
                    status = Mark.Status.LATE
                elif (student_index + index) % 11 == 0:
                    status = Mark.Status.EXCUSED
                Mark.objects.update_or_create(
                    session=session,
                    student=student,
                    defaults={"status": status, "source": Mark.Source.QR},
                )
