frappe.ui.form.on("Deal Room", {
	refresh(frm) {
		if (frm.is_new()) {
			frm.disable_save();
			frm.set_intro(__("Create a Deal Room from a submitted Quotation."));
			return;
		}
		frm.add_custom_button(__("Preview"), () =>
			window.open(`/deal-room/${frm.doc.public_id}`, "_blank", "noopener")
		);
		if (frm.perm[0]?.write) {
			frm.add_custom_button(__("Create Link"), () => create_link(frm)).addClass("btn-primary");
			if (frm.doc.pending_quotation) {
				frm.set_intro(
					__("Revision {0} is ready. The customer still sees the previous version.", [frm.doc.pending_quotation]),
					"orange"
				);
				frm.add_custom_button(__("Publish Revision"), async () => {
					await frappe.call({ method: "deal_room.api.publish_pending", args: { room: frm.doc.name }, freeze: true });
					frm.reload_doc();
				});
			}
		}
		show_info(frm);
	},
});

async function show_info(frm) {
	const name = frm.doc.name;
	const { message } = await frappe.call("deal_room.api.room_info", { room: name });
	if (frm.doc.name !== name) return;
	const esc = frappe.utils.escape_html;
	const day = (value) => frappe.datetime.str_to_user(String(value).split(" ")[0]);
	const links = message.links
		.map((l) => {
			const state = l.revoked ? __("Revoked") : l.active ? __("Active") : __("Expired");
			const button = l.active
				? `<button class="btn btn-xs btn-default" data-link="${esc(l.name)}">${__("Revoke")}</button>`
				: "";
			return `<tr><td>${esc(l.recipient_name)}</td><td>${esc(l.recipient_email || "")}</td>
				<td>${day(l.expires_on)}</td><td>${state}</td><td class="text-right">${button}</td></tr>`;
		})
		.join("");
	const versions = message.versions
		.map((v) => `<tr><td>${v.version_no}</td><td>${esc(v.quotation)}</td><td>${day(v.published_on)}</td></tr>`)
		.join("");
	const $w = frm.get_field("info_html").$wrapper;
	const accepted = message.acceptances
		.map((a) => `<div class="alert alert-success">${esc(a.full_name)}${a.job_title ? ", " + esc(a.job_title) : ""} (${esc(a.email)}):
			${__("accepted {0}", [esc(a.quotation)])}, ${frappe.datetime.str_to_user(a.accepted_on)}</div>`)
		.join("");
	const threads = message.messages
		.map((m) => `<tr><td>${esc(m.sender)}<br><span class="text-muted">${__(m.kind)}, ${day(m.creation)}</span></td>
			<td>${m.line_name ? `<b>${esc(m.line_name)}</b><br>` : ""}<span style="white-space:pre-line">${esc(m.body)}</span></td>
			<td style="white-space:pre-line">${m.reply ? esc(m.reply) : `<button class="btn btn-xs btn-primary" data-message="${esc(m.name)}">${__("Reply")}</button>`}</td></tr>`)
		.join("");
	const visits = visits_html(message.visits, esc);
	$w.html(`${accepted}${visits}
		${threads ? `<table class="table table-bordered"><thead><tr><th>${__("Recipient")}</th><th>${__("Message")}</th><th>${__("Reply")}</th></tr></thead><tbody>${threads}</tbody></table>` : ""}
		<table class="table table-bordered"><thead><tr><th>${__("Recipient")}</th><th>${__("Email")}</th>
			<th>${__("Expires On")}</th><th>${__("Status")}</th><th></th></tr></thead>
			<tbody>${links || `<tr><td colspan="5" class="text-muted">${__("No links yet.")}</td></tr>`}</tbody></table>
		<table class="table table-bordered"><thead><tr><th>${__("Version No")}</th><th>${__("Quotation")}</th>
			<th>${__("Published On")}</th></tr></thead><tbody>${versions}</tbody></table>`);
	$w.find("[data-message]").on("click", function () {
		const id = this.dataset.message;
		frappe.prompt(
			{ fieldname: "reply", fieldtype: "Small Text", label: __("Reply"), reqd: 1, description: __("The customer will see this on the page. No email is sent.") },
			async ({ reply }) => {
				await frappe.call({ method: "deal_room.api.reply_message", args: { message: id, reply }, freeze: true });
				show_info(frm);
			},
			__("Reply"),
			__("Send")
		);
	});
	$w.find("[data-link]").on("click", function () {
		const link = this.dataset.link;
		frappe.confirm(__("The recipient will lose access immediately. Continue?"), async () => {
			await frappe.call({ method: "deal_room.api.revoke_link", args: { link } });
			show_info(frm);
		});
	});
}

