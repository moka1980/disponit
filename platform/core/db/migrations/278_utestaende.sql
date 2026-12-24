-- 278 — UTESTÅENDE: fakturaene kundene ikke har betalt, for firmaene med
-- den enkle menyen.
--
-- Eier 25/12/2026, om Kundefordringer: «Varsle + send med ett klikk».
--
-- HVORFOR IKKE M-23 (fordringsregisteret, 104/146/147): purringene der går
-- gjennom policy, purreplan og plattformens utfører. Et firma som
-- registrerer seg i dag, har ingen av delene — samme grunn som 270 ga for
-- tilbudene. M-23 står urørt; dette er en egen, enkel tjeneste.
--
-- HVA DEN ER:
--   utestaende_faktura   én ubetalt faktura: kunde, beløp, forfall
--   utestaende_sending   køen: påminnelsene firmaet har trykket «Send» på
--   utestaende_oppsett   avsendernavn, signatur, betalingsopplysninger
--
-- INGENTING GÅR UT AV SEG SELV. Dagen etter forfall — og én gang til etter
-- fjorten dager — får administratorene et varsel. Påminnelsen til kunden
-- sendes bare når et menneske trykker, fra firmaets EGEN postboks (som
-- tilbudene i 270). Høyst tre per faktura, og aldri to samme uke. Ingen
-- gebyr, ingen inkassovarsel: det er brev med formkrav, og de hører
-- hjemme i regnskapssystemet eller hos et inkassobyrå.
--
-- KUNDENS ADRESSE er valgfri (uten den kan firmaet fortsatt få varselet)
-- og lagres kryptert med firmaets nøkkel; flaten ser bare masken.

CREATE TABLE utestaende_faktura (
    tenant         TEXT NOT NULL CHECK (length(btrim(tenant)) > 0),
    faktura_id     UUID NOT NULL,
    fakturanr      TEXT NOT NULL CHECK (fakturanr ~ '[^[:space:]]'
                                        AND length(fakturanr) <= 40),
    kunde_navn     TEXT NOT NULL CHECK (kunde_navn ~ '[^[:space:]]'
                                        AND length(kunde_navn) <= 200),
    kunde_hash     TEXT CHECK (kunde_hash ~ '^[0-9a-f]{64}$'),
    kunde_maske    TEXT CHECK (length(kunde_maske) BETWEEN 3 AND 254),
    kunde_ct       BYTEA,
    kunde_nonce    BYTEA,
    kunde_key_id   TEXT,
    belop_ore      BIGINT NOT NULL
                   CHECK (belop_ore BETWEEN 1 AND 100000000000),
    forfall        DATE NOT NULL,
    merknad        TEXT NOT NULL DEFAULT '' CHECK (length(merknad) <= 500),
    status         TEXT NOT NULL DEFAULT 'apen'
                   CHECK (status IN ('apen', 'betalt', 'avskrevet')),
    betalt_dato    DATE,
    purret_antall  INT NOT NULL DEFAULT 0 CHECK (purret_antall BETWEEN 0 AND 3),
    sist_purret_ts TIMESTAMPTZ,
    feil_grunn     TEXT CHECK (feil_grunn IS NULL
                               OR feil_grunn ~ '^[a-z0-9_]{2,40}$'),
    opprettet      TIMESTAMPTZ NOT NULL DEFAULT now(),
    opprettet_av   TEXT NOT NULL,
    endret         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT utestaende_faktura_pk PRIMARY KEY (tenant, faktura_id),
    CONSTRAINT utestaende_fakturanr UNIQUE (tenant, fakturanr),
    -- Adressen er hel eller fraværende — aldri en maske uten chiffertekst.
    CONSTRAINT utestaende_adresse_hel CHECK (
        (kunde_hash IS NULL AND kunde_maske IS NULL AND kunde_ct IS NULL
         AND kunde_nonce IS NULL AND kunde_key_id IS NULL)
        OR (kunde_hash IS NOT NULL AND kunde_maske IS NOT NULL
            AND kunde_ct IS NOT NULL AND kunde_nonce IS NOT NULL
            AND kunde_key_id IS NOT NULL)),
    CONSTRAINT utestaende_betalt_har_dato CHECK (
        (status = 'betalt') = (betalt_dato IS NOT NULL))
);
CREATE INDEX utestaende_faktura_apne
    ON utestaende_faktura (tenant, status, forfall);

