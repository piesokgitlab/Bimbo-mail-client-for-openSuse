"""IMAP, POP3, SMTP and MIME handling on top of the Python standard library."""
import base64
import email
import email.policy
import imaplib
import mimetypes
import poplib
import re
import smtplib
import ssl
import time
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.parser import BytesHeaderParser
from email.utils import formataddr, formatdate, getaddresses, make_msgid, parsedate_to_datetime

from .sanitize import to_text

imaplib._MAXLINE = 10_000_000
poplib._MAXLINE = 1_000_000
TIMEOUT = 30
BIG = 3_000_000


class MailError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, str(detail)


def _context():
    return ssl.create_default_context()


class Token(str):
    """An OAuth access token where a password would otherwise go."""


def _xoauth2(user, token):
    return f"user={user}\x01auth=Bearer {token}\x01\x01"


def describe(exc):
    """Turn a low level exception into (code, detail) for the UI."""
    if isinstance(exc, MailError):
        return exc.code, exc.detail
    if isinstance(exc, ssl.SSLError):
        return "tls", exc
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "auth", exc.smtp_error.decode("utf-8", "replace")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "recipients", ", ".join(exc.recipients)
    if isinstance(exc, smtplib.SMTPException):
        return "smtp", exc
    if isinstance(exc, (OSError, EOFError)):
        return "connect", exc
    return "server", exc


# ---------- modified UTF-7 folder names (RFC 3501) ----------
def utf7_encode(text):
    out, buf = [], []

    def flush():
        if buf:
            raw = "".join(buf).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode().rstrip("=").replace("/", ",") + "-")
            buf.clear()

    for ch in text:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def utf7_decode(text):
    def part(m):
        if not m.group(1):
            return "&"
        data = m.group(1).replace(",", "/")
        return base64.b64decode(data + "=" * (-len(data) % 4)).decode("utf-16-be", "replace")

    return re.sub(r"&([^-]*)-", part, text)


def quote(name):
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---------- IMAP ----------
SPECIAL = {"\\sent": "sent", "\\drafts": "drafts", "\\trash": "trash", "\\junk": "junk", "\\archive": "archive", "\\all": "archive"}
NAMES = {"sent": ["sent", "sent items", "sent messages", "odoslaná pošta", "odoslané"],
         "drafts": ["drafts", "draft", "koncepty"], "trash": ["trash", "deleted items", "deleted messages", "kôš"],
         "junk": ["junk", "spam", "junk e-mail"], "archive": ["archive", "archives", "archív"]}
DEFAULT_NAME = {"sent": "Sent", "drafts": "Drafts", "trash": "Trash", "junk": "Junk", "archive": "Archive"}


