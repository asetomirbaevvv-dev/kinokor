import io
import os

import psycopg2.extras
from flask import Blueprint, Response, current_app, jsonify, session
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.colors import HexColor, white
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from db import get_conn, query

bp = Blueprint("tickets", __name__)

# Сеанс басталуына осыншама сағаттан аз қалса, билетті қайтаруға болмайды.
# Мәнді өзгерту үшін REFUND_HOURS айнымалысын беріңіз (0 = сеанс басталғанға дейін қайтаруға болады).
try:
    REFUND_HOURS = max(0, int(os.getenv("REFUND_HOURS", "2")))
except ValueError:
    REFUND_HOURS = 2

PAGE = (190 * mm, 80 * mm)
PURPLE, YELLOW, INK = HexColor("#5b3df5"), HexColor("#ffd43b"), HexColor("#14142b")

# Қазақ әріптері (ә, ғ, қ, ң, ө, ұ, ү, һ, і) бар қаріп керек. Helvetica оларды көрсетпейді.
# Ең сенімдісі: DejaVuSans.ttf және DejaVuSans-Bold.ttf файлдарын fonts/ папкасына салу.
_BASE = os.path.dirname(os.path.abspath(__file__))
_FONTS = [
    (os.path.join(_BASE, "fonts", "DejaVuSans.ttf"), os.path.join(_BASE, "fonts", "DejaVuSans-Bold.ttf")),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
]
_font_names = None


def fonts():
    global _font_names
    if _font_names:
        return _font_names
    for regular, bold in _FONTS:
        if os.path.exists(regular) and os.path.exists(bold):
            pdfmetrics.registerFont(TTFont("KK", regular))
            pdfmetrics.registerFont(TTFont("KK-Bold", bold))
            _font_names = ("KK", "KK-Bold")
            return _font_names
    current_app.logger.warning("Қазақ қарпі табылмады: fonts/ папкасына DejaVuSans.ttf салыңыз")
    _font_names = ("Helvetica", "Helvetica-Bold")
    return _font_names


def draw_qr(c, text, x, y, size):
    widget = QrCodeWidget(text)
    x0, y0, x1, y1 = widget.getBounds()
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(widget)
    renderPDF.draw(d, c, x, y)


def draw_ticket(c, t):
    W, H = PAGE
    reg, bold = fonts()

    c.setFillColor(PURPLE)
    c.rect(0, H - 16 * mm, W, 16 * mm, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont(bold, 16)
    c.drawString(10 * mm, H - 10.5 * mm, "Kinokör")
    c.setFont(reg, 10)
    c.drawRightString(W - 10 * mm, H - 10 * mm, "Электрондық билет")

    c.setFillColor(INK)
    c.setFont(bold, 19)
    y = H - 27 * mm
    for line in simpleSplit(t["title"], bold, 19, 118 * mm)[:2]:
        c.drawString(10 * mm, y, line)
        y -= 8 * mm

    c.setFont(bold, 13)
    c.drawString(10 * mm, 30 * mm, t["start_time"])
    c.setFont(reg, 11)
    c.drawString(10 * mm, 23.5 * mm, f'{t["venue"]}, {t["hall"]}'[:62])

    c.setFont(bold, 15)
    c.drawString(10 * mm, 10 * mm, f'Қатар {t["row_number"]}   Орын {t["seat_number"]}')
    price = f'{int(t["price"]):,}'.replace(",", " ") + " ₸" if t.get("price") is not None else ""
    if price:
        w = pdfmetrics.stringWidth(price, bold, 12) + 12 * mm
        c.setFillColor(YELLOW)
        c.roundRect(88 * mm, 7.5 * mm, w, 8 * mm, 4 * mm, stroke=0, fill=1)
        c.setFillColor(INK)
        c.setFont(bold, 12)
        c.drawCentredString(88 * mm + w / 2, 10 * mm, price)

    # үзік сызық пен QR
    cut = W - 58 * mm
    c.setDash(2, 3)
    c.setStrokeColor(HexColor("#9a9ab0"))
    c.line(cut, 6 * mm, cut, H - 20 * mm)
    c.setDash()
    draw_qr(c, t["code"], cut + 10 * mm, 24 * mm, 38 * mm)
    c.setFillColor(INK)
    c.setFont(bold, 12)
    c.drawCentredString(cut + 29 * mm, 17 * mm, t["code"])
    c.setFont(reg, 7)
    c.drawCentredString(cut + 29 * mm, 11 * mm, "Кіру кезінде QR-кодты көрсетіңіз")


def build_pdf(tickets):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=PAGE)
    c.setTitle("Kinokör билеттері")
    for t in tickets:
        draw_ticket(c, t)
        c.showPage()
    c.save()
    return buf.getvalue()


