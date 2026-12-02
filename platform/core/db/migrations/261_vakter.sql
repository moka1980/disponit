-- 261 — VAKTENE: nye firmaer, tilskudd, anbud og innsyn på én motor.
--
-- Eier 2/12/2026, på «hva er neste tjeneste som kan selges, som firmaene
-- ikke får andre steder?»: fire vakter — Anbudsvakt, Tilskuddsvakt, Nye
-- firmaer-vakt og Innsynsvakt. «Alle 4 er gode. Du kan bygge en og en.»
--
-- DE ER DEN SAMME TINGEN FIRE GANGER: det kommer noe nytt i en åpen kilde
-- (et anbud, et nyregistrert firma, en journalpost) eller eieren legger
-- det inn (en støtteordning). Firmaet har sagt hva det ser etter. Det som
-- passer, blir et TREFF hos firmaet — og firmaet får beskjed.
--
--   vaktpost      det som finnes, felles for alle firmaer. Åpne data;
--                 ingen tenant, ingen persondata utover det kilden selv
--                 har offentliggjort.
--   vaktprofil    hva ETT firma ser etter i ÉN vakt.
--   vakttreff     posten passet profilen. Firmaet lagrer eller forkaster.
--   vaktkilde     når kilden sist ble hentet, og hvordan det gikk.
--
-- DET SOM IKKE ER HER: ingen rangering, ingen «score», ingen modell.
-- Et treff er et ord, et sted eller en bransje firmaet selv har valgt.
--
-- ENKELTPERSONFORETAK HENTES IKKE i Nye firmaer-vakten (`plan/vakter.py`):
-- et ENK er en privatperson, og en liste over nystartede privatpersoner
-- er ikke noe vi skal selge som kundeemner.

-- Varselarten, utvidet additivt (096/098/115/253/254-formen).
DO $$
DECLARE r RECORD; def TEXT;
BEGIN
    FOR r IN SELECT conname, pg_get_constraintdef(oid) AS def
               FROM pg_constraint
              WHERE conrelid = 'varsel'::regclass
                AND conname = 'varsel_art_chk'
    LOOP
        CONTINUE WHEN r.def LIKE '%''vakt_treff''%';
        EXECUTE format('ALTER TABLE varsel DROP CONSTRAINT %I', r.conname);
        def := regexp_replace(r.def, '\]\)\)\)$',
                              format(', %L::text])))', 'vakt_treff'));
        IF def NOT LIKE '%''vakt_treff''%' THEN
            RAISE EXCEPTION '261: kunne ikke utvide % — uventet'
                ' definisjonsform: %', r.conname, r.def;
        END IF;
        EXECUTE 'ALTER TABLE varsel ADD CONSTRAINT '
             || quote_ident(r.conname) || ' ' || def;
    END LOOP;
END $$;

CREATE TABLE vaktpost (
    vakt        TEXT NOT NULL
                CHECK (vakt IN ('anbud', 'tilskudd', 'nyefirma', 'innsyn')),
    ekstern_id  TEXT NOT NULL CHECK (ekstern_id ~ '^[A-Za-z0-9._:-]{1,120}$'),
    tittel      TEXT NOT NULL CHECK (tittel ~ '[^[:space:]]'
                                     AND length(tittel) <= 300),
    tekst       TEXT NOT NULL DEFAULT '' CHECK (length(tekst) <= 4000),
    -- Hvem: oppdragsgiveren, firmaet, virksomheten, den som gir støtten.
    part        TEXT NOT NULL DEFAULT '' CHECK (length(part) <= 300),
    sted        TEXT NOT NULL DEFAULT '' CHECK (length(sted) <= 200),
    -- Næringskode (nyefirma) eller bransjene en ordning gjelder (tilskudd,
    -- kommaskilt). Tom = alle.
    naering     TEXT NOT NULL DEFAULT '' CHECK (length(naering) <= 200),
    dato        DATE NOT NULL DEFAULT CURRENT_DATE,
    frist       TIMESTAMPTZ,
    url         TEXT NOT NULL DEFAULT ''
                CHECK (url = '' OR (url ~ '^https://[^[:space:]]+$'
                                    AND length(url) <= 500)),
    -- Eierens egne poster (tilskudd) kan stå som utkast.
    synlig      BOOLEAN NOT NULL DEFAULT true,
    hentet      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT vaktpost_pk PRIMARY KEY (vakt, ekstern_id)
);
CREATE INDEX vaktpost_vakt_dato ON vaktpost (vakt, dato);

