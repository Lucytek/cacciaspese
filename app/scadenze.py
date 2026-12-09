"""Calcolo delle scadenze (stessa logica dell'app sul telefono) e scelta degli avvisi da mandare."""
import calendar
from datetime import date

FREQ = {1: "mensile", 2: "bimestrale", 3: "trimestrale", 4: "quadrimestrale", 6: "semestrale", 12: "annuale", 24: "ogni 2 anni"}
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
        "settembre", "ottobre", "novembre", "dicembre"]


def pd(s):
    y, m, d = (int(x) for x in str(s).split("-"))
    return date(y, m, d)


def add_m(d, n, giorno=None):
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(giorno or d.day, calendar.monthrange(y, m)[1]))


def eur(v):
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return s + " €"


def attive(doc):
    out = []
    for s in (doc or {}).get("spese", []):
        try:
            if s.get("fine") or not s.get("prox") or int(s.get("freq", 0)) <= 0:
                continue
            pd(s["prox"])
            float(s.get("imp", 0))
            out.append(s)
        except (ValueError, TypeError):
            continue
    return out


def prossima(s, oggi):
    """Prossima data da pagare. Gli addebiti automatici avanzano da soli; gli altri restano fermi finché non li segni pagati."""
    p = pd(s["prox"])
    freq, giorno = int(s["freq"]), s.get("giorno") or p.day
    if s.get("auto"):
        base, k = p, 0
        while p < oggi and k < 600:
            k += 1
            p = add_m(base, k * freq, giorno)
    return p


def occorrenze(s, da, a):
    p, freq, giorno = pd(s["prox"]), int(s["freq"]), s.get("giorno") or pd(s["prox"]).day
    ini = pd(s.get("inizio") or s["prox"])
    out, k, d = [], 0, p
    while d > da and k > -1000:
        k -= 1
        d = add_m(p, k * freq, giorno)
    while d <= a and k < 1000:
        if d >= da and d >= ini:
            out.append(d)
        k += 1
        d = add_m(p, k * freq, giorno)
    return out


def quando(g):
    if g < 0:
        return f"scaduta da {-g} {'giorno' if g == -1 else 'giorni'}"
    if g == 0:
        return "oggi"
    if g == 1:
        return "domani"
    return f"tra {g} giorni"


def avvisi(doc, oggi):
    """Restituisce [(chiave_unica, testo)] delle scadenze da segnalare oggi."""
    try:
        pre = int(((doc or {}).get("imp") or {}).get("preavviso", 3))
    except (TypeError, ValueError):
        pre = 3
    out = []
    for s in attive(doc):
        p = prossima(s, oggi)
        g = (p - oggi).days
        if g < 0:
            tipo = "ritardo"
        elif g == 0:
            tipo = "oggi"
        elif g <= pre:
            tipo = "prima"
        else:
            continue
        nome = str(s.get("nome", "Spesa"))[:60]
        out.append((f"{tipo}:{s.get('id')}:{p.isoformat()}", g, f"{nome} {eur(float(s['imp']))} – {quando(g)}"))
    out.sort(key=lambda x: x[1])
    return [(k, t) for k, _, t in out]


def riepilogo_mese(doc, oggi):
    da = date(oggi.year, oggi.month, 1)
    a = date(oggi.year, oggi.month, calendar.monthrange(oggi.year, oggi.month)[1])
    voci = []
    for s in (doc or {}).get("spese", []):
        try:
            for d in occorrenze(s, da, a):
                if s.get("fine") and d > pd(s["fine"]):
                    continue
                voci.append((d, float(s["imp"]), str(s.get("nome", ""))))
        except (ValueError, TypeError, KeyError):
            continue
    if not voci:
        return None
    tot = sum(v[1] for v in voci)
    big = max(voci, key=lambda v: v[1])
    return (f"{MESI[oggi.month - 1].capitalize()}: {len(voci)} pagamenti per {eur(tot)}",
            f"Il più grosso: {big[2]} ({eur(big[1])}) {'l’' if big[0].day in (8, 11) else 'il '}{big[0].day} {MESI[big[0].month - 1]}.")