REFUNDS_DDL = """
    CREATE TABLE IF NOT EXISTS refunds (
        id          SERIAL PRIMARY KEY,
        order_id    INTEGER NOT NULL,
        user_id     INTEGER NOT NULL,
        session_id  INTEGER NOT NULL,
        seat_id     INTEGER NOT NULL,
        ticket_code TEXT NOT NULL,
        amount      NUMERIC(10, 2) NOT NULL,
        created_at  TIMESTAMP NOT NULL DEFAULT LOCALTIMESTAMP
    )
"""
_refunds_ready = False


def ensure_refunds_table(cur):
    """refunds кестесі жоқ болса, бірінші қайтарудан бұрын жасайды (бар болса, ештеңе өзгертпейді)."""
    global _refunds_ready
    if not _refunds_ready:
        cur.execute(REFUNDS_DDL)
        _refunds_ready = True


TICKET_SQL = """
    SELECT t.id, t.code, o.id AS order_id, e.title, v.name AS venue, h.name AS hall,
           to_char(s.start_time, 'DD.MM.YYYY HH24:MI') AS start_time,
           st.row_number, st.seat_number, s.price::float AS price
    FROM tickets t
    JOIN orders o   ON o.id = t.order_id
    JOIN sessions s ON s.id = t.session_id
    JOIN events e   ON e.id = s.event_id
    JOIN halls h    ON h.id = s.hall_id
    JOIN venues v   ON v.id = h.venue_id
    JOIN seats st   ON st.id = t.seat_id
    WHERE o.user_id = %s AND {cond}
    ORDER BY st.row_number, st.seat_number
"""


def pdf_response(rows, name):
    if not rows:
        return jsonify(error="Билет табылмады"), 404
    return Response(build_pdf(rows), mimetype="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})


@bp.route("/api/tickets/<int:ticket_id>/pdf")
def ticket_pdf(ticket_id):
    uid = session.get("user_id")
    if not uid:
        return jsonify(error="Алдымен кіріңіз"), 401
    rows = query(TICKET_SQL.format(cond="t.id = %s"), (uid, ticket_id))
    return pdf_response(rows, f"kinokor-{rows[0]['code']}" if rows else "ticket")


@bp.route("/api/orders/<int:order_id>/pdf")
def order_pdf(order_id):
    uid = session.get("user_id")
    if not uid:
        return jsonify(error="Алдымен кіріңіз"), 401
    rows = query(TICKET_SQL.format(cond="o.id = %s"), (uid, order_id))
    return pdf_response(rows, f"kinokor-order-{order_id}")


@bp.route("/api/tickets/<int:ticket_id>/refund", methods=["POST"])
def refund(ticket_id):
    """Билетті қайтару: орын босайды, ақша сомасы тапсырыстан алынып, журналға жазылады."""
    uid = session.get("user_id")
    if not uid:
        return jsonify(error="Алдымен кіріңіз"), 401
    conn = get_conn()
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("""
            SELECT t.id, t.code, t.order_id, t.session_id, t.seat_id, s.price,
                   (s.start_time > LOCALTIMESTAMP + make_interval(hours => %s)) AS refundable
            FROM tickets t
            JOIN orders o   ON o.id = t.order_id
            JOIN sessions s ON s.id = t.session_id
            WHERE t.id = %s AND o.user_id = %s
            FOR UPDATE OF t""", (REFUND_HOURS, ticket_id, uid))
        t = cur.fetchone()
        if not t:
            return jsonify(error="Билет табылмады"), 404
        if not t["refundable"]:
            return jsonify(error=f"Сеанс басталуына {REFUND_HOURS} сағаттан аз қалды "
                                 "немесе сеанс өтіп кеткен. Қайтаруға болмайды."), 409
        ensure_refunds_table(cur)
        cur.execute("""INSERT INTO refunds (order_id, user_id, session_id, seat_id, ticket_code, amount)
                       VALUES (%s, %s, %s, %s, %s, %s)""",
                    (t["order_id"], uid, t["session_id"], t["seat_id"], t["code"], t["price"]))
        cur.execute("DELETE FROM tickets WHERE id = %s", (t["id"],))
        cur.execute("UPDATE orders SET total_amount = total_amount - %s WHERE id = %s",
                    (t["price"], t["order_id"]))
        cur.execute("SELECT COUNT(*) AS n FROM tickets WHERE order_id = %s", (t["order_id"],))
        if cur.fetchone()["n"] == 0:
            cur.execute("UPDATE orders SET status = 'refunded' WHERE id = %s", (t["order_id"],))
        conn.commit()
        return jsonify(ok=True, amount=float(t["price"]))
    except Exception:
        conn.rollback()
        current_app.logger.exception("Қайтару қатесі")
        return jsonify(error="Сервер қатесі. Кейінірек қайталап көріңіз."), 500
    finally:
        conn.close()