CREATE TABLE utestaende_sending (
    tenant      TEXT NOT NULL,
    sending_id  BIGINT GENERATED ALWAYS AS IDENTITY,
    faktura_id  UUID NOT NULL,
    status      TEXT NOT NULL DEFAULT 'koet'
                CHECK (status IN ('koet', 'sendt', 'feilet')),
    grunn       TEXT CHECK (grunn IS NULL OR grunn ~ '^[a-z0-9_]{2,40}$'),
    koet_ts     TIMESTAMPTZ NOT NULL DEFAULT now(),
    koet_av     TEXT NOT NULL,
    ferdig_ts   TIMESTAMPTZ,
    CONSTRAINT utestaende_sending_pk PRIMARY KEY (tenant, sending_id),
    CONSTRAINT utestaende_sending_fk FOREIGN KEY (tenant, faktura_id)
        REFERENCES utestaende_faktura (tenant, faktura_id) ON DELETE CASCADE
);
-- HØYST ÉN I KØ per faktura: to trykk på «Send» er ett brev.
CREATE UNIQUE INDEX utestaende_sending_en_i_ko
    ON utestaende_sending (tenant, faktura_id) WHERE status = 'koet';

CREATE TABLE utestaende_oppsett (
    tenant          TEXT PRIMARY KEY CHECK (length(btrim(tenant)) > 0),
    avsender_navn   TEXT NOT NULL DEFAULT ''
                    CHECK (length(avsender_navn) <= 120),
    signatur        TEXT NOT NULL DEFAULT '' CHECK (length(signatur) <= 500),
    -- Kontonummer, Vipps, KID-forklaring: det kunden trenger for å betale.
    betalingsinfo   TEXT NOT NULL DEFAULT ''
                    CHECK (length(betalingsinfo) <= 300),
    endret          TIMESTAMPTZ NOT NULL DEFAULT now(),
    endret_av       TEXT NOT NULL
);

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['utestaende_faktura', 'utestaende_sending',
                             'utestaende_oppsett']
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

-- De to sveipene går firma for firma, men må først vite HVILKE som har
-- noe i kø eller noe forfalt. Samme form som 270 og 277.
CREATE POLICY utestaende_koliste ON utestaende_sending
    FOR SELECT TO disponit_m37_claimer
    USING (nullif(current_setting('disponit.tenant', true), '') IS NULL);
CREATE POLICY utestaende_forfallsliste ON utestaende_faktura
    FOR SELECT TO disponit_m37_claimer
    USING (nullif(current_setting('disponit.tenant', true), '') IS NULL);

-- Varselarten, utvidet additivt (277-formen, ordrett).
DO $$
DECLARE r RECORD; def TEXT;
BEGIN
    FOR r IN SELECT conname, pg_get_constraintdef(oid) AS def
               FROM pg_constraint
              WHERE conrelid = 'varsel'::regclass
                AND conname = 'varsel_art_chk'
    LOOP
        CONTINUE WHEN r.def LIKE '%''faktura_forfalt''%';
        EXECUTE format('ALTER TABLE varsel DROP CONSTRAINT %I', r.conname);
        def := regexp_replace(r.def, '\]\)\)\)$',
                              format(', %L::text])))', 'faktura_forfalt'));
        IF def NOT LIKE '%''faktura_forfalt''%' THEN
            RAISE EXCEPTION '278: kunne ikke utvide % — uventet'
                ' definisjonsform: %', r.conname, r.def;
        END IF;
        EXECUTE 'ALTER TABLE varsel ADD CONSTRAINT '
             || quote_ident(r.conname) || ' ' || def;
    END LOOP;
END $$;

SET LOCAL ROLE disponit_m37_claimer;