CREATE TABLE vaktprofil (
    tenant     TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    vakt       TEXT NOT NULL
               CHECK (vakt IN ('anbud', 'tilskudd', 'nyefirma', 'innsyn')),
    sokeord    TEXT[] NOT NULL DEFAULT '{}',
    steder     TEXT[] NOT NULL DEFAULT '{}',
    naeringer  TEXT[] NOT NULL DEFAULT '{}',
    varsle     BOOLEAN NOT NULL DEFAULT true,
    endret     TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av  TEXT NOT NULL,
    CONSTRAINT vaktprofil_pk PRIMARY KEY (tenant, vakt),
    CONSTRAINT vaktprofil_antall CHECK (cardinality(sokeord) <= 20
        AND cardinality(steder) <= 20 AND cardinality(naeringer) <= 20)
);
ALTER TABLE vaktprofil ENABLE ROW LEVEL SECURITY;
ALTER TABLE vaktprofil FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON vaktprofil
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));
-- Matchingen går firma for firma, men må først vite HVILKE som har en
-- profil. Samme form som 204s `m17_regel_tenantliste`.
CREATE POLICY vakt_tenantliste ON vaktprofil
    FOR SELECT TO disponit_m37_claimer
    USING (nullif(current_setting('disponit.tenant', true), '') IS NULL);

CREATE TABLE vakttreff (
    tenant      TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    vakt        TEXT NOT NULL,
    ekstern_id  TEXT NOT NULL,
    funnet      TIMESTAMPTZ NOT NULL DEFAULT now(),
    status      TEXT NOT NULL DEFAULT 'ny'
                CHECK (status IN ('ny', 'lagret', 'forkastet')),
    CONSTRAINT vakttreff_pk PRIMARY KEY (tenant, vakt, ekstern_id)
);
ALTER TABLE vakttreff ENABLE ROW LEVEL SECURITY;
ALTER TABLE vakttreff FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolasjon ON vakttreff
    USING      (tenant = current_setting('disponit.tenant', true))
    WITH CHECK (tenant = current_setting('disponit.tenant', true));

-- Ryddingen i sveipen må vite om NOEN har lagret en post før den slettes.
CREATE POLICY vakt_treffliste ON vakttreff
    FOR SELECT TO disponit_m37_claimer
    USING (nullif(current_setting('disponit.tenant', true), '') IS NULL);

CREATE TABLE vaktkilde (
    vakt         TEXT PRIMARY KEY
                 CHECK (vakt IN ('anbud', 'tilskudd', 'nyefirma', 'innsyn')),
    sist_hentet  TIMESTAMPTZ,
    sist_utfall  TEXT CHECK (sist_utfall IS NULL
                             OR sist_utfall ~ '^[a-z0-9_]{2,40}$'),
    sist_antall  INT NOT NULL DEFAULT 0
);
INSERT INTO vaktkilde (vakt) VALUES ('nyefirma');

REVOKE ALL ON TABLE vaktpost, vaktprofil, vakttreff, vaktkilde FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE vaktpost
    TO disponit_m37_claimer, disponit_plattform_eier;
GRANT SELECT, INSERT, UPDATE ON TABLE vaktprofil TO disponit_m37_claimer;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE vakttreff
    TO disponit_m37_claimer;
GRANT SELECT, INSERT, UPDATE ON TABLE vaktkilde TO disponit_m37_claimer;
GRANT SELECT ON TABLE vaktkilde TO disponit_plattform_eier;

-- ---------------------------------------------------------------------
-- Plattformeieren: støtteordningene hun selv legger inn, og kildenes
-- tilstand.
-- ---------------------------------------------------------------------
SET LOCAL ROLE disponit_plattform_eier;

CREATE FUNCTION plattform_vaktposter(p_bruker_id TEXT, p_vakt TEXT)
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
     WHERE v.vakt = p_vakt
     ORDER BY v.synlig, v.tittel, v.ekstern_id
     LIMIT 500;
