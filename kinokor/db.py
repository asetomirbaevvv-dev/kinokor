import os

import psycopg2
import psycopg2.extras

# Хостингте (Render, Railway, Fly.io, Heroku) әдетте DATABASE_URL беріледі, мысалы:
#   postgresql://user:password@host:5432/dbname
# Ол болмаса, жергілікті жұмыс үшін төмендегі DB_* айнымалылары қолданылады.
DATABASE_URL = os.getenv("DATABASE_URL")

_host = os.getenv("DB_HOST", "localhost")
_password = os.getenv("DB_PASSWORD")
if _password is None and _host in ("localhost", "127.0.0.1"):
    # Тек өз компьютеріңіздегі база үшін ескі әдепкі мән. Сыртқы серверде міндетті түрде DB_PASSWORD беріңіз.
    _password = "12345"

DB = dict(
    host=_host,
    port=int(os.getenv("DB_PORT", "5432")),
    dbname=os.getenv("DB_NAME", "kinokor"),
    user=os.getenv("DB_USER", "postgres"),
    password=_password,
    connect_timeout=int(os.getenv("DB_CONNECT_TIMEOUT", "10")),
)

# Басқарылатын базаларға (Render, Neon, Supabase) жиі sslmode=require керек: DB_SSLMODE=require
if os.getenv("DB_SSLMODE"):
    DB["sslmode"] = os.getenv("DB_SSLMODE")


def get_conn():
    if DATABASE_URL:
        return psycopg2.connect(DATABASE_URL, connect_timeout=DB["connect_timeout"])
    return psycopg2.connect(**DB)


def query(sql, params=None):
    """SELECT: барлық жолдарды dict тізімі ретінде қайтарады."""
    conn = get_conn()
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(sql, params)
        return cur.fetchall()
    finally:
        conn.close()


def execute(sql, params=None, fetch=False):
    """INSERT/UPDATE/DELETE: commit жасайды, fetch=True болса RETURNING жолдарын қайтарады."""
    conn = get_conn()
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute(sql, params)
        rows = cur.fetchall() if fetch else cur.rowcount
        conn.commit()
        return rows
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
