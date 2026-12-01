-- 256 — TJENESTESTYRING: kunden ser bare det som er slått på for firmaet.
--
-- EIER 1.12.2026: «nå må vi ha dashboard til kunder kun de tingene som har
-- verdi og nytte … derfor bør vi lage dashboard til admin/eier å ha kontroll
-- … krysse hvilken modell eller tjeneste hver kunde kan få … vi må alltid
-- sjekke hvorfor skal kunden betale for denne tjenesten».
--
-- Kundemenyen hadde rundt 60 sider. De fleste er moduler kunden ikke kan
-- bruke til noe ennå, og de skjulte de få som har verdi.
--
-- NÅ:
--   * `plattform_tjeneste` — katalogen. Én rad per side kunden KAN få.
--     `klar` = eieren har sagt at den gir verdi, og det krever en
--     begrunnelse («hvorfor skal kunden betale for dette?»). Spørsmålet er
--     en CHECK, ikke en huskeregel. `standard` = med i pakken alle får.
--   * `firma_tjeneste` — eierens kryss for ETT firma. Ingen rad = firmaet
--     følger standardpakken. Alle eksisterende firmaer står derfor på
--     standardpakken fra første øyeblikk, uten etterfylling.
--   * Gjeldende for et firma: tjenesten er `klar` OG (krysset, eller
--     standard når det ikke er satt noe kryss).
--
-- Plattformeieren ser ALT i sine egne firmaer — hun må kunne prøve en
-- tjeneste før hun sier at den er klar.
--
-- Sidene som ALLTID er der (Oversikt, firmaets egne innstillinger,
-- varsler, registrering) er ikke tjenester og står ikke i katalogen.
-- ============================================================

CREATE TABLE plattform_tjeneste (
    nokkel      TEXT PRIMARY KEY CHECK (nokkel ~ '^[a-z]{2,40}$'),
    klar        BOOLEAN NOT NULL DEFAULT false,
    standard    BOOLEAN NOT NULL DEFAULT false,
    begrunnelse TEXT NOT NULL DEFAULT ''
                CHECK (length(begrunnelse) <= 400),
    endret      TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av   TEXT NOT NULL CHECK (endret_av ~ '[^[:space:]]'),
    -- «Hvorfor skal kunden betale for dette?» må være besvart før noen
    -- kunde kan få tjenesten.
    CONSTRAINT klar_krever_begrunnelse
        CHECK (NOT klar OR length(btrim(begrunnelse)) >= 20),
    CONSTRAINT standard_krever_klar CHECK (NOT standard OR klar)
);

CREATE TABLE firma_tjeneste (
    tenant  TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    nokkel  TEXT NOT NULL REFERENCES plattform_tjeneste (nokkel),
    paa     BOOLEAN NOT NULL,
    satt    TIMESTAMPTZ NOT NULL DEFAULT now(),
    satt_av TEXT NOT NULL CHECK (satt_av ~ '[^[:space:]]'),
    PRIMARY KEY (tenant, nokkel)
);

REVOKE ALL ON TABLE plattform_tjeneste, firma_tjeneste FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE plattform_tjeneste
    TO disponit_plattform_eier;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE firma_tjeneste
    TO disponit_plattform_eier;

INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
SELECT v.nokkel, v.klar, v.standard, v.begrunnelse, 'migrasjon:256'
  FROM (VALUES
    ('lovfrister', true, true, 'Firmaet får alle lovpålagte frister inn automatisk, med varsel før fristen og bevis på at det er levert. En glemt frist koster gebyr.'),
    ('kundevakt', true, true, 'Firmaet får vite samme døgn hvis en kunde eller leverandør går konkurs, avvikles eller bytter ledelse. Det kan ikke en chatbot følge med på.'),
    ('nokkeltall', false, false, ''),
    ('policy', false, false, ''),
    ('beslutninger', false, false, ''),
    ('unntak', false, false, ''),
    ('wcagkontroll', false, false, ''),
    ('rekruttering', false, false, ''),
    ('dokumentmal', false, false, ''),
    ('adjudikator', false, false, ''),
    ('modellstyring', false, false, ''),
    ('epost', true, true, 'Firmaets felles innboks samlet på ett sted, så ingen henvendelse blir liggende ulest hos én person.'),
    ('parter', false, false, ''),
    ('kontinuitet', false, false, ''),
    ('driftstatus', false, false, ''),
    ('datakvalitet', false, false, ''),
    ('retensjon', false, false, ''),
    ('kunnskap', false, false, ''),
    ('avtalefrist', false, false, ''),
    ('tilgang', false, false, ''),
    ('lisens', false, false, ''),
    ('personvern', false, false, ''),
    ('compliance', false, false, ''),
    ('avstemming', false, false, ''),
    ('kundeservice', true, true, 'Henvendelser fra kundene blir til saker med status og ansvarlig, så firmaet ser hva som venter og hva som er besvart.'),
    ('onboarding', false, false, ''),
    ('fordring', false, false, ''),
    ('leverandor', false, false, ''),
    ('faktura', false, false, ''),
    ('prosjekt', false, false, ''),
    ('prisbok', false, false, ''),
    ('tilbud', false, false, ''),
    ('lager', false, false, ''),
    ('kontovakt', false, false, ''),
    ('betaling', false, false, ''),
    ('adresse', false, false, ''),
    ('lonn', false, false, ''),
    ('kampanje', false, false, ''),
    ('motpart', false, false, ''),
    ('sanksjon', false, false, ''),
    ('anbud', false, false, ''),
    ('tilskudd', false, false, ''),
    ('merkevare', false, false, ''),
    ('ehf', false, false, ''),
    ('tollkode', false, false, ''),
    ('myndighet', false, false, ''),
    ('journal', false, false, ''),
    ('hms', false, false, ''),
    ('likviditet', false, false, ''),
    ('prognose', false, false, ''),
    ('optimalisator', false, false, ''),
    ('mote', false, false, ''),
    ('innhold', false, false, ''),
    ('telefoni', false, false, ''),
    ('esg', false, false, ''),
    ('hendelse', false, false, ''),
    ('skatt', false, false, ''),
    ('transport', false, false, ''),
    ('medarbeider', false, false, ''),
    ('policyadmin', false, false, '')
  ) AS v (nokkel, klar, standard, begrunnelse);

SET LOCAL ROLE disponit_plattform_eier;

-- DET FIRMAET HAR. Kalles av serveren for HVER forespørsel fra en
-- innlogget bruker, før tenantkonteksten er satt — derfor ingen
-- kontekstsjekk her. Svaret er bare tjenestenøkler; ingenting fra noen
-- kunde.
CREATE FUNCTION tjenester_for(p_tenant TEXT, p_bruker_id TEXT)
RETURNS TABLE(nokkel TEXT) LANGUAGE sql SECURITY DEFINER STABLE
SET search_path = pg_catalog AS $$
    SELECT t.nokkel
      FROM public.plattform_tjeneste t
      LEFT JOIN public.firma_tjeneste f
             ON f.nokkel = t.nokkel AND f.tenant = p_tenant
     WHERE EXISTS (SELECT 1 FROM public.plattformeier e
                    WHERE e.bruker_id = p_bruker_id)
        OR (t.klar AND coalesce(f.paa, t.standard))
     ORDER BY t.nokkel
$$;

-- Ser denne brukeren alt? Skallet trenger svaret for å vite om det skal
-- tegne kundens rene meny eller eierens fulle.
CREATE FUNCTION tjeneste_ser_alt(p_bruker_id TEXT)
RETURNS BOOLEAN LANGUAGE sql SECURITY DEFINER STABLE
SET search_path = pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM public.plattformeier e
                    WHERE e.bruker_id = p_bruker_id)
$$;

