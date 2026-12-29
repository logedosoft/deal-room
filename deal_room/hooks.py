app_name = "deal_room"
app_title = "Deal Room"
app_publisher = "Logedosoft Business Solutions, Selensoft"
app_description = "Secure customer page for ERPNext quotations"
app_email = "info@selensoft.com"
app_license = "mit"

required_apps = ["erpnext"]

doctype_js = {"Quotation": "public/js/quotation.js"}
page_renderer = ["deal_room.web.DealRoomRenderer"]
scheduler_events = {"daily": ["deal_room.tracking.anonymize"]}
doc_events = {"Quotation": {"on_submit": "deal_room.api.quotation_submitted"}}

add_to_apps_screen = [
	{
		"name": "deal_room",
		"logo": "/assets/deal_room/images/logo.svg",
		"title": "Deal Room",
		"route": "/desk/deal-room",
		"has_permission": "deal_room.api.has_app_permission",
	}
]
