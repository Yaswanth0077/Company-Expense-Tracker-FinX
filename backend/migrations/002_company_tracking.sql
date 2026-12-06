-- Apply after 001 in staging. Existing transaction ownership and rows are preserved.
begin;
alter table public.organization_memberships add column role text not null default 'member'
    check (role in ('member', 'manager'));
alter table public.transactions add column vendor text,
    add column import_key text check (import_key ~ '^[0-9a-f]{64}$');
alter table public.transactions add constraint transactions_org_import_key unique (organization_id, import_key);
create index transactions_org_date_idx on public.transactions (organization_id, transaction_date, id);
grant update (vendor) on public.transactions to authenticated;

create table public.company_budgets (
    organization_id uuid not null references public.organizations(id) on delete cascade,
    month date not null check (extract(day from month) = 1),
    allocated_budget numeric(12,2) not null check (allocated_budget >= 0),
    primary key (organization_id, month)
);
alter table public.company_budgets enable row level security;
revoke all on public.company_budgets from public, anon, authenticated;
grant select, insert, update on public.company_budgets to authenticated;
grant select, insert, update on public.department_budgets to authenticated;
create policy company_budget_read_member on public.company_budgets for select to authenticated
using (exists (select 1 from public.organization_memberships m
    where m.organization_id = company_budgets.organization_id and m.user_id = (select auth.uid())));

create policy company_budget_manager on public.company_budgets for all to authenticated
using (exists (select 1 from public.organization_memberships m where m.organization_id = company_budgets.organization_id
    and m.user_id = (select auth.uid()) and m.role = 'manager'))
with check (exists (select 1 from public.organization_memberships m where m.organization_id = company_budgets.organization_id
    and m.user_id = (select auth.uid()) and m.role = 'manager'));

create policy department_budget_manager on public.department_budgets for all to authenticated
using (exists (select 1 from public.organization_memberships m where m.organization_id = department_budgets.organization_id
    and m.user_id = (select auth.uid()) and m.role = 'manager'))
with check (exists (select 1 from public.organization_memberships m where m.organization_id = department_budgets.organization_id
    and m.user_id = (select auth.uid()) and m.role = 'manager'));

-- Split organization visibility from writes. The original owner policies still
-- constrain inserts, updates and deletes. An additional write guard is required
-- because the new read policy permits colleagues to see organization transactions.
drop policy transactions_require_organization on public.transactions;
create policy transactions_require_membership on public.transactions as restrictive for all to authenticated
using (exists (select 1 from public.organization_memberships m where m.organization_id = transactions.organization_id
    and m.user_id = (select auth.uid())))
with check (exists (select 1 from public.organization_memberships m where m.organization_id = transactions.organization_id
    and m.user_id = (select auth.uid())));
create policy transactions_read_organization on public.transactions for select to authenticated
using (organization_id is not null);
commit;
