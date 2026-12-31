"""Inngangspunkt for `disponit-evidensreaper.service`.

Kjører ALLE de databaseeide retensjonsreglene timerrollen har EXECUTE
på: evidensfristene (038 §5), kandidatdatagrensen (057 §5) og
e-postdatagrensen (088, M-6).

Én JSON-linje per kjøring — samme kontrakt som de andre drift-jobbene:
utfallet skal kunne leses av `journalctl` uten å kjenne koden. Exit 1 på
feilet kjøring, så `systemctl status` og helsesjekken ser det.
"""
from __future__ import annotations

import json
import os
import sys

from . import evidensreaper


def _koble(dsn: str):
    from db.pg import koble
    return koble(dsn)


def main() -> int:
    from db.hemmeligheter import last_credentials
    last_credentials()  # PR-009 §5: LoadCredential før env-lesing under
    dsn = os.environ.get("DISPONIT_DOMAINS_URL") or os.environ.get(
        "DATABASE_URL")
    if not dsn:
        print(json.dumps({"hendelse": "oppstart_nektet",
                          "grunn": "DISPONIT_DOMAINS_URL mangler"}),
              file=sys.stderr)
        return 2
    try:
        conn = _koble(dsn)
    except Exception as e:
        print(json.dumps({"hendelse": "reaperkjoring", "reapet": 0,
                          "feilet": 1, "grunn": "tilkobling_feilet",
                          "feiltype": type(e).__name__}))
        return 1
    try:
        r = evidensreaper.kjor(conn)
        # 253: KUNDEVAKTEN. Den eneste delen av denne timeren som går ut
        # av huset — til Brønnøysundregistrene, gjennom M-48s dører.
        from . import kundevakt
        kv = kundevakt.kjor(conn)
        # 261: vaktene — nye firmaer fra Enhetsregisteret, og treffene.
        from . import vakter
        vk = vakter.kjor(conn)
    finally:
        try:
            conn.close()
        except Exception:
            pass
    # Id-ene logges — de er referanser, aldri innhold (payloaden er og
    # forblir kryptert; klartekst finnes ikke i denne prosessen).
    # Hver plikt rapporteres i EGNE felter med sitt eget feilflagg:
    # kjøringen bærer nå FEM uavhengige retensjons- og livssyklusplikter,
    # og `journalctl` skal kunne se hvilken av dem som eventuelt feilet.
    # En samlet «feilet: 1» ville sagt at noe gikk galt, ikke hva.
    print(json.dumps({"hendelse": "reaperkjoring",
                      "reapet": len(r.reapet),
                      "saker": [{"tenant": t, "oppdrag_id": o,
                                 "unntak_id": u} for t, o, u in r.reapet],
                      "feilet": int(r.feilet),
                      "kandidatdata_reapet": len(r.kandidatdata),
                      "prosesser": [{"tenant": t, "prosess_id": p}
                                    for t, p in r.kandidatdata],
                      "kandidatdata_feilet": int(r.kandidatdata_feilet),
                      "epostdata_reapet": len(r.epostdata),
                      "meldinger": [{"tenant": t, "melding_id": m}
                                    for t, m in r.epostdata],
                      "epostdata_feilet": int(r.epostdata_feilet),
                      "partsdata_reapet": len(r.partsdata),
                      "kontakter": [{"tenant": t, "kontakt_id": k}
                                    for t, k in r.partsdata],
                      "partsdata_feilet": int(r.partsdata_feilet),
                      "proveutlop": len(r.proveutlop),
                      "utlopte": [{"tenant": t, "frist": d}
                                  for t, d in r.proveutlop],
                      "proveutlop_feilet": int(r.proveutlop_feilet),
                      "lovfrister_firmaer": len(r.lovfrister),
                      "lovfrister": [{"tenant": t, "nye": n}
                                     for t, n in r.lovfrister],
                      "lovfrister_feilet": int(r.lovfrister_feilet),
                      "ukesbrev": r.ukesbrev,
                      "ukesbrev_feilet": int(r.ukesbrev_feilet),
                      "forfalt": r.forfalt,
                      "forfalt_feilet": int(r.forfalt_feilet),
                      "velkomst": r.velkomst,
                      "velkomst_feilet": int(r.velkomst_feilet),
                      "katalogvarsel": r.katalogvarsel,
                      "katalogvarsel_feilet": int(r.katalogvarsel_feilet),
                      "kontaktvarsel": r.kontaktvarsel,
                      "kontaktvarsel_feilet": int(r.kontaktvarsel_feilet),
                      "kontaktrydd": r.kontaktrydd,
                      "kontaktrydd_feilet": int(r.kontaktrydd_feilet),
                      "regelvarsel": r.regelvarsel,
                      "regelvarsel_feilet": int(r.regelvarsel_feilet),
                      "risikovarsel": r.risikovarsel,
                      "risikovarsel_feilet": int(r.risikovarsel_feilet),
                      "fakturavarsel": r.fakturavarsel,
                      "fakturavarsel_feilet": int(r.fakturavarsel_feilet),
                      "kundevakt_sjekket": kv.sjekket,
                      "kundevakt_endringer": kv.endringer,
                      "kundevakt_utsatt": kv.utsatt,
                      "kundevakt_feilet": int(kv.feilet),
                      "vakt_hentet": vk.hentet, "vakt_nye": vk.nye,
                      "vakt_treff": vk.treff, "vakt_varsler": vk.varsler,
                      "vakt_feilet": int(vk.feilet)}))
    return 1 if (r.feilet or r.kandidatdata_feilet
                 or r.epostdata_feilet or r.partsdata_feilet
                 or r.proveutlop_feilet or r.lovfrister_feilet
                 or r.ukesbrev_feilet or r.forfalt_feilet
                 or r.velkomst_feilet or r.katalogvarsel_feilet
                 or r.kontaktvarsel_feilet or r.kontaktrydd_feilet
                 or r.regelvarsel_feilet or r.risikovarsel_feilet
                 or r.fakturavarsel_feilet
                 or kv.feilet or vk.feilet) else 0


if __name__ == "__main__":       # pragma: no cover
    raise SystemExit(main())
