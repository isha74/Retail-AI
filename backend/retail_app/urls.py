"""URL routing for multi-tenant retail_app API endpoints and frontend pages."""

from django.urls import path
from retail_app.views import (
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
    index_view,
    owner_view,
    shop_view,
)

urlpatterns = [
    # Frontend views
    path("", index_view, name="home"),
    path("shop", shop_view, name="shop"),
    path("shop/", shop_view, name="shop-slash"),
    path("owner", owner_view, name="owner"),
    path("owner/", owner_view, name="owner-slash"),
    # Auth endpoints
    path("api/auth/login/", LoginAPIView.as_view(), name="api-login"),
    path("api/auth/me/", CurrentUserAPIView.as_view(), name="api-me"),
    path("api/auth/logout/", LogoutAPIView.as_view(), name="api-logout"),
    # Multi-tenant DRF API endpoints
    path("api/health/", HealthAPIView.as_view(), name="api-health"),
    path("api/branches/", BranchListCreateAPIView.as_view(), name="api-branches"),
    path("api/summary/", SummaryAPIView.as_view(), name="api-summary"),
    path("api/submit/", ShopSubmitAPIView.as_view(), name="api-submit"),
    path("api/chat/", OwnerChatAPIView.as_view(), name="api-chat"),
    path("api/entries/", BranchEntryListAPIView.as_view(), name="api-entries-list"),
    path("api/entries/<int:pk>/", BranchEntryDetailAPIView.as_view(), name="api-entries-detail"),
    path("api/export/excel/", ExportExcelAPIView.as_view(), name="api-export-excel"),
]
