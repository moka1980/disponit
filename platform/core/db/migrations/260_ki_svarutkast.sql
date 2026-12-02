-- 260 — KI-SVARUTKAST: leverandører, firmaets samtykke og bruken.
--
-- Eier 2/12/2026: Kundeservice samler henvendelsene, men den ansatte må
-- skrive hvert svar selv. Nå kan plattformen foreslå et utkast — og «vi
-- må ha flere modeller, ikke bare Claude».
--
-- TRE TING BOR HER:
--
--  1. LEVERANDØRENE (`plattform_ki_leverandor`). Plattformeieren velger
--     i Plattform hvilke som er på, hvilken modell hver bruker, og
--     rekkefølgen de prøves i. API-nøkkelen lagres KRYPTERT (med
--     plattformens KEK, i API-prosessen) og kommer aldri ut igjen gjennom
--     noen lesedør — flaten får bare vite OM den finnes.
--
--  2. FIRMAETS SAMTYKKE (`firma_ki`). Kundens e-post er persondata, og
--     den sendes ut av huset. Det skjer ikke før firmaet selv har slått
--     det på. Uten rad = av.
--
--  3. BRUKEN (`ki_bruk`). Én rad per kall: hvem, hvilken modell, hvor
--     mange tokens, og hvordan det gikk. ALDRI innholdet. Den gir eieren
--     kostnadsbildet og bærer dagsgrensen per firma.
--
-- DET SOM IKKE ENDRES: M-17. Et forslag fra modellen er tekst i den
-- ansattes skrivefelt. Utkastet som lagres og godkjennes, er hennes —
-- gjennom de samme dørene som før, og ingenting sendes uten godkjenning.

CREATE TABLE plattform_ki_leverandor (
    leverandor      TEXT PRIMARY KEY
                    CHECK (leverandor IN ('anthropic', 'openai', 'google')),
    aktiv           BOOLEAN NOT NULL DEFAULT false,
    modell          TEXT NOT NULL DEFAULT ''
                    CHECK (modell ~ '^[A-Za-z0-9._:-]{0,80}$'),
    rekkefolge      INT NOT NULL DEFAULT 1 CHECK (rekkefolge BETWEEN 1 AND 9),
    nokkel_kryptert BYTEA,
    nonce           BYTEA,
    endret          TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av       TEXT,
    -- En leverandør kan ikke være på uten nøkkel og modell.
    CONSTRAINT ki_aktiv_krever_nokkel
        CHECK (NOT aktiv OR (nokkel_kryptert IS NOT NULL AND modell <> '')),
    CONSTRAINT ki_nokkel_og_nonce
        CHECK ((nokkel_kryptert IS NULL) = (nonce IS NULL))
);

CREATE TABLE firma_ki (
    tenant   TEXT PRIMARY KEY CHECK (length(btrim(tenant)) > 0),
    paa      BOOLEAN NOT NULL,
    satt     TIMESTAMPTZ NOT NULL DEFAULT now(),
    satt_av  TEXT NOT NULL
);

CREATE TABLE ki_bruk (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant      TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    leverandor  TEXT NOT NULL,
    modell      TEXT NOT NULL,
    formaal     TEXT NOT NULL CHECK (formaal IN ('svarutkast', 'test')),
    utfall      TEXT NOT NULL CHECK (utfall ~ '^[a-z_]{2,40}$'),
    inn_tokens  INT NOT NULL DEFAULT 0 CHECK (inn_tokens >= 0),
    ut_tokens   INT NOT NULL DEFAULT 0 CHECK (ut_tokens >= 0)
);
CREATE INDEX ki_bruk_tenant_ts ON ki_bruk (tenant, ts);
CREATE INDEX ki_bruk_ts ON ki_bruk (ts);

REVOKE ALL ON TABLE plattform_ki_leverandor, firma_ki, ki_bruk FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE plattform_ki_leverandor
    TO disponit_plattform_eier;
GRANT SELECT, INSERT, UPDATE ON TABLE firma_ki TO disponit_plattform_eier;
GRANT SELECT, INSERT ON TABLE ki_bruk TO disponit_plattform_eier;

-- Claude og Gemini er de to første. Ingenting er på før eieren har lagt
-- inn en nøkkel og slått leverandøren på. OpenAI har plass i tabellen,
-- men ingen kobling i koden ennå, og dermed ingen rad.
INSERT INTO plattform_ki_leverandor (leverandor, modell, rekkefolge)
VALUES ('anthropic', 'claude-opus-5-5', 1),
       ('google', '', 2);

