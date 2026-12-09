"""Lettura dei movimenti da un estratto conto in PDF (testo, non scansione).
Il PDF viene letto in memoria e non viene mai salvato su disco.

Funziona per posizione delle parole: ogni riga che inizia con una data è un movimento,
le righe successive senza data ne completano la descrizione, gli importi si riconoscono dal formato
e le colonne Dare/Avere (o Uscite/Entrate) dicono se è un pagamento o un accredito."""
import io
import re
from collections import Counter
from datetime import date, timedelta

MAX_PAGINE = 80

DATA_RE = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})$")
DATA_CORTA_RE = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})$")
IMPORTO_RE = re.compile(r"^[-+]?\(?(?:€)?\d{1,3}(?:[.'  ]\d{3})*,\d{2}\)?[-+]?$|^[-+]?\d+\.\d{2}[-+]?$")
COL_USCITE = re.compile(r"^(dare|uscite|addebiti|addebito|debit[oi]?|pagamenti|prelievi)$", re.I)
COL_ENTRATE = re.compile(r"^(avere|entrate|accrediti|accredito|credit[oi]?|versamenti)$", re.I)
COL_IMPORTO = re.compile(r"^(importo|importi|ammontare|amount)$", re.I)
COL_SALDO = re.compile(r"^saldo$", re.I)
SALTA = re.compile(r"^(saldo|totale|riporto|pagina|segue|estratto conto|e/c)\b", re.I)
ENTRATA_PAROLE = re.compile(r"accredito|a (vostro|vs\.?|tuo) favore|stipendio|pensione|bonifico (ricevuto|da)|"
                            r"giroconto da|rimborso|storno|interessi a credito|versamento|ricarica ricevuta", re.I)


class PasswordRichiesta(Exception):
    pass


class PdfNonLeggibile(Exception):
    pass


def _num(s):
    s = s.replace("€", "").replace(" ", "").replace(" ", "").replace("'", "")
    neg = s.startswith("-") or s.endswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-+()")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    v = float(s)
    return -v if neg else v


def _parole(layout):
    """Restituisce le righe della pagina dall'alto in basso, ognuna come lista di parole con posizione x."""
    from pdfminer.layout import LTChar, LTAnno
    chars = []

    def giro(o):
        if isinstance(o, LTChar):
            chars.append(o)
        elif not isinstance(o, LTAnno) and hasattr(o, "__iter__"):
            for c in o:
                giro(c)
    giro(layout)
    chars.sort(key=lambda c: (-round(c.y0), c.x0))
    righe = []
    for c in chars:
        if righe and abs(righe[-1][0].y0 - c.y0) < max(2.0, c.size * 0.35):
            righe[-1].append(c)
        else:
            righe.append([c])
    out = []
    for r in righe:
        r.sort(key=lambda c: c.x0)
        parole, cur = [], None
        for c in r:
            t = c.get_text()
            if not t.strip():
                if cur:
                    parole.append(cur)
                    cur = None
                continue
            if cur and c.x0 - cur["x1"] <= max(0.8, c.size * 0.22):
                cur["t"] += t
                cur["x1"] = c.x1
            else:
                if cur:
                    parole.append(cur)
                cur = {"t": t, "x0": c.x0, "x1": c.x1, "size": c.size}
        if cur:
            parole.append(cur)
        # unisce "1.234,56" spezzato e il segno separato ("13,99 -")
        fuse = []
        for p in parole:
            if fuse and p["t"] in ("-", "+") and IMPORTO_RE.match(fuse[-1]["t"]) and p["x0"] - fuse[-1]["x1"] < p["size"]:
                fuse[-1]["t"] += p["t"]
                fuse[-1]["x1"] = p["x1"]
                continue
            fuse.append(p)
        if fuse:
            out.append(fuse)
    return out


def _data(t, anno):
    m = DATA_RE.match(t)
    if m:
        g, mm, a = int(m[1]), int(m[2]), int(m[3])
        a = a + 2000 if a < 100 else a
    else:
        m = DATA_CORTA_RE.match(t)
        if not m or anno is None:
            return None
        g, mm, a = int(m[1]), int(m[2]), anno
    try:
        d = date(a, mm, g)
    except ValueError:
        return None
    if not m.re is DATA_RE and d > date.today() + timedelta(days=31):
        d = d.replace(year=d.year - 1)
    return d


