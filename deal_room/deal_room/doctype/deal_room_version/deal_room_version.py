import frappe
from frappe import _
from frappe.model.document import Document


class DealRoomVersion(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("A published version cannot be changed."))
