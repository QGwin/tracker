"""Отправка уведомлений о пропусках: python manage.py notify_absences."""
from django.core.management.base import BaseCommand

from attendance.notifications import evaluate_and_notify


class Command(BaseCommand):
    help = "Проверяет пороги посещаемости и отправляет уведомления о пропусках."

    def handle(self, *args, **options):
        result = evaluate_and_notify()
        self.stdout.write(
            self.style.SUCCESS(
                f"Проверено студентов: {result['checked']}; "
                f"отправлено: {result['sent']}; повторов пропущено: {result['skipped']}."
            )
        )
