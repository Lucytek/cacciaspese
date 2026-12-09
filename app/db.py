"""Database SQLite a file singolo: i dati di ogni utente (un documento JSON), iscrizioni push, avvisi già mandati."""
import json
import sqlite3
import time
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
DATA.mkdir(exist_ok=True)
_db = sqlite3.connect(DATA / "spese.db", check_same_thread=False)
_db.row_factory = sqlite3.Row
_db.executescript("""
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
CREATE TABLE IF NOT EXISTS docs(user_id INTEGER PRIMARY KEY, data TEXT, version INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS subs(endpoint TEXT PRIMARY KEY, data TEXT, created INTEGER, user_id INTEGER);
CREATE TABLE IF NOT EXISTS sent(user_id INTEGER, key TEXT, ts INTEGER, PRIMARY KEY(user_id, key));
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
""")
_db.commit()


def now():
    return int(time.time())


# ---------- dati dell'utente ----------

def doc_get(uid):
    r = _db.execute("SELECT data, version FROM docs WHERE user_id=?", (uid,)).fetchone()
    return (json.loads(r["data"]), r["version"]) if r else (None, 0)


def doc_put(uid, data, base_version):
    """Salva solo se nessun altro dispositivo ha salvato nel frattempo. Restituisce (ok, versione_attuale)."""
    r = _db.execute("SELECT version FROM docs WHERE user_id=?", (uid,)).fetchone()
    cur = r["version"] if r else 0
    if base_version != cur:
        return False, cur
    new = cur + 1
    _db.execute("INSERT INTO docs(user_id,data,version,updated) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, version=excluded.version, updated=excluded.updated",
                (uid, json.dumps(data, ensure_ascii=False, separators=(",", ":")), new, now()))
    _db.commit()
    return True, new


def doc_delete(uid):
    _db.execute("DELETE FROM docs WHERE user_id=?", (uid,))
    _db.commit()


# ---------- notifiche push ----------

def sub_add(sub, uid):
    _db.execute("INSERT INTO subs(endpoint,data,created,user_id) VALUES(?,?,?,?) "
                "ON CONFLICT(endpoint) DO UPDATE SET data=excluded.data, user_id=excluded.user_id",
                (sub["endpoint"], json.dumps(sub), now(), uid))
    _db.commit()


def sub_for(uid):
    return [json.loads(r["data"]) for r in _db.execute("SELECT data FROM subs WHERE user_id=?", (uid,))]


def sub_delete(endpoint, uid=None):
    if uid is None:
        _db.execute("DELETE FROM subs WHERE endpoint=?", (endpoint,))
    else:
        _db.execute("DELETE FROM subs WHERE endpoint=? AND user_id=?", (endpoint, uid))
    _db.commit()


def sub_delete_user(uid):
    _db.execute("DELETE FROM subs WHERE user_id=?", (uid,))
    _db.commit()


def sub_users():
    return [r["user_id"] for r in _db.execute("SELECT DISTINCT user_id FROM subs WHERE user_id IS NOT NULL")]


# ---------- avvisi già mandati (per non ripeterli) ----------

def sent_add(uid, key):
    """True se l'avviso non era ancora stato mandato (e lo segna come mandato)."""
    cur = _db.execute("INSERT OR IGNORE INTO sent(user_id,key,ts) VALUES(?,?,?)", (uid, key, now()))
    _db.commit()
    return cur.rowcount == 1


def sent_cleanup(days=400):
    _db.execute("DELETE FROM sent WHERE ts<?", (now() - days * 86400,))
    _db.commit()


def sent_delete_user(uid):
    _db.execute("DELETE FROM sent WHERE user_id=?", (uid,))
    _db.commit()


def meta_get(k):
    r = _db.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
    return r["value"] if r else None


def meta_set(k, v):
    _db.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    _db.commit()
