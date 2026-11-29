-- 242 — PLIKTER ETTER BRANSJE OG ANSATTE.
--
-- Eier 29/11: «gjør punktene etter hverandre» — punkt 1. Fristvakten ga
-- alle firmaer de samme fristene (MVA, a-melding, årsregnskap): omtrent
-- det myndighetenes egne kalendere viser. Det kunden IKKE finner selv, er
-- pliktene som følger av at hun har ansatte, eller av bransjen hun er i.
--
-- TO TING:
--
-- * NÆRINGSKODEN. Enhetsregisteret gir den i samme oppslag som
--   organisasjonsformen. Den lagres på firmaets pliktprofil, og en mal i
--   katalogen kan gjelde bare for bestemte koder — som PREFIKS: «43»
--   treffer 43.210, «56.1» treffer 56.101. Tom liste = alle bransjer.
--   En mal med koder gjelder ikke et firma uten kjent næringskode: vi
--   gjetter ikke på bransjen.
--
-- * ÅTTE NYE PLIKTER i startkatalogen. De fleste har INGEN dato i loven
--   — plikten er løpende (forsikringen skal være gyldig, listen skal
--   føres). Datoen er derfor en ÅRLIG KONTROLL plattformen har valgt, og
--   perioden sier det. Hjemlene er lest i Lovdata 29/11/2026, og eieren
--   kontrollerer og vedlikeholder dem i plattformadmin.
--
-- NYE DØRER, ingen endrede: 237s dører beholder signaturen sin.
-- ============================================================

ALTER TABLE plattform_pliktmal
    ADD COLUMN naeringskoder TEXT[] NOT NULL DEFAULT '{}'
    CONSTRAINT pliktmal_naeringskoder
    CHECK (array_to_string(naeringskoder, ',')
           ~ '^([0-9]{2}(\.[0-9]{1,3})?(,[0-9]{2}(\.[0-9]{1,3})?)*)?$');

ALTER TABLE firma_pliktprofil
    ADD COLUMN naeringskode TEXT
        CHECK (naeringskode IS NULL
               OR naeringskode ~ '^[0-9]{2}(\.[0-9]{1,3})?$'),
    ADD COLUMN naering_navn TEXT
        CHECK (naering_navn IS NULL OR length(naering_navn) <= 200);

INSERT INTO plattform_pliktmal (nokkel, tittel, myndighet, hjemmel,
                                kilde_url, orgformer, krever_mva,
                                krever_ansatte, naeringskoder, endret_av)
VALUES
 ('yrkesskadeforsikring', 'Kontroller at yrkesskadeforsikringen er gyldig',
  'arbeidstilsynet', 'Yrkesskadeforsikringsloven § 3',
  'https://lovdata.no/lov/1989-06-16-65',
  '{}', false, true, '{}', 'migrasjon:242'),
 ('tjenestepensjon_otp', 'Kontroller tjenestepensjonen (OTP)',
  'annen', 'OTP-loven § 2',
  'https://lovdata.no/lov/2005-12-21-124',
  '{}', false, true, '{}', 'migrasjon:242'),
 ('feriepenger', 'Feriepenger – gjør klar utbetalingen',
  'arbeidstilsynet', 'Ferieloven § 11',
  'https://www.arbeidstilsynet.no/arbeidstid-og-organisering/ferie/feriepenger/',
  '{}', false, true, '{}', 'migrasjon:242'),
 ('hms_gjennomgang', 'Årlig gjennomgang av HMS-arbeidet',
  'arbeidstilsynet', 'Internkontrollforskriften § 5',
  'https://www.arbeidstilsynet.no/hms/internkontroll/',
  '{}', false, true, '{}', 'migrasjon:242'),
 ('hms_kort_bygg', 'Kontroller at HMS-kortene er gyldige',
  'arbeidstilsynet', 'Reglene om HMS-kort på bygge- og anleggsplasser',
  'https://www.arbeidstilsynet.no/hms/hms-kort/',
  '{}', false, false, '{41,42,43}', 'migrasjon:242'),
 ('stoffkartotek', 'Oppdater stoffkartoteket',
  'arbeidstilsynet', 'Forskrift om utførelse av arbeid § 2-1',
  'https://www.arbeidstilsynet.no/risikofylt-arbeid/kjemikalier/stoffkartotek/',
  '{}', false, true, '{41,42,43,45}', 'migrasjon:242'),
 ('personalliste', 'Kontroller at personallisten føres',
  'skatteetaten', 'Bokføringsforskriften § 8-5-6 og § 8-3-4',
  'https://lovdata.no/forskrift/2004-12-01-1558',
  '{}', false, false, '{56,96.02}', 'migrasjon:242'),
 ('ik_mat', 'Årlig gjennomgang av internkontrollen for mat',
  'annen', 'Internkontrollforskriften for næringsmidler § 5',
  'https://www.mattilsynet.no/mat-og-drikke/matservering/internkontroll',
  '{}', false, false, '{56}', 'migrasjon:242')
ON CONFLICT (nokkel) DO NOTHING;

