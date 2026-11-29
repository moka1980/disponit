-- 252 — KATALOGEN GÅR TOM FOR DATOER: plattformeieren får vite det.
--
-- Fristene i pliktkatalogen (237) er AVLEST, ikke regnet: hver frist er en
-- rad med en dato, og startkatalogen går til desember 2027. Den dagen den
-- siste MVA-terminen i katalogen er passert, slutter kundene å få
-- MVA-frister — uten at noe feiler og uten at noen merker det.
--
-- NÅ: når en aktiv plikt har under 90 dager igjen til sin SISTE frist i
-- katalogen (eller den alt er passert), får hver plattformeier ett varsel
-- i uka med hvilke plikter det gjelder. Det går gjennom den vanlige
-- varselkøen, i firmaet eieren selv hører til.
--
-- EIES AV `disponit_m37_claimer`, som velkomsten (251): den rollen har
-- varselinnsettingen og medlemskapslesingen. Den får SELECT på katalogen
-- og på `plattformeier` — offentlige regler og en liste over hvem som
-- eier plattformen, ingenting fra noen kunde.
-- ============================================================

GRANT SELECT ON TABLE plattform_pliktmal, plattform_pliktfrist, plattformeier
    TO disponit_m37_claimer;
-- Hvilket firma eieren hører til (189s speil av aktive medlemskap).
GRANT SELECT ON TABLE bruker_tenant TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

-- Pliktene som snart er tomme, som tekst — «Tittel (siste frist DD.MM.ÅÅÅÅ)».
-- Egen funksjon så porten kan måle utvalget uten å sende noe.
CREATE FUNCTION plattform_katalog_snart_tom(p_idag DATE,
                                            p_dager INT DEFAULT 90)
RETURNS TABLE(nokkel TEXT, tittel TEXT, siste_frist DATE)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT m.nokkel, m.tittel, max(f.frist)
      FROM public.plattform_pliktmal m
      JOIN public.plattform_pliktfrist f ON f.nokkel = m.nokkel
     WHERE m.aktiv
     GROUP BY m.nokkel, m.tittel
    HAVING max(f.frist) < p_idag + coalesce(p_dager, 90)
     ORDER BY max(f.frist), m.nokkel
$$;

CREATE FUNCTION plattform_koe_katalogvarsel(p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_lokal TIMESTAMP; v_antall INT;
        v_liste TEXT; e RECORD; v_kanal TEXT; v_rader INT; v_n INT := 0;
BEGIN
    v_lokal := coalesce(p_naa, now()) AT TIME ZONE 'Europe/Oslo';
    IF EXTRACT(HOUR FROM v_lokal) NOT BETWEEN 8 AND 17 THEN
        RETURN 0;
    END IF;
    SELECT count(*),
           string_agg(s.tittel || ' (' || to_char(s.siste_frist, 'DD.MM.YYYY')
                      || ')', ' · ' ORDER BY s.siste_frist, s.nokkel)
      INTO v_antall, v_liste
      FROM public.plattform_katalog_snart_tom(v_lokal::date) s;
    IF v_antall = 0 THEN
        RETURN 0;
    END IF;
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    FOR e IN
        -- Firmaet eieren hører til: det første, så varselet kommer ÉN gang
        -- selv om hun er medlem av flere.
        SELECT pe.bruker_id,
               (SELECT min(bt.tenant) FROM public.bruker_tenant bt
                 WHERE bt.bruker_id = pe.bruker_id
                   AND bt.tenant NOT LIKE '\_%') AS tenant
          FROM public.plattformeier pe
         ORDER BY pe.bruker_id
    LOOP
        CONTINUE WHEN e.tenant IS NULL;
        PERFORM set_config('disponit.tenant', e.tenant, true);
        PERFORM set_config('disponit.aktor', 'katalogvarsel', true);
        PERFORM pg_advisory_xact_lock(
            615774026, hashtext(e.tenant || E'\x1f' || e.bruker_id));
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = e.tenant AND vv.bruker_id = e.bruker_id;
        INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                   ressurs_id, hendelse, tekstnokkel,
                                   parametre, epost_status)
        VALUES (e.tenant, e.bruker_id, 'fristoversikt', 'plikt', 'katalog',
                to_char(v_lokal, 'IYYY-"W"IW'), 'varsel.katalog_tom',
                jsonb_build_object('antall', v_antall,
                                   'liste', left(v_liste, 1500)),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal') = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
            ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_rader = ROW_COUNT;
        v_n := v_n + v_rader;
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION plattform_katalog_snart_tom(DATE, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_koe_katalogvarsel(TIMESTAMPTZ) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION plattform_koe_katalogvarsel(TIMESTAMPTZ)
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION plattform_koe_katalogvarsel(TIMESTAMPTZ)
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION plattform_koe_katalogvarsel(TIMESTAMPTZ)
            TO disponit;
    END IF;
END $$;

RESET ROLE;
