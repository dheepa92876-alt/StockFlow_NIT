from functools import wraps
from typing import Sequence
from django.contrib.auth.mixins import AccessMixin
from django.core.exceptions import PermissionDenied

ROLE_SALESMAN = 'Salesman'
ROLE_ADMIN = 'Admin'
ROLE_PRODUCTION = 'Production'
ROLE_ACCOUNTANT = 'Accountant'
ROLE_OWNER = 'Owner'

ALL_ROLES = [ROLE_SALESMAN, ROLE_ADMIN, ROLE_PRODUCTION, ROLE_ACCOUNTANT, ROLE_OWNER]


def get_user_roles(user) -> set:
    """Return set of group role names for user."""
    if not user or not user.is_authenticated:
        return set()
    return set(user.groups.values_list('name', flat=True))


def has_role(user, *role_names) -> bool:
    """
    Check if user has any of the given roles.
    Superusers automatically have all roles.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    user_roles = get_user_roles(user)
    return any(r in user_roles for r in role_names)


def is_salesman(user) -> bool:
    return has_role(user, ROLE_SALESMAN)


def is_admin(user) -> bool:
    return has_role(user, ROLE_ADMIN)


def is_production(user) -> bool:
    return has_role(user, ROLE_PRODUCTION)


def is_accountant(user) -> bool:
    return has_role(user, ROLE_ACCOUNTANT)


def is_owner(user) -> bool:
    return has_role(user, ROLE_OWNER)


def get_role_redirect_url(user) -> str:
    """
    Role-based redirect after login:
    - Salesman -> New order
    - Admin -> Order inbox
    - Production -> Production runs
    - Accountant -> Reports
    - Owner -> Dashboard
    """
    from django.urls import reverse
    if not user or not user.is_authenticated:
        return reverse('login')

    user_roles = get_user_roles(user)
    if ROLE_OWNER in user_roles or user.is_superuser:
        return reverse('dashboard')
    if ROLE_SALESMAN in user_roles:
        return reverse('order_new')
    if ROLE_ADMIN in user_roles:
        return reverse('order_inbox')
    if ROLE_PRODUCTION in user_roles:
        return reverse('production_runs')
    if ROLE_ACCOUNTANT in user_roles:
        return reverse('reports_dashboard')

    return reverse('dashboard')


def filter_salesman_queryset(user, queryset, user_field='assigned_salesman'):
    """
    Filter queryset so that Salesmen only see their own assigned customers/orders.
    Admin, Owner, Accountant, and Production see all records.
    """
    if not user or not user.is_authenticated:
        return queryset.none()
    if user.is_superuser or has_role(user, ROLE_ADMIN, ROLE_OWNER, ROLE_ACCOUNTANT, ROLE_PRODUCTION):
        return queryset
    if is_salesman(user):
        return queryset.filter(**{user_field: user})
    return queryset


def role_required(*role_names):
    """
    Function view decorator ensuring user belongs to one of role_names.
    Enforces that the Accountant role is strictly read-only.
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                raise PermissionDenied("Authentication required.")

            if role_names and not has_role(request.user, *role_names):
                raise PermissionDenied(f"Access denied. Required role in: {role_names}")

            # Enforce Accountant read-only constraint
            if is_accountant(request.user) and not (is_admin(request.user) or is_owner(request.user)):
                if request.method not in ('GET', 'HEAD', 'OPTIONS'):
                    raise PermissionDenied("Accountant role is strictly read-only.")

            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorator


class RoleRequiredMixin(AccessMixin):
    """
    Class-based view mixin ensuring user belongs to allowed_roles.
    Enforces that the Accountant role is strictly read-only.
    """
    allowed_roles: Sequence[str] = ()

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()

        if self.allowed_roles and not has_role(request.user, *self.allowed_roles):
            raise PermissionDenied("User does not have required permissions.")

        # Enforce Accountant read-only constraint
        if is_accountant(request.user) and not (is_admin(request.user) or is_owner(request.user)):
            if request.method not in ('GET', 'HEAD', 'OPTIONS'):
                raise PermissionDenied("Accountant role is strictly read-only.")

        return super().dispatch(request, *args, **kwargs)


class SalesmanScopedMixin:
    """
    CBV mixin that automatically scopes get_queryset() to salesman's records.
    """
    salesman_field = 'assigned_salesman'

    def get_queryset(self):
        qs = super().get_queryset()
        return filter_salesman_queryset(self.request.user, qs, user_field=self.salesman_field)
