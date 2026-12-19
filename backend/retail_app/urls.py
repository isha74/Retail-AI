"""URL routing for pure-backend multi-tenant retail_app API endpoints."""

from django.urls import path
from retail_app.views import (
    BranchDetailAPIView,
    BranchEntryDetailAPIView,
    BranchEntryListAPIView,
    BranchListCreateAPIView,
    CurrentUserAPIView,
    ExportExcelAPIView,
    HealthAPIView,
    LoginAPIView,
    LogoutAPIView,
    OwnerChatAPIView,
    ShopSubmitAPIView,
    SummaryAPIView,
    SuperadminBranchListCreateAPIView,
    SuperadminTenantListCreateAPIView,
    SuperadminUserListCreateAPIView,
    TenantUserDetailAPIView,
    TenantUserListCreateAPIView,
)

urlpatterns = [
    # Health & Auth
    path("api/health/", HealthAPIView.as_view(), name="api-health"),
    path("api/auth/login/", LoginAPIView.as_view(), name="api-login"),
    path("api/auth/me/", CurrentUserAPIView.as_view(), name="api-me"),
    path("api/auth/logout/", LogoutAPIView.as_view(), name="api-logout"),
    # Superadmin onboarding (creates Brand/Tenant + first Tenant Admin)
    path("api/superadmin/tenants/", SuperadminTenantListCreateAPIView.as_view(), name="api-superadmin-tenants"),
    path("api/superadmin/branches/", SuperadminBranchListCreateAPIView.as_view(), name="api-superadmin-branches"),
    path("api/superadmin/users/", SuperadminUserListCreateAPIView.as_view(), name="api-superadmin-users"),
    # Tenant Admin (Owner) management: create as many shops & staff/extra-admins as needed
    path("api/branches/", BranchListCreateAPIView.as_view(), name="api-branches"),
    path("api/branches/<int:pk>/", BranchDetailAPIView.as_view(), name="api-branches-detail"),
    path("api/users/", TenantUserListCreateAPIView.as_view(), name="api-users"),
    path("api/users/<int:pk>/", TenantUserDetailAPIView.as_view(), name="api-users-detail"),
    # Daily shop submissions, owner analytics, AI chatbot, and Excel export
    path("api/summary/", SummaryAPIView.as_view(), name="api-summary"),
    path("api/submit/", ShopSubmitAPIView.as_view(), name="api-submit"),
    path("api/chat/", OwnerChatAPIView.as_view(), name="api-chat"),
    path("api/entries/", BranchEntryListAPIView.as_view(), name="api-entries-list"),
    path("api/entries/<int:pk>/", BranchEntryDetailAPIView.as_view(), name="api-entries-detail"),
    path("api/export/excel/", ExportExcelAPIView.as_view(), name="api-export-excel"),
]