SET LOCAL ROLE disponit_plattform_eier;

-- ---------------------------------------------------------------------
-- Plattformeierens dører
-- ---------------------------------------------------------------------

CREATE FUNCTION plattform_ki(p_bruker_id TEXT)
RETURNS TABLE(leverandor TEXT, aktiv BOOLEAN, modell TEXT, rekkefolge INT,
              har_nokkel BOOLEAN, endret TIMESTAMPTZ, kall_30d BIGINT,
              feil_30d BIGINT, inn_30d BIGINT, ut_30d BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id, 'plattform_ki');
    RETURN QUERY
    SELECT l.leverandor, l.aktiv, l.modell, l.rekkefolge,
           l.nokkel_kryptert IS NOT NULL, l.endret,
           count(b.id), count(b.id) FILTER (WHERE b.utfall <> 'ok'),
           coalesce(sum(b.inn_tokens), 0)::BIGINT,
           coalesce(sum(b.ut_tokens), 0)::BIGINT
      FROM public.plattform_ki_leverandor l
      LEFT JOIN public.ki_bruk b
             ON b.leverandor = l.leverandor
            AND b.ts > now() - interval '30 days'
     GROUP BY l.leverandor
     ORDER BY l.rekkefolge, l.leverandor;
END $$;

-- `p_nokkel NULL` = behold nøkkelen som står. Nøkkelen kommer hit
-- KRYPTERT; basen ser aldri klarteksten.
CREATE FUNCTION plattform_ki_sett(
        p_bruker_id TEXT, p_leverandor TEXT, p_aktiv BOOLEAN, p_modell TEXT,
        p_rekkefolge INT, p_nokkel BYTEA, p_nonce BYTEA)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_rader INT;
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id, 'plattform_ki_sett');
    UPDATE public.plattform_ki_leverandor SET
        aktiv = coalesce(p_aktiv, false),
        modell = btrim(coalesce(p_modell, '')),
        rekkefolge = coalesce(p_rekkefolge, rekkefolge),
        nokkel_kryptert = coalesce(p_nokkel, nokkel_kryptert),
        nonce = CASE WHEN p_nokkel IS NULL THEN nonce ELSE p_nonce END,
        endret = now(), endret_av = 'bruker:' || p_bruker_id
     WHERE leverandor = p_leverandor;
    GET DIAGNOSTICS v_rader = ROW_COUNT;
    RETURN v_rader > 0;
END $$;

-- Nøkkelen fjernes, og leverandøren slås av i samme skriving.
CREATE FUNCTION plattform_ki_fjern_nokkel(p_bruker_id TEXT, p_leverandor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_rader INT;
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_ki_fjern_nokkel');
    UPDATE public.plattform_ki_leverandor SET
        aktiv = false, nokkel_kryptert = NULL, nonce = NULL,
        endret = now(), endret_av = 'bruker:' || p_bruker_id
     WHERE leverandor = p_leverandor;
    GET DIAGNOSTICS v_rader = ROW_COUNT;
    RETURN v_rader > 0;
END $$;

-- «Test»-knappen: eieren prøver ÉN leverandør, også før den er slått på.
CREATE FUNCTION plattform_ki_for_test(p_bruker_id TEXT, p_leverandor TEXT)
RETURNS TABLE(modell TEXT, nokkel_kryptert BYTEA, nonce BYTEA)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id, 'plattform_ki_for_test');
    RETURN QUERY
    SELECT l.modell, l.nokkel_kryptert, l.nonce
      FROM public.plattform_ki_leverandor l
     WHERE l.leverandor = p_leverandor;
END $$;

-- ---------------------------------------------------------------------
-- Firmaets dører (tenantkontekst)
-- ---------------------------------------------------------------------

-- TENANTEN BINDES TIL KONTEKSTEN, aldri til parameteret alene — samme dom
-- som `krev_tenantkontekst` (038). Den eies av en annen rolle, som denne
-- eieren ikke kan kalle (målt: «permission denied»), så sjekken står her
-- i sin egen form.
CREATE FUNCTION ki_krev_tenant(p_tenant TEXT, p_dor TEXT)
RETURNS VOID LANGUAGE plpgsql
SET search_path = pg_catalog AS $$
BEGIN
    IF p_tenant IS NULL OR btrim(p_tenant) = ''
       OR p_tenant IS DISTINCT FROM
          nullif(current_setting('disponit.tenant', true), '') THEN
        RAISE EXCEPTION '%: tenanten er ikke kontekstens', p_dor
            USING ERRCODE = 'insufficient_privilege';
    END IF;
