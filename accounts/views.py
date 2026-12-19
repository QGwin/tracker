from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from .models import User


def role_home(user: User) -> str:
    if user.is_admin_role:
        return "admin:index"
    if user.role == User.Role.TEACHER:
        return "attendance:teacher_dashboard"
    if user.role == User.Role.DEAN:
        return "reports:index"
    return "attendance:student_dashboard"


def home(request):
    if not request.user.is_authenticated:
        return redirect("login")
    return redirect(role_home(request.user))


def login_view(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        next_url = request.POST.get("next") or request.GET.get("next")
        if next_url and url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(next_url)
        return redirect(role_home(user))
    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": request.GET.get("next", "")},
    )


def logout_view(request):
    logout(request)
    return redirect("login")
