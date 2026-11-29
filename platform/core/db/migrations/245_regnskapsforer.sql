-- 245 — REGNSKAPSFØREREN: en rolle som leverer fristene, og ikke mer.
--
-- Eier 29/11: «gjør punktene etter hverandre» — punkt 1. «Hvem gjør hva»
-- (244) ga fristene til den som gjør dem, men bare `admin` kunne KVITTERE
-- en frist. Kunden måtte gi regnskapsføreren hele firmaet for at hun
-- skulle kunne si «levert».
--
-- TO NYE SCOPES (`api/autorisasjon.py` er autoriteten, dette er speilet —
-- port 26 i `test_gate14b` måler de to mot hverandre):
--
-- * `frist:read`  — Frister-siden og årsrapporten. Alle roller som fra før
--   leste fristene gjennom `decisions:read`, får det.
-- * `frist:lever` — kvitteringen. `admin` og den nye rollen.
--
-- Rollen `regnskapsforer` har de to, pluss `firma:blimed` som alle roller
-- har (200). Den har BEVISST ikke `decisions:read`.
--
-- INVITASJONEN (194) godtar en rolle når den står i `rolle_scope`, så
-- administratoren kan invitere en regnskapsfører fra samme skjema som før.
-- ============================================================

INSERT INTO rolle_scope (rolle, scope) VALUES
    ('leser',             'frist:read'),
    ('sikkerhet',         'frist:read'),
    ('admin',             'frist:read'),
    ('admin',             'frist:lever'),
    ('godkjenner',        'frist:read'),
    ('policyforvalter',   'frist:read'),
    ('domeneadjudikator', 'frist:read'),
    ('regnskapsforer',    'firma:blimed'),
    ('regnskapsforer',    'frist:read'),
    ('regnskapsforer',    'frist:lever')
ON CONFLICT DO NOTHING;
