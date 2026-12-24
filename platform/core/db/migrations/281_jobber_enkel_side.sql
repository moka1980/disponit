-- 281 — JOBBER for firmaene med den enkle menyen.
--
-- Eier 25/12/2026, om Prosjekter og kontrakter: «Bygg enkel side». Ingen
-- ny tabell: registeret er M-25 (107), og varslene er vanlige frister i
-- Frister (M-21), lagt inn av API-et (`api/jobber.py`). Samme forhold som
-- Personvern har til M-30 (279).
--
-- TO TING I BASEN:
--
--   1. EN FEIL I 107 RETTES. `m25_sett_betalingsplan` sletter de unådde
--      milepælene og setter inn de nye — men nummererte alltid fra 1. Var
--      milepæl 1 alt nådd (og dermed frosset), traff den nye planen den
--      radens nøkkel, og omskrivingen feilet. Ingen kunne altså endre
--      planen etter første milepæl. Funnet da den enkle siden fikk
--      «Endre milepæler». Døren er ellers ordrett 107s.
--
--   2. Raden i tjenestekatalogen (256) — IKKE klar og ikke i
--      standardpakken. Eieren åpner den selv under Plattform → Tjenester
--      når han har prøvd den.

SET LOCAL ROLE disponit_prosjekt_eier;

CREATE OR REPLACE FUNCTION m25_sett_betalingsplan(
    p_tenant TEXT, p_prosjekt_id UUID, p_milepaeler JSONB, p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_antall INT; v_i INT; v_m JSONB; v_status TEXT; v_forste INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant,
                                       'm25_sett_betalingsplan');
    PERFORM set_config('disponit.aktor', p_aktor, true);
    SELECT p.status INTO v_status FROM public.prosjekt p
     WHERE p.tenant = p_tenant AND p.prosjekt_id = p_prosjekt_id
       FOR UPDATE;
    IF v_status IS NULL THEN
        RAISE EXCEPTION 'm25_sett_betalingsplan: prosjektet finnes ikke'
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_status <> 'aktiv' THEN
        RAISE EXCEPTION 'm25_sett_betalingsplan: prosjektet er %, og en'
            ' betalingsplan på et avsluttet prosjekt er en avtale ingen'
            ' skal handle på', v_status
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF jsonb_typeof(p_milepaeler) <> 'array' THEN
        RAISE EXCEPTION 'm25_sett_betalingsplan: milepælene må være en'
            ' liste' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    v_antall := jsonb_array_length(p_milepaeler);
    IF v_antall = 0 THEN
        RAISE EXCEPTION 'm25_sett_betalingsplan: en betalingsplan uten'
            ' milepæler er ingen plan — og `kontraktsfestet'
            '_betalingsplan` kan da aldri bli sant'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    DELETE FROM public.milepael m
     WHERE m.tenant = p_tenant AND m.prosjekt_id = p_prosjekt_id
       AND m.naadd_ts IS NULL;
    -- 281: DE NYE NUMMERERES ETTER DE NÅDDE. 107 begynte alltid på 1, og
    -- en plan skrevet om etter at milepæl 1 var nådd, traff da den
    -- frosne radens nøkkel (målt 25/12: `unique_violation`, 409 til
    -- brukeren). Uten nådde milepæler er nummereringen som før.
    SELECT coalesce(max(m.milepael_nr), 0) INTO v_forste
      FROM public.milepael m
     WHERE m.tenant = p_tenant AND m.prosjekt_id = p_prosjekt_id;
    FOR v_i IN 0 .. v_antall - 1 LOOP
        v_m := p_milepaeler -> v_i;
        INSERT INTO public.milepael
            (tenant, prosjekt_id, milepael_nr, navn, planlagt_dato,
             belop_ore, opprettet_av)
        VALUES (p_tenant, p_prosjekt_id, v_forste + v_i + 1,
                btrim(v_m ->> 'navn'),
                (v_m ->> 'planlagt_dato')::date,
                (v_m ->> 'belop_ore')::bigint, p_aktor);
    END LOOP;
    PERFORM public.m25_evidens(
        p_tenant, p_prosjekt_id, 'betalingsplan.satt', p_aktor,
        jsonb_build_object('milepaeler', v_antall));
    RETURN v_antall;
END $$;

RESET ROLE;

INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('jobber', false, false, '', 'migrasjon:281')
ON CONFLICT (nokkel) DO NOTHING;
