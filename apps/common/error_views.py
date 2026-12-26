"""Errors raised outside the API views (unknown URLs, bad Host headers, crashes in middleware).

API paths get the same JSON envelope as every other API error; the admin keeps Django's HTML pages.
"""

from django.http import JsonResponse
from django.views import defaults

from .exceptions import envelope


def _is_api(request):
    return request.path_info.startswith("/api/")


def bad_request(request, exception):
    if _is_api(request):
        return JsonResponse(envelope("bad_request", "The request could not be processed."), status=400)
    return defaults.bad_request(request, exception)


def permission_denied(request, exception):
    if _is_api(request):
        message = "You do not have permission to perform this action."
        return JsonResponse(envelope("permission_denied", message), status=403)
    return defaults.permission_denied(request, exception)


def not_found(request, exception):
    if _is_api(request):
        return JsonResponse(envelope("not_found", "Not found."), status=404)
    return defaults.page_not_found(request, exception)


def server_error(request):
    if _is_api(request):
        return JsonResponse(envelope("server_error", "Something went wrong on our side."), status=500)
    return defaults.server_error(request)
