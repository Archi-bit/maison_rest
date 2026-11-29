from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse
from rest_framework.test import APITestCase

from apps.staff.models import EmployeeProfile


class StaffAdminTest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.password = "test-password-for-waiter"
        cls.waiter = users.create_user("waiter", password=cls.password)
        cls.waiter_profile = EmployeeProfile.objects.create(
            user=cls.waiter, role=EmployeeProfile.Role.WAITER
        )
        cls.change_waiter_profile_url = reverse(
            "admin:staff_employeeprofile_change", args=[cls.waiter_profile.pk]
        )
        cls.other_staff = users.create_user("other_staff", is_staff=True)
        cls.profile_manager = users.create_user("manager", is_staff=True)
        cls.profile_manager.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="staff",
                codename__in=("add_employeeprofile", "change_employeeprofile"),
            )
        )

    def test_profile_manager_can_change_role_and_existing_jwt_sees_it(self):
        login = self.client.post(
            reverse("staff:login"),
            {"username": self.waiter.username, "password": self.password},
            format="json",
        )
        self.assertEqual(login.status_code, 200)
        access = login.json()["access"]
        self.client.force_login(self.profile_manager)

        response = self.client.post(
            self.change_waiter_profile_url,
            {
                "user": self.profile_manager.pk,
                "role": EmployeeProfile.Role.ADMIN,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.waiter_profile.refresh_from_db()
        self.assertEqual(self.waiter_profile.user_id, self.waiter.pk)
        self.assertEqual(self.waiter_profile.role, EmployeeProfile.Role.ADMIN)

        profile = self.client.get(
            reverse("staff:me"), HTTP_AUTHORIZATION=f"Bearer {access}"
        )
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["role"], EmployeeProfile.Role.ADMIN)

    def test_profile_manager_cannot_change_own_role(self):
        profile = EmployeeProfile.objects.create(
            user=self.profile_manager, role=EmployeeProfile.Role.WAITER
        )
        self.client.force_login(self.profile_manager)

        response = self.client.post(
            reverse("admin:staff_employeeprofile_change", args=[profile.pk]),
            {"role": EmployeeProfile.Role.OWNER},
        )

        self.assertEqual(response.status_code, 403)
        profile.refresh_from_db()
        self.assertEqual(profile.role, EmployeeProfile.Role.WAITER)

    def test_profile_manager_cannot_assign_own_profile(self):
        self.client.force_login(self.profile_manager)

        response = self.client.post(
            reverse("admin:staff_employeeprofile_add"),
            {
                "user": self.profile_manager.pk,
                "role": EmployeeProfile.Role.OWNER,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("user", response.context["adminform"].form.errors)
        self.assertFalse(
            EmployeeProfile.objects.filter(user=self.profile_manager).exists()
        )

    def test_restaurant_owner_cannot_change_profiles_without_permission(self):
        EmployeeProfile.objects.create(
            user=self.other_staff, role=EmployeeProfile.Role.OWNER
        )
        self.client.force_login(self.other_staff)

        response = self.client.post(
            self.change_waiter_profile_url,
            {"role": EmployeeProfile.Role.ADMIN},
        )

        self.assertEqual(response.status_code, 403)
        self.waiter_profile.refresh_from_db()
        self.assertEqual(self.waiter_profile.role, EmployeeProfile.Role.WAITER)

    def test_delegated_permissions_do_not_allow_account_changes(self):
        self.profile_manager.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="auth",
                codename__in=("add_user", "change_user", "delete_user"),
            )
        )
        self.client.force_login(self.profile_manager)

        response = self.client.post(
            reverse("admin:auth_user_change", args=[self.profile_manager.pk]),
            {"is_superuser": True},
        )
        self.assertEqual(response.status_code, 403)
        response = self.client.post(
            reverse("admin:auth_user_change", args=[self.waiter.pk]),
            {"is_staff": True, "is_active": False},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self.client.get(reverse("admin:auth_user_add")).status_code, 403
        )
        self.assertEqual(
            self.client.get(
                reverse("admin:auth_user_delete", args=[self.waiter.pk])
            ).status_code,
            403,
        )
        self.profile_manager.refresh_from_db()
        self.waiter.refresh_from_db()
        self.assertFalse(self.profile_manager.is_superuser)
        self.assertFalse(self.waiter.is_staff)
        self.assertTrue(self.waiter.is_active)
