-- One TMS API key = one tenant. The eval API sends the key with each new conversation.
CREATE TABLE tenants (
  id          BIGSERIAL PRIMARY KEY,
  key_hash    TEXT UNIQUE NOT NULL,
  api_key_enc TEXT NOT NULL              -- encrypted; never log the key
);

CREATE TABLE shipments (                 -- one row per NDR event
  id                 BIGSERIAL PRIMARY KEY,
  tenant_id          BIGINT NOT NULL REFERENCES tenants,
  ndr_id             TEXT NOT NULL,
  awb                TEXT NOT NULL,
  brand              TEXT NOT NULL,
  reason_code        TEXT NOT NULL,
  cod_amount         INT NOT NULL,
  customer_name      TEXT NOT NULL,      -- PII: never log or send to the LLM
  phone              TEXT NOT NULL,      -- PII
  line1              TEXT NOT NULL,      -- PII
  city               TEXT NOT NULL,
  pincode            TEXT NOT NULL,
  preferred_language TEXT,
  status             TEXT NOT NULL DEFAULT 'NDR',
  first_contacted_at TIMESTAMPTZ,
  resolved_at        TIMESTAMPTZ,
  UNIQUE (tenant_id, ndr_id)
);

CREATE TABLE conversations (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  shipment_id     BIGINT NOT NULL REFERENCES shipments,
  state           TEXT NOT NULL DEFAULT 'OPEN',
  handler         TEXT NOT NULL DEFAULT 'AI' CHECK (handler IN ('AI', 'HUMAN')),
  language        TEXT NOT NULL,
  draft           JSONB,                 -- waiting for the customer's yes
  version         INT NOT NULL DEFAULT 0,
  reminder_due_at TIMESTAMPTZ,
  reminder_sent   BOOLEAN NOT NULL DEFAULT FALSE,
  llm_cost_inr    NUMERIC(10, 4) NOT NULL DEFAULT 0,
  is_eval         BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE messages (
  id              BIGSERIAL PRIMARY KEY,
  conversation_id UUID NOT NULL REFERENCES conversations,
  sender          TEXT NOT NULL CHECK (sender IN ('CUSTOMER', 'AI', 'OPS')),
  text            TEXT NOT NULL,         -- contains PII; mask before LLM or logs
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE tms_jobs (
  idem_key     UUID PRIMARY KEY DEFAULT gen_random_uuid(),  -- sent as Idempotency-Key
  shipment_id  BIGINT NOT NULL REFERENCES shipments,
  action       TEXT NOT NULL,
  payload      JSONB NOT NULL,
  status       TEXT NOT NULL DEFAULT 'PENDING',
  attempts     INT NOT NULL DEFAULT 0,
  locked_until TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE events (                    -- per-shipment timeline, no PII
  id          BIGSERIAL PRIMARY KEY,
  shipment_id BIGINT NOT NULL REFERENCES shipments,
  type        TEXT NOT NULL,
  actor       TEXT NOT NULL,
  detail      JSONB NOT NULL DEFAULT '{}',
  at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE opt_outs (
  phone_hash TEXT PRIMARY KEY,           -- keyed hash, not the number
  at         TIMESTAMPTZ NOT NULL DEFAULT now()
);