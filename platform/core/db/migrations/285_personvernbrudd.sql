-- 285 — PERSONVERNBRUDD: 72 timer til Datatilsynet.
--
-- Eier 25/12/2026: «Personvernbrudd (72 timer)» — har firmaet mistet
-- eller sendt personopplysninger feil, skal det meldes til Datatilsynet
-- uten ugrunnet opphold og senest 72 timer etter at firmaet fikk vite
-- det (personvernforordningen art. 33), med mindre bruddet neppe
-- medfører risiko for de det gjelder. ALLE brudd skal dokumenteres,
-- også de som ikke meldes (art. 33 nr. 5).
--
-- En egen fane på Personvern-siden (279). M-30 (099) er registeret over
-- FORESPØRSLER og har ingen plass til brudd; dette er en liten tabell ved
-- siden av.
--
--   personvernbrudd   hva som skjedde, når firmaet fikk vite det, og hva
--                     de kom fram til: meldt, eller vurdert som ikke
--                     meldepliktig — med begrunnelsen.
--
-- FRISTEN REGNES AV BASEN: 72 timer fra `oppdaget_ts`. Varselet er en
-- vanlig frist i Frister (M-21), lagt inn av API-et.

CREATE TABLE personvernbrudd (
    tenant        TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    brudd_id      UUID NOT NULL,
    oppdaget_ts   TIMESTAMPTZ NOT NULL,
    frist_ts      TIMESTAMPTZ NOT NULL,
    hva           TEXT NOT NULL CHECK (hva ~ '[^[:space:]]'
                                       AND length(hva) <= 2000),
    berorte       TEXT NOT NULL DEFAULT '' CHECK (length(berorte) <= 500),
    status        TEXT NOT NULL DEFAULT 'apen'
                  CHECK (status IN ('apen', 'meldt', 'ikke_meldepliktig')),
    -- Hva firmaet kom fram til, og hva de gjorde. Påkrevd for å lukke.
    begrunnelse   TEXT CHECK (begrunnelse IS NULL
                              OR (begrunnelse ~ '[^[:space:]]'
                                  AND length(begrunnelse) <= 2000)),
    avgjort_ts    TIMESTAMPTZ,
    avgjort_av    TEXT,
    opprettet     TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av  TEXT NOT NULL,
    CONSTRAINT personvernbrudd_pk PRIMARY KEY (tenant, brudd_id),
    CONSTRAINT personvernbrudd_frist CHECK (
        frist_ts = oppdaget_ts + interval '72 hours'),
    -- Et brudd lukkes ikke uten en begrunnelse — og er ikke lukket uten.
    CONSTRAINT personvernbrudd_avgjort_hel CHECK (
        (status = 'apen') = (begrunnelse IS NULL)
        AND (status = 'apen') = (avgjort_ts IS NULL)
        AND (status = 'apen') = (avgjort_av IS NULL))
);
CREATE INDEX personvernbrudd_apne
    ON personvernbrudd (tenant, status, frist_ts);

ALTER TABLE personvernbrudd ENABLE ROW LEVEL SECURITY;
ALTER TABLE personvernbrudd FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON personvernbrudd
    USING (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));
REVOKE ALL ON TABLE personvernbrudd FROM PUBLIC;
-- Et brudd er dokumentasjon: det skrives og avgjøres, og slettes aldri.
GRANT SELECT, INSERT, UPDATE ON TABLE personvernbrudd
    TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION personvernbrudd_liste(p_tenant TEXT)
RETURNS TABLE(brudd_id UUID, oppdaget_ts TIMESTAMPTZ, frist_ts TIMESTAMPTZ,
              hva TEXT, berorte TEXT, status TEXT, begrunnelse TEXT,
              avgjort_ts TIMESTAMPTZ, timer_til_frist INT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'personvernbrudd_liste');
    RETURN QUERY
    SELECT b.brudd_id, b.oppdaget_ts, b.frist_ts, b.hva, b.berorte,
           b.status, b.begrunnelse, b.avgjort_ts,
           -- Regnet HER: flaten trekker ikke to tidspunkter fra
           -- hverandre. Avrundet NED — «1 time igjen» skal ikke bety
           -- ti minutter.
           CASE WHEN b.status = 'apen'
                THEN floor(extract(epoch FROM (b.frist_ts - now()))
                           / 3600)::int END
      FROM public.personvernbrudd b WHERE b.tenant = p_tenant
     ORDER BY (b.status <> 'apen'), b.frist_ts, b.brudd_id
     LIMIT 200;
END $$;

-- ET BRUDD ER OPPDAGET. Samme id to ganger er ett trykk for mye. Kan ikke
-- være oppdaget fram i tid, og ikke for mer enn fem år siden. -> ny.
CREATE FUNCTION personvernbrudd_ny(p_tenant TEXT, p_brudd_id UUID,
                                   p_oppdaget TIMESTAMPTZ, p_hva TEXT,
                                   p_berorte TEXT, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'personvernbrudd_ny');
    IF p_oppdaget > now() + interval '5 minutes'
       OR p_oppdaget < now() - interval '5 years' THEN
        RAISE EXCEPTION 'personvernbrudd_ny: tidspunktet (%) er fram i tid'
                        ' eller for gammelt', p_oppdaget
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.personvernbrudd (tenant, brudd_id, oppdaget_ts,
                                        frist_ts, hva, berorte,
                                        opprettet_av)
    VALUES (p_tenant, p_brudd_id, p_oppdaget,
            p_oppdaget + interval '72 hours', btrim(p_hva),
            btrim(coalesce(p_berorte, '')), p_aktor)
    ON CONFLICT (tenant, brudd_id) DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

-- AVGJØR: meldt til Datatilsynet, eller vurdert som ikke meldepliktig —
-- begge med en begrunnelse. -> true, eller false når bruddet ikke er
-- firmaets.
CREATE FUNCTION personvernbrudd_avgjor(p_tenant TEXT, p_brudd_id UUID,
                                       p_status TEXT, p_begrunnelse TEXT,
                                       p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_status TEXT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'personvernbrudd_avgjor');
    IF p_status NOT IN ('meldt', 'ikke_meldepliktig') THEN
        RAISE EXCEPTION 'personvernbrudd_avgjor: ukjent utfall %', p_status
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT b.status INTO v_status FROM public.personvernbrudd b
     WHERE b.tenant = p_tenant AND b.brudd_id = p_brudd_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF v_status <> 'apen' THEN
        RAISE EXCEPTION 'personvernbrudd_avgjor: bruddet er alt avgjort (%)',
                        v_status
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    UPDATE public.personvernbrudd b
       SET status = p_status, begrunnelse = btrim(p_begrunnelse),
           avgjort_ts = now(), avgjort_av = p_aktor
     WHERE b.tenant = p_tenant AND b.brudd_id = p_brudd_id;
    RETURN true;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'personvernbrudd_liste(TEXT)',
        'personvernbrudd_ny(TEXT, UUID, TIMESTAMPTZ, TEXT, TEXT, TEXT)',
        'personvernbrudd_avgjor(TEXT, UUID, TEXT, TEXT, TEXT)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
END $$;

RESET ROLE;
