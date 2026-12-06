-- Optional staging smoke check after 001_organization_isolation.sql.
-- Run with a privileged SQL editor. Synthetic fixtures roll back at the end.
begin;

insert into auth.users (id, email) values
    ('f9100000-0000-4000-8000-000000000001', 'finx-rls-a@example.invalid'),
    ('f9100000-0000-4000-8000-000000000002', 'finx-rls-b@example.invalid');
insert into public.organizations (id, name) values
    ('f9200000-0000-4000-8000-000000000001', 'FinX RLS fixture A'),
    ('f9200000-0000-4000-8000-000000000002', 'FinX RLS fixture B');
insert into public.organization_memberships (organization_id, user_id) values
    ('f9200000-0000-4000-8000-000000000001', 'f9100000-0000-4000-8000-000000000001'),
    ('f9200000-0000-4000-8000-000000000002', 'f9100000-0000-4000-8000-000000000002');
insert into public.transactions (id, organization_id, user_id, type, amount) values
    ('f9300000-0000-4000-8000-000000000001', 'f9200000-0000-4000-8000-000000000001', 'f9100000-0000-4000-8000-000000000001', 'expense', 10),
    ('f9300000-0000-4000-8000-000000000002', 'f9200000-0000-4000-8000-000000000002', 'f9100000-0000-4000-8000-000000000002', 'expense', 20),
    ('f9300000-0000-4000-8000-000000000003', 'f9200000-0000-4000-8000-000000000002', 'f9100000-0000-4000-8000-000000000001', 'expense', 30);

set local role authenticated;
select set_config('request.jwt.claim.sub', 'f9100000-0000-4000-8000-000000000001', true);
select set_config('request.jwt.claims', '{"sub":"f9100000-0000-4000-8000-000000000001","role":"authenticated"}', true);

do $$
begin
    if (select count(*) from public.organizations
        where id in ('f9200000-0000-4000-8000-000000000001', 'f9200000-0000-4000-8000-000000000002')) <> 1 then
        raise exception 'Unexpected organization visibility';
    end if;

    if (select count(*) from public.transactions
        where id in ('f9300000-0000-4000-8000-000000000001', 'f9300000-0000-4000-8000-000000000002',
                     'f9300000-0000-4000-8000-000000000003')) <> 1 then
        raise exception 'Unexpected transaction visibility';
    end if;

    update public.transactions set amount = 11 where id = 'f9300000-0000-4000-8000-000000000001';
    if not found then raise exception 'Own transaction update was denied'; end if;

    update public.transactions set amount = 12 where id = 'f9300000-0000-4000-8000-000000000003';
    if found then raise exception 'Cross-tenant transaction update was allowed'; end if;

    delete from public.transactions where id = 'f9300000-0000-4000-8000-000000000002';
    if found then raise exception 'Cross-tenant delete was allowed'; end if;

    begin
        insert into public.transactions (organization_id, user_id, type, amount)
        values ('f9200000-0000-4000-8000-000000000002', auth.uid(), 'expense', 1);
        raise exception 'Cross-tenant insert was allowed';
    exception when insufficient_privilege then
        null;
    end;
end;
$$;

rollback;
