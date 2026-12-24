-- Prospecta · esquema para PostgreSQL local (pgAdmin / psql)
-- Ejecuta este archivo en la base de datos de la aplicación antes de iniciar el servidor.

-- ---------------------------------------------------------------------------
-- searches: historial de búsquedas, costo estimado, costo real y errores
-- ---------------------------------------------------------------------------
create table if not exists public.searches (
    id uuid primary key default gen_random_uuid(),
    filters jsonb not null default '{}'::jsonb,
    actor_input jsonb not null default '{}'::jsonb,
    requested_count integer not null check (requested_count > 0),
    returned_count integer not null default 0,
    delivered_count integer not null default 0,
    skipped_count integer not null default 0,
    estimated_cost_usd numeric(14, 6),
    cost_usd numeric(14, 6),
    status text not null default 'pending',
    execution_mode text not null default 'run',
    apify_run_id text,
    apify_dataset_id text,
    error text,
    summary jsonb not null default '{}'::jsonb,
    hidden_at timestamptz,
    created_at timestamptz not null default now(),
    completed_at timestamptz
);

-- Migración idempotente para bases existentes: ocultar resultados de la vista sin borrar datos.
alter table public.searches add column if not exists hidden_at timestamptz;

create index if not exists searches_created_at_idx on public.searches (created_at desc);
create index if not exists searches_status_idx on public.searches (status);

-- ---------------------------------------------------------------------------
-- profiles: un registro por persona (person_id único, profile_url único)
-- ---------------------------------------------------------------------------
create table if not exists public.profiles (
    id uuid primary key default gen_random_uuid(),
    person_id text not null unique,
    profile_url text unique,
    full_name text,
    headline text,
    about text,
    job_title text,
    company_name text,
    company_domain text,
    location text,
    country_code text,
    experience jsonb not null default '[]'::jsonb,
    education jsonb not null default '[]'::jsonb,
    skills jsonb not null default '[]'::jsonb,
    connections integer,
    source_updated_at timestamptz,
    raw jsonb not null default '{}'::jsonb,
    search_id uuid references public.searches (id) on delete set null,
    contacted_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table public.profiles add column if not exists contacted_at timestamptz;

create index if not exists profiles_created_at_idx on public.profiles (created_at desc);
create index if not exists profiles_job_title_idx on public.profiles (job_title);
create index if not exists profiles_location_idx on public.profiles (location);
create index if not exists profiles_full_name_idx on public.profiles (full_name);
create index if not exists profiles_search_id_idx on public.profiles (search_id);

-- ---------------------------------------------------------------------------
-- search_datasets: dataset_id de cada ejecución estándar para excludeDatasets
-- ---------------------------------------------------------------------------
create table if not exists public.search_datasets (
    id uuid primary key default gen_random_uuid(),
    search_id uuid references public.searches (id) on delete set null,
    dataset_id text not null unique,
    created_at timestamptz not null default now()
);

create index if not exists search_datasets_search_id_idx on public.search_datasets (search_id);
create index if not exists search_datasets_created_at_idx on public.search_datasets (created_at desc);

-- ---------------------------------------------------------------------------
-- ai_analyses: evaluación IA por perfil (probabilidad comercial + explicación)
-- ---------------------------------------------------------------------------
create table if not exists public.ai_analyses (
    id uuid primary key default gen_random_uuid(),
    profile_id uuid not null unique references public.profiles (id) on delete cascade,
    status text not null default 'completed',
    probability integer check (probability is null or (probability >= 0 and probability <= 100)),
    band text,
    profile_brief text,
    reason text,
    factors jsonb not null default '[]'::jsonb,
    risk_flags jsonb not null default '[]'::jsonb,
    model text,
    prompt_hash text,
    error text,
    input_tokens integer,
    output_tokens integer,
    cost_usd numeric(14, 6),
    raw_response jsonb,
    analyzed_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists ai_analyses_probability_idx on public.ai_analyses (probability desc);
create index if not exists ai_analyses_band_idx on public.ai_analyses (band);
create index if not exists ai_analyses_status_idx on public.ai_analyses (status);
create index if not exists ai_analyses_prompt_hash_idx on public.ai_analyses (prompt_hash);