END $$;

-- Hva flaten trenger: er det på, hvem får innholdet, og er det noe å
-- slå på i det hele tatt.
CREATE FUNCTION firma_ki_hent(p_tenant TEXT)
RETURNS TABLE(paa BOOLEAN, leverandorer TEXT[], i_dag BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.ki_krev_tenant(p_tenant, 'firma_ki_hent');
    RETURN QUERY
    SELECT coalesce((SELECT f.paa FROM public.firma_ki f
                      WHERE f.tenant = p_tenant), false),
           coalesce((SELECT array_agg(l.leverandor
                                      ORDER BY l.rekkefolge, l.leverandor)
                       FROM public.plattform_ki_leverandor l
                      WHERE l.aktiv), ARRAY[]::TEXT[]),
           (SELECT count(*) FROM public.ki_bruk b
             WHERE b.tenant = p_tenant AND b.formaal = 'svarutkast'
               AND b.ts >= date_trunc('day', now()));
END $$;

CREATE FUNCTION firma_ki_sett(p_tenant TEXT, p_paa BOOLEAN, p_aktor TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.ki_krev_tenant(p_tenant, 'firma_ki_sett');
    INSERT INTO public.firma_ki (tenant, paa, satt_av)
    VALUES (p_tenant, coalesce(p_paa, false), p_aktor)
    ON CONFLICT (tenant) DO UPDATE SET
        paa = EXCLUDED.paa, satt = now(), satt_av = EXCLUDED.satt_av;
END $$;

-- Leverandørene et kall kan gå til, MED de krypterte nøklene — og bare
-- for et firma som har samtykket. Uten samtykke: ingen rader, og dermed
-- ingen nøkkel å kalle med.
CREATE FUNCTION ki_for_kall(p_tenant TEXT)
RETURNS TABLE(leverandor TEXT, modell TEXT, nokkel_kryptert BYTEA,
              nonce BYTEA)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.ki_krev_tenant(p_tenant, 'ki_for_kall');
    IF NOT coalesce((SELECT f.paa FROM public.firma_ki f
                      WHERE f.tenant = p_tenant), false) THEN
        RETURN;
    END IF;
    RETURN QUERY
    SELECT l.leverandor, l.modell, l.nokkel_kryptert, l.nonce
      FROM public.plattform_ki_leverandor l
     WHERE l.aktiv
     ORDER BY l.rekkefolge, l.leverandor;
END $$;

-- Én rad per kall. Aldri innholdet.
CREATE FUNCTION ki_bokfor(p_tenant TEXT, p_leverandor TEXT, p_modell TEXT,
                          p_formaal TEXT, p_utfall TEXT, p_inn INT, p_ut INT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.ki_krev_tenant(p_tenant, 'ki_bokfor');
    INSERT INTO public.ki_bruk (tenant, leverandor, modell, formaal, utfall,
                                inn_tokens, ut_tokens)
    VALUES (p_tenant, p_leverandor, left(p_modell, 80), p_formaal, p_utfall,
            greatest(coalesce(p_inn, 0), 0), greatest(coalesce(p_ut, 0), 0));
END $$;

REVOKE ALL ON FUNCTION plattform_ki(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_ki_sett(TEXT, TEXT, BOOLEAN, TEXT, INT,
                                         BYTEA, BYTEA) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_ki_fjern_nokkel(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_ki_for_test(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION ki_krev_tenant(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION firma_ki_hent(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION firma_ki_sett(TEXT, BOOLEAN, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION ki_for_kall(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION ki_bokfor(TEXT, TEXT, TEXT, TEXT, TEXT, INT, INT)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION plattform_ki(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_ki_sett(TEXT, TEXT, BOOLEAN, TEXT, INT,
                                            BYTEA, BYTEA) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_ki_fjern_nokkel(TEXT, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_ki_for_test(TEXT, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION firma_ki_hent(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION firma_ki_sett(TEXT, BOOLEAN, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION ki_for_kall(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION ki_bokfor(TEXT, TEXT, TEXT, TEXT, TEXT, INT, INT)
    TO disponit;

RESET ROLE;