-- ---------------------------------------------------------------------
-- Oppsettet
-- ---------------------------------------------------------------------
CREATE FUNCTION utestaende_oppsett_les(p_tenant TEXT)
RETURNS TABLE(avsender_navn TEXT, signatur TEXT, betalingsinfo TEXT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_oppsett_les');
    RETURN QUERY
    SELECT o.avsender_navn, o.signatur, o.betalingsinfo
      FROM public.utestaende_oppsett o WHERE o.tenant = p_tenant;
END $$;

CREATE FUNCTION utestaende_oppsett_sett(p_tenant TEXT, p_navn TEXT,
                                        p_signatur TEXT, p_betaling TEXT,
                                        p_aktor TEXT)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_oppsett_sett');
    INSERT INTO public.utestaende_oppsett (tenant, avsender_navn, signatur,
                                           betalingsinfo, endret_av)
    VALUES (p_tenant, btrim(coalesce(p_navn, '')), coalesce(p_signatur, ''),
            btrim(coalesce(p_betaling, '')), p_aktor)
    ON CONFLICT (tenant) DO UPDATE SET
        avsender_navn = EXCLUDED.avsender_navn,
        signatur = EXCLUDED.signatur,
        betalingsinfo = EXCLUDED.betalingsinfo,
        endret = now(), endret_av = EXCLUDED.endret_av;
END $$;

-- ---------------------------------------------------------------------
-- Fakturaene
-- ---------------------------------------------------------------------
CREATE FUNCTION utestaende_liste(p_tenant TEXT, p_grense INT)
RETURNS TABLE(faktura_id UUID, fakturanr TEXT, kunde_navn TEXT,
              kunde_maske TEXT, belop_ore BIGINT, forfall DATE, merknad TEXT,
              status TEXT, betalt_dato DATE, purret_antall INT,
              sist_purret_ts TIMESTAMPTZ, feil_grunn TEXT, i_ko BOOLEAN,
              opprettet TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_liste');
    RETURN QUERY
    SELECT f.faktura_id, f.fakturanr, f.kunde_navn, f.kunde_maske,
           f.belop_ore, f.forfall, f.merknad, f.status, f.betalt_dato,
           f.purret_antall, f.sist_purret_ts, f.feil_grunn,
           EXISTS (SELECT 1 FROM public.utestaende_sending s
                    WHERE s.tenant = f.tenant
                      AND s.faktura_id = f.faktura_id
                      AND s.status = 'koet'),
           f.opprettet
      FROM public.utestaende_faktura f WHERE f.tenant = p_tenant
     -- Åpne først, eldste forfall øverst; så de som er gjort opp.
     ORDER BY (f.status <> 'apen'), f.forfall, f.fakturanr
     LIMIT greatest(least(coalesce(p_grense, 500), 1000), 1);
END $$;

-- LAGRE: ny, eller rett en som fortsatt er åpen. Adressen byttes bare når
-- den er skrevet inn på nytt (flaten ser bare masken); `p_fjern_adresse`
-- tar den bort. -> ny.
CREATE FUNCTION utestaende_lagre(
        p_tenant TEXT, p_faktura_id UUID, p_fakturanr TEXT,
        p_kunde_navn TEXT, p_kunde_hash TEXT, p_kunde_maske TEXT,
        p_kunde_ct BYTEA, p_kunde_nonce BYTEA, p_kunde_key_id TEXT,
        p_fjern_adresse BOOLEAN, p_belop_ore BIGINT, p_forfall DATE,
        p_merknad TEXT, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_status TEXT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_lagre');
    PERFORM pg_advisory_xact_lock(727000278, hashtext(p_tenant));
    SELECT f.status INTO v_status FROM public.utestaende_faktura f
     WHERE f.tenant = p_tenant AND f.faktura_id = p_faktura_id FOR UPDATE;
    IF NOT FOUND THEN
        IF (SELECT count(*) FROM public.utestaende_faktura f
             WHERE f.tenant = p_tenant) >= 5000 THEN
            RAISE EXCEPTION 'utestaende_lagre: lista er full (5000)'
                USING ERRCODE = 'check_violation';
        END IF;
        INSERT INTO public.utestaende_faktura
            (tenant, faktura_id, fakturanr, kunde_navn, kunde_hash,
             kunde_maske, kunde_ct, kunde_nonce, kunde_key_id, belop_ore,
             forfall, merknad, opprettet_av)
        VALUES (p_tenant, p_faktura_id, btrim(p_fakturanr),
                btrim(p_kunde_navn), p_kunde_hash, p_kunde_maske, p_kunde_ct,
                p_kunde_nonce, p_kunde_key_id, p_belop_ore, p_forfall,
                btrim(coalesce(p_merknad, '')), p_aktor);
        RETURN true;
    END IF;
    IF v_status <> 'apen' THEN
        RAISE EXCEPTION 'utestaende_lagre: fakturaen er % og kan ikke'
                        ' endres', v_status
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    UPDATE public.utestaende_faktura f SET
        fakturanr = btrim(p_fakturanr),
        kunde_navn = btrim(p_kunde_navn),
        kunde_hash = CASE WHEN p_fjern_adresse THEN NULL
                          ELSE coalesce(p_kunde_hash, f.kunde_hash) END,
        kunde_maske = CASE WHEN p_fjern_adresse THEN NULL
                           ELSE coalesce(p_kunde_maske, f.kunde_maske) END,
        kunde_ct = CASE WHEN p_fjern_adresse THEN NULL
                        ELSE coalesce(p_kunde_ct, f.kunde_ct) END,
        kunde_nonce = CASE WHEN p_fjern_adresse THEN NULL
                           ELSE coalesce(p_kunde_nonce, f.kunde_nonce) END,
        kunde_key_id = CASE WHEN p_fjern_adresse THEN NULL
                            ELSE coalesce(p_kunde_key_id, f.kunde_key_id) END,
        belop_ore = p_belop_ore, forfall = p_forfall,
        merknad = btrim(coalesce(p_merknad, '')),
        feil_grunn = NULL, endret = now()
     WHERE f.tenant = p_tenant AND f.faktura_id = p_faktura_id;
    RETURN false;
END $$;

-- SEND PÅMINNELSE: et menneskes trykk. Legges i kø; planarbeideren sender
-- fra firmaets postboks. Reglene står HER, ikke i flaten:
--   * fakturaen er åpen og forfalt,
--   * kunden har en adresse,
--   * høyst tre påminnelser, og minst sju døgn mellom dem.
CREATE FUNCTION utestaende_purr(p_tenant TEXT, p_faktura_id UUID,
                                p_aktor TEXT, p_naa TIMESTAMPTZ DEFAULT NULL)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v RECORD; v_naa TIMESTAMPTZ := coalesce(p_naa, now());
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_purr');
    SELECT f.status, f.forfall, f.kunde_ct, f.purret_antall,
           f.sist_purret_ts INTO v
      FROM public.utestaende_faktura f
     WHERE f.tenant = p_tenant AND f.faktura_id = p_faktura_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF EXISTS (SELECT 1 FROM public.utestaende_sending s
                WHERE s.tenant = p_tenant AND s.faktura_id = p_faktura_id
                  AND s.status = 'koet') THEN
        RETURN true;                       -- to trykk er ett brev
    END IF;
    IF v.status <> 'apen'
       OR v.forfall >= (v_naa AT TIME ZONE 'Europe/Oslo')::date
       OR v.kunde_ct IS NULL
       OR v.purret_antall >= 3
       OR (v.sist_purret_ts IS NOT NULL
           AND v.sist_purret_ts > v_naa - interval '7 days') THEN
        RAISE EXCEPTION 'utestaende_purr: fakturaen kan ikke purres nå'
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    UPDATE public.utestaende_faktura f SET feil_grunn = NULL, endret = now()
     WHERE f.tenant = p_tenant AND f.faktura_id = p_faktura_id;
    INSERT INTO public.utestaende_sending (tenant, faktura_id, koet_av)
    VALUES (p_tenant, p_faktura_id, p_aktor)
    ON CONFLICT DO NOTHING;
    RETURN true;
END $$;

-- BETALT, AVSKREVET — eller tilbake til åpen når det var feil.
CREATE FUNCTION utestaende_avgjor(p_tenant TEXT, p_faktura_id UUID,
                                  p_status TEXT, p_dato DATE, p_aktor TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_idag DATE := (now() AT TIME ZONE 'Europe/Oslo')::date;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_avgjor');
    IF p_status NOT IN ('apen', 'betalt', 'avskrevet') THEN
        RAISE EXCEPTION 'utestaende_avgjor: ukjent status %', p_status
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF p_status = 'betalt' AND coalesce(p_dato, v_idag) > v_idag THEN
        RAISE EXCEPTION 'utestaende_avgjor: betalt i framtiden'
            USING ERRCODE = 'check_violation';
    END IF;
    UPDATE public.utestaende_faktura f
       SET status = p_status,
           betalt_dato = CASE WHEN p_status = 'betalt'
                              THEN coalesce(p_dato, v_idag) END,
           endret = now()
     WHERE f.tenant = p_tenant AND f.faktura_id = p_faktura_id;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    -- En påminnelse i kø skal ikke gå til en kunde som har betalt.
    IF p_status <> 'apen' THEN
        UPDATE public.utestaende_sending s
           SET status = 'feilet', grunn = 'avgjort', ferdig_ts = now()
         WHERE s.tenant = p_tenant AND s.faktura_id = p_faktura_id
           AND s.status = 'koet';
    END IF;
    RETURN true;
END $$;

-- SLETT: bare en faktura det aldri er sendt noe om (en skrivefeil). Har
-- kunden fått en påminnelse, er historien verdt å beholde — da avskrives
-- eller betales den.
CREATE FUNCTION utestaende_slett(p_tenant TEXT, p_faktura_id UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_antall INT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_slett');
    SELECT f.purret_antall INTO v_antall FROM public.utestaende_faktura f
     WHERE f.tenant = p_tenant AND f.faktura_id = p_faktura_id FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF v_antall > 0 THEN
        RAISE EXCEPTION 'utestaende_slett: kunden har fått påminnelse'
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    DELETE FROM public.utestaende_faktura f
     WHERE f.tenant = p_tenant AND f.faktura_id = p_faktura_id;
    RETURN true;
END $$;

-- ---------------------------------------------------------------------
-- Utsendingen (planarbeideren)
-- ---------------------------------------------------------------------
CREATE FUNCTION utestaende_sendekandidater(p_grense INT DEFAULT 20)
RETURNS TABLE(tenant TEXT, sending_id BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT;
BEGIN
    v_kontekst := current_setting('disponit.tenant', true);
    PERFORM set_config('disponit.tenant', '', true);
    RETURN QUERY
    SELECT s.tenant, s.sending_id FROM public.utestaende_sending s
     WHERE s.status = 'koet'
     ORDER BY s.koet_ts, s.sending_id
     LIMIT greatest(least(coalesce(p_grense, 20), 100), 1);
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
END $$;

-- Alt brevet trenger. Adressen er fortsatt kryptert: den åpnes i
-- prosessen som har firmaets nøkkel.
CREATE FUNCTION utestaende_for_sending(p_tenant TEXT, p_sending_id BIGINT)
RETURNS TABLE(sending_status TEXT, faktura_id UUID, status TEXT,
              fakturanr TEXT, kunde_navn TEXT, kunde_ct BYTEA,
              kunde_nonce BYTEA, kunde_key_id TEXT, belop_ore BIGINT,
              forfall DATE, purret_antall INT, avsender_navn TEXT,
              signatur TEXT, betalingsinfo TEXT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_for_sending');
    RETURN QUERY
    SELECT s.status, f.faktura_id, f.status, f.fakturanr, f.kunde_navn,
           f.kunde_ct, f.kunde_nonce, f.kunde_key_id, f.belop_ore, f.forfall,
           f.purret_antall, coalesce(o.avsender_navn, ''),
           coalesce(o.signatur, ''), coalesce(o.betalingsinfo, '')
      FROM public.utestaende_sending s
      JOIN public.utestaende_faktura f ON f.tenant = s.tenant
                                      AND f.faktura_id = s.faktura_id
      LEFT JOIN public.utestaende_oppsett o ON o.tenant = s.tenant
     WHERE s.tenant = p_tenant AND s.sending_id = p_sending_id;
END $$;

-- KVITTERINGEN. `p_grunn` NULL = sendt, og bare da teller påminnelsen. En
-- som feilet, står på fakturaen med grunnen, og et menneske kan trykke
-- igjen.
CREATE FUNCTION utestaende_sending_ferdig(p_tenant TEXT, p_sending_id BIGINT,
                                          p_grunn TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v RECORD;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'utestaende_sending_ferdig');
    SELECT s.status, s.faktura_id INTO v FROM public.utestaende_sending s
     WHERE s.tenant = p_tenant AND s.sending_id = p_sending_id FOR UPDATE;
    IF NOT FOUND OR v.status <> 'koet' THEN
        RETURN false;                      -- noen andre rakk den først
    END IF;
    UPDATE public.utestaende_sending s
       SET status = CASE WHEN p_grunn IS NULL THEN 'sendt' ELSE 'feilet' END,
           grunn = p_grunn, ferdig_ts = now()
     WHERE s.tenant = p_tenant AND s.sending_id = p_sending_id;
    IF p_grunn IS NULL THEN
        UPDATE public.utestaende_faktura f
           SET purret_antall = least(f.purret_antall + 1, 3),
               sist_purret_ts = now(), feil_grunn = NULL, endret = now()
         WHERE f.tenant = p_tenant AND f.faktura_id = v.faktura_id;
    ELSIF p_grunn <> 'avgjort' THEN
        UPDATE public.utestaende_faktura f
           SET feil_grunn = p_grunn, endret = now()
         WHERE f.tenant = p_tenant AND f.faktura_id = v.faktura_id;
    END IF;
    RETURN true;
END $$;

-- ---------------------------------------------------------------------
-- Varselet til firmaet (ryddejobben)
-- ---------------------------------------------------------------------

-- Ett firma. To varsler per faktura: dagen etter forfall, og når den har
-- stått fjorten dager. Hendelsen er forfallsdatoen (+ «:14»), så et
-- gjenspill er en no-op og et flyttet forfall gir et nytt varsel. Vinduet
-- er sju dager: en faktura som legges inn lenge etter forfall, varsles
-- ikke for noe firmaet alt vet.
CREATE FUNCTION utestaende_forfalt_for_tenant(p_tenant TEXT, p_idag DATE)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE r RECORD; v_kanal TEXT; v_rader INT; v_n INT := 0;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant,
                                       'utestaende_forfalt_for_tenant');
    FOR r IN
        SELECT f.faktura_id, f.fakturanr, f.kunde_navn, f.belop_ore,
               f.forfall, (p_idag - f.forfall) >= 14 AS andre, m.bruker_id
          FROM public.utestaende_faktura f
          JOIN public.brukermedlemskap m
            ON m.tenant = p_tenant AND m.aktiv
           AND 'admin' = ANY (m.roller)
         WHERE f.tenant = p_tenant AND f.status = 'apen'
           AND (f.forfall BETWEEN p_idag - 7 AND p_idag - 1
                OR f.forfall BETWEEN p_idag - 21 AND p_idag - 14)
         ORDER BY f.forfall, f.faktura_id, m.bruker_id
    LOOP
        PERFORM pg_advisory_xact_lock(
            615774026, hashtext(p_tenant || E'\x1f' || r.bruker_id));
        SELECT vv.kanal INTO v_kanal FROM public.varselvalg vv
         WHERE vv.tenant = p_tenant AND vv.bruker_id = r.bruker_id;
        INSERT INTO public.varsel (tenant, bruker_id, art, ressurs_type,
                                   ressurs_id, hendelse, tekstnokkel,
                                   parametre, epost_status)
        VALUES (p_tenant, r.bruker_id, 'faktura_forfalt', 'plikt',
                'faktura:' || r.faktura_id::text,
                to_char(r.forfall, 'YYYY-MM-DD')
                    || CASE WHEN r.andre THEN ':14' ELSE '' END,
                CASE WHEN r.andre THEN 'varsel.faktura_forfalt_14'
                     ELSE 'varsel.faktura_forfalt' END,
                jsonb_build_object(
                    'fakturanr', r.fakturanr, 'kunde', r.kunde_navn,
                    'belop', replace(to_char(r.belop_ore / 100.0,
                                             'FM999999999990.00'),
                                     '.', ','),
                    'forfall', to_char(r.forfall, 'DD.MM.YYYY')),
                CASE WHEN COALESCE(v_kanal, 'epost_og_portal') = 'kun_portal'
                     THEN 'ikke_aktuelt' ELSE 'koet' END)
            ON CONFLICT DO NOTHING;
        GET DIAGNOSTICS v_rader = ROW_COUNT;
        v_n := v_n + v_rader;
    END LOOP;
    RETURN v_n;
END $$;

-- SVEIPEN. Mellom 07 og 19 norsk tid. p_naa finnes for porten.
CREATE FUNCTION utestaende_koe_forfalt(p_grense INT DEFAULT 500,
                                       p_naa TIMESTAMPTZ DEFAULT now())
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_kontekst TEXT; v_aktor TEXT; v_lokal TIMESTAMP;
        v_tenanter TEXT[]; v_t TEXT; v_n INT := 0;
BEGIN
    v_lokal := coalesce(p_naa, now()) AT TIME ZONE 'Europe/Oslo';
    IF EXTRACT(HOUR FROM v_lokal) NOT BETWEEN 7 AND 18 THEN
        RETURN 0;
    END IF;
    v_kontekst := current_setting('disponit.tenant', true);
    v_aktor := current_setting('disponit.aktor', true);
    -- TENANTLISTEN MATERIALISERES FØR konteksten bindes (096-lærdommen).
    PERFORM set_config('disponit.tenant', '', true);
    SELECT array_agg(DISTINCT f.tenant ORDER BY f.tenant)
      INTO v_tenanter
      FROM public.utestaende_faktura f
     WHERE f.status = 'apen'
       AND f.forfall BETWEEN v_lokal::date - 21 AND v_lokal::date - 1;
    FOREACH v_t IN ARRAY COALESCE(v_tenanter, ARRAY[]::TEXT[]) LOOP
        EXIT WHEN v_n >= greatest(coalesce(p_grense, 500), 1);
        PERFORM set_config('disponit.tenant', v_t, true);
        PERFORM set_config('disponit.aktor', 'fakturavarsel', true);
        v_n := v_n + public.utestaende_forfalt_for_tenant(v_t,
                                                           v_lokal::date);
    END LOOP;
    PERFORM set_config('disponit.tenant', coalesce(v_kontekst, ''), true);
    PERFORM set_config('disponit.aktor', coalesce(v_aktor, ''), true);
    RETURN v_n;
END $$;

DO $$
DECLARE f TEXT;
BEGIN
    FOREACH f IN ARRAY ARRAY[
        'utestaende_oppsett_les(TEXT)',
        'utestaende_oppsett_sett(TEXT, TEXT, TEXT, TEXT, TEXT)',
        'utestaende_liste(TEXT, INT)',
        'utestaende_lagre(TEXT, UUID, TEXT, TEXT, TEXT, TEXT, BYTEA, BYTEA,'
            ' TEXT, BOOLEAN, BIGINT, DATE, TEXT, TEXT)',
        'utestaende_purr(TEXT, UUID, TEXT, TIMESTAMPTZ)',
        'utestaende_avgjor(TEXT, UUID, TEXT, DATE, TEXT)',
        'utestaende_slett(TEXT, UUID)']
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO disponit', f);
        END IF;
    END LOOP;
    FOREACH f IN ARRAY ARRAY[
        'utestaende_sendekandidater(INT)',
        'utestaende_for_sending(TEXT, BIGINT)',
        'utestaende_sending_ferdig(TEXT, BIGINT, TEXT)']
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

REVOKE ALL ON FUNCTION utestaende_forfalt_for_tenant(TEXT, DATE) FROM PUBLIC;
REVOKE ALL ON FUNCTION utestaende_koe_forfalt(INT, TIMESTAMPTZ) FROM PUBLIC;

-- SVEIPEN ER KRYSS-TENANT: ryddekontoen eier jobben der den finnes
-- (193/277-formen, ordrett).
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit_domener') THEN
        GRANT EXECUTE ON FUNCTION utestaende_koe_forfalt(INT, TIMESTAMPTZ)
            TO disponit_domener;
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
            REVOKE EXECUTE ON FUNCTION utestaende_koe_forfalt(INT, TIMESTAMPTZ)
                FROM disponit;
        END IF;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION utestaende_koe_forfalt(INT, TIMESTAMPTZ)
            TO disponit;
    END IF;
END $$;

RESET ROLE;

-- I tjenestekatalogen (256) — IKKE klar og ikke i standardpakken. Eieren
-- åpner den selv under Plattform → Tjenester når han har prøvd den.
INSERT INTO plattform_tjeneste (nokkel, klar, standard, begrunnelse,
                                endret_av)
VALUES ('utestaende', false, false, '', 'migrasjon:278')
ON CONFLICT (nokkel) DO NOTHING;
