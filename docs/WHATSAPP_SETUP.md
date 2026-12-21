# Connecting a real WhatsApp number

The bot runs fully in demo mode without any of this. Follow these steps when a client wants it live on
their own number. Meta's screens change often; the official guide is the
[WhatsApp Cloud API get-started page](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started).

1. **Create the app.** On developers.facebook.com create an app of type *Business* and add the *WhatsApp* product.
   Meta gives you a free test number that can message up to 5 verified numbers.
2. **Copy the IDs.** From *WhatsApp > API Setup* copy the **Phone number ID** into `WHATSAPP_PHONE_NUMBER_ID`.
   Create a **System User** access token (Business Settings > System users) with `whatsapp_business_messaging`
   permission and put it in `WHATSAPP_TOKEN`. Temporary tokens from the API Setup page expire after 24 hours.
3. **App secret.** *App settings > Basic > App secret* goes into `WHATSAPP_APP_SECRET`. The webhook rejects any
   request whose `X-Hub-Signature-256` does not match it.
4. **Deploy the API** somewhere with HTTPS (Render, Railway, Fly.io, a VPS with Caddy, or Cloud Run):
   `docker compose up -d` or `uvicorn wabot.api:app --host 0.0.0.0 --port 8000`. Set `WABOT_MODE=live`.
5. **Register the webhook.** In *WhatsApp > Configuration* set the callback URL to `https://<your-domain>/webhook`
   and the verify token to the same value as `WHATSAPP_VERIFY_TOKEN`. Subscribe to the **messages** field.
6. **Test.** Send "hi" from a verified phone to the test number. You should get the welcome message with three buttons.
7. **Go to production.** Add the client's real number in WhatsApp Manager, verify the business, and set a display name.
8. **Templates for follow-ups.** WhatsApp allows free-form replies only within 24 hours of the customer's last
   message. The cart reminder job (`POST /api/jobs/cart-reminders`, run every 30 minutes) stays inside that window.
   To message customers later (festival offers, re-engagement) create an approved template in WhatsApp Manager and
   call `WhatsAppClient.send_template()`.

## Leads to Google Sheets

1. In Google Cloud create a service account, enable the Google Sheets API and download its JSON key.
2. Share the target Google Sheet with the service account's e-mail (Editor).
3. `pip install gspread`, then set `LEAD_SINKS=csv,sheets`, `GOOGLE_SHEET_ID=<id from the sheet URL>` and
   `GOOGLE_SERVICE_ACCOUNT_FILE=service-account.json`. The bot creates the *Leads* and *Orders* tabs itself.

## Leads to a CRM

Set `LEAD_SINKS=webhook` and `CRM_WEBHOOK_URL` to a Zapier / Make / n8n webhook (or your own endpoint).
Every event is posted as `{"event": "lead.upsert" | "order.created", "data": {...}}`, so mapping it to a HubSpot,
Zoho or LeadSquared contact is a two-step automation. Failed deliveries stay in the `outbox` table and are retried.

## Onboarding a new business

Everything shop-specific lives in `wabot/data/business/`:
- `business.yaml`: products (price, unit, aliases people actually type, shelf life, allergens), delivery pincodes,
  slots, fees, UPI ID and owner number.
- `kb/*.md`: FAQ knowledge base. Each `## Heading` becomes one answerable section.

Point `BUSINESS_DIR` at another folder to run the same code for a different client.
