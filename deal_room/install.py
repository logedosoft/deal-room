import frappe
from frappe.core.doctype.scheduled_job_type.scheduled_job_type import sync_jobs
from frappe.model.sync import sync_for


def sync():
	"""Bu uygulamanin tablolarini gunceller ve zamanlanmis gorevleri kaydeder."""
	sync_for("deal_room")
	frappe.db.commit()
	frappe.clear_cache()
	sync_jobs()  # gunluk anonimlestirme gorevi
	frappe.db.commit()
