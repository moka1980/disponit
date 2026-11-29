-- 247 — FIRMA UNDER OPPSTART: stegene fra idé til registrert bedrift.
--
-- Eier 29/11: «jeg har ennå ikke org nr» — og «gjør punktene etter
-- hverandre», punkt 3. Fristvakten begynte der firmaet alt er registrert.
-- Den som ER i oppstarten, har ingen lovpålagte frister ennå, men en
-- rekke ting som må gjøres i riktig rekkefølge: stifte, betale inn
-- kapitalen, registrere, føre aksjeeierbok, vurdere MVA-registrering.
--
-- STEGENE ER PLATTFORMENS (`plattform_oppstartssteg`), redigert av eieren
-- i plattformadmin (eiers ordre 27/11: «alt må betjenes via dashboard»).
-- Hvert steg har en tittel, en hjemmel, noen få setninger om hvordan, en
-- lenke til myndigheten, og hvor mange DAGER etter oppsettet det bør være
-- gjort. Datoen er plattformens anbefaling, ikke en frist i loven — og
-- perioden på fristen sier det.
--
-- HOS FIRMAET blir hvert steg en vanlig M-21-plikt (096): samme varsler,
-- samme ukesbrev, samme kalender, samme «hvem gjør hva». Id-en er avledet
-- av (tenant, steg), så et nytt trykk legger ikke inn noe to ganger.
-- Firmaet kan fjerne et steg som ikke gjelder dem.
--
-- STARTLISTEN er hovedveien slik myndighetene beskriver den. Paragrafene
-- er lest i Lovdata 29/11/2026, og lenkene svarte 200 samme dag.
-- ============================================================

CREATE TABLE plattform_oppstartssteg (
    nokkel       TEXT PRIMARY KEY CHECK (nokkel ~ '^[a-z][a-z0-9_]{2,63}$'),
    tittel       TEXT NOT NULL CHECK (tittel ~ '[^[:space:]]'
                                      AND length(tittel) <= 160),
    hjemmel      TEXT NOT NULL CHECK (hjemmel ~ '[^[:space:]]'
                                      AND length(hjemmel) <= 300),
    -- Tom liste = alle organisasjonsformer (237s form).
    orgformer    TEXT[] NOT NULL DEFAULT '{}'
                 CHECK (array_to_string(orgformer, ',')
                        ~ '^([A-Z]{2,4}(,[A-Z]{2,4})*)?$'),
    -- Hvor mange dager etter oppsettet steget bør være gjort.
    dager        INT NOT NULL CHECK (dager BETWEEN 1 AND 365),
    steg         TEXT[] NOT NULL DEFAULT '{}'
                 CHECK (cardinality(steg) <= 8
                        AND array_position(steg, NULL) IS NULL
                        AND length(array_to_string(steg, '')) <= 2400),
    skjema_navn  TEXT NOT NULL CHECK (skjema_navn ~ '[^[:space:]]'
                                      AND length(skjema_navn) <= 80),
    skjema_url   TEXT NOT NULL CHECK (skjema_url ~ '^https://[^[:space:]]+$'
                                      AND length(skjema_url) <= 500),
    aktiv        BOOLEAN NOT NULL DEFAULT true,
    endret       TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av    TEXT NOT NULL CHECK (endret_av ~ '[^[:space:]]')
);

REVOKE ALL ON TABLE plattform_oppstartssteg FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE plattform_oppstartssteg
    TO disponit_plattform_eier;

ALTER TABLE firma_pliktprofil
    ADD COLUMN oppstart BOOLEAN NOT NULL DEFAULT false;

INSERT INTO plattform_oppstartssteg (nokkel, tittel, hjemmel, orgformer,
                                     dager, steg, skjema_navn, skjema_url,
                                     endret_av)
