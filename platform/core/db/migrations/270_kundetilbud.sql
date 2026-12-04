-- 270 — TILBUD MED OPPFØLGING for firmaene med den enkle menyen.
--
-- Eier 5/12/2026, på «hva er neste modul kunden er villig til å betale
-- for?»: «Ok bygg tilbud med oppfølging» — og samme natt: «Bygg tilbud
-- helt ferdig i natt og bestem for meg.»
--
-- HVORFOR IKKE M-26 (prisbok + tilbudsregister, 108/169–174): den sender
-- gjennom policy, oppdrag og et modultoken PER FIRMA. Målt i produksjon
-- 5/12: bare «disponit» og drillfirmaene har det. En rørlegger som
-- registrerer seg i dag, har verken policy for `tilbud.generer` eller en
-- onboardet modul — tilbudet ville blitt stående som «godkjent» for
-- alltid. M-26 står urørt; dette er en egen, enkel tjeneste.
--
-- HVA DEN ER:
--   prisliste              firmaets varer og timepriser
--   kundetilbud (+linje)   ett tilbud til én kunde
--   kundetilbud_sending    køen: selve tilbudet, og ÉN påminnelse
--   kundetilbud_oppsett    avsendernavn, signatur, når det purres
--
-- SENDINGEN går fra firmaets EGEN postboks (IMAP/Gmail-koblingen, 229),
-- av planarbeideren — samme vei som svarene i Kundeservice. Ingenting
-- sendes før et menneske har trykket «Send».
--
-- OPPFØLGINGEN: har kunden ikke svart N dager etter at tilbudet gikk
-- (standard 5), sendes ÉN vennlig påminnelse. Ikke flere. Markerer
-- firmaet tilbudet som vunnet eller tapt, purres det ikke.
--
-- KUNDENS ADRESSE lagres kryptert med firmaets nøkkel (som M-26); flaten
-- ser bare masken.

CREATE TABLE prisliste (
    tenant     TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    vare_id    UUID NOT NULL,
    navn       TEXT NOT NULL CHECK (navn ~ '[^[:space:]]'
                                    AND length(navn) <= 120),
    enhet      TEXT NOT NULL DEFAULT 'stk'
               CHECK (enhet ~ '[^[:space:]]' AND length(enhet) <= 20),
    pris_ore   BIGINT NOT NULL CHECK (pris_ore BETWEEN 0 AND 100000000000),
    aktiv      BOOLEAN NOT NULL DEFAULT true,
    endret     TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av  TEXT NOT NULL,
    CONSTRAINT prisliste_pk PRIMARY KEY (tenant, vare_id)
);

CREATE TABLE kundetilbud (
    tenant        TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    tilbud_id     UUID NOT NULL,
    nummer        INT NOT NULL CHECK (nummer > 0),
    kunde_navn    TEXT NOT NULL CHECK (kunde_navn ~ '[^[:space:]]'
                                       AND length(kunde_navn) <= 200),
    kunde_hash    TEXT NOT NULL CHECK (kunde_hash ~ '^[0-9a-f]{64}$'),
    kunde_maske   TEXT NOT NULL CHECK (length(kunde_maske) BETWEEN 3 AND 254),
    kunde_ct      BYTEA NOT NULL,
    kunde_nonce   BYTEA NOT NULL,
    kunde_key_id  TEXT NOT NULL,
    tittel        TEXT NOT NULL CHECK (tittel ~ '[^[:space:]]'
                                       AND length(tittel) <= 200),
    innledning    TEXT NOT NULL DEFAULT '' CHECK (length(innledning) <= 4000),
    gyldig_til    DATE NOT NULL,
    status        TEXT NOT NULL DEFAULT 'utkast'
                  CHECK (status IN ('utkast', 'sendes', 'sendt', 'feilet',
                                    'vunnet', 'tapt')),
    sum_ore       BIGINT NOT NULL DEFAULT 0 CHECK (sum_ore >= 0),
    purre         BOOLEAN NOT NULL DEFAULT true,
    purredager    INT NOT NULL DEFAULT 5 CHECK (purredager BETWEEN 2 AND 30),
    sendt_ts      TIMESTAMPTZ,
    purret_ts     TIMESTAMPTZ,
    feil_grunn    TEXT CHECK (feil_grunn IS NULL
                              OR feil_grunn ~ '^[a-z0-9_]{2,40}$'),
    avgjort_ts    TIMESTAMPTZ,
    opprettet     TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av  TEXT NOT NULL,
    endret        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT kundetilbud_pk PRIMARY KEY (tenant, tilbud_id),
    CONSTRAINT kundetilbud_nummer UNIQUE (tenant, nummer),
    -- Et tilbud som er sendt, vunnet eller tapt HAR gått ut av huset.
    CONSTRAINT kundetilbud_sendt_har_tid CHECK (
        status NOT IN ('sendt', 'vunnet', 'tapt') OR sendt_ts IS NOT NULL)
);
CREATE INDEX kundetilbud_status ON kundetilbud (tenant, status, opprettet);

