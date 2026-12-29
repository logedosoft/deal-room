import frappe
from frappe import _
from frappe.model.document import Document

from deal_room.snapshot import readable_file

LOCKED = ("quotation", "pending_quotation", "current_version", "public_id", "company", "customer_name")


class DealRoom(Document):
	def before_insert(self):
		if not self.flags.from_api:
			frappe.throw(_("Create a Deal Room from a submitted Quotation."))
		self.public_id = frappe.generate_hash(length=16)

	def validate(self):
		before = self.get_doc_before_save()
		if before and not self.flags.from_api:
			for field in LOCKED:
				if (self.get(field) or None) != (before.get(field) or None):
					frappe.throw(_("{0} cannot be changed by hand.").format(self.meta.get_label(field)))
		old_files = {row.file for row in before.assets if row.file} if before else set()
		for row in self.assets:
			if bool(row.file) == bool(row.url):
				frappe.throw(_("Row {0}: add either a file or a link.").format(row.idx))
			if row.url and not row.url.startswith("https://"):
				frappe.throw(_("Row {0}: the link must start with https://").format(row.idx))
			if row.file and row.file not in old_files and not readable_file(row.file):
				frappe.throw(_("Row {0}: you do not have access to this file.").format(row.idx))
			if not row.public_key:
				row.public_key = frappe.generate_hash(length=12)

	def on_trash(self):
		if frappe.db.exists("Deal Room Acceptance", {"room": self.name}):
			frappe.throw(_("This room has an accepted Quotation and cannot be deleted. Close it instead."))
		frappe.db.delete("Deal Room Visit", {"room": self.name})
		frappe.db.delete("Deal Room Message", {"room": self.name})
		frappe.db.delete("Deal Room Link", {"room": self.name})
		frappe.db.delete("Deal Room Version", {"room": self.name})