SELECT v.nokkel, v.tittel, v.hjemmel, v.orgformer::TEXT[], v.dager, v.steg,
       v.skjema_navn, v.skjema_url, 'migrasjon:247'
  FROM (VALUES
 ('stiftelse', 'Stift selskapet: stiftelsesdokument og vedtekter',
  'Aksjeloven § 2-1', '{AS}', 7, ARRAY[
    'Bestem hvem som eier, hvem som sitter i styret, og hva selskapet skal drive med.',
    'Skriv stiftelsesdokument og vedtekter.',
    'Alle stifterne signerer.'],
  'Altinn: aksjeselskap',
  'https://info.altinn.no/starte-og-drive/starte/valg-av-organisasjonsform/aksjeselskap/'),
 ('aksjekapital', 'Betal inn aksjekapitalen',
  'Aksjeloven § 3-1', '{AS}', 14, ARRAY[
    'Opprett en bankkonto for selskapet.',
    'Betal inn aksjekapitalen på kontoen.',
    'Få bekreftet at kapitalen er innbetalt. Bekreftelsen trengs når selskapet registreres.'],
  'Altinn: aksjeselskap',
  'https://info.altinn.no/starte-og-drive/starte/valg-av-organisasjonsform/aksjeselskap/'),
 ('registrering', 'Registrer bedriften i Brønnøysundregistrene',
  'Aksjeloven § 2-18 for aksjeselskap', '{}', 21, ARRAY[
    'Fyll ut Samordnet registermelding i Altinn.',
    'Legg ved det registeret ber om. For et aksjeselskap er det stiftelsesdokumentet, vedtektene og bekreftelsen på aksjekapitalen.',
    'Når bedriften er registrert, får dere org.nr. Legg det inn under «Endre» nederst på Frister-siden.'],
  'Altinn: registrering',
  'https://info.altinn.no/starte-og-drive/starte/registrering/'),
 ('aksjeeierbok', 'Opprett aksjeeierbok',
  'Aksjeloven § 4-5', '{AS}', 30, ARRAY[
    'Før opp hver aksjeeier med navn, adresse og antall aksjer.',
    'Hold boken oppdatert hver gang aksjer skifter eier.'],
  'Brønnøysundregistrene: aksjeselskap',
  'https://www.brreg.no/aksjeselskap/'),
 ('regnskap', 'Velg regnskapssystem eller regnskapsfører',
  'Bokføringsloven § 2', '{}', 30, ARRAY[
    'Bestem om dere fører regnskapet selv eller bruker regnskapsfører.',
    'Ta vare på alle bilag fra første dag, også utgifter fra før bedriften ble registrert.',
    'Bruker dere regnskapsfører, inviter henne hit med rollen «regnskapsfører».'],
  'Skatteetaten: starte og drive',
  'https://www.skatteetaten.no/bedrift-og-organisasjon/starte-og-drive/'),
 ('ansettelse', 'Skal dere ansette? Gjør dette først',
  'Yrkesskadeforsikringsloven § 3', '{}', 45, ARRAY[
    'Skriv arbeidsavtale før den ansatte begynner.',
    'Tegn yrkesskadeforsikring før første arbeidsdag.',
    'Kryss av for «Har ansatte» under «Endre» nederst på Frister-siden, så får dere fristene som gjelder arbeidsgivere.',
    'Skal dere ikke ansette, fjerner dere dette steget.'],
  'Altinn: ansettelse',
  'https://info.altinn.no/starte-og-drive/arbeidsforhold/ansettelse/'),
 ('mva_grense', 'Sjekk om omsetningen har passert 50 000 kroner',
  'Merverdiavgiftsloven § 2-1', '{}', 60, ARRAY[
    'Legg sammen omsetningen de siste tolv månedene.',
    'Har den passert 50 000 kroner, skal bedriften registreres i Merverdiavgiftsregisteret.',
    'Kryss så av for «MVA-registrert» under «Endre» nederst på Frister-siden, så får dere MVA-fristene.'],
  'Skatteetaten: registrere i Merverdiavgiftsregisteret',
  'https://www.skatteetaten.no/bedrift-og-organisasjon/avgifter/mva/registrere-endre-slette/')
  ) AS v (nokkel, tittel, hjemmel, orgformer, dager, steg, skjema_navn,
          skjema_url);

SET LOCAL ROLE disponit_plattform_eier;

-- Åpen for lesing, som katalogen: plattformens egen tekst om offentlige
-- regler.
CREATE FUNCTION plattform_oppstartssteg_les()
RETURNS TABLE(nokkel TEXT, tittel TEXT, hjemmel TEXT, orgformer TEXT[],
              dager INT, steg TEXT[], skjema_navn TEXT, skjema_url TEXT,
              aktiv BOOLEAN)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT s.nokkel, s.tittel, s.hjemmel, s.orgformer, s.dager, s.steg,
           s.skjema_navn, s.skjema_url, s.aktiv
      FROM public.plattform_oppstartssteg s
     ORDER BY s.dager, s.nokkel
$$;