class Imap:
    def __init__(self, server, user, password):
        try:
            if server["security"] == "ssl":
                self.c = imaplib.IMAP4_SSL(server["host"], server["port"], ssl_context=_context(), timeout=TIMEOUT)
            else:
                self.c = imaplib.IMAP4(server["host"], server["port"], timeout=TIMEOUT)
                if server["security"] == "starttls":
                    self.c.starttls(_context())
            try:
                self._login(user, password)
            except imaplib.IMAP4.error as e:
                # Apple says IMAP usually wants only the part before "@", SMTP the whole address
                if server["host"].lower() != "imap.mail.me.com" or "@" not in user:
                    raise MailError("auth", e) from e
                try:
                    self._login(user.split("@")[0], password)
                except imaplib.IMAP4.error:
                    raise MailError("auth", e) from e
            self.caps = self.c.capability()[1][0].decode().upper().split()
        except imaplib.IMAP4.error as e:
            raise MailError("server", e) from e
        self.selected = None
        self.prefix, self.delim = "", "/"

    def _login(self, user, password):
        if isinstance(password, Token):
            # a second call means the server sent an error to be acknowledged with an empty line
            self.c.authenticate("XOAUTH2", lambda challenge: b"" if challenge else _xoauth2(user, password).encode())
        elif user.isascii() and password.isascii():
            self.c.login(user, password)
        else:
            self.c.authenticate("PLAIN", lambda _: f"\0{user}\0{password}".encode())

    def ok(self, result):
        status, data = result
        if status != "OK":
            raise MailError("server", data[0].decode("utf-8", "replace") if data and data[0] else status)
        return data

    def folders(self):
        """Returns {logical id: server name}."""
        found, others = {"inbox": "INBOX"}, []
        for item in self.ok(self.c.list()):
            literal = None
            if isinstance(item, tuple):
                item, literal = item[0], item[1]
            if not item:
                continue
            m = re.match(rb'\((?P<flags>[^)]*)\) (?P<delim>"(?:\\.|[^"])*"|NIL) ?(?P<name>.*)', item)
            if not m:
                continue
            flags = m["flags"].decode().lower().split()
            name = literal if literal is not None else m["name"]
            name = name.decode("utf-8", "replace")
            if literal is None and name.startswith('"'):
                name = re.sub(r"\\(.)", r"\1", name[1:-1])
            if m["delim"] != b"NIL":
                self.delim = m["delim"].decode()[1:-1].replace("\\\\", "\\")
            if name.upper() == "INBOX" or "\\noselect" in flags or "\\nonexistent" in flags:
                continue
            if "\\flagged" in flags or "\\important" in flags:
                continue
            kind = next((SPECIAL[f] for f in flags if f in SPECIAL), None)
            others.append((name, kind))
        if others and all(n.upper().startswith("INBOX" + self.delim) for n, _ in others):
            self.prefix = others[0][0][: len("INBOX" + self.delim)]
        for name, kind in others:
            if kind and kind not in found:
                found[kind] = name
        for name, kind in others:
            if name in found.values():
                continue
            short = utf7_decode(name[len(self.prefix):] if self.prefix and name.startswith(self.prefix) else name)
            guess = next((k for k, v in NAMES.items() if short.lower() in v and k not in found), None)
            if guess:
                found[guess] = name
            else:
                found["@" + short.replace(self.delim, "/")] = name
        return found

    def server_name(self, logical):
        if logical.startswith("@"):
            name = logical[1:].replace("/", self.delim)
        else:
            name = DEFAULT_NAME[logical]
        return self.prefix + utf7_encode(name)

    def create(self, name):
        self.ok(self.c.create(quote(name)))
        self.c.subscribe(quote(name))

    def delete(self, name):
        if self.selected:
            self.c.close()
            self.selected = None
        self.ok(self.c.delete(quote(name)))

    def select(self, name, readonly=False):
        self.ok(self.c.select(quote(name), readonly))
        self.selected = name
        response = self.c.response("UIDVALIDITY")[1]
        return response[0].decode() if response and response[0] else "0"

    def uids(self):
        data = self.ok(self.c.uid("SEARCH", "ALL"))
        return [int(x) for x in data[0].split()] if data and data[0] else []

    def flags(self, uids):
        """Returns {uid: (flags, size)}."""
        out = {}
        for start in range(0, len(uids), 200):
            chunk = ",".join(map(str, uids[start:start + 200]))
            for item in self.ok(self.c.uid("FETCH", chunk, "(UID FLAGS RFC822.SIZE)")):
                if isinstance(item, tuple):
                    item = item[0]
                if not item:
                    continue
                uid = re.search(rb"UID (\d+)", item)
                if uid:
                    flags = re.search(rb"FLAGS \(([^)]*)\)", item)
                    size = re.search(rb"RFC822\.SIZE (\d+)", item)
                    out[int(uid[1])] = (flags[1].decode().lower().split() if flags else [], int(size[1]) if size else 0)
        return out

    def fetch(self, uid, part=""):
        data = self.ok(self.c.uid("FETCH", str(uid), f"(BODY.PEEK[{part}])"))
        for item in data:
            if isinstance(item, tuple):
                return item[1]
        raise MailError("gone", uid)

    def store(self, uid, flag, on):
        self.ok(self.c.uid("STORE", str(uid), "+FLAGS.SILENT" if on else "-FLAGS.SILENT", f"({flag})"))

    def move(self, uid_set, target):
        """Moves messages of the selected folder. Never expunges other messages."""
        if "MOVE" in self.caps:
            self.ok(self.c.uid("MOVE", uid_set, quote(target)))
            return
        self.ok(self.c.uid("COPY", uid_set, quote(target)))
        self.remove(uid_set)

    def expunge_without_uidplus(self):
        """Only for a folder that is about to be deleted and whose messages were all copied away."""
        if "UIDPLUS" not in self.caps and "MOVE" not in self.caps:
            self.ok(self.c.expunge())

    def remove(self, uid_set):
        self.ok(self.c.uid("STORE", uid_set, "+FLAGS.SILENT", "(\\Deleted)"))
        if "UIDPLUS" in self.caps:
            self.ok(self.c.uid("EXPUNGE", uid_set))

    def append(self, folder, raw, flags="(\\Seen)"):
        self.ok(self.c.append(quote(folder), flags, imaplib.Time2Internaldate(time.time()), raw))

    def alive(self):
        try:
            return self.c.noop()[0] == "OK"
        except (imaplib.IMAP4.error, OSError):
            return False

    def close(self):
        try:
            self.c.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


