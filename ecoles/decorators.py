from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from functools import wraps

def ecole_requise(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not getattr(request, "ecole", None):
            return redirect("ecoles:selectionner_ecole")
        return view_func(request, *args, **kwargs)
    return wrapper


def permission_requise(permission):
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            profile = getattr(request, "profile", None)
            membership = getattr(request, "membership", None)

            if not profile:
                raise PermissionDenied

            if profile.est_super_admin or request.user.is_superuser:
                return view_func(request, *args, **kwargs)

            if not membership:
                raise PermissionDenied

            if permission == "gerer_ecole" and not membership.peut_gerer_ecole:
                raise PermissionDenied
            if permission == "gerer_finances" and not membership.peut_gerer_finances:
                raise PermissionDenied
            if permission == "gerer_eleves" and not membership.peut_gerer_eleves:
                raise PermissionDenied

            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator
