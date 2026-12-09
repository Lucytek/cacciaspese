"""Caccia Spese – server web: API, file dell'app e controllo giornaliero delle scadenze con notifiche push.
Un solo processo leggero, stesso schema di Cacciaprezzi."""
import asyncio
import json
import logging
import os
from datetime import date, datetime
from pathlib import Path
from urllib.parse import unquote

from aiohttp import web

from . import auth, db, estratto, push, scadenze

STATIC = Path(__file__).resolve().parent.parent / "static"
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8789"))
NOTIFY_HOUR = int(os.environ.get("NOTIFY_HOUR", "9"))   # da che ora si mandano gli avvisi del giorno
MAX_DOC = 2 * 1024 * 1024
APP_VERSION = "1.0"

log = logging.getLogger("spese")


def me(req):
    return req["user"]


# ---------- dati ----------

async def api_state_get(req):
    data, ver = db.doc_get(me(req)["id"])
    return web.json_response({"data": data, "version": ver})


async def api_state_put(req):
    try:
        body = await req.json()
    except Exception:
        return web.json_response({"error": "Dati non validi"}, status=400)
    data, base = body.get("data"), body.get("version")
    if not isinstance(data, dict) or not isinstance(data.get("spese"), list) or not isinstance(base, int):
        return web.json_response({"error": "Dati non validi"}, status=400)
    if len(json.dumps(data)) > MAX_DOC:
        return web.json_response({"error": "Troppi dati"}, status=413)
    ok, ver = db.doc_put(me(req)["id"], data, base)
    if not ok:
        cur, ver = db.doc_get(me(req)["id"])
        return web.json_response({"error": "Modificato da un altro dispositivo", "data": cur, "version": ver}, status=409)
    return web.json_response({"ok": True, "version": ver})


# ---------- estratto conto PDF (letto in memoria, mai salvato) ----------

MAX_PDF = 20 * 1024 * 1024
_pdf_lock = asyncio.Semaphore(1)  # un PDF alla volta: il mini PC non si affatica


async def api_estratto_pdf(req):
    buf = bytearray()
    async for chunk in req.content.iter_chunked(64 * 1024):
        buf.extend(chunk)
        if len(buf) > MAX_PDF:
            return web.json_response({"error": "PDF troppo grande (massimo 20 MB)"}, status=413)
    if not buf.startswith(b"%PDF"):
        return web.json_response({"error": "Questo file non è un PDF"}, status=400)
    pw = unquote(req.headers.get("X-Pdf-Password", ""))[:100]
    async with _pdf_lock:
        try:
            res = await asyncio.wait_for(asyncio.to_thread(estratto.leggi, bytes(buf), pw), timeout=90)
        except estratto.PasswordRichiesta:
            return web.json_response({"error": "Il PDF è protetto da password" if not pw else "Password del PDF errata",
                                      "password": True}, status=422)
        except estratto.PdfNonLeggibile as e:
            return web.json_response({"error": str(e)}, status=400)
        except asyncio.TimeoutError:
            return web.json_response({"error": "Il PDF è troppo lungo da leggere: prova con meno mesi"}, status=400)
        except Exception:
            log.exception("lettura PDF")
            return web.json_response({"error": "Non sono riuscito a leggere questo PDF"}, status=400)
        finally:
            del buf
    return web.json_response(res)


# ---------- notifiche ----------

async def api_push_key(req):
    return web.json_response({"key": push.public_key()})


async def api_push_sub(req):
    sub = await req.json()
    if not isinstance(sub, dict) or not str(sub.get("endpoint", "")).startswith("https://"):
        return web.json_response({"error": "Iscrizione non valida"}, status=400)
    db.sub_add(sub, me(req)["id"])
    return web.json_response({"ok": True})


async def api_push_unsub(req):
    body = await req.json()
    if body.get("endpoint"):
        db.sub_delete(body["endpoint"], me(req)["id"])
    return web.json_response({"ok": True})


async def api_push_test(req):
    uid = me(req)["id"]
    data, _ = db.doc_get(uid)
    righe = scadenze.avvisi(data, date.today())
    body = ("Prossimo avviso: " + righe[0][1]) if righe else "Ti avviserò prima di ogni scadenza, anche ad app chiusa."
    n = await push.send(uid, "Notifiche attive 🎯", body)
    return web.json_response({"sent": n})


# ---------- controllo giornaliero ----------

async def controlla_utente(uid, oggi):
    data, _ = db.doc_get(uid)
    if not data:
        return 0
    nuove = [t for k, t in scadenze.avvisi(data, oggi) if db.sent_add(uid, k)]
    inviate = 0
    if nuove:
        titolo = (f"Caccia Spese: {nuove[0]}" if len(nuove) == 1
                  else f"Caccia Spese: {len(nuove)} scadenze in arrivo")
        corpo = "Tocca per aprire l'app." if len(nuove) == 1 else "\n".join("• " + t for t in nuove[:6])
        inviate += await push.send(uid, titolo, corpo, "./#scad", tag=f"scad-{oggi.isoformat()}")
    if oggi.day == 1 and db.sent_add(uid, f"mese:{oggi:%Y-%m}"):
        r = scadenze.riepilogo_mese(data, oggi)
        if r:
            inviate += await push.send(uid, "📬 " + r[0], r[1], "./#report", tag=f"mese-{oggi:%Y-%m}")
    return inviate


async def scheduler(app):
    async def loop():
        await asyncio.sleep(20)
        while True:
            try:
                ora = datetime.now()
                if ora.hour >= NOTIFY_HOUR:
                    oggi = ora.date()
                    for uid in db.sub_users():
                        await controlla_utente(uid, oggi)
                    if db.meta_get("pulizia") != oggi.isoformat():
                        db.sent_cleanup()
                        db.meta_set("pulizia", oggi.isoformat())
            except Exception:
                log.exception("controllo scadenze")
            await asyncio.sleep(15 * 60)
    task = asyncio.create_task(loop())
    yield
    task.cancel()


# ---------- accesso ----------

PUBLIC_API = {"/api/login", "/api/auth", "/api/health"}


async def api_auth(req):
    u = auth.session_user(req.cookies.get(auth.COOKIE))
    return web.json_response({"logged": bool(u), "configured": auth.is_configured(),
                              "username": u["username"] if u else None, "version": APP_VERSION})


async def api_login(req):
    ip = auth.client_ip(req)
    wait = auth.blocked(ip)
    if wait:
        return web.json_response({"error": f"Troppi tentativi. Riprova tra {max(1, wait // 60)} minuti."}, status=429)
    if not auth.is_configured():
        return web.json_response({"error": "Nessun account creato sul server."}, status=503)
    try:
        body = await req.json()
    except Exception:
        body = {}
    name = str(body.get("username") or "").strip()[:64]
    pw = str(body.get("password") or "")[:200]
    user = await asyncio.to_thread(auth.check_login, name, pw)
    if not user:
        auth.record_fail(ip)
        await asyncio.sleep(1)  # rallenta i tentativi automatici
        return web.json_response({"error": "Nome utente o password errati."}, status=401)
    auth.clear_fails(ip)
    token = auth.new_session(user["id"], req.headers.get("User-Agent", ""))
    resp = web.json_response({"ok": True, "username": user["username"], "version": APP_VERSION})
    resp.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                    secure=True, samesite="Strict", path="/")
    return resp


async def api_logout(req):
    auth.end_session(req.cookies.get(auth.COOKIE))
    resp = web.json_response({"ok": True})
    resp.del_cookie(auth.COOKIE, path="/")
    return resp


async def api_health(req):
    return web.json_response({"ok": True, "version": APP_VERSION})


@web.middleware
async def auth_mw(req, handler):
    if req.path.startswith("/api/") and req.path not in PUBLIC_API:
        user = auth.session_user(req.cookies.get(auth.COOKIE))
        if not user:
            return web.json_response({"error": "Accesso richiesto", "login": True}, status=401)
        if req.method not in ("GET", "HEAD") and req.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return web.json_response({"error": "Richiesta non consentita"}, status=403)
        req["user"] = user
    return await handler(req)


# ---------- file statici ----------

@web.middleware
async def headers_mw(req, handler):
    resp = await handler(req)
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    p = req.path
    if p.startswith("/api/") or p in ("/", "/index.html", "/sw.js", "/manifest.webmanifest"):
        resp.headers["Cache-Control"] = "no-cache"
    else:
        resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


async def index(req):
    return web.FileResponse(STATIC / "index.html")


def make_app():
    app = web.Application(middlewares=[headers_mw, auth_mw], client_max_size=MAX_DOC + 64 * 1024)
    app.add_routes([
        web.get("/api/auth", api_auth),
        web.post("/api/login", api_login),
        web.post("/api/logout", api_logout),
        web.get("/api/health", api_health),
        web.get("/api/state", api_state_get),
        web.put("/api/state", api_state_put),
        web.post("/api/estratto/pdf", api_estratto_pdf),
        web.get("/api/push/key", api_push_key),
        web.post("/api/push/subscribe", api_push_sub),
        web.post("/api/push/unsubscribe", api_push_unsub),
        web.post("/api/push/test", api_push_test),
        web.get("/", index),
    ])
    app.router.add_static("/", STATIC, show_index=False)
    app.cleanup_ctx.append(scheduler)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    push.public_key()
    web.run_app(make_app(), host=HOST, port=PORT, access_log=None, print=None)
