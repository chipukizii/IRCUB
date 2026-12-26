"""Session authentication and database-backed user/role administration APIs."""
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.services.events import record_audit_event
from backendcore.pagination import paginate_queryset
from backendcore.permissions import administrator_required
from backendcore.request_parsing import read_json_object
from backendcore.validation import is_valid_text_length
from accounts.serializers import serialize_user
from accounts.role_cache import get_role_collection, invalidate_role_collection_cache
from payers.models import Payer, PayerUser

User = get_user_model()


def _user_audit_state(user) -> dict:
    """Return safe user, role, and payer-link fields for audit history."""
    return {
        "username": user.get_username(),
        "is_active": user.is_active,
        "roles": sorted(user.groups.values_list("name", flat=True)),
        "payer_ids": sorted(user.payer_links.values_list("payer_id", flat=True)),
    }


def _group_audit_state(group) -> dict:
    """Return the role name and effective permission labels for audit history."""
    return {
        "name": group.name,
        "permissions": sorted(
            f"{permission.content_type.app_label}.{permission.codename}"
            for permission in group.permissions.select_related("content_type")
        ),
    }


@ensure_csrf_cookie
@require_GET
def csrf_cookie_view(request: HttpRequest) -> JsonResponse:
    """Issue a CSRF cookie and token before browser clients submit session-authenticated requests."""
    response = JsonResponse({"csrf_token": get_token(request)})
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response["Pragma"] = "no-cache"
    response["Expires"] = "0"
    return response


@require_POST
def login_view(request: HttpRequest) -> JsonResponse:
    """Authenticate a user and establish a secure Django session."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    username = payload.get("username")
    password = payload.get("password")
    if not isinstance(username, str) or not username.strip() or not isinstance(password, str):
        return JsonResponse(
            {"error": "username and password are required."},
            status=400,
        )
    identifier = username.strip()
    user = authenticate(request, username=identifier, password=password)
    if user is None and "@" in identifier and not User.objects.filter(
        username__iexact=identifier
    ).exists():
        matching_usernames = list(
            User.objects.filter(email__iexact=identifier)
            .values_list("username", flat=True)[:2]
        )
        if len(matching_usernames) == 1:
            user = authenticate(
                request,
                username=matching_usernames[0],
                password=password,
            )
    if user is None:
        return JsonResponse({"error": "Invalid username or password."}, status=401)
    login(request, user)
    return JsonResponse({"user": serialize_user(user)}, status=200)


@require_POST
def logout_view(request: HttpRequest) -> JsonResponse:
    """End the authenticated session after Django's CSRF middleware validates the request."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication is required."}, status=401)
    logout(request)
    return JsonResponse({"message": "Logged out successfully."}, status=200)


