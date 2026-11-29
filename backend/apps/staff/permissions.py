from rest_framework.permissions import BasePermission

from apps.staff.models import EmployeeProfile


def is_active_employee(user):
    if user is None or not user.is_authenticated or not user.is_active:
        return False

    profile = getattr(user, "employee_profile", None)
    return profile is not None and profile.role in EmployeeProfile.Role.values


class IsEmployee(BasePermission):
    def has_permission(self, request, view):
        return (
            is_active_employee(request.user)
            and request.user.employee_profile.role
            in getattr(view, "allowed_employee_roles", ())
        )
