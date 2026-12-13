"""Sign-in with Microsoft (OAuth 2.0 with PKCE, in the user's own web browser).

The application never sees the password. What it keeps, in the keyring, is a refresh token; the
short lived access tokens made from it exist only in memory."""
import base64
import hashlib
import json
import os
import secrets as random
import select
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from .mail import MailError, Token

# identifies Piesok Mail at Microsoft; it is public, there is no secret that belongs to it
MS_CLIENT_ID = ""
AUTHORITY = "https://login.microsoftonline.com/common/oauth2/v2.0"
SCOPES = " ".join(["offline_access", "https://outlook.office.com/IMAP.AccessAsUser.All",
                   "https://outlook.office.com/POP.AccessAsUser.All", "https://outlook.office.com/SMTP.Send"])
# a Microsoft token is only ever sent to these servers, whatever a settings file says
HOSTS = {"outlook.office365.com", "smtp.office365.com", "smtp-mail.outlook.com", "imap-mail.outlook.com",
         "pop-mail.outlook.com"}
MARK = "oauth:"  # tells a stored token from a password, so that one is never sent as the other

_cache, _lock = {}, threading.Lock()


def client_id():
    return os.environ.get("PIESOK_MS_CLIENT_ID") or MS_CLIENT_ID


def _post(**fields):
    body = urllib.parse.urlencode({"client_id": client_id(), "scope": SCOPES, **fields}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{AUTHORITY}/token", body), timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        try:
            detail = str(json.load(e).get("error_description", ""))
        except (ValueError, AttributeError):
            detail = str(e)
        raise MailError("signin", (detail.splitlines() or [""])[0]) from None


class _Local6(HTTPServer):
    address_family = socket.AF_INET6


def _listen(state, result):
    """Servers on the loopback addresses only, for the one redirect that carries the code."""
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            query = dict(urllib.parse.parse_qsl(url.query))
            ours = url.path == "/" and query.get("state") == state
            if ours:
                result.update(query)
            self.send_response(200 if ours else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            if ours:
                text = "Piesok Mail: hotovo, toto okno môžete zavrieť. / Done, you can close this window."
                self.wfile.write(f'<!DOCTYPE html><meta charset="utf-8"><p>{text}</p>'.encode())

        def log_message(self, *args):
            pass  # the address line holds the code

    servers = [HTTPServer(("127.0.0.1", 0), Handler)]
    try:
        servers.append(_Local6(("::1", servers[0].server_port), Handler))
    except OSError:
        pass  # "localhost" then resolves to IPv4 only, or the browser falls back to it
    return servers


def authorize(email, open_url, cancel, timeout=300):
    """Opens the browser, waits for the user and returns the refresh token."""
    state, verifier, result = random.token_urlsafe(24), random.token_urlsafe(64), {}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    servers = _listen(state, result)
    try:
        redirect = f"http://localhost:{servers[0].server_port}"
        open_url(f"{AUTHORITY}/authorize?" + urllib.parse.urlencode({
            "client_id": client_id(), "response_type": "code", "redirect_uri": redirect, "response_mode": "query",
            "scope": SCOPES, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
            "login_hint": email, "prompt": "select_account"}))
        end = time.monotonic() + timeout
        while not result and not cancel.is_set() and time.monotonic() < end:
            for server in select.select(servers, [], [], 0.3)[0]:
                server.handle_request()
    finally:
        for server in servers:
            server.server_close()
    if "code" not in result:
        raise MailError("signincancel", result.get("error_description", "").split("\r")[0][:200])
    data = _post(grant_type="authorization_code", code=result["code"], redirect_uri=redirect, code_verifier=verifier)
    if not data.get("refresh_token"):
        raise MailError("signin", "no refresh token")
    return data["refresh_token"]


def _access(stored, save):
    with _lock:
        token, until = _cache.get(stored, ("", 0))
        if until > time.time():
            return Token(token)
        data = _post(grant_type="refresh_token", refresh_token=stored[len(MARK):])
        if not data.get("access_token"):
            raise MailError("signin", "no access token")
        entry = (data["access_token"], time.time() + int(data.get("expires_in", 3600)) - 120)
        _cache[stored] = entry
        if data.get("refresh_token"):  # Microsoft replaces them as they are used
            _cache[MARK + data["refresh_token"]] = entry
            save(MARK + data["refresh_token"])
        return Token(entry[0])


def credential(account, stored, save):
    """What to sign in with, from what the keyring holds: a password, an access token, or None."""
    if stored is None:
        return None
    if account["auth"] == "microsoft":
        return _access(stored, save) if stored.startswith(MARK) else None
    return None if stored.startswith(MARK) else stored