-- Katalogen, for plattformadmin. `firmaer_paa` teller kryssene som
-- AVVIKER fra standard i retning «på».
CREATE FUNCTION plattform_tjenester(p_bruker_id TEXT)
RETURNS TABLE(nokkel TEXT, klar BOOLEAN, standard BOOLEAN,
              begrunnelse TEXT, ekstra_paa BIGINT, ekstra_av BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id, 'plattform_tjenester');
    RETURN QUERY
    SELECT t.nokkel, t.klar, t.standard, t.begrunnelse,
           (SELECT count(*) FROM public.firma_tjeneste f
             WHERE f.nokkel = t.nokkel AND f.paa),
           (SELECT count(*) FROM public.firma_tjeneste f
             WHERE f.nokkel = t.nokkel AND NOT f.paa)
      FROM public.plattform_tjeneste t
     ORDER BY t.standard DESC, t.klar DESC, t.nokkel;
END $$;

CREATE FUNCTION plattform_tjeneste_sett(
        p_bruker_id TEXT, p_nokkel TEXT, p_klar BOOLEAN, p_standard BOOLEAN,
        p_begrunnelse TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_rader INT;
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_tjeneste_sett');
    -- Katalogen er LUKKET: en tjeneste finnes fordi det finnes en side
    -- bak den. Eieren endrer rader, hun lager ingen.
    UPDATE public.plattform_tjeneste SET
        klar = coalesce(p_klar, false),
        standard = coalesce(p_standard, false),
        begrunnelse = btrim(coalesce(p_begrunnelse, '')),
        endret = now(), endret_av = 'bruker:' || p_bruker_id
     WHERE nokkel = p_nokkel;
    GET DIAGNOSTICS v_rader = ROW_COUNT;
    RETURN v_rader > 0;
END $$;

-- Ett firmas tjenester slik de GJELDER, og om eieren har satt et kryss.
CREATE FUNCTION plattform_firma_tjenester(p_bruker_id TEXT, p_tenant TEXT)
RETURNS TABLE(nokkel TEXT, paa BOOLEAN, overstyrt BOOLEAN,
              standard BOOLEAN)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_firma_tjenester');
    RETURN QUERY
    SELECT t.nokkel, coalesce(f.paa, t.standard), f.paa IS NOT NULL,
           t.standard
      FROM public.plattform_tjeneste t
      LEFT JOIN public.firma_tjeneste f
             ON f.nokkel = t.nokkel AND f.tenant = p_tenant
     -- Bare det som er KLART kan krysses av for en kunde.
     WHERE t.klar
     ORDER BY t.standard DESC, t.nokkel;
END $$;

-- Krysset. `p_paa` NULL fjerner krysset — firmaet følger standard igjen.
CREATE FUNCTION plattform_firma_tjeneste_sett(
        p_bruker_id TEXT, p_tenant TEXT, p_nokkel TEXT, p_paa BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_firma_tjeneste_sett');
    IF NOT EXISTS (SELECT 1 FROM public.plattform_tjeneste t
                    WHERE t.nokkel = p_nokkel AND t.klar) THEN
        RAISE EXCEPTION 'tjenesten er ikke klar for kunder'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_paa IS NULL THEN
        DELETE FROM public.firma_tjeneste
         WHERE tenant = p_tenant AND nokkel = p_nokkel;
        RETURN;
    END IF;
    INSERT INTO public.firma_tjeneste (tenant, nokkel, paa, satt_av)
    VALUES (btrim(p_tenant), p_nokkel, p_paa, 'bruker:' || p_bruker_id)
    ON CONFLICT (tenant, nokkel) DO UPDATE SET
        paa = EXCLUDED.paa, satt = now(), satt_av = EXCLUDED.satt_av;
END $$;

REVOKE ALL ON FUNCTION tjenester_for(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION tjeneste_ser_alt(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_tjenester(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_tjeneste_sett(TEXT, TEXT, BOOLEAN, BOOLEAN,
                                               TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_firma_tjenester(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_firma_tjeneste_sett(TEXT, TEXT, TEXT,
                                                     BOOLEAN) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tjenester_for(TEXT, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION tjeneste_ser_alt(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_tjenester(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_tjeneste_sett(TEXT, TEXT, BOOLEAN,
                                                  BOOLEAN, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_firma_tjenester(TEXT, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_firma_tjeneste_sett(TEXT, TEXT, TEXT,
                                                        BOOLEAN) TO disponit;

RESET ROLE;
