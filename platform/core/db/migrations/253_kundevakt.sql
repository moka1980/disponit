-- 253 — KUNDEVAKTEN: følg med på kundene og leverandørene, av seg selv.
--
-- Eier 29/11: «bygg punkt 1 med punkt 2 som inngang». Og kriteriet han
-- satte: «vi må lage noe som de ikke kan få andre steder». En chatbot
-- svarer når du spør. Den følger ikke med på Brønnøysundregistrene hver
-- natt og sier ifra den dagen kunden din går konkurs.
--
-- BYGGER PÅ M-48 (116), IKKE VED SIDEN AV. Foretaks- og kredittvakten har
-- alt registeret over motparter (`motpartssubjekt`), loggen over hver
-- utgående forespørsel (`foretaksoppslag`, med formål og hjemmel) og de
-- frosne profilversjonene. Det den IKKE har, er noen som slår opp uten at
-- et menneske trykker, og noen som sier ifra når svaret er et annet enn
-- sist. Det er de to tingene som står her:
--
-- * `kundevakt_motpart` — hvilke motparter firmaet FØLGER, i hvilken rolle
--   (kunde eller leverandør), og det siste vi leste om dem. Tilstanden er
--   bredere enn M-48s profil: adresse, daglig leder, styreleder,
--   MVA-registrering og siste innsendte årsregnskap — alt åpne
--   foretaksdata fra samme registrerte vert.
-- * `kundevakt_hendelse` — hva som ENDRET seg, med før og etter. Det er
--   denne raden som blir til et varsel.
--
-- HVERT OPPSLAG GÅR FORTSATT GJENNOM M-48s DØRER: reserver (med formålet
-- `periodisk_kontroll` og en hjemmel), hent, fullfør, og en ny
-- profilversjon når profilen faktisk er en annen. Ferskhetsvinduet er
-- firmaets (116, dom 4) — vakten spør ikke oftere enn det.
--
-- INGEN SCORE. M-48s dom 2: en vurdering er et forslag, og modulen setter
-- aldri en kredittgrense. Vakten sier hva registrene SIER — «konkurs
-- åpnet», «ikke levert årsregnskap» — aldri hva kunden er god for.
--
-- EIES AV `disponit_m37_claimer`, som de andre varslende sveipene (115,
-- 251, 252): rollen har varselinnsettingen og medlemskapslesingen.
-- ============================================================