function visits_html(visits, esc) {
	if (!visits.count) return `<p class="text-muted">${__("No visits yet.")}</p>`;
	const label = {
		overview: __("Introduction"), lines: __("Products and services"), summary: __("Totals"), payment: __("Payment Schedule"),
		documents: __("Documents"), terms: __("Terms"), ask: __("Questions"), accept: __("Acceptance"), history: __("Versions"),
	};
	const time = (s) => (s < 60 ? __("{0} sec", [Math.round(s)]) : __("{0} min", [Math.round(s / 6) / 10]));
	const top = Math.max(...visits.sections.map((s) => s.seconds), 1);
	const bars = visits.sections
		.map((s) => `<div style="display:grid;grid-template-columns:160px 1fr 70px;gap:12px;align-items:center;margin-bottom:6px">
			<span>${label[s.name] || esc(s.name)}</span>
			<span style="background:var(--control-bg);border-radius:3px"><span style="display:block;height:12px;border-radius:3px;background:#1f4e79;width:${Math.max((s.seconds / top) * 100, 1)}%"></span></span>
			<span class="text-right">${time(s.seconds)}</span></div>`)
		.join("");
	const rows = visits.rows
		.map((v) => `<tr><td>${esc(v.recipient) || __("Anonymized")}</td><td>${__(v.kind)}</td>
			<td>${__(v.device)}${v.device_no ? ` (${v.device_no})` : ""}</td><td>${frappe.datetime.str_to_user(v.started_on)}</td>
			<td>${time(v.active_seconds)}</td><td>${Object.entries(v.documents).map(([t, n]) => `${esc(t)}${n > 1 ? ` (${n})` : ""}`).join("<br>")}</td></tr>`)
		.join("");
	return `<h5>${__("Estimated interest by section")}</h5>${bars}
		<p class="text-muted">${__("Based on how long sections were on screen. It does not prove that they were read.")}</p>
		<table class="table table-bordered"><thead><tr><th>${__("Recipient")}</th><th>${__("Visit")}</th><th>${__("Device")}</th>
		<th>${__("Started On")}</th><th>${__("Active Time")}</th><th>${__("Opened Documents")}</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function create_link(frm) {
	frappe.prompt(
		[
			{ fieldname: "recipient_name", fieldtype: "Data", label: __("Recipient"), reqd: 1 },
			{ fieldname: "recipient_email", fieldtype: "Data", options: "Email", label: __("Email") },
			{ fieldname: "expires_on", fieldtype: "Date", label: __("Expires On"), description: __("Leave empty to use the default.") },
		],
		async (values) => {
			const r = await frappe.call({
				method: "deal_room.api.create_link",
				args: { room: frm.doc.name, ...values },
				freeze: true,
			});
			const url = (r.message.base_url || window.location.origin) + r.message.path;
			const dialog = new frappe.ui.Dialog({
				title: __("Link is ready"),
				fields: [
					{ fieldname: "url", fieldtype: "Small Text", label: __("Link"), read_only: 1, default: url },
					{
						fieldtype: "HTML",
						options: `<p class="text-muted">${__("Copy it now. For security this link cannot be shown again; you can always create a new one.")}</p>`,
					},
				],
				primary_action_label: __("Copy"),
				primary_action: () => frappe.utils.copy_to_clipboard(url),
			});
			dialog.show();
			show_info(frm);
		},
		__("Create Link"),
		__("Create")
	);
}
