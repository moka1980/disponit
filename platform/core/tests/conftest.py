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


_KATALOGKOBLING = [None]


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _aapen_tjenestekatalog():
    """FØR HVER TEST, ikke én gang per kjøring: `test_kjorer_og_kryptering`
    kjører migrasjonene på nytt midt i suiten, og da er katalogen sådd
    stengt igjen. Én tilkobling for hele kjøringen; setningen treffer
    null rader når katalogen alt er åpen."""
    for _forsok in (1, 2):
        m = _KATALOGKOBLING[0]
        if m is None:
            m = _KATALOGKOBLING[0] = _migratorkobling()
        if m is None:
            break
        try:
            aapne_katalogen(m)
            m.commit()
            break
        except Exception:                                 # noqa: BLE001
            # Tabellen finnes ikke (basen bygges opp), eller tilkoblingen
            # er brutt. Ny tilkobling neste gang; testen går uansett.
            try:
                m.rollback()
                m.execute("SELECT 1")
                break
            except Exception:                             # noqa: BLE001
                try:
                    m.close()
                except Exception:                         # noqa: BLE001
                    pass
                _KATALOGKOBLING[0] = None
    yield
