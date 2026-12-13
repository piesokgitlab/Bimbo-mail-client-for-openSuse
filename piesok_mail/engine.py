"""Synchronisation and message operations. No GUI code here."""
import json
import threading
import time

from . import mail, oauth, secrets
from .config import FOLDERS, clean_folder_name

LIMIT = 300  # newest messages kept per folder


class Engine:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store
        self.locks, self.conns = {}, {}
        self.guard = threading.Lock()

    def lock(self, acc_id):
        with self.guard:
            return self.locks.setdefault(acc_id, threading.RLock())

    def account(self, acc_id):
        a = self.settings.account(acc_id)
        if not a:
            raise mail.MailError("account", acc_id)
        return a

    def password(self, acc):
        value = oauth.credential(acc, secrets.get_password(acc["id"]), lambda s: secrets.set_password(acc["id"], s))
        if value is None:
            raise mail.MailError("signin" if acc["auth"] == "microsoft" else "nopassword", acc["email"])
        return value

    def imap(self, acc):
        """Cached connection; call only while holding the account lock."""
        conn = self.conns.get(acc["id"])
        if conn and conn.alive():
            return conn
        conn = mail.Imap(acc["incoming"], acc["user"], self.password(acc))
        conn.map = conn.folders()
        self.conns[acc["id"]] = conn
        return conn

    def drop(self, acc_id):
        conn = self.conns.pop(acc_id, None)
        if conn:
            conn.close()

    def close(self):
        for acc_id in list(self.conns):
            self.drop(acc_id)

    # ---------- synchronisation ----------
    def sync_account(self, acc_id):
        """Returns ids of newly arrived inbox messages."""
        with self.lock(acc_id):
            acc = self.account(acc_id)
            try:
                if acc["protocol"] == "pop3":
                    new = self._sync_pop(acc)
                else:
                    new = self._sync_imap(acc)
            except Exception:
                self.drop(acc_id)
                raise
            self.apply_rules(new)
            return new

    def _sync_imap(self, acc):
        conn = self.imap(acc)
        conn.map = conn.folders()
        # folders with mail that exists only here (imported) stay listed although the server has none of them
        local = set(self.store.local_folders(acc["id"]))
        acc["folders"] = sorted(local | {k[1:] for k in conn.map if k.startswith("@")}, key=str.lower)
        self.settings.save()
        # folders that disappeared on the server
        for row in self.store.all("SELECT DISTINCT folder FROM messages WHERE acc=? AND uid IS NOT NULL", (acc["id"],)):
            if row["folder"] not in conn.map:
                self.store.run("DELETE FROM messages WHERE acc=? AND folder=? AND uid IS NOT NULL", (acc["id"], row["folder"]))
        new = []
        for logical in conn.map:
            new += self.sync_folder(acc, logical)
        return new

    def sync_folder(self, acc, logical):
        conn = self.imap(acc)
        name = conn.map.get(logical)
        if not name:
            return []
        validity = conn.select(name, readonly=True)
        key = (acc["id"], logical)
        state = self.store.one("SELECT * FROM folders WHERE acc=? AND folder=?", key)
        if state and state["uidvalidity"] != validity:
            self.store.run("DELETE FROM messages WHERE acc=? AND folder=? AND uid IS NOT NULL", key)
            state = None
        uids = conn.uids()
        known = {int(r["uid"]): r for r in self.store.all(
            "SELECT id,uid,unread,flag,msgid,pin,tag,acc FROM messages WHERE acc=? AND folder=? AND uid IS NOT NULL", key)}
        present = set(uids)
        for uid, row in known.items():
            if uid not in present:
                self.store.keep_meta(row)
                self.store.run("DELETE FROM messages WHERE id=?", (row["id"],))
        wanted = [u for u in uids[-LIMIT:] if u not in known]
        info = conn.flags(sorted(set(wanted) | (present & set(known))))
        for uid, row in known.items():
            if uid in info:
                flags = info[uid][0]
                unread, flag = int("\\seen" not in flags), int("\\flagged" in flags)
                if (unread, flag) != (row["unread"], row["flag"]):
                    self.store.update(row["id"], unread=unread, flag=flag)
        new = []
        for uid in reversed(wanted):
            if uid not in info:
                continue
            flags, size = info[uid]
            if "\\deleted" in flags:
                continue
            complete = size <= mail.BIG
            raw = conn.fetch(uid, "" if complete else "HEADER")
            msg_id = self._insert(acc["id"], logical, str(uid), raw, complete,
                                  unread="\\seen" not in flags, flag="\\flagged" in flags)
            if logical == "inbox" and state and uid > state["maxuid"]:
                new.append(msg_id)
        highest = max([*uids, state["maxuid"] if state else 0])
        self.store.run("INSERT OR REPLACE INTO folders VALUES(?,?,?,?)", (*key, validity, highest))
        return new

    def _sync_pop(self, acc):
        conn = mail.pop_connect(acc["incoming"], acc["user"], self.password(acc))
        try:
            listing = [line.decode("utf-8", "replace").split(None, 1) for line in conn.uidl()[1]]
            seen = {r["uidl"] for r in self.store.all("SELECT uidl FROM pop_seen WHERE acc=?", (acc["id"],))}
            first = self.store.one("SELECT 1 FROM folders WHERE acc=? AND folder='inbox'", (acc["id"],)) is None
            fresh = [(n, uidl) for n, uidl in listing if uidl not in seen]
            if first:
                for _, uidl in fresh[:-LIMIT]:
                    self.store.run("INSERT OR IGNORE INTO pop_seen VALUES(?,?)", (acc["id"], uidl))
                fresh = fresh[-LIMIT:]
            new = []
            for number, uidl in fresh:
                raw = b"\r\n".join(conn.retr(int(number))[1]) + b"\r\n"
                msg_id = self._insert(acc["id"], "inbox", uidl, raw, True, unread=True, flag=False)
                self.store.run("INSERT OR IGNORE INTO pop_seen VALUES(?,?)", (acc["id"], uidl))
                if not first:
                    new.append(msg_id)
            self.store.run("INSERT OR REPLACE INTO folders VALUES(?,?,?,?)", (acc["id"], "inbox", "pop", 0))
            return new
        finally:
            try:
                conn.quit()  # messages stay on the server
            except Exception:
                conn.close()

    def _insert(self, acc_id, folder, uid, raw, complete, unread, flag):
        try:
            row = mail.summary(raw, complete)
        except Exception:
            row = mail.summary(raw, False)  # one broken message must not stop synchronisation
        row["atts"] = json.dumps(row["atts"], ensure_ascii=False)
        row.update(acc=acc_id, folder=folder, uid=uid, unread=int(unread), flag=int(flag), raw=raw if complete else None)
        if row["msgid"]:
            meta = self.store.one("SELECT pin,tag FROM meta WHERE acc=? AND msgid=?", (acc_id, row["msgid"]))
            if meta:
                row.update(pin=meta["pin"], tag=meta["tag"])
        return self.store.add(row)

    # ---------- message operations ----------
    def open_folder(self, conn, acc_id, logical, readonly=False):
        """Selects a folder to act on a known message. A UID means the same message only while
        UIDVALIDITY is unchanged; otherwise another message could be moved or deleted."""
        validity = conn.select(conn.map[logical], readonly)
        state = self.store.one("SELECT uidvalidity FROM folders WHERE acc=? AND folder=?", (acc_id, logical))
        if state and state["uidvalidity"] != validity:
            raise mail.MailError("gone", logical)

    def raw(self, msg_id):
        row = self.store.get(msg_id)
        if not row:
            raise mail.MailError("gone", msg_id)
        if row["raw"] is not None:
            return row["raw"]
        if not row["uid"]:
            return None
        with self.lock(row["acc"]):
            conn = self.imap(self.account(row["acc"]))
            self.open_folder(conn, row["acc"], row["folder"], readonly=True)
            raw = conn.fetch(row["uid"])
        fields = mail.summary(raw)
        self.store.update(row["id"], raw=raw, atts=json.dumps(fields["atts"], ensure_ascii=False), text=fields["text"])
        return raw

    def set_flag(self, msg_id, unread=None, flag=None):
        row = self.store.get(msg_id)
        if not row:
            return
        with self.lock(row["acc"]):
            acc = self.account(row["acc"])
            if row["uid"] and acc["protocol"] == "imap":
                conn = self.imap(acc)
                self.open_folder(conn, row["acc"], row["folder"])
                if unread is not None:
                    conn.store(row["uid"], "\\Seen", not unread)
                if flag is not None:
                    conn.store(row["uid"], "\\Flagged", flag)
            values = {k: int(v) for k, v in (("unread", unread), ("flag", flag)) if v is not None}
            if values:
                self.store.update(row["id"], **values)

    def target(self, acc, logical):
        """Server folder for a logical folder, creating it when missing."""
        conn = self.imap(acc)
        if logical not in conn.map:
            if logical == "inbox" or not (logical.startswith("@") or logical in FOLDERS):
                raise mail.MailError("folder", logical)
            name = conn.server_name(logical)
            conn.create(name)
            conn.map[logical] = name
            if logical.startswith("@") and logical[1:] not in acc["folders"]:
                acc["folders"].append(logical[1:])
                self.settings.save()
        return conn.map[logical]

    def move(self, msg_id, folder):
        row = self.store.get(msg_id)
        if not row or row["folder"] == folder:
            return
        with self.lock(row["acc"]):
            acc = self.account(row["acc"])
            if acc["protocol"] == "pop3" or not row["uid"]:
                if folder.startswith("@") and folder[1:] not in acc["folders"]:
                    acc["folders"].append(folder[1:])
                    self.settings.save()
                self.store.update(row["id"], folder=folder)
                return str(row["id"])
            conn = self.imap(acc)
            destination = self.target(acc, folder)
            self.open_folder(conn, row["acc"], row["folder"])
            conn.move(row["uid"], destination)
            self.store.keep_meta(row)
            self.store.run("DELETE FROM messages WHERE id=?", (row["id"],))
            self.sync_folder(acc, folder)
            found = row["msgid"] and self.store.one("SELECT id FROM messages WHERE acc=? AND folder=? AND msgid=? ORDER BY id DESC",
                                                    (row["acc"], folder, row["msgid"]))
            return str(found["id"]) if found else None

    def delete_forever(self, msg_id):
        row = self.store.get(msg_id)
        if not row:
            return
        with self.lock(row["acc"]):
            acc = self.account(row["acc"])
            if row["uid"] and acc["protocol"] == "imap":
                conn = self.imap(acc)
                self.open_folder(conn, row["acc"], row["folder"])
                conn.remove(row["uid"])
            self.store.run("DELETE FROM messages WHERE id=?", (row["id"],))

    # ---------- folders ----------
    def create_folder(self, acc_id, name):
        name = clean_folder_name(name)
        if not name:
            raise mail.MailError("foldername")
        with self.lock(acc_id):
            acc = self.account(acc_id)
            if any(f.lower() == name.lower() for f in acc["folders"]):
                return "@" + next(f for f in acc["folders"] if f.lower() == name.lower())
            if acc["protocol"] == "imap":
                conn = self.imap(acc)
                if conn.delim in name:
                    raise mail.MailError("foldername", name)
                self.target(acc, "@" + name)
            else:
                acc["folders"].append(name)
            self.settings.save()
        return "@" + name

    def delete_folder(self, acc_id, folder):
        """Messages go to the inbox first; the folder is deleted only when it is empty."""
        with self.lock(acc_id):
            acc = self.account(acc_id)
            if not folder.startswith("@"):
                raise mail.MailError("folder", folder)
            if acc["protocol"] == "imap":
                conn = self.imap(acc)
                name = conn.map.get(folder)
                if name:
                    if any(k.startswith(folder + "/") for k in conn.map):
                        raise mail.MailError("subfolders", folder[1:])
                    conn.select(name)
                    if conn.uids():
                        conn.move("1:*", "INBOX")
                        conn.expunge_without_uidplus()
                        if conn.uids():
                            raise mail.MailError("notempty", folder[1:])
                    conn.delete(name)
                    conn.map.pop(folder, None)
                self.store.run("DELETE FROM messages WHERE acc=? AND folder=? AND uid IS NOT NULL", (acc_id, folder))
                self.sync_folder(acc, "inbox")
            self.store.run("UPDATE messages SET folder='inbox' WHERE acc=? AND folder=?", (acc_id, folder))
            acc["folders"] = [f for f in acc["folders"] if "@" + f != folder]
            for r in self.settings.rules:
                if r["acc"] in ("all", acc_id) and r["actions"]["move"] == folder:
                    r["on"] = False
            self.settings.save()

    # ---------- rules ----------
    @staticmethod
    def _matches(row, cond):
        if cond["field"] == "attach":
            return row["atts"] != "[]"
        texts = {"from": [row["from_name"], row["from_addr"]], "to": (row["rcpt"] + "," + row["cc"]).split(","),
                 "subject": [row["subject"]], "body": [row["text"]]}[cond["field"]]
        texts = [t.strip().lower() for t in texts]
        value = cond["value"].lower()
        if cond["op"] == "equals":
            return value in texts
        found = any(value in t for t in texts)
        return not found if cond["op"] == "notContains" else found

    def apply_rules(self, ids):
        count, failure = 0, None
        for msg_id in ids:
            try:
                count += self._apply_to(msg_id)
            except Exception as e:  # finish the other messages, then report
                failure = failure or e
        if failure:
            raise failure
        return count

    def _apply_to(self, msg_id):
        row = self.store.get(msg_id)
        if not row:
            return 0
        read = flag = pin = False
        tag, move, touched = None, "", False
        for rule in self.settings.rules:
            if not rule["on"] or rule["acc"] not in ("all", row["acc"]):
                continue
            test = any if rule["match"] == "any" else all
            if not test(self._matches(row, c) for c in rule["conds"]):
                continue
            touched = True
            a = rule["actions"]
            read, flag, pin = read or a["read"], flag or a["flag"], pin or a["pin"]
            tag, move = a["tag"] or tag, a["move"] or move
            if rule["stop"]:
                break
        if not touched:
            return 0
        if pin or tag:
            self.store.update(msg_id, **({"pin": 1} if pin else {}), **({"tag": tag} if tag else {}))
        if (read and row["unread"]) or (flag and not row["flag"]):
            self.set_flag(msg_id, unread=False if read else None, flag=True if flag else None)
        if move:
            self.move(msg_id, move)
        return 1

    # ---------- sending ----------
    def send(self, acc_id, message, sender, recipients, progress, bcc=()):
        """Sends and stores a copy. Returns a warning code or ''."""
        acc = self.account(acc_id)
        password = self.password(acc)
        progress(0)
        refused = mail.smtp_send(acc["outgoing"], acc["user"], password, sender, recipients, message)
        progress(1)
        warning = "refused" if refused else ""
        if isinstance(message, bytes):  # signed or encrypted
            raw = (b"Bcc: " + ", ".join(bcc).encode() + b"\r\n" if bcc else b"") + message
        else:
            if bcc:
                message["Bcc"] = ", ".join(bcc)  # only in the stored copy
            raw = message.as_bytes(policy=message.policy.clone(linesep="\r\n"))
        try:
            with self.lock(acc_id):
                if acc["protocol"] == "pop3":
                    self._insert(acc_id, "sent", None, raw, True, unread=False, flag=False)
                else:
                    conn = self.imap(acc)
                    # Gmail files its own copy of everything sent through its SMTP
                    if not acc["outgoing"]["host"].endswith(("gmail.com", "googlemail.com")):
                        conn.append(self.target(acc, "sent"), raw)
                    else:
                        time.sleep(1)
                    self.sync_folder(acc, "sent")
        except Exception:
            # the message is already out: never report this as a failed send
            self.drop(acc_id)
            warning = "nocopy"
        return warning
