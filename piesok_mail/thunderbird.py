"""Reads a Thunderbird profile. Nothing in the profile is ever changed; passwords are not read."""
import configparser
import json
import re
import sqlite3
from collections import deque
from html import escape
from pathlib import Path
from urllib.parse import quote, unquote

from .config import clean_account, clean_rule, is_mail, new_id
from .oauth import HOSTS as MICROSOFT_HOSTS

PER_FOLDER = 1000  # newest messages imported from one local folder
MAX_MESSAGE = 50_000_000
COLORS = ("#8b5cf6", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444", "#ec4899")
TAGS = {"$label1": "Important", "$label2": "Work", "$label3": "Personal", "$label4": "To Do", "$label5": "Later"}
SPECIAL = {"inbox": "inbox", "sent": "sent", "sent items": "sent", "junk": "junk", "spam": "junk",
           "archive": "archive", "archives": "archive", "trash": "trash", "deleted items": "trash"}
SKIP = ("drafts", "templates", "trash", "unsent messages")  # not worth carrying over
# the line between two messages: bare or dated; an unescaped "From the start" in a text is not one
FROM_RE = re.compile(rb"From (?:- .*|.*\d\d:\d\d:\d\d.*\d{4}.*)?\s*")
PREF_RE = re.compile(r'^user_pref\(("(?:[^"\\]|\\.)*"),\s*(.*)\);\s*$')


def find_profiles(home=None):
    """Profile folders of every usual installation (package, Flatpak, Snap), the default ones first."""
    home = Path(home or Path.home())
    found = []
    for base in (".thunderbird", ".var/app/org.mozilla.Thunderbird/.thunderbird",
                 ".var/app/org.mozilla.thunderbird/.thunderbird", "snap/thunderbird/common/.thunderbird"):
        base = home / base
        ini = configparser.ConfigParser(interpolation=None)
        try:
            ini.read(base / "profiles.ini", "utf-8")
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
        defaults = {ini[s].get("Default") for s in ini.sections() if s.startswith("Install")}
        listed = []
        for s in ini.sections():
            if not s.startswith("Profile") or not ini[s].get("Path"):
                continue
            raw = ini[s]["Path"]
            path = base / raw if ini[s].get("IsRelative", "1") == "1" else Path(raw)
            if (path / "prefs.js").is_file():
                listed.append((raw not in defaults and ini[s].get("Default") != "1", path))
        found += [p for _, p in sorted(listed, key=lambda x: x[0]) if p not in found]
    return found


def read_prefs(profile):
    prefs = {}
    with open(Path(profile) / "prefs.js", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = PREF_RE.match(line)
            if not m:
                continue
            try:
                key, value = (json.loads(re.sub(r"\\x([0-9a-fA-F]{2})", r"\\u00\1", x), strict=False) for x in m.groups())
            except ValueError:
                continue
            prefs[key] = value
    return prefs


def _ids(value):
    return [x for x in str(value or "").split(",") if x]


def _server(host, port, socket, defaults):
    security = {0: "none", 1: "starttls", 2: "starttls", 3: "ssl"}.get(socket, "none")
    return {"host": str(host or ""), "security": security, "port": port or defaults[security == "ssl"]}


def _signature(prefs, key, profile):
    p = f"mail.identity.{key}."
    text, html = str(prefs.get(p + "htmlSigText", "")), prefs.get(p + "htmlSigFormat") is True
    if prefs.get(p + "attach_signature") is True and prefs.get(p + "sig_file"):
        path = Path(str(prefs[p + "sig_file"]))
        try:
            if path.is_file() and path.stat().st_size <= 50_000:
                text, html = path.read_text("utf-8", "replace"), path.suffix.lower() in (".htm", ".html")
        except OSError:
            pass
    return text if html else escape(text).replace("\n", "<br>")


def _directory(prefs, key, profile):
    rel = str(prefs.get(f"mail.server.{key}.directory-rel", ""))
    if rel.startswith("[ProfD]"):
        path = Path(profile) / rel[len("[ProfD]"):]
        if path.is_dir():
            return path
    absolute = str(prefs.get(f"mail.server.{key}.directory", ""))
    return Path(absolute) if absolute.startswith("/") and Path(absolute).is_dir() else None


def _account(profile, prefs, name, entry, smtps, color):
    key, kind = entry["key"], entry["type"]
    s = f"mail.server.{key}."
    identities = [i for i in _ids(prefs.get(f"mail.account.{name}.identities"))
                  if is_mail(prefs.get(f"mail.identity.{i}.useremail"))]
    if not identities:
        return None
    first = identities[0]
    smtp = str(prefs.get(f"mail.identity.{first}.smtpServer") or prefs.get("mail.smtp.defaultserver")
               or (smtps[0] if smtps else ""))
    o = f"mail.smtpserver.{smtp}."
    host = str(prefs.get(s + "hostname", ""))
    ssl_out = prefs.get(o + "try_ssl", 0)

    def who(i):
        return {"name": prefs.get(f"mail.identity.{i}.fullName", ""), "email": prefs[f"mail.identity.{i}.useremail"],
                "signature": _signature(prefs, i, profile),
                "sigReply": prefs.get(f"mail.identity.{i}.sig_on_reply", True) is True}

    user = str(prefs.get(s + "userName", ""))
    account = {**who(first), "id": new_id("a"), "label": prefs.get(s + "name") or who(first)["email"], "user": user,
               "provider": "gmail" if host.endswith(("gmail.com", "googlemail.com")) else "custom",
               "protocol": kind, "color": color,
               "incoming": _server(host, prefs.get(s + "port"), prefs.get(s + "socketType", 0),
                                   (143, 993) if kind == "imap" else (110, 995)),
               "outgoing": _server(prefs.get(o + "hostname"), prefs.get(o + "port"), ssl_out, (587, 465)),
               "aliases": [who(i) for i in identities[1:]]}
    if host.lower() == "imap.mail.me.com":
        account["provider"] = "icloud"
    if host.lower() in MICROSOFT_HOSTS:  # they take no passwords, however Thunderbird signed in
        account.update(provider="microsoft", auth="microsoft")
    account = clean_account(account)
    return account and {**entry, "account": account,
                        "oauth": 10 in (prefs.get(s + "authMethod"), prefs.get(o + "authMethod")),
                        "smtp_user_differs": bool(prefs.get(o + "username")) and prefs[o + "username"] != user}


def read_accounts(profile, prefs):
    """[{account, key, type, directory, oauth, smtp_user_differs}], Local Folders included with account None."""
    out = []
    smtps = _ids(prefs.get("mail.smtpservers"))
    for name in _ids(prefs.get("mail.accountmanager.accounts")):
        key = str(prefs.get(f"mail.account.{name}.server", ""))
        s = f"mail.server.{key}."
        kind = prefs.get(s + "type")
        entry = {"key": key, "type": kind, "directory": _directory(prefs, key, profile), "account": None,
                 "maildir": "maildir" in str(prefs.get(s + "storeContractID", "")).lower()}
        if kind == "none":
            out.append(entry)
            continue
        if kind not in ("imap", "pop3"):
            continue  # news, feeds, chat
        try:
            found = _account(profile, prefs, name, entry, smtps, COLORS[len(out) % len(COLORS)])
        except (TypeError, ValueError, AttributeError, KeyError, OverflowError):
            continue  # a damaged entry must not stop the others
        if found:
            out.append(found)
    return out


def read_contacts(profile):
    """[(email, name)] from the address books and the collected addresses; names win over later duplicates."""
    found, failed = {}, 0
    books = sorted(Path(profile).glob("abook*.sqlite")) + sorted(Path(profile).glob("history*.sqlite"))
    for book in books:
        try:
            db = sqlite3.connect(f"file:{quote(str(book))}?mode=ro", uri=True, timeout=3)
            try:
                rows = db.execute("SELECT card,name,value FROM properties WHERE name IN "
                                  "('DisplayName','FirstName','LastName','PrimaryEmail','SecondEmail')").fetchall()
            finally:
                db.close()
        except sqlite3.Error:
            failed += 1
            continue
        cards = {}
        for card, name, value in rows:
            cards.setdefault(card, {})[name] = re.sub(r"[\x00-\x1f\x7f]", "", str(value or ""))[:200].strip()
        for c in cards.values():
            name = c.get("DisplayName") or f'{c.get("FirstName", "")} {c.get("LastName", "")}'.strip()
            for email in (c.get("PrimaryEmail"), c.get("SecondEmail")):
                if is_mail(email) and email.lower() not in found:
                    found[email.lower()] = (email, name or email)
    return list(found.values()), failed


def _folder(parts):
    """Logical folder for a path of Thunderbird folder names, or None when it is left behind."""
    if parts[0].lower() in SKIP:
        return None
    if len(parts) == 1 and parts[0].lower() in SPECIAL:
        return SPECIAL[parts[0].lower()]
    names = [" ".join(re.sub(r"[\x00-\x1f\x7f]", "", p).split())[:60] for p in parts]
    return "@" + "/".join(names) if all(names) else None


def local_folders(directory):
    """[(logical folder, mbox file)] below a server directory."""
    out = []

    def walk(path, parts):
        if len(parts) > 8:
            return
        try:
            entries = sorted(path.iterdir())
        except OSError:
            return
        for entry in entries:
            if entry.is_symlink():
                continue
            if entry.is_dir() and entry.name.endswith(".sbd"):
                walk(entry, [*parts, entry.name[:-4]])
            elif entry.is_file() and "." not in entry.name and entry.stat().st_size:
                logical = _folder([*parts, entry.name])
                if logical:
                    out.append((logical, entry))

    if directory:
        walk(Path(directory), [])
    return out


def read_mbox(path, limit=PER_FOLDER):
    """The newest messages of an mbox file as [(raw, unread, flag, tag keys)] and the number left out."""
    keep, total = deque(maxlen=limit), 0
    lines, size, blank = [], 0, True

    def finish():
        nonlocal total
        if not lines or size > MAX_MESSAGE:
            return
        head = {}
        for line in lines:
            if not line.strip():
                break
            name, _, value = line.partition(b":")
            head.setdefault(name.lower(), value.strip())
        try:
            status = int(head.get(b"x-mozilla-status", b"1"), 16)
        except ValueError:
            status = 1
        if status & 0x0008:
            return  # deleted, only not yet compacted away
        total += 1
        raw = b"".join(line.rstrip(b"\r\n") + b"\r\n" for line in lines)
        keys = head.get(b"x-mozilla-keys", b"").decode("ascii", "replace").split()
        keep.append((raw, not status & 0x0001, bool(status & 0x0004), keys))

    with open(path, "rb") as f:
        started = False
        for line in f:
            if blank and line.startswith(b"From ") and FROM_RE.fullmatch(line):
                finish()
                lines, size, started = [], 0, True
                blank = False
                continue
            blank = not line.strip()
            if started:
                size += len(line)
                if size <= MAX_MESSAGE:
                    lines.append(line)
        finish()
    return list(keep), total - len(keep)


def _target(uri):
    """Folder of a filter's "move to" address such as imap://user@host/INBOX/Work."""
    parts = [unquote(p) for p in re.sub(r"^\w+://[^/]*/", "", uri).split("/") if p]
    if len(parts) > 1 and parts[0].lower() == "inbox":
        parts = parts[1:]
    if not parts:
        return None
    logical = _folder(parts) if parts[0].lower() != "trash" else "trash"
    return logical if logical and logical not in ("inbox", "sent") else None


def read_filters(directory, acc, prefs):
    """(rules, number of filters that have no equivalent here). A filter is taken whole or not at all."""
    try:
        text = (Path(directory) / "msgFilterRules.dat").read_text("utf-8", "replace")
    except (OSError, TypeError):
        return [], 0
    blocks = []
    for key, value in re.findall(r'^(\w+)="((?:[^"\\]|\\.)*)"\r?$', text, re.M):
        value = re.sub(r"\\(.)", r"\1", value)
        if key == "name":
            blocks.append([("name", value)])
        elif blocks:
            blocks[-1].append((key, value))
    rules, skipped = [], 0
    for block in blocks:
        info, actions, ok = dict(block), {}, True
        for i, (key, value) in enumerate(block):
            if key != "action":
                continue
            arg = block[i + 1][1] if i + 1 < len(block) and block[i + 1][0] == "actionValue" else ""
            if value == "Move to folder" and _target(arg):
                actions["move"] = _target(arg)
            elif value == "Delete":
                actions["move"] = "trash"
            elif value == "JunkScore" and arg == "100":
                actions["move"] = "junk"
            elif value in ("Mark read", "Mark flagged"):
                actions["read" if value == "Mark read" else "flag"] = True
            elif value == "AddTag":
                actions["tag"] = str(prefs.get(f"mailnews.tags.{arg}.tag") or TAGS.get(arg, arg))
            elif value != "Stop execution":
                ok = False
        conds, condition = [], info.get("condition", "")
        terms = re.findall(r"(AND|OR) \((.*?)\)(?=\s+(?:AND|OR) \(|\s*$)", condition)
        for _, term in terms:
            field, _, rest = term.partition(",")
            op, _, value = rest.partition(",")
            if value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            field = {"from": "from", "subject": "subject", "body": "body", "to": "to", "to or cc": "to"}.get(field.lower())
            op = {"contains": "contains", "doesn't contain": "notContains", "is": "equals"}.get(op)
            if not field or not op or not value:
                ok = False
                break
            conds.append({"field": field, "op": op, "value": value})
        rule = ok and clean_rule({"name": info["name"], "on": info.get("enabled") != "no", "acc": acc,
                                  "match": "any" if terms and terms[-1][0] == "OR" else "all",
                                  "stop": any(v == "Stop execution" for k, v in block if k == "action"),
                                  "conds": conds, "actions": actions})
        if rule:
            rules.append(rule)
        else:
            skipped += 1
    return rules, skipped