def leggi(dati: bytes, password: str = ""):
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams
    from pdfminer.pdfdocument import PDFPasswordIncorrect, PDFEncryptionError
    try:
        pagine = list(extract_pages(io.BytesIO(dati), password=password or "", maxpages=MAX_PAGINE,
                                    laparams=LAParams(all_texts=True)))
    except PDFPasswordIncorrect:
        raise PasswordRichiesta()
    except PDFEncryptionError:
        raise PdfNonLeggibile("PDF protetto con una cifratura che non riesco ad aprire")
    except Exception as e:
        if "password" in str(e).lower():
            raise PasswordRichiesta()
        raise PdfNonLeggibile("Questo file non sembra un PDF valido")

    righe = [r for p in pagine for r in _parole(p)]
    if not righe:
        raise PdfNonLeggibile("Il PDF non contiene testo: probabilmente è una scansione (foto). Scarica dalla banca il PDF originale o il CSV.")

    anni = Counter()
    for r in righe:
        for p in r:
            m = DATA_RE.match(p["t"])
            if m:
                a = int(m[3])
                anni[a + 2000 if a < 100 else a] += 1
    anno = anni.most_common(1)[0][0] if anni else date.today().year

    col = {}  # posizione x (centro) delle colonne trovate nell'intestazione
    movimenti, cur, extra = [], None, 0

    def chiudi():
        nonlocal cur
        if cur and cur["importo"] is not None and cur["desc"]:
            movimenti.append({"data": cur["data"].isoformat(), "desc": " ".join(cur["desc"]).strip()[:200],
                              "importo": round(cur["importo"], 2)})
        cur = None

    for r in righe:
        testi = [p["t"] for p in r]
        # intestazione con le colonne (si ripete su ogni pagina: si aggiorna)
        trovate = {}
        for p in r:
            t = p["t"].strip(":.").lower()
            centro = (p["x0"] + p["x1"]) / 2
            if COL_USCITE.match(t):
                trovate["uscite"] = centro
            elif COL_ENTRATE.match(t):
                trovate["entrate"] = centro
            elif COL_IMPORTO.match(t):
                trovate["importo"] = centro
            elif COL_SALDO.match(t):
                trovate["saldo"] = centro
        if ("uscite" in trovate and "entrate" in trovate) or ("importo" in trovate and any(re.match(r"^data", x, re.I) for x in testi)):
            chiudi()
            col = trovate
            continue

        # date all'inizio della riga (data operazione ed eventuale data valuta)
        date_riga, i = [], 0
        while i < len(r) and i < 3:
            d = _data(r[i]["t"], anno)
            if not d:
                break
            date_riga.append(d)
            i += 1
        importi = [p for p in r[i:] if IMPORTO_RE.match(p["t"])]
        parole = [p["t"] for p in r[i:] if p not in importi and p["t"] not in ("€", "EUR", "Eur", "eur")
                  and not _data(p["t"], anno)]

        if date_riga:
            chiudi()
            if parole and SALTA.match(" ".join(parole)):
                continue
            cur = {"data": date_riga[0], "desc": parole[:], "importo": None}
            extra = 0
        elif cur is not None:
            testo = " ".join(parole)
            if SALTA.match(testo):  # saldo finale, totali, piè di pagina: il movimento è finito
                chiudi()
                continue
            if not importi and (not parole or extra >= 4):
                continue
            if parole and extra < 4:
                cur["desc"].extend(parole)
                extra += 1
        else:
            continue

        if cur is None or not importi or cur["importo"] is not None:
            continue
        # sceglie l'importo del movimento e il segno
        scelto, segno = None, None
        if "uscite" in col or "entrate" in col:
            for p in importi:
                c = (p["x0"] + p["x1"]) / 2
                vicine = sorted(((abs(c - x), k) for k, x in col.items()), key=lambda z: z[0])
                if vicine and vicine[0][1] in ("uscite", "entrate"):
                    scelto, segno = p, (-1 if vicine[0][1] == "uscite" else 1)
                    break
        if scelto is None:
            cand = importi
            if "saldo" in col and len(importi) > 1:
                cand = [p for p in importi if abs((p["x0"] + p["x1"]) / 2 - col["saldo"]) > 15] or importi
            elif len(importi) > 1:
                cand = importi[:-1]  # l'ultimo di solito è il saldo progressivo
            scelto = cand[0]
        try:
            v = _num(scelto["t"])
        except ValueError:
            continue
        if segno is None:
            if v < 0:
                segno = -1
            elif scelto["t"].startswith("+") or ENTRATA_PAROLE.search(" ".join(cur["desc"])):
                segno = 1
            else:
                segno = -1
        cur["importo"] = abs(v) * segno
    chiudi()

    if not movimenti:
        raise PdfNonLeggibile("Non ho trovato movimenti con data e importo in questo PDF. Prova con il CSV o l'Excel della banca.")
    return {"movimenti": movimenti, "pagine": len(pagine)}
