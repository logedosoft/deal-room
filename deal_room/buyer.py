"""Musterinin gonderdigi islemler: soru, revizyon istegi, onay.

Fonksiyonlar sayfada gosterilecek sonuc kodunu dondurur (texts.py icinde msg_<kod>).
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import add_to_date, cstr, escape_html, now_datetime, validate_email_address

from deal_room.texts import TEXTS

KINDS = {"question": "Question", "revision": "Revision Request"}
MAX_BODY = 2000
MAX_PER_DAY = 40


def _clean(value, limit):
	return cstr(value).strip()[:limit]


def _notify(room, subject):
	responsible = frappe.db.get_value("Deal Room", room, "responsible")
	email = responsible and frappe.db.get_value("User", responsible, "email")
	if email:
		enqueue_create_notification(
			[email],
			{"type": "Alert", "document_type": "Deal Room", "document_name": room, "subject": subject, "from_user": "Guest"},
		)


def add_message(room, version, link, data, form):
	kind = KINDS.get(form.get("kind"))
	body = cstr(form.get("body")).strip()
	if not kind or not body or len(body) > MAX_BODY:
		return "invalid"
	since = add_to_date(now_datetime(), days=-1)
	if frappe.db.count("Deal Room Message", {"link": link.name, "creation": [">", since]}) >= MAX_PER_DAY:
		return "limit"
	line = next((row["name"] for row in data["lines"] if row["key"] == form.get("line")), "")
	sender = frappe.db.get_value("Deal Room Link", link.name, "recipient_name")
	frappe.get_doc(
		{
			"doctype": "Deal Room Message",
			"room": room.name,
			"version": version.name,
			"link": link.name,
			"kind": kind,
			"sender": sender,
			"line_name": line[:140],
			"body": body,
		}
	).insert(ignore_permissions=True)
	what = _("asked a question") if kind == "Question" else _("requested a revision")
	_notify(room.name, f"<b>{escape_html(room.title)}</b>: {escape_html(sender)} {what}")
	return "sent"


def statement(lang, data, full_name):
	text = TEXTS[lang]["accept_statement"].format(
		name=full_name, customer=data["customer_name"], quotation=data["name"], total=(data["rounded_total"] or data["grand_total"])["text"]
	)
	if any(line["alternative"] for line in data["lines"]):
		text += " " + TEXTS[lang]["accept_alternatives"]
	return text


def accept(room, link, form, lang):
	from deal_room import web

	full_name, job_title = _clean(form.get("full_name"), 140), _clean(form.get("job_title"), 140)
	email = _clean(form.get("email"), 140)
	if not full_name or not form.get("agree") or not email or not validate_email_address(email):
		return "invalid"

	# Oda ve teklif kilitlenir: bu sirada revizyon yayinlanamaz, teklif iptal edilemez.
	current = frappe.db.get_value("Deal Room", room.name, ["name", "current_version", "status"], as_dict=True, for_update=True)
	version = frappe.db.get_value(
		"Deal Room Version", current.current_version, ["name", "version_no", "quotation", "payload", "payload_hash"], as_dict=True
	)
	if current.status != "Open" or cstr(form.get("version")) != cstr(version.version_no):
		return "changed"
	frappe.db.get_value("Quotation", version.quotation, "name", for_update=True)
	if web.offer_state(current, version) != "current":
		return "changed"
	if frappe.db.exists("Deal Room Acceptance", {"version": version.name}):
		return "accepted"

	data = frappe.parse_json(version.payload)
	frappe.get_doc(
		{
			"doctype": "Deal Room Acceptance",
			"room": room.name,
			"version": version.name,
			"link": link.name,
			"quotation": version.quotation,
			"full_name": full_name,
			"job_title": job_title,
			"email": email,
			"accepted_on": now_datetime(),
			"statement": statement(lang, data, full_name),
			"payload_hash": version.payload_hash,
		}
	).insert(ignore_permissions=True)
	_notify(room.name, f"<b>{escape_html(room.title)}</b>: {escape_html(full_name)} " + _("accepted {0}").format(version.quotation))
	return "accepted"
