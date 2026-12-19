"""Multi-tenant RBAC tests for pure-backend retail_app API."""

import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from retail_app.models import Branch, BranchEntry, Tenant
from retail_app.services.sheet_sync import seed_sample_entries


class MultiTenantRBACTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.excel_path = Path(self.tmp_dir.name) / "RetailAI_Data.xlsx"
        seed_sample_entries()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _login(self, username: str, password: str) -> tuple[str, dict]:
        resp = self.client.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return resp.data["token"], resp.data["user"]

    def test_tenant_isolation_in_owner_chatbot_and_summary(self):
        dominos_token, dominos_user = self._login("dominos_owner", "Owner@123")
        burger_token, _ = self._login("burger_owner", "Owner@123")

        self.assertEqual(dominos_user["role"], "owner")
        self.assertEqual(dominos_user["tenant"]["name"], "Domino's")

        with override_settings(GEMINI_API_KEY=""):
            dom_chat = self.client.post(
                "/api/chat/",
                {"question": "Nagpur cash collection?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {dominos_token}",
            )
            self.assertEqual(dom_chat.status_code, status.HTTP_200_OK)
            self.assertEqual(dom_chat.data["tenant"], "Domino's")
            self.assertEqual(dom_chat.data["row_count"], 10)
            self.assertIn("₹52,500", dom_chat.data["answer"])
            self.assertNotIn("99,999", dom_chat.data["answer"])

            bh_chat = self.client.post(
                "/api/chat/",
                {"question": "Nagpur cash collection?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {burger_token}",
            )
            self.assertEqual(bh_chat.status_code, status.HTTP_200_OK)
            self.assertEqual(bh_chat.data["tenant"], "Burger Hub")
            self.assertEqual(bh_chat.data["row_count"], 1)
            self.assertIn("₹99,999", bh_chat.data["answer"])

    def test_staff_submit_and_role_permissions(self):
        staff_token, staff_user = self._login("nagpur_staff", "Staff@123")
        self.assertEqual(staff_user["role"], "staff")
        self.assertEqual(staff_user["branch"]["branch_code"], "NGP-01")

        # Staff cannot access Owner-only endpoints (chat, summary, export, branch creation, user creation)
        for method, url, payload in (
            ("post", "/api/chat/", {"question": "Nagpur cash?"}),
            ("get", "/api/summary/", None),
            ("get", "/api/export/excel/", None),
            ("post", "/api/branches/", {"city": "Nagpur", "name": "Test", "branch_code": "TST-1"}),
            ("post", "/api/users/", {"role": "staff", "username": "x", "password": "Password@1"}),
        ):
            fn = getattr(self.client, method)
            resp = fn(url, payload, format="json", HTTP_AUTHORIZATION=f"Token {staff_token}")
            self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

        # Even if staff passes a Pune branch_id, server forces their assigned Sitabuldi branch
        pune_branch = Branch.objects.get(branch_code="PUN-01")
        with override_settings(DATA_MODE="local_excel", LOCAL_EXCEL_PATH=self.excel_path):
            # Rating outside 1..5 is rejected
            bad_rating = self.client.post(
                "/api/submit/",
                {
                    "cash_collection": 2500,
                    "online_collection": 8000,
                    "total_orders": 30,
                    "num_employees": 19,
                    "customer_rating": 6,
                },
                format="json",
                HTTP_AUTHORIZATION=f"Token {staff_token}",
            )
            self.assertEqual(bad_rating.status_code, status.HTTP_400_BAD_REQUEST)

            submit = self.client.post(
                "/api/submit/",
                {
                    "branch_id": pune_branch.id,
                    "cash_collection": 2500,
                    "online_collection": 8000,
                    "total_orders": 40,
                    "num_employees": 19,
                    "customer_rating": 5,
                    "customer_feedback": "Fresh crust",
                },
                format="json",
                HTTP_AUTHORIZATION=f"Token {staff_token}",
            )
            self.assertEqual(submit.status_code, status.HTTP_201_CREATED)
            self.assertEqual(submit.data["record"]["Branch Code"], "NGP-01")
            self.assertEqual(submit.data["record"]["City"], "Nagpur")
            self.assertEqual(submit.data["record"]["Total Orders"], 40)
            self.assertEqual(submit.data["record"]["Customer Rating"], 5)
            self.assertTrue(bool(submit.data["record"]["Date"]))
            self.assertTrue(self.excel_path.exists())

        staff_entries = self.client.get(
            "/api/entries/",
            HTTP_AUTHORIZATION=f"Token {staff_token}",
        )
        self.assertEqual(staff_entries.status_code, status.HTTP_200_OK)
        self.assertEqual(len(staff_entries.data), 3)

        dominos_token, _ = self._login("dominos_owner", "Owner@123")
        with override_settings(GEMINI_API_KEY=""):
            chat_after = self.client.post(
                "/api/chat/",
                {"question": "Nagpur cash collection?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {dominos_token}",
            )
            self.assertIn("₹55,000", chat_after.data["answer"])

    def test_superadmin_creates_tenant_then_owner_creates_shops_staff_and_extra_admin(self):
        User = get_user_model()
        User.objects.create_superuser("super_admin", "sa@example.com", "SuperPass@123")

        dominos_token, _ = self._login("dominos_owner", "Owner@123")
        staff_token, _ = self._login("nagpur_staff", "Staff@123")

        # Non-superadmins cannot register a brand/tenant
        for bad_headers in (
            {},
            {"HTTP_AUTHORIZATION": f"Token {dominos_token}"},
            {"HTTP_AUTHORIZATION": f"Token {staff_token}"},
        ):
            self.assertIn(
                self.client.post(
                    "/api/superadmin/tenants/",
                    {
                        "tenant_name": "Rogue Brand",
                        "admin_username": "rogue_owner",
                        "admin_password": "Password@123",
                    },
                    format="json",
                    **bad_headers,
                ).status_code,
                (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
            )

        # 1. Superadmin creates 1 Franchise (KFC) + its Tenant Admin username/password
        sa_token, sa_user = self._login("super_admin", "SuperPass@123")
        self.assertTrue(sa_user["is_superuser"])

        reg_resp = self.client.post(
            "/api/superadmin/tenants/",
            {
                "tenant_name": "KFC",
                "admin_username": "kfc_owner",
                "admin_password": "KfcOwner@123",
                "admin_email": "owner@kfc.demo",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {sa_token}",
        )
        self.assertEqual(reg_resp.status_code, status.HTTP_201_CREATED)
        kfc_id = reg_resp.data["tenant"]["id"]

        # 2. Tenant Admin (kfc_owner) logs in and creates multiple shops (2, 3, 4...) in KFC
        kfc_owner_token, _ = self._login("kfc_owner", "KfcOwner@123")

        shop1 = self.client.post(
            "/api/branches/",
            {
                "city": "Nagpur",
                "name": "Dharampeth",
                "branch_code": "KFC-NGP-01",
                "staff_username": "kfc_ngp_staff",
                "staff_password": "KfcStaff@123",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {kfc_owner_token}",
        )
        self.assertEqual(shop1.status_code, status.HTTP_201_CREATED)
        self.assertEqual(shop1.data["tenant_name"], "KFC")
        self.assertEqual(shop1.data["staff_user"]["username"], "kfc_ngp_staff")

        shop2 = self.client.post(
            "/api/branches/",
            {"city": "Pune", "name": "FC Road", "branch_code": "KFC-PUN-01"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {kfc_owner_token}",
        )
        self.assertEqual(shop2.status_code, status.HTTP_201_CREATED)
        shop2_id = shop2.data["id"]

        # 3. Tenant Admin creates Staff AND an Extra Admin inside KFC
        pune_staff = self.client.post(
            "/api/users/",
            {
                "role": "staff",
                "branch_id": shop2_id,
                "username": "kfc_pune_staff",
                "password": "KfcStaff@123",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {kfc_owner_token}",
        )
        self.assertEqual(pune_staff.status_code, status.HTTP_201_CREATED)
        self.assertEqual(pune_staff.data["user"]["tenant"]["id"], kfc_id)

        extra_admin = self.client.post(
            "/api/users/",
            {
                "role": "owner",
                "username": "kfc_helper_admin",
                "password": "KfcHelper@123",
                "email": "helper@kfc.demo",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {kfc_owner_token}",
        )
        self.assertEqual(extra_admin.status_code, status.HTTP_201_CREATED)
        self.assertEqual(extra_admin.data["user"]["role"], "owner")

        # Even if kfc_owner passes Domino's tenant_id, backend ignores it and stays in KFC
        dominos_tenant = Tenant.objects.get(code="dominos")
        dominos_branch = Branch.objects.filter(tenant=dominos_tenant).first()
        cross_staff = self.client.post(
            "/api/users/",
            {
                "tenant_id": dominos_tenant.id,
                "role": "staff",
                "branch_id": dominos_branch.id,
                "username": "hijack_staff",
                "password": "Password@123",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {kfc_owner_token}",
        )
        self.assertEqual(cross_staff.status_code, status.HTTP_400_BAD_REQUEST)

        # 4. Extra Admin logs in and creates a 3rd KFC shop!
        helper_token, _ = self._login("kfc_helper_admin", "KfcHelper@123")
        shop3 = self.client.post(
            "/api/branches/",
            {"city": "Chandrapur", "name": "Civil Lines", "branch_code": "KFC-CHP-01"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {helper_token}",
        )
        self.assertEqual(shop3.status_code, status.HTTP_201_CREATED)

        # 5. Staff submits data, and Extra Admin can chat on KFC data
        kfc_staff_token, _ = self._login("kfc_pune_staff", "KfcStaff@123")
        with override_settings(DATA_MODE="local_excel", LOCAL_EXCEL_PATH=self.excel_path):
            kfc_submit = self.client.post(
                "/api/submit/",
                {
                    "cash_collection": 7700,
                    "online_collection": 12300,
                    "total_orders": 50,
                    "num_employees": 14,
                    "customer_rating": 4,
                    "customer_feedback": "Crispy chicken",
                },
                format="json",
                HTTP_AUTHORIZATION=f"Token {kfc_staff_token}",
            )
            self.assertEqual(kfc_submit.status_code, status.HTTP_201_CREATED)
            self.assertEqual(kfc_submit.data["record"]["Tenant"], "KFC")

        with override_settings(GEMINI_API_KEY=""):
            kfc_chat = self.client.post(
                "/api/chat/",
                {"question": "Pune cash collection?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {helper_token}",
            )
            self.assertEqual(kfc_chat.status_code, status.HTTP_200_OK)
            self.assertIn("₹7,700", kfc_chat.data["answer"])
            self.assertEqual(kfc_chat.data["row_count"], 1)

            kfc_orders_chat = self.client.post(
                "/api/chat/",
                {"question": "Pune total orders?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {helper_token}",
            )
            self.assertEqual(kfc_orders_chat.status_code, status.HTTP_200_OK)
            self.assertIn("50 orders", kfc_orders_chat.data["answer"])

            kfc_rating_chat = self.client.post(
                "/api/chat/",
                {"question": "What is the customer rating?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {helper_token}",
            )
            self.assertEqual(kfc_rating_chat.status_code, status.HTTP_200_OK)
            self.assertIn("4.0 / 5", kfc_rating_chat.data["answer"])

        # 6. Owner updates a team member & checks cross-tenant isolation
        pune_staff_id = pune_staff.data["user"]["id"]
        patch_user = self.client.patch(
            f"/api/users/{pune_staff_id}/",
            {"email": "updated_pune@kfc.demo"},
            format="json",
            HTTP_AUTHORIZATION=f"Token {kfc_owner_token}",
        )
        self.assertEqual(patch_user.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_user.data["user"]["email"], "updated_pune@kfc.demo")

        burger_tenant = Tenant.objects.get(code="burgerhub")
        burger_entry = BranchEntry.objects.filter(tenant=burger_tenant).first()
        cross_resp = self.client.get(
            f"/api/entries/{burger_entry.id}/",
            HTTP_AUTHORIZATION=f"Token {dominos_token}",
        )
        self.assertEqual(cross_resp.status_code, status.HTTP_404_NOT_FOUND)

        export_resp = self.client.get(
            "/api/export/excel/",
            HTTP_AUTHORIZATION=f"Token {dominos_token}",
        )
        self.assertEqual(export_resp.status_code, status.HTTP_200_OK)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            export_resp["Content-Type"],
        )
