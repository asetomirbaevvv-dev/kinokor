import datetime
import os
import secrets
from functools import wraps

from flask import Blueprint, current_app, jsonify, render_template, request, session
import psycopg2.extras
from psycopg2 import errors
from werkzeug.utils import secure_filename

from db import execute, get_conn, query

bp = Blueprint("admin", __name__)

MAX_UPLOAD_MB = 5


@bp.record_once
def _setup(state):
    if state.app.config.get("MAX_CONTENT_LENGTH") is None:
        state.app.config["MAX_CONTENT_LENGTH"] = (MAX_UPLOAD_MB + 1) * 1024 * 1024


@bp.app_errorhandler(413)
def too_large(_):
    return jsonify(error=f"Файл {MAX_UPLOAD_MB} МБ-тан аспауы керек"), 413


def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        uid = session.get("user_id")
        if not uid:
            return jsonify(error="Алдымен кіріңіз"), 401
        rows = query("SELECT is_admin FROM users WHERE id = %s", (uid,))
        if not rows or not rows[0]["is_admin"]:
            return jsonify(error="Рұқсат жоқ"), 403
        return fn(*args, **kwargs)
    return wrapper


def _int(v, lo=None, hi=None):
    n = int(v)
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        raise ValueError
    return n


def parse_event(d):
    title = (d.get("title") or "").strip()
    if not title:
        raise ValueError("Атауын енгізіңіз")
    try:
        return dict(
            title=title,
            category_id=_int(d.get("category_id"), 1),
            duration_min=_int(d.get("duration_min") or 0, 0, 1000),
            age_limit=_int(d.get("age_limit") or 0, 0, 21),
            description=(d.get("description") or "").strip(),
            poster=(d.get("poster") or "").strip() or None,
        )
    except (TypeError, ValueError):
        raise ValueError("Санаты, ұзақтығы немесе жас шектеуі қате")


def parse_session(d):
    try:
        start = datetime.datetime.fromisoformat(str(d.get("start_time")))
        price = float(d.get("price"))
        if price < 0:
            raise ValueError
        return dict(event_id=_int(d.get("event_id"), 1),
                    hall_id=_int(d.get("hall_id"), 1),
                    start_time=start, price=price)
    except (TypeError, ValueError):
        raise ValueError("Іс-шара, зал, уақыт немесе баға қате")


@bp.route("/admin")
def admin_page():
    uid = session.get("user_id")
    rows = query("SELECT is_admin FROM users WHERE id = %s", (uid,)) if uid else []
    if not rows or not rows[0]["is_admin"]:
        return "Рұқсат жоқ. Админ аккаунтымен кіріңіз.", 403
    return render_template("admin.html")


@bp.route("/api/admin/lookups")
@admin_required
def lookups():
    return jsonify(
        categories=query("SELECT id, name FROM categories ORDER BY name"),
        halls=query("""
            SELECT h.id, h.name || ' — ' || v.name || ' (' || ci.name || ')' AS label
            FROM halls h JOIN venues v ON v.id = h.venue_id
            JOIN cities ci ON ci.id = v.city_id
            ORDER BY ci.name, v.name, h.name"""),
    )


@bp.route("/api/admin/events")
@admin_required
def events_list():
    return jsonify(query("""
        SELECT e.id, e.title, e.category_id, c.name AS category, e.duration_min,
               e.age_limit, e.description, e.poster,
               (SELECT COUNT(*) FROM sessions s WHERE s.event_id = e.id)::int AS sessions
        FROM events e JOIN categories c ON c.id = e.category_id
        ORDER BY e.id DESC"""))


@bp.route("/api/admin/events", methods=["POST"])
@admin_required
def event_create():
    try:
        e = parse_event(request.get_json() or {})
    except ValueError as ex:
        return jsonify(error=str(ex)), 400
    try:
        row = execute("""
            INSERT INTO events (title, category_id, duration_min, age_limit, description, poster)
            VALUES (%(title)s, %(category_id)s, %(duration_min)s, %(age_limit)s,
                    %(description)s, %(poster)s) RETURNING id""", e, fetch=True)
    except errors.ForeignKeyViolation:
        return jsonify(error="Санат табылмады"), 400
    return jsonify(ok=True, id=row[0]["id"]), 201


@bp.route("/api/admin/events/<int:event_id>", methods=["PUT"])
@admin_required
def event_update(event_id):
    try:
        e = parse_event(request.get_json() or {})
    except ValueError as ex:
        return jsonify(error=str(ex)), 400
    e["id"] = event_id
    try:
        n = execute("""
            UPDATE events SET title=%(title)s, category_id=%(category_id)s,
                   duration_min=%(duration_min)s, age_limit=%(age_limit)s,
                   description=%(description)s, poster=%(poster)s
            WHERE id=%(id)s""", e)
    except errors.ForeignKeyViolation:
        return jsonify(error="Санат табылмады"), 400
    return (jsonify(ok=True) if n else (jsonify(error="Табылмады"), 404))


