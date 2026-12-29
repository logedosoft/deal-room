"""bench --site SITE execute deal_room.selftest.run

Var olan bir teklifle butun akisi dener ve sonunda her seyi geri alir.
"""

import frappe
from frappe.utils import add_days, getdate, now_datetime
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from deal_room import access, api, tracking, web


TEST_IP = "selftest"


def get(path, cookies=None, user="Guest", query="", form=None):
	headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in (cookies or {}).items())} if cookies else {}
	old = getattr(frappe.local, "request", None)
	old_ip = getattr(frappe.local, "request_ip", None)
	old_form = frappe.local.form_dict
	old_lang = frappe.local.lang
	frappe.local.request = Request(
		EnvironBuilder(path=path, query_string=query, headers=headers, method="POST" if form else "GET", data=form).get_environ()
	)
	frappe.local.request_ip = TEST_IP
	frappe.set_user(user)  # form_dict'i sifirlar, bu yuzden once
	frappe.local.form_dict = frappe._dict(p.split("=") for p in query.split("&") if p)
	frappe.local.form_dict.update(form or {})
	try:
		return web.DealRoomRenderer(path).render()
	finally:
		frappe.set_user("Administrator")
		frappe.local.request, frappe.local.request_ip = old, old_ip
		frappe.local.form_dict, frappe.local.lang = old_form, old_lang


