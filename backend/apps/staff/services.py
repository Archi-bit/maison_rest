import logging
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import caches
from django.core.mail import send_mail
from django.db import transaction
from django.utils.crypto import salted_hmac
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from apps.staff.permissions import is_active_employee


logger = logging.getLogger(__name__)


def send_staff_password_reset(email):
    email_key = salted_hmac("staff-password-reset", email.casefold()).hexdigest()
    if not caches["password_reset"].add(f"recipient_{email_key}", True, 300):
        return

    accounts = list(
        get_user_model().objects.select_related("employee_profile")
        .filter(email__iexact=email)
        .order_by("pk")[:2]
    )
    if len(accounts) != 1:
        return

    user = accounts[0]
    if not is_active_employee(user) or not user.has_usable_password():
        return

    reset_params = urlencode({
        "uid": urlsafe_base64_encode(force_bytes(user.pk)),
        "token": default_token_generator.make_token(user),
    })
    # URL fragments stay in the browser and are omitted from HTTP requests.
    reset_url = urlsplit(settings.FRONTEND_PASSWORD_RESET_URL)
    link = reset_url._replace(fragment=reset_params).geturl()
    try:
        send_mail(
            "Восстановление пароля сотрудника MAISON",
            f"Чтобы установить новый пароль, откройте ссылку:\n{link}\n\n"
            "Если вы не запрашивали восстановление, проигнорируйте письмо.",
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
        )
    except OSError:
        logger.warning("Staff password reset email delivery failed.")


@transaction.atomic
def reset_staff_password(uid, token, new_password):
    try:
        user_id = int(urlsafe_base64_decode(uid))
    except ValueError:
        return False

    # Lock before checking the token so concurrent confirmations cannot both use it.
    user = (
        get_user_model().objects.select_for_update().filter(pk=user_id).first()
    )
    if (
        not is_active_employee(user)
        or not user.has_usable_password()
        or not default_token_generator.check_token(user, token)
    ):
        return False

    password_validation.validate_password(new_password, user=user)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    return True
