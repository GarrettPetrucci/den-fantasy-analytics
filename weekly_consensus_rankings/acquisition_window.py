"""Recheck authorized acquisition before each HTTP attempt and redirect."""
from urllib.request import HTTPRedirectHandler, build_opener


class _GuardedRedirect(HTTPRedirectHandler):
    def __init__(self, guard):
        self.guard = guard

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            self.guard()
        return redirected


def guarded_open(request, *, timeout, guard):
    opener = build_opener(_GuardedRedirect(guard))
    guard()
    return opener.open(request, timeout=timeout)
