"""Local message cache (SQLite)."""
import json
import os
import sqlite3
import threading

from .config import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, acc TEXT NOT NULL, folder TEXT NOT NULL, uid TEXT, msgid TEXT DEFAULT '',
  from_name TEXT DEFAULT '', from_addr TEXT DEFAULT '', rcpt TEXT DEFAULT '', cc TEXT DEFAULT '', subject TEXT DEFAULT '',
  date REAL DEFAULT 0, unread INTEGER DEFAULT 0, flag INTEGER DEFAULT 0, pin INTEGER DEFAULT 0, tag TEXT DEFAULT '',
  other INTEGER DEFAULT 0, atts TEXT DEFAULT '[]', text TEXT DEFAULT '', raw BLOB, draft TEXT);
CREATE INDEX IF NOT EXISTS messages_uid ON messages(acc, folder, uid);
CREATE TABLE IF NOT EXISTS folders(acc TEXT, folder TEXT, uidvalidity TEXT, maxuid INTEGER, PRIMARY KEY(acc, folder));
CREATE TABLE IF NOT EXISTS pop_seen(acc TEXT, uidl TEXT, PRIMARY KEY(acc, uidl));
CREATE TABLE IF NOT EXISTS meta(acc TEXT, msgid TEXT, pin INTEGER, tag TEXT, PRIMARY KEY(acc, msgid));
"""
SUMMARY = "id,acc,folder,uid,from_name,from_addr,rcpt,cc,subject,date,unread,flag,pin,tag,other,atts,substr(text,1,2000) AS text,draft IS NOT NULL AS isdraft"


class Store:
    def __init__(self):
        path = data_dir() / "mail.db"
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        os.chmod(path, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def all(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        rows = self.all(sql, args)
        return rows[0] if rows else None

    def run(self, sql, args=()):
        with self.lock, self.db:
            return self.db.execute(sql, args).lastrowid

    def add(self, row):
        keys = ",".join(row)
        return self.run(f"INSERT INTO messages({keys}) VALUES({','.join('?' * len(row))})", list(row.values()))

    def update(self, msg_id, **values):
        sets = ",".join(f"{k}=?" for k in values)
        self.run(f"UPDATE messages SET {sets} WHERE id=?", [*values.values(), msg_id])

    def get(self, msg_id):
        return self.one("SELECT * FROM messages WHERE id=?", (int(msg_id),))

    def summaries(self):
        out = []
        for r in self.all(f"SELECT {SUMMARY} FROM messages ORDER BY date DESC"):
            out.append({"id": str(r["id"]), "acc": r["acc"], "folder": r["folder"], "from": r["from_name"] or r["from_addr"],
                        "addr": r["from_addr"], "to": r["rcpt"], "cc": r["cc"], "subject": r["subject"],
                        "date": r["date"] * 1000, "unread": bool(r["unread"]), "flag": bool(r["flag"]), "pin": bool(r["pin"]),
                        "tag": r["tag"], "other": bool(r["other"]), "atts": json.loads(r["atts"]), "text": r["text"],
                        "draft": bool(r["isdraft"])})
        return out

    def keep_meta(self, row):
        """Pins and labels are local; remember them so they survive a server-side move."""
        if row["msgid"]:
            self.run("INSERT OR REPLACE INTO meta VALUES(?,?,?,?)", (row["acc"], row["msgid"], row["pin"], row["tag"]))

    def forget_account(self, acc, keep_local=False):
        """keep_local keeps what exists only on this computer: drafts and POP3 sent copies."""
        server_only = " AND uid IS NOT NULL" if keep_local else ""
        self.run(f"DELETE FROM messages WHERE acc=?{server_only}", (acc,))
        for table in ("folders", "pop_seen") if keep_local else ("folders", "pop_seen", "meta"):
            self.run(f"DELETE FROM {table} WHERE acc=?", (acc,))
