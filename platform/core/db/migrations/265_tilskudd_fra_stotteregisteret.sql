-- 265 — TILSKUDD FYLLER SEG SELV: Støtteregisteret som kilde.
--
-- Eier 3/12/2026: «Bygg, disse 4 tjenestene skal være 100 % ferdige.»
-- Tilskudd var den eneste vakten uten en kilde: ordningene måtte legges
-- inn for hånd, og fanen sto tom. Støtteregisteret hos
-- Brønnøysundregistrene er åpent og har ordningene som er statsstøtte
-- (`drift/vakter.py`).
--
-- TRE TING ENDRES:
--
-- 1. `vakt_tilskudd_synk` tar imot HELE lista over aktive ordninger.
--    Registerets poster har `sr-` foran nummeret; det eieren har lagt inn
--    selv, har det ikke, og røres aldri herfra.
--
-- 2. En støtteordning er ikke en nyhet som går ut på dato etter 60 dager.
--    Et firma som kommer til i dag, skal se ordningene som er åpne i dag —
--    også den som ble opprettet i fjor. `vakt_match_en` slutter derfor å
--    se på alderen for tilskudd; det er `frist` som tar en ordning ut.
--    (Dette gjaldt også eierens egne ordninger: de forsvant fra nye
--    firmaers treff to måneder etter at de ble lagt ut.)
--
-- 3. Plattformeierens liste viser bare det hun selv har lagt inn. Tre
--    hundre ordninger fra registeret hører ikke hjemme i et skjema.

INSERT INTO vaktkilde (vakt) VALUES ('tilskudd') ON CONFLICT DO NOTHING;

SET LOCAL ROLE disponit_plattform_eier;

CREATE OR REPLACE FUNCTION plattform_vaktposter(p_bruker_id TEXT, p_vakt TEXT)
RETURNS TABLE(ekstern_id TEXT, tittel TEXT, tekst TEXT, part TEXT, sted TEXT,
              naering TEXT, frist TIMESTAMPTZ, url TEXT, synlig BOOLEAN,
              hentet TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id, 'plattform_vaktposter');
    RETURN QUERY
    SELECT v.ekstern_id, v.tittel, v.tekst, v.part, v.sted, v.naering,
           v.frist, v.url, v.synlig, v.hentet
      FROM public.vaktpost v
     WHERE v.vakt = p_vakt AND NOT starts_with(v.ekstern_id, 'sr-')
     ORDER BY v.synlig, v.tittel, v.ekstern_id
     LIMIT 500;
END $$;

