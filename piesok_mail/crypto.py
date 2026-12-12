"""OpenPGP (GnuPG) and S/MIME (OpenSSL): keys, protecting outgoing mail, opening received mail.

OpenPGP secret keys stay in the user's GnuPG keyring; their passphrase is asked by gpg-agent
and never passes through this application. S/MIME keys are kept here, encrypted with a random
passphrase stored in the desktop keyring.

Which key belongs to which address is remembered by e-mail address, so one key can serve any
number of mailboxes. A key of somebody else is used only after the user has confirmed it."""
import base64
import datetime
import json
import os
import re
import secrets as random
import subprocess
import tempfile
import threading
from email.utils import getaddresses
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from . import mail
from .mail import MailError

METHODS = ("pgp", "smime")
TIMEOUT = 180  # includes the time the user needs to type a passphrase
MAX_PLAIN = 60_000_000
FINGERPRINT = re.compile(r"[0-9A-F]{40}|[0-9A-F]{64}")
# classic (MDC) packets: what other mail programs can read, instead of GnuPG's own OCB mode
PREFERENCES = "SHA512 SHA384 SHA256 AES256 AES192 AES ZLIB BZIP2 ZIP Uncompressed"
SIGNATURE_TYPES = {"application/pgp-signature", "application/pkcs7-signature", "application/x-pkcs7-signature"}
ENVELOPE_TYPES = {"application/pkcs7-mime", "application/x-pkcs7-mime"}


def crlf(data):
    return re.sub(rb"\r\n|\r|\n", b"\r\n", data)


def pretty(fingerprint):
    return " ".join(fingerprint[i:i + 4] for i in range(0, len(fingerprint), 4))


def _day(timestamp):
    return datetime.datetime.fromtimestamp(timestamp, datetime.timezone.utc).strftime("%Y-%m-%d")


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


