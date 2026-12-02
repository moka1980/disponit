-- 262 — ANBUDSVAKT OG INNSYNSVAKT på vaktmotoren (261).
--
-- ANBUD kommer fra Doffins offentlige API. Det krever en gratis nøkkel
-- som plattformeieren registrerer seg for og limer inn i Plattform →
-- Vakter. Nøkkelen lagres KRYPTERT (plattformens KEK, i API-prosessen) og
-- kommer aldri ut igjen. Den hentes av PLANARBEIDEREN, som har KEK-en;
-- timeren som henter de nøkkelløse kildene, har den ikke.
--
-- INNSYN kommer fra eInnsyns åpne søk — uten nøkkel. Kilden er SØKEDREVET:
-- det finnes millioner av journalposter, så vi henter ikke alt og leter
-- etterpå. Firmaenes ord sendes til søket, og posten bærer ordet den ble
-- funnet på. Samme post funnet på to ord, bærer begge.

ALTER TABLE vaktkilde
    ADD COLUMN nokkel_kryptert BYTEA,
    ADD COLUMN nonce BYTEA,
    ADD CONSTRAINT vaktkilde_nokkel_og_nonce
        CHECK ((nokkel_kryptert IS NULL) = (nonce IS NULL));
INSERT INTO vaktkilde (vakt) VALUES ('anbud'), ('innsyn');
GRANT UPDATE ON TABLE vaktkilde TO disponit_plattform_eier;

SET LOCAL ROLE disponit_plattform_eier;

DROP FUNCTION plattform_vaktkilder(TEXT);
CREATE FUNCTION plattform_vaktkilder(p_bruker_id TEXT)
RETURNS TABLE(vakt TEXT, sist_hentet TIMESTAMPTZ, sist_utfall TEXT,
              sist_antall INT, poster BIGINT, har_nokkel BOOLEAN)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id, 'plattform_vaktkilder');
    RETURN QUERY
    SELECT k.vakt, k.sist_hentet, k.sist_utfall, k.sist_antall,
           (SELECT count(*) FROM public.vaktpost v WHERE v.vakt = k.vakt),
           k.nokkel_kryptert IS NOT NULL
      FROM public.vaktkilde k ORDER BY k.vakt;
END $$;

-- `p_nokkel NULL` fjerner nøkkelen. Klarteksten når aldri basen.
CREATE FUNCTION plattform_vaktkilde_nokkel_sett(
        p_bruker_id TEXT, p_vakt TEXT, p_nokkel BYTEA, p_nonce BYTEA)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_rader INT;
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_vaktkilde_nokkel_sett');
    UPDATE public.vaktkilde
       SET nokkel_kryptert = p_nokkel,
           nonce = CASE WHEN p_nokkel IS NULL THEN NULL ELSE p_nonce END,
           -- Ny nøkkel: hent ved første anledning, ikke om seks timer.
           sist_hentet = NULL, sist_utfall = NULL
     WHERE vakt = p_vakt;
    GET DIAGNOSTICS v_rader = ROW_COUNT;
    RETURN v_rader > 0;
END $$;

-- «Test»-knappen: eieren prøver nøkkelen sin.
CREATE FUNCTION plattform_vaktkilde_nokkel(p_bruker_id TEXT, p_vakt TEXT)
RETURNS TABLE(nokkel_kryptert BYTEA, nonce BYTEA)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_vaktkilde_nokkel');
    RETURN QUERY
    SELECT k.nokkel_kryptert, k.nonce FROM public.vaktkilde k
     WHERE k.vakt = p_vakt;
END $$;

