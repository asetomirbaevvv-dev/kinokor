import datetime
import os
import secrets
import textwrap
import zlib
from xml.sax.saxutils import escape
from flask import Flask, jsonify, request, render_template, session, Response
from werkzeug.middleware.proxy_fix import ProxyFix
import psycopg2
import psycopg2.extras
from psycopg2 import errors
from werkzeug.security import generate_password_hash, check_password_hash
 
from db import get_conn, query
import admin
import tickets
from tickets import REFUND_HOURS

app = Flask(__name__)


def load_secret_key():
    """SECRET_KEY орта айнымалысынан алынады. Жоқ болса, кездейсоқ кілт жасалып
    .secret_key файлына сақталады (әр қайта қосқанда сессиялар жоғалмауы үшін)."""
    key = os.getenv("SECRET_KEY")
    if key:
        return key
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".secret_key")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.secret_key = load_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # https-пен (Render, ngrok, Cloudflare) жұмыс істегенде SESSION_COOKIE_SECURE=1 қойыңыз
    SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "0") == "1",
)
# Хостинг/туннель проксиінің артында https пен IP дұрыс танылуы үшін
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.register_blueprint(admin.bp)
app.register_blueprint(tickets.bp)


@app.route("/")
def index():
    return render_template("index.html")
 
 
# ---------- ПОСТЕРЛЕР (суреті жоқ іс-шараларға автоматты толық SVG постер) ----------
POSTER_COLORS = {
    "Кино":    ("#5b3df5", "#2d1b9c", "#8a4dff"),
    "Концерт": ("#ff3d6e", "#9c1450", "#ff8a5b"),
    "Театр":   ("#f59e0b", "#b45309", "#ffd43b"),
    "Спорт":   ("#10b981", "#047857", "#34d3ee"),
}
KK_MONTHS = ["қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым",
             "шілде", "тамыз", "қыркүйек", "қазан", "қараша", "желтоқсан"]


def poster_dates(d1, d2):
    if not d1:
        return ""
    if d1.date() == d2.date():
        return f"{d1.day} {KK_MONTHS[d1.month - 1]} · {d1:%H:%M}"
    if d1.month == d2.month and d1.year == d2.year:
        return f"{d1.day}–{d2.day} {KK_MONTHS[d1.month - 1]}"
    return f"{d1.day} {KK_MONTHS[d1.month - 1]} – {d2.day} {KK_MONTHS[d2.month - 1]}"


