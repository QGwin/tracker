from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .models import User


def role_required(*roles: str):
    """Пускает только указанные роли (администратор и суперпользователь — всегда)."""

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            user = request.user
            if user.is_superuser or user.role == User.Role.ADMIN or user.role in roles:
                return view(request, *args, **kwargs)
            raise PermissionDenied("Недостаточно прав для этого раздела")

        return wrapper

    return decorator
