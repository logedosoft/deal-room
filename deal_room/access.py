"""Link, cerez ve erisim denetimi. Token hicbir yere yazilmaz, yalnizca ozeti saklanir."""

import hashlib
import hmac
import secrets

import frappe
from frappe.utils import cint, get_datetime, now_datetime
from frappe.utils.password import get_encryption_key

LINK_FIELDS = ["name", "room", "token_digest", "expires_on", "revoked"]


def new_token():
	return secrets.token_urlsafe(32)


def token_digest(token):
	return hashlib.sha256(token.encode()).hexdigest()


def is_active(link):
	return bool(link) and not cint(link.revoked) and bool(link.expires_on) and get_datetime(link.expires_on) > now_datetime()


def room_is_open(room):
	return frappe.db.get_value("Deal Room", room, "status") == "Open"


def link_from_token(token):
	link = frappe.db.get_value("Deal Room Link", {"token_digest": token_digest(token)}, LINK_FIELDS, as_dict=True)
	return link if is_active(link) and room_is_open(link.room) else None


def cookie_name(public_id):
	return f"dr_{public_id}"


def _signature(link):
	message = f"deal-room:{link.name}:{link.token_digest}".encode()
	return hmac.new(get_encryption_key().encode(), message, hashlib.sha256).hexdigest()


def cookie_value(link):
	return f"{link.name}.{_signature(link)}"


def form_key(link):
	"""Formun, sayfayi acan linkten geldigini dogrular."""
	message = f"deal-room-form:{link.name}:{link.token_digest}".encode()
	return hmac.new(get_encryption_key().encode(), message, hashlib.sha256).hexdigest()


def link_from_cookie(room, value):
	"""Her istekte yeniden denetlenir: iptal edilen linkin acik oturumu da kapanir."""
	name, _, signature = (value or "").rpartition(".")
	if not name:
		return None
	link = frappe.db.get_value("Deal Room Link", {"name": name, "room": room}, LINK_FIELDS, as_dict=True)
	if not is_active(link) or not hmac.compare_digest(signature.encode(), _signature(link).encode()):
		return None
	return link if room_is_open(room) else None
