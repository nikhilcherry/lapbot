create table if not exists laptop_control (
  id smallint primary key check (id = 1),
  status text not null default 'unknown',
  last_seen timestamptz not null default now(),
  shutdown_requested boolean not null default false
);

insert into laptop_control (id, status)
values (1, 'unknown')
on conflict (id) do nothing;

-- RLS is on, but no anon policy is defined on purpose.
-- The agent and n8n both talk to this table using the service_role key,
-- which bypasses RLS. Never put the service_role key in client-side code.
alter table laptop_control enable row level security;