CREATE TABLE kundetilbud_linje (
    tenant          TEXT NOT NULL,
    tilbud_id       UUID NOT NULL,
    nr              INT NOT NULL CHECK (nr BETWEEN 1 AND 100),
    tekst           TEXT NOT NULL CHECK (tekst ~ '[^[:space:]]'
                                         AND length(tekst) <= 200),
    enhet           TEXT NOT NULL DEFAULT 'stk' CHECK (length(enhet) <= 20),
    antall          NUMERIC(12, 2) NOT NULL
                    CHECK (antall > 0 AND antall <= 1000000),
    enhetspris_ore  BIGINT NOT NULL
                    CHECK (enhetspris_ore BETWEEN 0 AND 100000000000),
    sum_ore         BIGINT NOT NULL CHECK (sum_ore >= 0),
    CONSTRAINT kundetilbud_linje_pk PRIMARY KEY (tenant, tilbud_id, nr),
    CONSTRAINT kundetilbud_linje_fk FOREIGN KEY (tenant, tilbud_id)
        REFERENCES kundetilbud (tenant, tilbud_id) ON DELETE CASCADE
);

CREATE TABLE kundetilbud_sending (
    tenant      TEXT NOT NULL,
    sending_id  BIGINT GENERATED ALWAYS AS IDENTITY,
    tilbud_id   UUID NOT NULL,
    art         TEXT NOT NULL CHECK (art IN ('tilbud', 'purring')),
    status      TEXT NOT NULL DEFAULT 'koet'
                CHECK (status IN ('koet', 'sendt', 'feilet')),
    grunn       TEXT CHECK (grunn IS NULL OR grunn ~ '^[a-z0-9_]{2,40}$'),
    koet_ts     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ferdig_ts   TIMESTAMPTZ,
    CONSTRAINT kundetilbud_sending_pk PRIMARY KEY (tenant, sending_id),
    CONSTRAINT kundetilbud_sending_fk FOREIGN KEY (tenant, tilbud_id)
        REFERENCES kundetilbud (tenant, tilbud_id) ON DELETE CASCADE
);
-- HØYST ÉN SENDING I KØ per tilbud og art: to trykk på «Send» er ett brev.
CREATE UNIQUE INDEX kundetilbud_sending_en_i_ko
    ON kundetilbud_sending (tenant, tilbud_id, art) WHERE status = 'koet';
-- …og påminnelsen går ÉN gang, uansett hvor mange ganger køen ses på.
CREATE UNIQUE INDEX kundetilbud_sending_en_purring
    ON kundetilbud_sending (tenant, tilbud_id)
    WHERE art = 'purring' AND status IN ('koet', 'sendt');

