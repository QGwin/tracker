from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academic.models import Group, Lesson, Student, Subject
from accounts.models import User
from attendance import services
from attendance.models import CheckInAttempt, Mark, NotificationLog, NotificationSetting, QRToken, Session
from attendance.notifications import evaluate_and_notify


class BaseCase(TestCase):
    def setUp(self):
        self.group = Group.objects.create(name="ИС-21", faculty="ФИТ", course=2)
        self.other_group = Group.objects.create(name="ИС-22", faculty="ФИТ", course=1)
        self.teacher = User.objects.create_user("teacher", password="pass12345", role=User.Role.TEACHER)
        self.other_teacher = User.objects.create_user("teacher2", password="pass12345", role=User.Role.TEACHER)
        self.dean = User.objects.create_user("dean", password="pass12345", role=User.Role.DEAN)
        self.student_user = User.objects.create_user("student1", password="pass12345", role=User.Role.STUDENT)
        self.student = Student.objects.create(user=self.student_user, group=self.group, full_name="Петров А.")
        self.outsider_user = User.objects.create_user("student2", password="pass12345", role=User.Role.STUDENT)
        self.outsider = Student.objects.create(user=self.outsider_user, group=self.other_group, full_name="Чужой")
        self.subject = Subject.objects.create(name="Базы данных", teacher=self.teacher, group=self.group)
        self.lesson = Lesson.objects.create(subject=self.subject, date=timezone.localdate(), pair_number=1)
        self.session = Session.objects.create(lesson=self.lesson, opened_by=self.teacher)

    def make_token(self, seconds: int = 90) -> QRToken:
        return QRToken.objects.create(
            session=self.session,
            expires_at=timezone.now() + timedelta(seconds=seconds),
        )


class CheckInTests(BaseCase):
    def test_student_checks_in_by_valid_token(self):
        token = self.make_token()
        self.client.force_login(self.student_user)
        response = self.client.post(reverse("attendance:checkin_api"), {"token": token.token})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertTrue(Mark.objects.filter(session=self.session, student=self.student).exists())

    def test_second_check_in_is_rejected(self):
        token = self.make_token()
        self.client.force_login(self.student_user)
        self.client.post(reverse("attendance:checkin_api"), {"token": token.token})
        response = self.client.post(reverse("attendance:checkin_api"), {"token": token.token})
        self.assertEqual(response.status_code, 400)
        self.assertIn("уже отмечены", response.json()["error"])

    def test_expired_token_is_rejected(self):
        token = self.make_token(seconds=-1)
        self.client.force_login(self.student_user)
        response = self.client.post(reverse("attendance:checkin_api"), {"token": token.token})
        self.assertEqual(response.status_code, 400)
        self.assertIn("устарел", response.json()["error"])

    def test_student_of_another_group_is_rejected(self):
        token = self.make_token()
        self.client.force_login(self.outsider_user)
        response = self.client.post(reverse("attendance:checkin_api"), {"token": token.token})
        self.assertEqual(response.status_code, 400)
        self.assertIn("не числитесь", response.json()["error"])

    def test_closed_session_is_rejected(self):
        token = self.make_token()
        self.session.closed_at = timezone.now()
        self.session.save(update_fields=["closed_at"])
        self.client.force_login(self.student_user)
        response = self.client.post(reverse("attendance:checkin_api"), {"token": token.token})
        self.assertEqual(response.status_code, 400)
        self.assertIn("закрыто", response.json()["error"])

    def test_attempts_are_logged(self):
        token = self.make_token()
        self.client.force_login(self.outsider_user)
        self.client.post(reverse("attendance:checkin_api"), {"token": token.token})
        self.assertTrue(CheckInAttempt.objects.filter(success=False, reason="чужая группа").exists())


class TokenTests(BaseCase):
    def test_current_token_rotates_after_expiry(self):
        token = self.make_token(seconds=1)
        old_value = token.token
        token.expires_at = timezone.now() - timedelta(seconds=1)
        token.save(update_fields=["expires_at"])
        new_token = services.current_token(self.session)
        self.assertNotEqual(new_token.token, old_value)
        self.assertTrue(new_token.is_valid)


