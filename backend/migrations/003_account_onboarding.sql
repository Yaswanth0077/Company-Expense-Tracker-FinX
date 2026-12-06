-- Run after 002. Provisioning happens only for a verified authenticated identity.
begin;
alter table public.organizations add column created_by uuid unique references auth.users(id) on delete set null;
alter table public.organization_memberships drop constraint organization_memberships_role_check;
alter table public.organization_memberships add constraint organization_memberships_role_check
    check (role in ('member', 'manager', 'owner'));

-- Keep all existing tenant checks and give owners the same allocation privileges as managers.
alter policy company_budget_manager on public.company_budgets
using (exists (select 1 from public.organization_memberships m where m.organization_id = company_budgets.organization_id
    and m.user_id = (select auth.uid()) and m.role in ('manager', 'owner')))
with check (exists (select 1 from public.organization_memberships m where m.organization_id = company_budgets.organization_id
    and m.user_id = (select auth.uid()) and m.role in ('manager', 'owner')));
alter policy department_budget_manager on public.department_budgets
using (exists (select 1 from public.organization_memberships m where m.organization_id = department_budgets.organization_id
    and m.user_id = (select auth.uid()) and m.role in ('manager', 'owner')))
with check (exists (select 1 from public.organization_memberships m where m.organization_id = department_budgets.organization_id
    and m.user_id = (select auth.uid()) and m.role in ('manager', 'owner')));

create function public.finx_account() returns jsonb
language plpgsql security definer set search_path = ''
as $$
declare
    caller uuid := auth.uid();
    subject_record auth.users%rowtype;
    company_name text;
    full_name text;
    company_id uuid;
begin
    if caller is null then
        raise exception 'Authentication required' using errcode = '42501';
    end if;
    select * into subject_record from auth.users where id = caller;
    if not found or subject_record.email_confirmed_at is null then
        raise exception 'Verify your email before opening a workspace' using errcode = '42501';
    end if;

    full_name := left(trim(coalesce(subject_record.raw_user_meta_data ->> 'full_name', '')), 100);
    company_name := trim(coalesce(subject_record.raw_user_meta_data ->> 'company_name', ''));

    if subject_record.raw_user_meta_data -> 'finx_signup' = 'true'::jsonb
        and length(full_name) >= 2 and length(company_name) between 2 and 120
        and not exists (select 1 from public.organization_memberships where user_id = caller) then
        perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(caller::text, 7203));
        if not exists (select 1 from public.organization_memberships where user_id = caller) then
            insert into public.organizations (name, created_by)
            values (company_name, caller) on conflict (created_by) do nothing
            returning id into company_id;
            -- If an administrator removed the membership, do not regrant it.
            if company_id is not null then
                insert into public.organization_memberships (organization_id, user_id, role)
                values (company_id, caller, 'owner');
            end if;
        end if;
    end if;

    return jsonb_build_object(
        'user_id', caller,
        'email', subject_record.email,
        'full_name', coalesce(nullif(full_name, ''), split_part(subject_record.email, '@', 1)),
        'organizations', coalesce((
           select jsonb_agg(jsonb_build_object('id', o.id, 'name', o.name, 'role', m.role) order by o.name, o.id)
           from public.organization_memberships m join public.organizations o on o.id = m.organization_id
           where m.user_id = caller
        ), '[]'::jsonb)
    );
end;
$$;
revoke all on function public.finx_account() from public, anon, authenticated;
grant execute on function public.finx_account() to authenticated;
commit;
