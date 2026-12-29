import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate, get_datetime, now_datetime, validate_email_address

from deal_room import access, snapshot, tracking

PUBLISHABLE = ("Open", "Replied", "Partially Ordered")


def has_app_permission():
	return bool(frappe.has_permission("Deal Room", "read"))


def _room_for(quotation):
	return frappe.db.get_value("Deal Room", {"quotation": quotation}) or frappe.db.get_value(
		"Deal Room", {"pending_quotation": quotation}
	)


def quotation_submitted(doc, method=None):
	"""Revize teklif onaylaninca odaya baglanir; satici yayinlayana kadar musteri gormez."""
	if doc.amended_from and (room := _room_for(doc.amended_from)):
		frappe.db.set_value("Deal Room", room, "pending_quotation", doc.name)
		frappe.msgprint(_("This revision is ready in Deal Room {0}. Publish it there to show it to the customer.").format(room))


def _get_quotation(name):
	doc = frappe.get_doc("Quotation", name)
	doc.check_permission("read")
	if doc.docstatus != 1:
		frappe.throw(_("Only a submitted Quotation can be published."))
	if doc.status not in PUBLISHABLE or (doc.valid_till and getdate(doc.valid_till) < getdate()):
		frappe.throw(_("This Quotation is expired, closed or already ordered."))
	return doc


def _publish(room, quotation):
	last = frappe.get_all(
		"Deal Room Version", filters={"room": room.name}, fields=["version_no", "payload"], order_by="version_no desc", limit=1
	)
	previous = frappe.parse_json(last[0].payload)["lines"] if last else []
	payload = snapshot.dump(snapshot.build(quotation, previous))
	version = frappe.get_doc(
		{
			"doctype": "Deal Room Version",
			"room": room.name,
			"version_no": (last[0].version_no if last else 0) + 1,
			"quotation": quotation.name,
			"payload": payload,
			"payload_hash": snapshot.digest(payload),
			"published_on": now_datetime(),
		}
	).insert(ignore_permissions=True)
	room.update({"quotation": quotation.name, "pending_quotation": None, "current_version": version.name})
	room.flags.from_api = True
	room.save()
	return version


@frappe.whitelist(methods=["POST"])
def create_room(quotation: str):
	if existing := _room_for(quotation):
		frappe.get_doc("Deal Room", existing).check_permission("read")
		return existing
	doc = _get_quotation(quotation)
	room = frappe.get_doc(
		{
			"doctype": "Deal Room",
			"title": doc.customer_name or doc.name,
			"customer_name": doc.customer_name,
			"company": doc.company,
			"quotation": doc.name,
			"language": "tr" if (doc.language or frappe.local.lang or "").startswith("tr") else "en",
			"responsible": frappe.session.user,
		}
	)
	room.flags.from_api = True
	room.insert()
	_publish(room, doc)
	return room.name


@frappe.whitelist(methods=["POST"])
def publish_pending(room: str):
	doc = frappe.get_doc("Deal Room", room, for_update=True)
	doc.check_permission("write")
	if not doc.pending_quotation:
		frappe.throw(_("There is no revision waiting to be published."))
	return _publish(doc, _get_quotation(doc.pending_quotation)).version_no


@frappe.whitelist(methods=["POST"])
def create_link(room: str, recipient_name: str, recipient_email: str | None = None, expires_on: str | None = None):
	doc = frappe.get_doc("Deal Room", room)
	doc.check_permission("write")
	if recipient_email:
		validate_email_address(recipient_email, throw=True)
	if not expires_on:
		days = cint(frappe.db.get_single_value("Deal Room Settings", "default_expiry_days")) or 30
		expires_on = str(add_days(getdate(), days))
	expiry = get_datetime(f"{getdate(expires_on)} 23:59:59")
	if expiry <= now_datetime():
		frappe.throw(_("Expiry date must be in the future."))
	token = access.new_token()
	link = frappe.get_doc(
		{
			"doctype": "Deal Room Link",
			"room": doc.name,
			"recipient_name": recipient_name,
			"recipient_email": recipient_email,
			"expires_on": expiry,
			"token_digest": access.token_digest(token),
		}
	).insert(ignore_permissions=True)
	# Token yalnizca bu yanitta gorunur; sonradan okunamaz.
	return {"name": link.name, "path": f"/r/{token}", "base_url": (frappe.db.get_single_value("Deal Room Settings", "public_base_url") or "").rstrip("/")}


@frappe.whitelist(methods=["POST"])
def revoke_link(link: str):
	doc = frappe.get_doc("Deal Room Link", link)
	frappe.get_doc("Deal Room", doc.room).check_permission("write")
	doc.db_set("revoked", 1)


@frappe.whitelist()
def room_info(room: str):
	frappe.get_doc("Deal Room", room).check_permission("read")
	links = frappe.get_all(
		"Deal Room Link",
		filters={"room": room},
		fields=["name", "recipient_name", "recipient_email", "expires_on", "revoked", "creation"],
		order_by="creation desc",
	)
	for link in links:
		link.active = access.is_active(link)
	versions = frappe.get_all(
		"Deal Room Version", filters={"room": room}, fields=["version_no", "quotation", "published_on"], order_by="version_no desc"
	)
	messages = frappe.get_all(
		"Deal Room Message",
		filters={"room": room},
		fields=["name", "kind", "sender", "line_name", "body", "status", "reply", "creation"],
		order_by="creation desc",
	)
	acceptances = frappe.get_all(
		"Deal Room Acceptance",
		filters={"room": room},
		fields=["quotation", "version", "full_name", "job_title", "email", "accepted_on"],
		order_by="accepted_on desc",
	)
	return {"links": links, "versions": versions, "messages": messages, "acceptances": acceptances, "visits": tracking.summary(room)}


@frappe.whitelist(methods=["POST"])
def reply_message(message: str, reply: str):
	doc = frappe.get_doc("Deal Room Message", message)
	frappe.get_doc("Deal Room", doc.room).check_permission("write")
	if not reply.strip():
		frappe.throw(_("Write a reply."))
	doc.update({"reply": reply.strip(), "status": "Answered", "replied_by": frappe.session.user, "replied_on": now_datetime()})
	doc.save(ignore_permissions=True)
