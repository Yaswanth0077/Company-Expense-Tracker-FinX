-- Staging verification after 003. Test identities and workspaces roll back.
begin;
insert into auth.users (id, email, email_confirmed_at, raw_user_meta_data) values
    ('fc100000-0000-4000-8000-000000000001', 'finx-registration-a@example.invalid', now(),
     '{"finx_signup":true,"full_name":"Fixture A","company_name":"Shared name"}'),
    ('fc100000-0000-4000-8000-000000000002', 'finx-registration-b@example.invalid', now(),
     '{"finx_signup":true,"full_name":"Fixture B","company_name":"Shared name"}'),
    ('fc100000-0000-4000-8000-000000000003', 'finx-unverified@example.invalid', null,
     '{"finx_signup":true,"full_name":"Unverified","company_name":"Shared name"}');

set local role authenticated;
do $$
declare
    first_account jsonb;
    second_account jsonb;
    first_company uuid;
begin
    perform set_config('request.jwt.claim.sub', 'fc100000-0000-4000-8000-000000000001', true);
    first_account := public.finx_account();
    if jsonb_array_length(first_account->'organizations') <> 1
        or first_account #>> '{organizations,0,role}' <> 'owner' then
        raise exception 'First user did not receive an owner membership';
    end if;
    first_company := (first_account #>> '{organizations,0,id}')::uuid;
    if public.finx_account() <> first_account then raise exception 'Provisioning is not idempotent'; end if;
    if exists (select 1 from public.transactions where organization_id = first_company) then
        raise exception 'New workspace was not empty';
    end if;

    perform set_config('request.jwt.claim.sub', 'fc100000-0000-4000-8000-000000000002', true);
    second_account := public.finx_account();
    if jsonb_array_length(second_account->'organizations') <> 1
        or (second_account #>> '{organizations,0,id}')::uuid = first_company then
        raise exception 'Same-name users were not isolated';
    end if;
    if exists (select 1 from public.organizations where id = first_company) then
        raise exception 'Second user can see the first organization';
    end if;

    perform set_config('request.jwt.claim.sub', 'fc100000-0000-4000-8000-000000000003', true);
    begin
        perform public.finx_account();
        raise exception 'Unverified user could provision an organization';
    exception when insufficient_privilege then null;
    end;
end;
$$;
rollback;