# ---------- POP3 and SMTP ----------
def pop_connect(server, user, password):
    if server["security"] == "ssl":
        c = poplib.POP3_SSL(server["host"], server["port"], context=_context(), timeout=TIMEOUT)
    else:
        c = poplib.POP3(server["host"], server["port"], timeout=TIMEOUT)
        if server["security"] == "starttls":
            c.stls(_context())
    try:
        c._encoding = "utf-8"
        if isinstance(password, Token):
            c._shortcmd("AUTH XOAUTH2")
            c._shortcmd(base64.b64encode(_xoauth2(user, password).encode()).decode())
        else:
            c.user(user)
            c.pass_(password)
    except poplib.error_proto as e:
        c.close()
        raise MailError("auth", e) from e
    return c


def smtp_connect(server, user, password):
    if server["security"] == "ssl":
        c = smtplib.SMTP_SSL(server["host"], server["port"], context=_context(), timeout=TIMEOUT)
    else:
        c = smtplib.SMTP(server["host"], server["port"], timeout=TIMEOUT)
        if server["security"] == "starttls":
            c.starttls(context=_context())
    try:
        c.ehlo_or_helo_if_needed()
        # plain test servers may not offer authentication at all
        if isinstance(password, Token):
            c.auth("XOAUTH2", lambda challenge=None: "" if challenge else _xoauth2(user, password))
        elif c.has_extn("auth") or server["security"] != "none":
            c.login(user, password)
    except Exception:
        c.close()
        raise
    return c


def smtp_send(server, user, password, sender, recipients, message):
    c = smtp_connect(server, user, password)
    try:
        def deliver(envelope_sender):
            if not isinstance(message, bytes):
                return c.send_message(message, from_addr=envelope_sender, to_addrs=recipients)
            international = not all(a.isascii() for a in (envelope_sender, *recipients))
            return c.sendmail(envelope_sender, recipients, message, mail_options=["SMTPUTF8"] if international else [])

        try:
            refused = deliver(sender)
        except smtplib.SMTPSenderRefused:
            # some servers accept an alias in "From" but require the login as envelope sender
            if sender.lower() == user.lower() or "@" not in user:
                raise
            c.rset()
            refused = deliver(user)
        return list(refused)
    finally:
        try:
            c.quit()
        except (smtplib.SMTPException, OSError):
            pass


# ---------- MIME ----------
def _header(msg, name):
    value = msg.get(name)
    if value is None:
        return ""
    try:
        text = str(make_header(decode_header(str(value))))
    except Exception:
        text = str(value)
    return re.sub(r"\s+", " ", text).strip()


def _addresses(msg, name):
    try:
        return [(n, a) for n, a in getaddresses([str(v) for v in msg.get_all(name, [])]) if a]
    except Exception:
        return []


def parse(raw):
    try:
        return email.message_from_bytes(raw, policy=email.policy.compat32)
    except Exception:
        # e.g. thousands of nested parts: keep the message readable by its header
        return BytesHeaderParser(policy=email.policy.compat32).parsebytes(raw)


def clean_text(value):
    """Removes control characters and the direction overrides used to disguise file names."""
    return re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", value)


def _decode_name(value):
    try:
        return clean_text(str(make_header(decode_header(value))))
    except Exception:
        return clean_text(str(value))


def _decode_body(data, charset):
    """The charset name comes from the sender: never let it break synchronisation."""
    if charset not in ("idna", "punycode", "undefined"):
        try:
            return data.decode(charset, "replace")
        except Exception:
            pass
    return data.decode("utf-8", "replace")


# the beginning of a whole HTML page, as some senders put it also where the plain text belongs
HTML_PAGE = re.compile(r"[\s\ufeff]*(<!doctype\s+html|<html[\s>])", re.I)


def parts(msg):
    """Splits a message into (html, text, attachments, inline images)."""
    html, text, atts, inline = None, None, [], {}
    stack = [msg]
    while stack:
        part = stack.pop(0)
        if part.get_content_type() == "message/rfc822":
            payload = part.get_payload()
            try:
                data = payload[0].as_bytes() if isinstance(payload, list) and payload else b""
            except Exception:
                data = b""
            atts.append({"name": "message.eml", "type": "message/rfc822", "data": data})
            continue
        if part.is_multipart():
            stack[:0] = part.get_payload()
            continue
        data = part.get_payload(decode=True) or b""
        kind, name = part.get_content_type(), part.get_filename()
        disposition = str(part.get("Content-Disposition", "")).lower()
        cid = str(part.get("Content-ID", "")).strip("<> ")
        if cid and kind.startswith("image/"):
            inline[cid] = (kind, data)
            if not disposition.startswith("attachment"):
                continue
        if kind in ("text/html", "text/plain") and not name and not disposition.startswith("attachment"):
            charset = part.get_content_charset() or "utf-8"
            # senders often declare the smaller, older variant of the charset they really use
            charset = {"gb2312": "gb18030", "gbk": "gb18030", "iso-8859-1": "cp1252", "us-ascii": "utf-8",
                       "ks_c_5601-1987": "cp949", "shift_jis": "cp932"}.get(charset, charset)
            decoded = _decode_body(data, charset)
            if kind == "text/html":
                html = decoded if html is None else html + decoded
            else:
                text = decoded if text is None else text + "\n" + decoded
            continue
        name = _decode_name(name) if name else "attachment" + (mimetypes.guess_extension(kind) or ".bin")
        atts.append({"name": name, "type": kind, "data": data})
    if html and text and HTML_PAGE.match(text):
        text = None  # not plain text at all: callers make their own from the HTML
    return html, text, atts, inline


