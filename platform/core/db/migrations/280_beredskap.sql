-- 280 — BEREDSKAPSLISTA for firmaene med den enkle menyen.
--
-- Eier 25/12/2026, om Kontinuitet og beredskap: «Bygg enkel side» — en
-- kort liste over hvem firmaet ringer når strømmen, nettet eller
-- nøkkelpersonen er borte, og en årlig påminnelse om å se over den.
--
-- HVORFOR IKKE M-35 (kontinuitetsregisteret, 089): kontaktene der er
-- ROLLER fylt av plattformens egne brukere, og tjenestekartet er
-- referenter med mål for restore-tid. Det er et register for en
-- virksomhet med driftsorganisasjon. En rørlegger trenger telefonnummeret
-- til elektrikeren og til den som kan systemet — folk UTENFOR firmaet.
-- M-35 står urørt; dette er en egen, enkel tjeneste.
--
-- HVA DEN ER:
--   beredskapspunkt       «hvis DETTE skjer, ringer vi DEM, og gjør SLIK»
--   beredskapsgjennomgang «vi har sett over lista» — datoen og hvem
--
-- Påminnelsen om neste gjennomgang er en vanlig, årlig frist i Frister
-- (M-21), lagt inn av API-et når lista sees over (275-formen). Ingen ny
-- sveip og ingen ny varselart.

CREATE TABLE beredskapspunkt (
    tenant        TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    punkt_id      UUID NOT NULL,
    -- Hva som har skjedd, med firmaets egne ord: «Strømmen går».
    hendelse      TEXT NOT NULL CHECK (hendelse ~ '[^[:space:]]'
                                       AND length(hendelse) <= 120),
    -- Hvem de ringer: et navn eller et firma.
    kontakt       TEXT NOT NULL CHECK (kontakt ~ '[^[:space:]]'
                                       AND length(kontakt) <= 200),
    telefon       TEXT NOT NULL DEFAULT ''
                  CHECK (length(telefon) <= 40
                         AND telefon ~ '^[0-9 +()/-]*$'),
    -- Det første de gjør, i en setning eller tre.
    tiltak        TEXT NOT NULL DEFAULT '' CHECK (length(tiltak) <= 600),
    opprettet     TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av  TEXT NOT NULL,
    endret        TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av     TEXT NOT NULL,
    CONSTRAINT beredskapspunkt_pk PRIMARY KEY (tenant, punkt_id)
);

CREATE TABLE beredskapsgjennomgang (
    tenant          TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    gjennomgang_id  UUID NOT NULL,
    dato            DATE NOT NULL,
    notat           TEXT NOT NULL DEFAULT '' CHECK (length(notat) <= 600),
    opprettet       TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av    TEXT NOT NULL,
    CONSTRAINT beredskapsgjennomgang_pk PRIMARY KEY (tenant, gjennomgang_id)
);
CREATE INDEX beredskapsgjennomgang_dato
    ON beredskapsgjennomgang (tenant, dato DESC);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['beredskapspunkt', 'beredskapsgjennomgang']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolasjon ON %I'
            ' USING (tenant = current_setting(''disponit.tenant'', true))'
            ' WITH CHECK (tenant = current_setting(''disponit.tenant'','
            ' true))', t);
        EXECUTE format('REVOKE ALL ON TABLE %I FROM PUBLIC', t);
    END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE beredskapspunkt
    TO disponit_m37_claimer;
-- En gjennomgang er evidens: den skrives, og endres aldri.
GRANT SELECT, INSERT ON TABLE beredskapsgjennomgang TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION beredskap_punkter(p_tenant TEXT)
RETURNS TABLE(punkt_id UUID, hendelse TEXT, kontakt TEXT, telefon TEXT,
              tiltak TEXT, endret TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'beredskap_punkter');
    RETURN QUERY
    SELECT b.punkt_id, b.hendelse, b.kontakt, b.telefon, b.tiltak, b.endret
      FROM public.beredskapspunkt b WHERE b.tenant = p_tenant
     -- Rekkefølgen de ble lagt inn i: lista skal se lik ut hver gang hun
     -- åpner den, og på veggen der den henger.
     ORDER BY b.opprettet, b.punkt_id
     LIMIT 100;
END $$;

