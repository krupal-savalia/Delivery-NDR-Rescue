-- One row per TMS key. Key is encrypted by the app; key_hash finds it again.
create table tenants (
  id bigint generated always as identity primary key,
  key_hash text not null unique,
  key_encrypted text not null
);
create table ndr_events (
  tenant_id bigint not null references tenants,
  ndr_id text not null,
  awb text not null,
  reason_code text not null,
  attempted_at timestamptz not null,
  data jsonb not null,               -- full event (PII: never log)
  primary key (tenant_id, ndr_id)
);
-- Each eval start creates a new conversation, so no unique key on the NDR here.
create table conversations (
  id uuid primary key,
  tenant_id bigint not null,
  ndr_id text not null,
  source text not null check (source in ('live','eval')),
  language text not null,
  state text not null,
  mode text not null default 'ai' check (mode in ('ai','human')),
  version int not null default 0,
  pending jsonb,                     -- outcome waiting for "yes"
  reminder_at timestamptz,
  created_at timestamptz not null default now(),
  resolved_at timestamptz,
  foreign key (tenant_id, ndr_id) references ndr_events
);
create table messages (
  id bigint generated always as identity primary key,
  conversation_id uuid not null references conversations,
  sender text not null check (sender in ('customer','ai','ops')),
  body text not null,
  created_at timestamptz not null default now()
);
-- Outbox. idem_key is random, made once per confirmed intent, reused on every retry.
create table tms_writes (
  id bigint generated always as identity primary key,
  conversation_id uuid not null references conversations,
  action text not null check (action in ('reattempt','address','payment-mode','rto','opt-out')),
  payload jsonb not null,
  idem_key uuid not null unique,
  status text not null default 'pending' check (status in ('pending','sending','done','rejected')),
  attempts int not null default 0,
  lease_until timestamptz,
  response jsonb,
  created_at timestamptz not null default now()
);
-- At most one unfinished write per conversation and action.
create unique index one_open_write on tms_writes (conversation_id, action)
  where status in ('pending','sending');
create table timeline (
  id bigint generated always as identity primary key,
  tenant_id bigint not null references tenants,
  awb text not null,
  event text not null,
  detail text,                       -- masked
  at timestamptz not null default now()
);
create table opt_outs (
  tenant_id bigint not null references tenants,
  phone_hash text not null,
  at timestamptz not null default now(),
  primary key (tenant_id, phone_hash)
);
