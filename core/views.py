from datetime import datetime
from django.contrib.auth import get_user_model
from django.contrib.auth import views as auth_views
from django.shortcuts import render, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import TemplateView

from core.models import AuditLog
from core.permissions import (
    RoleRequiredMixin,
    ROLE_ACCOUNTANT,
    ROLE_ADMIN,
    ROLE_OWNER,
    ROLE_SALESMAN,
    ROLE_PRODUCTION,
    get_role_redirect_url,
    is_salesman,
    is_admin,
    is_owner,
    is_production,
    is_accountant,
)
from core.services.dashboard import get_owner_dashboard_data


def get_demo_accounts_context():
    """
    Provide all active salesmen and demo account metadata dynamically
    for 1-click switcher on Login and Logout pages.
    """
    User = get_user_model()
    from masters.models import Customer
    salesmen_qs = User.objects.filter(groups__name='Salesman').order_by('username')
    salesmen_data = []
    for sm in salesmen_qs:
        custs = Customer.objects.filter(assigned_salesman=sm)
        count = custs.count()
        if sm.username == 'salesmanA':
            territory_label = "Madurai & South TN"
        elif sm.username == 'salesmanB':
            territory_label = "Inter-State (KA, KL, AP)"
        elif sm.username == 'salesmanC':
            territory_label = "Kongu (CBE, Erode, Salem)"
        elif sm.username == 'salesmanD':
            territory_label = "Chennai Metro & Coastal"
        elif sm.username == 'salesmanE':
            territory_label = "Central TN (Trichy, Delta)"
        elif sm.username == 'salesmanF':
            territory_label = "Southern Coast & Heritage"
        else:
            first_cust = custs.first()
            territory_label = f"{first_cust.city} ({count} accounts)" if first_cust else "Field Sales"

        display_name = (
            f"Salesman {sm.username[-1].upper()}"
            if (sm.username.startswith('salesman') and len(sm.username) == 9)
            else (sm.get_full_name() or sm.username)
        )
        salesmen_data.append({
            'username': sm.username,
            'display_name': display_name,
            'territory': territory_label,
            'account_count': count,
        })
    return {
        'demo_salesmen': salesmen_data,
    }


class StockFlowLoginView(auth_views.LoginView):
    """
    Matcha/vanilla login view with role-based redirects:
    - Salesman -> New order
    - Admin -> Order inbox
    - Production -> Production runs
    - Accountant -> Reports
    - Owner -> Dashboard
    """
    template_name = 'registration/login.html'
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(get_demo_accounts_context())
        return context

    def get_default_redirect_url(self):
        return get_role_redirect_url(self.request.user)

    def get_success_url(self):
        redirect_to = self.request.POST.get(
            self.redirect_field_name,
            self.request.GET.get(self.redirect_field_name, '')
        )
        if redirect_to and url_has_allowed_host_and_scheme(redirect_to, allowed_hosts={self.request.get_host()}):
            return redirect_to
        return self.get_default_redirect_url()


class StockFlowLogoutView(auth_views.LogoutView):
    """
    Logout view supporting GET and POST, rendering matcha/vanilla logged_out template.
    Always flushes session and logs out user on GET or POST so switching users works seamlessly.
    """
    template_name = 'registration/logged_out.html'
    http_method_names = ['get', 'post', 'options']

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            from django.contrib.auth import logout as auth_logout
            auth_logout(request)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(get_demo_accounts_context())
        return context


class DashboardView(RoleRequiredMixin, View):
    """
    Factory operations and owner console dashboard.
    Live refreshable via HTMX polling every 5s.
    Specialized roles (Salesman, Production, Accountant) are redirected
    to their dedicated landing pages instead of seeing restricted admin links.
    """
    template_name = 'home.html'
    allowed_roles = [ROLE_OWNER, ROLE_ADMIN, ROLE_SALESMAN, ROLE_PRODUCTION, ROLE_ACCOUNTANT]

    def get(self, request, *args, **kwargs):
        from core.permissions import get_user_roles
        user_roles = get_user_roles(request.user)

        # Redirect non-owner roles to their designated functional home:
        if ROLE_SALESMAN in user_roles and ROLE_OWNER not in user_roles:
            return redirect('order_new')
        if ROLE_ADMIN in user_roles and ROLE_OWNER not in user_roles:
            return redirect('order_inbox')
        if ROLE_PRODUCTION in user_roles and ROLE_OWNER not in user_roles:
            return redirect('production_runs')
        if ROLE_ACCOUNTANT in user_roles and ROLE_OWNER not in user_roles:
            return redirect('reports_dashboard')

        data = get_owner_dashboard_data()
        data['page_title'] = "Owner Operations Console"
        if request.headers.get('HX-Request') or request.GET.get('fragment'):
            return render(request, 'core/partials/dashboard_content.html', data)
        return render(request, self.template_name, data)


