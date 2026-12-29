"""Ziyaret olcumu.

IP adresi ve tarayici parmak izi saklanmaz. Ziyaretci, yalnizca o odaya ozel rastgele bir
cerezle taninir. Sure, sekme gorunur ve kullanici etkinken sayilir; tahmini ilgidir.
"""

import hashlib
import json
import re
import secrets

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, cstr, escape_html, flt, get_datetime, now_datetime

SECTIONS = ("overview", "lines", "summary", "payment", "documents", "terms", "ask", "accept", "history")
NOTICE, ASK, OFF = "Notice Only", "Ask First", "Off"
GAP_MINUTES = 30
MAX_BATCH_SECONDS = 60


def _settings():
	return frappe.get_cached_doc("Deal Room Settings")


def mode():
	value = _settings().tracking_mode
	return value if value in (NOTICE, ASK, OFF) else NOTICE


def retention_days():
	return cint(_settings().retention_days) or 180


def choice_cookie(public_id):
	return f"drc_{public_id}"


def visitor_cookie(public_id):
	return f"drv_{public_id}"


def allowed(public_id):
	"""Olcum su anda yapilabilir mi? ERPNext'e girmis kullanici (satici) hic olculmez."""
	if frappe.session.user != "Guest":
		return False
	choice = frappe.local.request.cookies.get(choice_cookie(public_id))
	current = mode()
	return (current == NOTICE and choice != "0") or (current == ASK and choice == "1")


def _seconds(value, limit):
	try:
		return min(max(flt(value), 0), limit)
	except (TypeError, ValueError, OverflowError):
		return 0


def _new_batch(batch):
	"""Ayni gonderim iki kez gelirse ikincisi sayilmaz."""
	if not re.fullmatch(r"[a-z0-9]{16,40}", batch):
		return False
	key = frappe.cache.make_key(f"deal_room_batch:{batch}")
	return bool(frappe.cache.set(key, 1, ex=3600, nx=True))


def record(room, link, version, form, visitor):
	"""Bir gonderimi ziyarete ekler. Dondurdugu deger cereze yazilacak ziyaretci anahtaridir."""
	if not re.fullmatch(r"[a-f0-9]{32}", visitor or ""):
		visitor = secrets.token_hex(16)
	if not _new_batch(cstr(form.get("batch"))):
		return visitor
	try:
		sections = json.loads(cstr(form.get("sections"))[:2000] or "{}")
		documents = json.loads(cstr(form.get("documents"))[:2000] or "[]")
	except ValueError:
		return visitor
	if not isinstance(sections, dict) or not isinstance(documents, list):
		return visitor

	now = now_datetime()
	digest = hashlib.sha256(f"{room.name}:{visitor}".encode()).hexdigest()
	last = frappe.get_all(
		"Deal Room Visit", filters={"room": room.name, "link": link.name, "visitor": digest}, pluck="name", order_by="last_seen desc", limit=1
	)
	visit = frappe.get_doc("Deal Room Visit", last[0], for_update=True) if last else None
	started = not visit or get_datetime(visit.last_seen) < add_to_date(now, minutes=-GAP_MINUTES)
	limit = MAX_BATCH_SECONDS
	if started:
		returning = bool(visit)
		others = frappe.db.exists("Deal Room Visit", {"link": link.name, "visitor": ["!=", digest]})
		visit = frappe.get_doc(
			{
				"doctype": "Deal Room Visit",
				"room": room.name,
				"link": link.name,
				"version": version.name,
				"visitor": digest,
				"kind": "Return" if returning else "New Device" if others else "First Visit",
				"device": "Phone or Tablet" if form.get("touch") == "1" else "Computer",
				"basis": "Consent" if mode() == ASK else "Notice",
				"started_on": now,
			}
		)
	else:
		limit = min(limit, (now - get_datetime(visit.last_seen)).total_seconds() + 5)

	totals = frappe.parse_json(visit.sections or "{}")
	for name in SECTIONS:
		if seconds := _seconds(sections.get(name), limit):
			totals[name] = round(totals.get(name, 0) + seconds, 1)
	opened = frappe.parse_json(visit.documents or "{}")
	if documents:
		titles = dict(
			frappe.get_all(
				"Deal Room Asset", filters={"parent": room.name, "parenttype": "Deal Room"}, fields=["public_key", "title"], as_list=True
			)
		)
		for key in documents[:20]:
			if isinstance(key, str) and key in titles:
				opened[titles[key]] = min(opened.get(titles[key], 0) + 1, 999)
	visit.update(
		{
			"last_seen": now,
			"version": version.name,
			"active_seconds": round(flt(visit.active_seconds) + _seconds(form.get("active"), limit), 1),
			"sections": json.dumps(totals),
			"documents": json.dumps(opened, ensure_ascii=False),
		}
	)
	visit.save(ignore_permissions=True)
	if started:
		_notify_visit(room, link, visit.kind)
	return visitor


def _notify_visit(room, link, kind):
	from deal_room.buyer import _notify

	wanted = _settings().visit_alerts or "All Visits"
	if wanted == "Off" or (wanted == "First Visit and New Devices" and kind == "Return"):
		return
	recipient = frappe.db.get_value("Deal Room Link", link.name, "recipient_name")
	text = {
		"First Visit": _("opened the quotation for the first time"),
		"New Device": _("link was opened on a new device, it may be another person"),
		"Return": _("came back to the quotation"),
	}[kind]
	_notify(room.name, f"<b>{escape_html(room.title)}</b>: {escape_html(recipient)} {text}")


def summary(room):
	visits = frappe.get_all(
		"Deal Room Visit",
		filters={"room": room},
		fields=["name", "link", "visitor", "kind", "device", "started_on", "last_seen", "active_seconds", "sections", "documents", "anonymized"],
		order_by="started_on asc",
	)
	names = dict(frappe.get_all("Deal Room Link", filters={"room": room}, fields=["name", "recipient_name"], as_list=True))
	numbers, totals, rows = {}, {}, []
	for visit in visits:
		sections = frappe.parse_json(visit.sections or "{}")
		for name, seconds in sections.items():
			totals[name] = totals.get(name, 0) + seconds
		if visit.visitor:
			seen = numbers.setdefault(visit.link, [])
			if visit.visitor not in seen:
				seen.append(visit.visitor)
		rows.append(
			{
				"recipient": names.get(visit.link, ""),
				"device_no": numbers[visit.link].index(visit.visitor) + 1 if visit.visitor else None,
				"kind": visit.kind,
				"device": visit.device,
				"started_on": visit.started_on,
				"active_seconds": visit.active_seconds,
				"documents": frappe.parse_json(visit.documents or "{}"),
			}
		)
	return {
		"count": len(rows),
		"rows": rows[::-1][:30],
		"sections": sorted(({"name": k, "seconds": v} for k, v in totals.items()), key=lambda s: -s["seconds"]),
	}


def anonymize():
	"""Gunluk gorev: saklama suresi dolan ziyaretleri kisiden ayirir, yalnizca toplamlar kalir."""
	visit = frappe.qb.DocType("Deal Room Visit")
	(
		frappe.qb.update(visit)
		.set(visit.link, None)
		.set(visit.visitor, None)
		.set(visit.anonymized, 1)
		.where((visit.last_seen < add_days(now_datetime(), -retention_days())) & (visit.anonymized == 0))
	).run()