@bp.route("/api/admin/events/<int:event_id>", methods=["DELETE"])
@admin_required
def event_delete(event_id):
    sold = query("""SELECT 1 FROM tickets t JOIN sessions s ON s.id = t.session_id
                    WHERE s.event_id = %s LIMIT 1""", (event_id,))
    if sold:
        return jsonify(error="Бұл іс-шараға билет сатылған, өшіруге болмайды"), 409
    try:
        execute("DELETE FROM holds WHERE session_id IN (SELECT id FROM sessions WHERE event_id=%s)", (event_id,))
        execute("DELETE FROM sessions WHERE event_id = %s", (event_id,))
        n = execute("DELETE FROM events WHERE id = %s", (event_id,))
    except errors.ForeignKeyViolation:
        return jsonify(error="Байланысқан жазбалар бар, өшіру мүмкін емес"), 409
    return (jsonify(ok=True) if n else (jsonify(error="Табылмады"), 404))


@bp.route("/api/admin/events/<int:event_id>/sessions")
@admin_required
def sessions_list(event_id):
    return jsonify(query("""
        SELECT s.id, s.event_id, s.hall_id,
               to_char(s.start_time, 'YYYY-MM-DD"T"HH24:MI') AS start_time,
               s.price::float AS price,
               h.name || ' — ' || v.name AS hall,
               (SELECT COUNT(*) FROM tickets t WHERE t.session_id = s.id)::int AS sold
        FROM sessions s JOIN halls h ON h.id = s.hall_id
        JOIN venues v ON v.id = h.venue_id
        WHERE s.event_id = %s ORDER BY s.start_time""", (event_id,)))


@bp.route("/api/admin/sessions", methods=["POST"])
@admin_required
def session_create():
    try:
        s = parse_session(request.get_json() or {})
    except ValueError as ex:
        return jsonify(error=str(ex)), 400
    clash = query("""SELECT 1 FROM sessions WHERE hall_id = %s AND start_time = %s""",
                  (s["hall_id"], s["start_time"]))
    if clash:
        return jsonify(error="Бұл залда сол уақытта сеанс бар"), 409
    try:
        row = execute("""INSERT INTO sessions (event_id, hall_id, start_time, price)
                         VALUES (%(event_id)s, %(hall_id)s, %(start_time)s, %(price)s)
                         RETURNING id""", s, fetch=True)
    except errors.ForeignKeyViolation:
        return jsonify(error="Іс-шара немесе зал табылмады"), 400
    return jsonify(ok=True, id=row[0]["id"]), 201


@bp.route("/api/admin/sessions/<int:session_id>", methods=["PUT"])
@admin_required
def session_update(session_id):
    try:
        s = parse_session(request.get_json() or {})
    except ValueError as ex:
        return jsonify(error=str(ex)), 400
    old = query("SELECT hall_id FROM sessions WHERE id = %s", (session_id,))
    if not old:
        return jsonify(error="Табылмады"), 404
    sold = query("SELECT 1 FROM tickets WHERE session_id = %s LIMIT 1", (session_id,))
    if sold and old[0]["hall_id"] != s["hall_id"]:
        return jsonify(error="Билет сатылған сеанстың залын ауыстыруға болмайды"), 409
    clash = query("""SELECT 1 FROM sessions
                     WHERE hall_id = %s AND start_time = %s AND id <> %s""",
                  (s["hall_id"], s["start_time"], session_id))
    if clash:
        return jsonify(error="Бұл залда сол уақытта сеанс бар"), 409
    s["id"] = session_id
    execute("""UPDATE sessions SET event_id=%(event_id)s, hall_id=%(hall_id)s,
               start_time=%(start_time)s, price=%(price)s WHERE id=%(id)s""", s)
    return jsonify(ok=True)


@bp.route("/api/admin/sessions/<int:session_id>", methods=["DELETE"])
@admin_required
def session_delete(session_id):
    if query("SELECT 1 FROM tickets WHERE session_id = %s LIMIT 1", (session_id,)):
        return jsonify(error="Билет сатылған сеансты өшіруге болмайды"), 409
    execute("DELETE FROM holds WHERE session_id = %s", (session_id,))
    n = execute("DELETE FROM sessions WHERE id = %s", (session_id,))
    return (jsonify(ok=True) if n else (jsonify(error="Табылмады"), 404))