@require_GET
def current_user_view(request: HttpRequest) -> JsonResponse:
    """Return the active session identity and role names or an explicit 401 response."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication is required."}, status=401)
    return JsonResponse({"user": serialize_user(request.user)}, status=200)


@require_http_methods(["GET", "POST"])
@administrator_required
def role_collection_view(request: HttpRequest) -> JsonResponse:
    """List database roles or create/update a role and its dynamically assigned permissions."""
    if request.method == "GET":
        return JsonResponse(get_role_collection(), status=200)

    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    name = payload.get("name")
    permission_names = payload.get("permissions")
    if not is_valid_text_length(name):
        return JsonResponse({"error": "name must be between 5 and 20 characters."}, status=400)
    if not isinstance(permission_names, list) or any(
        not isinstance(permission_name, str) for permission_name in permission_names
    ):
        return JsonResponse({"error": "permissions must be an array of app_label.codename strings."}, status=400)

    requested = set(permission_names)
    parsed = [permission.split(".", 1) for permission in requested]
    if any(len(parts) != 2 or not all(parts) for parts in parsed):
        return JsonResponse({"error": "Each permission must use the app_label.codename format."}, status=400)
    query = Permission.objects.none()
    for app_label, codename in parsed:
        query = query | Permission.objects.filter(
            content_type__app_label=app_label,
            codename=codename,
        )
    permissions = list(query.distinct())
    found = {f"{permission.content_type.app_label}.{permission.codename}" for permission in permissions}
    unknown = sorted(requested - found)
    if unknown:
        return JsonResponse({"error": "Unknown permissions.", "permissions": unknown}, status=400)

    with transaction.atomic():
        group, created = Group.objects.get_or_create(name=name.strip())
        before = {} if created else _group_audit_state(group)
        group.permissions.set(permissions)
        record_audit_event(
            actor=request.user,
            action="role.created" if created else "role.updated",
            entity=group,
            before=before,
            after=_group_audit_state(group),
        )
    invalidate_role_collection_cache()
    return JsonResponse(
        {"id": group.pk, "name": group.name, "permissions": sorted(found)},
        status=200,
    )


@require_http_methods(["GET", "POST"])
@administrator_required
def user_collection_view(request: HttpRequest) -> JsonResponse:
    """List users with pagination or create a user with validated credentials and role assignments."""
    if request.method == "GET":
        try:
            page = paginate_queryset(
                request,
                User.objects.prefetch_related("groups", "payer_links").order_by("id"),
            )
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        page["results"] = [serialize_user(user) for user in page["results"]]
        return JsonResponse(page, status=200)

    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    username = payload.get("username")
    password = payload.get("password")
    email = payload.get("email", "")
    role_names = payload.get("roles", [])
    if not isinstance(username, str) or not username.strip() or len(username.strip()) > 150:
        return JsonResponse({"error": "A username of 1 to 150 characters is required."}, status=400)
    if not isinstance(password, str):
        return JsonResponse({"error": "password is required."}, status=400)
    if not isinstance(email, str) or len(email) > 254:
        return JsonResponse({"error": "email must be a string of at most 254 characters."}, status=400)
    if email.strip():
        try:
            validate_email(email.strip())
        except ValidationError:
            return JsonResponse({"error": "email must be a valid email address."}, status=400)
    if not isinstance(role_names, list) or any(not isinstance(role, str) for role in role_names):
        return JsonResponse({"error": "roles must be an array of role names."}, status=400)
    payer_ids = payload.get("payer_ids", [])
    if not isinstance(payer_ids, list) or any(
        not isinstance(payer_id, int) or isinstance(payer_id, bool) for payer_id in payer_ids
    ):
        return JsonResponse({"error": "payer_ids must be an array of integer payer IDs."}, status=400)

    user = User(username=username.strip(), email=email.strip())
    try:
        validate_password(password, user=user)
    except ValidationError as exc:
        return JsonResponse({"errors": exc.messages}, status=400)
    roles = list(Group.objects.filter(name__in=set(role_names)))
    if len(roles) != len(set(role_names)):
        return JsonResponse({"error": "One or more requested roles do not exist."}, status=400)
    payers = list(Payer.objects.filter(id__in=set(payer_ids)))
    if len(payers) != len(set(payer_ids)):
        return JsonResponse({"error": "One or more requested payer IDs do not exist."}, status=400)
    if User.objects.filter(username__iexact=username.strip()).exists():
        return JsonResponse({"error": "A user with this username already exists."}, status=409)

    with transaction.atomic():
        user.set_password(password)
        user.save()
        user.groups.set(roles)
        PayerUser.objects.bulk_create(
            [PayerUser(user=user, payer=payer) for payer in payers]
        )
        record_audit_event(
            actor=request.user,
            action="user.created",
            entity=user,
            after=_user_audit_state(user),
        )
    return JsonResponse({"user": serialize_user(user)}, status=201)


@require_http_methods(["PATCH"])
@administrator_required
def user_detail_view(request: HttpRequest, user_id: int) -> JsonResponse:
    """Update a user's active state and role assignments without exposing password fields."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    try:
        user = User.objects.prefetch_related("groups", "payer_links").get(pk=user_id)
    except User.DoesNotExist:
        return JsonResponse({"error": "User does not exist."}, status=404)

    if "is_active" in payload:
        if not isinstance(payload["is_active"], bool):
            return JsonResponse({"error": "is_active must be a boolean."}, status=400)
        user.is_active = payload["is_active"]
    roles = None
    if "roles" in payload:
        role_names = payload["roles"]
        if not isinstance(role_names, list) or any(not isinstance(role, str) for role in role_names):
            return JsonResponse({"error": "roles must be an array of role names."}, status=400)
        roles = list(Group.objects.filter(name__in=set(role_names)))
        if len(roles) != len(set(role_names)):
            return JsonResponse({"error": "One or more requested roles do not exist."}, status=400)
    payers = None
    if "payer_ids" in payload:
        payer_ids = payload["payer_ids"]
        if not isinstance(payer_ids, list) or any(
            not isinstance(payer_id, int) or isinstance(payer_id, bool) for payer_id in payer_ids
        ):
            return JsonResponse({"error": "payer_ids must be an array of integer payer IDs."}, status=400)
        payers = list(Payer.objects.filter(id__in=set(payer_ids)))
        if len(payers) != len(set(payer_ids)):
            return JsonResponse({"error": "One or more requested payer IDs do not exist."}, status=400)
    if not {"is_active", "roles", "payer_ids"}.intersection(payload):
        return JsonResponse({"error": "Provide is_active, roles, and/or payer_ids to update."}, status=400)

    before = _user_audit_state(user)
    with transaction.atomic():
        user.save(update_fields=["is_active"])
        if roles is not None:
            user.groups.set(roles)
        if payers is not None:
            PayerUser.objects.filter(user=user).delete()
            PayerUser.objects.bulk_create(
                [PayerUser(user=user, payer=payer) for payer in payers]
            )
        record_audit_event(
            actor=request.user,
            action="user.updated",
            entity=user,
            before=before,
            after=_user_audit_state(user),
        )
    return JsonResponse({"user": serialize_user(user)}, status=200)