def size_label(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} MB"
    return f"{max(1, round(n / 1000))} kB"


def summary(raw, complete=True):
    """Database columns for a raw message (or only its header when complete is False)."""
    msg = parse(raw) if complete else BytesHeaderParser(policy=email.policy.compat32).parsebytes(raw)
    sender = _addresses(msg, "From")
    try:
        date = parsedate_to_datetime(str(msg.get("Date"))).timestamp()
    except Exception:
        date = time.time()
    html, text, atts, _ = parts(msg) if complete else (None, None, [], {})
    body = text if text and text.strip() else to_text(html or "")
    kind, smime = msg.get_content_type(), str(msg.get_param("smime-type") or "").lower()
    if kind == "multipart/signed":
        atts = [a for a in atts if a["type"] not in ("application/pgp-signature", "application/pkcs7-signature", "application/x-pkcs7-signature")]
    # nothing of an encrypted message is stored in readable form
    if kind == "multipart/encrypted" or body.lstrip().startswith("-----BEGIN PGP MESSAGE-----"):
        body, atts = "\U0001F512 OpenPGP", []
    elif kind in ("application/pkcs7-mime", "application/x-pkcs7-mime"):
        body, atts = ("" if smime == "signed-data" else "\U0001F512 S/MIME"), []
    bulk = msg.get("List-Unsubscribe") or msg.get("List-Id") or str(msg.get("Precedence", "")).lower() in ("bulk", "list")
    return {
        "msgid": _header(msg, "Message-ID"),
        "from_name": _decode_name(sender[0][0]) if sender else "", "from_addr": sender[0][1] if sender else "",
        "rcpt": ", ".join(a for _, a in _addresses(msg, "To")), "cc": ", ".join(a for _, a in _addresses(msg, "Cc")),
        "subject": clean_text(_header(msg, "Subject")), "date": date, "other": 1 if bulk else 0,
        "atts": [[a["name"], size_label(len(a["data"]))] for a in atts],
        "text": re.sub(r"\s+", " ", body).strip()[:20000],
    }


def _envelope(sender_name, sender, to, cc, subject, reply_to):
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, sender))
    if to:
        msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = re.sub(r"[\r\n]+", " ", subject)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[1])
    if reply_to and reply_to[0]:
        msg["In-Reply-To"] = reply_to[0]
        msg["References"] = " ".join(x for x in (reply_to[1], reply_to[0]) if x)
    return msg


def _fill(msg, html, text, attachments, **encoding):
    msg.set_content(text or "", **encoding)
    msg.add_alternative(f'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body dir="auto">{html}</body></html>', subtype="html", **encoding)
    for name, kind, data in attachments:
        main, _, sub = (kind or mimetypes.guess_type(name)[0] or "application/octet-stream").partition("/")
        if main in ("message", "multipart"):
            main, sub = "application", "octet-stream"
        msg.add_attachment(data, maintype=main, subtype=sub or "octet-stream", filename=name)


def _wire(msg):
    return msg.as_bytes(policy=msg.policy.clone(linesep="\r\n"))


def build(sender_name, sender, to, cc, subject, html, text, attachments, reply_to=None):
    msg = _envelope(sender_name, sender, to, cc, subject, reply_to)
    _fill(msg, html, text, attachments)
    return msg


def build_protected(protect, sender_name, sender, to, cc, subject, html, text, attachments, reply_to=None):
    """Signed or encrypted message as the exact bytes to send: a signature breaks if they are rewritten."""
    content = EmailMessage()
    _fill(content, html, text, attachments, cte="quoted-printable")  # 7-bit, no trailing blanks
    headers, body = protect(_wire(content))
    envelope = _envelope(sender_name, sender, to, cc, subject, reply_to)
    envelope["MIME-Version"] = "1.0"
    return _wire(envelope)[:-2] + headers.encode() + b"\r\n" + body