-- Eieren kan ikke skrive over eller slette en post fra registeret: neste
-- henting ville uansett lagt den tilbake.
CREATE OR REPLACE FUNCTION plattform_vaktpost_sett(
        p_bruker_id TEXT, p_ekstern_id TEXT, p_tittel TEXT, p_tekst TEXT,
        p_part TEXT, p_sted TEXT, p_naering TEXT, p_frist TIMESTAMPTZ,
        p_url TEXT, p_synlig BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_vaktpost_sett');
    IF starts_with(p_ekstern_id, 'sr-') THEN
        RAISE EXCEPTION 'plattform_vaktpost_sett: % eies av registeret',
                        p_ekstern_id
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    INSERT INTO public.vaktpost (vakt, ekstern_id, tittel, tekst, part, sted,
                                 naering, frist, url, synlig)
    VALUES ('tilskudd', p_ekstern_id, btrim(p_tittel),
            btrim(coalesce(p_tekst, '')), btrim(coalesce(p_part, '')),
            btrim(coalesce(p_sted, '')), btrim(coalesce(p_naering, '')),
            p_frist, btrim(coalesce(p_url, '')), coalesce(p_synlig, false))
    ON CONFLICT (vakt, ekstern_id) DO UPDATE SET
        tittel = EXCLUDED.tittel, tekst = EXCLUDED.tekst,
        part = EXCLUDED.part, sted = EXCLUDED.sted,
        naering = EXCLUDED.naering, frist = EXCLUDED.frist,
        url = EXCLUDED.url, synlig = EXCLUDED.synlig, hentet = now(),
        dato = CASE WHEN EXCLUDED.synlig AND NOT public.vaktpost.synlig
                    THEN CURRENT_DATE ELSE public.vaktpost.dato END;
END $$;

CREATE OR REPLACE FUNCTION plattform_vaktpost_slett(p_bruker_id TEXT,
                                                    p_ekstern_id TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_vaktpost_slett');
    DELETE FROM public.vaktpost
     WHERE vakt = 'tilskudd' AND ekstern_id = p_ekstern_id
       AND NOT starts_with(ekstern_id, 'sr-');
END $$;

RESET ROLE;

SET LOCAL ROLE disponit_m37_claimer;

CREATE OR REPLACE FUNCTION vakt_match_en(p_tenant TEXT, p_vakt TEXT)
RETURNS INT LANGUAGE plpgsql
SET search_path = pg_catalog AS $$
DECLARE v_p RECORD; v_n INT;
BEGIN
    SELECT p.sokeord, p.steder, p.naeringer INTO v_p
      FROM public.vaktprofil p
     WHERE p.tenant = p_tenant AND p.vakt = p_vakt;
    IF NOT FOUND THEN
        RETURN 0;
    END IF;
    INSERT INTO public.vakttreff (tenant, vakt, ekstern_id)
    SELECT p_tenant, p_vakt, v.ekstern_id
      FROM public.vaktpost v
     WHERE v.vakt = p_vakt AND v.synlig
       -- Et anbud, et nytt firma og en journalpost er nyheter. En
       -- støtteordning er åpen til den stenger.
       AND (p_vakt = 'tilskudd' OR v.dato > CURRENT_DATE - 60)
       AND (v.frist IS NULL OR v.frist > now())
       AND public.vakt_passer(v_p.sokeord, v_p.steder, v_p.naeringer,
                              v.tittel, v.tekst, v.part, v.sted, v.naering)
     ORDER BY v.dato DESC, v.ekstern_id
     LIMIT 200
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n;
END $$;

-- HELE LISTA fra registeret. -> antall NYE ordninger.
--
-- Det som ikke står i lista, er ikke lenger en aktiv ordning og tas ut —
-- MED ÉN SPERRE: er lista under halvparten av det vi har, ser det ut som
-- en feil hos kilden, ikke som at halve registeret ble lagt ned. Da tas
-- ingenting ut; de som virkelig er utløpt, faller uansett ut av nye
-- treff på `frist`.
--
-- `dato` settes bare første gang: det er den som sier når ordningen var
-- ny, og en rettelse i registeret gjør den ikke ny igjen.
CREATE FUNCTION vakt_tilskudd_synk(p_poster JSONB)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_p JSONB; v_n INT := 0; v_ny BOOLEAN; v_har INT; v_faar INT;
BEGIN
    IF jsonb_typeof(coalesce(p_poster, '[]')) <> 'array' THEN
        RAISE EXCEPTION 'vakt_tilskudd_synk: venter en liste'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR v_p IN SELECT * FROM jsonb_array_elements(coalesce(p_poster, '[]'))
    LOOP
        IF NOT starts_with(coalesce(v_p->>'ekstern_id', ''), 'sr-') THEN
            RAISE EXCEPTION 'vakt_tilskudd_synk: % er ikke fra registeret',
                            v_p->>'ekstern_id'
                USING ERRCODE = 'invalid_parameter_value';
        END IF;
        INSERT INTO public.vaktpost (vakt, ekstern_id, tittel, tekst, part,
                                     sted, naering, dato, frist, url)
        VALUES ('tilskudd', v_p->>'ekstern_id',
                left(btrim(v_p->>'tittel'), 300),
                left(coalesce(v_p->>'tekst', ''), 4000),
                left(coalesce(v_p->>'part', ''), 300),
                left(coalesce(v_p->>'sted', ''), 200),
                left(coalesce(v_p->>'naering', ''), 200),
                coalesce((v_p->>'dato')::date, CURRENT_DATE),
                (v_p->>'frist')::timestamptz,
                coalesce(v_p->>'url', ''))
        ON CONFLICT (vakt, ekstern_id) DO UPDATE SET
            tittel = EXCLUDED.tittel, tekst = EXCLUDED.tekst,
            part = EXCLUDED.part, sted = EXCLUDED.sted,
            naering = EXCLUDED.naering, frist = EXCLUDED.frist,
            url = EXCLUDED.url, synlig = true, hentet = now()
        RETURNING (xmax = 0) INTO v_ny;
        IF v_ny THEN v_n := v_n + 1; END IF;
    END LOOP;
    v_faar := jsonb_array_length(coalesce(p_poster, '[]'));
    SELECT count(*) INTO v_har FROM public.vaktpost v
     WHERE v.vakt = 'tilskudd' AND starts_with(v.ekstern_id, 'sr-');
    IF v_faar > 0 AND v_faar * 2 >= v_har THEN
        DELETE FROM public.vaktpost v
         WHERE v.vakt = 'tilskudd' AND starts_with(v.ekstern_id, 'sr-')
           AND NOT EXISTS (
               SELECT 1 FROM jsonb_array_elements(p_poster) e
                WHERE e->>'ekstern_id' = v.ekstern_id);
    END IF;
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION vakt_tilskudd_synk(JSONB) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION vakt_tilskudd_synk(JSONB)
            TO disponit_domener;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION vakt_tilskudd_synk(JSONB) TO disponit;
    END IF;
END $$;

RESET ROLE;
