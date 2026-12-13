"""Settings file (accounts, preferences, rules). Passwords are never stored here."""
import json
import os
import re
import secrets as token
import threading
from pathlib import Path

from .oauth import HOSTS as MICROSOFT_HOSTS
from .sanitize import clean_html

FOLDERS = ["inbox", "drafts", "sent", "archive", "junk", "trash"]
# one colour per mailbox, chosen so that neighbours are easy to tell apart (the same list is in ui/data.js)
PALETTE = ["#0ea5e9", "#8b5cf6", "#10b981", "#f59e0b", "#ef4444", "#ec4899", "#3b82f6", "#14b8a6", "#84cc16", "#f97316"]
MAIL_RE = re.compile(r"[^@\s<>,;\"\x00-\x1f\x7f]+@[^@\s<>,;\"\x00-\x1f\x7f]+\.[^@\s<>,;\"\x00-\x1f\x7f]+")
ID_RE = re.compile(r"[\w-]{1,40}")
PROVIDERS = ("websupport", "webhouse", "gmail", "icloud", "microsoft", "custom")
PREFS = {"lang": ["en", "sk"], "theme": ["light", "color", "black", "system"],
         "palette": ["aurora", "ocean", "sunset", "emerald", "berry"], "density": ["comfy", "compact"],
         "pane": ["right", "bottom"], "interval": ["0", "1", "5", "15"], "onclose": ["tray", "quit"]}
DEFAULT_PREFS = {"lang": "en", "theme": "system", "palette": "aurora", "density": "comfy", "pane": "right", "interval": "5", "onclose": "tray"}


def data_dir():
    return _private(Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "piesok-mail")


def config_dir():
    return _private(Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "piesok-mail")


