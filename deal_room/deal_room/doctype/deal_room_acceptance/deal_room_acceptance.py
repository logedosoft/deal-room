import frappe
from frappe import _
from frappe.model.document import Document


class DealRoomAcceptance(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("An acceptance record cannot be changed."))

	def on_trash(self):
		frappe.throw(_("An acceptance record cannot be deleted."))