CREATE FUNCTION plattform_oppstartssteg_sett(
        p_bruker_id TEXT, p_nokkel TEXT, p_tittel TEXT, p_hjemmel TEXT,
        p_orgformer TEXT[], p_dager INT, p_steg TEXT[], p_skjema_navn TEXT,
        p_skjema_url TEXT, p_aktiv BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_steg TEXT[];
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_oppstartssteg_sett');
    SELECT coalesce(array_agg(btrim(s.steg) ORDER BY s.nr), '{}')
      INTO v_steg
      FROM unnest(coalesce(p_steg, '{}')) WITH ORDINALITY AS s (steg, nr)
     WHERE btrim(coalesce(s.steg, '')) <> '';
    IF EXISTS (SELECT 1 FROM unnest(v_steg) AS x (steg)
                WHERE length(x.steg) > 300) THEN
        RAISE EXCEPTION 'plattform_oppstartssteg_sett: et steg er for langt'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.plattform_oppstartssteg
        (nokkel, tittel, hjemmel, orgformer, dager, steg, skjema_navn,
         skjema_url, aktiv, endret, endret_av)
    VALUES (p_nokkel, btrim(p_tittel), btrim(p_hjemmel),
            coalesce(p_orgformer, '{}'), p_dager, v_steg,
            btrim(p_skjema_navn), btrim(p_skjema_url),
            coalesce(p_aktiv, true), now(), 'bruker:' || p_bruker_id)
    ON CONFLICT (nokkel) DO UPDATE SET
        tittel = EXCLUDED.tittel, hjemmel = EXCLUDED.hjemmel,
        orgformer = EXCLUDED.orgformer, dager = EXCLUDED.dager,
        steg = EXCLUDED.steg, skjema_navn = EXCLUDED.skjema_navn,
        skjema_url = EXCLUDED.skjema_url, aktiv = EXCLUDED.aktiv,
        endret = EXCLUDED.endret, endret_av = EXCLUDED.endret_av;
END $$;

CREATE FUNCTION lovfrister_oppstart_id(p_tenant TEXT, p_nokkel TEXT)
RETURNS UUID LANGUAGE sql STABLE
SET search_path = pg_catalog AS $$
    SELECT md5('disponit:oppstart:' || p_tenant || '|' || p_nokkel)::uuid
$$;

-- Stegene inn hos firmaet. Kalles når kunden krysser av for «under
-- oppstart». Et steg som alt står (også lukket eller fjernet), røres ikke.
CREATE FUNCTION lovfrister_oppstart(p_tenant TEXT, p_eier TEXT,
                                    p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_form TEXT; v_idag DATE; v_ny BOOLEAN; v_n INT := 0; r RECORD;
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'lovfrister_oppstart: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT p.orgform INTO v_form
      FROM public.firma_pliktprofil p WHERE p.tenant = p_tenant;
    IF NOT FOUND THEN
        RETURN 0;
    END IF;
    UPDATE public.firma_pliktprofil SET oppstart = true
     WHERE tenant = p_tenant;
    v_idag := (now() AT TIME ZONE 'Europe/Oslo')::date;
    FOR r IN
        SELECT s.nokkel, s.tittel, s.hjemmel, s.skjema_url, s.dager
          FROM public.plattform_oppstartssteg s
         WHERE s.aktiv
           AND (cardinality(s.orgformer) = 0 OR v_form = ANY (s.orgformer))
         ORDER BY s.dager, s.nokkel
    LOOP
        BEGIN
            v_ny := public.m21_registrer_plikt(
                p_tenant, public.lovfrister_oppstart_id(p_tenant, r.nokkel),
                left(r.tittel, 200), p_eier,
                left(r.hjemmel || ' — ' || r.skjema_url, 500),
                ((v_idag + r.dager) + time '23:59') AT TIME ZONE 'Europe/Oslo',
                'engang', NULL, p_aktor);
        EXCEPTION WHEN unique_violation THEN
            -- Står fra før (med en annen dato, eller eieren har rettet
            -- teksten). Det røres ikke.
            v_ny := false;
        END;
        IF v_ny THEN
            v_n := v_n + 1;
        END IF;
    END LOOP;
    RETURN v_n;
END $$;

-- Kunden slår av «under oppstart» (hun har fått org.nr.). Stegene som står,
-- blir stående — de er hennes å levere eller fjerne.
CREATE FUNCTION lovfrister_oppstart_av(p_tenant TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'lovfrister_oppstart_av: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    UPDATE public.firma_pliktprofil SET oppstart = false
     WHERE tenant = p_tenant AND oppstart;
END $$;

CREATE FUNCTION firma_oppstart_les(p_tenant TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'firma_oppstart_les: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN coalesce((SELECT p.oppstart FROM public.firma_pliktprofil p
                      WHERE p.tenant = p_tenant), false);
END $$;

REVOKE ALL ON FUNCTION plattform_oppstartssteg_les() FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_oppstartssteg_sett(TEXT, TEXT, TEXT, TEXT,
    TEXT[], INT, TEXT[], TEXT, TEXT, BOOLEAN) FROM PUBLIC;
REVOKE ALL ON FUNCTION lovfrister_oppstart_id(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION lovfrister_oppstart(TEXT, TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION lovfrister_oppstart_av(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION firma_oppstart_les(TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION plattform_oppstartssteg_les() TO disponit;
GRANT EXECUTE ON FUNCTION plattform_oppstartssteg_sett(TEXT, TEXT, TEXT, TEXT,
    TEXT[], INT, TEXT[], TEXT, TEXT, BOOLEAN) TO disponit;
GRANT EXECUTE ON FUNCTION lovfrister_oppstart_id(TEXT, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION lovfrister_oppstart(TEXT, TEXT, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION lovfrister_oppstart_av(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION firma_oppstart_les(TEXT) TO disponit;

RESET ROLE;