@bp.route("/api/admin/sessions/bulk-delete", methods=["POST"])
@admin_required
def sessions_bulk_delete():
    d = request.get_json() or {}
    raw_ids = d.get("ids") or []
    try:
        ids = list({_int(x, 1) for x in raw_ids})
    except (TypeError, ValueError):
        return jsonify(error="Сеанс ID-лері қате"), 400
    if not ids:
        return jsonify(error="Кемінде бір сеанс таңдаңыз"), 400
    if len(ids) > 500:
        return jsonify(error="Бір жолда 500-ден артық сеанс өшіруге болмайды"), 400

    conn = get_conn()
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("SELECT DISTINCT session_id FROM tickets WHERE session_id = ANY(%s)", (ids,))
        sold_ids = {r["session_id"] for r in cur.fetchall()}
        deletable = [i for i in ids if i not in sold_ids]

        deleted = 0
        if deletable:
            cur.execute("DELETE FROM holds WHERE session_id = ANY(%s)", (deletable,))
            cur.execute("DELETE FROM sessions WHERE id = ANY(%s)", (deletable,))
            deleted = cur.rowcount
        conn.commit()
        return jsonify(ok=True, deleted=deleted, skipped_sold=len(sold_ids))
    except Exception:
        conn.rollback()
        current_app.logger.exception("Сеанстарды жаппай өшіру қатесі")
        return jsonify(error="Сервер қатесі. Кейінірек қайталап көріңіз."), 500
    finally:
        conn.close()


@bp.route("/api/admin/sessions/bulk", methods=["POST"])
@admin_required
def sessions_bulk():
    d = request.get_json() or {}
    try:
        event_id, hall_id = _int(d.get("event_id"), 1), _int(d.get("hall_id"), 1)
        price = float(d.get("price"))
        if price < 0:
            raise ValueError
        day1 = datetime.date.fromisoformat(str(d.get("date_from")))
        day2 = datetime.date.fromisoformat(str(d.get("date_to")))
        times = sorted({datetime.datetime.strptime(str(t).strip(), "%H:%M").time()
                        for t in (d.get("times") or [])})
    except (TypeError, ValueError):
        return jsonify(error="Күн, уақыт (СС:ММ форматында), зал немесе баға қате"), 400
    days = (day2 - day1).days + 1
    if days < 1 or days > 62:
        return jsonify(error="Күн аралығы 1-ден 62 күнге дейін болуы керек"), 400
    if not times or len(times) > 10:
        return jsonify(error="1-ден 10-ға дейін уақыт көрсетіңіз"), 400

    slots = [datetime.datetime.combine(day1 + datetime.timedelta(days=i), t)
             for i in range(days) for t in times]
    conn = get_conn()
    try:
        cur = conn.cursor()
        created = 0
        for dt in slots:
            cur.execute("""INSERT INTO sessions (event_id, hall_id, start_time, price)
                           SELECT %s, %s, %s, %s
                           WHERE NOT EXISTS (SELECT 1 FROM sessions WHERE hall_id = %s AND start_time = %s)""",
                        (event_id, hall_id, dt, price, hall_id, dt))
            created += cur.rowcount
        conn.commit()
    except errors.ForeignKeyViolation:
        conn.rollback()
        return jsonify(error="Іс-шара немесе зал табылмады"), 400
    except Exception:
        conn.rollback()
        current_app.logger.exception("Сеанстарды жаппай қосу қатесі")
        return jsonify(error="Сервер қатесі. Кейінірек қайталап көріңіз."), 500
    finally:
        conn.close()
    return jsonify(ok=True, created=created, skipped=len(slots) - created)


def detect_image(head):
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


@bp.route("/api/admin/upload-poster", methods=["POST"])
@admin_required
def upload_poster():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Файл таңдаңыз"), 400
    ext = detect_image(f.stream.read(12))
    f.stream.seek(0, os.SEEK_END)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > MAX_UPLOAD_MB * 1024 * 1024:
        return jsonify(error=f"Файл {MAX_UPLOAD_MB} МБ-тан аспауы керек"), 413
    if not ext:
        return jsonify(error="Тек JPG, PNG немесе WEBP сурет қабылданады"), 400
    base = secure_filename(os.path.splitext(f.filename)[0])[:40] or "poster"
    name = f"{base}-{secrets.token_hex(3)}.{ext}"
    folder = os.path.join(current_app.static_folder, "posters")
    os.makedirs(folder, exist_ok=True)
    f.save(os.path.join(folder, name))
    return jsonify(ok=True, filename=name, url=f"/static/posters/{name}")


@bp.route("/api/admin/ticket/<code>")
@admin_required
def ticket_check(code):
    rows = query("""
        SELECT t.id, t.code, e.title, v.name AS venue, h.name AS hall,
               to_char(s.start_time, 'DD.MM.YYYY HH24:MI') AS start_time,
               st.row_number, st.seat_number, u.full_name
        FROM tickets t
        JOIN orders o ON o.id = t.order_id JOIN users u ON u.id = o.user_id
        JOIN sessions s ON s.id = t.session_id JOIN events e ON e.id = s.event_id
        JOIN halls h ON h.id = s.hall_id JOIN venues v ON v.id = h.venue_id
        JOIN seats st ON st.id = t.seat_id
        WHERE t.code = %s""", (code.strip().upper(),))
    if not rows:
        return jsonify(valid=False), 404
    return jsonify(valid=True, ticket=rows[0])