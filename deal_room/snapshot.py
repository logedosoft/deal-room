"""Teklifin musteriye gosterilecek, degismez kopyasi.

Buradaki alanlar izin listesidir. Listede olmayan hicbir alan (maliyet, kar, depo,
ozel alanlar) kopyaya girmez. Tutarlar ERPNext'ten oldugu gibi alinir, hesap yapilmaz.
"""

import hashlib
import json

HEAD = ("name", "customer_name", "company", "contact_display", "currency")
FORBIDDEN_TAGS = ["form", "input", "button", "textarea", "select", "option", "meta", "link", "style", "base", "body", "head", "html"]


def line_keys(previous, codes, new_key):
	"""Satir anahtarlarini surumler arasinda korur.

	previous: onceki surumun [{"key", "code"}] listesi, codes: yeni surumun urun kodlari.
	Once ayni sira + ayni urun, sonra yalnizca tek adayi olan urun eslesir.
	"""
	result = [None] * len(codes)
	left = dict(enumerate(previous))
	for i, code in enumerate(codes):
		if code and i in left and left[i]["code"] == code:
			result[i] = left.pop(i)["key"]
	for i, code in enumerate(codes):
		if result[i] or not code:
			continue
		old = [j for j, row in left.items() if row["code"] == code]
		new = [j for j, c in enumerate(codes) if c == code and not result[j]]
		if len(old) == 1 and len(new) == 1:
			result[i] = left.pop(old[0])["key"]
	return [key or new_key() for key in result]


def build(doc, previous_lines=None):
	import frappe
	from frappe.utils import cstr, flt, strip_html
	from frappe.utils.html_utils import sanitize_html

	def html(value):
		return sanitize_html(cstr(value), always_sanitize=True, disallowed_tags=FORBIDDEN_TAGS)

	def money(row, field):
		return {"value": flt(row.get(field)), "text": strip_html(cstr(row.get_formatted(field, doc)))}

	keys = line_keys(
		previous_lines or [],
		[row.item_code for row in doc.items],
		lambda: frappe.generate_hash(length=12),
	)

	lines = []
	for key, row in zip(keys, doc.items, strict=True):
		# Fiyata kar marji eklenmisse iskonto orani marji ele verebilir; o durumda gosterilmez.
		show_discount = flt(row.discount_percentage) > 0 and not flt(row.margin_rate_or_amount)
		lines.append(
			{
				"key": key,
				"code": row.item_code,
				"name": cstr(row.item_name),
				"description": html(row.description) if strip_html(cstr(row.description)).strip() != cstr(row.item_name).strip() else "",
				"image": readable_file(row.image),
				"qty": money(row, "qty"),
				"uom": cstr(row.uom),
				"rate": money(row, "rate"),
				"discount": money(row, "discount_percentage") if show_discount else None,
				"amount": money(row, "amount"),
				"alternative": bool(row.is_alternative),
				"free": bool(row.is_free_item),
			}
		)

	data = {field: cstr(doc.get(field)) for field in HEAD}
	data.update(
		{
			"transaction_date": cstr(doc.transaction_date),
			"valid_till": cstr(doc.valid_till),
			"lines": lines,
			"total": money(doc, "total"),
			"discount_amount": money(doc, "discount_amount") if flt(doc.discount_amount) else None,
			"net_total": money(doc, "net_total"),
			"taxes": [
				{
					"description": strip_html(cstr(tax.description)),
					"amount": money(tax, "tax_amount_after_discount_amount"),
					"included": bool(tax.included_in_print_rate),
				}
				for tax in doc.taxes
				if flt(tax.tax_amount_after_discount_amount)
			],
			"grand_total": money(doc, "grand_total"),
			"rounded_total": money(doc, "rounded_total")
			if flt(doc.rounded_total) and flt(doc.rounded_total) != flt(doc.grand_total)
			else None,
			"payment_schedule": [
				{
					"description": strip_html(cstr(p.description or p.payment_term)),
					"due_date": cstr(p.due_date),
					"portion": money(p, "invoice_portion"),
					"amount": money(p, "payment_amount"),
				}
				for p in doc.payment_schedule
			],
			"terms": html(doc.terms),
		}
	)
	return data


def dump(data):
	return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1)


def digest(text):
	return hashlib.sha256(text.encode()).hexdigest()


def readable_file(url):
	"""Adresi, yalnizca islemi yapan kullanicinin okuyabildigi yerel bir dosyaysa dondurur."""
	import frappe

	url = (url or "").split("?")[0]
	if not url.startswith(("/files/", "/private/files/")) or ".." in url:
		return ""
	for name in frappe.get_all("File", filters={"file_url": url}, pluck="name", limit=50):
		if frappe.has_permission("File", "read", doc=name):
			return url
	return ""