class DashboardFragmentView(RoleRequiredMixin, View):
    """
    HTMX polling endpoint returning live dashboard HTML fragment every 5s.
    """
    allowed_roles = [ROLE_OWNER, ROLE_ADMIN, ROLE_SALESMAN, ROLE_PRODUCTION, ROLE_ACCOUNTANT]

    def get(self, request, *args, **kwargs):
        data = get_owner_dashboard_data()
        return render(request, 'core/partials/dashboard_content.html', data)


class AuditViewerView(RoleRequiredMixin, View):
    """
    Immutable audit trail viewer.
    Restricted strictly to Owner and Admin roles (Accountant, Salesman, Production denied with 403).
    Filter by user, model/action, and date range.
    Displays human-readable before/after field changes.
    """
    allowed_roles = [ROLE_OWNER, ROLE_ADMIN]

    def get(self, request, *args, **kwargs):
        qs = AuditLog.objects.select_related('user').order_by('-timestamp', '-id')

        # Filters
        user_param = request.GET.get('user', '').strip()
        model_param = request.GET.get('model', '').strip()
        action_param = request.GET.get('action', '').strip()
        object_id_param = request.GET.get('object_id', '').strip()
        date_from = request.GET.get('date_from', '').strip()
        date_to = request.GET.get('date_to', '').strip()

        if user_param:
            qs = qs.filter(user_id=user_param)
        if model_param:
            qs = qs.filter(model_name__iexact=model_param)
        if action_param:
            qs = qs.filter(action__iexact=action_param)
        if object_id_param:
            qs = qs.filter(object_id=object_id_param)
        if date_from:
            try:
                df = datetime.strptime(date_from, '%Y-%m-%d').date()
                qs = qs.filter(timestamp__date__gte=df)
            except ValueError:
                pass
        if date_to:
            try:
                dt = datetime.strptime(date_to, '%Y-%m-%d').date()
                qs = qs.filter(timestamp__date__lte=dt)
            except ValueError:
                pass

        total_count = qs.count()
        logs_list = list(qs[:100])

        # Format human-readable diffs for each entry
        for entry in logs_list:
            formatted_diffs = []
            changes = entry.changes
            if isinstance(changes, dict):
                for field, val in changes.items():
                    if isinstance(val, dict) and ('before' in val or 'after' in val):
                        formatted_diffs.append({
                            'field': field,
                            'is_edit': True,
                            'before': val.get('before', '-'),
                            'after': val.get('after', '-'),
                        })
                    else:
                        formatted_diffs.append({
                            'field': field,
                            'is_edit': False,
                            'value': str(val),
                        })
            entry.formatted_diffs = formatted_diffs

        User = get_user_model()
        all_users = User.objects.filter(is_active=True).order_by('username')
        all_models = ['Order', 'Invoice', 'ProductionRun', 'Purchase', 'Payment', 'CreditNote', 'Dispatch', 'Item']
        all_actions = ['CREATE', 'UPDATE', 'APPROVE', 'CANCEL', 'DISPATCH', 'RECEIPT']

        context = {
            'page_title': "Audit Trail Viewer",
            'audit_logs': logs_list,
            'total_count': total_count,
            'all_users': all_users,
            'all_models': all_models,
            'all_actions': all_actions,
            'current_user': user_param,
            'current_model': model_param,
            'current_action': action_param,
            'current_date_from': date_from,
            'current_date_to': date_to,
        }
        return render(request, 'core/audit_viewer.html', context)


class ReportsDashboardView(RoleRequiredMixin, TemplateView):
    """
    Accountant and Management Reports dashboard.
    Accountant role is strictly read-only: POST is rejected with 403 Forbidden.
    """
    template_name = 'reports/dashboard.html'
    allowed_roles = [ROLE_ACCOUNTANT, ROLE_ADMIN, ROLE_OWNER]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = "Reports & Analytics"
        return context

    def post(self, request, *args, **kwargs):
        # Even if view implements post, Accountant is blocked by RoleRequiredMixin.dispatch
        return self.get(request, *args, **kwargs)


def home(request):
    """Fallback for existing home view."""
    return DashboardView.as_view()(request)


def service_worker(request):
    """Serve service worker from root for full app-shell scope."""
    from django.http import HttpResponse
    from django.conf import settings
    sw_path = settings.BASE_DIR / 'static' / 'sw.js'
    with open(sw_path, 'r', encoding='utf-8') as f:
        content = f.read()
    return HttpResponse(content, content_type='application/javascript')


def web_manifest(request):
    """Serve web manifest at root for PWA compatibility."""
    from django.http import HttpResponse
    from django.conf import settings
    manifest_path = settings.BASE_DIR / 'static' / 'manifest.json'
    with open(manifest_path, 'r', encoding='utf-8') as f:
        content = f.read()
    return HttpResponse(content, content_type='application/manifest+json')


def error_403(request, exception=None):
    return render(request, '403.html', {'page_title': '403 Access Denied'}, status=403)


def error_404(request, exception=None):
    return render(request, '404.html', {'page_title': '404 Page Not Found'}, status=404)


def error_500(request):
    return render(request, '500.html', {'page_title': '500 System Error'}, status=500)

