"""Testoppsett: finn repo-rot og gjør core importerbar + policies synlig."""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CORE = REPO_ROOT / "platform" / "core"
POLICIES = REPO_ROOT / "policies"
sys.path.insert(0, str(CORE))
# PR-015: driftslaget ligger ved siden av core (`platform/drift`), ikke inni
# det. Arbeiderne er timerdrevne prosesser, ikke en del av forespørselsveien —
# og den statiske porten «api/ importerer aldri m37/» finnes nettopp for å
# holde arbeid ute av request-veien. Å legge dem under `core/api` ville gjort
# den grensen uleselig.
sys.path.insert(0, str(REPO_ROOT / "platform"))


# ---------------------------------------------------------------------------
# 256: TJENESTESTYRINGEN I TESTBASEN.
#
# Migrasjonen sår katalogen med fire klare tjenester; resten er stengt
# for kunder. Modulportene (m5 … m57) tester MODULENE gjennom en vanlig
# kundeøkt, og de skal ikke måtte kjenne tjenestesperren: her åpnes
# resten av katalogen, merket så den kan skilles fra såingen.
#
# Sperren selv har sin egen port (`test_tjenestestyring_port`), som
# setter katalogen tilbake til såingen mens den måler.
# ---------------------------------------------------------------------------
TESTAAPNET = "test: åpnet av conftest for modulportene"


def aapne_katalogen(conn) -> None:
    conn.execute(
        "UPDATE plattform_tjeneste SET klar = true, standard = true,"
        " begrunnelse = %s WHERE NOT klar", (TESTAAPNET,))


def lukk_katalogen(conn) -> None:
    conn.execute(
        "UPDATE plattform_tjeneste SET klar = false, standard = false,"
        " begrunnelse = '' WHERE begrunnelse = %s", (TESTAAPNET,))


def _migratorkobling():
    import os
    dsn = (os.environ.get("DISPONIT_TEST_MIGRATOR_DSN")
           or os.environ.get("DISPONIT_TEST_DSN"))
    if not dsn:
        return None
    try:
        from db.pg import koble
        return koble(dsn)
    except Exception:                                     # noqa: BLE001
        return None


def pytest_sessionstart(session):
    m = _migratorkobling()
    if m is None:
        return
    try:
        if m.execute("SELECT to_regclass('public.plattform_tjeneste')"
                     ).fetchone()[0] is not None:
            aapne_katalogen(m)
            m.commit()
    except Exception:                                     # noqa: BLE001
        pass
    finally:
        m.close()
