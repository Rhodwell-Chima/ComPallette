"""Database-serialized credential cooldown shared by every Django login surface."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from .models import AuditEntry, LoginAttemptState

FAILURE_LIMIT = 5
COOLDOWN = timedelta(minutes=5)


def security_audit(action, user, actor=None):
    AuditEntry.objects.create(
        timestamp=int(timezone.now().timestamp() * 1000), action=action,
        actor=actor.get_username()[:64] if actor else 'SYSTEM_AUTH', actor_user=actor,
        entity_type='user', entity_id=str(user.pk), metadata={},
    )


class CooldownBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        user_model = get_user_model()
        username = username if username is not None else kwargs.get(user_model.USERNAME_FIELD)
        maximum = user_model._meta.get_field(user_model.USERNAME_FIELD).max_length or 150
        if (not isinstance(username, str) or not 0 < len(username) <= maximum
                or not isinstance(password, str) or len(password) > 4096):
            return None

        with transaction.atomic():
            try:
                # The user exists before its lazily created state: this lock also
                # serializes the very first concurrent failures and admin reset.
                user = user_model._default_manager.select_for_update().get(
                    **{user_model.USERNAME_FIELD: username})
            except user_model.DoesNotExist:
                # Retain ModelBackend's unknown-user hashing. Discard any result
                # if an account was created concurrently after the locked lookup.
                super().authenticate(request, username=username, password=password)
                return None

            state, _ = LoginAttemptState.objects.get_or_create(user=user)
            now = timezone.now()
            recovering = bool(state.failed_attempts or state.locked_until)
            locked = state.locked_until is not None and now < state.locked_until
            if state.locked_until is not None and not locked:
                state.failed_attempts = 0
                state.locked_until = None

            # Never recursively call django.authenticate(). Check the real hash
            # for inactive and locked users too, but deny every locked attempt.
            authenticated = super().authenticate(request, username=username, password=password)
            if locked:
                return None
            if authenticated is not None:
                state.failed_attempts = 0
                state.locked_until = None
                state.save(update_fields=['failed_attempts', 'locked_until', 'updated_at'])
                if recovering:
                    security_audit('LOGIN_RECOVERED', user, actor=authenticated)
                return authenticated

            state.failed_attempts = min(FAILURE_LIMIT, state.failed_attempts + 1)
            if state.failed_attempts == FAILURE_LIMIT:
                state.locked_until = timezone.now() + COOLDOWN
                security_audit('LOGIN_LOCKED', user)
            state.save(update_fields=['failed_attempts', 'locked_until', 'updated_at'])
            return None


@transaction.atomic
def reset_login_cooldowns(actor, user_ids):
    """Explicit maintenance action; grants neither account access nor a session."""
    if not (actor.is_active and actor.is_staff and actor.is_superuser):
        raise PermissionDenied('Only active superusers can reset account cooldowns.')
    users = get_user_model()._default_manager.select_for_update().filter(pk__in=user_ids).order_by('pk')
    reset_ids = []
    for user in users:
        state = LoginAttemptState.objects.filter(user=user).first()
        if state is None:
            continue
        state.failed_attempts = 0
        state.locked_until = None
        state.save(update_fields=['failed_attempts', 'locked_until', 'updated_at'])
        security_audit('LOGIN_COOLDOWN_RESET', user, actor=actor)
        reset_ids.append(user.pk)
    return reset_ids
