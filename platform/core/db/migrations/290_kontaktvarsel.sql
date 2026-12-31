-- 290 — EN NY HENVENDELSE: plattformeieren får vite det.
--
-- Kontaktskjemaet (289) lagrer meldingen, men eieren så den bare når han
-- åpnet fanen «Henvendelser». Eier 30/12: «fiks varsel også».
--
-- NÅ: hver plattformeier får ETT varsel per melding som ikke er behandlet,
-- gjennom den vanlige varselkøen (innboksen i Disponit og e-post), i
-- firmaet eieren selv hører til. Varselet sier hvem som skrev — ikke hva:
-- selve meldingen leses i plattformadmin.
--
-- SAMME FORM SOM 252 (katalogvarselet): døra eies av
-- `disponit_m37_claimer`, som har varselinnsettingen og
-- medlemskapslesingen, og kalles av sveipen hvert femte minutt
-- (`drift/evidensreaper.py`). Runtime når den ikke når timerrollen finnes.
-- Én gang per melding holdes av varselets egen nøkkel
-- (tenant, bruker, art, ressurs, hendelse): ressursen er meldingens id.
-- Bare meldinger fra de siste sju døgnene tas med, så en gammel melding
-- som åpnes igjen ikke varsles på nytt lenge etterpå.
-- ============================================================

GRANT SELECT ON TABLE plattform_kontaktmelding TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION plattform_koe_kontaktvarsel()
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; e RECORD; k RECORD; v_kanal TEXT;
        v_rader INT; v_n INT := 0;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.plattform_kontaktmelding m
                    WHERE m.behandlet IS NULL
                      AND m.mottatt > now() - interval '7 days') THEN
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
        PERFORM set_config('disponit.aktor', 'kontaktvarsel', true);
        PERFORM pg_advisory_xact_lock(
            615774026, hashtext(e.tenant || E'\x1f' || e.bruker_id));
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = e.tenant AND vv.bruker_id = e.bruker_id;
        FOR k IN
            SELECT m.melding_id, m.navn, m.firma
              FROM public.plattform_kontaktmelding m
             WHERE m.behandlet IS NULL
               AND m.mottatt > now() - interval '7 days'
             ORDER BY m.mottatt
             LIMIT 50
        LOOP
            INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                       ressurs_id, hendelse, tekstnokkel,
                                       parametre, epost_status)
            VALUES (e.tenant, e.bruker_id, 'fristoversikt', 'plikt',
                    'kontakt:' || k.melding_id::text, '', 'varsel.kontakt',
                    jsonb_build_object(
                        'navn', left(k.navn, 120),
                        'firma', coalesce(left(k.firma, 160), '—')),
                    CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                              = 'kun_portal'
                         THEN 'ikke_aktuelt' ELSE 'koet' END)
                ON CONFLICT DO NOTHING;
            GET DIAGNOSTICS v_rader = ROW_COUNT;
            v_n := v_n + v_rader;
        END LOOP;
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION plattform_koe_kontaktvarsel() FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION plattform_koe_kontaktvarsel()
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION plattform_koe_kontaktvarsel()
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION plattform_koe_kontaktvarsel() TO disponit;
    END IF;
END $$;

RESET ROLE;
