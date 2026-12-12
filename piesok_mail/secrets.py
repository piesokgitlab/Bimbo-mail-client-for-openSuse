"""Passwords live in the desktop keyring (KWallet on Plasma) through the Secret Service API."""
import gi

gi.require_version("Secret", "1")
from gi.repository import GLib, Secret  # noqa: E402

from .mail import MailError  # noqa: E402

_SCHEMA = Secret.Schema.new("com.piesok.Mail", Secret.SchemaFlags.NONE, {"account": Secret.SchemaAttributeType.STRING})


def _call(function, *args):
    try:
        return function(*args)
    except GLib.Error as e:
        raise MailError("keyring", e.message) from e


def set_password(account_id, password):
    _call(Secret.password_store_sync, _SCHEMA, {"account": account_id}, Secret.COLLECTION_DEFAULT,
          f"Piesok Mail ({account_id})", password, None)


def get_password(account_id):
    return _call(Secret.password_lookup_sync, _SCHEMA, {"account": account_id}, None)


def delete_password(account_id):
    _call(Secret.password_clear_sync, _SCHEMA, {"account": account_id}, None)