class JournalTests(BaseCase):
    def test_journal_percent_counts_attendance(self):
        past = timezone.localdate() - timedelta(days=7)
        past_lesson = Lesson.objects.create(subject=self.subject, date=past, pair_number=1)
        past_session = Session.objects.create(lesson=past_lesson, opened_by=self.teacher)
        Mark.objects.create(session=past_session, student=self.student, status=Mark.Status.PRESENT)

        data = services.subject_journal(self.subject)
        row = data["rows"][0]
        self.assertEqual(row.total, 2)
        self.assertEqual(row.present, 1)
        self.assertEqual(row.percent, 50)

    def test_unmarked_past_lesson_counts_as_absent(self):
        summary = services.student_subject_summary(self.student, self.subject)
        self.assertEqual(summary["absent"], 1)
        self.assertEqual(summary["percent"], 0)


class AccessTests(BaseCase):
    def test_student_cannot_open_teacher_dashboard(self):
        self.client.force_login(self.student_user)
        response = self.client.get(reverse("attendance:teacher_dashboard"))
        self.assertEqual(response.status_code, 403)

    def test_teacher_cannot_open_foreign_lesson(self):
        foreign_subject = Subject.objects.create(name="Чужая", teacher=self.other_teacher, group=self.group)
        foreign_lesson = Lesson.objects.create(subject=foreign_subject, date=timezone.localdate(), pair_number=2)
        self.client.force_login(self.teacher)
        response = self.client.post(reverse("attendance:open_session", args=[foreign_lesson.id]))
        self.assertEqual(response.status_code, 403)

    def test_teacher_cannot_view_dean_report(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("reports:index"))
        self.assertEqual(response.status_code, 403)

    def test_dean_can_view_report(self):
        self.client.force_login(self.dean)
        response = self.client.get(reverse("reports:index"))
        self.assertEqual(response.status_code, 200)


class ManualMarkTests(BaseCase):
    def test_teacher_sets_manual_mark(self):
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("attendance:manual_mark", args=[self.session.id]),
            {"student_id": self.student.id, "status": Mark.Status.LATE},
        )
        self.assertEqual(response.status_code, 302)
        mark = Mark.objects.get(session=self.session, student=self.student)
        self.assertEqual(mark.status, Mark.Status.LATE)
        self.assertEqual(mark.source, Mark.Source.MANUAL)


class ReportTests(BaseCase):
    def setUp(self):
        super().setUp()
        past_lesson = Lesson.objects.create(
            subject=self.subject,
            date=timezone.localdate() - timedelta(days=3),
            pair_number=1,
        )
        past_session = Session.objects.create(lesson=past_lesson, opened_by=self.teacher)
        Mark.objects.create(session=past_session, student=self.student, status=Mark.Status.PRESENT)

    def test_csv_export_has_bom_and_student(self):
        self.client.force_login(self.dean)
        today = timezone.localdate()
        response = self.client.get(
            reverse("reports:export_csv"),
            {
                "date_from": (today - timedelta(days=30)).isoformat(),
                "date_to": today.isoformat(),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response["Content-Type"])
        text = response.content.decode("utf-8-sig")
        self.assertIn("Петров А.", text)
        self.assertIn("Посещаемость", text.splitlines()[0])

    def test_report_rows_include_percent(self):
        rows = services.build_report(
            Subject.objects.all(),
            timezone.localdate() - timedelta(days=30),
            timezone.localdate(),
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["total"], 2)
        self.assertEqual(rows[0]["percent"], 50)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class NotificationTests(BaseCase):
    def test_low_attendance_creates_notification(self):
        NotificationSetting.objects.create(
            subject=None,
            threshold_percent=60,
            consecutive_absences=3,
            enabled=True,
        )
        result = evaluate_and_notify(self.subject)
        self.assertEqual(result["sent"], 1)
        self.assertTrue(NotificationLog.objects.filter(student=self.student).exists())

    def test_notification_is_not_duplicated_same_day(self):
        NotificationSetting.objects.create(
            subject=None,
            threshold_percent=60,
            consecutive_absences=3,
            enabled=True,
        )
        evaluate_and_notify(self.subject)
        second = evaluate_and_notify(self.subject)
        self.assertEqual(second["sent"], 0)
        self.assertGreaterEqual(second["skipped"], 1)