-- VARSELENUMENE, utvidet additivt (096/098/115-formen) — både art og
-- ressurstype: en motpart er noe nytt et varsel kan handle om.
DO $$
DECLARE r RECORD; def TEXT; ny TEXT;
BEGIN
    FOR r IN SELECT conname, pg_get_constraintdef(oid) AS def
               FROM pg_constraint
              WHERE conrelid = 'varsel'::regclass
                AND conname IN ('varsel_art_chk',
                                'varsel_ressurs_type_chk')
    LOOP
        ny := CASE r.conname WHEN 'varsel_art_chk' THEN 'motpart_endret'
                             ELSE 'motpart' END;
        CONTINUE WHEN r.def LIKE '%''' || ny || '''%';
        EXECUTE format('ALTER TABLE varsel DROP CONSTRAINT %I', r.conname);
        def := regexp_replace(r.def, '\]\)\)\)$',
                              format(', %L::text])))', ny));
        IF def NOT LIKE '%''' || ny || '''%' THEN
            RAISE EXCEPTION '253: kunne ikke utvide % — uventet'
                ' definisjonsform: %', r.conname, r.def;
        END IF;
        EXECUTE 'ALTER TABLE varsel ADD CONSTRAINT '
             || quote_ident(r.conname) || ' ' || def;
    END LOOP;
END $$;

CREATE TABLE kundevakt_motpart (
    tenant       TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    motpart_id   UUID NOT NULL,
    organisasjonsnummer TEXT NOT NULL
                 CHECK (organisasjonsnummer ~ '^[0-9]{9}$'),
    rolle        TEXT NOT NULL DEFAULT 'kunde'
                 CHECK (rolle IN ('kunde', 'leverandor', 'annen')),
    -- Følges den? En motpart som bare er SJEKKET én gang, står her med
    -- `fulgt = false`: svaret vises, men ingen slår opp igjen.
    fulgt        BOOLEAN NOT NULL DEFAULT false,
    -- Det siste vi leste. NULL til første oppslag er gjort.
    tilstand     JSONB CHECK (tilstand IS NULL
                              OR jsonb_typeof(tilstand) = 'object'),
    sist_sjekket TIMESTAMPTZ,
    lagt_til     TIMESTAMPTZ NOT NULL DEFAULT now(),
    lagt_til_av  TEXT NOT NULL CHECK (lagt_til_av ~ '[^[:space:]]'),
    PRIMARY KEY (tenant, motpart_id),
    CONSTRAINT kundevakt_motpart_fk FOREIGN KEY (tenant, motpart_id)
        REFERENCES motpartssubjekt (tenant, motpart_id)
);
CREATE INDEX kundevakt_motpart_tur
    ON kundevakt_motpart (sist_sjekket NULLS FIRST) WHERE fulgt;

CREATE TABLE kundevakt_hendelse (
    tenant     TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    hendelse_id BIGINT GENERATED ALWAYS AS IDENTITY,
    motpart_id UUID NOT NULL,
    art        TEXT NOT NULL CHECK (art IN (
                   'konkurs', 'tvangsavvikling', 'avvikling', 'slettet',
                   'friskmeldt', 'navn', 'adresse', 'daglig_leder',
                   'styreleder', 'mva', 'aarsregnskap')),
    -- kritisk = handle i dag. viktig = bør vite. info = til orientering.
    alvor      TEXT NOT NULL CHECK (alvor IN ('kritisk', 'viktig', 'info')),
    fra        TEXT,
    til        TEXT,
    oppdaget   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, hendelse_id),
    CONSTRAINT kundevakt_hendelse_fk FOREIGN KEY (tenant, motpart_id)
        REFERENCES kundevakt_motpart (tenant, motpart_id)
);
CREATE INDEX kundevakt_hendelse_nyeste
    ON kundevakt_hendelse (tenant, oppdaget DESC);

ALTER TABLE kundevakt_motpart ENABLE ROW LEVEL SECURITY;
ALTER TABLE kundevakt_motpart FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON kundevakt_motpart
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));
-- Sveipen må finne hvem som står for tur, på tvers av firmaer — bare
-- dørenes eier, bare lesing, bare UTEN tenantkontekst (096-formen).
CREATE POLICY kundevakt_tur ON kundevakt_motpart
    FOR SELECT TO disponit_m37_claimer
    USING (nullif(current_setting('disponit.tenant', true), '') IS NULL);

ALTER TABLE kundevakt_hendelse ENABLE ROW LEVEL SECURITY;
ALTER TABLE kundevakt_hendelse FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON kundevakt_hendelse
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));

REVOKE ALL ON TABLE kundevakt_motpart, kundevakt_hendelse FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE kundevakt_motpart
    TO disponit_m37_claimer;
GRANT SELECT, INSERT ON TABLE kundevakt_hendelse TO disponit_m37_claimer;
-- Navnet firmaet selv oppga, til listen og varselet.
GRANT SELECT ON TABLE motpartssubjekt TO disponit_m37_claimer;

-- M-48s dører til timerrollen som slår opp om natten. Grantet gis av
-- dørenes eier (193s lærdom). Der timerrollen mangler (CI, lokalt), har
-- runtime dem alt (116).
SET LOCAL ROLE disponit_motpart_eier;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION m48_reserver_oppslag(
            TEXT, UUID, UUID, TEXT, TEXT, TEXT, TEXT) TO disponit_domener;
        GRANT EXECUTE ON FUNCTION m48_fullfor_oppslag(
            TEXT, UUID, TEXT, TEXT, TEXT) TO disponit_domener;
        GRANT EXECUTE ON FUNCTION m48_registrer_versjon(
            TEXT, UUID, UUID, UUID, TEXT, TEXT, TEXT, TEXT, TEXT, BOOLEAN,
            BOOLEAN, DATE, TEXT) TO disponit_domener;
    END IF;
END $$;
RESET ROLE;

SET LOCAL ROLE disponit_m37_claimer;

-- En motpart inn i vakten (eller oppdatert rolle / fulgt). Raden i
-- `motpartssubjekt` må finnes — den skrives av M-48s egen dør.
CREATE FUNCTION kundevakt_sett(p_tenant TEXT, p_motpart_id UUID,
                               p_organisasjonsnummer TEXT, p_rolle TEXT,
                               p_fulgt BOOLEAN, p_aktor TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundevakt_sett');
    INSERT INTO public.kundevakt_motpart
        (tenant, motpart_id, organisasjonsnummer, rolle, fulgt, lagt_til_av)
    VALUES (p_tenant, p_motpart_id, p_organisasjonsnummer,
            coalesce(p_rolle, 'kunde'), coalesce(p_fulgt, false), p_aktor)
    ON CONFLICT (tenant, motpart_id) DO UPDATE SET
        rolle = coalesce(p_rolle, public.kundevakt_motpart.rolle),
        fulgt = coalesce(p_fulgt, public.kundevakt_motpart.fulgt);
END $$;

CREATE FUNCTION kundevakt_liste(p_tenant TEXT)
RETURNS TABLE(motpart_id UUID, organisasjonsnummer TEXT, navn_oppgitt TEXT,
              rolle TEXT, fulgt BOOLEAN, tilstand JSONB,
              sist_sjekket TIMESTAMPTZ, lagt_til TIMESTAMPTZ)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundevakt_liste');
    RETURN QUERY
        SELECT k.motpart_id, k.organisasjonsnummer, s.navn_oppgitt, k.rolle,
               k.fulgt, k.tilstand, k.sist_sjekket, k.lagt_til
          FROM public.kundevakt_motpart k
          JOIN public.motpartssubjekt s
            ON s.tenant = k.tenant AND s.motpart_id = k.motpart_id
         WHERE k.tenant = p_tenant
         ORDER BY k.fulgt DESC, k.lagt_til DESC
         LIMIT 500;
END $$;

CREATE FUNCTION kundevakt_hendelser(p_tenant TEXT, p_grense INT)
RETURNS TABLE(hendelse_id BIGINT, motpart_id UUID, art TEXT, alvor TEXT,
              fra TEXT, til TEXT, oppdaget TIMESTAMPTZ)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundevakt_hendelser');
    RETURN QUERY
        SELECT h.hendelse_id, h.motpart_id, h.art, h.alvor, h.fra, h.til,
               h.oppdaget
          FROM public.kundevakt_hendelse h
         WHERE h.tenant = p_tenant
         ORDER BY h.oppdaget DESC, h.hendelse_id DESC
         LIMIT greatest(least(coalesce(p_grense, 50), 200), 1);
END $$;

-- Resultatet av ETT oppslag: tilstanden lagres, hendelsene skrives, og
-- de kritiske og viktige blir varsler til firmaets administratorer.
-- p_hendelser er en liste av {art, alvor, fra, til}. p_varsle = false for
-- det aller første oppslaget (det er ikke en endring) og når et menneske
-- selv ba om sjekken og ser svaret på skjermen.
CREATE FUNCTION kundevakt_registrer(p_tenant TEXT, p_motpart_id UUID,
                                    p_tilstand JSONB, p_hendelser JSONB,
                                    p_varsle BOOLEAN)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE h JSONB; b RECORD; v_navn TEXT; v_kanal TEXT; v_id BIGINT;
        v_n INT := 0;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundevakt_registrer');
    PERFORM set_config('disponit.aktor', 'kundevakt', true);
    UPDATE public.kundevakt_motpart
       SET tilstand = coalesce(p_tilstand, tilstand), sist_sjekket = now()
     WHERE tenant = p_tenant AND motpart_id = p_motpart_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'kundevakt_registrer: ukjent motpart %',
            p_motpart_id USING ERRCODE = 'no_data_found';
    END IF;
    v_navn := coalesce(p_tilstand->>'navn',
        (SELECT s.navn_oppgitt FROM public.motpartssubjekt s
          WHERE s.tenant = p_tenant AND s.motpart_id = p_motpart_id));
    FOR h IN SELECT * FROM jsonb_array_elements(coalesce(p_hendelser, '[]'))
    LOOP
        INSERT INTO public.kundevakt_hendelse
            (tenant, motpart_id, art, alvor, fra, til)
        VALUES (p_tenant, p_motpart_id, h->>'art', h->>'alvor',
                left(h->>'fra', 300), left(h->>'til', 300))
        RETURNING hendelse_id INTO v_id;
        v_n := v_n + 1;
        CONTINUE WHEN NOT coalesce(p_varsle, false)
                   OR h->>'alvor' = 'info';
        FOR b IN
            SELECT bm.bruker_id FROM public.brukermedlemskap bm
             WHERE bm.tenant = p_tenant AND bm.aktiv
               AND 'admin' = ANY (bm.roller)
             ORDER BY bm.bruker_id
        LOOP
            PERFORM pg_advisory_xact_lock(
                615774026, hashtext(p_tenant || E'\x1f' || b.bruker_id));
            SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
             WHERE vv.tenant = p_tenant AND vv.bruker_id = b.bruker_id;
            INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                       ressurs_id, hendelse, tekstnokkel,
                                       parametre, epost_status)
            VALUES (p_tenant, b.bruker_id, 'motpart_endret', 'motpart',
                    p_motpart_id::text, v_id::text,
                    'varsel.motpart.' || (h->>'art'),
                    jsonb_build_object(
                        'navn', v_navn,
                        'fra', coalesce(h->>'fra', '–'),
                        'til', coalesce(h->>'til', '–')),
                    CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                              = 'kun_portal'
                         THEN 'ikke_aktuelt' ELSE 'koet' END)
                ON CONFLICT DO NOTHING;
        END LOOP;
    END LOOP;
    RETURN v_n;
END $$;

-- Et oppslag som ikke ga noe svar (registeret nede, eller firmaets
-- ferskhetsvindu sa nei): stempelet settes likevel, så raden prøves igjen
-- i morgen og ikke hvert femte minutt.
CREATE FUNCTION kundevakt_utsett(p_tenant TEXT, p_motpart_id UUID)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundevakt_utsett');
    UPDATE public.kundevakt_motpart SET sist_sjekket = now()
     WHERE tenant = p_tenant AND motpart_id = p_motpart_id;
END $$;

-- HVEM STÅR FOR TUR? Fulgte motparter som ikke er sjekket på et døgn, i
-- firmaer som er i drift. Kryss-tenant-synet finnes bare her.
CREATE FUNCTION kundevakt_forfalne(p_grense INT DEFAULT 10)
RETURNS TABLE(tenant TEXT, motpart_id UUID, organisasjonsnummer TEXT,
              tilstand JSONB)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT;
BEGIN
    v_kontekst := current_setting('disponit.tenant', true);
    PERFORM set_config('disponit.tenant', '', true);
    RETURN QUERY
        SELECT k.tenant, k.motpart_id, k.organisasjonsnummer, k.tilstand
          FROM public.kundevakt_motpart k
         WHERE k.fulgt
           AND (k.sist_sjekket IS NULL
                OR k.sist_sjekket < now() - interval '24 hours')
         ORDER BY k.sist_sjekket NULLS FIRST, k.tenant, k.motpart_id
         LIMIT greatest(least(coalesce(p_grense, 10), 100), 1);
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
END $$;

REVOKE ALL ON FUNCTION kundevakt_sett(TEXT, UUID, TEXT, TEXT, BOOLEAN, TEXT)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION kundevakt_liste(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION kundevakt_hendelser(TEXT, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION kundevakt_registrer(TEXT, UUID, JSONB, JSONB, BOOLEAN)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION kundevakt_utsett(TEXT, UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION kundevakt_forfalne(INT) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION kundevakt_sett(TEXT, UUID, TEXT, TEXT,
            BOOLEAN, TEXT) TO disponit;
        GRANT EXECUTE ON FUNCTION kundevakt_liste(TEXT) TO disponit;
        GRANT EXECUTE ON FUNCTION kundevakt_hendelser(TEXT, INT) TO disponit;
        GRANT EXECUTE ON FUNCTION kundevakt_registrer(TEXT, UUID, JSONB,
            JSONB, BOOLEAN) TO disponit;
        GRANT EXECUTE ON FUNCTION kundevakt_utsett(TEXT, UUID) TO disponit;
    END IF;
    -- Nattsveipen: timerrollen der den finnes, ellers runtime (193-formen).
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION kundevakt_forfalne(INT) TO disponit_domener;
        GRANT EXECUTE ON FUNCTION kundevakt_registrer(TEXT, UUID, JSONB,
            JSONB, BOOLEAN) TO disponit_domener;
        GRANT EXECUTE ON FUNCTION kundevakt_utsett(TEXT, UUID)
            TO disponit_domener;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION kundevakt_forfalne(INT) TO disponit;
    END IF;
END $$;

RESET ROLE;
