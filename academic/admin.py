from django.contrib import admin

from .models import Group, Lesson, Student, Subject


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ("name", "faculty", "course", "students_count")
    search_fields = ("name", "faculty")

    @admin.display(description="студентов")
    def students_count(self, obj: Group) -> int:
        return obj.students.count()


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("full_name", "group", "record_book", "user")
    list_filter = ("group",)
    search_fields = ("full_name", "record_book")
    autocomplete_fields = ("user",)


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "group", "teacher", "semester")
    list_filter = ("group", "teacher")
    search_fields = ("name",)


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ("subject", "date", "pair_number", "room")
    list_filter = ("subject", "date")
    date_hierarchy = "date"
