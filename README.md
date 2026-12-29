# Deal Room

Digital Sales Room and Deal Engagement Analytics for ERPNext.

Share an ERPNext Quotation as a private, passwordless web page instead of a PDF attachment. The customer reviews it, asks questions, requests changes and accepts it. The seller sees when it was opened and which sections drew attention.

**Status:** early release. Test it on a staging site first. Requires Frappe 16 and ERPNext 16. Frappe CRM is not required.

## Features

- Create a room from a submitted Quotation. Amounts come from ERPNext and are never recalculated.
- Personal links that expire and can be revoked. Only a hash of each link is stored.
- One link across quotation revisions. A revision is shown only after the seller publishes it.
- Documents and videos next to the quotation. Private files open only through a valid link.
- Questions, change requests and acceptance, tied to the exact quotation version.
- Visit tracking: first visit, return visit, new device, estimated time per section, opened documents.
- Customer page in English and Turkish, usable on phones.

## Installation

    bench get-app https://github.com/logedosoft/deal-room --branch version-16
    bench --site your-site install-app deal_room
    bench build --app deal_room

Restart bench afterwards. Settings are in **Deal Room Settings**.

## Usage

1. Open a submitted Quotation and click **Deal Room**.
2. Click **Create Link** and send the link to the customer. The link is shown only once.
3. After you amend and submit the Quotation, click **Publish Revision** in the room. The customer's link stays the same.

Open your test link in a private window. A browser that is signed in to ERPNext counts as the seller and is not tracked.

## Privacy

Tracking mode is **Notice Only** by default: tracking starts at once, the customer sees a notice and can turn it off. **Ask First** records nothing until the customer agrees. **Off** disables tracking.

IP addresses and browser fingerprints are not stored in visit records. After the retention period (180 days by default) a daily job separates visits from the person, so the scheduler must be running.

You are responsible for choosing a mode and a privacy notice that comply with the law that applies to you.

## Production

- HTTPS is required.
- Keep link tokens out of the Nginx access log:

      location ^~ /r/ { access_log off; try_files /nonexistent @webserver; }

## Limitations

- Acceptance is a recorded declaration, not a qualified electronic signature, and does not create a Sales Order.
- Replies appear on the page and are not emailed to the customer.
- Visible time is an estimate of interest. It does not prove that something was read.

## Tests

    python3 -m unittest discover -s apps/deal_room/tests
    bench --site your-site execute deal_room.selftest.run

The second command copies an existing Quotation, runs the full flow and rolls everything back. Run it on a test site.

## Türkçe

ERPNext teklifini müşteriye PDF yerine kişiye özel, şifresiz bir web sayfası olarak gönderir. Müşteri inceler, soru sorar, değişiklik ister, onaylar. Satıcı teklifin ne zaman açıldığını ve hangi bölümlerin ilgi gördüğünü görür.

Mevcut bir bench içinde yedek alarak kurmak veya güncellemek için: `bash apps/deal_room/kur.sh site-adiniz`

Gerçek müşteriye link göndermeden önce takip şeklini ve aydınlatma metnini KVKK açısından bir hukukçuya kontrol ettirin.

## License

MIT. Copyright (c) 2026 Logedosoft Business Solutions and Selensoft.
