-- One table, one row. The laptop writes it, n8n reads it, and the two never
-- talk to each other directly.
--
-- Safe to run again on an existing project: everything here is idempotent,
-- so an install from before the extra columns existed can just re-run it.

create table if not exists laptop_control (
  id smallint primary key check (id = 1),
  status text not null default 'unknown',
  last_seen timestamptz not null default now(),
  shutdown_requested boolean not null default false
);

-- Added after the first version. Everything the agent knows about the
-- machine, so /status can answer "which laptop, and is it about to die".
alter table laptop_control add column if not exists hostname text;
alter table laptop_control add column if not exists platform text;
alter table laptop_control add column if not exists battery_percent smallint;
alter table laptop_control add column if not exists on_battery boolean;
alter table laptop_control add column if not exists agent_version text;

insert into laptop_control (id, status)
values (1, 'unknown')
on conflict (id) do nothing;

-- RLS is on, but no anon policy is defined on purpose.
-- The agent and n8n both talk to this table using the service_role key,
-- which bypasses RLS. Never put the service_role key in client-side code.
alter table laptop_control enable row level security;
