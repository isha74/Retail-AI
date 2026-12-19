"""Role-based multi-tenant DRF views and frontend page views for retail_app."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render
from rest_framework import generics, status
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from retail_app.models import Branch, BranchEntry, Tenant, UserProfile
from retail_app.permissions import IsSuperAdmin, IsTenantMember, IsTenantOwner, get_profile
from retail_app.serializers import (
    BranchEntrySerializer,
    BranchSerializer,
    ChatRequestSerializer,
    LoginSerializer,
    ShopSubmitSerializer,
    SuperadminCreateBranchSerializer,
    SuperadminCreateUserSerializer,
    SuperadminRegisterFranchiseSerializer,
    serialize_user_context,
)
from retail_app.services import analytics, chatbot, sheet_sync


def _resolve_tenant_for_owner(request) -> Tenant | None:
    """Return the active Tenant for an owner, or optional ?tenant_id for superuser."""
    profile = get_profile(request.user)
    if profile:
        return profile.tenant
    if request.user.is_superuser:
        tenant_id = request.query_params.get("tenant_id") or request.data.get("tenant_id")
        if tenant_id:
            return Tenant.objects.filter(id=tenant_id).first()
        return None
    raise PermissionDenied("No tenant profile assigned.")


class HealthAPIView(APIView):
    """Public health status for storage backend and AI engine."""

    def get(self, request):
        return Response(
            {
                "status": "ok",
                "storage_backend": sheet_sync.storage_label(),
                "gemini_configured": bool(settings.GEMINI_API_KEY),
            }
        )


class LoginAPIView(APIView):
    """Authenticate any user (Owner, Staff, or Superuser) and return a DRF Token."""

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, _ = Token.objects.get_or_create(user=user)
        return Response(
            {
                "token": token.key,
                "user": serialize_user_context(user),
            }
        )


class CurrentUserAPIView(APIView):
    """Return profile, tenant, role, and branch for the authenticated caller."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(serialize_user_context(request.user))


class LogoutAPIView(APIView):
    """Revoke the caller's DRF auth token."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response({"status": "logged_out"})


class BranchListCreateAPIView(generics.ListCreateAPIView):
    """List tenant branches for members; only Superadmin can register new shops."""

    serializer_class = BranchSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsSuperAdmin()]
        return [IsTenantMember()]

    def get_queryset(self):
        user = self.request.user
        profile = get_profile(user)
        if profile:
            if profile.role == UserProfile.ROLE_STAFF:
                return Branch.objects.filter(id=profile.branch_id)
            return Branch.objects.filter(tenant=profile.tenant)
        if user.is_superuser:
            qs = Branch.objects.select_related("tenant").all()
            tenant_id = self.request.query_params.get("tenant_id")
            if tenant_id:
                qs = qs.filter(tenant_id=tenant_id)
            return qs
        return Branch.objects.none()

    def perform_create(self, serializer):
        tenant_id = self.request.data.get("tenant_id") or self.request.data.get("tenant")
        tenant = Tenant.objects.filter(id=tenant_id).first() if tenant_id else None
        if tenant is None:
            raise ValidationError({"tenant_id": "Superadmin must provide a valid tenant_id."})
        serializer.save(tenant=tenant)


class SummaryAPIView(APIView):
    """Tenant Owner KPIs, city comparison, branch ranking, and recent entries."""

    permission_classes = [IsTenantOwner]

    def get(self, request):
        tenant = _resolve_tenant_for_owner(request)
        df = analytics.load_entries_dataframe(tenant=tenant)
        recent_qs = BranchEntry.objects.select_related("tenant", "branch", "submitted_by").order_by(
            "-reported_at", "-id"
        )
        if tenant is not None:
            recent_qs = recent_qs.filter(tenant=tenant)

        return Response(
            {
                "storage_backend": sheet_sync.storage_label(),
                "tenant": {"id": tenant.id, "name": tenant.name} if tenant else {"name": "All Tenants"},
                "overall": analytics.get_overall_summary(df),
                "cities": analytics.compare_cities(df),
                "branches": analytics.compare_branches(df),
                "recent_entries": [entry.to_sheet_dict() for entry in recent_qs[:15]],
            }
        )


class ShopSubmitAPIView(APIView):
    """Allow Staff (locked to assigned branch) or Owner (any branch in tenant) to submit."""

    permission_classes = [IsTenantMember]

    def post(self, request):
        serializer = ShopSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        profile = get_profile(request.user)
        if profile and profile.role == UserProfile.ROLE_STAFF:
            if not profile.branch:
                raise PermissionDenied("Your staff account has no assigned branch.")
            branch = profile.branch
            tenant = profile.tenant
        elif profile and profile.role == UserProfile.ROLE_OWNER:
            branch_id = data.get("branch_id")
            if not branch_id:
                raise ValidationError({"branch_id": "Owner must select a branch_id when submitting."})
            branch = Branch.objects.filter(id=branch_id, tenant=profile.tenant).first()
            if not branch:
                raise PermissionDenied("Selected branch does not belong to your tenant.")
            tenant = profile.tenant
        else:
            # Superuser
            branch_id = data.get("branch_id")
            branch = Branch.objects.select_related("tenant").filter(id=branch_id).first()
            if not branch:
                raise ValidationError({"branch_id": "Valid branch_id is required."})
            tenant = branch.tenant

        entry = BranchEntry.objects.create(
            tenant=tenant,
            branch=branch,
            submitted_by=request.user,
            cash_collection=data["cash_collection"],
            online_collection=data["online_collection"],
            num_employees=data["num_employees"],
            customer_feedback=data.get("customer_feedback", ""),
        )

        synced, sync_error = sheet_sync.sync_entry_to_sheet(entry)
        return Response(
            {
                "status": "saved",
                "id": entry.id,
                "storage_backend": sheet_sync.storage_label(),
                "synced_to_sheet": synced,
                "sync_error": sync_error,
                "record": entry.to_sheet_dict(),
            },
            status=status.HTTP_201_CREATED,
        )


class BranchEntryListAPIView(generics.ListAPIView):
    """List entries strictly scoped to the caller's Tenant (and Branch for staff)."""

    serializer_class = BranchEntrySerializer
    permission_classes = [IsTenantMember]

    def get_queryset(self):
        qs = BranchEntry.objects.select_related("tenant", "branch", "submitted_by").order_by(
            "-reported_at", "-id"
        )
        profile = get_profile(self.request.user)
        if profile:
            qs = qs.filter(tenant=profile.tenant)
            if profile.role == UserProfile.ROLE_STAFF:
                qs = qs.filter(branch=profile.branch)
        elif not self.request.user.is_superuser:
            return qs.none()

        city = self.request.query_params.get("city")
        branch_name = self.request.query_params.get("branch_name")
        branch_code = self.request.query_params.get("branch_code")
        if city:
            qs = qs.filter(branch__city__iexact=city.strip())
        if branch_name:
            qs = qs.filter(branch__name__iexact=branch_name.strip())
        if branch_code:
            qs = qs.filter(branch__branch_code__iexact=branch_code.strip())
        return qs


class BranchEntryDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    """Retrieve, update, or delete an entry scoped to the Tenant Owner."""

    serializer_class = BranchEntrySerializer
    permission_classes = [IsTenantOwner]

    def get_queryset(self):
        qs = BranchEntry.objects.select_related("tenant", "branch", "submitted_by").all()
        profile = get_profile(self.request.user)
        if profile:
            return qs.filter(tenant=profile.tenant)
        if self.request.user.is_superuser:
            return qs
        return qs.none()


class OwnerChatAPIView(APIView):
    """Allow Tenant Admin (Owner) to chat with AI over ONLY their tenant's data."""

    permission_classes = [IsTenantOwner]

    def post(self, request):
        serializer = ChatRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        question = serializer.validated_data["question"]

        tenant = _resolve_tenant_for_owner(request)
        tenant_name = tenant.name if tenant else "All Tenants"
        df = analytics.load_entries_dataframe(tenant=tenant)
        result = chatbot.answer_owner_question(question, df, tenant_name=tenant_name)

        return Response(
            {
                "tenant": tenant_name,
                "question": question,
                "answer": result["answer"],
                "engine": result["engine"],
                "storage_backend": sheet_sync.storage_label(),
                "row_count": int(len(df)),
            }
        )


class ExportExcelAPIView(APIView):
    """Download Excel (.xlsx) report scoped to the Owner's tenant."""

    permission_classes = [IsTenantOwner]

    def get(self, request):
        tenant = _resolve_tenant_for_owner(request)
        workbook_bytes = sheet_sync.build_excel_bytes(tenant=tenant)
        filename = f"{tenant.code}_RetailAI_Data.xlsx" if tenant else "RetailAI_Data.xlsx"
        response = HttpResponse(
            workbook_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class SuperadminTenantListCreateAPIView(APIView):
    """Superadmin-only: list franchises or register a new Franchise + Tenant Admin + optional Shops."""

    permission_classes = [IsSuperAdmin]

    def get(self, request):
        tenants = Tenant.objects.prefetch_related("branches", "members__user", "entries").all()
        payload = []
        for tenant in tenants:
            owners = [
                m.user.username
                for m in tenant.members.all()
                if m.role == UserProfile.ROLE_OWNER
            ]
            payload.append(
                {
                    "id": tenant.id,
                    "name": tenant.name,
                    "code": tenant.code,
                    "owners": owners,
                    "branch_count": tenant.branches.count(),
                    "entry_count": tenant.entries.count(),
                    "branches": [
                        {
                            "id": b.id,
                            "city": b.city,
                            "name": b.name,
                            "branch_code": b.branch_code,
                        }
                        for b in tenant.branches.all()
                    ],
                }
            )
        return Response(payload)

    def post(self, request):
        serializer = SuperadminRegisterFranchiseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        User = get_user_model()

        with transaction.atomic():
            tenant = Tenant.objects.create(
                name=data["tenant_name"],
                code=data["tenant_code"],
            )
            admin_user = User.objects.create_user(
                username=data["admin_username"],
                email=data.get("admin_email", ""),
                password=data["admin_password"],
            )
            UserProfile.objects.create(
                user=admin_user,
                tenant=tenant,
                role=UserProfile.ROLE_OWNER,
            )
            created_branches = [
                Branch.objects.create(
                    tenant=tenant,
                    city=b["city"],
                    name=b["name"],
                    branch_code=b["branch_code"],
                )
                for b in data.get("branches", [])
            ]

        return Response(
            {
                "status": "registered",
                "tenant": {"id": tenant.id, "name": tenant.name, "code": tenant.code},
                "admin_user": {
                    "id": admin_user.id,
                    "username": admin_user.username,
                    "email": admin_user.email,
                    "role": UserProfile.ROLE_OWNER,
                },
                "branches": [
                    {
                        "id": b.id,
                        "city": b.city,
                        "name": b.name,
                        "branch_code": b.branch_code,
                    }
                    for b in created_branches
                ],
            },
            status=status.HTTP_201_CREATED,
        )


class SuperadminBranchListCreateAPIView(APIView):
    """Superadmin-only: list shops or register a shop (+ optional staff login) for a franchise."""

    permission_classes = [IsSuperAdmin]

    def get(self, request):
        qs = Branch.objects.select_related("tenant").prefetch_related("staff_members__user").all()
        tenant_id = request.query_params.get("tenant_id")
        if tenant_id:
            qs = qs.filter(tenant_id=tenant_id)
        return Response(
            [
                {
                    "id": b.id,
                    "tenant_id": b.tenant.id,
                    "tenant_name": b.tenant.name,
                    "city": b.city,
                    "name": b.name,
                    "branch_code": b.branch_code,
                    "staff_usernames": [m.user.username for m in b.staff_members.all()],
                }
                for b in qs
            ]
        )

    def post(self, request):
        serializer = SuperadminCreateBranchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        User = get_user_model()

        with transaction.atomic():
            branch = Branch.objects.create(
                tenant=data["tenant"],
                city=data["city"],
                name=data["name"],
                branch_code=data["branch_code"],
            )
            staff_user = None
            staff_username = data.get("staff_username", "").strip()
            if staff_username:
                staff_user = User.objects.create_user(
                    username=staff_username,
                    email=data.get("staff_email", ""),
                    password=data["staff_password"],
                )
                UserProfile.objects.create(
                    user=staff_user,
                    tenant=data["tenant"],
                    role=UserProfile.ROLE_STAFF,
                    branch=branch,
                )

        return Response(
            {
                "status": "created",
                "branch": {
                    "id": branch.id,
                    "tenant_id": data["tenant"].id,
                    "tenant_name": data["tenant"].name,
                    "city": branch.city,
                    "name": branch.name,
                    "branch_code": branch.branch_code,
                },
                "staff_user": (
                    {
                        "id": staff_user.id,
                        "username": staff_user.username,
                        "role": UserProfile.ROLE_STAFF,
                    }
                    if staff_user
                    else None
                ),
            },
            status=status.HTTP_201_CREATED,
        )


class SuperadminUserListCreateAPIView(APIView):
    """Superadmin-only: list or create Tenant Admin (owner) and Branch Staff logins."""

    permission_classes = [IsSuperAdmin]

    def get(self, request):
        qs = UserProfile.objects.select_related("user", "tenant", "branch").all()
        tenant_id = request.query_params.get("tenant_id")
        role = request.query_params.get("role")
        if tenant_id:
            qs = qs.filter(tenant_id=tenant_id)
        if role:
            qs = qs.filter(role=role)
        return Response([serialize_user_context(p.user) for p in qs])

    def post(self, request):
        serializer = SuperadminCreateUserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        User = get_user_model()

        with transaction.atomic():
            user = User.objects.create_user(
                username=data["username"],
                email=data.get("email", ""),
                password=data["password"],
            )
            UserProfile.objects.create(
                user=user,
                tenant=data["tenant"],
                role=data["role"],
                branch=data["branch"],
            )

        return Response(
            {
                "status": "created",
                "user": serialize_user_context(user),
            },
            status=status.HTTP_201_CREATED,
        )


def index_view(request):
    return render(request, "index.html")


def shop_view(request):
    return render(request, "shop.html")


def owner_view(request):
    return render(request, "owner.html")


def superadmin_view(request):
    return render(request, "superadmin.html")
