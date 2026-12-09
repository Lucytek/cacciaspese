"""Account utente: password con hash scrypt, sessioni con cookie sicuro, blocco dopo tentativi sbagliati.
Stesso schema di Cacciaprezzi, con account separati."""
import hashlib
import hmac
import re
import secrets
import time

from . import db

COOKIE = "cs_session"
SESSION_DAYS = 90
MAX_FAILS_IP = 5          # tentativi sbagliati per indirizzo...
WINDOW = 15 * 60          # ...in 15 minuti, poi blocco di 15 minuti
MAX_FAILS_GLOBAL = 30     # protezione extra contro attacchi da molti indirizzi
GLOBAL_WINDOW = 3600
NAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")

_c = db._db
_c.executescript("""
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, salt TEXT, hash TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, created INTEGER, expires INTEGER, ua TEXT, user_id INTEGER);
""")
_c.commit()

_fails: dict = {}
_global_fails: list = []


def _scrypt(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def is_configured():
    return bool(_c.execute("SELECT 1 FROM users LIMIT 1").fetchone())


def valid_name(name):
    return bool(NAME_RE.match(name or ""))


def get_user(uid):
    r = _c.execute("SELECT id,username FROM users WHERE id=?", (uid,)).fetchone()
    return dict(r) if r else None


def find_user(name):
    r = _c.execute("SELECT id,username FROM users WHERE username=?", ((name or "").lower(),)).fetchone()
    return dict(r) if r else None


def list_users():
    return [dict(r) for r in _c.execute("SELECT id,username,created FROM users ORDER BY id")]


def add_user(name, password):
    name = name.lower()
    if not valid_name(name):
        raise ValueError("Nome non valido: 3-32 caratteri tra lettere minuscole, numeri, punto, trattino")
    if find_user(name):
        raise ValueError("Esiste già un utente con questo nome")
    salt = secrets.token_bytes(16)
    _c.execute("INSERT INTO users(username,salt,hash,created) VALUES(?,?,?,?)",
               (name, salt.hex(), _scrypt(password, salt).hex(), int(time.time())))
    _c.commit()


def set_password(name, password):
    u = find_user(name)
    if not u:
        raise ValueError("Utente inesistente")
    salt = secrets.token_bytes(16)
    _c.execute("UPDATE users SET salt=?, hash=? WHERE id=?", (salt.hex(), _scrypt(password, salt).hex(), u["id"]))
    _c.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))  # quell'utente rifà l'accesso ovunque
    _c.commit()


def delete_user(name):
    u = find_user(name)
    if not u:
        raise ValueError("Utente inesistente")
    _c.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
    _c.execute("DELETE FROM users WHERE id=?", (u["id"],))
    _c.commit()
    db.doc_delete(u["id"])
    db.sub_delete_user(u["id"])
    db.sent_delete_user(u["id"])


_DUMMY_SALT = secrets.token_bytes(16)


def check_login(name, password):
    """Restituisce l'utente se nome e password sono giusti. Stesso tempo di calcolo anche se l'utente non esiste."""
    r = _c.execute("SELECT id,salt,hash FROM users WHERE username=?", ((name or "").lower(),)).fetchone()
    if not r:
        _scrypt(password, _DUMMY_SALT)
        return None
    if hmac.compare_digest(_scrypt(password, bytes.fromhex(r["salt"])).hex(), r["hash"]):
        return get_user(r["id"])
    return None


# ---------- sessioni ----------

def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(user_id, ua=""):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    _c.execute("INSERT INTO sessions(token_hash,created,expires,ua,user_id) VALUES(?,?,?,?,?)",
               (_hash(token), now, now + SESSION_DAYS * 86400, ua[:200], user_id))
    _c.execute("DELETE FROM sessions WHERE expires<?", (now,))
    _c.commit()
    return token


def session_user(token):
    if not token:
        return None
    r = _c.execute("SELECT user_id,expires FROM sessions WHERE token_hash=?", (_hash(token),)).fetchone()
    if not r or r["expires"] <= time.time() or r["user_id"] is None:
        return None
    return get_user(r["user_id"])


def end_session(token):
    if token:
        _c.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(token),))
        _c.commit()


# ---------- blocco tentativi ----------

def blocked(ip):
    now = time.time()
    lst = [t for t in _fails.get(ip, []) if now - t < WINDOW]
    _fails[ip] = lst
    _global_fails[:] = [t for t in _global_fails if now - t < GLOBAL_WINDOW]
    if len(lst) >= MAX_FAILS_IP:
        return int(WINDOW - (now - lst[0]))
    if len(_global_fails) >= MAX_FAILS_GLOBAL:
        return int(GLOBAL_WINDOW - (now - _global_fails[0]))
    return 0


def record_fail(ip):
    now = time.time()
    _fails.setdefault(ip, []).append(now)
    _global_fails.append(now)


def clear_fails(ip):
    _fails.pop(ip, None)


def client_ip(request):
    # Dietro Tailscale Funnel/Serve l'indirizzo vero lo aggiunge il proxy in fondo a X-Forwarded-For.
    xff = request.headers.get("X-Forwarded-For", "")
    return xff.split(",")[-1].strip() or (request.remote or "?")
