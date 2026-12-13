from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import caches
from django.db import connections
from django.test import override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient, APITestCase, APITransactionTestCase
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import RefreshToken

from apps.staff.models import EmployeeProfile


RESET_TEST_CACHES = {
    **settings.CACHES,
    "password_reset": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "staff-password-reset-tests",
    },
}


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    FRONTEND_PASSWORD_RESET_URL="https://frontend.example.test/reset-password",
    CACHES=RESET_TEST_CACHES,
)
class StaffPasswordResetTest(APITestCase):
    old_password = "Previous-Test-Lantern-19!"
    new_password = " New-Test-Compass-45! "

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            username="test_waiter",
            email="test-waiter@example.test",
            password=cls.old_password,
        )
        cls.profile = EmployeeProfile.objects.create(
            user=cls.user, role=EmployeeProfile.Role.WAITER
        )

    def setUp(self):
        caches["password_reset"].clear()

    def request_reset(self, email, **headers):
        return self.client.post(
            reverse("staff:password-reset"), {"email": email}, format="json", **headers
        )

    def reset_credentials(self):
        response = self.request_reset(self.user.email)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        link = urlsplit(mail.outbox[0].body.splitlines()[1])
        return {key: values[0] for key, values in parse_qs(link.fragment).items()}

    def confirm(self, credentials, **fields):
        return self.client.post(
            reverse("staff:password-reset-confirm"),
            {
                **credentials,
                "new_password": self.new_password,
                "new_password_confirm": self.new_password,
                **fields,
            },
            format="json",
        )

    def login(self, password):
        return self.client.post(
            reverse("staff:login"),
            {"username": self.user.username, "password": password},
            format="json",
        )

    def refresh(self, token):
        return self.client.post(
            reverse("staff:token-refresh"), {"refresh": token}, format="json"
        )

    def profile_status(self, token):
        response = self.client.get(
            reverse("staff:me"), HTTP_AUTHORIZATION=f"Bearer {token}"
        )
        return response.status_code

    def test_request_sends_link_to_saved_email_from_trusted_frontend_url(self):
        response = self.request_reset(f" {self.user.email.upper()} ")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"detail"})
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        link = urlsplit(mail.outbox[0].body.splitlines()[1])
        self.assertEqual(
            link._replace(fragment="").geturl(), settings.FRONTEND_PASSWORD_RESET_URL
        )
        self.assertEqual(set(parse_qs(link.fragment)), {"uid", "token"})

    def test_unknown_and_ineligible_accounts_get_same_response_without_mail(self):
        users = get_user_model().objects
        visitor = users.create_user("visitor", "visitor@example.test", self.old_password)
        inactive = users.create_user(
            "inactive", "inactive@example.test", self.old_password, is_active=False
        )
        unusable = users.create_user("external", "external@example.test")
        for user in (inactive, unusable):
            EmployeeProfile.objects.create(user=user, role=EmployeeProfile.Role.WAITER)

        expected = self.request_reset(self.user.email).json()
        for email in ("missing@example.test", visitor.email, inactive.email, unusable.email):
            with self.subTest(email=email):
                response = self.request_reset(email)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), expected)
        self.assertEqual(len(mail.outbox), 1)

    def test_legacy_duplicate_email_does_not_send_a_link(self):
        get_user_model().objects.create_user("other", self.user.email.upper())

        self.assertEqual(self.request_reset(self.user.email).status_code, 200)
        self.assertEqual(mail.outbox, [])

    def test_invalid_email_returns_field_error(self):
        for email in ("wrong", "   "):
            with self.subTest(email=email):
                response = self.request_reset(email)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(set(response.json()), {"email"})
        self.assertEqual(mail.outbox, [])

    @override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, "NUM_PROXIES": 0})
    def test_request_limits_client_ip_and_suppresses_repeated_mail(self):
        for attempt in range(5):
            response = self.request_reset(
                self.user.email.upper() if attempt else self.user.email,
                HTTP_X_FORWARDED_FOR=f"192.0.2.{attempt + 1}",
            )
            self.assertEqual(response.status_code, 200)

        response = self.request_reset(self.user.email)
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response["Retry-After"]), 0)
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, "NUM_PROXIES": 1})
    def test_one_trusted_proxy_uses_its_appended_client_address(self):
        for attempt in range(5):
            response = self.request_reset(
                self.user.email,
                HTTP_X_FORWARDED_FOR=f"198.51.100.{attempt + 1}, 192.0.2.1",
            )
            self.assertEqual(response.status_code, 200)

        same_ip = self.request_reset(
            self.user.email, HTTP_X_FORWARDED_FOR="198.51.100.10, 192.0.2.1"
        )
        other_ip = self.request_reset(
            self.user.email, HTTP_X_FORWARDED_FOR="198.51.100.10, 192.0.2.2"
        )
        self.assertEqual(same_ip.status_code, 429)
        self.assertEqual(other_ip.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

    def test_mail_failure_keeps_generic_response(self):
        with patch("apps.staff.services.send_mail", side_effect=OSError):
            with self.assertLogs("apps.staff.services", level="WARNING"):
                response = self.request_reset(self.user.email)
        unknown = self.request_reset("missing@example.test")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), unknown.json())
        self.assertEqual(mail.outbox, [])

    def test_confirmation_changes_password_rejects_reuse_and_keeps_role(self):
        credentials = self.reset_credentials()
        response = self.confirm(credentials, role="owner", is_superuser=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])

        reuse = self.confirm(credentials)
        self.assertEqual(reuse.status_code, 400)
        self.assertEqual(set(reuse.json()), {"token"})
        self.user.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertTrue(self.user.check_password(self.new_password))
        self.assertEqual(self.profile.role, EmployeeProfile.Role.WAITER)
        self.assertFalse(self.user.is_superuser)

    def test_invalid_and_expired_tokens_are_rejected(self):
        issued_at = datetime(2026, 1, 1)
        with patch.object(default_token_generator, "_now", return_value=issued_at):
            credentials = self.reset_credentials()
        expires_after = timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 1)
        with patch.object(
            default_token_generator, "_now", return_value=issued_at + expires_after
        ):
            expired = self.confirm(credentials)
        invalid = self.confirm({**credentials, "token": "invalid"})
        self.assertEqual(expired.status_code, 400)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(expired.json(), invalid.json())
        self.assertEqual(set(expired.json()), {"token"})

    def test_confirmation_rejects_invalid_uid_and_inactive_account(self):
        credentials = self.reset_credentials()
        out_of_range_uid = urlsafe_base64_encode(force_bytes(10**20))
        for uid in ("%%%", "invalid", out_of_range_uid):
            with self.subTest(uid=uid):
                response = self.confirm({**credentials, "uid": uid})
                self.assertEqual(response.status_code, 400)
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.assertEqual(self.confirm(credentials).status_code, 400)

    def test_mismatched_and_weak_passwords_return_field_errors(self):
        credentials = self.reset_credentials()
        mismatch = self.confirm(credentials, new_password_confirm="different")
        self.assertEqual(mismatch.status_code, 400)
        self.assertEqual(set(mismatch.json()), {"new_password_confirm"})
        for password in ("12345678", "         "):
            with self.subTest(password=password):
                weak = self.confirm(
                    credentials, new_password=password, new_password_confirm=password
                )
                self.assertEqual(weak.status_code, 400)
                self.assertEqual(set(weak.json()), {"new_password"})
        blank = self.confirm(credentials, new_password="", new_password_confirm="")
        self.assertEqual(blank.status_code, 400)
        self.assertEqual(set(blank.json()), {"new_password", "new_password_confirm"})
        self.assertEqual(self.confirm(credentials).status_code, 200)

    def test_reset_revokes_old_jwt_and_new_password_supports_login_and_refresh(self):
        old_login = self.login(self.old_password)
        self.assertEqual(old_login.status_code, 200)
        old_tokens = old_login.json()
        self.assertEqual(self.profile_status(old_tokens["access"]), 200)
        self.assertEqual(self.refresh(old_tokens["refresh"]).status_code, 200)

        self.assertEqual(self.confirm(self.reset_credentials()).status_code, 200)
        self.assertEqual(self.profile_status(old_tokens["access"]), 401)
        self.assertEqual(self.refresh(old_tokens["refresh"]).status_code, 401)
        self.assertEqual(self.login(self.old_password).status_code, 401)
        new_login = self.login(self.new_password)
        self.assertEqual(new_login.status_code, 200)
        refresh = self.refresh(new_login.json()["refresh"])
        self.assertEqual(refresh.status_code, 200)
        self.assertEqual(self.profile_status(refresh.json()["access"]), 200)

    def test_tokens_issued_before_password_binding_require_a_new_login(self):
        refresh = RefreshToken.for_user(self.user)
        del refresh[jwt_settings.REVOKE_TOKEN_CLAIM]

        self.assertEqual(self.profile_status(str(refresh.access_token)), 401)
        self.assertEqual(self.refresh(str(refresh)).status_code, 401)


@override_settings(CACHES=RESET_TEST_CACHES)
class ConcurrentStaffPasswordResetTest(APITransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_only_one_concurrent_confirmation_can_change_password(self):
        caches["password_reset"].clear()
        user = get_user_model().objects.create_user(
            "waiter", "waiter@example.test", "Old-Test-Satellite-29!"
        )
        EmployeeProfile.objects.create(user=user, role=EmployeeProfile.Role.WAITER)
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        barrier = Barrier(2)

        def confirm_password(password):
            try:
                barrier.wait(timeout=10)
                response = APIClient().post(
                    reverse("staff:password-reset-confirm"),
                    {
                        "uid": uid,
                        "token": token,
                        "new_password": password,
                        "new_password_confirm": password,
                    },
                    format="json",
                )
                return response.status_code, password
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as workers:
            confirmations = list(workers.map(
                confirm_password, ("New-Test-Compass-000!", "New-Test-Compass-111!")
            ))

        successful, rejected = sorted(confirmations)
        self.assertEqual((successful[0], rejected[0]), (200, 400))
        user.refresh_from_db()
        self.assertTrue(user.check_password(successful[1]))
