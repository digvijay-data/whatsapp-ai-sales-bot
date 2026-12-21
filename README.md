# 💬 WhatsApp AI Sales Bot for small Indian businesses

[![CI](https://github.com/digvijay-data/whatsapp-ai-sales-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/digvijay-data/whatsapp-ai-sales-bot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-webhook-009688)
![WhatsApp](https://img.shields.io/badge/WhatsApp-Cloud%20API%20v26-25D366)
![Postgres](https://img.shields.io/badge/Postgres-SQLAlchemy%202-336791)
![Claude](https://img.shields.io/badge/LLM-Claude%20(optional)-D97757)
[![Live demo](https://img.shields.io/badge/Streamlit-live%20demo-FF4B4B)](https://whatsapp-ai-sales-bot.streamlit.app)
![License](https://img.shields.io/badge/license-MIT-green)

A WhatsApp bot that works like a shop's best salesperson: it **takes orders** in the way Indian customers actually
type (*"bhaiya aadha kilo kaju katli aur 10 samose bhej do"*), **answers questions** about delivery, payment and
freshness from the shop's own information, **checks out** with pincode, address, delivery slot and COD or a UPI
payment link, **captures and scores every lead** into Google Sheets or a CRM, and **hands over to a person** for
bulk orders, complaints, or whenever the customer asks.

It runs fully **without WhatsApp credentials or an API key** (demo mode with a WhatsApp-style simulator and a
300-customer simulated month). Add WhatsApp Cloud API keys and it goes live on a real number; add an Anthropic key
and Claude writes the FAQ answers in the customer's own language.

![Demo](docs/screenshots/demo.gif)

---

## The business problem

For a sweet shop, bakery, kirana, salon or clinic in India, WhatsApp **is** the storefront. But the owner answers
the same 20 questions all day (*"rate kya hai?", "Gomti Nagar deliver karte ho?", "COD hai?"*), orders arrive as
unstructured chats that get missed during rush hour, nobody follows up on the customer who asked the price and
went quiet, and the big wedding or Diwali corporate enquiry gets buried under small talk.

## How this project solves it

| Need | What the bot does |
|---|---|
| Orders typed in Hinglish | NLU finds products with fuzzy matching on the names people really use (*kaju katri, rasgula, motichur ladoo*) and quantities like *aadha kilo, paav, dedh kilo, 500g, 10 samose, 2 dabba* |
| Fast checkout on chat | Cart, pincode check against the delivery area, saved address for repeat customers, delivery slot list, COD or **UPI deep link** with the exact amount, order number |
| FAQs without a person | Retrieval over the shop's own knowledge base (BM25 + a Hinglish synonym map), so answers are grounded in what the shop wrote. Says *"I don't know, shall I ask the team?"* instead of guessing |
| More sales per chat | Free-delivery nudge (*"add ₹X more"*), "often bought together" suggestion, one-tap **repeat last order**, abandoned-cart reminder inside WhatsApp's 24-hour window |
| Never lose a lead | Every number becomes a lead with stage (new → engaged → cart → checkout → customer), score and hot/warm/cold tier, synced to **Google Sheets**, a **CRM webhook** (HubSpot, Zoho, n8n, Make) or CSV through a retrying outbox |
| Human when it matters | Bulk orders become **sales-qualified hot leads**, complaints are flagged as priority, and the owner gets a WhatsApp alert. The bot stays quiet while a person handles the chat |
| Speaks like the customer | Replies in Hinglish to Hinglish and English to English |

### Final output

- A **FastAPI webhook** that plugs into the WhatsApp Cloud API (signature check, duplicate-delivery protection,
  interactive buttons and lists within WhatsApp's limits).
- A **shop owner dashboard** (Streamlit): live simulator, sales funnel, revenue, top products, leads table
  ("the Google Sheet view"), order status updates that notify the customer, and a hand-off inbox to reply as the shop.
- An **admin REST API** (`/api/leads`, `/api/orders`, `/api/handoffs`, agent replies, cart-reminder job).

---

## Architecture

![Architecture](docs/architecture.png)

| Layer | Demo mode (no keys) | Live mode |
|---|---|---|
| Channel | WhatsApp-style simulator, `POST /simulate` | Meta WhatsApp Cloud API v26.0 webhook + sender |
| Intent | TF-IDF (word + char n-grams) + logistic regression, plus high-precision rules | Same, and Claude structured output when the local model is unsure (confidence < 0.6) |
| Products & quantities | Fuzzy alias matching (RapidFuzz) + Hindi number words | Same |
| FAQ | BM25 over `kb/*.md` with Hinglish synonyms, extractive answer with source | Claude writes a short answer **only from the retrieved sections**, or says `NO_ANSWER` and the bot offers a person |
| State | SQLite | Postgres (SQLAlchemy 2, same code) |
| Leads | CSV | Google Sheets, CRM webhook, CSV (outbox with retries) |

Conversation state (cart, checkout step, saved address) lives in the database, so the API is stateless and can run
several workers. Everything shop-specific (catalog, aliases, pincodes, slots, fees, UPI ID, FAQ) is in
[`wabot/data/business/`](wabot/data/business): onboarding a new client means editing one YAML file and a few
markdown pages.

---

## Screenshots

| Hinglish order → cart | Question in the middle of checkout |
|---|---|
| ![](docs/screenshots/01_hinglish_order.png) | ![](docs/screenshots/02_question_mid_checkout.png) |
| **Order summary with slot and payment** | **Bulk enquiry → hot, sales-qualified lead** |
| ![](docs/screenshots/03_order_summary.png) | ![](docs/screenshots/05_bulk_hot_lead.png) |
| **Owner dashboard** | **Leads (Google Sheet / CRM view)** |
| ![](docs/screenshots/07_overview.png) | ![](docs/screenshots/08_leads.png) |
| **Orders: update status and notify the customer** | **Hand-off inbox: reply as the shop** |
| ![](docs/screenshots/09_orders.png) | ![](docs/screenshots/10_inbox.png) |

---

## Results

### Bot quality (offline evaluation, runs in CI on every push)

`python -m wabot.evaluate` (full report with every error in [`eval/results.json`](eval/results.json)):

| Suite | Metric | Score |
|---|---|---|
| Intent (dev, n=63) | accuracy / macro-F1 | 96.8% / 0.966 |
| **Intent (held-out, n=62)** | accuracy / macro-F1 | **87.1% / 0.874** |
| Order parsing (n=24) | exact cart (every product and quantity right) | 100.0% |
| FAQ retrieval (n=44) | Hit@1 / Hit@3 / MRR | 90.9% / 95.5% / 0.928 |
| FAQ out-of-scope (n=6) | abstains instead of guessing | 66.7% |
| **End-to-end conversations (n=16)** | task success (right order, total, payment, hand-off) | **100%** |
| End-to-end conversations | average messages to a placed order | 8.5 |
| Engine latency (no LLM) | p50 / p95 per message | ~4 ms / ~5 ms |

How the numbers were made, honestly:
- All evaluation sets are hand-written English/Hinglish WhatsApp-style messages (no real customer data). The intent
  model is trained only on [`wabot/data/intents_train.yaml`](wabot/data/intents_train.yaml).
- The **dev set** was used while writing rules and training phrases. The **held-out set** was not used for training;
  it was looked at once, which surfaced one rule bug (price questions that include a quantity were being added to
  the cart) that was fixed. No phrases from it were added to training.
- The out-of-scope set is small (6 questions), so treat 66.7% as a rough signal. In live mode Claude adds a second
  check (`NO_ANSWER`).
- Most held-out misses are understandable confusions (e.g. *"where is my sweets delivery"* read as a delivery FAQ),
  and the reply still helps the customer. With an API key, low-confidence messages go to Claude.

### Business view (30 simulated days, 300 customers)

[`wabot/demo.py`](wabot/demo.py) drives 300 simulated customers (buyers, browsers, cart abandoners, FAQ askers,
repeat customers, bulk enquiries, complaints) **through the real engine**, so these numbers come from the bot's own
logic, not from a spreadsheet. They show what the dashboard reports, not a forecast for a real shop.

| Metric | Value |
|---|---|
| Orders placed on WhatsApp without a person | 115 |
| Revenue from bot orders | ₹1,02,852 |
| Chat-to-order conversion | 32% |
| Average order value | ₹894 |
| Orders paid by UPI link | 44% |
| Leads captured / hot leads for follow-up | 300 / 119 |
| Chats handled without hand-off | 95% |

---

## Run it

```bash
git clone https://github.com/digvijay-data/whatsapp-ai-sales-bot.git
cd whatsapp-ai-sales-bot
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

streamlit run app/streamlit_app.py          # dashboard + simulator (seeds 300 customers on first run)
uvicorn wabot.api:app --reload              # webhook + admin API, docs at http://localhost:8000/docs
```

Talk to the API without WhatsApp:

```bash
curl -s localhost:8000/simulate -H "Content-Type: application/json" \
  -d '{"wa_id": "919800011122", "name": "Asha", "text": "aadha kilo kaju katli aur 10 samose"}' | jq '.replies[0].body'
# "✅ 500 g Kaju Katli + 10 pcs Samosa cart mein daal diya.\n\n🛒 Cart total: *₹750*"
```

The response also contains `whatsapp_payloads`: the exact JSON that would be sent to the Cloud API.

Production stack (Postgres + API + dashboard): `cp .env.example .env && docker compose up --build`.
To connect a real WhatsApp number, Google Sheets or a CRM, follow [docs/WHATSAPP_SETUP.md](docs/WHATSAPP_SETUP.md).
Streamlit Cloud deploy: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

### Optional: Claude

```bash
export ANTHROPIC_API_KEY=...          # LLM_MODEL defaults to claude-opus-5-5, LLM_EFFORT=low
```

Claude is used in two narrow, checkable places: a structured intent + items parse when the local model is unsure,
and a grounded FAQ answer written only from retrieved knowledge-base sections. Every call has a local fallback, so a
network error or rate limit never breaks a conversation. For a high-volume shop, set `LLM_MODEL=claude-haiku-5-5`
to cut cost.

## Test

```bash
pytest -q                     # 71 tests: NLU, RAG, checkout flows, leads/sinks, webhook + signature, API, quality gate
ruff check .
python -m wabot.evaluate      # the evaluation report above
```

CI runs lint + tests on Python 3.12 and 3.13, the engine and lead tests against a **Postgres** service, and builds
the Docker image and smoke-tests the API container.

## Project structure

```
wabot/
  engine.py        conversation state machine: browse, cart, checkout, orders, hand-off
  nlu.py           intents, fuzzy products, Hinglish quantities, pincode, order number, language
  rag.py           BM25 knowledge-base search with Hinglish synonyms, extractive answers
  llm.py           optional Claude: structured understanding + grounded FAQ answers
  leads.py         lead scoring, outbox, Google Sheets / CRM webhook / CSV sinks
  whatsapp.py      webhook parsing, signature check, Cloud API client (text, buttons, lists, templates)
  messages.py      reply types with WhatsApp's length and count limits
  service.py       wiring, delivery, order status updates, cart reminders
  api.py           FastAPI: /webhook, /simulate, /api/*
  evaluate.py      offline evaluation suites
  demo.py          30-day, 300-customer simulation through the real engine
  data/business/   business.yaml (catalog, delivery, payment) + kb/*.md (FAQ)
app/streamlit_app.py   owner dashboard + WhatsApp-style simulator
eval/              dev / held-out intents, order sentences, FAQ questions, end-to-end conversations
docs/              architecture, WhatsApp setup, deployment, screenshots
```

## Tech stack

Python 3.12 · FastAPI · SQLAlchemy 2 (Postgres / SQLite) · scikit-learn · RapidFuzz · WhatsApp Cloud API ·
Anthropic Claude (optional) · Google Sheets (gspread) · Streamlit + Plotly · pytest · Ruff · Docker · GitHub Actions

## Limitations and next steps

- The demo shop, catalog and customers are fictional; the knowledge base answers are written for this example.
- UPI payments are confirmed by the shop (status update). A Razorpay / Cashfree payment link with a webhook would
  confirm them automatically.
- Images and voice notes are acknowledged but not understood yet; a vision model could read a photo of a damaged box.
- Hindi in Devanagari is detected but the training phrases are mostly Romanised Hinglish.

## License

MIT
