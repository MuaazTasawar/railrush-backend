"""Accounts API: register, login, token refresh, sign-out, password change and the user's profile.

Security notes
- Access tokens are stateless (no database hit per request). The profile and refresh endpoints
  do check the database, so a deactivated account loses profile access immediately and can no
  longer mint tokens; an access token it already holds stops working when it expires
  (15 minutes by default).
- Every token carries the account's session version. Signing out everywhere or changing the password
  raises the version, which refuses all older refresh tokens at once without storing any token.
- A failed login says the same thing whether the email exists or not.
- Token responses are never cacheable.
"""

import hashlib
import logging

from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotAuthenticated
from rest_framework.generics import RetrieveUpdateAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.common.throttling import (
    LoginAccountThrottle,
    LoginIPThrottle,
    PasswordChangeThrottle,
    RefreshThrottle,
    RegisterThrottle,
)

from .exceptions import InvalidCredentials, InvalidRefreshToken
from .models import User
from .serializers import (
    AccessTokenSerializer,
    AuthResponseSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    RefreshSerializer,
    RegisterSerializer,
    UserSerializer,
)

logger = logging.getLogger(__name__)

SESSION_CLAIM = "sv"


def issue_tokens(user):
    refresh = RefreshToken.for_user(user)
    refresh[SESSION_CLAIM] = user.session_version  # access tokens made from it carry the claim too
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def _account_tag(email):
    """Short one-way tag for logs, so failed logins can be correlated without storing emails."""
    return hashlib.sha256(email.encode("utf-8")).hexdigest()[:12]


def user_for_token(token):
    """The active account a token belongs to, or None when the account or the session is gone."""
    user_id = token.get("user_id") if token is not None else None
    if not user_id:
        return None
    try:
        # A token without the claim was issued before session versions existed: that is version 0.
        return User.objects.filter(
            pk=user_id, is_active=True, session_version=token.get(SESSION_CLAIM, 0)
        ).first()
    except (TypeError, ValueError, DjangoValidationError):
        return None


def _current_user(request):
    # request.user is built from token claims; this is the database check.
    user = user_for_token(request.auth)
    if user is None:
        raise NotAuthenticated("This account is no longer available.")
    return user


@method_decorator(never_cache, name="dispatch")
class RegisterView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [RegisterThrottle]

    @extend_schema(request=RegisterSerializer, responses={201: AuthResponseSerializer})
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        body = {"user": UserSerializer(user).data, **issue_tokens(user)}
        return Response(body, status=status.HTTP_201_CREATED)


@method_decorator(never_cache, name="dispatch")
class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [LoginIPThrottle, LoginAccountThrottle]

    @extend_schema(request=LoginSerializer, responses={200: AuthResponseSerializer})
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        # ModelBackend does equal work for unknown emails and rejects inactive accounts.
        user = authenticate(
            request=request, email=email, password=serializer.validated_data["password"]
        )
        if user is None:
            logger.warning("login_failed account=%s", _account_tag(email))
            raise InvalidCredentials()
        return Response({"user": UserSerializer(user).data, **issue_tokens(user)})


@method_decorator(never_cache, name="dispatch")
class RefreshView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [RefreshThrottle]

    @extend_schema(request=RefreshSerializer, responses={200: AccessTokenSerializer})
    def post(self, request):
        serializer = RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            refresh = RefreshToken(serializer.validated_data["refresh"])
        except TokenError:
            raise InvalidRefreshToken() from None
        if user_for_token(refresh) is None:
            raise InvalidRefreshToken()
        return Response({"access": str(refresh.access_token)})


@method_decorator(never_cache, name="dispatch")
class ProfileView(RetrieveUpdateAPIView):
    """The signed-in user's own profile. PUT is not offered; PATCH changes full_name only."""

    serializer_class = UserSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        return _current_user(self.request)


@method_decorator(never_cache, name="dispatch")
class LogoutAllView(APIView):
    """Sign out on every device. To sign out on one device, the client simply forgets its tokens."""

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        _current_user(request).revoke_sessions()
        return Response(status=status.HTTP_204_NO_CONTENT)


@method_decorator(never_cache, name="dispatch")
class PasswordChangeView(APIView):
    """Change the password, sign out everywhere else, and return fresh tokens for this device."""

    throttle_classes = [PasswordChangeThrottle]

    @extend_schema(request=PasswordChangeSerializer, responses={200: AuthResponseSerializer})
    def post(self, request):
        user = _current_user(request)
        serializer = PasswordChangeSerializer(data=request.data, context={"user": user})
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user.set_password(serializer.validated_data["new_password"])
            user.save(update_fields=["password"])
            user.revoke_sessions()
        logger.info("password_changed account=%s", _account_tag(user.email))
        return Response({"user": UserSerializer(user).data, **issue_tokens(user)})
