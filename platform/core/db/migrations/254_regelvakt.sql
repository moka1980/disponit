-- 254 — REGELVAKTEN: «dette er nytt for akkurat dere».
--
-- Eier 29/11: «bygg punkt 1 … og 3 også». Kriteriet hans: noe kunden ikke
-- får av en chatbot. En chatbot har gammel kunnskap og sier aldri ifra av
-- seg selv. Når minstelønnen i bygg endres, eller en ny plikt kommer for
-- serveringssteder, skal de firmaene det gjelder — og bare dem — få
-- beskjed.
--
-- ENDRINGENE ER PLATTFORMENS (`plattform_regelendring`), skrevet og
-- publisert av eieren i plattformadmin (eiers ordre 27/11: «alt må
-- betjenes via dashboard»). Hver endring har en tittel, en kort tekst,
-- hva firmaet bør gjøre, når den gjelder fra, kilden — og HVEM den
-- gjelder: organisasjonsform, næringskode (prefiks, som 242), MVA og
-- ansatte. Samme utvalg som pliktkatalogen.
--
-- ET UTKAST VARSLER INGEN. En endring er et utkast til eieren publiserer
-- den. Startlisten under er UTKAST: satsene er lest fra Arbeidstilsynets
-- side om minstelønn 30/11/2026, men et tall som går ut til kunder, skal
-- et menneske ha sett.
--
-- VARSELET GÅR ÉN GANG PER FIRMA (`firma_regelendring_varslet`), til
-- firmaets administratorer, gjennom den vanlige varselkøen. Sveipen eies
-- av `disponit_m37_claimer` (som 251–253) og kalles fra evidensreaperen.
-- ============================================================

