-- 286 — MØTER OG REFERAT for firmaene med den enkle menyen.
--
-- Eier 25/12/2026: «Møter og referat» — skriv et kort referat med hvem
-- som skal gjøre hva innen når. Oppgavene får varsel under Frister.
--
-- HVORFOR IKKE M-7 (møteoperasjon): den krever grenser og en
-- sikkerhetsterskel satt opp før noe kan registreres, og er bygget for
-- referater som utledes maskinelt. Et lite firma vil skrive tre linjer
-- etter mandagsmøtet. Den modulen står urørt; dette er en egen, enkel
-- tjeneste.
--
-- HVA DEN ER:
--   motereferat   møtet: dato, hva det gjaldt, hvem som var med, referatet
--   moteoppgave   «hvem gjør hva innen når» — og når det ble gjort
--
-- Varslene er vanlige frister i Frister (M-21), én per oppgave med frist,
-- lagt inn av API-et (`api/moter.py`). Ingen ny sveip.

CREATE TABLE motereferat (
    tenant        TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    mote_id       UUID NOT NULL,
    dato          DATE NOT NULL,
    tittel        TEXT NOT NULL CHECK (tittel ~ '[^[:space:]]'
                                       AND length(tittel) <= 200),
    deltakere     TEXT NOT NULL DEFAULT '' CHECK (length(deltakere) <= 500),
    referat       TEXT NOT NULL DEFAULT '' CHECK (length(referat) <= 8000),
    opprettet     TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av  TEXT NOT NULL,
    CONSTRAINT motereferat_pk PRIMARY KEY (tenant, mote_id)
);
CREATE INDEX motereferat_dato ON motereferat (tenant, dato DESC);

CREATE TABLE moteoppgave (
    tenant       TEXT NOT NULL,
    mote_id      UUID NOT NULL,
    nr           INT NOT NULL CHECK (nr BETWEEN 1 AND 50),
    hva          TEXT NOT NULL CHECK (hva ~ '[^[:space:]]'
                                      AND length(hva) <= 300),
    hvem         TEXT NOT NULL DEFAULT '' CHECK (length(hvem) <= 120),
    frist        DATE,
    ferdig_dato  DATE,
    ferdig_av    TEXT,
    CONSTRAINT moteoppgave_pk PRIMARY KEY (tenant, mote_id, nr),
    CONSTRAINT moteoppgave_fk FOREIGN KEY (tenant, mote_id)
        REFERENCES motereferat (tenant, mote_id) ON DELETE CASCADE,
    CONSTRAINT moteoppgave_ferdig_hel CHECK (
        (ferdig_dato IS NULL) = (ferdig_av IS NULL))
);
CREATE INDEX moteoppgave_apne
    ON moteoppgave (tenant, frist) WHERE ferdig_dato IS NULL;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['motereferat', 'moteoppgave']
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
-- Et referat er skrevet når det er skrevet: det endres og slettes ikke.
GRANT SELECT, INSERT ON TABLE motereferat TO disponit_m37_claimer;
GRANT SELECT, INSERT, UPDATE ON TABLE moteoppgave TO disponit_m37_claimer;

SET LOCAL ROLE disponit_m37_claimer;

CREATE FUNCTION moter_liste(p_tenant TEXT, p_grense INT)
RETURNS TABLE(mote_id UUID, dato DATE, tittel TEXT, deltakere TEXT,
              referat TEXT, oppgaver JSONB)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_idag DATE := (now() AT TIME ZONE 'Europe/Oslo')::date;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'moter_liste');
    RETURN QUERY
    SELECT m.mote_id, m.dato, m.tittel, m.deltakere, m.referat,
           coalesce((SELECT jsonb_agg(jsonb_build_object(
                         'nr', o.nr, 'hva', o.hva, 'hvem', o.hvem,
                         'frist', o.frist, 'ferdig_dato', o.ferdig_dato,
                         -- Regnet HER: flaten trekker ikke to datoer fra
                         -- hverandre.
                         'dogn_til_frist',
                             CASE WHEN o.ferdig_dato IS NULL
                                       AND o.frist IS NOT NULL
                                  THEN (o.frist - v_idag) END)
                         ORDER BY o.nr)
                       FROM public.moteoppgave o
                      WHERE o.tenant = m.tenant
                        AND o.mote_id = m.mote_id), '[]'::jsonb)
      FROM public.motereferat m WHERE m.tenant = p_tenant
     ORDER BY m.dato DESC, m.opprettet DESC, m.mote_id
     LIMIT greatest(least(coalesce(p_grense, 100), 300), 1);
