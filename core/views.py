from django.contrib.auth import views as auth_views
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import TemplateView

from core.permissions import (
    RoleRequiredMixin,
    ROLE_ACCOUNTANT,
    ROLE_ADMIN,
    ROLE_OWNER,
    ROLE_SALESMAN,
    ROLE_PRODUCTION,
    get_role_redirect_url,
)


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
    redirect_authenticated_user = False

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
    """
    template_name = 'registration/logged_out.html'
    http_method_names = ['get', 'post', 'options']


class DashboardView(RoleRequiredMixin, TemplateView):
    """
    Factory operations dashboard.
    """
    template_name = 'home.html'
    allowed_roles = [ROLE_OWNER, ROLE_ADMIN, ROLE_SALESMAN, ROLE_PRODUCTION, ROLE_ACCOUNTANT]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['page_title'] = "Dashboard"
        return context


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