def poster_icon(category, c1, c2, c3):
    """Категорияға сай үлкен иллюстрация (оң жақта)."""
    if category == "Концерт":
        return f"""<g transform="translate(990 390)">
<path d="M-170 -110 q-50 100 0 200 M-220 -150 q-80 140 0 280 M170 -110 q50 100 0 200 M220 -150 q80 140 0 280" fill="none" stroke="#fff" stroke-opacity="0.45" stroke-width="12" stroke-linecap="round"/>
<rect x="-70" y="-190" width="140" height="230" rx="70" fill="#fff" fill-opacity="0.95"/>
<path d="M-62 -120H62 M-68 -70H68 M-62 -20H62" stroke="{c1}" stroke-opacity="0.35" stroke-width="8"/>
<path d="M-120 -20 a120 120 0 0 0 240 0" fill="none" stroke="#fff" stroke-width="14" stroke-linecap="round"/>
<path d="M0 100V190M-70 190H70" stroke="#fff" stroke-width="14" stroke-linecap="round"/>
</g>"""
    if category == "Театр":
        mask = lambda x, y, mouth, rot: f"""<g transform="translate({x} {y}) rotate({rot})">
<ellipse rx="80" ry="95" fill="#fff" fill-opacity="0.95"/>
<path d="M-48 -22 q18 -20 36 0 M12 -22 q18 -20 36 0" fill="none" stroke="{c2}" stroke-width="9" stroke-linecap="round"/>
<path d="{mouth}" fill="none" stroke="{c2}" stroke-width="9" stroke-linecap="round"/>
</g>"""
        return f"""<g transform="translate(990 380)">
<path d="M-40 -240 L40 -240 L250 200 L-250 200 Z" fill="#fff" fill-opacity="0.15"/>
<ellipse cx="0" cy="200" rx="260" ry="40" fill="#fff" fill-opacity="0.28"/>
<path d="M-290 -250 Q-200 -60 -290 220 L-350 220 L-350 -250 Z M290 -250 Q200 -60 290 220 L350 220 L350 -250 Z" fill="#000" fill-opacity="0.28"/>
{mask(-75, 20, "M-34 36 q34 44 68 0", -10)}
{mask(85, 55, "M-34 64 q34 -44 68 0", 12)}
</g>"""
    if category == "Спорт":
        return f"""<g transform="translate(990 390)">
<path d="M-330 -60H-230 M-350 10H-210 M-320 80H-240" stroke="#fff" stroke-opacity="0.4" stroke-width="12" stroke-linecap="round"/>
<circle r="190" fill="#fff" fill-opacity="0.96"/>
<g fill="none" stroke="{c2}" stroke-width="11" stroke-linecap="round">
<circle r="190"/><path d="M-190 0H190 M0 -190V190"/>
<path d="M-135 -135 Q-62 0 -135 135 M135 -135 Q62 0 135 135"/>
</g></g>"""
    holes = "".join(
        f'<rect x="{-200 + i * 70}" y="-158" width="30" height="20" rx="5" fill="#fff" fill-opacity="0.6"/>'
        f'<rect x="{-200 + i * 70}" y="138" width="30" height="20" rx="5" fill="#fff" fill-opacity="0.6"/>'
        for i in range(6))
    return f"""<g transform="translate(990 390) rotate(-6)">
<rect x="-240" y="-180" width="480" height="360" rx="38" fill="#000" fill-opacity="0.28" stroke="#fff" stroke-opacity="0.55" stroke-width="6"/>
{holes}
<circle r="98" fill="#fff" fill-opacity="0.95"/>
<path d="M-32 -58 L70 0 L-32 58 Z" fill="{c1}"/>
</g>"""


