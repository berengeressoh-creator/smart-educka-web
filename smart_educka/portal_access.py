from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from smart_educka.portal_services import PORTAL_ROLE_PARENT, PORTAL_ROLE_TEACHER


def teacher_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if getattr(request, "portal_role", None) != PORTAL_ROLE_TEACHER or not getattr(request, "teacher_profile", None):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return wrapper


def parent_required(view_func):
    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if getattr(request, "portal_role", None) != PORTAL_ROLE_PARENT or not getattr(request, "parent_student", None):
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return wrapper
