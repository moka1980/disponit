-- 293 — «I DAG» ER DAGEN I OSLO, også i basen.
--
-- Basen går i UTC, og `current_date` er derfor gårsdagen den første timen
-- etter midnatt norsk tid (to timer om sommeren). I Risiko ble et tiltak
-- «utført i dag» og en vernerunde «i dag» avvist som fram i tid når noen
-- førte dem rett etter midnatt, og i Tilbud gikk et tilbud som var gyldig
-- til i går, gjennom den samme timen.
--
-- Dørene under regner nå dagen slik API-et gjør (`datetime.now(OSLO)`,
-- 31/12): `(now() AT TIME ZONE 'Europe/Oslo')::date`.
--
-- KROPPENE SKRIVES IKKE AV PÅ NYTT. Hver dør leses ut slik den STÅR
-- (`pg_get_functiondef`), det ene ordet byttes, og døra legges tilbake med
-- `CREATE OR REPLACE` — eier, rettigheter og `search_path` står urørt. En
-- avskrift på 250 linjer ville vært en ny sjanse til å miste en linje fra
-- 270, 271 eller 275.
--
-- Blokka STOPPER hvis en dør mangler, hvis ordet ikke sto der, eller hvis
-- det fortsatt står der etterpå — ei dør som ikke ble rettet, skal ikke
-- se rettet ut.
--
-- De sertifiserte registermodulene er IKKE med: de er målt slik de står.
-- ============================================================

SET LOCAL ROLE disponit_m37_claimer;

DO $$
DECLARE
    v_navn TEXT;
    v_oid  OID;
    v_def  TEXT;
    v_ny   TEXT;
BEGIN
    FOREACH v_navn IN ARRAY ARRAY[
        'kundetilbud_lagre', 'kundetilbud_send',
        'risiko_liste', 'risiko_sett_status',
        'risiko_gjennomganger', 'risiko_gjennomgang_ny']
    LOOP
        BEGIN
            SELECT p.oid INTO STRICT v_oid
              FROM pg_catalog.pg_proc p
              JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
             WHERE n.nspname = 'public' AND p.proname = v_navn;
        EXCEPTION WHEN no_data_found OR too_many_rows THEN
            RAISE EXCEPTION '293: fant ikke nøyaktig én dør %', v_navn;
        END;
        v_def := pg_catalog.pg_get_functiondef(v_oid);
        v_ny := pg_catalog.regexp_replace(v_def, '\mcurrent_date\M',
            '((pg_catalog.now() AT TIME ZONE ''Europe/Oslo'')::date)', 'gi');
        IF v_ny = v_def THEN
            RAISE EXCEPTION '293: % bruker ikke current_date', v_navn;
        END IF;
        IF v_ny ~* '\mcurrent_date\M' THEN
            RAISE EXCEPTION '293: % har fortsatt current_date', v_navn;
        END IF;
        EXECUTE v_ny;
    END LOOP;
END $$;

RESET ROLE;
