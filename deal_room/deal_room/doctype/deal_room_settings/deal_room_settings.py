import frappe
from frappe import _
from frappe.model.document import Document


class DealRoomSettings(Document):
	def validate(self):
		if self.public_base_url and not self.public_base_url.startswith(("https://", "http://")):
			frappe.throw(_("Public Address must start with https://"))
