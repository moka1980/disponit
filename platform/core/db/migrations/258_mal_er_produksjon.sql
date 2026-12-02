-- 258 — BRANSJEMALEN ER GYLDIG POLICY FRA REGISTRERINGEN (ADR-013).
--
-- FUNNET 1.12.2026: eier registrerte et nytt firma i produksjon, og
-- neste utrulling ble stoppet av klarsjekken (ADR-009 V2) — firmaet sto
-- på bransjemalen, og malene bærer `status: utkast`. Slik ville det gått
-- for HVER kunde som registrerer seg selv: V3 krever at to personer løfter
-- policyen i Policyadministrasjon, og et nytt enkeltpersonfirma har
-- verken to personer eller den siden. I mellomtiden bandt ikke policyen
-- (produksjon laster bare `produksjon`), og ingen utrulling slapp
-- gjennom.
--
-- DOMMEN (eier 1/12, ADR-013): malen kunden velger ved registrering ER
-- plattformens egen, kontrollert i CI — den fødes som `produksjon`.
-- Kundens EGNE endringer går fortsatt den styrte veien med attestasjon.
--
-- DENNE MIGRASJONEN gjør én ting: gjenvalgsdøren (208) lar radens status
-- følge dokumentets, og bare til `produksjon`. Samme dør, samme vilkår
-- (én urørt bootstrap-rad, ingen utkast, ingen attestasjon). Den brukes
-- nå også til å løfte et firma som alt står på urørt mal — fra
-- API-prosessen, som regner innholdshashen (det kan ikke SQL gjøre likt).
-- Ingen rad flyttes av migrasjonen selv.

CREATE OR REPLACE FUNCTION firma_bootstrap_gjenvalg(p_tenant TEXT,
                                                    p_hash TEXT,
                                                    p_innhold JSONB)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog AS $$
DECLARE v_rader INT; v_rad RECORD; v_n INT; v_status TEXT;
BEGIN
    PERFORM public.krev_tenantkontekst(p_tenant, 'firma_bootstrap_gjenvalg');
    -- SAMME LÅS SOM DEN STYRTE VEIEN (policyadmin: «under policy_hode-
    -- låsen»): et utkast som opprettes samtidig skal enten se det nye
    -- innholdet, eller stenge døren — aldri glippe mellom sjekk og
    -- skriving (CodeRabbit).
    PERFORM 1 FROM public.policy_hode h WHERE h.tenant = p_tenant
       FOR UPDATE;
    SELECT count(*) INTO v_rader FROM public.policyer p
     WHERE p.tenant = p_tenant;
    IF v_rader <> 1 THEN
        RAISE EXCEPTION 'firma_bootstrap_gjenvalg: % har % policyrader — '
                        'bruk den styrte veien', p_tenant, v_rader
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    SELECT p.policy_id, p.versjon, p.aktiv, p.aktiveringskilde, p.status
      INTO v_rad
      FROM public.policyer p WHERE p.tenant = p_tenant;
    IF NOT v_rad.aktiv OR v_rad.aktiveringskilde IS DISTINCT FROM 'bootstrap' THEN
        RAISE EXCEPTION 'firma_bootstrap_gjenvalg: % sin policy er ikke en '
                        'aktiv bootstrap-rad — bruk den styrte veien', p_tenant
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM public.policyutkast u WHERE u.tenant = p_tenant)
       OR EXISTS (SELECT 1 FROM public.aktiveringsattestasjon a
                   WHERE a.tenant = p_tenant) THEN
        RAISE EXCEPTION 'firma_bootstrap_gjenvalg: % har gått den styrte '
                        'veien — bruk den', p_tenant
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    -- Identiteten (policy_id, versjon) må være radens: gjenvalget bytter
    -- fullmaktene, ikke malen.
    -- 258: dokumentet og raden må si det samme om status ETTER byttet —
    -- ellers avviser `hent_aktiv` policyen som korrupt ved hver lesing.
    IF (p_innhold #>> '{meta,status}') IS DISTINCT FROM 'produksjon'
       AND (p_innhold #>> '{meta,status}') IS DISTINCT FROM v_rad.status THEN
        RAISE EXCEPTION 'firma_bootstrap_gjenvalg: dokumentets status (%) '
                        'er verken produksjon eller radens (%)',
                        p_innhold #>> '{meta,status}', v_rad.status
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF (p_innhold #>> '{meta,policy_id}') IS DISTINCT FROM v_rad.policy_id
       OR (p_innhold #>> '{meta,versjon}') IS DISTINCT FROM v_rad.versjon THEN
        RAISE EXCEPTION 'firma_bootstrap_gjenvalg: innholdet bærer en annen '
                        'policy (%/%) enn raden (%/%)',
                        p_innhold #>> '{meta,policy_id}',
                        p_innhold #>> '{meta,versjon}',
                        v_rad.policy_id, v_rad.versjon
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    -- 258: RADENS STATUS FØLGER DOKUMENTETS. Bare oppover: en mal som er
    -- blitt `produksjon`, går aldri tilbake til `utkast` gjennom denne
    -- døren, og ingen annen status enn `produksjon` kan settes her.
    v_status := p_innhold #>> '{meta,status}';
    IF v_status IS DISTINCT FROM 'produksjon' THEN
        v_status := NULL;
    END IF;
    UPDATE public.policyer
       SET innhold = p_innhold, innholds_hash = p_hash,
           status = coalesce(v_status, status),
           bootstrap_aktivert_ts = now()
     WHERE tenant = p_tenant AND aktiv;
    GET DIAGNOSTICS v_n = ROW_COUNT;
    IF v_n <> 1 THEN
        RAISE EXCEPTION 'firma_bootstrap_gjenvalg: % rader oppdatert for %',
                        v_n, p_tenant
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
END $$;
REVOKE ALL ON FUNCTION firma_bootstrap_gjenvalg(TEXT, TEXT, JSONB) FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'disponit') THEN
        GRANT EXECUTE ON FUNCTION
            firma_bootstrap_gjenvalg(TEXT, TEXT, JSONB) TO disponit;
    END IF;
END $$;
