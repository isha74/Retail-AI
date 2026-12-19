"""Multi-tenant RBAC tests for retail_app (Owner/Tenant Admin vs Branch Staff)."""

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
            # Domino's Nagpur branches: 12500 + 4500 + 9800 + 11200 + 8400 + 6100 = 52,500
            # Must NOT include Burger Hub's 99,999 in Nagpur!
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

            # Burger Hub owner sees only Burger Hub's Nagpur entry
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

        # Staff cannot access Owner-only endpoints
        self.assertEqual(
            self.client.post(
                "/api/chat/",
                {"question": "Nagpur cash?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {staff_token}",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get(
                "/api/summary/",
                HTTP_AUTHORIZATION=f"Token {staff_token}",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get(
                "/api/export/excel/",
                HTTP_AUTHORIZATION=f"Token {staff_token}",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Even if staff passes a Pune branch_id, server forces their assigned Sitabuldi branch
        pune_branch = Branch.objects.get(branch_code="PUN-01")
        with override_settings(DATA_MODE="local_excel", LOCAL_EXCEL_PATH=self.excel_path):
            submit = self.client.post(
                "/api/submit/",
                {
                    "branch_id": pune_branch.id,
                    "cash_collection": 2500,
                    "online_collection": 8000,
                    "num_employees": 19,
                    "customer_feedback": "Fresh crust",
                },
                format="json",
                HTTP_AUTHORIZATION=f"Token {staff_token}",
            )
            self.assertEqual(submit.status_code, status.HTTP_201_CREATED)
            self.assertEqual(submit.data["record"]["Branch Code"], "NGP-01")
            self.assertEqual(submit.data["record"]["City"], "Nagpur")
            self.assertTrue(self.excel_path.exists())

        # Staff entries list only shows Sitabuldi (2 seeded + 1 submitted = 3)
        staff_entries = self.client.get(
            "/api/entries/",
            HTTP_AUTHORIZATION=f"Token {staff_token}",
        )
        self.assertEqual(staff_entries.status_code, status.HTTP_200_OK)
        self.assertEqual(len(staff_entries.data), 3)

        # Domino's owner sees updated Nagpur cash (52500 + 2500 = 55000)
        dominos_token, _ = self._login("dominos_owner", "Owner@123")
        with override_settings(GEMINI_API_KEY=""):
            chat_after = self.client.post(
                "/api/chat/",
                {"question": "Nagpur cash collection?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {dominos_token}",
            )
            self.assertIn("₹55,000", chat_after.data["answer"])

    def test_superadmin_only_registration_cross_tenant_block_and_export(self):
        User = get_user_model()
        User.objects.create_superuser("super_admin", "sa@example.com", "SuperPass@123")

        dominos_token, _ = self._login("dominos_owner", "Owner@123")
        staff_token, _ = self._login("nagpur_staff", "Staff@123")

        # Non-superusers (Owner, Staff, Anonymous) CANNOT register franchises, shops, or users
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
            self.assertIn(
                self.client.post(
                    "/api/branches/",
                    {"city": "Nagpur", "name": "Wardha Road", "branch_code": "NGP-06"},
                    format="json",
                    **bad_headers,
                ).status_code,
                (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
            )

        # Superadmin registers a new Franchise (KFC) + its Owner + initial shops
        sa_token, sa_user = self._login("super_admin", "SuperPass@123")
        self.assertTrue(sa_user["is_superuser"])

        reg_resp = self.client.post(
            "/api/superadmin/tenants/",
            {
                "tenant_name": "KFC",
                "admin_username": "kfc_owner",
                "admin_password": "KfcOwner@123",
                "admin_email": "owner@kfc.demo",
                "branches": [
                    {"city": "Nagpur", "name": "Dharampeth", "branch_code": "KFC-NGP-01"},
                ],
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {sa_token}",
        )
        self.assertEqual(reg_resp.status_code, status.HTTP_201_CREATED)
        kfc_id = reg_resp.data["tenant"]["id"]

        # Superadmin adds another shop + staff login to KFC
        shop_resp = self.client.post(
            "/api/superadmin/branches/",
            {
                "tenant_id": kfc_id,
                "city": "Pune",
                "name": "FC Road",
                "branch_code": "KFC-PUN-01",
                "staff_username": "kfc_pune_staff",
                "staff_password": "KfcStaff@123",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {sa_token}",
        )
        self.assertEqual(shop_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(shop_resp.data["staff_user"]["username"], "kfc_pune_staff")
        kfc_branch_id = shop_resp.data["branch"]["id"]

        # Superadmin creates an extra staff user and /superadmin page loads
        self.assertEqual(self.client.get("/superadmin").status_code, 200)
        extra_user = self.client.post(
            "/api/superadmin/users/",
            {
                "tenant_id": kfc_id,
                "role": "staff",
                "branch_id": kfc_branch_id,
                "username": "kfc_pune_staff2",
                "password": "KfcStaff@123",
            },
            format="json",
            HTTP_AUTHORIZATION=f"Token {sa_token}",
        )
        self.assertEqual(extra_user.status_code, status.HTTP_201_CREATED)
        self.assertEqual(extra_user.data["user"]["role"], "staff")

        # Newly created KFC staff submits data & KFC owner chats on only KFC data
        kfc_staff_token, _ = self._login("kfc_pune_staff", "KfcStaff@123")
        with override_settings(DATA_MODE="local_excel", LOCAL_EXCEL_PATH=self.excel_path):
            kfc_submit = self.client.post(
                "/api/submit/",
                {
                    "cash_collection": 7700,
                    "online_collection": 12300,
                    "num_employees": 14,
                    "customer_feedback": "Crispy chicken",
                },
                format="json",
                HTTP_AUTHORIZATION=f"Token {kfc_staff_token}",
            )
            self.assertEqual(kfc_submit.status_code, status.HTTP_201_CREATED)
            self.assertEqual(kfc_submit.data["record"]["Tenant"], "KFC")

        kfc_owner_token, _ = self._login("kfc_owner", "KfcOwner@123")
        with override_settings(GEMINI_API_KEY=""):
            kfc_chat = self.client.post(
                "/api/chat/",
                {"question": "Pune cash collection?"},
                format="json",
                HTTP_AUTHORIZATION=f"Token {kfc_owner_token}",
            )
            self.assertEqual(kfc_chat.status_code, status.HTTP_200_OK)
            self.assertIn("₹7,700", kfc_chat.data["answer"])
            self.assertEqual(kfc_chat.data["row_count"], 1)

        # Cross-tenant entry lookup must return 404 for Domino's owner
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