-- VARSELENUMET, utvidet additivt (096/098/115-formen).
DO $$
DECLARE r RECORD; def TEXT; ny TEXT := 'regelendring';
BEGIN
    FOR r IN SELECT conname, pg_get_constraintdef(oid) AS def
               FROM pg_constraint
              WHERE conrelid = 'varsel'::regclass
                AND conname = 'varsel_art_chk'
    LOOP
        CONTINUE WHEN r.def LIKE '%''' || ny || '''%';
        EXECUTE format('ALTER TABLE varsel DROP CONSTRAINT %I', r.conname);
        def := regexp_replace(r.def, '\]\)\)\)$',
                              format(', %L::text])))', ny));
        IF def NOT LIKE '%''' || ny || '''%' THEN
            RAISE EXCEPTION '254: kunne ikke utvide % — uventet'
                ' definisjonsform: %', r.conname, r.def;
        END IF;
        EXECUTE 'ALTER TABLE varsel ADD CONSTRAINT '
             || quote_ident(r.conname) || ' ' || def;
    END LOOP;
END $$;

CREATE TABLE plattform_regelendring (
    endring_id    UUID PRIMARY KEY,
    tittel        TEXT NOT NULL CHECK (tittel ~ '[^[:space:]]'
                                       AND length(tittel) <= 160),
    tekst         TEXT NOT NULL CHECK (tekst ~ '[^[:space:]]'
                                       AND length(tekst) <= 1200),
    hva_gjore     TEXT CHECK (hva_gjore IS NULL
                              OR (hva_gjore ~ '[^[:space:]]'
                                  AND length(hva_gjore) <= 600)),
    gjelder_fra   DATE NOT NULL,
    kilde_navn    TEXT NOT NULL CHECK (kilde_navn ~ '[^[:space:]]'
                                       AND length(kilde_navn) <= 80),
    kilde_url     TEXT NOT NULL CHECK (kilde_url ~ '^https://[^[:space:]]+$'
                                       AND length(kilde_url) <= 500),
    orgformer     TEXT[] NOT NULL DEFAULT '{}'
                  CHECK (array_to_string(orgformer, ',')
                         ~ '^([A-Z]{2,4}(,[A-Z]{2,4})*)?$'),
    naeringskoder TEXT[] NOT NULL DEFAULT '{}'
                  CHECK (array_to_string(naeringskoder, ',')
                         ~ '^([0-9]{2}(\.[0-9]{1,3})?(,[0-9]{2}(\.[0-9]{1,3})?)*)?$'),
    krever_mva     BOOLEAN NOT NULL DEFAULT false,
    krever_ansatte BOOLEAN NOT NULL DEFAULT false,
    -- NULL = utkast. Et utkast vises ikke for noen kunde og varsler ingen.
    publisert     TIMESTAMPTZ,
    opprettet     TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret        TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av     TEXT NOT NULL CHECK (endret_av ~ '[^[:space:]]')
);

CREATE TABLE firma_regelendring_varslet (
    tenant     TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    endring_id UUID NOT NULL REFERENCES plattform_regelendring (endring_id)
                   ON DELETE CASCADE,
    varslet    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant, endring_id)
);
ALTER TABLE firma_regelendring_varslet ENABLE ROW LEVEL SECURITY;
ALTER TABLE firma_regelendring_varslet FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON firma_regelendring_varslet
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));

REVOKE ALL ON TABLE plattform_regelendring, firma_regelendring_varslet
    FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE plattform_regelendring
    TO disponit_plattform_eier;
GRANT SELECT ON TABLE plattform_regelendring TO disponit_m37_claimer;
GRANT SELECT, INSERT ON TABLE firma_regelendring_varslet
    TO disponit_m37_claimer;
-- Sveipen leser firmaets pliktprofil med konteksten bundet til firmaet.
GRANT SELECT ON TABLE firma_pliktprofil TO disponit_m37_claimer;

-- STARTLISTEN — UTKAST. Minstelønn (allmenngjorte tariffavtaler) med
-- satser fra 6. november 2026, lest fra Arbeidstilsynet 30/11/2026.
INSERT INTO plattform_regelendring
    (endring_id, tittel, tekst, hva_gjore, gjelder_fra, kilde_navn,
     kilde_url, naeringskoder, krever_ansatte, endret_av)
SELECT md5('disponit:regelendring:start:' || v.nokkel)::uuid, v.tittel,
       v.tekst,
       'Sjekk at alle ansatte har minst denne timelønnen fra datoen over, også innleide og utsendte arbeidstakere. Etterbetal hvis noen har fått for lite.',
       DATE '2026-11-06', 'Arbeidstilsynet: minstelønn',
       'https://www.arbeidstilsynet.no/arbeidsforhold/lonn/minstelonn/',
       v.koder::TEXT[], true, 'migrasjon:254'
  FROM (VALUES
 ('bygg', 'Ny minstelønn i bygg fra 6. november 2026',
  'Minstelønn per time: fagarbeider 276,48 kr, ufaglært med minst ett års bransjeerfaring 260,45 kr, ufaglært uten bransjeerfaring 250,63 kr, under 18 år 169,91 kr.',
  '{41,43}'),
 ('elektro', 'Ny minstelønn i elektro fra 6. november 2026',
  'Minstelønn per time: faglærte som utfører fagarbeid 282,95 kr, andre arbeidstakere 254,27 kr.',
  '{43.21}'),
 ('bil', 'Ny minstelønn i bilbransjen fra 6. november 2026',
  'Minstelønn per time: nyutlært fagarbeider 249,00 kr, fagarbeider etter ett års praksis 257,00 kr, hjelpearbeider over 18 år 223,50 kr, hjelpearbeider over 18 år med ett års praksis 228,00 kr.',
  '{45}'),
 ('servering', 'Ny minstelønn i overnatting, servering og catering fra 6. november 2026',
  'Minstelønn per time: under 17 år 153,08 kr, 17 år 162,58 kr, 18 år 176,84 kr, over 20 år eller etter fire måneders praksis over 18 år 215,29 kr.',
  '{55,56}'),
 ('renhold', 'Ny minstelønn i renhold fra 6. november 2026',
  'Minstelønn per time: over 18 år 247,29 kr, under 18 år 196,05 kr.',
  '{81.2}')
  ) AS v (nokkel, tittel, tekst, koder);

SET LOCAL ROLE disponit_plattform_eier;

-- Hele listen, utkast også — for plattformadmin. Åpen for lesing som
-- katalogen (offentlige regler, og utkastene er plattformens egne).
CREATE FUNCTION plattform_regelendringer()
RETURNS TABLE(endring_id UUID, tittel TEXT, tekst TEXT, hva_gjore TEXT,
              gjelder_fra DATE, kilde_navn TEXT, kilde_url TEXT,
              orgformer TEXT[], naeringskoder TEXT[], krever_mva BOOLEAN,
              krever_ansatte BOOLEAN, publisert TIMESTAMPTZ)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT e.endring_id, e.tittel, e.tekst, e.hva_gjore, e.gjelder_fra,
           e.kilde_navn, e.kilde_url, e.orgformer, e.naeringskoder,
           e.krever_mva, e.krever_ansatte, e.publisert
      FROM public.plattform_regelendring e
     ORDER BY (e.publisert IS NOT NULL), e.gjelder_fra DESC, e.tittel
$$;

-- Ny eller rettet endring. p_publisert: true publiserer (første gang
-- settes tidspunktet), false trekker den tilbake til utkast.
CREATE FUNCTION plattform_regelendring_sett(
        p_bruker_id TEXT, p_endring_id UUID, p_tittel TEXT, p_tekst TEXT,
        p_hva_gjore TEXT, p_gjelder_fra DATE, p_kilde_navn TEXT,
        p_kilde_url TEXT, p_orgformer TEXT[], p_naeringskoder TEXT[],
        p_krever_mva BOOLEAN, p_krever_ansatte BOOLEAN, p_publisert BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_regelendring_sett');
    INSERT INTO public.plattform_regelendring
        (endring_id, tittel, tekst, hva_gjore, gjelder_fra, kilde_navn,
         kilde_url, orgformer, naeringskoder, krever_mva, krever_ansatte,
         publisert, endret, endret_av)
    VALUES (p_endring_id, btrim(p_tittel), btrim(p_tekst),
            nullif(btrim(coalesce(p_hva_gjore, '')), ''), p_gjelder_fra,
            btrim(p_kilde_navn), btrim(p_kilde_url),
            coalesce(p_orgformer, '{}'), coalesce(p_naeringskoder, '{}'),
            coalesce(p_krever_mva, false), coalesce(p_krever_ansatte, false),
            CASE WHEN coalesce(p_publisert, false) THEN now() END,
            now(), 'bruker:' || p_bruker_id)
    ON CONFLICT (endring_id) DO UPDATE SET
        tittel = EXCLUDED.tittel, tekst = EXCLUDED.tekst,
        hva_gjore = EXCLUDED.hva_gjore, gjelder_fra = EXCLUDED.gjelder_fra,
        kilde_navn = EXCLUDED.kilde_navn, kilde_url = EXCLUDED.kilde_url,
        orgformer = EXCLUDED.orgformer,
        naeringskoder = EXCLUDED.naeringskoder,
        krever_mva = EXCLUDED.krever_mva,
        krever_ansatte = EXCLUDED.krever_ansatte,
        -- Publiseringstidspunktet beholdes når den alt er publisert.
        publisert = CASE WHEN coalesce(p_publisert, false)
                         THEN coalesce(public.plattform_regelendring.publisert,
                                       now()) END,
        endret = EXCLUDED.endret, endret_av = EXCLUDED.endret_av;
END $$;

CREATE FUNCTION plattform_regelendring_slett(p_bruker_id TEXT,
                                             p_endring_id UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_rader INT;
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_regelendring_slett');
    -- Bare utkast slettes. En publisert endring er sendt til kunder —
    -- den trekkes tilbake til utkast først.
    DELETE FROM public.plattform_regelendring
     WHERE endring_id = p_endring_id AND publisert IS NULL;
    GET DIAGNOSTICS v_rader = ROW_COUNT;
    RETURN v_rader > 0;
END $$;

REVOKE ALL ON FUNCTION plattform_regelendringer() FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_regelendring_sett(TEXT, UUID, TEXT, TEXT,
    TEXT, DATE, TEXT, TEXT, TEXT[], TEXT[], BOOLEAN, BOOLEAN, BOOLEAN)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_regelendring_slett(TEXT, UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION plattform_regelendringer() TO disponit;
GRANT EXECUTE ON FUNCTION plattform_regelendring_sett(TEXT, UUID, TEXT, TEXT,
    TEXT, DATE, TEXT, TEXT, TEXT[], TEXT[], BOOLEAN, BOOLEAN, BOOLEAN)
    TO disponit;
GRANT EXECUTE ON FUNCTION plattform_regelendring_slett(TEXT, UUID)
    TO disponit;

RESET ROLE;

SET LOCAL ROLE disponit_m37_claimer;

-- Gjelder endringen et firma med denne profilen? Samme utvalg som
-- pliktkatalogen (242): tom liste = alle, næringskoder er prefikser, og
-- et firma UTEN kjent profil får bare det som gjelder alle.
CREATE FUNCTION regelendring_gjelder(
        p_orgformer TEXT[], p_naeringskoder TEXT[], p_krever_mva BOOLEAN,
        p_krever_ansatte BOOLEAN, p_orgform TEXT, p_mva BOOLEAN,
        p_ansatte BOOLEAN, p_naering TEXT)
RETURNS BOOLEAN LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog AS $$
    SELECT (cardinality(p_orgformer) = 0 OR p_orgform = ANY (p_orgformer))
       AND (NOT p_krever_mva OR coalesce(p_mva, false))
       AND (NOT p_krever_ansatte OR coalesce(p_ansatte, false))
       AND (cardinality(p_naeringskoder) = 0
            OR EXISTS (SELECT 1 FROM unnest(p_naeringskoder) AS k (kode)
                        WHERE p_naering LIKE k.kode || '%'))
$$;

-- Det firmaet ser: publiserte endringer som gjelder profilen, nyeste
-- først. Ett år tilbake — eldre enn det er ikke en nyhet.
CREATE FUNCTION regelvakt_for(p_tenant TEXT)
RETURNS TABLE(endring_id UUID, tittel TEXT, tekst TEXT, hva_gjore TEXT,
              gjelder_fra DATE, kilde_navn TEXT, kilde_url TEXT,
              publisert TIMESTAMPTZ)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_p RECORD;
BEGIN
    IF nullif(current_setting('disponit.tenant', true), '')
       IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION 'regelvakt_for: p_tenant er ikke kallerens'
                        ' kontekst' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT p.orgform, p.mva, p.ansatte, p.naeringskode INTO v_p
      FROM public.firma_pliktprofil p WHERE p.tenant = p_tenant;
    RETURN QUERY
        SELECT e.endring_id, e.tittel, e.tekst, e.hva_gjore, e.gjelder_fra,
               e.kilde_navn, e.kilde_url, e.publisert
          FROM public.plattform_regelendring e
         WHERE e.publisert IS NOT NULL
           AND e.publisert > now() - interval '365 days'
           AND public.regelendring_gjelder(
                   e.orgformer, e.naeringskoder, e.krever_mva,
                   e.krever_ansatte, v_p.orgform, v_p.mva, v_p.ansatte,
                   v_p.naeringskode)
         ORDER BY e.gjelder_fra DESC, e.publisert DESC
         LIMIT 50;
END $$;

-- SVEIPEN: nylig publiserte endringer ut til firmaene de gjelder, én
-- gang per firma. På dagtid. p_naa finnes for porten.
CREATE FUNCTION regelvakt_koe(p_grense INT DEFAULT 500,
                              p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_naa TIMESTAMPTZ; f RECORD;
        e RECORD; b RECORD; v_p RECORD; v_kanal TEXT; v_rader INT;
        v_n INT := 0;
BEGIN
    v_naa := coalesce(p_naa, now());
    IF EXTRACT(HOUR FROM v_naa AT TIME ZONE 'Europe/Oslo')
       NOT BETWEEN 8 AND 17 THEN
        RETURN 0;
    END IF;
    -- Ingenting nylig publisert: da er det ingenting å gå gjennom
    -- firmaene for.
    IF NOT EXISTS (SELECT 1 FROM public.plattform_regelendring x
                    WHERE x.publisert > v_naa - interval '60 days') THEN
        RETURN 0;
    END IF;
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    FOR f IN
        SELECT fi.tenant FROM public.firma fi
         WHERE fi.status IN ('prove', 'aktiv')
         ORDER BY fi.tenant
    LOOP
        EXIT WHEN v_n >= greatest(coalesce(p_grense, 500), 1);
        PERFORM set_config('disponit.tenant', f.tenant, true);
        PERFORM set_config('disponit.aktor', 'regelvakt', true);
        SELECT p.orgform, p.mva, p.ansatte, p.naeringskode INTO v_p
          FROM public.firma_pliktprofil p WHERE p.tenant = f.tenant;
        FOR e IN
            SELECT x.endring_id, x.tittel, x.gjelder_fra
              FROM public.plattform_regelendring x
             WHERE x.publisert > v_naa - interval '60 days'
               AND public.regelendring_gjelder(
                       x.orgformer, x.naeringskoder, x.krever_mva,
                       x.krever_ansatte, v_p.orgform, v_p.mva, v_p.ansatte,
                       v_p.naeringskode)
               AND NOT EXISTS (
                       SELECT 1 FROM public.firma_regelendring_varslet s
                        WHERE s.tenant = f.tenant
                          AND s.endring_id = x.endring_id)
             ORDER BY x.publisert, x.endring_id
        LOOP
            INSERT INTO public.firma_regelendring_varslet (tenant, endring_id)
            VALUES (f.tenant, e.endring_id) ON CONFLICT DO NOTHING;
            FOR b IN
                SELECT bm.bruker_id FROM public.brukermedlemskap bm
                 WHERE bm.tenant = f.tenant AND bm.aktiv
                   AND 'admin' = ANY (bm.roller)
                 ORDER BY bm.bruker_id
            LOOP
                PERFORM pg_advisory_xact_lock(
                    615774026, hashtext(f.tenant || E'\x1f' || b.bruker_id));
                SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
                 WHERE vv.tenant = f.tenant AND vv.bruker_id = b.bruker_id;
                INSERT INTO public.varsel
                    (tenant, bruker_id, art, ressurs_type, ressurs_id,
                     hendelse, tekstnokkel, parametre, epost_status)
                VALUES (f.tenant, b.bruker_id, 'regelendring', 'plikt',
                        e.endring_id::text, 'publisert', 'varsel.regelendring',
                        jsonb_build_object(
                            'tittel', e.tittel,
                            'dato', to_char(e.gjelder_fra, 'DD.MM.YYYY')),
                        CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                                  = 'kun_portal'
                             THEN 'ikke_aktuelt' ELSE 'koet' END)
                    ON CONFLICT DO NOTHING;
                GET DIAGNOSTICS v_rader = ROW_COUNT;
                v_n := v_n + v_rader;
            END LOOP;
        END LOOP;
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

REVOKE ALL ON FUNCTION regelendring_gjelder(TEXT[], TEXT[], BOOLEAN, BOOLEAN,
    TEXT, BOOLEAN, BOOLEAN, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION regelvakt_for(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION regelvakt_koe(INT, TIMESTAMPTZ) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION regelvakt_for(TEXT) TO disponit;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION regelvakt_koe(INT, TIMESTAMPTZ)
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION regelvakt_koe(INT, TIMESTAMPTZ)
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION regelvakt_koe(INT, TIMESTAMPTZ) TO disponit;
    END IF;
END $$;

RESET ROLE;