REVOKE ALL ON FUNCTION plattform_vaktkilder(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_vaktkilde_nokkel_sett(TEXT, TEXT, BYTEA,
                                                       BYTEA) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_vaktkilde_nokkel(TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION plattform_vaktkilder(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_vaktkilde_nokkel_sett(TEXT, TEXT, BYTEA,
                                                          BYTEA) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_vaktkilde_nokkel(TEXT, TEXT) TO disponit;

RESET ROLE;

SET LOCAL ROLE disponit_m37_claimer;

-- Ordene firmaene ser etter i en søkedrevet vakt, uten hvem som spør.
CREATE FUNCTION vakt_sokeord(p_vakt TEXT, p_grense INT DEFAULT 40)
RETURNS TABLE(ord TEXT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT;
BEGIN
    v_kontekst := current_setting('disponit.tenant', true);
    PERFORM set_config('disponit.tenant', '', true);
    RETURN QUERY
    SELECT DISTINCT lower(btrim(o)) FROM public.vaktprofil p,
           unnest(p.sokeord) o
     WHERE p.vakt = p_vakt AND btrim(o) <> ''
     ORDER BY 1
     LIMIT greatest(least(coalesce(p_grense, 40), 200), 1);
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
END $$;

-- Planarbeideren: kildens tilstand OG den krypterte nøkkelen.
CREATE FUNCTION vakt_kilde_nokkel(p_vakt TEXT)
RETURNS TABLE(sist_hentet TIMESTAMPTZ, nokkel_kryptert BYTEA, nonce BYTEA)
LANGUAGE sql SECURITY DEFINER STABLE
SET search_path = pg_catalog AS $$
    SELECT k.sist_hentet, k.nokkel_kryptert, k.nonce
      FROM public.vaktkilde k WHERE k.vakt = p_vakt
$$;

-- SOM 261, med ett tillegg: en innsynspost funnet på et nytt ord BEHOLDER
-- ordene den alt bar. Uten det ville den siste som søkte, tatt treffet
-- fra de andre.
CREATE OR REPLACE FUNCTION vakt_ta_imot(p_vakt TEXT, p_poster JSONB)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_p JSONB; v_n INT := 0; v_ny BOOLEAN;
BEGIN
    IF p_vakt NOT IN ('anbud', 'nyefirma', 'innsyn') THEN
        RAISE EXCEPTION 'vakt_ta_imot: % hentes ikke fra en kilde', p_vakt
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR v_p IN SELECT * FROM jsonb_array_elements(coalesce(p_poster, '[]'))
    LOOP
        INSERT INTO public.vaktpost (vakt, ekstern_id, tittel, tekst, part,
                                     sted, naering, dato, frist, url)
        VALUES (p_vakt, v_p->>'ekstern_id', left(btrim(v_p->>'tittel'), 300),
                left(coalesce(v_p->>'tekst', ''), 4000),
                left(coalesce(v_p->>'part', ''), 300),
                left(coalesce(v_p->>'sted', ''), 200),
                left(coalesce(v_p->>'naering', ''), 200),
                coalesce((v_p->>'dato')::date, CURRENT_DATE),
                (v_p->>'frist')::timestamptz,
                coalesce(v_p->>'url', ''))
        ON CONFLICT (vakt, ekstern_id) DO UPDATE SET
            tittel = EXCLUDED.tittel,
            tekst = CASE
                WHEN p_vakt <> 'innsyn' THEN EXCLUDED.tekst
                WHEN strpos(public.vaktpost.tekst, EXCLUDED.tekst) > 0
                    THEN public.vaktpost.tekst
                ELSE left(public.vaktpost.tekst || ' · ' || EXCLUDED.tekst,
                          4000) END,
            part = EXCLUDED.part, sted = EXCLUDED.sted,
            naering = EXCLUDED.naering, frist = EXCLUDED.frist,
            url = EXCLUDED.url, hentet = now()
        RETURNING (xmax = 0) INTO v_ny;
        IF v_ny THEN v_n := v_n + 1; END IF;
    END LOOP;
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION vakt_sokeord(TEXT, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_kilde_nokkel(TEXT) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION vakt_sokeord(TEXT, INT)
            TO disponit_domener;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION vakt_sokeord(TEXT, INT) TO disponit;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles
                WHERE rolname = 'disponit_plan_arbeider') THEN
        GRANT EXECUTE ON FUNCTION vakt_kilde_nokkel(TEXT)
            TO disponit_plan_arbeider;
        GRANT EXECUTE ON FUNCTION vakt_ta_imot(TEXT, JSONB)
            TO disponit_plan_arbeider;
        GRANT EXECUTE ON FUNCTION vakt_kilde_bokfor(TEXT, TEXT, INT)
            TO disponit_plan_arbeider;
    END IF;
END $$;

RESET ROLE;

INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('anbudsvakt', false, false, '', 'migrasjon:262'),
       ('innsynsvakt', false, false, '', 'migrasjon:262')
ON CONFLICT (nokkel) DO NOTHING;
