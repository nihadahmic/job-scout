-- Public-sector jobs in Bosnia and Herzegovina (decisions #018): which level of government a
-- job belongs to, and when applications close. Both stay empty for private-sector jobs.
--   state            institutions of Bosnia and Herzegovina (ADS BiH)
--   federal          Federation of BiH (eKonkurs, ADS FBiH)
--   canton_sarajevo  Kanton Sarajevo and its municipalities (eKonkurs, ADS FBiH)
--   international    international organizations (later)

alter table public.jobs
    add column if not exists sector text
        check (sector in ('state', 'federal', 'canton_sarajevo', 'international')),
    add column if not exists deadline date;

create index if not exists jobs_sector on public.jobs (sector) where sector is not null;
create index if not exists jobs_deadline on public.jobs (deadline) where deadline is not null;

-- The app reads jobs with the owner's session (table-level select, 0002_grants.sql), so the
-- new columns need no grant of their own. Only the collector writes them.