CREATE TABLE kundetilbud_oppsett (
    tenant         TEXT PRIMARY KEY CHECK (length(btrim(tenant)) > 0),
    avsender_navn  TEXT NOT NULL DEFAULT ''
                   CHECK (length(avsender_navn) <= 120),
    signatur       TEXT NOT NULL DEFAULT '' CHECK (length(signatur) <= 500),
    purre          BOOLEAN NOT NULL DEFAULT true,
    purredager     INT NOT NULL DEFAULT 5 CHECK (purredager BETWEEN 2 AND 30),
    -- Prisene skrives UTEN mva. Er firmaet mva-registrert, viser brevet
    -- mva og summen å betale; er det ikke, står summen alene.
    mva            BOOLEAN NOT NULL DEFAULT true,
    endret         TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av      TEXT NOT NULL
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['prisliste', 'kundetilbud', 'kundetilbud_linje',
                             'kundetilbud_sending', 'kundetilbud_oppsett']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolasjon ON %I'
            ' USING (tenant = current_setting(''disponit.tenant'', true))'
            ' WITH CHECK (tenant = current_setting(''disponit.tenant'','
            ' true))', t);
        EXECUTE format('REVOKE ALL ON TABLE %I FROM PUBLIC', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE %I'
                       ' TO disponit_m37_claimer', t);
    END LOOP;
END $$;

-- Utsendingen går firma for firma, men må først vite HVILKE som har noe i
-- kø eller noe å purre på. Samme form som 261s `vakt_tenantliste`.
CREATE POLICY kundetilbud_koliste ON kundetilbud_sending
    FOR SELECT TO disponit_m37_claimer
    USING (nullif(current_setting('disponit.tenant', true), '') IS NULL);
CREATE POLICY kundetilbud_purreliste ON kundetilbud
    FOR SELECT TO disponit_m37_claimer
    USING (nullif(current_setting('disponit.tenant', true), '') IS NULL);

SET LOCAL ROLE disponit_m37_claimer;

-- ---------------------------------------------------------------------
-- Prislista
-- ---------------------------------------------------------------------
CREATE FUNCTION prisliste_les(p_tenant TEXT)
RETURNS TABLE(vare_id UUID, navn TEXT, enhet TEXT, pris_ore BIGINT,
              aktiv BOOLEAN)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'prisliste_les');
    RETURN QUERY
    SELECT v.vare_id, v.navn, v.enhet, v.pris_ore, v.aktiv
      FROM public.prisliste v WHERE v.tenant = p_tenant
     ORDER BY v.aktiv DESC, lower(v.navn), v.vare_id
     LIMIT 500;
END $$;

CREATE FUNCTION prisliste_sett(p_tenant TEXT, p_vare_id UUID, p_navn TEXT,
                               p_enhet TEXT, p_pris_ore BIGINT,
                               p_aktiv BOOLEAN, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_ny BOOLEAN;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'prisliste_sett');
    IF (SELECT count(*) FROM public.prisliste v
         WHERE v.tenant = p_tenant AND v.vare_id <> p_vare_id) >= 500 THEN
        RAISE EXCEPTION 'prisliste_sett: prislista er full (500)'
            USING ERRCODE = 'check_violation';
    END IF;
    INSERT INTO public.prisliste (tenant, vare_id, navn, enhet, pris_ore,
                                  aktiv, endret_av)
    VALUES (p_tenant, p_vare_id, btrim(p_navn),
            coalesce(nullif(btrim(p_enhet), ''), 'stk'), p_pris_ore,
            coalesce(p_aktiv, true), p_aktor)
    ON CONFLICT (tenant, vare_id) DO UPDATE SET
        navn = EXCLUDED.navn, enhet = EXCLUDED.enhet,
        pris_ore = EXCLUDED.pris_ore, aktiv = EXCLUDED.aktiv,
        endret = now(), endret_av = EXCLUDED.endret_av
    RETURNING (xmax = 0) INTO v_ny;
    RETURN v_ny;
END $$;

-- ---------------------------------------------------------------------
-- Oppsettet
-- ---------------------------------------------------------------------
CREATE FUNCTION kundetilbud_oppsett_les(p_tenant TEXT)
RETURNS TABLE(avsender_navn TEXT, signatur TEXT, purre BOOLEAN,
              purredager INT, mva BOOLEAN)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_oppsett_les');
    RETURN QUERY
    SELECT o.avsender_navn, o.signatur, o.purre, o.purredager, o.mva
      FROM public.kundetilbud_oppsett o WHERE o.tenant = p_tenant;
END $$;