INSERT INTO plattform_pliktfrist (nokkel, periode, frist, endret_av)
SELECT f.nokkel, f.periode, f.frist::date, 'migrasjon:242'
  FROM (VALUES
 ('personalliste', 'Årlig kontroll 2027 (dato valgt av Disponit)', '2027-01-15'),
 ('yrkesskadeforsikring', 'Årlig kontroll 2027 (dato valgt av Disponit)', '2027-01-29'),
 ('tjenestepensjon_otp', 'Årlig kontroll 2027 (dato valgt av Disponit)', '2027-01-29'),
 ('hms_kort_bygg', 'Årlig kontroll 2027 (dato valgt av Disponit)', '2027-02-26'),
 ('hms_gjennomgang', 'Årlig gjennomgang 2027 (dato valgt av Disponit)', '2027-03-31'),
 ('ik_mat', 'Årlig gjennomgang 2027 (dato valgt av Disponit)', '2027-03-31'),
 ('stoffkartotek', 'Årlig kontroll 2027 (dato valgt av Disponit)', '2027-04-30'),
 ('feriepenger', 'Ferieåret 2027 (påminnelse før sommerferien)', '2027-06-01')
  ) AS f (nokkel, periode, frist)
 WHERE EXISTS (SELECT 1 FROM plattform_pliktmal m
                WHERE m.nokkel = f.nokkel AND m.endret_av = 'migrasjon:242')
ON CONFLICT (nokkel, frist) DO NOTHING;

INSERT INTO plattform_pliktveiledning (nokkel, steg, skjema_navn, skjema_url,
                                       endret_av)
SELECT v.nokkel, v.steg, v.skjema_navn, v.skjema_url, 'migrasjon:242'
  FROM (VALUES
 ('yrkesskadeforsikring', ARRAY[
    'Finn forsikringsbeviset og sjekk at forsikringen gjelder ut året.',
    'Sjekk at alle ansatte er dekket, også deltidsansatte og nyansatte.',
    'Ta vare på beviset der dere finner det igjen.'],
  'Lovdata: yrkesskadeforsikringsloven',
  'https://lovdata.no/lov/1989-06-16-65'),
 ('tjenestepensjon_otp', ARRAY[
    'Sjekk om firmaet er over grensene som gir plikt til tjenestepensjon.',
    'Sjekk hos pensjonsleverandøren at alle som skal være med, er meldt inn.',
    'Sjekk at fakturaene fra leverandøren er betalt.'],
  'Lovdata: OTP-loven',
  'https://lovdata.no/lov/2005-12-21-124'),
 ('feriepenger', ARRAY[
    'Regn ut feriepengene av det hver ansatt tjente i fjor.',
    'Avtal med de ansatte når ferien tas.',
    'Betal feriepengene ut siste vanlige lønningsdag før ferien, eller slik dere har avtalt.'],
  'Arbeidstilsynet: feriepenger',
  'https://www.arbeidstilsynet.no/arbeidstid-og-organisering/ferie/feriepenger/'),
 ('hms_gjennomgang', ARRAY[
    'Gå gjennom HMS-rutinene sammen med de ansatte eller verneombudet.',
    'Se på avvik og skader siden sist, og hva som ble gjort.',
    'Skriv ned hva som skal endres, hvem som gjør det og når.'],
  'Arbeidstilsynet: internkontroll',
  'https://www.arbeidstilsynet.no/hms/internkontroll/'),
 ('hms_kort_bygg', ARRAY[
    'Sjekk utløpsdatoen på HMS-kortet til alle som jobber på byggeplass.',
    'Bestill nye kort i god tid før de gamle går ut.',
    'Lever inn kortet til dem som har sluttet.'],
  'Arbeidstilsynet: HMS-kort',
  'https://www.arbeidstilsynet.no/hms/hms-kort/'),
 ('stoffkartotek', ARRAY[
    'Gå gjennom kjemikaliene dere faktisk bruker.',
    'Sjekk at det finnes et oppdatert sikkerhetsdatablad for hvert av dem.',
    'Fjern det dere ikke lenger bruker, og sørg for at de ansatte finner kartoteket.'],
  'Arbeidstilsynet: stoffkartotek',
  'https://www.arbeidstilsynet.no/risikofylt-arbeid/kjemikalier/stoffkartotek/'),
 ('personalliste', ARRAY[
    'Sjekk at alle som jobber, føres inn når de begynner og ut når de går.',
    'Sjekk at listen ligger på arbeidsstedet og kan vises fram ved kontroll.',
    'Sjekk at eldre lister er oppbevart.'],
  'Lovdata: bokføringsforskriften',
  'https://lovdata.no/forskrift/2004-12-01-1558'),
 ('ik_mat', ARRAY[
    'Gå gjennom rutinene for renhold, temperatur og allergener.',
    'Se på avvikene siden sist, og hva som ble gjort.',
    'Skriv ned hva som skal endres, og hvem som gjør det.'],
  'Mattilsynet: internkontroll',
  'https://www.mattilsynet.no/mat-og-drikke/matservering/internkontroll')
  ) AS v (nokkel, steg, skjema_navn, skjema_url)
 WHERE EXISTS (SELECT 1 FROM plattform_pliktmal m
                WHERE m.nokkel = v.nokkel AND m.endret_av = 'migrasjon:242')
