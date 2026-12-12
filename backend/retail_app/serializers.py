"""DRF serializers for multi-tenant auth, branches, submissions, and chatbot."""

from django.contrib.auth import authenticate
from rest_framework import serializers
from retail_app.models import Branch, BranchEntry, Tenant, UserProfile


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields = ["id", "name", "code"]


class BranchSerializer(serializers.ModelSerializer):
    tenant_name = serializers.CharField(source="tenant.name", read_only=True)

    class Meta:
        model = Branch
        fields = ["id", "tenant", "tenant_name", "city", "name", "branch_code"]
        read_only_fields = ["id", "tenant", "tenant_name"]


class BranchEntrySerializer(serializers.ModelSerializer):
    """Read/update serializer for BranchEntry records."""

    tenant_name = serializers.CharField(source="tenant.name", read_only=True)
    city = serializers.CharField(source="branch.city", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    branch_code = serializers.CharField(source="branch.branch_code", read_only=True)
    submitted_by_username = serializers.CharField(source="submitted_by.username", read_only=True)
    formatted_date = serializers.CharField(read_only=True)
    total_collection = serializers.FloatField(read_only=True)

    class Meta:
        model = BranchEntry
        fields = [
            "id",
            "reported_at",
            "formatted_date",
            "tenant",
            "tenant_name",
            "branch",
            "city",
            "branch_name",
            "branch_code",
            "cash_collection",
            "online_collection",
            "num_employees",
            "customer_feedback",
            "total_collection",
            "submitted_by_username",
            "synced_to_sheet",
            "created_at",
        ]
        read_only_fields = ["id", "tenant", "synced_to_sheet", "created_at"]


class ShopSubmitSerializer(serializers.ModelSerializer):
    """Validates daily shop submissions; branch_id is optional for staff (uses assigned branch)."""

    branch_id = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = BranchEntry
        fields = [
            "branch_id",
            "cash_collection",
            "online_collection",
            "num_employees",
            "customer_feedback",
        ]

    def validate_cash_collection(self, value):
        if value < 0:
            raise serializers.ValidationError("Cash collection cannot be negative.")
        return value

    def validate_online_collection(self, value):
        if value < 0:
            raise serializers.ValidationError("Online collection cannot be negative.")
        return value

    def validate_num_employees(self, value: int) -> int:
        if value < 1 or value > 5000:
            raise serializers.ValidationError("Number of employees must be between 1 and 5000.")
        return value

    def validate_customer_feedback(self, value: str) -> str:
        return value.strip()


class ChatRequestSerializer(serializers.Serializer):
    """Validates incoming owner chatbot questions."""

    question = serializers.CharField(min_length=1, max_length=1000, trim_whitespace=True)


class LoginSerializer(serializers.Serializer):
    """Validates username and password for DRF token login."""

    username = serializers.CharField(trim_whitespace=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        user = authenticate(
            request=self.context.get("request"),
            username=attrs.get("username"),
            password=attrs.get("password"),
        )
        if not user:
            raise serializers.ValidationError("Invalid username or password.")
        if not user.is_active:
            raise serializers.ValidationError("This user account is disabled.")
        attrs["user"] = user
        return attrs


def serialize_user_context(user) -> dict:
    """Return consistent user + tenant + role + branch payload for auth endpoints."""
    profile: UserProfile | None = getattr(user, "profile", None)
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_superuser": user.is_superuser,
        "is_staff": user.is_staff,
        "role": profile.role if profile else ("superuser" if user.is_superuser else None),
        "tenant": (
            {"id": profile.tenant.id, "name": profile.tenant.name, "code": profile.tenant.code}
            if profile
            else None
        ),
        "branch": (
            {
                "id": profile.branch.id,
                "city": profile.branch.city,
                "name": profile.branch.name,
                "branch_code": profile.branch.branch_code,
            }
            if profile and profile.branch
            else None
        ),
    }
