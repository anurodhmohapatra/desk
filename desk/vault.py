"""Sign-ins, kept in the computer's own password store (Keychain, Credential Manager, Secret Service)."""
import json

import keyring
import keyring.errors

from . import DeskError

SERVICE = "Desk"


def _do(action, *args):
    try:
        return action(SERVICE, *args)
    except keyring.errors.PasswordDeleteError:
        return None
    except keyring.errors.KeyringError as e:
        raise DeskError(f"This computer's password store did not open: {e}", "vault") from e


def load(name):
    text = _do(keyring.get_password, name)
    return json.loads(text) if text else None


def save(name, value):
    _do(keyring.set_password, name, json.dumps(value, separators=(",", ":")))


def forget(name):
    _do(keyring.delete_password, name)