class Crypto:
    gpg_options = []  # tests add loopback pinentry here

    def __init__(self, config, data, keyring):
        self.file = Path(config) / "crypto.json"
        self.data, self.keyring = Path(data), keyring
        self.own_dir, self.cert_dir = self.data / "smime" / "own", self.data / "smime" / "certs"
        for folder in (self.data / "smime", self.own_dir, self.cert_dir):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        try:
            stored = json.loads(self.file.read_text("utf-8"))
        except (OSError, ValueError):
            stored = {}
        self.map = {part: stored.get(part, {}) if isinstance(stored, dict) else {} for part in ("own", "trusted")}

    # ---------- which key belongs to whom ----------
    def _save(self):
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.map, f, indent=2)
        os.replace(tmp, self.file)

    def assigned(self, part, email, method):
        return self.map[part].get(email.lower(), {}).get(method, "")

    def _set(self, part, email, method, key_id):
        with self.lock:
            entry = self.map[part].setdefault(email.lower(), {})
            if key_id:
                entry[method] = key_id
            else:
                entry.pop(method, None)
            if not entry:
                self.map[part].pop(email.lower())
            self._save()

    # ---------- running the tools ----------
    def _workdir(self):
        return tempfile.TemporaryDirectory(prefix="open-", dir=self.data)

    def _gpg(self, args, data=b""):
        """Returns (exit code, output, status lines). Never contacts a key server."""
        with self._workdir() as work:
            status = os.path.join(work, "status")
            command = ["gpg", "--no-options", "--batch", "--no-tty", "--status-file", status, "--no-auto-key-retrieve",
                       "--no-auto-key-locate", "--disable-dirmngr", "--no-auto-check-trustdb",
                       "--max-output", str(MAX_PLAIN), *self.gpg_options, *args]
            try:
                done = subprocess.run(command, input=data, capture_output=True, timeout=TIMEOUT)
            except FileNotFoundError:
                raise MailError("crypto", "gpg is not installed")
            except subprocess.TimeoutExpired:
                raise MailError("cryptotime")
            try:
                with open(status, encoding="utf-8", errors="replace") as f:
                    lines = [line.split()[1:] for line in f.read().split("\n") if line.startswith("[GNUPG:] ")]
            except OSError:
                lines = []
            return done.returncode, done.stdout, lines

    def _openssl(self, args, data=b"", passphrase=""):
        try:
            return subprocess.run(["openssl", "cms", *args], input=data, capture_output=True, timeout=60,
                                  env={**os.environ, "PIESOK_KEYPASS": passphrase})
        except FileNotFoundError:
            raise MailError("crypto", "openssl is not installed")
        except subprocess.TimeoutExpired:
            raise MailError("cryptotime")

    # ---------- OpenPGP keys ----------
    @staticmethod
    def _parse_colons(output):
        keys, current = [], None
        for line in output.decode("utf-8", "replace").split("\n"):
            f = line.split(":")
            if f[0] in ("pub", "sec"):
                caps, validity = f[11] if len(f) > 11 else "", f[1]
                usable = not set(validity) & set("erdi") and "D" not in caps
                current = {"id": "", "name": "", "emails": [], "secret": f[0] == "sec",
                           "expires": _day(int(f[6])) if f[6].isdigit() else "",
                           "sign": usable and "S" in caps, "encrypt": usable and "E" in caps}
                if f[6].isdigit() and int(f[6]) < _now().timestamp():
                    current["sign"] = current["encrypt"] = False
                keys.append(current)
            elif f[0] in ("sub", "ssb"):
                continue
            elif current and f[0] == "fpr" and not current["id"]:
                current["id"] = f[9]
            elif current and f[0] == "uid" and f[1] != "r":
                uid = re.sub(r"\\x([0-9a-f]{2})", lambda m: chr(int(m[1], 16)), f[9])
                found = re.search(r"<([^<>]+@[^<>]+)>\s*$", uid)
                address = found[1] if found else uid if "@" in uid and " " not in uid else ""
                if address and address.lower() not in current["emails"]:
                    current["emails"].append(address.lower())
                current["name"] = current["name"] or mail.clean_text(uid)[:200]
        return [k for k in keys if FINGERPRINT.fullmatch(k["id"])]

    def pgp_keys(self, secret=False):
        _, out, _ = self._gpg(["--with-colons", "--fixed-list-mode", "--list-secret-keys" if secret else "--list-keys"])
        return self._parse_colons(out)

    def _pgp_key(self, fingerprint, secret=False):
        return next((k for k in self.pgp_keys(secret) if k["id"] == fingerprint), None)

    def generate_pgp(self, name, emails, algorithm="modern"):
        name = re.sub(r"[<>()\x00-\x1f\x7f]", "", name).strip(" -")[:100] or emails[0].lstrip("-") or "key"
        algo, usage = ("rsa3072", "sign,cert") if algorithm == "rsa" else ("future-default", "default")
        code, _, status = self._gpg(["--default-preference-list", PREFERENCES, "--quick-generate-key", "--",
                                     f"{name} <{emails[0]}>", algo, usage, "3y"])
        created = next((s[2] for s in status if s[0] == "KEY_CREATED" and len(s) > 2), "")
        if code or not created:
            raise MailError("crypto", "the key was not created")
        if algorithm == "rsa":
            if self._gpg(["--quick-add-key", "--", created, "rsa3072", "encr", "3y"])[0]:
                raise MailError("crypto", "the encryption key was not created")
        for address in emails[1:]:
            self._add_uid(created, name, address)
        if emails[1:]:
            self._gpg(["--quick-set-primary-uid", "--", created, f"{name} <{emails[0]}>"])
        for address in emails:
            self._set("own", address, "pgp", created)
        return created

    def _add_uid(self, fingerprint, name, address):
        name = re.sub(r"\s*<[^<>]*>\s*$", "", name).strip(" -") or address.lstrip("-") or "key"
        if self._gpg(["--quick-add-uid", "--", fingerprint, f"{name} <{address}>"])[0]:
            raise MailError("crypto", f"the address {address} was not added to the key")

    # ---------- S/MIME certificates ----------
    @staticmethod
    def _cert_info(cert, secret):
        emails = []
        try:
            san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            emails = [e.lower() for e in san.get_values_for_type(x509.RFC822Name)]
        except x509.ExtensionNotFound:
            pass
        emails += [a.value.lower() for a in cert.subject.get_attributes_for_oid(NameOID.EMAIL_ADDRESS)
                   if a.value.lower() not in emails]
        common = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        issuer = cert.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
        fresh = cert.not_valid_before_utc <= _now() <= cert.not_valid_after_utc
        return {"id": cert.fingerprint(hashes.SHA256()).hex().upper(), "emails": emails, "secret": secret,
                "name": mail.clean_text(str(common[0].value) if common else (emails[0] if emails else "?"))[:200],
                "issuer": mail.clean_text(str(issuer[0].value))[:200] if issuer else "",
                "expires": cert.not_valid_after_utc.strftime("%Y-%m-%d"), "sign": fresh and secret, "encrypt": fresh}

    def certificates(self, own=False):
        out = []
        for path in sorted((self.own_dir if own else self.cert_dir).glob("*.pem")):
            try:
                info = self._cert_info(x509.load_pem_x509_certificates(path.read_bytes())[0], own)
            except (ValueError, IndexError, OSError):
                continue
            if info["id"] == path.stem:
                out.append(info)
        return out

    def _cert_path(self, key_id, own=False):
        if not FINGERPRINT.fullmatch(str(key_id)):
            raise MailError("nokey", "")
        path = (self.own_dir if own else self.cert_dir) / f"{key_id}.pem"
        if not path.exists():
            raise MailError("nokey", pretty(key_id)[:19])
        return path

    def _keep_cert(self, cert):
        info = self._cert_info(cert, False)
        path = self.cert_dir / f"{info['id']}.pem"
        if not path.exists():
            path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return info

    def _keep_own(self, key, cert, chain=()):
        info = self._cert_info(cert, True)
        passphrase = random.token_urlsafe(32)
        self.keyring.set_password("smime:" + info["id"], passphrase)
        pem = b"".join(c.public_bytes(serialization.Encoding.PEM) for c in (cert, *chain))
        (self.own_dir / f"{info['id']}.pem").write_bytes(pem)
        fd = os.open(self.own_dir / f"{info['id']}.key", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.BestAvailableEncryption(passphrase.encode())))
        return info

    def _own_key(self, key_id):
        cert = self._cert_path(key_id, own=True)
        passphrase = self.keyring.get_password("smime:" + key_id)
        if passphrase is None:
            raise MailError("keyring", "the certificate's passphrase is missing")
        return str(cert), str(cert.with_suffix(".key")), passphrase

    def generate_smime(self, name, emails):
        """A self-signed certificate: recipients have to confirm it themselves."""
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, mail.clean_text(name).strip()[:60] or emails[0][:60])])
        usage = x509.KeyUsage(digital_signature=True, key_encipherment=True, content_commitment=True, data_encipherment=False,
                              key_agreement=False, key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False)
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(_now() - datetime.timedelta(days=1)).not_valid_after(_now() + datetime.timedelta(days=1095))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(usage, critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False)
                .add_extension(x509.SubjectAlternativeName([x509.RFC822Name(e) for e in emails]), critical=False)
                .sign(key, hashes.SHA256()))
        info = self._keep_own(key, cert)
        for address in emails:
            self._set("own", address, "smime", info["id"])
        return info["id"]

    # ---------- what the interface needs ----------
    def state(self):
        return {"own": {"pgp": self.pgp_keys(secret=True), "smime": self.certificates(own=True)},
                "assigned": self.map["own"], "trusted": self.map["trusted"],
                "others": {"pgp": self.pgp_keys(), "smime": self.certificates()}}

    def assign(self, email, method, key_id):
        """Uses one of the user's keys for an address; the same key may serve many addresses."""
        if method not in METHODS:
            raise MailError("nokey", email)
        if key_id:
            found = self._pgp_key(key_id, secret=True) if method == "pgp" else \
                next((c for c in self.certificates(own=True) if c["id"] == key_id), None)
            if not found:
                raise MailError("nokey", email)
            # OpenPGP programs match keys by the address written in them
            if method == "pgp" and email.lower() not in found["emails"]:
                self._add_uid(key_id, found["name"], email)
        self._set("own", email, method, key_id)

    def trust(self, email, method, key_id):
        """The user confirmed (fingerprint) that this key belongs to this address."""
        if method not in METHODS:
            raise MailError("nokey", email)
        if key_id:
            keys = self.pgp_keys() if method == "pgp" else self.certificates()
            found = next((k for k in keys if k["id"] == key_id), None)
            if not found or email.lower() not in found["emails"]:
                raise MailError("nokey", email)
        self._set("trusted", email, method, key_id)

    def _usable(self, method, email):
        """(key id, candidates) for encrypting to an address; the id is empty until confirmed."""
        keys = self.pgp_keys() if method == "pgp" else self.certificates() + self.certificates(own=True)
        good = {k["id"]: k for k in keys if k["encrypt"] and email.lower() in k["emails"]}
        for part in ("own", "trusted"):
            key_id = self.assigned(part, email, method)
            if key_id in good:
                return key_id, []
        return "", list(good.values())

    def recipients(self, method, sender, emails):
        if method not in METHODS:
            return {"ownKey": False, "missing": []}
        own = self.assigned("own", sender, method)
        missing = []
        for email in emails[:200]:
            key_id, candidates = self._usable(method, email)
            if not key_id:
                missing.append({"email": email, "candidates": candidates})
        return {"ownKey": bool(own), "missing": missing}

    def public_key(self, method, key_id):
        """(file name, bytes) of a public key to give to others."""
        if method == "pgp" and FINGERPRINT.fullmatch(str(key_id)):
            code, out, _ = self._gpg(["--armor", "--export", key_id])
            if code or not out:
                raise MailError("nokey", "")
            return f"openpgp-{key_id[-16:]}.asc", out
        if method == "smime":
            path = self._cert_path(key_id, own=True)
            return f"smime-{key_id[:16]}.pem", path.read_bytes()
        raise MailError("nokey", "")

    def secret_key(self, method, key_id, password):
        """(file name, bytes) of a private key, for the user's backup."""
        if method == "pgp" and FINGERPRINT.fullmatch(str(key_id)):
            code, out, _ = self._gpg(["--armor", "--export-secret-keys", key_id])
            if code or not out:
                raise MailError("crypto", "the key was not exported")
            return f"openpgp-{key_id[-16:]}-PRIVATE.asc", out
        if method == "smime":
            if len(password) < 8:
                raise MailError("shortpass")
            cert_file, key_file, passphrase = self._own_key(key_id)
            certs = x509.load_pem_x509_certificates(Path(cert_file).read_bytes())
            key = serialization.load_pem_private_key(Path(key_file).read_bytes(), passphrase.encode())
            return f"smime-{key_id[:16]}-PRIVATE.p12", pkcs12.serialize_key_and_certificates(
                b"Piesok Mail", key, certs[0], certs[1:] or None, serialization.BestAvailableEncryption(password.encode()))
        raise MailError("nokey", "")

    # ---------- importing ----------
    def _read_keyfile(self, data, password):
        """Returns (kind, entries, objects) without storing anything."""
        if len(data) > 2_000_000:
            raise MailError("badkey")
        if b"BEGIN CERTIFICATE" in data:
            try:
                certs = x509.load_pem_x509_certificates(data)
            except ValueError:
                raise MailError("badkey")
            return "cert", [self._cert_info(c, False) for c in certs], certs
        if b"BEGIN PGP" not in data:
            try:
                cert = x509.load_der_x509_certificate(data)
                return "cert", [self._cert_info(cert, False)], [cert]
            except ValueError:
                pass
            if data[:1] == b"\x30":  # PKCS#12
                try:
                    key, cert, chain = pkcs12.load_key_and_certificates(data, password.encode())
                except ValueError:
                    raise MailError("badpass" if password else "needpass")
                if not key or not cert:
                    raise MailError("badkey")
                return "p12", [self._cert_info(cert, True)], (key, cert, chain)
        _, out, _ = self._gpg(["--with-colons", "--fixed-list-mode", "--import-options", "show-only", "--import"], data)
        entries = self._parse_colons(out)
        if not entries:
            raise MailError("badkey")
        return "pgp", entries, None

    def inspect(self, data, password=""):
        kind, entries, _ = self._read_keyfile(data, password)
        if len(entries) > 20:
            raise MailError("badkey")
        method = "pgp" if kind == "pgp" else "smime"
        for e in entries:
            e["fingerprint"] = pretty(e["id"])
            e["replaces"] = [a for a in e["emails"] if self.assigned("trusted", a, method) not in ("", e["id"])]
        return {"kind": kind, "method": method, "entries": entries, "secret": any(e["secret"] for e in entries)}

    def import_keys(self, data, password, confirmed, identities):
        """confirmed: {key id: [addresses]} the user accepted; identities: the user's own addresses."""
        kind, entries, objects = self._read_keyfile(data, password)
        mine = {a.lower() for a in identities}
        method = "pgp" if kind == "pgp" else "smime"
        if kind == "pgp":
            if self._gpg(["--import"], data)[0] not in (0, 2):
                raise MailError("badkey")
        elif kind == "p12":
            self._keep_own(*objects)
        else:
            for cert in objects:
                self._keep_cert(cert)
        for e in entries:
            for address in e["emails"]:
                if e["secret"]:
                    if address in mine and not self.assigned("own", address, method):
                        self._set("own", address, method, e["id"])
                elif address in [a.lower() for a in confirmed.get(e["id"], [])] and address not in mine:
                    self._set("trusted", address, method, e["id"])
        return len(entries)

    # ---------- protecting outgoing mail ----------
    def protect(self, method, content, sender, recipients, hidden, sign, encrypt):
        """content is a complete MIME entity with CRLF line ends; returns (headers, body) of the message."""
        if method not in METHODS:
            raise MailError("crypto", "unknown method")
        own = self.assigned("own", sender, method)
        if not own:
            raise MailError("ownkey", sender)
        ids, hidden_ids, missing = [], [], []
        if encrypt:
            for bucket, addresses in ((ids, recipients), (hidden_ids, hidden)):
                for address in addresses:
                    key_id = self._usable(method, address)[0]
                    bucket.append(key_id) if key_id else missing.append(address)
            if missing:
                raise MailError("nokey", ", ".join(missing))
            ids.append(own)  # so that the sender can read the stored copy
        boundary = "=_" + random.token_hex(16)
        if method == "pgp":
            return self._protect_pgp(content, own, ids, hidden_ids, sign, encrypt, boundary)
        if hidden_ids:
            raise MailError("smimebcc")  # the recipient list of the envelope would reveal them
        if sign:
            content = self._smime_sign(content, own, boundary)
        if encrypt:
            certs = [str(self._cert_path(i, own=(self.own_dir / f"{i}.pem").exists())) for i in dict.fromkeys(ids)]
            done = self._openssl(["-encrypt", "-binary", "-aes-256-cbc", "-outform", "DER", *certs], content)
            if done.returncode:
                raise MailError("crypto", done.stderr.decode("utf-8", "replace")[-200:])
            headers = ('Content-Type: application/pkcs7-mime; smime-type=enveloped-data; name="smime.p7m"\r\n'
                       'Content-Transfer-Encoding: base64\r\nContent-Disposition: attachment; filename="smime.p7m"\r\n')
            return headers, crlf(base64.encodebytes(done.stdout))
        headers, _, body = content.partition(b"\r\n\r\n")
        return headers.decode() + "\r\n", body

    def _smime_sign(self, content, own, boundary):
        cert, key, passphrase = self._own_key(own)
        if not self._cert_info(x509.load_pem_x509_certificates(Path(cert).read_bytes())[0], True)["sign"]:
            raise MailError("expired")
        done = self._openssl(["-sign", "-binary", "-md", "sha256", "-signer", cert, "-inkey", key,
                              "-passin", "env:PIESOK_KEYPASS", "-certfile", cert, "-outform", "DER"], content, passphrase)
        if done.returncode:
            raise MailError("crypto", done.stderr.decode("utf-8", "replace")[-200:])
        b = boundary.encode()
        head = (f'Content-Type: multipart/signed; protocol="application/pkcs7-signature"; micalg=sha-256;\r\n'
                f' boundary="{boundary}"\r\n\r\n').encode()
        return (head + b"--" + b + b"\r\n" + content + b"\r\n--" + b + b"\r\n"
                b'Content-Type: application/pkcs7-signature; name="smime.p7s"\r\nContent-Transfer-Encoding: base64\r\n'
                b'Content-Disposition: attachment; filename="smime.p7s"\r\n\r\n'
                + crlf(base64.encodebytes(done.stdout)) + b"--" + b + b"--\r\n")

    def _protect_pgp(self, content, own, ids, hidden_ids, sign, encrypt, boundary):
        b = boundary.encode()
        if encrypt:
            args = ["--armor", "--trust-model", "always"]
            for key_id in dict.fromkeys(ids):
                args += ["--recipient", key_id]
            for key_id in dict.fromkeys(hidden_ids):
                args += ["--hidden-recipient", key_id]
            if sign:
                args += ["--sign", "--local-user", own, "--digest-algo", "SHA256"]
            code, out, status = self._gpg([*args, "--encrypt"], content)
            if code or not any(s[0] == "END_ENCRYPTION" for s in status):
                raise MailError("crypto", "encryption failed")
            headers = f'Content-Type: multipart/encrypted; protocol="application/pgp-encrypted";\r\n boundary="{boundary}"\r\n'
            body = (b"--" + b + b"\r\nContent-Type: application/pgp-encrypted\r\n\r\nVersion: 1\r\n\r\n--" + b +
                    b'\r\nContent-Type: application/octet-stream; name="encrypted.asc"\r\n'
                    b'Content-Disposition: inline; filename="encrypted.asc"\r\n\r\n' + crlf(out) + b"--" + b + b"--\r\n")
            return headers, body
        if not sign:
            headers, _, body = content.partition(b"\r\n\r\n")
            return headers.decode() + "\r\n", body
        code, out, status = self._gpg(["--armor", "--local-user", own, "--digest-algo", "SHA256", "--detach-sign"], content)
        if code or not any(s[0] == "SIG_CREATED" for s in status):
            raise MailError("crypto", "signing failed")
        headers = (f'Content-Type: multipart/signed; protocol="application/pgp-signature"; micalg=pgp-sha256;\r\n'
                   f' boundary="{boundary}"\r\n')
        body = (b"--" + b + b"\r\n" + content + b"\r\n--" + b + b"\r\n"
                b'Content-Type: application/pgp-signature; name="signature.asc"\r\n'
                b'Content-Disposition: attachment; filename="signature.asc"\r\n\r\n' + crlf(out) + b"--" + b + b"--\r\n")
        return headers, body

    # ---------- opening received mail ----------
    def open(self, raw):
        """Returns (content to display or None, information about the protection).

        Only protection of the message as a whole is recognised: an encrypted or signed part
        hidden among other parts is ignored, so it cannot be mixed with foreign content."""
        info = {"method": "", "encrypted": False, "signature": None, "error": ""}
        msg = mail.parse(raw)
        senders = [a.lower() for _, a in getaddresses([str(v) for v in msg.get_all("From", [])]) if a]
        sender = senders[0] if len(senders) == 1 else ""
        try:
            content = self._layer(crlf(raw), sender, info, 0)
            return (content if info["method"] else raw), info
        except MailError as e:
            info["error"] = e.code
        except Exception:
            info["error"] = "decrypt"  # damaged or hostile data
        return (None if info["encrypted"] else raw), info

    def _layer(self, raw, sender, info, depth):
        msg = mail.parse(raw)
        kind = msg.get_content_type()
        if depth > 2:
            return raw
        protocol = str(msg.get_param("protocol") or "").lower()
        if kind == "multipart/signed" and protocol in SIGNATURE_TYPES and info["signature"] is None:
            content, signature = self._split(raw, msg)
            signature = mail.parse(signature).get_payload(decode=True) or b""
            info["method"] = info["method"] or ("pgp" if "pgp" in protocol else "smime")
            if "pgp" in protocol:
                info["signature"] = self._verify_pgp(content, signature, sender)
            else:
                info["signature"] = self._verify_smime(signature, sender, content)[0]
            return content  # display exactly what was verified
        if kind == "multipart/encrypted" and protocol == "application/pgp-encrypted" and not info["encrypted"]:
            parts = msg.get_payload() if msg.is_multipart() else []
            if len(parts) != 2:
                raise MailError("decrypt")
            info.update(method="pgp", encrypted=True)
            return self._layer(self._decrypt_pgp(parts[1].get_payload(decode=True) or b"", sender, info), sender, info, depth + 1)
        if kind in ENVELOPE_TYPES:
            data = msg.get_payload(decode=True) or b""
            smime = str(msg.get_param("smime-type") or "").lower()
            if smime != "signed-data" and not info["encrypted"]:
                info.update(method="smime", encrypted=True)
                return self._layer(self._decrypt_smime(data), sender, info, depth + 1)
            if smime == "signed-data" and info["signature"] is None:
                info["method"] = info["method"] or "smime"
                info["signature"], content = self._verify_smime(data, sender)
                if content is None:
                    raise MailError("decrypt")
                return content
        if kind == "text/plain" and not msg.is_multipart() and depth == 0:
            return self._inline_pgp(raw, msg, sender, info)
        return raw

    @staticmethod
    def _split(raw, msg):
        boundary = msg.get_boundary()
        start = raw.find(b"\r\n\r\n")
        if not boundary or start < 0:
            raise MailError("decrypt")
        pieces = re.split(rb"\r\n--" + re.escape(boundary.encode("utf-8", "replace")) + rb"(?=--|[ \t]*\r\n)", raw[start + 2:])
        if len(pieces) != 4 or not pieces[3].startswith(b"--"):
            raise MailError("decrypt")
        return tuple(p[p.find(b"\r\n") + 2:] for p in pieces[1:3])

    def _inline_pgp(self, raw, msg, sender, info):
        """Old style: the armoured block is the whole text of the message."""
        data = (msg.get_payload(decode=True) or b"").strip()
        for begin, end, encrypted in ((b"-----BEGIN PGP MESSAGE-----", b"-----END PGP MESSAGE-----", True),
                                      (b"-----BEGIN PGP SIGNED MESSAGE-----", b"-----END PGP SIGNATURE-----", False)):
            if data.startswith(begin) and data.endswith(end) and data.count(begin) == 1 and data.count(end) == 1:
                info.update(method="pgp", encrypted=encrypted)
                if encrypted:
                    text = self._decrypt_pgp(data, sender, info)
                else:
                    _, text, status = self._gpg(["--decrypt"], data)
                    info["signature"] = self._judge_pgp(status, sender)
                    if not info["signature"]:
                        return raw
                return b"Content-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: 8bit\r\n\r\n" + text
        return raw

    def _decrypt_pgp(self, data, sender, info):
        # only messages encrypted to a key: a password-protected one would pop up a password prompt
        _, _, listed = self._gpg(["--list-only", "--decrypt"], data)
        if not any(s[0] == "ENC_TO" for s in listed):
            raise MailError("decrypt")
        _, out, status = self._gpg(["--decrypt"], data)
        words = [s[0] for s in status]
        protected = any(s[0] == "DECRYPTION_INFO" and (s[1] != "0" or (len(s) > 3 and s[3] != "0")) for s in status)
        # output without an integrity check must never be shown
        if "DECRYPTION_OKAY" not in words or "DECRYPTION_FAILED" in words or "BADMDC" in words or not protected:
            raise MailError("decrypt")
        signature = self._judge_pgp(status, sender)
        if signature:
            info["signature"] = signature
        return out

    def _verify_pgp(self, content, signature, sender):
        with self._workdir() as work:
            path = Path(work) / "signature"
            path.write_bytes(signature)
            _, _, status = self._gpg(["--verify", str(path), "-"], content)
        if any(s[0] == "PLAINTEXT" for s in status):  # a signed message posing as a detached signature
            status = []
        return self._judge_pgp(status, sender) or {"status": "bad", "name": "", "fingerprint": "", "id": ""}

    def _judge_pgp(self, status, sender):
        words = [s[0] for s in status]
        result = {"status": "bad", "name": "", "fingerprint": "", "id": ""}
        if not set(words) & {"GOODSIG", "BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG"}:
            return None
        if "BADSIG" in words or words.count("NEWSIG") > 1 or words.count("GOODSIG") > 1:
            return result
        if "ERRSIG" in words:
            return {**result, "status": "unknown"}
        if set(words) & {"EXPSIG", "EXPKEYSIG", "REVKEYSIG"}:
            return {**result, "status": "expired"}
        valid = next((s for s in status if s[0] == "VALIDSIG"), None)
        key = self._pgp_key(valid[-1]) if valid and "GOODSIG" in words else None
        if not key:
            return result
        return self._judge("pgp", key, sender, False)

    def _judge(self, method, key, sender, chain):
        """valid: right address and confirmed (or issued by a trusted authority)."""
        out = {"name": key["name"], "fingerprint": pretty(key["id"]), "id": key["id"], "status": "unverified"}
        if not sender or sender not in key["emails"]:
            out["status"] = "mismatch"
        elif chain or key["id"] in (self.assigned("own", sender, method), self.assigned("trusted", sender, method)):
            out["status"] = "valid"
        return out

    def _verify_smime(self, signature, sender, content=None):
        """Returns (result, verified content). content is given for a detached signature."""
        bad = {"status": "bad", "name": "", "fingerprint": "", "id": ""}
        with self._workdir() as work:
            sig, signed, out, signer = (os.path.join(work, n) for n in ("sig", "content", "out", "signer.pem"))
            Path(sig).write_bytes(signature)
            args = ["-verify", "-binary", "-inform", "DER", "-in", sig, "-out", out, "-signer", signer]
            if content is not None:
                Path(signed).write_bytes(content)
                args += ["-content", signed]
            chain = not self._openssl(args).returncode
            if not chain and self._openssl([*args, "-noverify"]).returncode:
                return bad, None
            try:
                certs = x509.load_pem_x509_certificates(Path(signer).read_bytes())
                verified = Path(out).read_bytes()
            except (OSError, ValueError):
                return bad, None
        # one signer, and what was verified has to be what is shown
        if len(certs) != 1 or (content is not None and verified != content):
            return bad, None
        info = self._keep_cert(certs[0])
        result = self._judge("smime", info, sender, chain)
        if not info["encrypt"] and result["status"] == "valid":
            result["status"] = "expired"
        return result, verified

    def _decrypt_smime(self, data):
        with self._workdir() as work:
            source, out = os.path.join(work, "in"), os.path.join(work, "out")
            Path(source).write_bytes(data)
            for cert in self.certificates(own=True):
                cert_file, key_file, passphrase = self._own_key(cert["id"])
                done = self._openssl(["-decrypt", "-binary", "-inform", "DER", "-in", source, "-recip", cert_file,
                                      "-inkey", key_file, "-passin", "env:PIESOK_KEYPASS", "-out", out], passphrase=passphrase)
                if not done.returncode:
                    plain = Path(out).read_bytes()
                    if len(plain) > MAX_PLAIN:
                        break
                    return plain
        raise MailError("decrypt")

    # ---------- drafts of confidential messages ----------
    def _draft_key(self):
        stored = self.keyring.get_password("draftkey")
        if stored is None:
            stored = base64.b64encode(os.urandom(32)).decode()
            self.keyring.set_password("draftkey", stored)
        return base64.b64decode(stored)

    def seal(self, text):
        nonce = os.urandom(12)
        return base64.b64encode(nonce + AESGCM(self._draft_key()).encrypt(nonce, text.encode(), None)).decode()

    def unseal(self, sealed):
        blob = base64.b64decode(sealed)
        return AESGCM(self._draft_key()).decrypt(blob[:12], blob[12:], None).decode()
