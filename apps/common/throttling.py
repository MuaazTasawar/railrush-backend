"""Throttles for sensitive endpoints.

They count with one atomic Redis call (see fast_throttle.py). DRF's own throttles read a list and write
it back in two steps, so guesses sent in parallel could slip past a login limit.

Client identity comes from DRF's get_ident(): REMOTE_ADDR by default, or the right-most
trusted X-Forwarded-For entry when NUM_PROXIES is set (Nginx = 1, configured in Phase 2).
The left-most X-Forwarded-For value is never used because clients can forge it.
"""

import hashlib

from .fast_throttle import FixedWindowThrottle


class _IPScopedThrottle(FixedWindowThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginIPThrottle(_IPScopedThrottle):
    """Limits login attempts per client IP (rate: THROTTLE_LOGIN)."""

    scope = "login"


class RegisterThrottle(_IPScopedThrottle):
    """Limits sign-ups per client IP (rate: THROTTLE_REGISTER)."""

    scope = "register"


class LoginAccountThrottle(FixedWindowThrottle):
    """Limits login attempts per target account, whatever IP they come from.

    Slows credential stuffing that rotates IPs. The key is a SHA-256 of the normalized email,
    so the cache never stores addresses. Trade-off: someone can briefly slow logins to a
    victim's account by spamming it (5 attempts per minute), which is far cheaper than a breach.
    """

    scope = "login_account"
    rate = "5/min"
    field = "email"

    def get_cache_key(self, request, view):
        data = request.data
        if not hasattr(data, "get"):
            return None
        email = str(data.get(self.field, "")).strip().lower()[:254]
        if not email:
            return None  # nothing to key on; the per-IP throttle still applies
        digest = hashlib.sha256(email.encode("utf-8")).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": digest}


class RefreshThrottle(_IPScopedThrottle):
    """Limits token refreshes per client IP (rate: THROTTLE_REFRESH).

    Much looser than login: a refresh costs one indexed lookup, not a password hash, and a
    whole mobile-carrier NAT of users may refresh from one address.
    """

    scope = "refresh"


class PasswordChangeThrottle(FixedWindowThrottle):
    """Limits password changes per signed-in user, so a stolen access token cannot guess the password."""

    scope = "password_change"
    rate = "5/min"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk or self.get_ident(request)}


class AdminLoginIPThrottle(_IPScopedThrottle):
    scope = "admin_login"
    rate = "10/min"


class AdminLoginAccountThrottle(LoginAccountThrottle):
    """The account limit of the API login, for the "username" field of the admin's sign-in form."""

    scope = "admin_login_account"
    field = "username"
