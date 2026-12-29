"""Musteri sayfasi. Bes adres vardir:

/r/<token>                         token dogrulanir, cerez verilir, tokensiz adrese gecilir
/deal-room/<id>                    teklif sayfasi (?v=1 ile onceki surum)
/deal-room/<id>/file|image/<key>   yetkisi denetlenen dosya
/deal-room/<id>/send               soru, revizyon istegi, onay, olcum tercihi (yalnizca POST)
/deal-room/<id>/track              ziyaret olcumu (yalnizca POST)
"""

import hmac
import mimetypes
import os
import re
import secrets
from urllib.parse import quote

import frappe
import jinja2
import werkzeug.utils
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, formatdate, getdate
from frappe.utils.response import send_private_file
from markupsafe import Markup
from werkzeug.wrappers import Response

from deal_room import access, buyer, tracking
from deal_room.texts import TEXTS

OPEN = re.compile(r"^r/([^/]+)$")
ROOM = re.compile(r"^deal-room/([a-z0-9]{16})(?:/(file|image)/([a-z0-9]{12}))?$")
TRACK = re.compile(r"^deal-room/([a-z0-9]{16})/track$")
SEND = re.compile(r"^deal-room/([a-z0-9]{16})/send$")
INLINE = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".webm"}
COOKIE_AGE = 30 * 24 * 60 * 60
CSP = (
	"default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
	"form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)


class DealRoomRenderer:
	def __init__(self, path=None, http_status_code=None):
		self.path = (path or "").strip("/ ")

	def can_render(self):
		return bool(OPEN.match(self.path) or ROOM.match(self.path) or SEND.match(self.path) or TRACK.match(self.path))

	def render(self):
		if match := OPEN.match(self.path):
			response = open_link(match[1])
		elif match := SEND.match(self.path):
			response = receive(match[1])
		elif match := TRACK.match(self.path):
			response = track(match[1])
		else:
			public_id, kind, key = ROOM.match(self.path).groups()
			response = show(public_id, kind, key)
		response.headers["Cache-Control"] = "private, no-store"
		response.headers["Referrer-Policy"] = "no-referrer"
		response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
		response.headers["X-Content-Type-Options"] = "nosniff"
		return response


@rate_limit(limit=120, seconds=60)
def open_link(token):
	link = access.link_from_token(token)
	if not link:
		return denied()
	public_id = frappe.db.get_value("Deal Room", link.room, "public_id")
	response = Response(status=302, headers={"Location": f"/deal-room/{public_id}"})
	response.set_cookie(
		access.cookie_name(public_id),
		access.cookie_value(link),
		max_age=COOKIE_AGE,
		httponly=True,
		secure=frappe.local.request.scheme == "https",
		samesite="Lax",
	)
	return response


@rate_limit(limit=600, seconds=60)
def show(public_id, kind=None, key=None):
	room = get_room(public_id)
	if not room:
		return denied()
	link = access.link_from_cookie(room.name, frappe.local.request.cookies.get(access.cookie_name(public_id)))
	preview = (
		not link and frappe.session.user != "Guest" and frappe.has_permission("Deal Room", "read", doc=room.name)
	)
	if not link and not preview:
		return denied()

	version = get_version(room, cint(frappe.form_dict.get("v")))
	if not version:
		return denied()
	data = frappe.parse_json(version.payload)

	if kind == "file":
		url = frappe.db.get_value("Deal Room Asset", {"parent": room.name, "parenttype": "Deal Room", "public_key": key}, "file")
		return send_file(url)
	if kind == "image":
		return send_file(next((line["image"] for line in data["lines"] if line["key"] == key), None))

	return page(room, version, data, link)


@rate_limit(limit=60, seconds=60 * 60)
def receive(public_id):
	room = get_room(public_id)
	link = room and access.link_from_cookie(room.name, frappe.local.request.cookies.get(access.cookie_name(public_id)))
	if not link:
		return denied()
	code = "invalid"
	form = frappe.form_dict
	if valid_form(link):
		if form.get("kind") == "tracking":
			return set_tracking(public_id, form.get("choice") == "1")
		lang = "tr" if room.language == "tr" else "en"
		if form.get("kind") == "accept":
			code = buyer.accept(room, link, form, lang)
		else:
			version = get_version(room)
			code = buyer.add_message(room, version, link, frappe.parse_json(version.payload), form)
	return Response(status=303, headers={"Location": f"/deal-room/{public_id}?msg={code}#msg"})


def valid_form(link):
	return frappe.local.request.method == "POST" and hmac.compare_digest(
		str(frappe.form_dict.get("form_key") or "").encode(), access.form_key(link).encode()
	)


def set_cookie(response, name, value, days):
	response.set_cookie(
		name, value, max_age=days * 24 * 60 * 60, httponly=True, secure=frappe.local.request.scheme == "https", samesite="Lax"
	)


def set_tracking(public_id, allow):
	response = Response(status=303, headers={"Location": f"/deal-room/{public_id}"})
	set_cookie(response, tracking.choice_cookie(public_id), "1" if allow else "0", 180)
	if not allow:
		response.delete_cookie(tracking.visitor_cookie(public_id))
	return response


@rate_limit(limit=3000, seconds=60 * 60)
def track(public_id):
	response = Response(status=204)
	room = get_room(public_id)
	cookies = frappe.local.request.cookies
	link = room and access.link_from_cookie(room.name, cookies.get(access.cookie_name(public_id)))
	if not link or not valid_form(link) or not tracking.allowed(public_id):
		return response
	visitor = tracking.record(room, link, get_version(room), frappe.form_dict, cookies.get(tracking.visitor_cookie(public_id)))
	set_cookie(response, tracking.visitor_cookie(public_id), visitor, min(tracking.retention_days(), 180))
	return response


def get_room(public_id):
	return frappe.db.get_value(
		"Deal Room", {"public_id": public_id}, ["name", "title", "language", "message", "current_version", "public_id"], as_dict=True
	)


def get_version(room, number=0):
	filters = {"room": room.name, "version_no": number} if number else {"name": room.current_version, "room": room.name}
	return frappe.db.get_value(
		"Deal Room Version", filters, ["name", "version_no", "quotation", "payload", "published_on"], as_dict=True
	)


def offer_state(room, version):
	"""Teklifin canli durumu ERPNext'ten okunur; kopyaya guvenilmez."""
	if version.name != room.current_version:
		return "superseded"
	q = frappe.db.get_value("Quotation", version.quotation, ["docstatus", "status", "valid_till"], as_dict=True)
	if not q or q.docstatus != 1:
		return "updating"
	if q.status == "Lost":
		return "closed"
	if q.status == "Ordered":
		return "ordered"
	if q.status == "Expired" or (q.valid_till and getdate(q.valid_till) < getdate()):
		return "expired"
	return "current"


def page(room, version, data, link):
	lang = "tr" if room.language == "tr" else "en"
	frappe.local.lang = lang
	settings = frappe.get_cached_doc("Deal Room Settings")
	color = settings.brand_color or ""
	assets = frappe.get_all(
		"Deal Room Asset",
		filters={"parent": room.name, "parenttype": "Deal Room"},
		fields=["title", "file", "url", "public_key"],
		order_by="idx asc",
	)
	code = frappe.form_dict.get("msg")
	accepted = frappe.db.get_value("Deal Room Acceptance", {"version": version.name}, ["full_name", "accepted_on"], as_dict=True)
	if code == "accepted" and not accepted:
		code = None
	# Frappe yalnizca oturumda anahtar varsa denetler; varsa forma eklenir, yoksa uretilmez.
	csrf = (frappe.session.data or {}).get("csrf_token") or ""
	measuring = bool(link) and tracking.allowed(room.public_id)
	nonce = secrets.token_urlsafe(16) if measuring else None
	brand = settings.brand_name or data["company"]
	privacy = settings.get(f"privacy_notice_{lang}") or TEXTS[lang]["privacy_default"].format(brand=brand, days=tracking.retention_days())
	html = env().get_template("room.html").render(
		tracking_mode=tracking.mode() if link and frappe.session.user == "Guest" else "Off",
		tracking_choice=frappe.local.request.cookies.get(tracking.choice_cookie(room.public_id)),
		measuring=measuring,
		nonce=nonce,
		privacy=privacy,
		notice=TEXTS[lang].get(f"msg_{code}") if code else None,
		notice_ok=code in ("sent", "accepted"),
		form_key=access.form_key(link) if link else "",
		csrf=csrf,
		accepted=accepted,
		messages=frappe.get_all(
			"Deal Room Message",
			filters={"link": link.name},
			fields=["kind", "line_name", "body", "reply", "creation"],
			order_by="creation asc",
		)
		if link
		else [],
		t=TEXTS[lang],
		lang=lang,
		room=room,
		q=data,
		version=version,
		versions=frappe.get_all(
			"Deal Room Version", filters={"room": room.name}, fields=["name", "version_no", "published_on"], order_by="version_no desc"
		),
		state=offer_state(room, version),
		assets=assets,
		preview=not link,
		brand=brand,
		contact=settings.contact_line,
		logo=settings.logo if (settings.logo or "").startswith("/files/") else "",
		color=color if re.fullmatch(r"#[0-9a-fA-F]{3,8}", color) else "#1f4e79",
	)
	return html_response(html, nonce=nonce)


def denied():
	"""Gecersiz, suresi dolmus ve iptal edilmis linkler ayni yaniti alir."""
	lang = "tr" if (frappe.local.lang or "").startswith("tr") else "en"
	return html_response(env().get_template("denied.html").render(t=TEXTS[lang], lang=lang), 404)


def html_response(html, status=200, nonce=None):
	policy = f"{CSP}; script-src 'nonce-{nonce}'; connect-src 'self'" if nonce else CSP
	return Response(html, status=status, content_type="text/html; charset=utf-8", headers={"Content-Security-Policy": policy})


def send_file(url):
	if not url or ".." in url:
		return denied()
	name = os.path.basename(url)
	if url.startswith("/private/files/"):
		response = send_private_file(url.split("/private", 1)[1], name)
	elif url.startswith("/files/"):
		path = frappe.get_site_path("public", url.lstrip("/"))
		if not os.path.isfile(path):
			return denied()
		response = werkzeug.utils.send_file(os.path.abspath(path), environ=frappe.local.request.environ, conditional=True)
	else:
		return denied()
	extension = os.path.splitext(name)[1].lower()
	response.headers["Content-Type"] = mimetypes.guess_type(name)[0] or "application/octet-stream"
	how = "inline" if extension in INLINE else "attachment"
	response.headers["Content-Disposition"] = f"{how}; filename*=UTF-8''{quote(name)}"
	return response


def env():
	# Frappe'nin ortaminda otomatik kacis kapali oldugu icin ayri ortam kullanilir.
	environment = jinja2.Environment(
		autoescape=True, loader=jinja2.FileSystemLoader(frappe.get_app_path("deal_room", "templates"))
	)
	environment.filters["date"] = lambda value: formatdate(value, "d MMMM yyyy") if value else ""
	environment.filters["clean_html"] = lambda value: Markup(value or "")  # kopyada temizlenmis HTML
	return environment
