from django.contrib.auth.models import Group, Permission

MODERATORS_GROUP = "Moderators"

ROLE_USER = "user"
ROLE_MODERATOR = "moderator"
ROLE_ADMIN = "admin"
ROLES = (ROLE_USER, ROLE_MODERATOR, ROLE_ADMIN)

MODERATOR_PERMISSIONS = [
    "view_report", "change_report", "delete_report",
    "view_reportstatuschange", "view_reportconfirmation",
]


def role_of(user):
    if user.is_superuser:
        return ROLE_ADMIN
    if user.is_staff:
        return ROLE_MODERATOR
    return ROLE_USER


def ensure_moderators_group():
    group, _created = Group.objects.get_or_create(name=MODERATORS_GROUP)
    perms = Permission.objects.filter(content_type__app_label="core", codename__in=MODERATOR_PERMISSIONS)
    group.permissions.set(perms)
    return group


def set_role(user, role):
    if role not in ROLES:
        raise ValueError(role)
    group = ensure_moderators_group()
    if role == ROLE_ADMIN:
        user.is_staff, user.is_superuser = True, True
        user.groups.remove(group)
    elif role == ROLE_MODERATOR:
        user.is_staff, user.is_superuser = True, False
        user.groups.add(group)
    else:
        user.is_staff, user.is_superuser = False, False
        user.groups.remove(group)
    user.save(update_fields=["is_staff", "is_superuser"])
