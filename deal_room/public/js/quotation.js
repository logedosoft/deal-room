frappe.ui.form.on("Quotation", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || !frappe.model.can_read("Deal Room")) return;
		frm.add_custom_button(__("Deal Room"), async () => {
			const r = await frappe.call({
				method: "deal_room.api.create_room",
				args: { quotation: frm.doc.name },
				freeze: true,
			});
			if (r.message) frappe.set_route("Form", "Deal Room", r.message);
		});
	},
});