ON CONFLICT (nokkel) DO NOTHING;

SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION plattform_pliktnaering()
RETURNS TABLE(nokkel TEXT, naeringskoder TEXT[])
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT m.nokkel, m.naeringskoder FROM public.plattform_pliktmal m
     WHERE cardinality(m.naeringskoder) > 0
     ORDER BY m.nokkel
$$;

-- Endringen stempler malen som endret: nattsveipen (238) skal legge
-- fristene inn hos firmaene malen NÅ gjelder for.
CREATE FUNCTION plattform_pliktnaering_sett(p_bruker_id TEXT, p_nokkel TEXT,
                                            p_koder TEXT[])
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_pliktnaering_sett');
    UPDATE public.plattform_pliktmal
       SET naeringskoder = coalesce(p_koder, '{}'), endret = now(),
           endret_av = 'bruker:' || p_bruker_id
     WHERE nokkel = p_nokkel
       AND naeringskoder IS DISTINCT FROM coalesce(p_koder, '{}');
END $$;

CREATE FUNCTION firma_pliktnaering_les(p_tenant TEXT)
RETURNS TABLE(naeringskode TEXT, naering_navn TEXT)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'firma_pliktnaering_les: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN QUERY
        SELECT p.naeringskode, p.naering_navn
          FROM public.firma_pliktprofil p WHERE p.tenant = p_tenant;
END $$;

CREATE FUNCTION firma_pliktnaering_sett(p_tenant TEXT, p_kode TEXT,
                                        p_navn TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'firma_pliktnaering_sett: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    UPDATE public.firma_pliktprofil
       SET naeringskode = nullif(btrim(coalesce(p_kode, '')), ''),
           naering_navn = CASE WHEN nullif(btrim(coalesce(p_kode, '')), '')
                                    IS NULL THEN NULL
                               ELSE nullif(left(btrim(coalesce(p_navn, '')),
                                                200), '') END
     WHERE tenant = p_tenant;
END $$;

-- REGISTRERINGEN, som 238 — pluss næringskoden i utvalget.
CREATE OR REPLACE FUNCTION lovfrister_registrer(p_tenant TEXT, p_eier TEXT,
                                                p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_p RECORD; v_idag DATE; v_ny BOOLEAN; v_n INT := 0; r RECORD;
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'lovfrister_registrer: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT p.orgform, p.mva, p.ansatte, p.naeringskode INTO v_p
      FROM public.firma_pliktprofil p WHERE p.tenant = p_tenant;
    IF NOT FOUND THEN
        RETURN 0;
    END IF;
    v_idag := (now() AT TIME ZONE 'Europe/Oslo')::date;
    FOR r IN
        SELECT m.nokkel, m.tittel, m.hjemmel, m.kilde_url, f.periode, f.frist
          FROM public.plattform_pliktmal m
          JOIN public.plattform_pliktfrist f ON f.nokkel = m.nokkel
         WHERE m.aktiv
           AND (cardinality(m.orgformer) = 0
                OR v_p.orgform = ANY (m.orgformer))
           AND (NOT m.krever_mva OR v_p.mva)
           AND (NOT m.krever_ansatte OR v_p.ansatte)
           AND (cardinality(m.naeringskoder) = 0
                OR EXISTS (SELECT 1 FROM unnest(m.naeringskoder) AS k (kode)
                            WHERE v_p.naeringskode LIKE k.kode || '%'))
           AND f.frist BETWEEN v_idag AND v_idag + 400
         ORDER BY f.frist, m.nokkel
    LOOP
        BEGIN
            v_ny := public.m21_registrer_plikt(
                p_tenant,
                public.lovfrister_plikt_id(p_tenant, r.nokkel, r.frist),
                left(r.tittel || ' – ' || r.periode, 200), p_eier,
                left(r.hjemmel || ' — ' || r.kilde_url, 500),
                (r.frist + time '23:59') AT TIME ZONE 'Europe/Oslo',
                'engang', NULL, p_aktor);
        EXCEPTION WHEN unique_violation THEN
            v_ny := false;
        END;
        IF v_ny THEN
            v_n := v_n + 1;
        END IF;
    END LOOP;
    UPDATE public.firma_pliktprofil SET synket = now()
     WHERE tenant = p_tenant;
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION plattform_pliktnaering() FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_pliktnaering_sett(TEXT, TEXT, TEXT[])
    FROM PUBLIC;
REVOKE ALL ON FUNCTION firma_pliktnaering_les(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION firma_pliktnaering_sett(TEXT, TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION plattform_pliktnaering() TO disponit;
GRANT EXECUTE ON FUNCTION plattform_pliktnaering_sett(TEXT, TEXT, TEXT[])
    TO disponit;
GRANT EXECUTE ON FUNCTION firma_pliktnaering_les(TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION firma_pliktnaering_sett(TEXT, TEXT, TEXT)
    TO disponit;

RESET ROLE;