def make_poster_svg(title, category, age=0, d1=None, d2=None, venue="", venues=1, price=None):
    """Нақты постер жоқ болса ғана көрсетілетін тік (2:3) резервтік постер."""
    c1, c2, c3 = POSTER_COLORS.get(category, POSTER_COLORS["Кино"])
    seed = zlib.crc32(title.encode("utf-8"))
    lines = textwrap.wrap(title, 12)[:4] or [title[:12]]
    longest = max(len(x) for x in lines)
    size = 72 if (longest <= 9 and len(lines) <= 3) else (60 if len(lines) <= 3 else 52)
    gap = int(size * 1.14)
    title_svg = "".join(
        f'<text x="70" y="{790 + i * gap}" font-size="{size}" font-weight="800" '
        f'fill="#fff" letter-spacing="-2">{escape(line)}</text>'
        for i, line in enumerate(lines))
    ax, ay = 300 + seed % 400, 60 + (seed >> 8) % 300
    bx, by = 100 + (seed >> 16) % 500, 760 + (seed >> 4) % 300
    letter = escape(title.strip()[:1].upper())

    when = poster_dates(d1, d2)
    where = ""
    if venue:
        where = venue if venues <= 1 else f"{venue} және тағы {venues - 1} орын"
    info = ""
    if when:
        info += f'<text x="70" y="1070" font-size="38" font-weight="800" fill="#fff">{escape(when)}</text>'
    if where:
        info += f'<text x="70" y="1112" font-size="28" font-weight="600" fill="#fff" fill-opacity="0.85">{escape(where[:36])}</text>'

    chips = ""
    right = 730
    if price:
        ptxt = f"{int(price):,}".replace(",", " ") + " ₸"
        w = len(ptxt) * 20 + 52
        chips += (f'<rect x="{right - w}" y="1130" width="{w}" height="56" rx="28" fill="#ffd43b"/>'
                  f'<text x="{right - w / 2}" y="1168" font-size="30" font-weight="800" fill="#14142b" text-anchor="middle">{escape(ptxt)}</text>')
        right -= w + 14
    if age:
        chips += (f'<rect x="{right - 90}" y="1130" width="90" height="56" rx="28" fill="none" stroke="#fff" stroke-opacity="0.8" stroke-width="4"/>'
                  f'<text x="{right - 45}" y="1168" font-size="30" font-weight="800" fill="#fff" text-anchor="middle">{int(age)}+</text>')

    label = escape((category or "").upper())
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 1200" preserveAspectRatio="xMidYMid slice">
<defs>
<linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient>
<radialGradient id="r" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="{c3}" stop-opacity="0.75"/><stop offset="1" stop-color="{c3}" stop-opacity="0"/></radialGradient>
<linearGradient id="d" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0a0828" stop-opacity="0"/><stop offset="1" stop-color="#0a0828" stop-opacity="0.6"/></linearGradient>
</defs>
<rect width="800" height="1200" fill="url(#g)"/>
<circle cx="{ax}" cy="{ay}" r="300" fill="url(#r)"/>
<circle cx="{bx}" cy="{by}" r="250" fill="url(#r)" opacity="0.7"/>
<circle cx="400" cy="380" r="310" fill="none" stroke="#fff" stroke-opacity="0.14" stroke-width="3"/>
<text x="780" y="1000" font-size="560" font-weight="800" fill="#fff" fill-opacity="0.07" text-anchor="end" font-family="Manrope, 'Segoe UI', Arial, sans-serif">{letter}</text>
<g transform="translate(400 380) scale(0.85) translate(-990 -390)">{poster_icon(category, c1, c2, c3)}</g>
<rect y="620" width="800" height="580" fill="url(#d)"/>
<g font-family="Manrope, 'Segoe UI', Arial, sans-serif">
<text x="70" y="690" font-size="24" font-weight="800" fill="#fff" fill-opacity="0.8" letter-spacing="5">{label}</text>
<rect x="70" y="708" width="80" height="7" rx="3.5" fill="#ffd43b"/>
{title_svg}
{info}
{chips}
</g>
</svg>"""


@app.route("/poster/<int:event_id>.svg")
def poster(event_id):
    rows = query("""
        SELECT e.title, e.age_limit, c.name AS category,
               MIN(s.start_time) AS d1, MAX(s.start_time) AS d2,
               MIN(s.price)::float AS price,
               (array_agg(v.name ORDER BY s.start_time))[1] AS venue,
               COUNT(DISTINCT v.id)::int AS venues
        FROM events e
        JOIN categories c ON c.id = e.category_id
        LEFT JOIN sessions s ON s.event_id = e.id
        LEFT JOIN halls h ON h.id = s.hall_id
        LEFT JOIN venues v ON v.id = h.venue_id
        WHERE e.id = %s
        GROUP BY e.id, c.name
    """, (event_id,))
    if not rows:
        return Response("", status=404)
    r = rows[0]
    svg = make_poster_svg(r["title"], r["category"], r["age_limit"] or 0,
                          r["d1"], r["d2"], r["venue"] or "", r["venues"] or 0, r["price"])
    return Response(svg, mimetype="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=300"})


# ---------- АККАУНТ ----------
@app.route("/api/me")
def me():
    uid = session.get("user_id")
    if not uid:
        return jsonify(user=None)
    rows = query("SELECT id, full_name, email, phone, is_admin FROM users WHERE id = %s", (uid,))
    if not rows:
        session.clear()
        return jsonify(user=None)
    return jsonify(user=rows[0])
 
 
@app.route("/api/register", methods=["POST"])
def register():
    d = request.get_json() or {}
    name = (d.get("full_name") or "").strip()
    email = (d.get("email") or "").strip().lower()
    phone = (d.get("phone") or "").strip()
    password = d.get("password") or ""
    if not name or "@" not in email:
        return jsonify(error="Аты-жөні мен дұрыс email енгізіңіз"), 400
    if len(password) < 6:
        return jsonify(error="Құпиясөз кемінде 6 таңба болуы керек"), 400
 
    conn = get_conn()
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("SELECT id, password_hash FROM users WHERE lower(email) = %s", (email,))
        row = cur.fetchone()
        pw_hash = generate_password_hash(password)
        if row:
            if row["password_hash"]:
                return jsonify(error="Бұл email тіркелген. Кіру батырмасын басыңыз."), 409
            cur.execute(
                "UPDATE users SET full_name=%s, phone=%s, password_hash=%s WHERE id=%s RETURNING id",
                (name, phone, pw_hash, row["id"]))
        else:
            cur.execute(
                "INSERT INTO users (full_name, email, phone, password_hash) "
                "VALUES (%s, %s, %s, %s) RETURNING id", (name, email, phone, pw_hash))
        uid = cur.fetchone()["id"]
        conn.commit()
        session["user_id"] = uid
        return jsonify(ok=True)
    except Exception:
        conn.rollback()
        app.logger.exception("Сервер қатесі")
        return jsonify(error="Сервер қатесі. Кейінірек қайталап көріңіз."), 500
    finally:
        conn.close()
 
 
@app.route("/api/login", methods=["POST"])
def login():
    d = request.get_json() or {}
    email = (d.get("email") or "").strip().lower()
    password = d.get("password") or ""
    rows = query("SELECT id, password_hash FROM users WHERE lower(email) = %s", (email,))
    if not rows or not rows[0]["password_hash"] or \
            not check_password_hash(rows[0]["password_hash"], password):
        return jsonify(error="Email немесе құпиясөз қате"), 401
    session["user_id"] = rows[0]["id"]
    return jsonify(ok=True)
 
 
@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify(ok=True)
 
 
@app.route("/api/my-tickets")
def my_tickets():
    uid = session.get("user_id")
    if not uid:
        return jsonify(error="Алдымен кіріңіз"), 401
    rows = query("""
        SELECT t.id, o.id AS order_id, e.title, v.name AS venue, h.name AS hall,
               to_char(s.start_time, 'DD.MM.YYYY HH24:MI') AS start_time,
               st.row_number, st.seat_number, s.price::float AS price, t.code,
               (s.start_time > LOCALTIMESTAMP + make_interval(hours => %s)) AS can_refund
        FROM tickets t
        JOIN orders o   ON o.id = t.order_id
        JOIN sessions s ON s.id = t.session_id
        JOIN events e   ON e.id = s.event_id
        JOIN halls h    ON h.id = s.hall_id
        JOIN venues v   ON v.id = h.venue_id
        JOIN seats st   ON st.id = t.seat_id
        WHERE o.user_id = %s
        ORDER BY s.start_time, o.id, st.row_number, st.seat_number
    """, (REFUND_HOURS, uid))
    return jsonify(rows)
 
 
# ---------- СЕАНСТАР ----------
def valid_date(v):
    try:
        return datetime.date.fromisoformat(v).isoformat()
    except (TypeError, ValueError):
        return None
 
 
@app.route("/api/cities")
def cities():
    return jsonify(query("SELECT name FROM cities ORDER BY name"))
 
 
@app.route("/api/categories")
def categories():
    return jsonify(query("SELECT name FROM categories ORDER BY name"))


@app.route("/api/dates")
def dates():
    rows = query("""
        SELECT to_char(start_time::date, 'YYYY-MM-DD') AS day, COUNT(*)::int AS n
        FROM sessions GROUP BY 1 ORDER BY 1
    """)
    return jsonify(rows)
 
 
@app.route("/api/sessions")
def sessions():
    day = valid_date(request.args.get("date"))
    start = valid_date(request.args.get("from"))
    q = (request.args.get("q") or "").strip()
    category = (request.args.get("category") or "").strip()
    where, params = [], []
    city = (request.args.get("city") or "").strip()
    if city:
        where.append("ci.name = %s")
        params.append(city)
    if category:
        where.append("c.name = %s")
        params.append(category)
    if day:
        where.append("s.start_time::date = %s::date")
        params.append(day)
    if q:
        where.append("e.title ILIKE %s")
        params.append(f"%{q}%")
        if start:
            where.append("s.start_time::date >= %s::date")
            params.append(start)
    joins = """
        FROM sessions s
        JOIN events e ON e.id = s.event_id
        JOIN categories c ON c.id = e.category_id
        JOIN halls h ON h.id = s.hall_id
        JOIN venues v ON v.id = h.venue_id
        JOIN cities ci ON ci.id = v.city_id
    """
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""

    # Беттеу: ?page=1&per_page=12. page берілмесе, бұрынғыдай ең көбі 400 жол қайтады.
    # Жауап бұрынғыша массив болып қалады, жалпы сан HTTP тақырыптарында беріледі.
    paged = request.args.get("page") is not None
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(100, max(1, int(request.args.get("per_page", 12))))
    except ValueError:
        page, per_page = 1, 12
    limit_sql = f" LIMIT {per_page} OFFSET {(page - 1) * per_page}" if paged else " LIMIT 400"

    sql = """
        SELECT s.id, e.id AS event_id, e.title, e.poster, e.duration_min, e.age_limit, e.description, c.name AS category,
               v.name AS venue, h.name AS hall, ci.name AS city,
               to_char(s.start_time, 'DD.MM.YYYY HH24:MI') AS start_time,
               s.price::float AS price
    """ + joins + where_sql + " ORDER BY s.start_time, s.id" + limit_sql
    resp = jsonify(query(sql, params))
    if paged:
        total = query("SELECT COUNT(*)::int AS n " + joins + where_sql, params)[0]["n"]
        resp.headers["X-Total-Count"] = str(total)
        resp.headers["X-Page"] = str(page)
        resp.headers["X-Per-Page"] = str(per_page)
        resp.headers["X-Total-Pages"] = str(max(1, -(-total // per_page)))
    return resp
 
 
HOLD_MINUTES = 10
 
 
@app.route("/api/sessions/<int:session_id>/seats")
def seats(session_id):
    uid = session.get("user_id") or 0
    rows = query("""
        SELECT st.id, st.row_number, st.seat_number,
               (t.id IS NOT NULL
                OR (hd.id IS NOT NULL AND hd.expires_at > LOCALTIMESTAMP
                    AND hd.user_id <> %s)) AS taken
        FROM seats st
        LEFT JOIN tickets t ON t.seat_id = st.id AND t.session_id = %s
        LEFT JOIN holds hd  ON hd.seat_id = st.id AND hd.session_id = %s
        WHERE st.hall_id = (SELECT hall_id FROM sessions WHERE id = %s)
        ORDER BY st.row_number, st.seat_number
    """, (uid, session_id, session_id, session_id))
    return jsonify(rows)
 
 
@app.route("/api/hold", methods=["POST"])
def hold():
    """Орындарды 10 минутқа брондайды (төлеуге уақыт беру үшін)."""
    uid = session.get("user_id")
    if not uid:
        return jsonify(error="Алдымен кіріңіз"), 401
    data = request.get_json() or {}
    session_id = data.get("session_id")
    try:
        seat_ids = list({int(x) for x in data.get("seat_ids", [])})
    except (TypeError, ValueError):
        return jsonify(error="Қате орын нөмірі"), 400
    if not session_id or not seat_ids:
        return jsonify(error="Орын таңдаңыз"), 400
 
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM holds WHERE user_id = %s OR expires_at < LOCALTIMESTAMP", (uid,))
        cur.execute("SELECT price, hall_id FROM sessions WHERE id = %s", (session_id,))
        row = cur.fetchone()
        if not row:
            return jsonify(error="Сеанс табылмады"), 404
        price, hall_id = row
        cur.execute("SELECT COUNT(*) FROM seats WHERE hall_id = %s AND id = ANY(%s)",
                    (hall_id, seat_ids))
        if cur.fetchone()[0] != len(seat_ids):
            return jsonify(error="Орындар осы залға сәйкес келмейді"), 400
        cur.execute("SELECT 1 FROM tickets WHERE session_id = %s AND seat_id = ANY(%s)",
                    (session_id, seat_ids))
        if cur.fetchone():
            conn.rollback()
            return jsonify(error="Кейбір орындар сатылып кеткен. Басқасын таңдаңыз."), 409
        for sid in seat_ids:
            cur.execute(
                "INSERT INTO holds (session_id, seat_id, user_id, expires_at) "
                "VALUES (%s, %s, %s, LOCALTIMESTAMP + make_interval(mins => %s))",
                (session_id, sid, uid, HOLD_MINUTES))
        conn.commit()
        return jsonify(ok=True, seconds=HOLD_MINUTES * 60,
                       total=float(price) * len(seat_ids), count=len(seat_ids))
    except errors.UniqueViolation:
        conn.rollback()
        return jsonify(error="Кейбір орындарды басқа адам брондап қойған."), 409
    except Exception:
        conn.rollback()
        app.logger.exception("Сервер қатесі")
        return jsonify(error="Сервер қатесі. Кейінірек қайталап көріңіз."), 500
    finally:
        conn.close()
 
 
@app.route("/api/release", methods=["POST"])
def release():
    uid = session.get("user_id")
    if uid:
        conn = get_conn()
        try:
            conn.cursor().execute("DELETE FROM holds WHERE user_id = %s", (uid,))
            conn.commit()
        finally:
            conn.close()
    return jsonify(ok=True)
 
 
@app.route("/api/buy", methods=["POST"])
def buy():
    """Төлем (оқу жобасы: нақты төлем жоқ, карта сақталмайды)."""
    uid = session.get("user_id")
    if not uid:
        return jsonify(error="Билет алу үшін алдымен кіріңіз"), 401
    data = request.get_json() or {}
    card = "".join(ch for ch in str(data.get("card", "")) if ch.isdigit())
    if len(card) != 16:
        return jsonify(error="Карта нөмірі 16 саннан тұруы керек"), 400
 
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT session_id, seat_id FROM holds "
                    "WHERE user_id = %s AND expires_at > LOCALTIMESTAMP", (uid,))
        held = cur.fetchall()
        if not held:
            return jsonify(error="Брондау уақыты өтті. Орындарды қайта таңдаңыз."), 410
        session_id = held[0][0]
        cur.execute("SELECT price FROM sessions WHERE id = %s", (session_id,))
        price = cur.fetchone()[0]
        total = price * len(held)
        cur.execute("INSERT INTO orders (user_id, total_amount, status) "
                    "VALUES (%s, %s, 'paid') RETURNING id", (uid, total))
        order_id = cur.fetchone()[0]
        for _, seat_id in held:
            cur.execute("INSERT INTO tickets (order_id, session_id, seat_id, code, price) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (order_id, session_id, seat_id, secrets.token_hex(6).upper(), price))
        cur.execute("DELETE FROM holds WHERE user_id = %s", (uid,))
        conn.commit()
        return jsonify(ok=True, order_id=order_id, total=float(total), count=len(held))
    except errors.UniqueViolation:
        conn.rollback()
        return jsonify(error="Кейбір орындар сатылып кетті."), 409
    except Exception:
        conn.rollback()
        app.logger.exception("Сервер қатесі")
        return jsonify(error="Сервер қатесі. Кейінірек қайталап көріңіз."), 500
    finally:
        conn.close()
 
 
if __name__ == "__main__":
    # host="0.0.0.0": сайт басқа құрылғылардан да ашылады.
    # debug әдепкі бойынша өшірулі. Тек өзіңіз дамытқанда FLASK_DEBUG=1 қойыңыз.
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 3000)),
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
    )
