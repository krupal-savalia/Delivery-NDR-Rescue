# Architecture

```mermaid
flowchart LR
  TMS[TMS sandbox] -- poll + webhook --> API[FastAPI, one process on Render]
  Customer[Web chat] <--> API
  Ops[Ops Console] <--> API
  Judges[Eval runner] --> API
  API -- idempotent writes --> TMS
  API <--> DB[(Supabase Postgres)]
  API -- masked text only --> LLM[Gemini, fallback only]
```

## Code
`api.py` routes and background loops; `engine.py` conversation rules; `llm.py` masking and labelling; `tms.py` TMS client; `store.py` database; `ui.html` both screens.

## Data model
- `chats`: one row per conversation. Full state and messages as JSON, plus small columns for lists, metrics and reminders.
- `timeline`: append-only events per conversation.

## Trade-offs
- **Rules first, LLM second.** Cheap, predictable and no promises. Weaker on unusual wording.
- **The LLM cannot book.** It only labels; the customer must confirm every change except STOP.
- **One process.** Simple locks and rate limiting; cannot scale to several servers.
- **No outbox.** A write is retried in the request with one key. If it still fails, the customer is asked to confirm again.
- **JSON state.** Fast to build; weak for analytics.
- **Web chat, not WhatsApp.** No business verification needed.
- **Free hosting.** Can restart; state is in Postgres.

## Known limits
- Masking covers the customer name, numbers, emails and recognised addresses. Other names or places in free text can pass.
- Messages and addresses are stored unencrypted in the database.
