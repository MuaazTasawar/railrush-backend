"""Rate limits for the Django admin's sign-in form, which has none of its own."""

from functools import wraps

from django.http import HttpResponse
from rest_framework.exceptions import APIException
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request

from .throttling import AdminLoginAccountThrottle, AdminLoginIPThrottle


def _refusal(request):
    wrapped = Request(request, parsers=[FormParser(), MultiPartParser()])
    try:
        for throttle in (AdminLoginIPThrottle(), AdminLoginAccountThrottle()):
            if not throttle.allow_request(wrapped, None):
                return HttpResponse("Too many sign-in attempts. Try again in a minute.", status=429)
    except APIException as exc:
        # The counter store is down. Refusing is safer than unlimited guesses.
        return HttpResponse(str(exc.detail), status=exc.status_code)
    return None


def throttled(login_view):
    @wraps(login_view)
    def login(request, *args, **kwargs):
        if request.method == "POST":
            refusal = _refusal(request)
            if refusal is not None:
                return refusal
        return login_view(request, *args, **kwargs)

    return login
