-- Staging check after 002. All test rows are rolled back.
begin;
insert into auth.users (id, email) values
    ('fb100000-0000-4000-8000-000000000001', 'finx-manager@example.invalid'),
    ('fb100000-0000-4000-8000-000000000002', 'finx-member@example.invalid');
insert into public.organizations (id, name) values
    ('fb200000-0000-4000-8000-000000000001', 'FinX budget fixture A'),
    ('fb200000-0000-4000-8000-000000000002', 'FinX budget fixture B');
insert into public.organization_memberships (organization_id, user_id, role) values
    ('fb200000-0000-4000-8000-000000000001', 'fb100000-0000-4000-8000-000000000001', 'manager'),
    ('fb200000-0000-4000-8000-000000000001', 'fb100000-0000-4000-8000-000000000002', 'member');
insert into public.departments (id, organization_id, name) values
    ('fb300000-0000-4000-8000-000000000001', 'fb200000-0000-4000-8000-000000000001', 'Engineering');

set local role authenticated;
select set_config('request.jwt.claim.sub', 'fb100000-0000-4000-8000-000000000001', true);
select set_config('request.jwt.claims', '{"sub":"fb100000-0000-4000-8000-000000000001","role":"authenticated"}', true);
insert into public.company_budgets (organization_id, month, allocated_budget)
values ('fb200000-0000-4000-8000-000000000001', '2026-12-01', 1000);
insert into public.department_budgets (organization_id, department_id, month, allocated_budget)
values ('fb200000-0000-4000-8000-000000000001', 'fb300000-0000-4000-8000-000000000001', '2027-01-01', 600);
do $$
begin
    begin
        insert into public.company_budgets (organization_id, month, allocated_budget)
        values ('fb200000-0000-4000-8000-000000000002', '2026-12-01', 1000);
        raise exception 'Cross-organization company budget write was accepted';
    exception when insufficient_privilege then null;
    end;
end;
$$;

select set_config('request.jwt.claim.sub', 'fb100000-0000-4000-8000-000000000002', true);
select set_config('request.jwt.claims', '{"sub":"fb100000-0000-4000-8000-000000000002","role":"authenticated"}', true);
do $$
begin
    if not exists (select 1 from public.company_budgets where organization_id = 'fb200000-0000-4000-8000-000000000001')
    then raise exception 'Organization member could not read its company budget'; end if;
    update public.department_budgets set allocated_budget = 700
    where department_id = 'fb300000-0000-4000-8000-000000000001';
    if found then raise exception 'Member could change department budget'; end if;
end;
$$;
rollback;
