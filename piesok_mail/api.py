"""Operations offered to the user interface. Every public method takes and returns JSON values."""
import base64
import json
import os
import re
import shutil
import threading
import time
import webbrowser
from datetime import datetime
from html import escape
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from . import __author__, __license__, __version__, mail, oauth, secrets, thunderbird
from .crypto import Crypto
from .config import (Settings, config_dir, clean_account, clean_panel, clean_prefs, clean_rule, clean_signature, data_dir, free_color, is_mail, new_id)
from .engine import Engine
from .sanitize import clean_html, to_text
from .store import Store

MAX_ATTACH = 35_000_000
SAFE_OPEN = set("pdf png jpg jpeg gif webp bmp txt csv odt ods odp doc docx xls xlsx ppt pptx mp3 mp4 ogg wav eml".split())


def safe_name(name):
    name = os.path.basename(str(name).replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", name).strip().lstrip(".")
    return name[-150:] or "attachment"


def server_changed(old, new):
    return (old["protocol"], old["incoming"]["host"], old["user"]) != (new["protocol"], new["incoming"]["host"], new["user"])


def split_addresses(value):
    return [a.strip() for a in re.split(r"[,;]", value or "") if a.strip()]


class Api:
    def __init__(self, emit=lambda name, data: None):
        self.emit = emit
        self.settings, self.store = Settings(), Store()
        self.engine = Engine(self.settings, self.store)
        self.crypto = Crypto(config_dir(), data_dir(), secrets)
        self.store.db.create_function("cf", 1, lambda v: (v or "").casefold())
        self.syncing = threading.Lock()
        self.profiles = []  # Thunderbird profiles offered for import
        self.signed, self.cancel_signin = {}, threading.Event()  # sign-ins not yet saved, by address
        self.open_url = webbrowser.open  # the window replaces this with the desktop's way
        self.changing = threading.RLock()
        self._purge()
        self._repair_previews()

    def _repair_previews(self):
        """Messages stored before 0.9.3 may show HTML source as their preview."""
        rows = self.store.all("SELECT id, text, raw FROM messages WHERE raw IS NOT NULL AND draft IS NULL "
                              "AND (text LIKE '<!doctype html%' OR text LIKE '<html%')")
        for row in rows:
            try:
                text = mail.summary(row["raw"])["text"]
            except Exception:
                continue  # one broken message must not stop the start
            if text != row["text"]:
                self.store.update(row["id"], text=text)

    def _purge(self):
        """Deletes leftover copies of files: removed attachments and opened ones from a crashed run."""
        try:
            used = {f["token"] for r in self.store.all("SELECT draft FROM messages WHERE draft IS NOT NULL")
                    for f in json.loads(r["draft"])["files"]}
        except (ValueError, KeyError, TypeError):
            return  # never delete attachments when the drafts cannot be read
        for folder in [*(data_dir() / "outbox").glob("f*"), *data_dir().glob("open-*")]:
            if folder.name not in used:
                shutil.rmtree(folder, ignore_errors=True)

    # ---------- reading ----------
    def state(self):
        return {"about": {"version": __version__, "author": __author__, "license": __license__},
                "prefs": self.settings.prefs, "accounts": self.settings.accounts, "rules": self.settings.rules,
                "assigned": self.crypto.map["own"], "panel": clean_panel(self.settings.panel, self.settings.accounts),
                "contacts": self.store.contacts(), "msReady": bool(oauth.client_id()), "messages": self.messages()}

    def messages(self):
        out = self.store.summaries()
        for m in out:
            m["text"] = m["text"][:400]
        return out

    def search(self, query):
        q = str(query).casefold()
        rows = self.store.all("SELECT id FROM messages WHERE instr(cf(from_name||' '||from_addr||' '||rcpt||' '||subject||' '||text), ?)", (q,))
        return [str(r["id"]) for r in rows]

    def body(self, msg_id, images=False):
        row = self.store.get(msg_id)
        if not row:
            raise mail.MailError("gone", msg_id)
        raw = self.engine.raw(msg_id)
        if raw is None:
            return {"html": "", "text": row["text"], "atts": [], "blocked": 0, "security": None}
        content, info = self.crypto.open(raw)
        security = info if info["method"] else None
        if content is None:
            return {"html": "", "text": "", "atts": [], "blocked": 0, "security": security}
        html, text, atts, inline = mail.parts(mail.parse(content))
        out = {"html": "", "blocked": 0, "text": text if text and text.strip() else to_text(html or ""), "security": security,
               "atts": [[mail.clean_text(a["name"]), mail.size_label(len(a["data"]))] for a in atts]}
        if html:
            # decrypted text must never leave the computer: no remote content, not even on request
            # loaded without asking if the mailbox allows it, but never for junk or trash
            account = self.settings.account(row["acc"])
            automatic = bool(account and account["autoImages"]) and row["folder"] not in ("junk", "trash")
            images = (bool(images) or automatic) and not info["encrypted"]
            safe, blocked = clean_html(html, inline, images)
            out["blocked"] = 0 if info["encrypted"] else blocked
            remote = " https: http:" if images else ""
            out["html"] = ('<!DOCTYPE html><html><head><meta charset="utf-8">'
                           f"<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:{remote}\">"
                           '<base target="_blank"><style>body{font:14px/1.6 "Noto Sans",sans-serif;color:#171a2e;background:#fff;margin:18px 26px;overflow-wrap:anywhere}img{max-width:100%;height:auto}a{color:#4338ca}</style>'
                           f"</head><body>{safe}</body></html>")
        return out

    def print_document(self, msg_id, images=False):
        """A message as one page for paper: sender, subject and date above what the reading pane shows."""
        row = self.store.get(msg_id)
        if not row:
            raise mail.MailError("gone", msg_id)
        view = self.body(msg_id, images)
        if view["security"] and view["security"].get("error"):
            raise mail.MailError("decrypt")
        slovak = self.settings.prefs["lang"] == "sk"
        sender = f'{row["from_name"]} <{row["from_addr"]}>' if row["from_name"] else row["from_addr"]
        date = datetime.fromtimestamp(row["date"]).strftime("%d.%m.%Y %H:%M" if slovak else "%Y-%m-%d %H:%M")
        fields = (("Od" if slovak else "From", sender), ("Komu" if slovak else "To", row["rcpt"]),
                  ("Kópia" if slovak else "Cc", row["cc"]), ("Dátum" if slovak else "Date", date),
                  ("Prílohy" if slovak else "Attachments", ", ".join(f"{n} ({s})" for n, s in view["atts"])))
        head = f'<h1>{escape(row["subject"])}</h1>' + "".join(f"<p><b>{k}:</b> {escape(v)}</p>" for k, v in fields if v)
        page = view["html"] or ('<!DOCTYPE html><html><head><meta charset="utf-8">'
                                "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
                                '<style>body{font:13px/1.6 "Noto Sans",sans-serif;color:#000;background:#fff;margin:18px 26px}'
                                "div{white-space:pre-wrap;overflow-wrap:anywhere}</style></head><body>"
                                f'<div dir="auto">{escape(view["text"])}</div></body></html>')
        start, rest = page.split("</head><body>", 1)
        content = rest.rsplit("</body></html>", 1)[0]
        # The message lives in a shadow root, so its styles reach only itself, inside a box that clips
        # whatever it positions: the sender cannot hide, cover or imitate the header above. Rules that
        # act on the whole page (@page, @font-face) are not scoped that way and are left out.
        content = re.sub(r"(?is)<style>(.*?)</style>",
                         lambda m: "" if re.search(r"@(?!media\b)|\\", m[1]) else m[0], content)
        own = ("<style>.head{font:12px/1.5 sans-serif;color:#000;border-bottom:1px solid #999;padding-bottom:8px;"
               "margin-bottom:14px;overflow-wrap:anywhere}.head h1{font-size:17px;margin:0 0 6px}.head p{margin:0}"
               ".message{display:flow-root;position:relative;contain:paint}</style>")
        inside = "<style>img{max-width:100%;height:auto}a{color:#4338ca}</style>"
        return {"subject": row["subject"],
                "html": (f'{start}{own}</head><body><div class="head">{head}</div><div class="message"><div>'
                         f'<template shadowrootmode="open">{inside}<div>{content}</div></template></div></div></body></html>')}

    def _parts(self, msg_id):
        """Attachments of a message, after decryption."""
        raw = self.engine.raw(msg_id)
        if raw is None:
            return []
        content, _ = self.crypto.open(raw)
        if content is None:
            raise mail.MailError("decrypt")
        return mail.parts(mail.parse(content))[2]

    # ---------- message actions ----------
    def set_flag(self, msg_id, unread=None, flag=None):
        self.engine.set_flag(msg_id, unread, flag)

    def set_pin(self, msg_id, pin):
        self.store.update(int(msg_id), pin=int(bool(pin)))

    def move(self, msg_id, folder):
        new_id_ = self.engine.move(msg_id, str(folder))
        return {"id": new_id_, "messages": self.messages()}

    def delete_forever(self, msg_id):
        row = self.store.get(msg_id)
        if row and row["draft"]:
            self._drop_files(json.loads(row["draft"]))
        self.engine.delete_forever(msg_id)
        return self.messages()

    # ---------- folders, rules, preferences ----------
    def create_folder(self, acc_id, name):
        folder = self.engine.create_folder(acc_id, name)
        return {"folder": folder, "accounts": self.settings.accounts}

    def delete_folder(self, acc_id, folder):
        self.engine.delete_folder(acc_id, folder)
        with self.changing:  # a folder of the same name made later is not a favourite by itself
            self.settings.panel["favorites"] = [f for f in self.settings.panel["favorites"]
                                                if (f["acc"], f["folder"]) != (acc_id, folder)]
            self.settings.save()
        return self.state()

    def save_rules(self, rules):
        with self.changing:
            self.settings.rules = [r for r in map(clean_rule, rules) if r]
            self.settings.save()
        return self.settings.rules

    def run_rules(self):
        ids = [r["id"] for r in self.store.all("SELECT id FROM messages WHERE folder='inbox'")]
        return {"count": self.engine.apply_rules(ids), "messages": self.messages(), "accounts": self.settings.accounts}

    def save_prefs(self, prefs):
        with self.changing:
            self.settings.prefs = clean_prefs(prefs, self.settings.prefs)
            self.settings.save()

    def save_panel(self, panel):
        with self.changing:
            self.settings.panel = clean_panel(panel, self.settings.accounts)
            self.settings.save()

    # ---------- accounts ----------
    def _checked(self, account, password):
        a = clean_account(account)
        if not a:
            raise mail.MailError("fields")
        password = str(password or "")
        if a["incoming"]["host"].endswith("gmail.com"):
            password = password.replace(" ", "")  # app passwords are shown in groups of four
        return a, password

    def save_account(self, account, password=""):
        a, password = self._checked(account, password)
        with self.changing, self.engine.lock(a["id"]):
            old = self.settings.account(a["id"])
            if any(x["email"].lower() == a["email"].lower() and x["id"] != a["id"] for x in self.settings.accounts):
                raise mail.MailError("duplicate")
            if a["auth"] == "microsoft":
                password = self.signed.get(a["email"].lower(), "")  # never what was typed
                kept = old and old["auth"] == "microsoft" and old["email"].lower() == a["email"].lower()
                if not password and not (kept and str(secrets.get_password(a["id"])).startswith(oauth.MARK)):
                    raise mail.MailError("signin", a["email"])
            elif not password and (old["auth"] != "password" if old else secrets.get_password(a["id"]) is None):
                raise mail.MailError("nopassword", a["email"])
            if password:
                secrets.set_password(a["id"], password)
                self.signed.pop(a["email"].lower(), None)
            self.engine.drop(a["id"])
            if old:
                a["folders"] = old["folders"]
                a["autoImages"] = old["autoImages"]  # has its own settings page
                if server_changed(old, a):
                    self.store.forget_account(a["id"], keep_local=True)
                    a["folders"] = self.store.local_folders(a["id"])
                self.settings.accounts[self.settings.accounts.index(old)] = a
            else:
                self.settings.accounts.append(a)
            self.settings.save()
        return self.state()

    def remove_account(self, acc_id):
        with self.changing, self.engine.lock(acc_id):
            self.engine.drop(acc_id)
            self.settings.accounts = [a for a in self.settings.accounts if a["id"] != acc_id]
            for r in self.settings.rules:
                if r["acc"] == acc_id:
                    r.update(acc="all", on=False)
            self.store.forget_account(acc_id)
            secrets.delete_password(acc_id)
            self.settings.save()
        return self.state()

    def test_account(self, account, password=""):
        a, password = self._checked(account, password)
        if a["auth"] == "microsoft":
            email = a["email"].lower()
            pending = self.signed.get(email)
            save = (lambda s: self.signed.__setitem__(email, s)) if pending else (lambda s: secrets.set_password(a["id"], s))
            password = oauth.credential(a, pending or secrets.get_password(a["id"]), save)
        else:
            password = password or oauth.credential(a, secrets.get_password(a["id"]), None)
        if not password:
            raise mail.MailError("signin" if a["auth"] == "microsoft" else "nopassword", a["email"])

        def step(n, status):
            self.emit("progress", {"job": "test", "step": n, "status": status})

        results = []
        for n, check in enumerate((self._test_incoming, self._test_smtp)):
            step(n, "run")
            try:
                check(a, password)
                results.append(None)
                step(n, "done")
            except Exception as e:
                code, detail = mail.describe(e)
                results.append({"code": code, "detail": str(detail)[:300]})
                step(n, "error")
        return results

    # ---------- sign-in with Microsoft ----------
    def oauth_sign_in(self, account):
        """Waits for the user to finish in the browser. The token stays here until the mailbox is saved."""
        a = clean_account(account)
        if not a or a["auth"] != "microsoft":
            raise mail.MailError("fields")
        if not oauth.client_id():
            raise mail.MailError("nooauth")
        self.cancel_signin.set()  # only one window at a time waits
        self.cancel_signin = cancel = threading.Event()
        token = oauth.authorize(a["email"], self.open_url, cancel)
        self.signed[a["email"].lower()] = oauth.MARK + token

    def oauth_cancel(self):
        self.cancel_signin.set()

    @staticmethod
    def _test_incoming(a, password):
        if a["protocol"] == "pop3":
            mail.pop_connect(a["incoming"], a["user"], password).quit()
        else:
            conn = mail.Imap(a["incoming"], a["user"], password)
            conn.folders()
            conn.close()

    @staticmethod
    def _test_smtp(a, password):
        mail.smtp_connect(a["outgoing"], a["user"], password).quit()

    def set_signature(self, key, html, in_replies):
        with self.changing:
            a, _, address = self._identity(key)
            target = a if address == a["email"] else next(x for x in a["aliases"] if x["email"] == address)
            target["signature"], target["sigReply"] = clean_signature(str(html)), bool(in_replies)
            self.settings.save()
        return self.settings.accounts

    def set_images(self, acc_id, on):
        with self.changing:
            a = self.settings.account(str(acc_id))
            if not a:
                raise mail.MailError("account", acc_id)
            a["autoImages"] = on is True
            self.settings.save()
        return self.settings.accounts

    # ---------- synchronisation ----------
    def sync(self):
        if not self.syncing.acquire(blocking=False):
            return {"busy": True}
        try:
            new, errors = [], []
            for n, a in enumerate(list(self.settings.accounts)):
                self.emit("progress", {"job": "sync", "step": n, "status": "run"})
                try:
                    for msg_id in self.engine.sync_account(a["id"]):
                        row = self.store.get(msg_id)
                        if row:  # a rule may have moved it away
                            new.append({"from": row["from_name"] or row["from_addr"], "subject": row["subject"]})
                    self.emit("progress", {"job": "sync", "step": n, "status": "done"})
                except Exception as e:
                    code, detail = mail.describe(e)
                    errors.append({"account": a["label"], "code": code, "detail": str(detail)[:300]})
                    self.emit("progress", {"job": "sync", "step": n, "status": "error"})
            return {"new": new, "errors": errors, "messages": self.messages(), "accounts": self.settings.accounts}
        finally:
            self.syncing.release()

    # ---------- writing ----------
    def _outbox(self, token):
        if not re.fullmatch(r"f[0-9a-f]{12}", str(token)):
            raise mail.MailError("attachment")
        return data_dir() / "outbox" / token

    def _stash(self, name, data):
        token = new_id("f")
        folder = self._outbox(token)
        folder.mkdir(parents=True, mode=0o700)
        (folder / safe_name(name)).write_bytes(data)
        return {"token": token, "name": safe_name(name), "size": mail.size_label(len(data))}

    def add_files(self, paths):
        """Called by the window after the user chose files; paths never come from the page."""
        out, total = [], 0
        for p in map(Path, paths):
            total += p.stat().st_size
            if total > MAX_ATTACH:
                raise mail.MailError("toobig")
            out.append(self._stash(p.name, p.read_bytes()))
        return out

    def add_data(self, name, encoded):
        """A file dropped on the window: the page hands over its content, never a path."""
        if len(encoded) > MAX_ATTACH * 4 // 3 + 4:
            raise mail.MailError("toobig")
        return self._stash(str(name), base64.b64decode(encoded, validate=True))

    def forward_files(self, msg_id):
        return [self._stash(a["name"], a["data"]) for a in self._parts(msg_id)]

    def _file(self, token):
        files = list(self._outbox(token).iterdir())
        if not files:
            raise mail.MailError("attachment")
        return files[0]

    def _drop_files(self, draft):
        for f in draft.get("files", []):
            try:
                shutil.rmtree(self._outbox(f["token"]))
            except (OSError, mail.MailError, KeyError):
                pass

    def _identity(self, key):
        acc_id, _, address = str(key).partition("|")
        a = self.settings.account(acc_id)
        if a:
            for x in [{"name": a["name"], "email": a["email"]}, *a["aliases"]]:
                if x["email"] == address:
                    return a, x["name"] or x["email"], address
        raise mail.MailError("sender")

    def _thread(self, msg_id):
        row = self.store.get(msg_id)
        if not row or row["raw"] is None:
            return [row["msgid"] if row else "", ""]
        msg = mail.parse(row["raw"])
        return [row["msgid"], " ".join(str(msg.get("References", "")).split())]

    def save_draft(self, compose):
        a, name, address = self._identity(compose.get("from"))
        draft = {k: str(compose.get(k) or "") for k in ("from", "to", "cc", "bcc", "subject", "html")}
        draft["files"] = [{"token": f["token"], "name": str(f["name"]), "size": str(f["size"])} for f in compose.get("files") or []]
        draft["thread"] = compose.get("thread") or (self._thread(compose["reply"]) if compose.get("reply") else ["", ""])
        draft.update(sign=compose.get("sign") is True, encrypt=compose.get("encrypt") is True, secret=compose.get("secret") is True,
                     method=compose.get("method") if compose.get("method") in ("pgp", "smime") else "pgp")
        # the text of a confidential message is not left readable on the disk either
        private = draft["encrypt"] or draft["secret"]
        stored = {"files": draft["files"], "sealed": self.crypto.seal(json.dumps(draft))} if private else draft
        row = self.store.get(compose["draftId"]) if compose.get("draftId") else None
        values = dict(acc=a["id"], folder="drafts", from_name=name, from_addr=address, rcpt=draft["to"], cc=draft["cc"],
                      subject=draft["subject"], date=time.time(), text="\U0001F512" if private else to_text(draft["html"])[:20000],
                      atts=json.dumps([[f["name"], f["size"]] for f in draft["files"]], ensure_ascii=False),
                      draft=json.dumps(stored, ensure_ascii=False))
        if row and row["draft"]:
            self.store.update(row["id"], **values)
            draft_id = row["id"]
        else:
            draft_id = self.store.add(values)
        return {"draftId": str(draft_id), "messages": self.messages()}

    def open_draft(self, msg_id):
        row = self.store.get(msg_id)
        if not row or not row["draft"]:
            raise mail.MailError("gone", msg_id)
        draft = json.loads(row["draft"])
        if "sealed" in draft:
            draft = json.loads(self.crypto.unseal(draft["sealed"]))
        return {**draft, "draftId": str(row["id"])}

    def discard_draft(self, compose):
        row = self.store.get(compose["draftId"]) if compose.get("draftId") else None
        if row and row["draft"]:
            self.store.run("DELETE FROM messages WHERE id=?", (row["id"],))
        self._drop_files(compose)
        return self.messages()

    def send(self, compose):
        to, cc, bcc = (split_addresses(compose.get(k)) for k in ("to", "cc", "bcc"))
        recipients = [*to, *cc, *bcc]
        if not recipients or not all(map(is_mail, recipients)):
            raise mail.MailError("recipients")
        sign, encrypt = compose.get("sign") is True, compose.get("encrypt") is True
        if compose.get("secret") is True and not encrypt and compose.get("plainOk") is not True:
            raise mail.MailError("wouldleak")
        # keep a draft until the server has accepted the message
        draft_id = self.save_draft(compose)["draftId"]
        self.emit("draft", draft_id)
        a, name, address = self._identity(compose["from"])
        draft = self.open_draft(draft_id)
        files = []
        for f in draft["files"]:
            path = self._file(f["token"])
            files.append((path.name, None, path.read_bytes()))
        html = draft["html"]
        fields = (name, address, to, cc, draft["subject"], html, to_text(html), files, draft["thread"])
        if sign or encrypt:
            message = mail.build_protected(
                lambda content: self.crypto.protect(draft["method"], content, address, [*to, *cc], bcc, sign, encrypt), *fields)
        else:
            message = mail.build(*fields)

        def progress(n):
            self.emit("progress", {"job": "send", "step": n, "status": "done"})
            self.emit("progress", {"job": "send", "step": n + 1, "status": "run"})

        self.emit("progress", {"job": "send", "step": 0, "status": "run"})
        warning = self.engine.send(a["id"], message, address, recipients, progress, bcc)
        self.store.run("DELETE FROM messages WHERE id=?", (int(draft_id),))
        self._drop_files(draft)
        return {"warning": warning, "messages": self.messages(), "account": a["label"]}

    # ---------- encryption and signing ----------
    def _my_addresses(self):
        return [x["email"] for a in self.settings.accounts for x in (a, *a["aliases"])]

    def _check_mine(self, emails):
        mine = {a.lower() for a in self._my_addresses()}
        if not emails or not all(isinstance(e, str) and e.lower() in mine for e in emails):
            raise mail.MailError("sender")

    def crypto_state(self):
        return self.crypto.state()

    def crypto_generate(self, method, name, emails, algorithm="modern"):
        self._check_mine(emails)
        if method == "smime":
            self.crypto.generate_smime(str(name), emails)
        else:
            self.crypto.generate_pgp(str(name), emails, algorithm)
        return self.crypto.state()

    def crypto_assign(self, email, method, key_id):
        self._check_mine([email])
        self.crypto.assign(email, method, str(key_id))
        return self.crypto.state()

    def crypto_trust(self, email, method, key_id):
        if not is_mail(email):
            raise mail.MailError("recipients")
        self.crypto.trust(email, method, str(key_id))
        return self.crypto.state()

    def crypto_recipients(self, method, sender, addresses):
        _, _, address = self._identity(sender)
        emails = list(dict.fromkeys(a for k in ("to", "cc", "bcc") for a in split_addresses(addresses.get(k)) if is_mail(a)))
        return self.crypto.recipients(method, address, emails)

    def crypto_inspect(self, token, password=""):
        return self.crypto.inspect(self._file(token).read_bytes(), str(password))

    def crypto_import(self, token, password, confirmed):
        count = self.crypto.import_keys(self._file(token).read_bytes(), str(password),
                                        confirmed if isinstance(confirmed, dict) else {}, self._my_addresses())
        self._drop_files({"files": [{"token": token}]})
        return {"count": count, "state": self.crypto.state()}

    def crypto_from_attachment(self, msg_id, index):
        """A key that arrived by mail. Private keys are only accepted from a file the user picks."""
        name, data = self.attachment(msg_id, index)
        try:
            secret = self.crypto.inspect(data)["secret"]
        except mail.MailError as e:
            if e.code != "needpass":
                raise
            secret = True
        if secret:
            raise mail.MailError("privkeyatt")
        return self._stash(name, data)["token"]

    def crypto_export(self, method, key_id, private=False, password=""):
        """Puts the key file next to other outgoing files, from where the user saves or attaches it."""
        if private:
            name, data = self.crypto.secret_key(method, str(key_id), str(password))
        else:
            name, data = self.crypto.public_key(method, str(key_id))
        return self._stash(name, data)

    def crypto_attach_key(self, method, sender):
        _, _, address = self._identity(sender)
        key_id = self.crypto.assigned("own", address, method)
        if not key_id:
            raise mail.MailError("ownkey", address)
        return self.crypto_export(method, key_id)

    def stash_path(self, token):
        return self._file(token)

    def drop_stash(self, token):
        self._drop_files({"files": [{"token": token}]})

    # ---------- attachments ----------
    def attachment(self, msg_id, index):
        part = self._parts(msg_id)[int(index)]
        return safe_name(part["name"]), part["data"]

    # ---------- Thunderbird ----------
    def thunderbird_scan(self, chosen=""):
        """What can be taken over from each profile. The paths are remembered here, the UI only picks one."""
        if not chosen:
            self.profiles = thunderbird.find_profiles()
        out = []
        for n, profile in enumerate(self.profiles):
            if chosen and str(profile) != chosen:
                continue
            try:
                prefs = thunderbird.read_prefs(profile)
                entries = thunderbird.read_accounts(profile, prefs)
                contacts, _ = thunderbird.read_contacts(profile)
            except (OSError, ValueError, TypeError):
                continue
            own = {a["email"].lower() for a in self.settings.accounts}
            accounts = [{"email": e["account"]["email"], "protocol": e["account"]["protocol"],
                         "oauth": e["oauth"], "exists": e["account"]["email"].lower() in own}
                        for e in entries if e["account"]]
            folders = [f for e in entries if e["type"] in ("pop3", "none") and not e["maildir"]
                       for f in thunderbird.local_folders(e["directory"])]
            filters = sum(len(thunderbird.read_filters(e["directory"], "all", prefs)[0]) for e in entries)
            out.append({"index": n, "name": profile.name, "accounts": accounts, "contacts": len(contacts),
                        "filters": filters, "folders": len(folders),
                        "localSize": mail.size_label(sum(f.stat().st_size for _, f in folders)),
                        "maildir": any(e["maildir"] and e["type"] != "imap" for e in entries)})
        return out

    def thunderbird_add_profile(self, path):
        path = Path(path)
        if not (path / "prefs.js").is_file():
            raise mail.MailError("notprofile")
        if path not in self.profiles:
            self.profiles.append(path)
        return self.thunderbird_scan(str(path))

    def thunderbird_import(self, index, what, local_to=""):
        """what: {accounts, contacts, filters, mail}; local_to: address that takes Thunderbird's Local Folders."""
        profile = self.profiles[int(index)]
        prefs = thunderbird.read_prefs(profile)
        entries = thunderbird.read_accounts(profile, prefs)
        done = {"accounts": 0, "contacts": 0, "rules": 0, "skippedRules": 0, "messages": 0, "older": 0,
                "failed": 0, "noAccount": False, "oauth": [], "signin": [], "smtpUser": []}
        with self.changing:
            ids = {}
            for e in filter(lambda e: e["account"], entries):
                a = e["account"]
                old = next((x for x in self.settings.accounts if x["email"].lower() == a["email"].lower()), None)
                if old:
                    ids[e["key"]] = old["id"]  # a mailbox configured here is never overwritten
                    continue
                if not what.get("accounts"):
                    continue
                a["color"] = free_color(self.settings.accounts)
                self.settings.accounts.append(a)
                ids[e["key"]] = a["id"]
                done["accounts"] += 1
                if a["auth"] == "microsoft":
                    done["signin"].append(a["email"])
                elif e["oauth"]:
                    done["oauth"].append(a["email"])
                if e["smtp_user_differs"]:
                    done["smtpUser"].append(a["email"])
            fallback = next((a["id"] for a in self.settings.accounts if a["email"] == local_to),
                            self.settings.accounts[0]["id"] if self.settings.accounts else None)
            if what.get("contacts"):
                contacts, broken = thunderbird.read_contacts(profile)
                done["contacts"] = self.store.add_contacts(contacts)
                done["failed"] += broken
            if what.get("filters"):
                key = lambda r: json.dumps({k: r[k] for k in ("name", "acc", "match", "conds", "actions")}, sort_keys=True)
                have = {key(r) for r in self.settings.rules}
                for e in entries:
                    acc = ids.get(e["key"]) if e["account"] else "all"
                    rules, skipped = thunderbird.read_filters(e["directory"], acc or "all", prefs)
                    if acc is None:
                        continue
                    done["skippedRules"] += skipped
                    for r in rules:
                        if key(r) not in have:
                            have.add(key(r))
                            self.settings.rules.append(r)
                            done["rules"] += 1
            if what.get("mail"):
                for e in entries:
                    # IMAP mail lives on the server and is downloaded from there
                    if e["type"] not in ("pop3", "none") or e["maildir"]:
                        continue
                    acc = ids.get(e["key"]) if e["account"] else fallback
                    folders = thunderbird.local_folders(e["directory"])
                    if not acc:
                        done["noAccount"] |= bool(folders)
                        continue
                    account = self.settings.account(acc)
                    for logical, path in folders:
                        try:
                            self._import_folder(acc, logical, path, prefs, done)
                        except OSError:
                            done["failed"] += 1
                            continue
                        if logical.startswith("@") and logical[1:] not in account["folders"]:
                            account["folders"].append(logical[1:])
            self.settings.save()
        return {**done, "state": self.state()}

    def _import_folder(self, acc, logical, path, prefs, done):
        messages, older = thunderbird.read_mbox(path)
        rows = []
        for raw, unread, flag, keys in messages:
            try:
                row = mail.summary(raw, True)
            except Exception:
                done["failed"] += 1
                continue
            tag = next((str(prefs.get(f"mailnews.tags.{k}.tag") or thunderbird.TAGS[k]) for k in keys if k in thunderbird.TAGS), "")
            row.update(acc=acc, folder=logical, uid=None, unread=int(unread), flag=int(flag), tag=tag, raw=raw,
                       atts=json.dumps(row["atts"], ensure_ascii=False))
            rows.append(row)
        done["messages"] += self.store.add_new(rows)
        done["older"] += older

    # ---------- export / import ----------
    @staticmethod
    def _key(passphrase, salt):
        return PBKDF2HMAC(hashes.SHA256(), 32, salt, 600_000).derive(passphrase.encode())

    def export_data(self, passphrase="", with_passwords=False):
        out = {"app": "piesok-mail", "version": 1, "preferences": self.settings.prefs,
               "accounts": self.settings.accounts, "rules": self.settings.rules, "contacts": self.store.contacts(),
               "panel": self.settings.panel}
        if not passphrase:
            return json.dumps(out, ensure_ascii=False, indent=2)
        if len(passphrase) < 8:
            raise mail.MailError("shortpass")
        if with_passwords:
            out["passwords"] = {a["id"]: secrets.get_password(a["id"]) for a in self.settings.accounts}
        salt, iv = os.urandom(16), os.urandom(12)
        data = AESGCM(self._key(passphrase, salt)).encrypt(iv, json.dumps(out).encode(), None)
        b64 = lambda b: base64.b64encode(b).decode()
        return json.dumps({"app": "piesok-mail", "version": 1, "encrypted": True, "salt": b64(salt), "iv": b64(iv), "data": b64(data)})

    def import_data(self, text, passphrase=""):
        try:
            data = json.loads(text)
            if data["app"] not in ("piesok-mail", "prizma-mail"):
                raise ValueError("another application")
        except Exception:
            raise mail.MailError("badfile")
        if data.get("encrypted"):
            if not passphrase:
                raise mail.MailError("needpass")
            try:
                salt, iv, blob = (base64.b64decode(data[k]) for k in ("salt", "iv", "data"))
                data = json.loads(AESGCM(self._key(passphrase, salt)).decrypt(iv, blob, None))
            except Exception:
                raise mail.MailError("badpass")
        if not isinstance(data, dict) or not isinstance(data.get("accounts"), list):
            raise mail.MailError("badfile")
        accounts = [(x, clean_account(x)) for x in data["accounts"]]
        accounts = [(x, a) for x, a in accounts if a]
        if not accounts:
            raise mail.MailError("badfile")
        passwords = data.get("passwords") if isinstance(data.get("passwords"), dict) else {}
        ids, missing = {}, 0
        with self.changing:
            for source, a in accounts:
                old = next((x for x in self.settings.accounts if x["email"].lower() == a["email"].lower()), None)
                original = a["id"]
                a["id"] = old["id"] if old else (new_id("a") if self.settings.account(a["id"]) else a["id"])
                ids[original] = a["id"]
                password = passwords.get(source.get("id")) if isinstance(source.get("id"), str) else None
                # a file must never point a password stored here at another server
                same = old and all(old[k] == a[k] for k in ("protocol", "auth", "user", "incoming", "outgoing"))
                if isinstance(password, str) and password:
                    secrets.set_password(a["id"], password)
                else:
                    if not same:
                        secrets.delete_password(a["id"])
                    if secrets.get_password(a["id"]) is None:
                        missing += 1
                self.engine.drop(a["id"])
                if old:
                    if server_changed(old, a):
                        self.store.forget_account(a["id"], keep_local=True)
                        old["folders"] = self.store.local_folders(a["id"])
                    a["folders"] = sorted({*old["folders"], *a["folders"]}, key=str.lower)
                    self.settings.accounts[self.settings.accounts.index(old)] = a
                else:
                    self.settings.accounts.append(a)
            for r in filter(None, map(clean_rule, data["rules"] if isinstance(data.get("rules"), list) else [])):
                if r["acc"] != "all":
                    if r["acc"] in ids:
                        r["acc"] = ids[r["acc"]]
                    else:
                        r["on"] = False
                self.settings.rules = [x for x in self.settings.rules if x["id"] != r["id"]] + [r]
            self.settings.prefs = clean_prefs(data.get("preferences"), self.settings.prefs)
            panel = data.get("panel") if isinstance(data.get("panel"), dict) else {}
            added = [{"acc": ids.get(f["acc"]), "folder": f.get("folder")}
                     for f in (panel.get("favorites") if isinstance(panel.get("favorites"), list) else [])
                     if isinstance(f, dict) and isinstance(f.get("acc"), str)]
            self.settings.panel = clean_panel({"account": self.settings.panel["account"],
                                               "favorites": self.settings.panel["favorites"] + added}, self.settings.accounts)
            self.settings.save()
            self.store.add_contacts([(c["addr"], str(c.get("name") or c["addr"])[:200])
                                     for c in (data["contacts"] if isinstance(data.get("contacts"), list) else [])
                                     if isinstance(c, dict) and is_mail(c.get("addr"))])
        return {"count": len(accounts), "missing": missing, "state": self.state()}
