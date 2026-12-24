-- 288 — LIKVIDITET for firmaene med den enkle menyen: hva som kommer inn
-- og går ut de neste ukene.
--
-- Eier 25/12/2026: «Likviditet — enkel oversikt over hva som kommer inn
-- og går ut de neste ukene, bygget på Utestående og det firmaet legger
-- inn selv.»
--
-- HVORFOR IKKE M-15 (likviditet, 128): den har prognosemodeller,
-- intervaller og måling av hver prognose mot fasit. Et lite firma vil
-- vite én ting: rekker pengene til lønna den 15.? Den modulen står urørt.
--
--   pengeflyt_saldo   det som står på konto i dag — skrevet inn av firmaet
--   pengeflyt_post    det firmaet vet kommer inn eller går ut: lønn,
--                     husleie, mva, en stor betaling — én gang, hver uke
--                     eller hver måned
--
-- Fakturaene kundene skylder, hentes fra Utestående (278) av API-et.
-- INGENTING HER ER EN PROGNOSE: det er en sum av det firmaet selv har
-- skrevet inn. Siden sier det.

CREATE TABLE pengeflyt_saldo (
    tenant      TEXT PRIMARY KEY CHECK (length(btrim(tenant)) > 0),
    saldo_ore   BIGINT NOT NULL
                CHECK (saldo_ore BETWEEN -10000000000000 AND 10000000000000),
    saldo_dato  DATE NOT NULL,
    endret      TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av   TEXT NOT NULL
);

CREATE TABLE pengeflyt_post (
    tenant        TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    post_id       UUID NOT NULL,
    retning       TEXT NOT NULL CHECK (retning IN ('inn', 'ut')),
    tekst         TEXT NOT NULL CHECK (tekst ~ '[^[:space:]]'
                                       AND length(tekst) <= 120),
    belop_ore     BIGINT NOT NULL
                  CHECK (belop_ore BETWEEN 1 AND 10000000000000),
    dato          DATE NOT NULL,
    gjentas       TEXT NOT NULL DEFAULT 'engang'
                  CHECK (gjentas IN ('engang', 'ukentlig', 'maanedlig')),
    -- Siste gang en gjentatt post gjelder. NULL = til den tas bort.
    til_dato      DATE,
    opprettet     TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av  TEXT NOT NULL,
    endret        TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av     TEXT NOT NULL,
    CONSTRAINT pengeflyt_post_pk PRIMARY KEY (tenant, post_id),
    CONSTRAINT pengeflyt_post_til CHECK (
        til_dato IS NULL OR (gjentas <> 'engang' AND til_dato >= dato))
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['pengeflyt_saldo', 'pengeflyt_post']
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
GRANT SELECT, INSERT, UPDATE ON TABLE pengeflyt_saldo
    TO disponit_m37_claimer;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE pengeflyt_post
    TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION pengeflyt_saldo_les(p_tenant TEXT)
RETURNS TABLE(saldo_ore BIGINT, saldo_dato DATE)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'pengeflyt_saldo_les');
    RETURN QUERY SELECT s.saldo_ore, s.saldo_dato
                   FROM public.pengeflyt_saldo s WHERE s.tenant = p_tenant;
END $$;

-- SALDOEN I DAG. Datoen settes HER, av basens klokke i norsk tid: en
-- saldo er alltid «slik det sto da jeg så etter».
CREATE FUNCTION pengeflyt_saldo_sett(p_tenant TEXT, p_saldo_ore BIGINT,
                                     p_aktor TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'pengeflyt_saldo_sett');
    INSERT INTO public.pengeflyt_saldo (tenant, saldo_ore, saldo_dato,
                                        endret_av)
    VALUES (p_tenant, p_saldo_ore,
            (now() AT TIME ZONE 'Europe/Oslo')::date, p_aktor)
    ON CONFLICT (tenant) DO UPDATE SET
        saldo_ore = EXCLUDED.saldo_ore, saldo_dato = EXCLUDED.saldo_dato,
        endret = now(), endret_av = EXCLUDED.endret_av;
END $$;

CREATE FUNCTION pengeflyt_poster(p_tenant TEXT)
RETURNS TABLE(post_id UUID, retning TEXT, tekst TEXT, belop_ore BIGINT,
              dato DATE, gjentas TEXT, til_dato DATE)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'pengeflyt_poster');
    RETURN QUERY
    SELECT p.post_id, p.retning, p.tekst, p.belop_ore, p.dato, p.gjentas,
           p.til_dato
      FROM public.pengeflyt_post p WHERE p.tenant = p_tenant
     ORDER BY p.dato, p.tekst, p.post_id;
END $$;

-- NY POST. Samme id to ganger er ett trykk for mye. Høyst 500. -> ny.
CREATE FUNCTION pengeflyt_ny(p_tenant TEXT, p_post_id UUID, p_retning TEXT,
                             p_tekst TEXT, p_belop_ore BIGINT, p_dato DATE,
                             p_gjentas TEXT, p_til_dato DATE, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'pengeflyt_ny');
    PERFORM pg_advisory_xact_lock(727000288, hashtext(p_tenant));
    IF NOT EXISTS (SELECT 1 FROM public.pengeflyt_post p
                    WHERE p.tenant = p_tenant AND p.post_id = p_post_id)
       AND (SELECT count(*) FROM public.pengeflyt_post p
             WHERE p.tenant = p_tenant) >= 500 THEN
        RAISE EXCEPTION 'pengeflyt_ny: lista er full (500)'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.pengeflyt_post (tenant, post_id, retning, tekst,
                                       belop_ore, dato, gjentas, til_dato,
                                       opprettet_av, endret_av)
    VALUES (p_tenant, p_post_id, p_retning, btrim(p_tekst), p_belop_ore,
            p_dato, p_gjentas, p_til_dato, p_aktor, p_aktor)
    ON CONFLICT (tenant, post_id) DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

CREATE FUNCTION pengeflyt_slett(p_tenant TEXT, p_post_id UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'pengeflyt_slett');
    DELETE FROM public.pengeflyt_post p
     WHERE p.tenant = p_tenant AND p.post_id = p_post_id;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'pengeflyt_saldo_les(TEXT)',
        'pengeflyt_saldo_sett(TEXT, BIGINT, TEXT)',
        'pengeflyt_poster(TEXT)',
        'pengeflyt_ny(TEXT, UUID, TEXT, TEXT, BIGINT, DATE, TEXT, DATE, TEXT)',
        'pengeflyt_slett(TEXT, UUID)']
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
VALUES ('pengeflyt', false, false, '', 'migrasjon:288')
ON CONFLICT (nokkel) DO NOTHING;
