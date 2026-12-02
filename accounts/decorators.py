from functools import wraps
from django.shortcuts import redirect
from django.contrib import messages


def role_required(allowed_roles):
    """
    Decorator that checks whether the logged-in user has one of the allowed roles.
    Enforces role boundaries at the view level (never relying solely on hidden UI buttons).
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                messages.warning(request, "Please log in to access this page.")
                return redirect('login')

            is_admin = request.user.is_admin_role
            effective_role = 'ADMIN' if is_admin else getattr(request.user, 'role', None)

            if effective_role not in allowed_roles:
                messages.error(
                    request,
                    "Access Denied: You do not have permission to access this restricted page."
                )
                if is_admin:
                    return redirect('admin_dashboard')
                return redirect('employee_dashboard')

            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorator


def admin_required(view_func):
    return role_required(['ADMIN'])(view_func)


def employee_required(view_func):
    return role_required(['EMPLOYEE'])(view_func)
