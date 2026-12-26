"""One id per request, so a buyer's error, the nginx line and every application log line can be matched.

nginx creates the id and overwrites whatever the client sent. The value is still checked here, because it is
written to the logs: anything unusual is replaced.
"""

import re
import uuid
from contextvars import ContextVar

HEADER = "X-Request-ID"
_VALID = re.compile(r"[A-Za-z0-9-]{8,64}")
_current = ContextVar("request_id", default="-")


def current():
    return _current.get()


class RequestIDMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        sent = request.META.get("HTTP_X_REQUEST_ID", "")
        request_id = sent if _VALID.fullmatch(sent) else uuid.uuid4().hex
        token = _current.set(request_id)
        try:
            response = self.get_response(request)
            response[HEADER] = request_id
            return response
        finally:
            _current.reset(token)
