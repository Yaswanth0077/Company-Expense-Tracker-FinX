-- Apply after backend/schema.sql. Legacy rows remain unassigned.
begin;

create table public.organizations (
    id uuid primary key default gen_random_uuid(),
    name text not null check (length(trim(name)) > 0)
);

create table public.organization_memberships (
    organization_id uuid not null references public.organizations(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    primary key (organization_id, user_id)
);
create index organization_memberships_user_idx on public.organization_memberships(user_id, organization_id);

create table public.departments (
    id uuid primary key default gen_random_uuid(),
    organization_id uuid not null references public.organizations(id) on delete cascade,
    name text not null check (length(trim(name)) > 0),
    unique (organization_id, id),
    unique (organization_id, name)
);

create table public.department_budgets (
    organization_id uuid not null,
    department_id uuid not null,
    month date not null check (extract(day from month) = 1),
    allocated_budget numeric(12, 2) not null check (allocated_budget >= 0),
    primary key (organization_id, department_id, month),
    foreign key (organization_id, department_id)
        references public.departments(organization_id, id) on delete cascade
);

alter table public.transactions
    add column organization_id uuid references public.organizations(id),
    add column department_id uuid,
    add constraint transactions_department_scope_fk foreign key (organization_id, department_id)
        references public.departments(organization_id, id),
    add constraint transactions_department_requires_org check (department_id is null or organization_id is not null);
create index transactions_org_owner_date_idx on public.transactions(organization_id, user_id, transaction_date desc);

alter table public.organizations enable row level security;
alter table public.organization_memberships enable row level security;
alter table public.departments enable row level security;
alter table public.department_budgets enable row level security;
alter table public.transactions enable row level security;
alter table public.category_budgets enable row level security;

revoke all on public.organizations, public.organization_memberships, public.departments,
    public.department_budgets, public.category_budgets from public, anon, authenticated;
grant select on public.organizations, public.organization_memberships,
    public.departments, public.department_budgets to authenticated;
grant select, insert, update, delete on public.organizations, public.organization_memberships,
    public.departments, public.department_budgets to service_role;
revoke all on public.transactions from public, anon, authenticated;
grant select, insert, delete on public.transactions to authenticated;
grant update (type, amount, category, description, transaction_date, department_id)
    on public.transactions to authenticated;

create policy memberships_read_self on public.organization_memberships
    for select to authenticated using (user_id = (select auth.uid()));

create policy organizations_read_membership on public.organizations
    for select to authenticated using (exists (
        select 1 from public.organization_memberships m where m.organization_id = organizations.id
        and m.user_id = (select auth.uid())
    ));

create policy departments_read_membership on public.departments
    for select to authenticated using (exists (
        select 1 from public.organization_memberships m where m.organization_id = departments.organization_id
        and m.user_id = (select auth.uid())
    ));

create policy department_budgets_read_membership on public.department_budgets
    for select to authenticated using (exists (
        select 1 from public.organization_memberships m where m.organization_id = department_budgets.organization_id
        and m.user_id = (select auth.uid())
    ));

-- Existing owner policies remain in place. This restrictive policy also blocks
-- legacy null organizations and requires membership for both old and new rows.
create policy transactions_require_organization on public.transactions as restrictive
    for all to authenticated
    using (user_id = (select auth.uid()) and exists (
        select 1 from public.organization_memberships m where m.organization_id = transactions.organization_id
        and m.user_id = (select auth.uid())
    ))
    with check (user_id = (select auth.uid()) and exists (
        select 1 from public.organization_memberships m where m.organization_id = transactions.organization_id
        and m.user_id = (select auth.uid())
    ));

commit;