def run():
	global TEST_IP
	TEST_IP = f"selftest-{frappe.generate_hash(length=8)}"
	failed = []

	def check(name, ok):
		print(("OK    " if ok else "HATA  ") + name)
		if not ok:
			failed.append(name)

	real_mode = tracking.mode
	frappe.set_user("Administrator")
	try:
		tracking.mode = lambda: tracking.NOTICE
		source = frappe.get_all("Quotation", filters={"docstatus": ["in", [1, 2]]}, pluck="name", order_by="creation desc", limit=1)
		if not source:
			print("ATLANDI: kopyalanacak onayli teklif yok.")
			return
		source = frappe.get_doc("Quotation", source[0])

		def copy():
			doc = frappe.copy_doc(source)
			doc.update({"amended_from": None, "transaction_date": getdate(), "valid_till": add_days(getdate(), 30), "payment_schedule": []})
			doc.insert()
			doc.submit()
			return doc

		quotation = copy()
		room = frappe.get_doc("Deal Room", api.create_room(quotation.name))
		print("Teklif:", quotation.name, "| Oda:", room.name)
		link = api.create_link(room.name, "Test")
		other = api.create_link(room.name, "Test 2")
		page = f"deal-room/{room.public_id}"

		opened = get(link["path"])
		check("link tokensiz adrese yonlendiriyor", opened.status_code == 302 and opened.headers["Location"] == "/" + page)
		cookie = opened.headers["Set-Cookie"]
		check("cerez HttpOnly", "HttpOnly" in cookie)
		cookies = dict([cookie.split(";")[0].split("=", 1)])
		response = get(page, cookies)
		body = response.get_data(as_text=True)
		check("sayfa aciliyor", response.status_code == 200)
		check("sayfada teknik metin yok", "built-in method" not in body and "Undefined" not in body)
		check("guvenlik basliklari", all(h in response.headers for h in ("Content-Security-Policy", "Referrer-Policy", "X-Robots-Tag")))
		check("token sayfada yok", link["path"].split("/")[-1] not in body)
		from html import escape

		def shown(row, field):
			return escape(frappe.utils.strip_html(str(row.get_formatted(field, quotation)))).replace("&#x27;", "&#39;") in body

		check("satir tutarlari ERPNext ile ayni", all(shown(r, "rate") and shown(r, "amount") for r in quotation.items))
		check("toplamlar ERPNext ile ayni", shown(quotation, "total") and shown(quotation, "grand_total"))
		payload = frappe.db.get_value("Deal Room Version", {"room": room.name}, "payload")
		check("gizli alan yok", not any(f'"{f}"' in payload for f in ("valuation_rate", "gross_profit", "warehouse", "margin_rate_or_amount", "price_list_rate")))

		check("cerezsiz acilmiyor", get(page).status_code == 404)
		check("sahte token acilmiyor", get("/r/" + access.new_token()).status_code == 404)
		check("bozuk cerez acilmiyor", get(page, {k: v[:-1] + ("0" if v[-1] != "0" else "1") for k, v in cookies.items()}).status_code == 404)
		check("satici onizlemesi", get(page, user="Administrator").status_code == 200)
		twin = copy()
		second = frappe.get_doc("Deal Room", api.create_room(twin.name))
		forged = {access.cookie_name(second.public_id): next(iter(cookies.values()))}
		check("baska odaya gecilemiyor", get(f"deal-room/{second.public_id}", forged).status_code == 404)
		check("baska odanin cerezi ise yaramiyor", get(f"deal-room/{second.public_id}", cookies).status_code == 404)

		file = frappe.get_doc({"doctype": "File", "file_name": "deal-room-test.txt", "content": "gizli", "is_private": 1}).insert()
		room.reload()
		room.append("assets", {"title": "Test", "file": file.file_url})
		room.save()
		asset = f"{page}/file/{room.assets[-1].public_key}"
		served = get(asset, cookies)
		served.direct_passthrough = False
		check("ozel dosya linkle aciliyor", served.status_code == 200 and served.get_data() == b"gizli")
		check("ozel dosya linksiz acilmiyor", get(asset).status_code == 404)
		second_link = get(api.create_link(second.name, "Test")["path"]).headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
		stolen = {access.cookie_name(second.public_id): second_link, access.cookie_name(room.public_id): second_link}
		check("baska oda bu dosyayi acamiyor", get(asset, stolen).status_code == 404)
		check("dosya anahtari baska odada gecersiz", get(f"deal-room/{second.public_id}/file/{room.assets[-1].public_key}", stolen).status_code == 404)

		row = frappe.db.get_value("Deal Room Link", link["name"], access.LINK_FIELDS, as_dict=True)
		key = {"form_key": access.form_key(row)}

		def send(form, jar=cookies):
			return get(f"{page}/send", jar, form=form)

		def result(response):
			return response.headers.get("Location", "").partition("msg=")[2].partition("#")[0]

		question = {**key, "kind": "question", "body": "Test <script>alert(1)</script>"}
		check("soru: cerezsiz kabul edilmiyor", send(question, None).status_code == 404)
		check("soru: form anahtarsiz kabul edilmiyor", result(send({**question, "form_key": "x"})) == "invalid")
		check("soru: bos mesaj kabul edilmiyor", result(send({**question, "body": " "})) == "invalid")
		check("soru: iletildi", result(send(question)) == "sent")
		message = frappe.get_all("Deal Room Message", filters={"room": room.name}, pluck="name")
		check("soru: tek kayit", len(message) == 1)
		check("soru: zararli kod calismiyor", "<script>" not in get(page, cookies).get_data(as_text=True))
		api.reply_message(message[0], "Yanit metni 123")
		check("yanit musteriye gorunuyor", "Yanit metni 123" in get(page, cookies).get_data(as_text=True))
		other_row = get(other["path"]).headers["Set-Cookie"].split(";")[0].split("=", 1)
		check("yanit baska aliciya gorunmuyor", "Yanit metni 123" not in get(page, dict([other_row])).get_data(as_text=True))

		def hit(jar, **extra):
			form = {**key, "batch": frappe.generate_hash(length=20), "active": "12", "sections": '{"lines": 9, "summary": 500, "kotu": 5}', "documents": "[]"}
			return get(f"{page}/track", jar, form={**form, **extra})

		def visits(**filters):
			return frappe.get_all("Deal Room Visit", filters={"room": room.name, **filters}, fields=["*"], order_by="started_on asc, creation asc")

		check("ziyaret: sayfa acmak ziyaret sayilmiyor", not visits())
		check("ziyaret: bilgilendirme sayfada", web.TEXTS["tr"]["track_notice"] in get(page, cookies).get_data(as_text=True) or web.TEXTS["en"]["track_notice"] in get(page, cookies).get_data(as_text=True))
		check("ziyaret: cerezsiz kaydedilmiyor", hit(None).status_code == 204 and not visits())
		check("ziyaret: anahtarsiz kaydedilmiyor", hit(cookies, form_key="x").status_code == 204 and not visits())
		off = {**cookies, tracking.choice_cookie(room.public_id): "0"}
		check("ziyaret: kapatan musteri olculmuyor", hit(off).status_code == 204 and not visits() and "data-track" not in get(page, off).get_data(as_text=True))
		tracking.mode = lambda: tracking.ASK
		check("ziyaret: izin istenirken olculmuyor", hit(cookies).status_code == 204 and not visits() and "data-track" not in get(page, cookies).get_data(as_text=True))
		tracking.mode = lambda: tracking.OFF
		check("ziyaret: kapaliyken olculmuyor", hit(cookies).status_code == 204 and not visits())
		tracking.mode = lambda: tracking.NOTICE
		first = hit(cookies)
		seen = first.headers["Set-Cookie"].split(";")[0].split("=", 1)
		jar = {**cookies, seen[0]: seen[1]}
		saved_visit = visits()
		check("ziyaret: ilk ziyaret kaydedildi", len(saved_visit) == 1 and saved_visit[0].kind == "First Visit" and saved_visit[0].basis == "Notice")
		times = frappe.parse_json(saved_visit[0].sections)
		check("ziyaret: sureler sinirlaniyor", times == {"lines": 9, "summary": 60})
		same = frappe.generate_hash(length=20)
		hit(jar, batch=same, active="1", documents=f'["{room.assets[-1].public_key}", "yok"]')
		hit(jar, batch=same, active="1", documents=f'["{room.assets[-1].public_key}", "yok"]')
		again_visit = visits()
		check("ziyaret: ayni oturum tek ziyaret", len(again_visit) == 1)
		check("ziyaret: tekrar gelen gonderim sayilmiyor", again_visit[0].active_seconds == 13 and frappe.parse_json(again_visit[0].documents) == {"Test": 1})
		frappe.db.set_value("Deal Room Visit", again_visit[0].name, "last_seen", frappe.utils.add_to_date(now_datetime(), hours=-2))
		hit(jar)
		check("ziyaret: geri donus ayri ziyaret", sorted(v.kind for v in visits()) == ["First Visit", "Return"])
		hit(cookies)
		check("ziyaret: baska tarayici yeni cihaz", len(visits(kind="New Device")) == 1)
		check("ziyaret: satici olculmuyor", get(f"{page}/track", jar, user="Administrator", form={**key, "batch": frappe.generate_hash(length=20), "active": "5"}).status_code == 204 and len(visits()) == 3)
		check("ziyaret: ozet", api.room_info(room.name)["visits"]["count"] == 3)
		closed = send({**key, "kind": "tracking", "choice": "0"}, jar)
		check("ziyaret: kapatma tercihi kaydediliyor", any(c.startswith(tracking.choice_cookie(room.public_id) + "=0") for c in closed.headers.getlist("Set-Cookie")))
		frappe.db.set_value("Deal Room Visit", again_visit[0].name, "last_seen", add_days(now_datetime(), -tracking.retention_days() - 1))
		tracking.anonymize()
		old_visit = visits(anonymized=1)
		check("ziyaret: suresi dolan kisiden ayrildi", len(old_visit) == 1 and not old_visit[0].link and not old_visit[0].visitor and old_visit[0].active_seconds == 13)
		check("ziyaret: ozet anonim kayitla calisiyor", api.room_info(room.name)["visits"]["count"] == 3)

		approval = {**key, "kind": "accept", "version": "1", "full_name": "Test Kisi", "email": "test@example.com", "agree": "1"}
		check("onay: kutu isaretsizse olmuyor", result(send({**approval, "agree": ""})) == "invalid")
		check("onay: eski surum numarasiyla olmuyor", result(send({**approval, "version": "9"})) == "changed")
		frappe.db.set_value("Quotation", quotation.name, "valid_till", add_days(getdate(), -1))
		check("onay: suresi dolan teklifte olmuyor", result(send(approval)) == "changed")
		frappe.db.set_value("Quotation", quotation.name, "valid_till", quotation.valid_till)
		check("onay: kaydedildi", result(send(approval)) == "accepted")
		send(approval)
		check("onay: ikinci gonderim yeni kayit acmiyor", frappe.db.count("Deal Room Acceptance", {"room": room.name}) == 1)
		saved = frappe.get_last_doc("Deal Room Acceptance", {"room": room.name})
		check("onay: dogru teklife bagli", saved.quotation == quotation.name and quotation.name in saved.statement)
		try:
			frappe.delete_doc("Deal Room", room.name)
			check("onayli oda silinemiyor", False)
		except frappe.ValidationError:
			check("onayli oda silinemiyor", True)

		api.revoke_link(link["name"])
		check("iptal: link kapandi", get(link["path"]).status_code == 404)
		check("iptal: acik oturum kapandi", get(page, cookies).status_code == 404)
		check("iptal: diger link calisiyor", get(other["path"]).status_code == 302)
		frappe.db.set_value("Deal Room Link", other["name"], "expires_on", add_days(now_datetime(), -1))
		check("suresi dolan link kapandi", get(other["path"]).status_code == 404)

		version = frappe.get_doc("Deal Room Version", room.current_version)
		try:
			version.payload = "{}"
			version.save()
			check("yayinlanan surum degistirilemiyor", False)
		except frappe.ValidationError:
			check("yayinlanan surum degistirilemiyor", True)

		quotation.reload()
		quotation.cancel()
		third = api.create_link(room.name, "Test 3")
		again = get(third["path"])
		cookies = dict([again.headers["Set-Cookie"].split(";")[0].split("=", 1)])
		check("iptal edilen teklif isaretleniyor", 'class="note bad"' in get(page, cookies).get_data(as_text=True))
		amended = frappe.copy_doc(quotation)
		amended.amended_from = quotation.name
		amended.insert()
		amended.submit()
		check("revizyon odaya baglandi", frappe.db.get_value("Deal Room", room.name, "pending_quotation") == amended.name)
		check("yayinlanmadan gorunmuyor", amended.name not in get(page, cookies).get_data(as_text=True))
		api.publish_pending(room.name)
		check("ayni link yeni surumu gosteriyor", f"{amended.name}</h1>" in get(page, cookies).get_data(as_text=True))
		new_row = frappe.db.get_value("Deal Room Link", third["name"], access.LINK_FIELDS, as_dict=True)
		late = {**approval, "form_key": access.form_key(new_row)}
		check("onay: revizyondan sonra eski surum onaylanamiyor", result(send(late, cookies)) == "changed")
		check("onay: yeni surum ayrica onaylaniyor", result(send({**late, "version": "2"}, cookies)) == "accepted")
		check("eski surum gecersiz isaretli", 'class="note bad"' in get(page, cookies, query="v=1").get_data(as_text=True))
		versions = [frappe.parse_json(p)["lines"] for p in frappe.get_all("Deal Room Version", filters={"room": room.name}, pluck="payload", order_by="version_no")]
		check("satir anahtarlari korundu", [r["key"] for r in versions[0]] == [r["key"] for r in versions[1]])
	finally:
		tracking.mode = real_mode
		frappe.db.rollback()
	print("\nSONUC:", "HEPSI GECTI" if not failed else f"{len(failed)} HATA: {failed}")