END $$;

-- Bare `tilskudd` skrives for hånd; resten kommer fra kildene.
CREATE FUNCTION plattform_vaktpost_sett(
        p_bruker_id TEXT, p_ekstern_id TEXT, p_tittel TEXT, p_tekst TEXT,
        p_part TEXT, p_sted TEXT, p_naering TEXT, p_frist TIMESTAMPTZ,
        p_url TEXT, p_synlig BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_vaktpost_sett');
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
        -- Datoen flyttes når ordningen blir synlig: det er DA den er ny
        -- for firmaene.
        dato = CASE WHEN EXCLUDED.synlig AND NOT public.vaktpost.synlig
                    THEN CURRENT_DATE ELSE public.vaktpost.dato END;
END $$;

CREATE FUNCTION plattform_vaktpost_slett(p_bruker_id TEXT, p_ekstern_id TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id,
                                       'plattform_vaktpost_slett');
    DELETE FROM public.vaktpost
     WHERE vakt = 'tilskudd' AND ekstern_id = p_ekstern_id;
END $$;

CREATE FUNCTION plattform_vaktkilder(p_bruker_id TEXT)
RETURNS TABLE(vakt TEXT, sist_hentet TIMESTAMPTZ, sist_utfall TEXT,
              sist_antall INT, poster BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.plattform_krev_eier(p_bruker_id, 'plattform_vaktkilder');
    RETURN QUERY
    SELECT k.vakt, k.sist_hentet, k.sist_utfall, k.sist_antall,
           (SELECT count(*) FROM public.vaktpost v WHERE v.vakt = k.vakt)
      FROM public.vaktkilde k ORDER BY k.vakt;
END $$;

REVOKE ALL ON FUNCTION plattform_vaktposter(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_vaktpost_sett(TEXT, TEXT, TEXT, TEXT, TEXT,
    TEXT, TEXT, TIMESTAMPTZ, TEXT, BOOLEAN) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_vaktpost_slett(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION plattform_vaktkilder(TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION plattform_vaktposter(TEXT, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_vaktpost_sett(TEXT, TEXT, TEXT, TEXT,
    TEXT, TEXT, TEXT, TIMESTAMPTZ, TEXT, BOOLEAN) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_vaktpost_slett(TEXT, TEXT) TO disponit;
GRANT EXECUTE ON FUNCTION plattform_vaktkilder(TEXT) TO disponit;

RESET ROLE;

-- ---------------------------------------------------------------------
-- Firmaet og motoren.
-- ---------------------------------------------------------------------
SET LOCAL ROLE disponit_m37_claimer;

-- PASSER POSTEN PROFILEN? Hvert kriterium firmaet har fylt ut, må treffe;
-- et tomt kriterium stiller ingen krav. Ordene er delstrenger uten hensyn
-- til store og små bokstaver; næringene er prefikser, begge veier.
-- En post UTEN sted eller næring gjelder alle steder og bransjer.
CREATE FUNCTION vakt_passer(p_sokeord TEXT[], p_steder TEXT[],
                            p_naeringer TEXT[], p_tittel TEXT, p_tekst TEXT,
                            p_part TEXT, p_sted TEXT, p_naering TEXT)
RETURNS BOOLEAN LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog AS $$
    SELECT (cardinality(p_sokeord) = 0 OR EXISTS (
                SELECT 1 FROM unnest(p_sokeord) o
                 WHERE strpos(lower(p_tittel || ' ' || p_tekst || ' '
                                    || p_part), lower(o)) > 0))
       AND (cardinality(p_steder) = 0 OR p_sted = '' OR EXISTS (
                SELECT 1 FROM unnest(p_steder) s
                 WHERE strpos(lower(p_sted), lower(s)) > 0))
       AND (cardinality(p_naeringer) = 0 OR p_naering = '' OR EXISTS (
                SELECT 1 FROM unnest(p_naeringer) n,
                     unnest(string_to_array(p_naering, ',')) k
                 -- Den ene er et prefiks av den andre: firmaet som ser
                 -- etter «43» får selskapet i «43.320», og firmaet som
                 -- ER «43.2» får ordningen som gjelder «43».
                 WHERE btrim(k) <> '' AND btrim(n) <> ''
                   AND (starts_with(btrim(k), btrim(n))
                        OR starts_with(btrim(n), btrim(k)))))
$$;

-- Treffene for ETT firma i ÉN vakt, mot postene fra de siste 60 dagene.
-- -> antall nye. Kontekst og vilkår er kallerens.
CREATE FUNCTION vakt_match_en(p_tenant TEXT, p_vakt TEXT)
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
       AND v.dato > CURRENT_DATE - 60
       AND (v.frist IS NULL OR v.frist > now())
       AND public.vakt_passer(v_p.sokeord, v_p.steder, v_p.naeringer,
                              v.tittel, v.tekst, v.part, v.sted, v.naering)
     ORDER BY v.dato DESC, v.ekstern_id
     LIMIT 200
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n;
END $$;

CREATE FUNCTION vakt_profil(p_tenant TEXT, p_vakt TEXT)
RETURNS TABLE(sokeord TEXT[], steder TEXT[], naeringer TEXT[],
              varsle BOOLEAN, endret TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'vakt_profil');
    RETURN QUERY
    SELECT p.sokeord, p.steder, p.naeringer, p.varsle, p.endret
      FROM public.vaktprofil p
     WHERE p.tenant = p_tenant AND p.vakt = p_vakt;
END $$;

-- Profilen lagres, og treffene regnes MED EN GANG — firmaet skal se hva
-- valget ga, ikke vente til i natt. Det som ble funnet nå, varsles ikke:
-- hun ser det på skjermen.
CREATE FUNCTION vakt_sett_profil(p_tenant TEXT, p_vakt TEXT,
                                 p_sokeord TEXT[], p_steder TEXT[],
                                 p_naeringer TEXT[], p_varsle BOOLEAN,
                                 p_aktor TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'vakt_sett_profil');
    IF cardinality(coalesce(p_sokeord, '{}')) = 0
       AND cardinality(coalesce(p_steder, '{}')) = 0
       AND cardinality(coalesce(p_naeringer, '{}')) = 0 THEN
        RAISE EXCEPTION 'vakt_sett_profil: en profil uten noe kriterium'
                        ' ville truffet alt'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.vaktprofil (tenant, vakt, sokeord, steder, naeringer,
                                   varsle, endret_av)
    VALUES (p_tenant, p_vakt, coalesce(p_sokeord, '{}'),
            coalesce(p_steder, '{}'), coalesce(p_naeringer, '{}'),
            coalesce(p_varsle, true), p_aktor)
    ON CONFLICT (tenant, vakt) DO UPDATE SET
        sokeord = EXCLUDED.sokeord, steder = EXCLUDED.steder,
        naeringer = EXCLUDED.naeringer, varsle = EXCLUDED.varsle,
        endret = now(), endret_av = EXCLUDED.endret_av;
    -- Det hun ikke har tatt stilling til, regnes på nytt mot den nye
    -- profilen. Det hun har lagret eller forkastet, står.
    DELETE FROM public.vakttreff
     WHERE tenant = p_tenant AND vakt = p_vakt AND status = 'ny';
    RETURN public.vakt_match_en(p_tenant, p_vakt);
END $$;

CREATE FUNCTION vakt_treff(p_tenant TEXT, p_vakt TEXT, p_grense INT)
RETURNS TABLE(ekstern_id TEXT, status TEXT, funnet TIMESTAMPTZ, tittel TEXT,
              tekst TEXT, part TEXT, sted TEXT, naering TEXT, dato DATE,
              frist TIMESTAMPTZ, url TEXT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'vakt_treff');
    RETURN QUERY
    SELECT t.ekstern_id, t.status, t.funnet, v.tittel, v.tekst, v.part,
           v.sted, v.naering, v.dato, v.frist, v.url
      FROM public.vakttreff t
      JOIN public.vaktpost v ON v.vakt = t.vakt
                            AND v.ekstern_id = t.ekstern_id
     WHERE t.tenant = p_tenant AND t.vakt = p_vakt
       AND t.status <> 'forkastet' AND v.synlig
     ORDER BY (t.status = 'ny') DESC, v.frist NULLS LAST, v.dato DESC,
              t.ekstern_id
     LIMIT greatest(least(coalesce(p_grense, 200), 500), 1);
END $$;

CREATE FUNCTION vakt_sett_status(p_tenant TEXT, p_vakt TEXT,
                                 p_ekstern_id TEXT, p_status TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'vakt_sett_status');
    UPDATE public.vakttreff SET status = p_status
     WHERE tenant = p_tenant AND vakt = p_vakt
       AND ekstern_id = p_ekstern_id;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

-- KILDEN LEVERER. Postene kommer som en JSON-liste fra innhenteren; det
-- som alt finnes, oppdateres. -> antall NYE.
CREATE FUNCTION vakt_ta_imot(p_vakt TEXT, p_poster JSONB)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_p JSONB; v_n INT := 0; v_ny BOOLEAN;
BEGIN
    IF p_vakt NOT IN ('anbud', 'nyefirma', 'innsyn') THEN
        RAISE EXCEPTION 'vakt_ta_imot: % hentes ikke fra en kilde', p_vakt
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR v_p IN SELECT * FROM jsonb_array_elements(coalesce(p_poster, '[]'))
    LOOP
        INSERT INTO public.vaktpost (vakt, ekstern_id, tittel, tekst, part,
                                     sted, naering, dato, frist, url)
        VALUES (p_vakt, v_p->>'ekstern_id', left(btrim(v_p->>'tittel'), 300),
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
            url = EXCLUDED.url, hentet = now()
        RETURNING (xmax = 0) INTO v_ny;
        IF v_ny THEN v_n := v_n + 1; END IF;
    END LOOP;
    RETURN v_n;
END $$;

CREATE FUNCTION vakt_kilde(p_vakt TEXT)
RETURNS TABLE(sist_hentet TIMESTAMPTZ, sist_utfall TEXT)
LANGUAGE sql SECURITY DEFINER STABLE
SET search_path = pg_catalog AS $$
    SELECT k.sist_hentet, k.sist_utfall FROM public.vaktkilde k
     WHERE k.vakt = p_vakt
$$;

CREATE FUNCTION vakt_kilde_bokfor(p_vakt TEXT, p_utfall TEXT, p_antall INT)
RETURNS VOID LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog AS $$
    UPDATE public.vaktkilde SET sist_hentet = now(), sist_utfall = p_utfall,
                                sist_antall = greatest(coalesce(p_antall, 0), 0)
     WHERE vakt = p_vakt
$$;

-- MOTOREN: hvert firma med en profil får regnet nye treff, og ETT varsel
-- per vakt per dag til administratorene når noe nytt kom. Poster eldre
-- enn 120 dager ryddes, unntatt dem noen har lagret.
CREATE FUNCTION vakt_sveip(p_grense INT DEFAULT 500)
RETURNS TABLE(firmaer INT, nye INT, varsler INT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; f RECORD; b RECORD; v_n INT;
        v_kanal TEXT; v_tittel TEXT; v_rader INT; v_profiler JSONB;
BEGIN
    firmaer := 0; nye := 0; varsler := 0;
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    PERFORM set_config('disponit.tenant', '', true);
    -- Lista leses FERDIG mens konteksten er tom (kryss-tenant-policyen);
    -- løkka under bytter kontekst per firma.
    SELECT coalesce(jsonb_agg(jsonb_build_object(
               'tenant', x.tenant, 'vakt', x.vakt, 'varsle', x.varsle)), '[]')
      INTO v_profiler
      FROM (SELECT p.tenant, p.vakt, p.varsle FROM public.vaktprofil p
             ORDER BY p.tenant, p.vakt
             LIMIT greatest(coalesce(p_grense, 500), 1)) x;
    FOR f IN
        SELECT e->>'tenant' AS tenant, e->>'vakt' AS vakt,
               (e->>'varsle')::boolean AS varsle
          FROM jsonb_array_elements(v_profiler) e
    LOOP
        PERFORM set_config('disponit.tenant', f.tenant, true);
        PERFORM set_config('disponit.aktor', 'vakt', true);
        firmaer := firmaer + 1;
        v_n := public.vakt_match_en(f.tenant, f.vakt);
        nye := nye + v_n;
        CONTINUE WHEN v_n = 0 OR NOT f.varsle;
        SELECT v.tittel INTO v_tittel
          FROM public.vakttreff t
          JOIN public.vaktpost v ON v.vakt = t.vakt
                                AND v.ekstern_id = t.ekstern_id
         WHERE t.tenant = f.tenant AND t.vakt = f.vakt AND t.status = 'ny'
         ORDER BY t.funnet DESC, t.ekstern_id LIMIT 1;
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
            VALUES (f.tenant, b.bruker_id, 'vakt_treff', 'plikt',
                    'vakt:' || f.vakt, to_char(CURRENT_DATE, 'YYYY-MM-DD'),
                    'varsel.vakt.' || f.vakt,
                    jsonb_build_object('antall', v_n,
                                       'tittel', coalesce(v_tittel, '')),
                    CASE WHEN COALESCE(v_kanal, 'epost_og_portal')
                              = 'kun_portal'
                         THEN 'ikke_aktuelt' ELSE 'koet' END)
                ON CONFLICT DO NOTHING;
            GET DIAGNOSTICS v_rader = ROW_COUNT;
            varsler := varsler + v_rader;
        END LOOP;
    END LOOP;
    PERFORM set_config('disponit.tenant', '', true);
    DELETE FROM public.vaktpost v
     WHERE v.vakt <> 'tilskudd' AND v.dato < CURRENT_DATE - 120
       AND NOT EXISTS (SELECT 1 FROM public.vakttreff t
                        WHERE t.vakt = v.vakt
                          AND t.ekstern_id = v.ekstern_id
                          AND t.status = 'lagret');
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN NEXT;
END $$;

REVOKE ALL ON FUNCTION vakt_passer(TEXT[], TEXT[], TEXT[], TEXT, TEXT, TEXT,
                                   TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_match_en(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_profil(TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_sett_profil(TEXT, TEXT, TEXT[], TEXT[], TEXT[],
                                        BOOLEAN, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_treff(TEXT, TEXT, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_sett_status(TEXT, TEXT, TEXT, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_ta_imot(TEXT, JSONB) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_kilde(TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_kilde_bokfor(TEXT, TEXT, INT) FROM PUBLIC;
REVOKE ALL ON FUNCTION vakt_sveip(INT) FROM PUBLIC;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION vakt_profil(TEXT, TEXT) TO disponit;
        GRANT EXECUTE ON FUNCTION vakt_sett_profil(TEXT, TEXT, TEXT[],
            TEXT[], TEXT[], BOOLEAN, TEXT) TO disponit;
        GRANT EXECUTE ON FUNCTION vakt_treff(TEXT, TEXT, INT) TO disponit;
        GRANT EXECUTE ON FUNCTION vakt_sett_status(TEXT, TEXT, TEXT, TEXT)
            TO disponit;
    END IF;
    -- Innhentingen og sveipen: timerrollen der den finnes, ellers runtime
    -- (193-formen).
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION vakt_ta_imot(TEXT, JSONB)
            TO disponit_domener;
        GRANT EXECUTE ON FUNCTION vakt_kilde(TEXT) TO disponit_domener;
        GRANT EXECUTE ON FUNCTION vakt_kilde_bokfor(TEXT, TEXT, INT)
            TO disponit_domener;
        GRANT EXECUTE ON FUNCTION vakt_sveip(INT) TO disponit_domener;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION vakt_ta_imot(TEXT, JSONB) TO disponit;
        GRANT EXECUTE ON FUNCTION vakt_kilde(TEXT) TO disponit;
        GRANT EXECUTE ON FUNCTION vakt_kilde_bokfor(TEXT, TEXT, INT)
            TO disponit;
        GRANT EXECUTE ON FUNCTION vakt_sveip(INT) TO disponit;
    END IF;
END $$;

RESET ROLE;

-- De to første vaktene i tjenestekatalogen (256): lukket til eieren har
-- skrevet hvorfor kunden skal betale for dem.
INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('firmavakt', false, false, '', 'migrasjon:261'),
       ('tilskuddsvakt', false, false, '', 'migrasjon:261')
ON CONFLICT (nokkel) DO NOTHING;