CREATE FUNCTION kundetilbud_oppsett_sett(p_tenant TEXT, p_navn TEXT,
                                         p_signatur TEXT, p_purre BOOLEAN,
                                         p_purredager INT, p_mva BOOLEAN,
                                         p_aktor TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_oppsett_sett');
    INSERT INTO public.kundetilbud_oppsett (tenant, avsender_navn, signatur,
                                            purre, purredager, mva,
                                            endret_av)
    VALUES (p_tenant, btrim(coalesce(p_navn, '')),
            coalesce(p_signatur, ''), coalesce(p_purre, true),
            coalesce(p_purredager, 5), coalesce(p_mva, true), p_aktor)
    ON CONFLICT (tenant) DO UPDATE SET
        avsender_navn = EXCLUDED.avsender_navn,
        signatur = EXCLUDED.signatur, purre = EXCLUDED.purre,
        purredager = EXCLUDED.purredager, mva = EXCLUDED.mva,
        endret = now(),
        endret_av = EXCLUDED.endret_av;
END $$;

-- ---------------------------------------------------------------------
-- Tilbudene
-- ---------------------------------------------------------------------
CREATE FUNCTION kundetilbud_liste(p_tenant TEXT, p_grense INT)
RETURNS TABLE(tilbud_id UUID, nummer INT, kunde_navn TEXT, kunde_maske TEXT,
              tittel TEXT, gyldig_til DATE, status TEXT, sum_ore BIGINT,
              purre BOOLEAN, purredager INT, sendt_ts TIMESTAMPTZ,
              purret_ts TIMESTAMPTZ, feil_grunn TEXT, opprettet TIMESTAMPTZ,
              antall_linjer BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_liste');
    RETURN QUERY
    SELECT t.tilbud_id, t.nummer, t.kunde_navn, t.kunde_maske, t.tittel,
           t.gyldig_til, t.status, t.sum_ore, t.purre, t.purredager,
           t.sendt_ts, t.purret_ts, t.feil_grunn, t.opprettet,
           (SELECT count(*) FROM public.kundetilbud_linje l
             WHERE l.tenant = t.tenant AND l.tilbud_id = t.tilbud_id)
      FROM public.kundetilbud t WHERE t.tenant = p_tenant
     ORDER BY t.nummer DESC
     LIMIT greatest(least(coalesce(p_grense, 200), 500), 1);
END $$;

CREATE FUNCTION kundetilbud_detalj(p_tenant TEXT, p_tilbud_id UUID)
RETURNS TABLE(nummer INT, kunde_navn TEXT, kunde_maske TEXT, tittel TEXT,
              innledning TEXT, gyldig_til DATE, status TEXT, sum_ore BIGINT,
              purre BOOLEAN, purredager INT, linjer JSONB)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_detalj');
    RETURN QUERY
    SELECT t.nummer, t.kunde_navn, t.kunde_maske, t.tittel, t.innledning,
           t.gyldig_til, t.status, t.sum_ore, t.purre, t.purredager,
           coalesce((SELECT jsonb_agg(jsonb_build_object(
                         'nr', l.nr, 'tekst', l.tekst, 'enhet', l.enhet,
                         'antall', l.antall,
                         'enhetspris_ore', l.enhetspris_ore,
                         'sum_ore', l.sum_ore) ORDER BY l.nr)
                       FROM public.kundetilbud_linje l
                      WHERE l.tenant = t.tenant
                        AND l.tilbud_id = t.tilbud_id), '[]'::jsonb)
      FROM public.kundetilbud t
     WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id;
END $$;

-- LAGRE: nytt, eller et som ennå ikke har gått ut (utkast eller feilet).
-- Linjene erstattes; summen er BASENS — antall × pris, avrundet til hele
-- øre per linje. -> (ny, nummer, sum_ore).
CREATE FUNCTION kundetilbud_lagre(
        p_tenant TEXT, p_tilbud_id UUID, p_kunde_navn TEXT,
        p_kunde_hash TEXT, p_kunde_maske TEXT, p_kunde_ct BYTEA,
        p_kunde_nonce BYTEA, p_kunde_key_id TEXT, p_tittel TEXT,
        p_innledning TEXT, p_gyldig_til DATE, p_linjer JSONB,
        p_purre BOOLEAN, p_purredager INT, p_aktor TEXT)
RETURNS TABLE(ny BOOLEAN, nummer INT, sum_ore BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_status TEXT; v_nummer INT; v_sum BIGINT := 0; v_l JSONB;
        v_nr INT := 0; v_linje BIGINT; v_o RECORD;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_lagre');
    IF jsonb_typeof(coalesce(p_linjer, '[]')) <> 'array'
       OR jsonb_array_length(coalesce(p_linjer, '[]')) NOT BETWEEN 1 AND 100
    THEN
        RAISE EXCEPTION 'kundetilbud_lagre: et tilbud har 1–100 linjer'
            USING ERRCODE = 'check_violation';
    END IF;
    IF p_gyldig_til < CURRENT_DATE THEN
        RAISE EXCEPTION 'kundetilbud_lagre: gyldig til er passert'
            USING ERRCODE = 'check_violation';
    END IF;
    PERFORM pg_advisory_xact_lock(727000270, hashtext(p_tenant));
    SELECT t.status, t.nummer INTO v_status, v_nummer
      FROM public.kundetilbud t
     WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id;
    IF FOUND AND v_status NOT IN ('utkast', 'feilet') THEN
        RAISE EXCEPTION 'kundetilbud_lagre: tilbudet har gått ut (%) og'
                        ' kan ikke endres', v_status
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    ny := v_status IS NULL;
    IF ny THEN
        SELECT o.purre, o.purredager INTO v_o
          FROM public.kundetilbud_oppsett o WHERE o.tenant = p_tenant;
        SELECT coalesce(max(t.nummer), 0) + 1 INTO v_nummer
          FROM public.kundetilbud t WHERE t.tenant = p_tenant;
        INSERT INTO public.kundetilbud
            (tenant, tilbud_id, nummer, kunde_navn, kunde_hash, kunde_maske,
             kunde_ct, kunde_nonce, kunde_key_id, tittel, innledning,
             gyldig_til, purre, purredager, opprettet_av)
        VALUES (p_tenant, p_tilbud_id, v_nummer, btrim(p_kunde_navn),
                p_kunde_hash, p_kunde_maske, p_kunde_ct, p_kunde_nonce,
                p_kunde_key_id, btrim(p_tittel), coalesce(p_innledning, ''),
                p_gyldig_til,
                coalesce(p_purre, v_o.purre, true),
                coalesce(p_purredager, v_o.purredager, 5), p_aktor);
    ELSE
        UPDATE public.kundetilbud t SET
            kunde_navn = btrim(p_kunde_navn),
            -- Adressen byttes bare når den er skrevet inn på nytt: flaten
            -- ser bare masken, og et utkast skal kunne rettes uten at hun
            -- må finne adressen igjen.
            kunde_hash = coalesce(p_kunde_hash, t.kunde_hash),
            kunde_maske = coalesce(p_kunde_maske, t.kunde_maske),
            kunde_ct = coalesce(p_kunde_ct, t.kunde_ct),
            kunde_nonce = coalesce(p_kunde_nonce, t.kunde_nonce),
            kunde_key_id = coalesce(p_kunde_key_id, t.kunde_key_id),
            tittel = btrim(p_tittel),
            innledning = coalesce(p_innledning, ''),
            gyldig_til = p_gyldig_til,
            purre = coalesce(p_purre, t.purre),
            purredager = coalesce(p_purredager, t.purredager),
            status = 'utkast', feil_grunn = NULL, endret = now()
         WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id;
        DELETE FROM public.kundetilbud_linje l
         WHERE l.tenant = p_tenant AND l.tilbud_id = p_tilbud_id;
    END IF;
    FOR v_l IN SELECT * FROM jsonb_array_elements(p_linjer) LOOP
        v_nr := v_nr + 1;
        v_linje := round((v_l->>'antall')::numeric
                         * (v_l->>'enhetspris_ore')::bigint);
        INSERT INTO public.kundetilbud_linje
            (tenant, tilbud_id, nr, tekst, enhet, antall, enhetspris_ore,
             sum_ore)
        VALUES (p_tenant, p_tilbud_id, v_nr, btrim(v_l->>'tekst'),
                coalesce(nullif(btrim(v_l->>'enhet'), ''), 'stk'),
                (v_l->>'antall')::numeric,
                (v_l->>'enhetspris_ore')::bigint, v_linje);
        v_sum := v_sum + v_linje;
    END LOOP;
    UPDATE public.kundetilbud t SET sum_ore = v_sum
     WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id;
    nummer := v_nummer; sum_ore := v_sum;
    RETURN NEXT;
END $$;

-- SEND: et menneskes trykk. Tilbudet legges i kø; planarbeideren sender.
CREATE FUNCTION kundetilbud_send(p_tenant TEXT, p_tilbud_id UUID,
                                 p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v RECORD;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_send');
    SELECT t.status, t.gyldig_til INTO v FROM public.kundetilbud t
     WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF v.status = 'sendes' THEN
        RETURN true;                       -- to trykk er ett brev
    END IF;
    IF v.status NOT IN ('utkast', 'feilet') THEN
        RAISE EXCEPTION 'kundetilbud_send: tilbudet er alt % ', v.status
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF v.gyldig_til < CURRENT_DATE THEN
        RAISE EXCEPTION 'kundetilbud_send: gyldig til er passert'
            USING ERRCODE = 'check_violation';
    END IF;
    UPDATE public.kundetilbud t
       SET status = 'sendes', feil_grunn = NULL, endret = now()
     WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id;
    INSERT INTO public.kundetilbud_sending (tenant, tilbud_id, art)
    VALUES (p_tenant, p_tilbud_id, 'tilbud')
    ON CONFLICT DO NOTHING;
    RETURN true;
END $$;

-- VUNNET ELLER TAPT: firmaets egen dom, etter at tilbudet har gått ut.
-- Da purres det ikke (lenger). Kan settes tilbake til «sendt».
CREATE FUNCTION kundetilbud_avgjor(p_tenant TEXT, p_tilbud_id UUID,
                                   p_status TEXT, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_status TEXT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_avgjor');
    IF p_status NOT IN ('vunnet', 'tapt', 'sendt') THEN
        RAISE EXCEPTION 'kundetilbud_avgjor: ukjent status %', p_status
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT t.status INTO v_status FROM public.kundetilbud t
     WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF v_status NOT IN ('sendt', 'vunnet', 'tapt') THEN
        RAISE EXCEPTION 'kundetilbud_avgjor: tilbudet er ikke sendt (%)',
                        v_status
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    UPDATE public.kundetilbud t
       SET status = p_status,
           avgjort_ts = CASE WHEN p_status = 'sendt' THEN NULL ELSE now() END,
           endret = now()
     WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id;
    -- En påminnelse som sto i kø, skal ikke gå til en kunde som har svart.
    IF p_status <> 'sendt' THEN
        UPDATE public.kundetilbud_sending s
           SET status = 'feilet', grunn = 'avgjort', ferdig_ts = now()
         WHERE s.tenant = p_tenant AND s.tilbud_id = p_tilbud_id
           AND s.art = 'purring' AND s.status = 'koet';
    END IF;
    RETURN true;
END $$;

CREATE FUNCTION kundetilbud_slett(p_tenant TEXT, p_tilbud_id UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_n INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_slett');
    -- Bare det som aldri gikk ut. Et sendt tilbud er et løfte til kunden.
    DELETE FROM public.kundetilbud t
     WHERE t.tenant = p_tenant AND t.tilbud_id = p_tilbud_id
       AND t.status IN ('utkast', 'feilet');
    GET DIAGNOSTICS v_n = ROW_COUNT;
    RETURN v_n > 0;
END $$;

-- ---------------------------------------------------------------------
-- Utsendingen (planarbeideren)
-- ---------------------------------------------------------------------

-- PÅMINNELSENE: tilbud som har ligget ubesvart i N dager, og som fortsatt
-- gjelder. Én per tilbud (indeksen). -> antall lagt i kø.
CREATE FUNCTION kundetilbud_ko_purringer(p_naa TIMESTAMPTZ DEFAULT NULL)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_naa TIMESTAMPTZ := coalesce(p_naa, now()); v_tenanter TEXT[];
        v_t TEXT; v_n INT := 0; v_r INT; v_kontekst TEXT;
BEGIN
    v_kontekst := current_setting('disponit.tenant', true);
    PERFORM set_config('disponit.tenant', '', true);
    SELECT array_agg(DISTINCT t.tenant ORDER BY t.tenant) INTO v_tenanter
      FROM public.kundetilbud t
     WHERE t.status = 'sendt' AND t.purre AND t.purret_ts IS NULL;
    FOREACH v_t IN ARRAY coalesce(v_tenanter, ARRAY[]::TEXT[]) LOOP
        PERFORM set_config('disponit.tenant', v_t, true);
        INSERT INTO public.kundetilbud_sending (tenant, tilbud_id, art)
        SELECT t.tenant, t.tilbud_id, 'purring'
          FROM public.kundetilbud t
         WHERE t.tenant = v_t AND t.status = 'sendt' AND t.purre
           AND t.purret_ts IS NULL
           AND t.sendt_ts + make_interval(days => t.purredager) <= v_naa
           AND t.gyldig_til >= (v_naa AT TIME ZONE 'Europe/Oslo')::date
        ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_r = ROW_COUNT;
        v_n := v_n + v_r;
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    RETURN v_n;
END $$;

CREATE FUNCTION kundetilbud_sendekandidater(p_grense INT DEFAULT 20)
RETURNS TABLE(tenant TEXT, sending_id BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT;
BEGIN
    v_kontekst := current_setting('disponit.tenant', true);
    PERFORM set_config('disponit.tenant', '', true);
    RETURN QUERY
    SELECT s.tenant, s.sending_id FROM public.kundetilbud_sending s
     WHERE s.status = 'koet'
     ORDER BY s.koet_ts, s.sending_id
     LIMIT greatest(least(coalesce(p_grense, 20), 100), 1);
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
END $$;

-- Alt brevet trenger. Adressen er fortsatt kryptert: den åpnes i
-- prosessen som har firmaets nøkkel.
CREATE FUNCTION kundetilbud_for_sending(p_tenant TEXT, p_sending_id BIGINT)
RETURNS TABLE(sending_status TEXT, art TEXT, tilbud_id UUID, status TEXT,
              nummer INT, kunde_navn TEXT, kunde_ct BYTEA, kunde_nonce BYTEA,
              kunde_key_id TEXT, tittel TEXT, innledning TEXT,
              gyldig_til DATE, sum_ore BIGINT, sendt_ts TIMESTAMPTZ,
              linjer JSONB, avsender_navn TEXT, signatur TEXT, mva BOOLEAN)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_for_sending');
    RETURN QUERY
    SELECT s.status, s.art, t.tilbud_id, t.status, t.nummer, t.kunde_navn,
           t.kunde_ct, t.kunde_nonce, t.kunde_key_id, t.tittel, t.innledning,
           t.gyldig_til, t.sum_ore, t.sendt_ts,
           coalesce((SELECT jsonb_agg(jsonb_build_object(
                         'tekst', l.tekst, 'enhet', l.enhet,
                         'antall', l.antall,
                         'enhetspris_ore', l.enhetspris_ore,
                         'sum_ore', l.sum_ore) ORDER BY l.nr)
                       FROM public.kundetilbud_linje l
                      WHERE l.tenant = t.tenant
                        AND l.tilbud_id = t.tilbud_id), '[]'::jsonb),
           coalesce(o.avsender_navn, ''), coalesce(o.signatur, ''),
           coalesce(o.mva, true)
      FROM public.kundetilbud_sending s
      JOIN public.kundetilbud t ON t.tenant = s.tenant
                               AND t.tilbud_id = s.tilbud_id
      LEFT JOIN public.kundetilbud_oppsett o ON o.tenant = s.tenant
     WHERE s.tenant = p_tenant AND s.sending_id = p_sending_id;
END $$;

-- KVITTERINGEN. `p_grunn` NULL = sendt. Et tilbud som feilet, står som
-- «feilet» med grunnen, og kan sendes igjen av et menneske. En påminnelse
-- som feilet, prøves ikke på nytt: én sjanse, så er det firmaets tur.
CREATE FUNCTION kundetilbud_sending_ferdig(p_tenant TEXT, p_sending_id BIGINT,
                                           p_grunn TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v RECORD;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'kundetilbud_sending_ferdig');
    SELECT s.status, s.art, s.tilbud_id INTO v
      FROM public.kundetilbud_sending s
     WHERE s.tenant = p_tenant AND s.sending_id = p_sending_id FOR UPDATE;
    IF NOT FOUND OR v.status <> 'koet' THEN
        RETURN false;                      -- noen andre rakk den først
    END IF;
    UPDATE public.kundetilbud_sending s
       SET status = CASE WHEN p_grunn IS NULL THEN 'sendt' ELSE 'feilet' END,
           grunn = p_grunn, ferdig_ts = now()
     WHERE s.tenant = p_tenant AND s.sending_id = p_sending_id;
    IF v.art = 'tilbud' THEN
        UPDATE public.kundetilbud t
           SET status = CASE WHEN p_grunn IS NULL THEN 'sendt'
                             ELSE 'feilet' END,
               sendt_ts = CASE WHEN p_grunn IS NULL THEN now()
                               ELSE t.sendt_ts END,
               feil_grunn = p_grunn, endret = now()
         WHERE t.tenant = p_tenant AND t.tilbud_id = v.tilbud_id
           AND t.status = 'sendes';
    ELSE
        -- Også en feilet påminnelse «brukes opp»: purret_ts settes, så
        -- køen ikke prøver igjen hvert femte minutt.
        UPDATE public.kundetilbud t SET purret_ts = now(), endret = now()
         WHERE t.tenant = p_tenant AND t.tilbud_id = v.tilbud_id;
    END IF;
    RETURN true;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'prisliste_les(TEXT)',
        'prisliste_sett(TEXT, UUID, TEXT, TEXT, BIGINT, BOOLEAN, TEXT)',
        'kundetilbud_oppsett_les(TEXT)',
        'kundetilbud_oppsett_sett(TEXT, TEXT, TEXT, BOOLEAN, INT, BOOLEAN,'
            ' TEXT)',
        'kundetilbud_liste(TEXT, INT)',
        'kundetilbud_detalj(TEXT, UUID)',
        'kundetilbud_lagre(TEXT, UUID, TEXT, TEXT, TEXT, BYTEA, BYTEA, TEXT,'
            ' TEXT, TEXT, DATE, JSONB, BOOLEAN, INT, TEXT)',
        'kundetilbud_send(TEXT, UUID, TEXT)',
        'kundetilbud_avgjor(TEXT, UUID, TEXT, TEXT)',
        'kundetilbud_slett(TEXT, UUID)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
    FOREACH f IN ARRAY ARRAY[
        'kundetilbud_ko_purringer(TIMESTAMPTZ)',
        'kundetilbud_sendekandidater(INT)',
        'kundetilbud_for_sending(TEXT, BIGINT)',
        'kundetilbud_sending_ferdig(TEXT, BIGINT, TEXT)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles
                    WHERE rolname = 'disponit_plan_arbeider') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s'
                           ' TO disponit_plan_arbeider', f);
        ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
END $$;

RESET ROLE;

-- I tjenestekatalogen (256). Eier: «bestem for meg» — tjenesten er klar
-- og står i standardpakken, som de fire vaktene (263). Hun kan slå den av
-- for alle eller for ett firma under Plattform → Tjenester.
INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('kundetilbud', true, true,
        'Skriv tilbud fra egen prisliste, send fra firmaets postboks, og la '
        'systemet minne kunden på det hvis hun ikke svarer. Et vunnet '
        'tilbud er omsetning.', 'migrasjon:270')
ON CONFLICT (nokkel) DO NOTHING;