def _private(path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def new_id(prefix):
    return prefix + token.token_hex(6)


def is_mail(value):
    return isinstance(value, str) and bool(MAIL_RE.fullmatch(value))


def _text(value, default="", limit=200):
    if not isinstance(value, str):
        return default
    # no control characters: these values end up in mail headers
    return re.sub(r"[\x00-\x1f\x7f]", "", value)[:limit].strip() or default


def _list(value):
    return value if isinstance(value, list) else []


def clean_folder_name(value):
    name = " ".join(_text(value, "", 80).split())
    if not name or len(name) > 60 or re.search(r'[/\\%*"]', name) or name.lower() in FOLDERS + ["flagged"]:
        return None
    return name


def clean_signature(value):
    """Signatures may come from an imported file: only harmless HTML, no remote content."""
    if not isinstance(value, str) or len(value) > 50_000:
        return ""
    return clean_html(value, strict=True)[0]


def clean_server(s):
    if not isinstance(s, dict):
        return None
    try:
        port = int(s.get("port"))
    except (TypeError, ValueError):
        return None
    host = s.get("host")
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
        return None
    if s.get("security") not in ("ssl", "starttls", "none") or not 0 < port < 65536:
        return None
    return {"host": host, "security": s["security"], "port": port}


def clean_account(a):
    if not isinstance(a, dict) or not is_mail(a.get("email")):
        return None
    incoming, outgoing = clean_server(a.get("incoming")), clean_server(a.get("outgoing"))
    if not incoming or not outgoing:
        return None
    seen, aliases = {a["email"].lower()}, []
    for x in _list(a.get("aliases")):
        if isinstance(x, dict) and is_mail(x.get("email")) and x["email"].lower() not in seen:
            seen.add(x["email"].lower())
            aliases.append({"name": _text(x.get("name")), "email": x["email"], "signature": clean_signature(x.get("signature")),
                            "sigReply": x.get("sigReply") is True})
    folders = []
    for f in _list(a.get("folders")):
        # server folders may be nested, so "/" is allowed in names read from a server
        name = _text(f, "", 200)
        if name and name not in folders:
            folders.append(name)
    color = a.get("color")
    microsoft = a.get("auth") == "microsoft" and all(
        s["host"].lower() in MICROSOFT_HOSTS and s["security"] != "none" for s in (incoming, outgoing))
    return {
        "id": a["id"] if isinstance(a.get("id"), str) and ID_RE.fullmatch(a["id"]) else new_id("a"),
        "provider": a.get("provider") if a.get("provider") in PROVIDERS else "custom", "email": a["email"],
        "label": _text(a.get("label"), a["email"]), "name": _text(a.get("name")),
        "user": _text(a.get("user"), a["email"]),
        "protocol": "pop3" if a.get("protocol") == "pop3" else "imap",
        "auth": "microsoft" if microsoft else "password",
        "color": color if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#8b5cf6",
        "incoming": incoming, "outgoing": outgoing, "aliases": aliases, "folders": folders,
        "signature": clean_signature(a.get("signature")), "sigReply": a.get("sigReply") is True,
        "autoImages": a.get("autoImages") is True,
    }


def clean_rule(r):
    if not isinstance(r, dict):
        return None
    conds = []
    for c in _list(r.get("conds")):
        if not isinstance(c, dict) or c.get("field") not in ("from", "to", "subject", "body", "attach"):
            continue
        op = c.get("op") if c.get("op") in ("contains", "notContains", "equals") else "contains"
        value = _text(c.get("value"))
        if c["field"] == "attach" or value:
            conds.append({"field": c["field"], "op": op, "value": value})
    a = r.get("actions") if isinstance(r.get("actions"), dict) else {}
    move = a.get("move") if isinstance(a.get("move"), str) else ""
    if move.startswith("@"):
        name = _text(move[1:])
        move = "@" + name if name else ""
    elif move not in ("archive", "junk", "trash"):
        move = ""
    actions = {"move": move, "read": a.get("read") is True, "flag": a.get("flag") is True,
               "pin": a.get("pin") is True, "tag": _text(a.get("tag"), "", 40)}
    if not conds or not any(actions.values()):
        return None
    acc = r.get("acc")
    return {"id": r["id"] if isinstance(r.get("id"), str) and ID_RE.fullmatch(r["id"]) else new_id("r"),
            "name": _text(r.get("name"), conds[0]["value"] or "Rule"), "on": r.get("on") is not False,
            "acc": acc if isinstance(acc, str) and ID_RE.fullmatch(acc) else "all",
            "match": "any" if r.get("match") == "any" else "all", "stop": r.get("stop") is True,
            "conds": conds, "actions": actions}


def free_color(accounts):
    used = {a["color"].lower() for a in accounts}
    return next((c for c in PALETTE if c not in used), PALETTE[len(accounts) % len(PALETTE)])


def clean_panel(panel, accounts):
    """The side panel: which mailbox it shows and the folders pinned as favourites."""
    panel = panel if isinstance(panel, dict) else {}
    ids = {a["id"] for a in accounts}
    favorites = []
    for f in _list(panel.get("favorites"))[:200]:
        acc, folder = (f.get("acc"), f.get("folder")) if isinstance(f, dict) else (None, None)
        if not (isinstance(acc, str) and acc in ids and isinstance(folder, str)):
            continue
        entry = {"acc": acc, "folder": folder}
        known = folder in FOLDERS or (folder.startswith("@") and _text(folder[1:]) == folder[1:] != "")
        if known and entry not in favorites:
            favorites.append(entry)
    account = panel.get("account")
    return {"account": account if isinstance(account, str) and account in ids else "", "favorites": favorites}


def clean_prefs(p, base=None):
    out = dict(base or DEFAULT_PREFS)
    for key, allowed in PREFS.items():
        if isinstance(p, dict) and p.get(key) in allowed:
            out[key] = p[key]
    return out


class Settings:
    def __init__(self):
        self._lock = threading.Lock()
        self.path = config_dir() / "settings.json"
        data = {}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("not a settings file")
            except (OSError, ValueError, RecursionError):
                data = {}
                # keep the damaged file for the user instead of overwriting it
                self.path.replace(self.path.with_suffix(".damaged"))
        self.prefs = clean_prefs(data.get("preferences"))
        self.accounts = [a for a in map(clean_account, _list(data.get("accounts"))) if a]
        self.rules = [r for r in map(clean_rule, _list(data.get("rules"))) if r]
        self.panel = clean_panel(data.get("panel"), self.accounts)

    def save(self):
        with self._lock:
            self._write()

    def _write(self):
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"preferences": self.prefs, "accounts": self.accounts, "rules": self.rules,
                       "panel": self.panel}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def account(self, acc_id):
        return next((a for a in self.accounts if a["id"] == acc_id), None)
