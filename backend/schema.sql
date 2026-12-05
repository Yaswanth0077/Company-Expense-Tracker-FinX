create table if not exists public.transactions (
    id uuid primary key default gen_random_uuid(),
    user_id uuid references auth.users(id),
    type text not null check (type in ('income', 'expense')),
    amount numeric(12, 2) not null check (amount > 0),
    category text not null default 'Uncategorized',
    description text,
    transaction_date date not null default current_date,
    created_at timestamptz not null default now()
);

alter table public.transactions
    add column if not exists user_id uuid references auth.users(id);

-- Existing transactions stay unassigned until their owner is explicitly verified.
create index if not exists transactions_transaction_date_idx
    on public.transactions (transaction_date desc);

create index if not exists transactions_user_date_idx
    on public.transactions (user_id, transaction_date desc);

alter table public.transactions enable row level security;

drop policy if exists transactions_select_own on public.transactions;
create policy transactions_select_own on public.transactions
    for select to authenticated using (auth.uid() = user_id);

drop policy if exists transactions_insert_own on public.transactions;
create policy transactions_insert_own on public.transactions
    for insert to authenticated with check (auth.uid() = user_id);

drop policy if exists transactions_update_own on public.transactions;
create policy transactions_update_own on public.transactions
    for update to authenticated using (auth.uid() = user_id)
    with check (auth.uid() = user_id);

drop policy if exists transactions_delete_own on public.transactions;
create policy transactions_delete_own on public.transactions
    for delete to authenticated using (auth.uid() = user_id);

create table if not exists public.category_budgets (
    month text not null check (month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    category text not null check (length(trim(category)) > 0),
    budget_amount numeric(12, 2) not null check (budget_amount >= 0),
    updated_at timestamptz not null default now(),
    primary key (month, category)
);