-- LAGRE: nytt, eller rett et som finnes. -> ny.
CREATE FUNCTION beredskap_lagre(p_tenant TEXT, p_punkt_id UUID,
                                p_hendelse TEXT, p_kontakt TEXT,
                                p_telefon TEXT, p_tiltak TEXT, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_ny BOOLEAN;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'beredskap_lagre');
    PERFORM pg_advisory_xact_lock(727000280, hashtext(p_tenant));
    IF NOT EXISTS (SELECT 1 FROM public.beredskapspunkt b
                    WHERE b.tenant = p_tenant AND b.punkt_id = p_punkt_id)
       AND (SELECT count(*) FROM public.beredskapspunkt b
             WHERE b.tenant = p_tenant) >= 100 THEN
        RAISE EXCEPTION 'beredskap_lagre: lista er full (100)'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.beredskapspunkt
        (tenant, punkt_id, hendelse, kontakt, telefon, tiltak, opprettet_av,
         endret_av)
    VALUES (p_tenant, p_punkt_id, btrim(p_hendelse), btrim(p_kontakt),
            btrim(coalesce(p_telefon, '')), btrim(coalesce(p_tiltak, '')),
            p_aktor, p_aktor)
    ON CONFLICT (tenant, punkt_id) DO UPDATE SET
        hendelse = EXCLUDED.hendelse, kontakt = EXCLUDED.kontakt,
        telefon = EXCLUDED.telefon, tiltak = EXCLUDED.tiltak,
        endret = now(), endret_av = EXCLUDED.endret_av
    RETURNING (xmax = 0) INTO v_ny;
    RETURN v_ny;
END $$;

CREATE FUNCTION beredskap_slett(p_tenant TEXT, p_punkt_id UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'beredskap_slett');
    DELETE FROM public.beredskapspunkt b
     WHERE b.tenant = p_tenant AND b.punkt_id = p_punkt_id;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

CREATE FUNCTION beredskap_gjennomganger(p_tenant TEXT)
RETURNS TABLE(gjennomgang_id UUID, dato DATE, notat TEXT,
              opprettet_av TEXT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'beredskap_gjennomganger');
    RETURN QUERY
    SELECT g.gjennomgang_id, g.dato, g.notat, g.opprettet_av
      FROM public.beredskapsgjennomgang g WHERE g.tenant = p_tenant
     ORDER BY g.dato DESC, g.opprettet DESC, g.gjennomgang_id
     LIMIT 20;
END $$;

-- «VI HAR SETT OVER LISTA.» Samme id to ganger er ett trykk for mye, ikke
-- to gjennomganger. En tom liste kan ikke sees over. -> ny.
CREATE FUNCTION beredskap_gjennomgang_ny(p_tenant TEXT, p_gjennomgang_id UUID,
                                         p_dato DATE, p_notat TEXT,
                                         p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'beredskap_gjennomgang_ny');
    IF p_dato > (now() AT TIME ZONE 'Europe/Oslo')::date THEN
        RAISE EXCEPTION 'beredskap_gjennomgang_ny: datoen ligger fram i tid'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.beredskapspunkt b
                    WHERE b.tenant = p_tenant) THEN
        RAISE EXCEPTION 'beredskap_gjennomgang_ny: lista er tom'
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    INSERT INTO public.beredskapsgjennomgang
        (tenant, gjennomgang_id, dato, notat, opprettet_av)
    VALUES (p_tenant, p_gjennomgang_id, p_dato,
            btrim(coalesce(p_notat, '')), p_aktor)
    ON CONFLICT (tenant, gjennomgang_id) DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'beredskap_punkter(TEXT)',
        'beredskap_lagre(TEXT, UUID, TEXT, TEXT, TEXT, TEXT, TEXT)',
        'beredskap_slett(TEXT, UUID)',
        'beredskap_gjennomganger(TEXT)',
        'beredskap_gjennomgang_ny(TEXT, UUID, DATE, TEXT, TEXT)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
END $$;

RESET ROLE;

-- I tjenestekatalogen (256) — IKKE klar og ikke i standardpakken. Eieren
-- åpner den selv under Plattform → Tjenester når han har prøvd den.
INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('beredskap', false, false, '', 'migrasjon:280')
ON CONFLICT (nokkel) DO NOTHING;