END $$;

-- ET REFERAT med oppgavene i ett kall. `p_oppgaver` er API-ets liste:
-- [{hva, hvem, frist|null}], i rekkefølge. Samme id to ganger er ett
-- trykk for mye, ikke to referater. -> ny.
CREATE FUNCTION moter_ny(p_tenant TEXT, p_mote_id UUID, p_dato DATE,
                         p_tittel TEXT, p_deltakere TEXT, p_referat TEXT,
                         p_oppgaver JSONB, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT; v_i INT := 0; v_o JSONB;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'moter_ny');
    IF jsonb_typeof(coalesce(p_oppgaver, '[]')) <> 'array'
       OR jsonb_array_length(coalesce(p_oppgaver, '[]')) > 50 THEN
        RAISE EXCEPTION 'moter_ny: et referat har høyst 50 oppgaver'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_dato > (now() AT TIME ZONE 'Europe/Oslo')::date + 1 THEN
        RAISE EXCEPTION 'moter_ny: møtedatoen ligger fram i tid'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM pg_advisory_xact_lock(727000286, hashtext(p_tenant));
    IF (SELECT count(*) FROM public.motereferat m
         WHERE m.tenant = p_tenant) >= 5000 THEN
        RAISE EXCEPTION 'moter_ny: lista er full (5000)'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.motereferat (tenant, mote_id, dato, tittel,
                                    deltakere, referat, opprettet_av)
    VALUES (p_tenant, p_mote_id, p_dato, btrim(p_tittel),
            btrim(coalesce(p_deltakere, '')), coalesce(p_referat, ''),
            p_aktor)
    ON CONFLICT (tenant, mote_id) DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    IF v_n = 0 THEN
        RETURN false;
    END IF;
    FOR v_o IN SELECT * FROM jsonb_array_elements(coalesce(p_oppgaver,
                                                           '[]')) LOOP
        v_i := v_i + 1;
        INSERT INTO public.moteoppgave (tenant, mote_id, nr, hva, hvem,
                                        frist)
        VALUES (p_tenant, p_mote_id, v_i, btrim(v_o ->> 'hva'),
                btrim(coalesce(v_o ->> 'hvem', '')),
                nullif(v_o ->> 'frist', '')::date);
    END LOOP;
    RETURN true;
END $$;

-- EN OPPGAVE ER GJORT — eller likevel ikke. -> true, eller false når
-- oppgaven ikke finnes hos firmaet.
CREATE FUNCTION moter_oppgave(p_tenant TEXT, p_mote_id UUID, p_nr INT,
                              p_ferdig BOOLEAN, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'moter_oppgave');
    UPDATE public.moteoppgave o
       SET ferdig_dato = CASE WHEN p_ferdig
                              THEN (now() AT TIME ZONE 'Europe/Oslo')::date
                         END,
           ferdig_av = CASE WHEN p_ferdig THEN p_aktor END
     WHERE o.tenant = p_tenant AND o.mote_id = p_mote_id AND o.nr = p_nr;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'moter_liste(TEXT, INT)',
        'moter_ny(TEXT, UUID, DATE, TEXT, TEXT, TEXT, JSONB, TEXT)',
        'moter_oppgave(TEXT, UUID, INT, BOOLEAN, TEXT)']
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
VALUES ('moter', false, false, '', 'migrasjon:286')
ON CONFLICT (nokkel) DO NOTHING;
