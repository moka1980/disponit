-- 284 — ANSATT SLUTTER: motstykket til sjekklista for ny ansatt (283).
--
-- Eier 25/12/2026: «Ansatt slutter» — sjekkliste med frister når noen
-- slutter: sluttoppgjør, sluttattest, nøkler og tilganger, a-meldingen og
-- e-postkontoen. Samme side, samme tabeller: en sjekkliste er en
-- sjekkliste, og `type` sier hvilken.
--
-- `startdato` er datoen lista regnes fra: første arbeidsdag for en som
-- begynner, SISTE arbeidsdag for en som slutter. Kolonnen beholder navnet
-- (283 er i drift); API-et og flaten sier «siste arbeidsdag».
--
-- STEGENE BESTEMMES FORTSATT AV API-ET (`api/ansatte.py`).

ALTER TABLE nyansatt
    ADD COLUMN type TEXT NOT NULL DEFAULT 'start'
        CHECK (type IN ('start', 'slutt'));

SET LOCAL ROLE disponit_m37_claimer;

-- LISTA får `type` som SISTE kolonne: koden fra 283 leser kolonnene på
-- plass, og skal kunne kjøre mot denne basen mens utrullingen pågår.
DROP FUNCTION ansatte_liste(TEXT);
CREATE FUNCTION ansatte_liste(p_tenant TEXT)
RETURNS TABLE(ansatt_id UUID, navn TEXT, stilling TEXT, startdato DATE,
              provetid_mnd INT, status TEXT, steg JSONB, type TEXT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_idag DATE := (now() AT TIME ZONE 'Europe/Oslo')::date;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'ansatte_liste');
    RETURN QUERY
    SELECT a.ansatt_id, a.navn, a.stilling, a.startdato, a.provetid_mnd,
           a.status,
           coalesce((SELECT jsonb_agg(jsonb_build_object(
                         'kode', s.kode, 'frist', s.frist,
                         'ferdig_dato', s.ferdig_dato,
                         'dogn_til_frist',
                             CASE WHEN s.ferdig_dato IS NULL
                                  THEN (s.frist - v_idag) END)
                         ORDER BY s.rekkefolge)
                       FROM public.nyansatt_steg s
                      WHERE s.tenant = a.tenant
                        AND s.ansatt_id = a.ansatt_id), '[]'::jsonb),
           a.type
      FROM public.nyansatt a WHERE a.tenant = p_tenant
     ORDER BY (a.status <> 'aktiv'), a.startdato DESC, a.navn
     LIMIT 300;
END $$;

-- EN SOM SLUTTER, med sjekklista i ett kall. Samme form som `ansatte_ny`
-- (283), som står urørt. `p_sluttdato` er siste arbeidsdag. -> ny.
CREATE FUNCTION ansatte_slutt_ny(p_tenant TEXT, p_ansatt_id UUID,
                                 p_navn TEXT, p_stilling TEXT,
                                 p_sluttdato DATE, p_steg JSONB,
                                 p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT; v_i INT := 0; v_s JSONB;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'ansatte_slutt_ny');
    IF jsonb_typeof(coalesce(p_steg, '[]')) <> 'array'
       OR jsonb_array_length(coalesce(p_steg, '[]')) NOT BETWEEN 1 AND 50
    THEN
        RAISE EXCEPTION 'ansatte_slutt_ny: sjekklista har 1–50 steg'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM pg_advisory_xact_lock(727000283, hashtext(p_tenant));
    IF (SELECT count(*) FROM public.nyansatt a
         WHERE a.tenant = p_tenant) >= 2000 THEN
        RAISE EXCEPTION 'ansatte_slutt_ny: lista er full (2000)'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.nyansatt (tenant, ansatt_id, navn, stilling,
                                 startdato, provetid_mnd, type,
                                 opprettet_av)
    VALUES (p_tenant, p_ansatt_id, btrim(p_navn),
            btrim(coalesce(p_stilling, '')), p_sluttdato, 0, 'slutt',
            p_aktor)
    ON CONFLICT (tenant, ansatt_id) DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    IF v_n = 0 THEN
        RETURN false;
    END IF;
    FOR v_s IN SELECT * FROM jsonb_array_elements(p_steg) LOOP
        v_i := v_i + 1;
        INSERT INTO public.nyansatt_steg (tenant, ansatt_id, kode,
                                          rekkefolge, frist)
        VALUES (p_tenant, p_ansatt_id, v_s ->> 'kode', v_i,
                (v_s ->> 'frist')::date);
    END LOOP;
    RETURN true;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'ansatte_liste(TEXT)',
        'ansatte_slutt_ny(TEXT, UUID, TEXT, TEXT, DATE, JSONB, TEXT)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
END $$;

RESET ROLE;
