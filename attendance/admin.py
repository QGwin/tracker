from django.contrib import admin

from .models import CheckInAttempt, Mark, NotificationLog, NotificationSetting, QRToken, Session


class QRTokenInline(admin.TabularInline):
    model = QRToken
    extra = 0
    readonly_fields = ("token", "created_at", "expires_at")


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ("lesson", "opened_by", "opened_at", "closed_at", "is_active")
    list_filter = ("closed_at", "lesson__subject")
    inlines = (QRTokenInline,)

    @admin.display(boolean=True, description="активна")
    def is_active(self, obj: Session) -> bool:
        return obj.is_active


@admin.register(Mark)
class MarkAdmin(admin.ModelAdmin):
    list_display = ("student", "session", "status", "source", "marked_at")
    list_filter = ("status", "source")
    search_fields = ("student__full_name",)


@admin.register(CheckInAttempt)
class CheckInAttemptAdmin(admin.ModelAdmin):
    list_display = ("session", "student", "success", "reason", "ip", "created_at")
    list_filter = ("success",)


@admin.register(NotificationSetting)
class NotificationSettingAdmin(admin.ModelAdmin):
    list_display = ("subject", "threshold_percent", "consecutive_absences", "enabled")


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = ("student", "subject", "kind", "status", "created_at")
    list_filter = ("kind", "status")
