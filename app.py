from contextlib import contextmanager
from datetime import datetime, timedelta
import hmac
import json
import os
import sqlite3
import urllib.error
import urllib.request
from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None
    RealDictCursor = None

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "toybox-change-this-secret-key")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

TEXTBEE_API_KEY = os.environ.get("TEXTBEE_API_KEY", "").strip()
TEXTBEE_DEVICE_ID = os.environ.get("TEXTBEE_DEVICE_ID", "").strip()
TEXTBEE_BASE_URL = os.environ.get("TEXTBEE_BASE_URL", "https://api.textbee.dev/api/v1").rstrip("/")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "toystore.db")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("psql "):
    DATABASE_URL = DATABASE_URL[5:].strip()
DATABASE_URL = DATABASE_URL.strip("'\"")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

USE_POSTGRES = bool(DATABASE_URL)
VALID_STATUSES = ("Confirmed", "Packed", "Shipped", "Delivered", "Cancelled")

CATALOG_TOYS = [
    ("1:64 Alloy Die-Cast Supercar", "Die-Cast", "4-7", 299, 499, 20, "🏎️", "Metal body pull-back sports car with opening doors and rubber grip tires.", 4.7, 1420, "Best Seller", "/static/images/supercar.png"),
    ("Solar Robotics 6-in-1 STEM Kit", "STEM", "8+", 899, 1399, 12, "🤖", "Build 6 solar-powered working robots—space rover, boat, windmill & more. No batteries required.", 4.6, 864, "ToyBox Pick", "/static/images/solar-rover.png"),
    ("Wooden Montessori Rainbow Stacker", "Educational", "0-3", 549, 799, 15, "🌈", "Non-toxic natural beechwood nesting arches painted with child-safe water colors.", 4.8, 632, "Best Seller", "/static/images/rainbow-stacker.png"),
    ("RC Off-Road Stunt Monster Truck", "RC Toys", "8+", 1499, 2499, 8, "🚙", "2.4GHz rechargeable 4WD remote control truck with independent shock absorbers and LED headlights.", 4.5, 1105, "Flash Deal", "/static/images/rc-truck.png"),
    ("Plush Astronaut Teddy (35cm)", "Plush", "0-3", 449, 699, 18, "🧸", "Ultra-soft washable cotton plushie with embroidered details, BIS safety certified.", 4.7, 940, "Top Rated", ""),
    ("Magnetic Building Tiles (42 Pcs)", "Educational", "4-7", 1199, 1899, 10, "🧱", "3D translucent magnetic geometric blocks for castles, rockets, and creative STEM structures.", 4.8, 1580, "Best Seller", ""),
    ("Die-Cast 5-Car Racing Collector Pack", "Die-Cast", "4-7", 799, 1199, 16, "🏁", "Set of 5 authentic 1:64 scale alloy race cars with metallic paint and smooth free-wheel axles.", 4.9, 2140, "Best Seller", ""),
    ("1:32 Alloy Muscle Car (Light & Sound)", "Die-Cast", "4-7", 649, 999, 14, "🚗", "Heavy die-cast metal coupe with realistic engine rev sounds, working headlights, and pull-back action.", 4.6, 728, "Flash Deal", ""),
    ("2.4GHz High-Speed Drift RC Sports Car", "RC Toys", "8+", 1899, 2999, 9, "⚡", "4WD drift racer reaching 25 km/h with swappable drift & racing tires plus dual rechargeable batteries.", 4.7, 895, "ToyBox Pick", ""),
    ("Mini Hand-Sensor Hover Drone", "RC Toys", "8+", 1299, 1999, 11, "🛸", "360-degree obstacle-avoidance induction UFO drone with soft protective cage for safe indoor flying.", 4.4, 512, "New Arrival", ""),
    ("Electronic Circuit Explorer Lab (100+ Projects)", "STEM", "8+", 1349, 1999, 13, "🔬", "Snap-together electronics kit to build alarms, FM radios, flying fans, and light sensors safely.", 4.8, 610, "Top Rated", ""),
    ("Beginner Astronomical Space Telescope", "STEM", "8+", 1599, 2499, 7, "🔭", "Lightweight refractor telescope with 20x/30x/40x eyepieces, compass, and adjustable tabletop tripod.", 4.5, 384, "Flash Deal", ""),
    ("Magnetic Folding Wooden Chess & Ludo Set", "Board Games", "8+", 599, 899, 22, "♟️", "2-in-1 travel-friendly magnetic strategy board with smooth carved pieces and velvet storage slots.", 4.6, 1290, "Best Seller", ""),
    ("3x3 High-Speed Stickerless Magic Cube", "Board Games", "4-7", 249, 399, 35, "🧊", "Anti-pop corner-cutting speed cube pre-lubricated for ultra-smooth competitive turns.", 4.7, 3120, "Best Seller", ""),
    ("Reversible Mood Octopus Plushie (25cm)", "Plush", "0-3", 349, 599, 25, "🐙", "Flip-inside-out double-sided plush companion made with hypoallergenic velvety fabric.", 4.6, 1840, "Flash Deal", ""),
    ("Musical Baby Activity Walker & Piano", "Educational", "0-3", 1099, 1699, 10, "🎹", "Sit-to-stand learning walker with detachable musical keyboard, spinning gears, and lockable wheels.", 4.5, 476, "ToyBox Pick", ""),
    ("Deluxe 150-Piece Art & Sketch Briefcase", "Educational", "4-7", 699, 1199, 19, "🎨", "Complete creative studio with oil pastels, watercolors, markers, crayons, and colored pencils.", 4.6, 982, "Flash Deal", ""),
    ("Foldable Kids Pop-Up Rocket Play Tent", "Outdoor", "0-3", 999, 1599, 12, "🚀", "Spacious space-themed indoor/outdoor playhouse with breathable mesh windows and carry bag.", 4.7, 745, "New Arrival", ""),
]


def format_indian_phone(phone):
    raw = str(phone or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    if raw.startswith("+") and digits:
        return f"+{digits}"
    return f"+{digits}" if digits else ""


def sanitize_url(url, allow_static=False):
    url = str(url or "").strip()
    if not url:
        return ""
    if allow_static and url.startswith("/static/"):
        return url
    lower = url.lower()
    if lower.startswith(("http://", "https://")):
        return url
    if ":" in url:
        return ""
    return f"https://{url}"


def send_textbee_sms(phone, message, idempotency_key=None):
    if not TEXTBEE_API_KEY:
        return False, "TEXTBEE_API_KEY is not set in Render"

    recipient = format_indian_phone(phone)
    if not recipient:
        return False, "Invalid phone number"

    payload = {"recipients": [recipient], "message": message}
    if TEXTBEE_DEVICE_ID:
        payload["deviceId"] = TEXTBEE_DEVICE_ID

    headers = {
        "x-api-key": TEXTBEE_API_KEY,
        "Content-Type": "application/json",
        "User-Agent": "ToyBoxStore/1.0",
    }
    if idempotency_key:
        headers["Idempotency-Key"] = str(idempotency_key)

    req = urllib.request.Request(
        f"{TEXTBEE_BASE_URL}/gateway/send-sms",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
            return True, "SMS queued"
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        print(f"[TextBee HTTP {e.code}] {err_body}", flush=True)
        return False, f"HTTP {e.code}"
    except Exception as e:
        print(f"[TextBee Error] {e}", flush=True)
        return False, str(e)


class DBWrapper:
    def __init__(self, conn, is_pg):
        self.conn = conn
        self.is_pg = is_pg

    def _sql(self, query):
        return query.replace("?", "%s") if self.is_pg else query

    def execute(self, query, params=()):
        cur = (
            self.conn.cursor(cursor_factory=RealDictCursor)
            if self.is_pg
            else self.conn.cursor()
        )
        cur.execute(self._sql(query), params)
        return cur

    def fetchone(self, query, params=()):
        cur = self.execute(query, params)
        row = cur.fetchone()
        cur.close()
        return dict(row) if row is not None else None

    def fetchall(self, query, params=()):
        cur = self.execute(query, params)
        rows = cur.fetchall()
        cur.close()
        return [dict(r) for r in rows]


@contextmanager
def get_db():
    if USE_POSTGRES:
        if psycopg2 is None:
            raise RuntimeError("psycopg2-binary is not installed. Add it to requirements.txt.")
        conn = psycopg2.connect(DATABASE_URL, connect_timeout=15)
        try:
            yield DBWrapper(conn, True)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_NAME, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            yield DBWrapper(conn, False)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_db():
    with get_db() as db:
        pk = "SERIAL PRIMARY KEY" if db.is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"

        db.execute(f"""
            CREATE TABLE IF NOT EXISTS users (
                id {pk},
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                phone TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """).close()

        db.execute(f"""
            CREATE TABLE IF NOT EXISTS products (
                id {pk},
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                age_group TEXT NOT NULL,
                price INTEGER NOT NULL,
                mrp INTEGER DEFAULT 0,
                stock INTEGER NOT NULL,
                emoji TEXT NOT NULL,
                description TEXT NOT NULL,
                rating REAL DEFAULT 4.6,
                reviews_count INTEGER DEFAULT 120,
                badge TEXT DEFAULT '',
                image_url TEXT DEFAULT ''
            )
        """).close()

        db.execute(f"""
            CREATE TABLE IF NOT EXISTS orders (
                id {pk},
                user_id INTEGER,
                order_code TEXT NOT NULL,
                customer_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                address TEXT NOT NULL,
                pincode TEXT NOT NULL,
                payment_method TEXT NOT NULL,
                items_json TEXT NOT NULL,
                total_amount INTEGER NOT NULL,
                status TEXT NOT NULL,
                courier_name TEXT DEFAULT '',
                tracking_number TEXT DEFAULT '',
                tracking_url TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT DEFAULT ''
            )
        """).close()

        product_extra_cols = [
            ("mrp", "INTEGER DEFAULT 0"),
            ("rating", "REAL DEFAULT 4.6"),
            ("reviews_count", "INTEGER DEFAULT 120"),
            ("badge", "TEXT DEFAULT ''"),
            ("image_url", "TEXT DEFAULT ''"),
        ]
        order_extra_cols = [
            ("user_id", "INTEGER"),
            ("courier_name", "TEXT DEFAULT ''"),
            ("tracking_number", "TEXT DEFAULT ''"),
            ("tracking_url", "TEXT DEFAULT ''"),
            ("updated_at", "TEXT DEFAULT ''"),
        ]

        if db.is_pg:
            for col_name, col_def in product_extra_cols:
                db.execute(f"ALTER TABLE products ADD COLUMN IF NOT EXISTS {col_name} {col_def}").close()
            for col_name, col_def in order_extra_cols:
                db.execute(f"ALTER TABLE orders ADD COLUMN IF NOT EXISTS {col_name} {col_def}").close()
        else:
            p_cols = {row["name"] for row in db.fetchall("PRAGMA table_info(products)")}
            for col_name, col_def in product_extra_cols:
                if col_name not in p_cols:
                    db.execute(f"ALTER TABLE products ADD COLUMN {col_name} {col_def}").close()
            o_cols = {row["name"] for row in db.fetchall("PRAGMA table_info(orders)")}
            for col_name, col_def in order_extra_cols:
                if col_name not in o_cols:
                    db.execute(f"ALTER TABLE orders ADD COLUMN {col_name} {col_def}").close()

        existing = {
            row["name"]: row
            for row in db.fetchall("SELECT id, name, mrp, image_url FROM products")
        }
        for toy in CATALOG_TOYS:
            name, category, age_group, price, mrp, stock, emoji, desc, rating, reviews, badge, image_url = toy
            if name not in existing:
                db.execute("""
                    INSERT INTO products
                    (name, category, age_group, price, mrp, stock, emoji, description, rating, reviews_count, badge, image_url)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, toy).close()
            else:
                if not existing[name].get("mrp"):
                    db.execute("""
                        UPDATE products
                        SET mrp = ?, rating = ?, reviews_count = ?, badge = ?, description = ?
                        WHERE id = ?
                    """, (mrp, rating, reviews, badge, desc, existing[name]["id"])).close()
                if image_url and not existing[name].get("image_url"):
                    db.execute(
                        "UPDATE products SET image_url = ? WHERE id = ?",
                        (image_url, existing[name]["id"]),
                    ).close()


init_db()

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ToyBox — Joyful, Safe &amp; Collectible Toys</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Fredoka:wght@500;600;700&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
  <style>
    :root {
      --indigo: #1e1b4b;
      --indigo-soft: #312e81;
      --coral: #ff5a1f;
      --coral-hover: #e64912;
      --gold: #fbbf24;
      --teal: #0d9488;
      --bg: #faf9f6;
      --surface: #ffffff;
      --ink: #0f172a;
      --muted: #64748b;
      --border: #e2e8f0;
      --radius: 18px;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: "Plus Jakarta Sans", system-ui, -apple-system, sans-serif;
      background: var(--bg); color: var(--ink); min-height: 100vh; display: flex; flex-direction: column;
      -webkit-font-smoothing: antialiased;
    }
    h1, h2, h3, .brand-word { font-family: "Fredoka", "Plus Jakarta Sans", sans-serif; }

    /* Top Promo Ribbon */
    .promo-strip {
      background: linear-gradient(90deg, #1e1b4b 0%, #4338ca 50%, #ff5a1f 100%);
      color: #fff; text-align: center; padding: 0.48rem 1rem;
      font-size: 0.82rem; font-weight: 600; letter-spacing: 0.2px;
    }
    .promo-strip span { color: #fde047; font-weight: 800; }

    /* Glass Sticky Navbar */
    .navbar {
      background: rgba(255, 255, 255, 0.94); backdrop-filter: blur(14px);
      border-bottom: 1px solid rgba(226, 232, 240, 0.9);
      padding: 0.8rem 4%; display: flex; align-items: center; justify-content: space-between;
      gap: 1rem; position: sticky; top: 0; z-index: 30; flex-wrap: wrap;
    }
    .brand {
      display: flex; align-items: center; gap: 0.5rem; cursor: pointer; text-decoration: none;
    }
    .brand-icon {
      width: 40px; height: 40px; border-radius: 12px;
      background: linear-gradient(135deg, #ff5a1f, #fbbf24);
      display: grid; place-items: center; font-size: 1.35rem;
      box-shadow: 0 6px 14px rgba(255, 90, 31, 0.28);
    }
    .brand-word { font-size: 1.55rem; font-weight: 700; color: var(--indigo); letter-spacing: -0.4px; }
    .brand-word span { color: var(--coral); }

    .search-wrap {
      flex: 1; min-width: 220px; max-width: 520px; position: relative; display: flex; align-items: center;
    }
    .search-wrap input {
      width: 100%; height: 44px; padding: 0 3rem 0 1.15rem;
      border-radius: 999px; border: 2px solid #e2e8f0; background: #f8fafc;
      font-size: 0.92rem; color: var(--ink); outline: none; transition: all 0.2s;
    }
    .search-wrap input:focus {
      background: #fff; border-color: var(--coral); box-shadow: 0 0 0 4px rgba(255, 90, 31, 0.12);
    }
    .search-btn {
      position: absolute; right: 5px; width: 34px; height: 34px; border-radius: 999px;
      border: none; background: var(--indigo); color: #fff; cursor: pointer; font-size: 0.95rem;
    }

    .nav-actions { display: flex; align-items: center; gap: 0.55rem; flex-wrap: wrap; }
    .nav-pill {
      background: #f1f5f9; color: var(--ink); border: 1px solid #e2e8f0;
      padding: 0.55rem 0.95rem; border-radius: 999px; font-weight: 700; font-size: 0.84rem;
      cursor: pointer; display: inline-flex; align-items: center; gap: 0.35rem; transition: all 0.15s;
    }
    .nav-pill:hover { background: #e2e8f0; transform: translateY(-1px); }
    .nav-pill.orders-pill { background: #eef2ff; color: #3730a3; border-color: #c7d2fe; }
    .cart-pill {
      background: var(--coral); color: #fff; border: none; padding: 0.58rem 1.15rem;
      border-radius: 999px; font-weight: 800; font-size: 0.88rem; cursor: pointer;
      display: inline-flex; align-items: center; gap: 0.45rem;
      box-shadow: 0 6px 16px rgba(255, 90, 31, 0.3); transition: all 0.15s;
    }
    .cart-pill:hover { background: var(--coral-hover); transform: translateY(-1px); }
    .count-dot {
      background: #fff; color: var(--coral); min-width: 22px; height: 22px;
      border-radius: 999px; display: grid; place-items: center; font-size: 0.76rem; font-weight: 800; padding: 0 5px;
    }

    /* Vibrant Split Hero */
    .hero {
      background: radial-gradient(circle at 12% 20%, #312e81 0%, #1e1b4b 48%, #0f172a 100%);
      color: #fff; padding: 2.8rem 4% 3.4rem; position: relative; overflow: hidden;
    }
    .hero::before, .hero::after {
      content: ""; position: absolute; border-radius: 999px; filter: blur(70px); opacity: 0.32; pointer-events: none;
    }
    .hero::before { width: 340px; height: 340px; background: #ff5a1f; top: -80px; right: 12%; }
    .hero::after { width: 280px; height: 280px; background: #38bdf8; bottom: -90px; left: 5%; }

    .hero-grid {
      max-width: 1320px; margin: 0 auto; position: relative; z-index: 2;
      display: grid; grid-template-columns: 1.15fr 1fr; gap: 2.2rem; align-items: center;
    }
    .hero-tag {
      display: inline-flex; align-items: center; gap: 0.45rem;
      background: rgba(255, 255, 255, 0.12); border: 1px solid rgba(255, 255, 255, 0.22);
      padding: 0.36rem 0.85rem; border-radius: 999px; font-size: 0.8rem; font-weight: 700;
      color: #fde047; margin-bottom: 1rem;
    }
    .hero h1 {
      font-size: clamp(2.1rem, 4vw, 3.35rem); line-height: 1.08; margin-bottom: 0.9rem; font-weight: 700;
    }
    .hero h1 span {
      background: linear-gradient(90deg, #fbbf24, #ff7a45);
      -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    }
    .hero-desc { color: #cbd5e1; font-size: 1.02rem; line-height: 1.6; max-width: 540px; margin-bottom: 1.35rem; }
    .hero-cta-row { display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: center; margin-bottom: 1.5rem; }
    .btn-hero-primary {
      background: linear-gradient(135deg, #ff5a1f, #f97316); color: #fff; border: none;
      padding: 0.85rem 1.65rem; border-radius: 999px; font-weight: 800; font-size: 0.95rem;
      cursor: pointer; box-shadow: 0 10px 24px rgba(255, 90, 31, 0.38); transition: transform 0.15s;
    }
    .btn-hero-primary:hover { transform: translateY(-2px); }
    .btn-hero-ghost {
      background: rgba(255,255,255,0.1); color: #fff; border: 1px solid rgba(255,255,255,0.28);
      padding: 0.83rem 1.4rem; border-radius: 999px; font-weight: 700; font-size: 0.92rem; cursor: pointer;
    }
    .btn-hero-ghost:hover { background: rgba(255,255,255,0.18); }

    .countdown-pill {
      display: inline-flex; align-items: center; gap: 0.7rem;
      background: rgba(15, 23, 42, 0.55); border: 1px solid rgba(251, 191, 36, 0.4);
      padding: 0.55rem 1rem; border-radius: 14px; font-size: 0.84rem;
    }
    .timer-digits { font-family: monospace; font-size: 1rem; font-weight: 800; color: #fde047; letter-spacing: 0.5px; }

    /* Hero Interactive Showcase Cards */
    .hero-showcase { display: grid; grid-template-columns: repeat(2, 1fr); gap: 0.9rem; }
    .spot-card {
      background: rgba(255, 255, 255, 0.96); color: var(--ink); border-radius: 18px;
      padding: 0.85rem; cursor: pointer; box-shadow: 0 16px 32px rgba(0, 0, 0, 0.28);
      transition: transform 0.2s; display: flex; flex-direction: column; gap: 0.45rem;
    }
    .spot-card:hover { transform: translateY(-4px); }
    .spot-card.featured { grid-column: 1 / -1; flex-direction: row; align-items: center; gap: 1rem; }
    .spot-media {
      height: 112px; border-radius: 12px; display: grid; place-items: center;
      overflow: hidden; background: #f8fafc; padding: 0.4rem;
    }
    .spot-card.featured .spot-media { width: 135px; height: 115px; flex-shrink: 0; }
    .spot-media img { width: 100%; height: 100%; object-fit: cover; border-radius: 10px; }
    .spot-emoji { font-size: 3.1rem; }
    .spot-badge {
      display: inline-block; width: fit-content; background: #fff1f2; color: #e11d48;
      font-size: 0.68rem; font-weight: 800; padding: 0.16rem 0.5rem; border-radius: 999px;
    }
    .spot-name { font-size: 0.86rem; font-weight: 800; line-height: 1.25; }
    .spot-price { font-size: 0.98rem; font-weight: 800; color: var(--coral); }
    .spot-price s { font-size: 0.76rem; color: var(--muted); font-weight: 500; margin-left: 4px; }

    /* Trust Strip */
    .trust-strip {
      max-width: 1320px; width: 92%; margin: -1.5rem auto 2rem; position: relative; z-index: 6;
      background: #fff; border-radius: 18px; padding: 1.05rem 1.4rem;
      box-shadow: 0 10px 30px rgba(15, 23, 42, 0.08); border: 1px solid #f1f5f9;
      display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 1rem;
    }
    .trust-item { display: flex; align-items: center; gap: 0.75rem; }
    .trust-ico {
      width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center;
      font-size: 1.3rem; background: #eef2ff; flex-shrink: 0;
    }
    .trust-item strong { display: block; font-size: 0.88rem; color: var(--ink); }
    .trust-item span { font-size: 0.76rem; color: var(--muted); }

    /* Main Container */
    .container { max-width: 1320px; width: 92%; margin: 0 auto 3rem; flex: 1; }
    .section-head {
      display: flex; justify-content: space-between; align-items: flex-end; flex-wrap: wrap;
      gap: 0.8rem; margin-bottom: 1rem;
    }
    .section-head h2 { font-size: 1.55rem; color: var(--indigo); }
    .section-head p { font-size: 0.88rem; color: var(--muted); }

    /* Colorful Shop By Age Cards */
    .age-grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 1rem; margin-bottom: 2.2rem;
    }
    .age-card {
      border-radius: 18px; padding: 1.15rem 1.25rem; color: #fff; cursor: pointer;
      display: flex; align-items: center; justify-content: space-between; gap: 0.8rem;
      box-shadow: 0 8px 20px rgba(15, 23, 42, 0.08); transition: transform 0.18s, box-shadow 0.18s;
      border: 3px solid transparent;
    }
    .age-card:hover { transform: translateY(-3px); box-shadow: 0 14px 26px rgba(15, 23, 42, 0.15); }
    .age-card.active { border-color: #0f172a; transform: translateY(-2px); }
    .age-all { background: linear-gradient(135deg, #334155, #0f172a); }
    .age-03 { background: linear-gradient(135deg, #ec4899, #f97316); }
    .age-47 { background: linear-gradient(135deg, #0ea5e9, #6366f1); }
    .age-8p { background: linear-gradient(135deg, #10b981, #0d9488); }
    .age-card h3 { font-size: 1.12rem; margin-bottom: 0.18rem; }
    .age-card span { font-size: 0.8rem; opacity: 0.92; }
    .age-card-emoji { font-size: 2.3rem; }

    /* Category Pills + Sort Bar */
    .filter-bar {
      background: #fff; border-radius: 16px; padding: 0.85rem 1rem; margin-bottom: 1.35rem;
      border: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between;
      flex-wrap: wrap; gap: 0.8rem;
    }
    .cat-pills { display: flex; gap: 0.45rem; flex-wrap: wrap; }
    .cat-pill {
      border: 1px solid #e2e8f0; background: #f8fafc; color: #334155;
      padding: 0.45rem 0.9rem; border-radius: 999px; font-size: 0.82rem; font-weight: 700;
      cursor: pointer; transition: all 0.15s;
    }
    .cat-pill:hover { border-color: var(--coral); color: var(--coral); }
    .cat-pill.active { background: var(--indigo); color: #fff; border-color: var(--indigo); }
    .sort-wrap { display: flex; align-items: center; gap: 0.65rem; }
    .result-count { font-size: 0.84rem; color: var(--muted); font-weight: 600; }
    .sort-select {
      padding: 0.48rem 0.8rem; border-radius: 10px; border: 1px solid #cbd5e1;
      background: #fff; font-size: 0.84rem; font-weight: 700; color: var(--ink); cursor: pointer;
    }

    /* Premium Product Grid */
    .product-grid {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(265px, 1fr));
      gap: 1.35rem;
    }
    .p-card {
      background: #fff; border-radius: 20px; overflow: hidden;
      border: 1px solid #eceff4; box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04);
      display: flex; flex-direction: column; position: relative;
      transition: transform 0.22s ease, box-shadow 0.22s ease;
    }
    .p-card:hover { transform: translateY(-5px); box-shadow: 0 18px 36px rgba(15, 23, 42, 0.11); }

    .p-top-tags {
      position: absolute; top: 12px; left: 12px; right: 12px; z-index: 3;
      display: flex; justify-content: space-between; align-items: flex-start; pointer-events: none;
    }
    .p-ribbon {
      font-size: 0.7rem; font-weight: 800; padding: 0.28rem 0.65rem; border-radius: 999px;
      letter-spacing: 0.3px; text-transform: uppercase; box-shadow: 0 4px 10px rgba(0,0,0,0.12);
    }
    .ribbon-best { background: #1e1b4b; color: #fde047; }
    .ribbon-deal { background: #e11d48; color: #fff; }
    .ribbon-choice { background: #0d9488; color: #fff; }
    .ribbon-new { background: #2563eb; color: #fff; }

    .wish-btn {
      pointer-events: auto; width: 34px; height: 34px; border-radius: 999px;
      border: none; background: rgba(255, 255, 255, 0.92); backdrop-filter: blur(6px);
      cursor: pointer; font-size: 1rem; display: grid; place-items: center;
      box-shadow: 0 4px 10px rgba(15,23,42,0.12); transition: transform 0.15s;
    }
    .wish-btn:hover { transform: scale(1.12); }

    .p-media {
      height: 235px; position: relative; cursor: pointer; overflow: hidden;
      display: flex; align-items: center; justify-content: center;
    }
    .p-media img {
      width: 100%; height: 100%; object-fit: cover; transition: transform 0.35s ease;
    }
    .p-card:hover .p-media img { transform: scale(1.06); }
    .p-pedestal {
      width: 100%; height: 100%; display: flex; flex-direction: column;
      align-items: center; justify-content: center; gap: 0.4rem;
    }
    .p-emoji-art {
      font-size: 4.8rem; line-height: 1; transition: transform 0.25s ease;
      filter: drop-shadow(0 12px 14px rgba(15,23,42,0.16));
    }
    .p-card:hover .p-emoji-art { transform: translateY(-6px) scale(1.07); }
    .p-shadow { width: 76px; height: 12px; background: rgba(15, 23, 42, 0.12); border-radius: 999px; filter: blur(4px); }

    .p-age-chip {
      position: absolute; bottom: 10px; left: 12px; background: rgba(15, 23, 42, 0.78);
      color: #fff; font-size: 0.7rem; font-weight: 700; padding: 0.22rem 0.6rem; border-radius: 999px;
    }
    .p-disc-chip {
      position: absolute; bottom: 10px; right: 12px; background: #fff;
      color: #e11d48; font-size: 0.72rem; font-weight: 800; padding: 0.22rem 0.55rem;
      border-radius: 999px; box-shadow: 0 3px 8px rgba(0,0,0,0.1);
    }

    .theme-diecast { background: radial-gradient(circle at 50% 35%, #fff7ed 0%, #fed7aa 100%); }
    .theme-rc { background: radial-gradient(circle at 50% 35%, #eff6ff 0%, #bfdbfe 100%); }
    .theme-stem { background: radial-gradient(circle at 50% 35%, #ecfeff 0%, #a5f3fc 100%); }
    .theme-edu { background: radial-gradient(circle at 50% 35%, #f0fdf4 0%, #bbf7d0 100%); }
    .theme-plush { background: radial-gradient(circle at 50% 35%, #fdf2f8 0%, #fbcfe8 100%); }
    .theme-games { background: radial-gradient(circle at 50% 35%, #f5f3ff 0%, #ddd6fe 100%); }
    .theme-outdoor { background: radial-gradient(circle at 50% 35%, #fefce8 0%, #fde68a 100%); }

    .p-body { padding: 1rem 1.1rem 1.15rem; display: flex; flex-direction: column; gap: 0.45rem; flex: 1; }
    .p-meta-top { display: flex; justify-content: space-between; align-items: center; }
    .p-cat-label { font-size: 0.72rem; color: var(--teal); text-transform: uppercase; letter-spacing: 0.5px; font-weight: 800; }
    .p-rating-pill {
      display: inline-flex; align-items: center; gap: 0.22rem;
      background: #fef9c3; color: #854d0e; padding: 0.16rem 0.48rem;
      border-radius: 6px; font-size: 0.74rem; font-weight: 800;
    }
    .p-title {
      font-size: 1rem; font-weight: 700; color: var(--ink); line-height: 1.35; cursor: pointer;
      display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
    }
    .p-title:hover { color: var(--coral); }
    .p-desc {
      font-size: 0.81rem; color: var(--muted); line-height: 1.45;
      display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
    }

    .p-price-row { display: flex; align-items: baseline; gap: 0.45rem; flex-wrap: wrap; margin-top: 0.2rem; }
    .price-main { font-size: 1.38rem; font-weight: 800; color: var(--indigo); }
    .mrp-strike { font-size: 0.84rem; color: #94a3b8; text-decoration: line-through; }
    .save-tag { font-size: 0.74rem; color: #15803d; background: #dcfce7; padding: 0.14rem 0.45rem; border-radius: 6px; font-weight: 700; }

    .stock-line { font-size: 0.76rem; font-weight: 700; }
    .stock-ok { color: #059669; }
    .stock-low { color: #e11d48; }

    .p-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 0.5rem; margin-top: auto; padding-top: 0.55rem; }
    .btn-add {
      background: #f1f5f9; color: var(--indigo); border: 1.5px solid #cbd5e1;
      padding: 0.6rem 0.5rem; border-radius: 12px; font-size: 0.82rem; font-weight: 800;
      cursor: pointer; transition: all 0.15s;
    }
    .btn-add:hover { background: var(--indigo); color: #fff; border-color: var(--indigo); }
    .btn-buy {
      background: linear-gradient(135deg, #ff5a1f, #f97316); color: #fff; border: none;
      padding: 0.6rem 0.5rem; border-radius: 12px; font-size: 0.82rem; font-weight: 800;
      cursor: pointer; box-shadow: 0 5px 12px rgba(255, 90, 31, 0.25); transition: all 0.15s;
    }
    .btn-buy:hover { filter: brightness(1.06); transform: translateY(-1px); }
    .btn-add:disabled, .btn-buy:disabled { background: #e2e8f0; color: #94a3b8; border-color: #e2e8f0; box-shadow: none; cursor: not-allowed; }

    /* Parent Reviews Section */
    .reviews-section {
      margin-top: 3rem; background: #fff; border-radius: 22px; padding: 2rem;
      border: 1px solid var(--border); box-shadow: 0 6px 24px rgba(15, 23, 42, 0.04);
    }
    .reviews-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 1rem; margin-top: 1.1rem; }
    .review-card { background: #f8fafc; border-radius: 14px; padding: 1.1rem; border: 1px solid #e2e8f0; }
    .review-stars { color: #f59e0b; font-size: 0.95rem; margin-bottom: 0.45rem; }
    .review-card p { font-size: 0.86rem; color: #334155; line-height: 1.5; margin-bottom: 0.7rem; }
    .review-author { font-size: 0.8rem; font-weight: 800; color: var(--indigo); }

    /* Footer */
    .footer {
      background: var(--indigo); color: #cbd5e1; padding: 2.6rem 4% 1.5rem; margin-top: 1rem;
    }
    .footer-grid {
      max-width: 1320px; margin: 0 auto 1.8rem;
      display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1.8rem;
    }
    .footer h4 { color: #fff; font-family: "Fredoka", sans-serif; font-size: 1.08rem; margin-bottom: 0.75rem; }
    .footer p, .footer li { font-size: 0.84rem; list-style: none; margin-bottom: 0.42rem; line-height: 1.5; }
    .footer-bottom {
      max-width: 1320px; margin: 0 auto; padding-top: 1.2rem;
      border-top: 1px solid rgba(255,255,255,0.12); text-align: center; font-size: 0.8rem; color: #94a3b8;
    }

    /* Drawers & Modals */
    .overlay {
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.6); backdrop-filter: blur(3px);
      display: flex; justify-content: flex-end; z-index: 40;
    }
    .modal-overlay {
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.65); backdrop-filter: blur(4px);
      display: flex; align-items: center; justify-content: center; padding: 1rem; z-index: 50;
    }
    .hidden { display: none !important; }
    .drawer {
      width: 100%; max-width: 440px; background: #fff; height: 100%;
      padding: 1.45rem; overflow-y: auto; display: flex; flex-direction: column; gap: 1rem;
    }
    .modal-box {
      width: 100%; max-width: 450px; background: #fff; border-radius: 20px;
      padding: 1.5rem; box-shadow: 0 24px 48px rgba(0,0,0,0.28);
      max-height: 90vh; overflow-y: auto;
    }
    .modal-box.wide { max-width: 700px; }
    .drawer-header { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #e2e8f0; padding-bottom: 0.75rem; }
    .icon-btn { background: #f1f5f9; border: none; width: 34px; height: 34px; border-radius: 999px; font-size: 1.35rem; cursor: pointer; color: #334155; display: grid; place-items: center; }

    .gift-meter {
      background: #f0fdf4; border: 1px solid #bbf7d0; color: #166534;
      padding: 0.7rem 0.85rem; border-radius: 12px; font-size: 0.82rem; font-weight: 700;
    }
    .gift-bar-bg { height: 7px; background: #dcfce7; border-radius: 999px; overflow: hidden; margin-top: 0.45rem; }
    .gift-bar-fill { height: 100%; background: linear-gradient(90deg, #10b981, #059669); transition: width 0.25s; }

    .cart-item {
      display: flex; justify-content: space-between; align-items: center;
      padding: 0.7rem 0; border-bottom: 1px solid #f1f5f9; gap: 0.5rem;
    }
    .qty-controls { display: flex; align-items: center; gap: 0.45rem; }
    .qty-controls button {
      width: 28px; height: 28px; border-radius: 8px; border: 1px solid #cbd5e1;
      background: #f8fafc; cursor: pointer; font-weight: 800;
    }
    .cart-summary { font-size: 1.18rem; text-align: right; color: var(--indigo); }
    .checkout-form, .auth-form { display: flex; flex-direction: column; gap: 0.7rem; }
    .checkout-form input, .checkout-form textarea, .checkout-form select,
    .auth-form input {
      padding: 0.72rem 0.85rem; border: 1.5px solid #e2e8f0; border-radius: 12px; font-size: 0.92rem; outline: none;
    }
    .checkout-form input:focus, .checkout-form textarea:focus, .auth-form input:focus { border-color: var(--coral); }
    .place-order-btn, .primary-btn {
      background: linear-gradient(135deg, #ff5a1f, #f97316); color: #fff; border: none;
      padding: 0.85rem 1rem; border-radius: 12px; font-weight: 800; font-size: 0.96rem; cursor: pointer; width: 100%;
    }
    .login-gate {
      background: #fff7ed; border: 1px solid #fed7aa; border-radius: 14px;
      padding: 1rem; text-align: center; display: flex; flex-direction: column; gap: 0.75rem;
    }
    .login-gate p { font-size: 0.88rem; color: #9a3412; font-weight: 600; }
    .order-message {
      padding: 1rem; border-radius: 12px; background: #dcfce7; color: #166534;
      font-weight: 700; display: flex; flex-direction: column; gap: 0.5rem;
    }
    .sms-note { font-size: 0.84rem; font-weight: 500; color: #14532d; }
    .view-orders-btn {
      background: #15803d; color: #fff; border: none; padding: 0.55rem 1rem;
      border-radius: 8px; font-weight: 700; cursor: pointer; width: fit-content;
    }
    .tabs { display: flex; gap: 0.5rem; margin: 0.9rem 0 1rem; }
    .tab-btn {
      flex: 1; padding: 0.62rem; border: 1.5px solid #e2e8f0; border-radius: 10px;
      background: #f8fafc; font-weight: 700; cursor: pointer; color: #475569;
    }
    .tab-btn.active { background: var(--indigo); color: #fff; border-color: var(--indigo); }
    .auth-error {
      background: #fee2e2; color: #b91c1c; padding: 0.65rem 0.8rem; border-radius: 10px;
      font-size: 0.86rem; margin-bottom: 0.75rem; font-weight: 700;
    }

    /* Quick View Modal */
    .detail-grid { display: grid; grid-template-columns: 1fr 1.2fr; gap: 1.3rem; margin-top: 1rem; }
    .detail-art {
      border-radius: 16px; min-height: 250px; display: grid; place-items: center; overflow: hidden;
    }
    .detail-art img { width: 100%; height: 100%; object-fit: cover; }
    .detail-info { display: flex; flex-direction: column; gap: 0.6rem; }
    .detail-bullets { padding-left: 1.1rem; font-size: 0.86rem; color: #334155; display: flex; flex-direction: column; gap: 0.35rem; margin: 0.2rem 0; }

    /* Orders + Visual 4-Step Tracker */
    .my-order-card {
      border: 1px solid #e2e8f0; border-radius: 16px; padding: 1.05rem;
      margin-bottom: 0.95rem; background: #f8fafc; display: flex; flex-direction: column; gap: 0.65rem;
    }
    .my-order-top { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.4rem; }
    .status-pill { padding: 0.24rem 0.7rem; border-radius: 999px; font-size: 0.76rem; font-weight: 800; }
    .status-Confirmed { background: #dbeafe; color: #1d4ed8; }
    .status-Packed { background: #ede9fe; color: #6d28d9; }
    .status-Shipped { background: #fef3c7; color: #b45309; }
    .status-Delivered { background: #dcfce7; color: #15803d; }
    .status-Cancelled { background: #fee2e2; color: #b91c1c; }

    .tracker {
      display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.35rem;
      background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 0.75rem 0.4rem;
    }
    .track-step {
      display: flex; flex-direction: column; align-items: center; text-align: center;
      font-size: 0.74rem; color: #94a3b8; font-weight: 700; gap: 0.3rem;
    }
    .track-dot {
      width: 26px; height: 26px; border-radius: 999px; background: #e2e8f0; color: #64748b;
      display: grid; place-items: center; font-size: 0.78rem; font-weight: 800;
    }
    .track-step.done { color: #15803d; }
    .track-step.done .track-dot { background: #16a34a; color: #fff; }
    .track-step.current .track-dot { box-shadow: 0 0 0 4px #bbf7d0; }
    .cancelled-banner { background: #fee2e2; color: #b91c1c; padding: 0.6rem 0.8rem; border-radius: 10px; font-size: 0.86rem; font-weight: 700; }
    .courier-box {
      background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 10px;
      padding: 0.7rem 0.85rem; font-size: 0.86rem; color: #1e3a8a;
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem;
    }
    .track-ext-btn { background: #2563eb; color: #fff; text-decoration: none; padding: 0.45rem 0.85rem; border-radius: 8px; font-weight: 700; font-size: 0.8rem; }
    .my-order-items { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 0.65rem 0.85rem; font-size: 0.88rem; }
    .my-order-meta { font-size: 0.84rem; color: #475569; line-height: 1.5; }

    .toast {
      position: fixed; bottom: 22px; left: 50%; transform: translateX(-50%);
      background: var(--indigo); color: #fff; padding: 0.75rem 1.35rem; border-radius: 999px;
      font-size: 0.86rem; font-weight: 700; z-index: 60; box-shadow: 0 12px 28px rgba(15,23,42,0.3);
    }

    @media (max-width: 900px) {
      .hero-grid { grid-template-columns: 1fr; }
      .detail-grid { grid-template-columns: 1fr; }
    }
    @media (max-width: 640px) {
      .search-wrap { order: 3; max-width: 100%; flex-basis: 100%; }
      .spot-card.featured { flex-direction: column; align-items: stretch; }
      .spot-card.featured .spot-media { width: 100%; }
    }
  </style>
</head>
<body>
  <div class="promo-strip">
    🎉 <span>FESTIVAL SALE:</span> Up to 42% OFF Bestsellers • 🎁 FREE Gift Wrap on orders ₹999+ • 🚚 Free Delivery Across India
  </div>

  <header class="navbar">
    <div class="brand" id="brandHomeBtn">
      <div class="brand-icon">🧸</div>
      <div class="brand-word">Toy<span>Box</span></div>
    </div>

    <form class="search-wrap" id="searchForm">
      <input type="text" id="searchInput" placeholder="Search supercars, RC monster trucks, STEM kits, plushies..." />
      <button type="submit" class="search-btn" aria-label="Search">🔍</button>
    </form>

    <div class="nav-actions">
      <button class="nav-pill" id="openWishBtn">❤️ <span id="wishCount">0</span></button>
      <button class="nav-pill" id="openAuthBtn">👤 Login / Sign Up</button>
      <button class="nav-pill orders-pill hidden" id="openOrdersBtn">📦 <span id="navUserGreet">My Orders</span></button>
      <button class="nav-pill hidden" id="logoutBtn">Logout</button>
      <button class="cart-pill" id="openCartBtn">🛒 Cart <span class="count-dot" id="cartCount">0</span></button>
    </div>
  </header>

  <!-- Hero Section -->
  <section class="hero">
    <div class="hero-grid">
      <div>
        <div class="hero-tag">✨ India's Favorite Online Toy Destination</div>
        <h1>Toys That Spark <span>Big Smiles</span> &amp; Bigger Imaginations.</h1>
        <p class="hero-desc">
          Explore BIS-certified die-cast supercars, high-speed 4WD RC trucks, solar STEM kits, and Montessori classics—packed with care and delivered fast across India.
        </p>
        <div class="hero-cta-row">
          <button class="btn-hero-primary" id="heroShopBtn">Explore All Toys →</button>
          <button class="btn-hero-ghost" id="heroDealsBtn">🔥 Today's Flash Deals</button>
        </div>
        <div class="countdown-pill">
          <span>⚡ Flash Deals End In:</span>
          <span class="timer-digits" id="dealTimer">04h : 38m : 12s</span>
        </div>
      </div>

      <div class="hero-showcase" id="heroShowcase"></div>
    </div>
  </section>

  <!-- Trust Badges -->
  <section class="trust-strip">
    <div class="trust-item">
      <div class="trust-ico">🛡️</div>
      <div><strong>100% BIS Safe</strong><span>Non-toxic child-tested materials</span></div>
    </div>
    <div class="trust-item">
      <div class="trust-ico">🚚</div>
      <div><strong>Free Pan-India Shipping</strong><span>Live tracking in My Orders</span></div>
    </div>
    <div class="trust-item">
      <div class="trust-ico">💳</div>
      <div><strong>Cash on Delivery &amp; UPI</strong><span>Pay safely your way</span></div>
    </div>
    <div class="trust-item">
      <div class="trust-ico">🎁</div>
      <div><strong>Free Gift Wrapping</strong><span>Unlocked on orders ₹999+</span></div>
    </div>
  </section>

  <main class="container" id="catalogSection">
    <!-- Shop by Age -->
    <div class="section-head">
      <div>
        <h2>Shop by Age Group</h2>
        <p>Find age-appropriate toys tailored to your child's stage.</p>
      </div>
    </div>
    <div class="age-grid">
      <div class="age-card age-all active" data-age="all">
        <div><h3>All Ages</h3><span>Full 18-toy collection</span></div>
        <div class="age-card-emoji">✨</div>
      </div>
      <div class="age-card age-03" data-age="0-3">
        <div><h3>0–3 Years</h3><span>Montessori, plush &amp; walkers</span></div>
        <div class="age-card-emoji">🧸</div>
      </div>
      <div class="age-card age-47" data-age="4-7">
        <div><h3>4–7 Years</h3><span>Die-cast cars, tiles &amp; art</span></div>
        <div class="age-card-emoji">🏎️</div>
      </div>
      <div class="age-card age-8p" data-age="8+">
        <div><h3>8+ Years</h3><span>RC trucks, drones &amp; STEM</span></div>
        <div class="age-card-emoji">🤖</div>
      </div>
    </div>

    <!-- Category & Sort Bar -->
    <div class="filter-bar">
      <div class="cat-pills">
        <button class="cat-pill active" data-cat="all">All Toys</button>
        <button class="cat-pill" data-cat="deals">🔥 Flash Deals</button>
        <button class="cat-pill" data-cat="Die-Cast">🏎️ Die-Cast</button>
        <button class="cat-pill" data-cat="RC Toys">🚙 RC &amp; Drones</button>
        <button class="cat-pill" data-cat="STEM">🤖 STEM</button>
        <button class="cat-pill" data-cat="Educational">🧱 Educational</button>
        <button class="cat-pill" data-cat="Plush">🧸 Plush</button>
        <button class="cat-pill" data-cat="Board Games">♟️ Games</button>
        <button class="cat-pill" data-cat="Outdoor">🚀 Outdoor</button>
      </div>
      <div class="sort-wrap">
        <span class="result-count" id="resultsText">Loading...</span>
        <select class="sort-select" id="sortSelect">
          <option value="featured">Featured</option>
          <option value="price_asc">Price: Low to High</option>
          <option value="price_desc">Price: High to Low</option>
          <option value="rating">Top Rated</option>
          <option value="discount">Biggest Savings</option>
        </select>
      </div>
    </div>

    <!-- Product Grid -->
    <div id="productGrid" class="product-grid"></div>

    <!-- Parent Reviews -->
    <section class="reviews-section">
      <div class="section-head" style="margin-bottom:0;">
        <div>
          <h2>Loved by Parents &amp; Kids Across India</h2>
          <p>4.8 ★ average rating across verified orders.</p>
        </div>
      </div>
      <div class="reviews-grid">
        <div class="review-card">
          <div class="review-stars">★★★★★</div>
          <p>"Ordered the Solar Robotics kit for my 9-year-old's birthday—zero batteries needed and he spent the whole weekend building all 6 models!"</p>
          <div class="review-author">— Priya M., Bengaluru • Verified Buyer</div>
        </div>
        <div class="review-card">
          <div class="review-stars">★★★★★</div>
          <p>"The 1:64 alloy supercar feels heavy and super detailed for ₹299. Delivery tracking inside My Orders was smooth and accurate."</p>
          <div class="review-author">— Rahul S., Kolkata • Verified Buyer</div>
        </div>
        <div class="review-card">
          <div class="review-stars">★★★★★</div>
          <p>"Wood finish on the Montessori rainbow stacker is completely smooth with no sharp edges. Safe for my toddler and looks gorgeous."</p>
          <div class="review-author">— Ananya D., Mumbai • Verified Buyer</div>
        </div>
      </div>
    </section>
  </main>

  <footer class="footer">
    <div class="footer-grid">
      <div>
        <h4>🧸 ToyBox</h4>
        <p>Handpicked, BIS-certified toys, collectibles, and STEM kits crafted to spark joy and curiosity for kids across India.</p>
      </div>
      <div>
        <h4>Popular Categories</h4>
        <ul>
          <li>Alloy Die-Cast Supercars</li>
          <li>4WD RC Monster Trucks &amp; Drones</li>
          <li>Solar Robotics &amp; STEM Labs</li>
          <li>Wooden Montessori &amp; Plushies</li>
        </ul>
      </div>
      <div>
        <h4>Why Shop With Us</h4>
        <ul>
          <li>Free Pan-India Delivery</li>
          <li>Cash on Delivery &amp; UPI Accepted</li>
          <li>Live Order Progress in My Orders</li>
          <li>Free Gift Wrapping on Orders ₹999+</li>
        </ul>
      </div>
    </div>
    <div class="footer-bottom">© 2026 ToyBox Store — Made with ❤️ for Little Explorers</div>
  </footer>

  <!-- Cart Drawer -->
  <div id="cartOverlay" class="overlay hidden">
    <div class="drawer">
      <div class="drawer-header">
        <h2>🛒 Your Cart</h2>
        <button id="closeCartBtn" class="icon-btn">&times;</button>
      </div>
      <div class="gift-meter" id="giftMeter">
        <span id="giftMeterText">Add ₹999 more to unlock FREE Gift Wrapping!</span>
        <div class="gift-bar-bg"><div class="gift-bar-fill" id="giftBarFill" style="width:0%"></div></div>
      </div>
      <div id="cartItems"></div>
      <div class="cart-summary">Subtotal: <strong>₹<span id="cartTotal">0</span></strong></div>

      <div id="checkoutLoginGate" class="login-gate">
        <p>Log in or create a free account to place your order and track delivery live inside My Orders.</p>
        <button type="button" class="primary-btn" id="cartLoginBtn">Login / Sign Up to Checkout</button>
      </div>

      <form id="checkoutForm" class="checkout-form hidden">
        <h3 style="font-size:1.05rem;">Delivery Details</h3>
        <input type="text" id="customerName" placeholder="Full Name" required />
        <input type="tel" id="phone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required />
        <textarea id="address" rows="2" placeholder="House/Flat No, Street, Landmark & City" required></textarea>
        <input type="text" id="pincode" placeholder="6-digit PIN Code" pattern="[0-9]{6}" required />
        <select id="paymentMethod" required>
          <option value="COD">Cash on Delivery (COD)</option>
          <option value="UPI">UPI / Online Payment</option>
        </select>
        <button type="submit" class="place-order-btn">Place Order Now</button>
      </form>

      <div id="orderMessage" class="order-message hidden"></div>
    </div>
  </div>

  <!-- Wishlist Modal -->
  <div id="wishModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2>❤️ Saved Wishlist</h2>
        <button id="closeWishBtn" class="icon-btn">&times;</button>
      </div>
      <div id="wishListBody" style="margin-top:0.8rem;"></div>
    </div>
  </div>

  <!-- Quick-View Product Modal -->
  <div id="productModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2 id="detailModalTitle">Toy Details</h2>
        <button id="closeProductBtn" class="icon-btn">&times;</button>
      </div>
      <div id="detailModalBody"></div>
    </div>
  </div>

  <!-- Login / Sign Up Modal -->
  <div id="authModal" class="modal-overlay hidden">
    <div class="modal-box">
      <div class="drawer-header">
        <h2 id="authModalTitle">Welcome Back</h2>
        <button id="closeAuthBtn" class="icon-btn">&times;</button>
      </div>
      <div class="tabs">
        <button type="button" class="tab-btn active" id="loginTabBtn">Sign In</button>
        <button type="button" class="tab-btn" id="signupTabBtn">Create Account</button>
      </div>
      <div id="authError" class="auth-error hidden"></div>

      <form id="loginForm" class="auth-form">
        <input type="email" id="loginEmail" placeholder="Email Address" required />
        <input type="password" id="loginPassword" placeholder="Password" required />
        <button type="submit" class="primary-btn">Sign In</button>
      </form>

      <form id="signupForm" class="auth-form hidden">
        <input type="text" id="signupName" placeholder="Full Name" required />
        <input type="email" id="signupEmail" placeholder="Email Address" required />
        <input type="tel" id="signupPhone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required />
        <input type="password" id="signupPassword" placeholder="Password (min 6 characters)" minlength="6" required />
        <button type="submit" class="primary-btn">Create Free Account</button>
      </form>
    </div>
  </div>

  <!-- My Orders Modal -->
  <div id="ordersModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2>📦 My Orders &amp; Tracking</h2>
        <button id="closeOrdersBtn" class="icon-btn">&times;</button>
      </div>
      <div id="myOrdersList" style="margin-top:0.8rem;"><p>Loading your orders...</p></div>
    </div>
  </div>

  <div id="toast" class="toast hidden"></div>

  <script>
    let allProducts = [];
    let products = [];
    let cart = JSON.parse(localStorage.getItem("toybox_cart") || "[]");
    let wishlist = JSON.parse(localStorage.getItem("toybox_wishlist") || "[]");
    let selectedAge = "all";
    let selectedCategory = "all";
    let selectedSort = "featured";
    let currentUser = null;
    let toastTimer = null;

    const grid = document.getElementById("productGrid");
    const heroShowcase = document.getElementById("heroShowcase");
    const resultsText = document.getElementById("resultsText");
    const cartOverlay = document.getElementById("cartOverlay");
    const cartItemsEl = document.getElementById("cartItems");
    const cartTotalEl = document.getElementById("cartTotal");
    const cartCountEl = document.getElementById("cartCount");
    const wishCountEl = document.getElementById("wishCount");
    const orderMsgEl = document.getElementById("orderMessage");

    const authModal = document.getElementById("authModal");
    const authErrorEl = document.getElementById("authError");
    const loginForm = document.getElementById("loginForm");
    const signupForm = document.getElementById("signupForm");
    const loginTabBtn = document.getElementById("loginTabBtn");
    const signupTabBtn = document.getElementById("signupTabBtn");
    const authModalTitle = document.getElementById("authModalTitle");

    const ordersModal = document.getElementById("ordersModal");
    const myOrdersList = document.getElementById("myOrdersList");
    const productModal = document.getElementById("productModal");
    const detailModalBody = document.getElementById("detailModalBody");
    const detailModalTitle = document.getElementById("detailModalTitle");
    const wishModal = document.getElementById("wishModal");
    const wishListBody = document.getElementById("wishListBody");
    const toastEl = document.getElementById("toast");

    function escapeHtml(str) {
      return String(str ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }

    function showToast(msg) {
      toastEl.textContent = msg;
      toastEl.classList.remove("hidden");
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => toastEl.classList.add("hidden"), 2300);
    }

    function startCountdown() {
      const el = document.getElementById("dealTimer");
      function tick() {
        const now = new Date();
        const end = new Date(now);
        end.setHours(23, 59, 59, 999);
        const diff = Math.max(0, Math.floor((end - now) / 1000));
        const h = String(Math.floor(diff / 3600)).padStart(2, "0");
        const m = String(Math.floor((diff % 3600) / 60)).padStart(2, "0");
        const s = String(diff % 60).padStart(2, "0");
        el.textContent = `${h}h : ${m}m : ${s}s`;
      }
      tick();
      setInterval(tick, 1000);
    }

    function getCategoryTheme(cat) {
      const map = {
        "Die-Cast": "theme-diecast",
        "RC Toys": "theme-rc",
        "STEM": "theme-stem",
        "Educational": "theme-edu",
        "Plush": "theme-plush",
        "Board Games": "theme-games",
        "Outdoor": "theme-outdoor"
      };
      return map[cat] || "theme-edu";
    }

    function getRibbonClass(badge) {
      const b = (badge || "").toLowerCase();
      if (b.includes("deal")) return "ribbon-deal";
      if (b.includes("pick") || b.includes("choice")) return "ribbon-choice";
      if (b.includes("new")) return "ribbon-new";
      return "ribbon-best";
    }

    function getDiscountPct(price, mrp) {
      if (!mrp || mrp <= price) return 0;
      return Math.round(((mrp - price) / mrp) * 100);
    }

    function hasValidImg(url) {
      return Boolean(url && (/^https?:\/\//i.test(url) || url.startsWith("/static/")));
    }

    function renderProductMedia(p, compact = false) {
      const artClass = compact ? "spot-emoji" : "p-emoji-art";
      const fallback = compact
        ? `<div class="${artClass}">${escapeHtml(p.emoji)}</div>`
        : `<div class="p-pedestal"><div class="${artClass}">${escapeHtml(p.emoji)}</div><div class="p-shadow"></div></div>`;
      if (hasValidImg(p.image_url)) {
        const hiddenFallback = compact
          ? `<div class="${artClass}" style="display:none;">${escapeHtml(p.emoji)}</div>`
          : `<div class="p-pedestal" style="display:none;"><div class="${artClass}">${escapeHtml(p.emoji)}</div><div class="p-shadow"></div></div>`;
        return `<img src="${escapeHtml(p.image_url)}" alt="${escapeHtml(p.name)}" loading="lazy" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';" />${hiddenFallback}`;
      }
      return fallback;
    }

    function renderHeroShowcase() {
      const picks = allProducts.slice(0, 3);
      if (!picks.length) return;
      heroShowcase.innerHTML = picks.map((p, idx) => {
        const disc = getDiscountPct(p.price, p.mrp);
        return `
          <div class="spot-card ${idx === 0 ? "featured" : ""}" onclick="openProductModal(${p.id})">
            <div class="spot-media ${getCategoryTheme(p.category)}">
              ${renderProductMedia(p, true)}
            </div>
            <div style="display:flex; flex-direction:column; gap:0.28rem;">
              <span class="spot-badge">${disc > 0 ? `${disc}% OFF` : escapeHtml(p.badge || "Featured")}</span>
              <div class="spot-name">${escapeHtml(p.name)}</div>
              <div style="font-size:0.74rem; color:#64748b;">★ ${Number(p.rating || 4.7).toFixed(1)} • Ages ${escapeHtml(p.age_group)}</div>
              <div class="spot-price">₹${Number(p.price).toLocaleString("en-IN")} ${p.mrp > p.price ? `<s>₹${Number(p.mrp).toLocaleString("en-IN")}</s>` : ""}</div>
            </div>
          </div>
        `;
      }).join("");
    }

    function renderProgressBar(status) {
      if (status === "Cancelled") {
        return `<div class="cancelled-banner">❌ This order was cancelled.</div>`;
      }
      const steps = ["Confirmed", "Packed", "Shipped", "Delivered"];
      const activeIdx = Math.max(0, steps.indexOf(status));
      return `
        <div class="tracker">
          ${steps.map((step, idx) => `
            <div class="track-step ${idx <= activeIdx ? "done" : ""} ${idx === activeIdx ? "current" : ""}">
              <div class="track-dot">${idx <= activeIdx ? "✓" : idx + 1}</div>
              <span>${step}</span>
            </div>
          `).join("")}
        </div>
      `;
    }

    function renderCourierBlock(o) {
      const hasCourier = o.courier_name || o.tracking_number || o.tracking_url;
      if (!hasCourier) return "";
      const safeUrl = (o.tracking_url && /^https?:\/\//i.test(o.tracking_url)) ? o.tracking_url : "";
      return `
        <div class="courier-box">
          <div>
            ${o.courier_name ? `<strong>Courier:</strong> ${escapeHtml(o.courier_name)}` : ""}
            ${o.courier_name && o.tracking_number ? " • " : ""}
            ${o.tracking_number ? `<strong>AWB / ID:</strong> ${escapeHtml(o.tracking_number)}` : ""}
          </div>
          ${safeUrl ? `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer" class="track-ext-btn">Track Live Package ↗</a>` : ""}
        </div>
      `;
    }

    function renderOrderCard(o) {
      return `
        <div class="my-order-card">
          <div class="my-order-top">
            <strong>${escapeHtml(o.order_code)}</strong>
            <span class="status-pill status-${escapeHtml(o.status)}">${escapeHtml(o.status)}</span>
          </div>
          ${renderProgressBar(o.status)}
          ${renderCourierBlock(o)}
          <div class="my-order-meta">
            Placed on: ${escapeHtml(o.created_at)} • Payment: <strong>${escapeHtml(o.payment_method)}</strong> • Total: <strong>₹${Number(o.total_amount).toLocaleString("en-IN")}</strong>
          </div>
          <div class="my-order-items">
            ${o.items.map(item => `<div>• ${escapeHtml(item.name)} × ${item.qty} — ₹${Number(item.price * item.qty).toLocaleString("en-IN")}</div>`).join("")}
          </div>
          <div class="my-order-meta">
            <strong>Deliver to:</strong> ${escapeHtml(o.customer_name)} (${escapeHtml(o.phone)})<br />
            ${escapeHtml(o.address)} — PIN: ${escapeHtml(o.pincode)}
          </div>
        </div>
      `;
    }

    async function checkAuth() {
      const res = await fetch("/api/auth/me", { cache: "no-store" });
      const data = await res.json();
      currentUser = data.user || null;
      updateAuthUI();
    }

    function updateAuthUI() {
      const openAuthBtn = document.getElementById("openAuthBtn");
      const openOrdersBtn = document.getElementById("openOrdersBtn");
      const logoutBtn = document.getElementById("logoutBtn");
      const navUserGreet = document.getElementById("navUserGreet");
      const loginGate = document.getElementById("checkoutLoginGate");
      const checkoutForm = document.getElementById("checkoutForm");

      if (currentUser) {
        navUserGreet.textContent = `${currentUser.name.split(" ")[0]}'s Orders`;
        openAuthBtn.classList.add("hidden");
        openOrdersBtn.classList.remove("hidden");
        logoutBtn.classList.remove("hidden");

        loginGate.classList.add("hidden");
        checkoutForm.classList.remove("hidden");
        if (!document.getElementById("customerName").value) {
          document.getElementById("customerName").value = currentUser.name;
        }
        if (!document.getElementById("phone").value) {
          document.getElementById("phone").value = currentUser.phone;
        }
      } else {
        openAuthBtn.classList.remove("hidden");
        openOrdersBtn.classList.add("hidden");
        logoutBtn.classList.add("hidden");

        loginGate.classList.remove("hidden");
        checkoutForm.classList.add("hidden");
      }
    }

    function openAuthModal(tab = "login") {
      authErrorEl.classList.add("hidden");
      if (tab === "signup") {
        signupTabBtn.classList.add("active");
        loginTabBtn.classList.remove("active");
        signupForm.classList.remove("hidden");
        loginForm.classList.add("hidden");
        authModalTitle.textContent = "Create Account";
      } else {
        loginTabBtn.classList.add("active");
        signupTabBtn.classList.remove("active");
        loginForm.classList.remove("hidden");
        signupForm.classList.add("hidden");
        authModalTitle.textContent = "Welcome Back";
      }
      authModal.classList.remove("hidden");
    }

    function showAuthError(msg) {
      authErrorEl.textContent = msg;
      authErrorEl.classList.remove("hidden");
    }

    function toggleWishlist(e, productId) {
      e.stopPropagation();
      if (wishlist.includes(productId)) {
        wishlist = wishlist.filter(id => id !== productId);
        showToast("Removed from Wishlist");
      } else {
        wishlist.push(productId);
        showToast("Saved to Wishlist ❤️");
      }
      localStorage.setItem("toybox_wishlist", JSON.stringify(wishlist));
      wishCountEl.textContent = wishlist.length;
      renderProducts();
    }

    function openWishlist() {
      const saved = allProducts.filter(p => wishlist.includes(p.id));
      if (!saved.length) {
        wishListBody.innerHTML = "<p style='color:#64748b; padding:1rem 0;'>No saved toys yet. Tap the ❤️ on any toy to save it for later!</p>";
      } else {
        wishListBody.innerHTML = saved.map(p => `
          <div class="cart-item">
            <div>
              <strong>${escapeHtml(p.name)}</strong><br />
              <small style="color:#64748b;">₹${Number(p.price).toLocaleString("en-IN")} • Ages ${escapeHtml(p.age_group)}</small>
            </div>
            <div style="display:flex; gap:0.4rem;">
              <button class="btn-buy" style="padding:0.45rem 0.8rem;" onclick="addToCart(${p.id}, false); wishModal.classList.add('hidden');">Add to Cart</button>
              <button class="btn-add" style="padding:0.45rem 0.7rem;" onclick="toggleWishlist(event, ${p.id}); openWishlist();">✕</button>
            </div>
          </div>
        `).join("");
      }
      wishModal.classList.remove("hidden");
    }

    function setCategory(cat) {
      selectedCategory = cat;
      document.querySelectorAll(".cat-pill").forEach(el => {
        el.classList.toggle("active", el.dataset.cat === cat);
      });
      loadProducts();
    }

    async function loadProducts(initial = false) {
      const search = document.getElementById("searchInput").value.trim();
      const params = new URLSearchParams({
        age: selectedAge,
        category: selectedCategory,
        search: search,
        sort: selectedSort
      });
      const res = await fetch(`/api/products?${params.toString()}`);
      products = await res.json();
      if (initial || !allProducts.length) {
        allProducts = products.slice();
        renderHeroShowcase();
      }
      renderProducts();
    }

    function renderProducts() {
      resultsText.textContent = `${products.length} toy${products.length === 1 ? "" : "s"}`;
      wishCountEl.textContent = wishlist.length;

      if (!products.length) {
        grid.innerHTML = `<div style="grid-column:1/-1; background:#fff; padding:2.5rem; border-radius:18px; text-align:center; color:#64748b; border:1px solid #e2e8f0;">
          No toys matched that filter.
          <button class="cat-pill active" style="margin-left:0.6rem;" onclick="resetFilters()">Show All Toys</button>
        </div>`;
        return;
      }

      grid.innerHTML = products.map(p => {
        const disc = getDiscountPct(p.price, p.mrp);
        const savings = Math.max(0, (p.mrp || 0) - p.price);
        const lowStock = p.stock > 0 && p.stock <= 8;
        const wished = wishlist.includes(p.id);

        return `
          <article class="p-card">
            <div class="p-top-tags">
              ${p.badge ? `<span class="p-ribbon ${getRibbonClass(p.badge)}">${escapeHtml(p.badge)}</span>` : `<span></span>`}
              <button class="wish-btn" onclick="toggleWishlist(event, ${p.id})" title="Save to Wishlist">${wished ? "❤️" : "🤍"}</button>
            </div>
            <div class="p-media ${getCategoryTheme(p.category)}" onclick="openProductModal(${p.id})">
              ${renderProductMedia(p, false)}
              <span class="p-age-chip">Ages ${escapeHtml(p.age_group)}</span>
              ${disc > 0 ? `<span class="p-disc-chip">-${disc}%</span>` : ""}
            </div>
            <div class="p-body">
              <div class="p-meta-top">
                <span class="p-cat-label">${escapeHtml(p.category)}</span>
                <span class="p-rating-pill">★ ${Number(p.rating || 4.6).toFixed(1)} (${Number(p.reviews_count || 120).toLocaleString("en-IN")})</span>
              </div>
              <h3 class="p-title" onclick="openProductModal(${p.id})">${escapeHtml(p.name)}</h3>
              <p class="p-desc">${escapeHtml(p.description)}</p>
              <div class="p-price-row">
                <span class="price-main">₹${Number(p.price).toLocaleString("en-IN")}</span>
                ${p.mrp > p.price ? `<span class="mrp-strike">₹${Number(p.mrp).toLocaleString("en-IN")}</span>` : ""}
                ${savings > 0 ? `<span class="save-tag">Save ₹${savings.toLocaleString("en-IN")}</span>` : ""}
              </div>
              <div class="stock-line ${p.stock === 0 || lowStock ? "stock-low" : "stock-ok"}">
                ${p.stock === 0 ? "Out of stock" : (lowStock ? `🔥 Hurry! Only ${p.stock} left` : "✓ In stock • Free Delivery")}
              </div>
              <div class="p-actions">
                <button class="btn-add" onclick="addToCart(${p.id}, false)" ${p.stock === 0 ? "disabled" : ""}>+ Add</button>
                <button class="btn-buy" onclick="addToCart(${p.id}, true)" ${p.stock === 0 ? "disabled" : ""}>Buy Now</button>
              </div>
            </div>
          </article>
        `;
      }).join("");
    }

    function resetFilters() {
      document.getElementById("searchInput").value = "";
      selectedAge = "all";
      selectedSort = "featured";
      document.getElementById("sortSelect").value = "featured";
      document.querySelectorAll(".age-card").forEach(c => c.classList.toggle("active", c.dataset.age === "all"));
      setCategory("all");
    }

    function openProductModal(productId) {
      const p = products.find(i => i.id === productId) || allProducts.find(i => i.id === productId);
      if (!p) return;
      const disc = getDiscountPct(p.price, p.mrp);
      detailModalTitle.textContent = p.category;
      detailModalBody.innerHTML = `
        <div class="detail-grid">
          <div class="detail-art ${getCategoryTheme(p.category)}">
            ${renderProductMedia(p, false)}
          </div>
          <div class="detail-info">
            <h2 style="font-size:1.3rem; line-height:1.25; color:var(--indigo);">${escapeHtml(p.name)}</h2>
            <span class="p-rating-pill" style="width:fit-content;">★ ${Number(p.rating || 4.6).toFixed(1)} • ${Number(p.reviews_count || 120).toLocaleString("en-IN")} verified ratings</span>
            <div class="p-price-row">
              <span class="price-main" style="font-size:1.7rem;">₹${Number(p.price).toLocaleString("en-IN")}</span>
              ${p.mrp > p.price ? `<span class="mrp-strike">₹${Number(p.mrp).toLocaleString("en-IN")}</span>` : ""}
              ${disc > 0 ? `<span class="save-tag">${disc}% OFF</span>` : ""}
            </div>
            <p style="font-size:0.9rem; color:#334155; line-height:1.55;">${escapeHtml(p.description)}</p>
            <ul class="detail-bullets">
              <li><strong>Age Group:</strong> ${escapeHtml(p.age_group)} years</li>
              <li><strong>Quality &amp; Safety:</strong> Non-toxic, BIS safety certified</li>
              <li><strong>Shipping:</strong> Free Pan-India delivery + live tracking in My Orders</li>
              <li><strong>Stock:</strong> ${p.stock > 0 ? `${p.stock} units ready to dispatch` : "Currently out of stock"}</li>
            </ul>
            <div class="p-actions" style="padding-top:0.5rem;">
              <button class="btn-add" onclick="addToCart(${p.id}, false); productModal.classList.add('hidden');" ${p.stock === 0 ? "disabled" : ""}>Add to Cart</button>
              <button class="btn-buy" onclick="productModal.classList.add('hidden'); addToCart(${p.id}, true);" ${p.stock === 0 ? "disabled" : ""}>Buy Now</button>
            </div>
          </div>
        </div>
      `;
      productModal.classList.remove("hidden");
    }

    function saveCart() {
      localStorage.setItem("toybox_cart", JSON.stringify(cart));
      renderCart();
    }

    function addToCart(productId, openCheckout = false) {
      const product = products.find(p => p.id === productId) || allProducts.find(p => p.id === productId);
      if (!product || product.stock === 0) return;
      const existing = cart.find(item => item.id === productId);
      if (existing) {
        if (existing.qty < product.stock) existing.qty += 1;
      } else {
        cart.push({ id: product.id, name: product.name, price: product.price, qty: 1 });
      }
      saveCart();
      if (openCheckout) {
        orderMsgEl.classList.add("hidden");
        cartOverlay.classList.remove("hidden");
      } else {
        showToast(`Added "${product.name}" to Cart 🛒`);
      }
    }

    function changeQty(productId, delta) {
      const item = cart.find(i => i.id === productId);
      if (!item) return;
      item.qty += delta;
      if (item.qty <= 0) cart = cart.filter(i => i.id !== productId);
      saveCart();
    }

    function renderCart() {
      const totalCount = cart.reduce((sum, item) => sum + item.qty, 0);
      const totalPrice = cart.reduce((sum, item) => sum + item.price * item.qty, 0);
      cartCountEl.textContent = totalCount;
      cartTotalEl.textContent = totalPrice.toLocaleString("en-IN");

      const goal = 999;
      const pct = Math.min(100, Math.round((totalPrice / goal) * 100));
      document.getElementById("giftBarFill").style.width = `${pct}%`;
      document.getElementById("giftMeterText").textContent = totalPrice >= goal
        ? "🎉 You unlocked FREE Gift Wrapping + Free Express Delivery!"
        : `Add ₹${(goal - totalPrice).toLocaleString("en-IN")} more to unlock FREE Gift Wrapping!`;

      if (!cart.length) {
        cartItemsEl.innerHTML = "<p style='color:#64748b; padding:0.5rem 0;'>Your cart is empty—add a toy to get started!</p>";
        return;
      }
      cartItemsEl.innerHTML = cart.map(item => `
        <div class="cart-item">
          <div>
            <strong style="font-size:0.9rem;">${escapeHtml(item.name)}</strong><br />
            <small style="color:#64748b;">₹${Number(item.price).toLocaleString("en-IN")} × ${item.qty}</small>
          </div>
          <div class="qty-controls">
            <button onclick="changeQty(${item.id}, -1)">-</button>
            <span>${item.qty}</span>
            <button onclick="changeQty(${item.id}, 1)">+</button>
          </div>
        </div>
      `).join("");
    }

    async function openMyOrders() {
      if (!currentUser) {
        openAuthModal("login");
        return;
      }
      ordersModal.classList.remove("hidden");
      myOrdersList.innerHTML = "<p>Loading your orders...</p>";

      const res = await fetch("/api/my-orders", { cache: "no-store" });
      if (!res.ok) {
        myOrdersList.innerHTML = "<p>Please sign in again to view your orders.</p>";
        return;
      }
      const orders = await res.json();
      if (!orders.length) {
        myOrdersList.innerHTML = "<p style='color:#64748b; padding:1rem 0;'>You haven't placed any orders yet.</p>";
        return;
      }
      myOrdersList.innerHTML = orders.map(renderOrderCard).join("");
    }

    // Event bindings
    document.getElementById("brandHomeBtn").addEventListener("click", resetFilters);
    document.getElementById("heroShopBtn").addEventListener("click", () => {
      document.getElementById("catalogSection").scrollIntoView({ behavior: "smooth" });
    });
    document.getElementById("heroDealsBtn").addEventListener("click", () => {
      setCategory("deals");
      document.getElementById("catalogSection").scrollIntoView({ behavior: "smooth" });
    });

    document.querySelectorAll(".age-card").forEach(card => {
      card.addEventListener("click", () => {
        document.querySelectorAll(".age-card").forEach(c => c.classList.remove("active"));
        card.classList.add("active");
        selectedAge = card.dataset.age;
        loadProducts();
      });
    });

    document.querySelectorAll(".cat-pill").forEach(btn => {
      btn.addEventListener("click", () => setCategory(btn.dataset.cat));
    });

    document.getElementById("searchForm").addEventListener("submit", (e) => {
      e.preventDefault();
      loadProducts();
      document.getElementById("catalogSection").scrollIntoView({ behavior: "smooth" });
    });
    document.getElementById("searchInput").addEventListener("input", () => loadProducts());
    document.getElementById("sortSelect").addEventListener("change", (e) => {
      selectedSort = e.target.value;
      loadProducts();
    });

    document.getElementById("openCartBtn").addEventListener("click", () => {
      orderMsgEl.classList.add("hidden");
      cartOverlay.classList.remove("hidden");
    });
    document.getElementById("closeCartBtn").addEventListener("click", () => cartOverlay.classList.add("hidden"));
    document.getElementById("openWishBtn").addEventListener("click", openWishlist);
    document.getElementById("closeWishBtn").addEventListener("click", () => wishModal.classList.add("hidden"));
    document.getElementById("closeProductBtn").addEventListener("click", () => productModal.classList.add("hidden"));

    document.getElementById("openAuthBtn").addEventListener("click", () => openAuthModal("login"));
    document.getElementById("cartLoginBtn").addEventListener("click", () => openAuthModal("login"));
    document.getElementById("closeAuthBtn").addEventListener("click", () => authModal.classList.add("hidden"));
    loginTabBtn.addEventListener("click", () => openAuthModal("login"));
    signupTabBtn.addEventListener("click", () => openAuthModal("signup"));

    document.getElementById("openOrdersBtn").addEventListener("click", openMyOrders);
    document.getElementById("closeOrdersBtn").addEventListener("click", () => ordersModal.classList.add("hidden"));

    document.getElementById("logoutBtn").addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST" });
      currentUser = null;
      document.getElementById("customerName").value = "";
      document.getElementById("phone").value = "";
      updateAuthUI();
      showToast("Signed out");
    });

    loginForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      authErrorEl.classList.add("hidden");
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: document.getElementById("loginEmail").value,
          password: document.getElementById("loginPassword").value
        })
      });
      const data = await res.json();
      if (!res.ok) return showAuthError(data.error || "Sign in failed.");
      currentUser = data.user;
      loginForm.reset();
      authModal.classList.add("hidden");
      updateAuthUI();
      showToast(`Welcome back, ${currentUser.name.split(" ")[0]}!`);
    });

    signupForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      authErrorEl.classList.add("hidden");
      const res = await fetch("/api/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: document.getElementById("signupName").value,
          email: document.getElementById("signupEmail").value,
          phone: document.getElementById("signupPhone").value,
          password: document.getElementById("signupPassword").value
        })
      });
      const data = await res.json();
      if (!res.ok) return showAuthError(data.error || "Sign up failed.");
      currentUser = data.user;
      signupForm.reset();
      authModal.classList.add("hidden");
      updateAuthUI();
      showToast("Account created! 🎉");
    });

    document.getElementById("checkoutForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!currentUser) return openAuthModal("login");
      if (!cart.length) return alert("Add at least one toy to your cart first.");

      const payload = {
        customer_name: document.getElementById("customerName").value,
        phone: document.getElementById("phone").value,
        address: document.getElementById("address").value,
        pincode: document.getElementById("pincode").value,
        payment_method: document.getElementById("paymentMethod").value,
        items: cart.map(i => ({ id: i.id, qty: i.qty }))
      };

      const res = await fetch("/api/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const result = await res.json();

      if (!res.ok) {
        if (res.status === 401) openAuthModal("login");
        alert(result.error || "Could not place order.");
        return;
      }

      cart = [];
      saveCart();
      document.getElementById("address").value = "";
      document.getElementById("pincode").value = "";
      loadProducts();

      const smsText = result.sms_sent
        ? "Confirmation SMS sent to your mobile number."
        : "Track your live order status anytime inside My Orders.";

      orderMsgEl.innerHTML = `
        <div>🎉 Order Confirmed! ID: ${escapeHtml(result.order_code)} | Total: ₹${Number(result.total_amount).toLocaleString("en-IN")}</div>
        <div class="sms-note">${smsText}</div>
        <button type="button" class="view-orders-btn" id="viewJustPlacedBtn">Track in My Orders</button>
      `;
      orderMsgEl.classList.remove("hidden");
      document.getElementById("viewJustPlacedBtn").addEventListener("click", () => {
        cartOverlay.classList.add("hidden");
        openMyOrders();
      });
    });

    startCountdown();
    checkAuth();
    loadProducts(true);
    renderCart();
  </script>
</body>
</html>
"""

ADMIN_LOGIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ToyBox Admin Login</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #1e1b4b; color: #f8fafc; display: grid; place-items: center; min-height: 100vh; margin: 0; }
    .box { background: #312e81; padding: 2rem; border-radius: 16px; width: 90%; max-width: 360px; box-shadow: 0 16px 36px rgba(0,0,0,0.35); }
    h1 { font-size: 1.4rem; margin-bottom: 1rem; }
    input { width: 100%; padding: 0.75rem; border-radius: 10px; border: 1px solid #6366f1; background: #1e1b4b; color: #fff; margin-bottom: 1rem; box-sizing: border-box; }
    button { width: 100%; padding: 0.78rem; border: none; border-radius: 10px; background: #ff5a1f; color: #fff; font-weight: 800; cursor: pointer; }
    .err { color: #fca5a5; margin-bottom: 0.8rem; font-size: 0.9rem; }
    a { color: #c7d2fe; display: block; text-align: center; margin-top: 1rem; font-size: 0.85rem; text-decoration: none; }
  </style>
</head>
<body>
  <div class="box">
    <h1>🔒 ToyBox Admin</h1>
    {% if error %}<div class="err">{{ error }}</div>{% endif %}
    <form method="POST" action="/admin/login">
      <input type="password" name="password" placeholder="Enter Admin Password" required autofocus />
      <button type="submit">Sign In</button>
    </form>
    <a href="/">← Back to Store</a>
  </div>
</body>
</html>
"""

ADMIN_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ToyBox Admin — Orders &amp; Catalog</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #f1f5f9; color: #0f172a; margin: 0; padding: 1.5rem 5%; }
    .top { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 1rem; margin-bottom: 1.2rem; }
    .pills { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.4rem; }
    .pill { display: inline-block; padding: 0.28rem 0.7rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700; }
    .pill-ok { background: #dcfce7; color: #166534; }
    .pill-warn { background: #fef3c7; color: #92400e; }
    .btn { background: #1e1b4b; color: #fff; padding: 0.55rem 1rem; border-radius: 8px; text-decoration: none; font-weight: 600; border: none; cursor: pointer; }
    .btn-red { background: #dc2626; }
    .notice { background: #e0f2fe; color: #075985; padding: 0.75rem 1rem; border-radius: 10px; margin-bottom: 1rem; font-weight: 600; font-size: 0.92rem; }
    .panel { background: #fff; border-radius: 12px; padding: 1.15rem 1.25rem; margin-bottom: 1.2rem; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
    .grid-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 0.6rem; margin-top: 0.75rem; }
    .grid-form input, .grid-form select { padding: 0.52rem 0.68rem; border-radius: 6px; border: 1px solid #cbd5e1; font-size: 0.86rem; }
    .prod-row { display: grid; grid-template-columns: 1.4fr 0.6fr 0.6fr 0.5fr 1.6fr auto; gap: 0.5rem; align-items: center; padding: 0.6rem 0; border-bottom: 1px solid #f1f5f9; }
    .prod-row input { padding: 0.42rem 0.55rem; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 0.84rem; width: 100%; box-sizing: border-box; }
    .order-card { background: #fff; border-radius: 12px; padding: 1.25rem; margin-bottom: 1rem; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
    .row { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.6rem; }
    .items { background: #f8fafc; padding: 0.7rem; border-radius: 8px; margin: 0.6rem 0; font-size: 0.92rem; }
    .admin-update-form { display: flex; flex-direction: column; gap: 0.6rem; margin-top: 0.75rem; padding-top: 0.75rem; border-top: 1px solid #e2e8f0; }
    .admin-actions { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.6rem; }
    .save-btn { background: #16a34a; color: #fff; border: none; padding: 0.48rem 0.95rem; border-radius: 6px; cursor: pointer; font-weight: 600; }
    details summary { cursor: pointer; font-weight: 700; font-size: 1rem; }
    @media (max-width: 820px) { .prod-row { grid-template-columns: 1fr 1fr; } }
  </style>
</head>
<body>
  <div class="top">
    <div>
      <h1 style="margin:0;">📦 ToyBox Admin — {{ orders|length }} Orders • {{ products|length }} Toys</h1>
      <div class="pills">
        <span class="pill {{ 'pill-ok' if is_pg else 'pill-warn' }}">
          {{ '● DB: PostgreSQL (Permanent)' if is_pg else '● DB: SQLite (Temporary)' }}
        </span>
        <span class="pill {{ 'pill-ok' if sms_ready else 'pill-warn' }}">
          {{ '● SMS: TextBee Ready' if sms_ready else '● SMS: Not configured yet' }}
        </span>
      </div>
    </div>
    <div style="display:flex; gap:0.6rem;">
      <a href="/" class="btn">View Store</a>
      <a href="/admin/logout" class="btn btn-red">Logout</a>
    </div>
  </div>

  {% if msg %}
    <div class="notice">{{ msg }}</div>
  {% endif %}

  <div class="panel">
    <details>
      <summary>➕ Add a New Toy to Your Store</summary>
      <form method="POST" action="/admin/products/add" class="grid-form">
        <input type="text" name="name" placeholder="Toy Name" required />
        <select name="category" required>
          <option value="Die-Cast">Die-Cast</option>
          <option value="RC Toys">RC Toys</option>
          <option value="STEM">STEM</option>
          <option value="Educational">Educational</option>
          <option value="Plush">Plush</option>
          <option value="Board Games">Board Games</option>
          <option value="Outdoor">Outdoor</option>
        </select>
        <select name="age_group" required>
          <option value="0-3">0-3 Years</option>
          <option value="4-7">4-7 Years</option>
          <option value="8+">8+ Years</option>
        </select>
        <input type="number" name="price" placeholder="Selling Price (₹)" min="1" required />
        <input type="number" name="mrp" placeholder="M.R.P. (₹)" min="1" required />
        <input type="number" name="stock" placeholder="Stock Qty" min="0" value="15" required />
        <input type="text" name="emoji" placeholder="Fallback Emoji (e.g. 🏎️)" value="🎁" required />
        <input type="text" name="badge" placeholder="Badge (Best Seller, Flash Deal)" />
        <input type="text" name="image_url" placeholder="Image URL or /static/images/photo.png" />
        <input type="text" name="description" placeholder="Short description" required style="grid-column: 1 / -1;" />
        <button type="submit" class="save-btn" style="width:fit-content;">Add Toy to Catalog</button>
      </form>
    </details>
  </div>

  <div class="panel">
    <details>
      <summary>🖼️ Manage Existing Toys (Update Photos, Prices &amp; Stock)</summary>
      <div style="margin-top:0.8rem;">
        {% for p in products %}
          <form method="POST" action="/admin/products/update/{{ p.id }}" class="prod-row">
            <strong style="font-size:0.88rem;">{{ p.name }}</strong>
            <input type="number" name="price" value="{{ p.price }}" min="1" title="Price" />
            <input type="number" name="mrp" value="{{ p.mrp or p.price }}" min="1" title="MRP" />
            <input type="number" name="stock" value="{{ p.stock }}" min="0" title="Stock" />
            <input type="text" name="image_url" value="{{ p.image_url or '' }}" placeholder="/static/images/photo.png or https://..." />
            <button type="submit" class="save-btn">Save</button>
          </form>
        {% endfor %}
      </div>
    </details>
  </div>

  {% if sms_ready %}
    <form method="POST" action="/admin/test-sms" class="panel" style="display:flex; align-items:center; flex-wrap:wrap; gap:0.6rem;">
      <strong>📲 Test SMS:</strong>
      <input type="tel" name="phone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required style="padding:0.48rem 0.7rem; border-radius:6px; border:1px solid #cbd5e1;" />
      <button type="submit" class="save-btn">Send Test SMS</button>
    </form>
  {% endif %}

  {% if not orders %}
    <p>No orders placed yet.</p>
  {% endif %}

  {% for o in orders %}
    <div class="order-card">
      <div class="row">
        <strong>{{ o.order_code }}</strong>
        <span>{{ o.created_at }} • <strong>₹{{ o.total_amount }} ({{ o.payment_method }})</strong></span>
      </div>
      <div>
        <strong>{{ o.customer_name }}</strong> — 📞 {{ o.phone }}<br />
        📍 {{ o.address }} (PIN: {{ o.pincode }})
      </div>
      <div class="items">
        {% for item in o['items'] %}
          <div>• {{ item.name }} × {{ item.qty }} (₹{{ item.price * item.qty }})</div>
        {% endfor %}
      </div>
      <form method="POST" action="/admin/status/{{ o.id }}" class="admin-update-form">
        <div class="grid-form" style="margin-top:0;">
          <select name="status">
            {% for st in ['Confirmed', 'Packed', 'Shipped', 'Delivered', 'Cancelled'] %}
              <option value="{{ st }}" {% if o.status == st %}selected{% endif %}>{{ st }}</option>
            {% endfor %}
          </select>
          <input type="text" name="courier_name" value="{{ o.courier_name or '' }}" placeholder="Courier (e.g. Delhivery, India Post)" />
          <input type="text" name="tracking_number" value="{{ o.tracking_number or '' }}" placeholder="AWB / Tracking Number" />
          <input type="text" name="tracking_url" value="{{ o.tracking_url or '' }}" placeholder="Tracking URL (https://...)" />
        </div>
        <div class="admin-actions">
          {% if sms_ready %}
            <label style="font-size:0.86rem; display:flex; align-items:center; gap:0.35rem;">
              <input type="checkbox" name="notify_sms" value="1" /> Notify customer via SMS
            </label>
          {% else %}
            <span style="font-size:0.82rem; color:#64748b;">Updates show live in each customer's My Orders.</span>
          {% endif %}
          <button type="submit" class="save-btn">Save Update</button>
        </div>
      </form>
    </div>
  {% endfor %}
</body>
</html>
"""


@app.route("/")
def home():
    return Response(HTML_PAGE, mimetype="text/html; charset=utf-8")


@app.route("/api/products", methods=["GET"])
def get_products():
    age = request.args.get("age", "").strip()
    category = request.args.get("category", "").strip()
    search = request.args.get("search", "").strip().lower()
    sort = request.args.get("sort", "featured").strip()

    query = "SELECT * FROM products WHERE 1=1"
    params = []

    if age and age != "all":
        query += " AND age_group = ?"
        params.append(age)
    if category and category != "all":
        if category == "deals":
            query += " AND (LOWER(badge) LIKE '%deal%' OR (mrp > price AND (mrp - price) * 100 >= mrp * 30))"
        else:
            query += " AND category = ?"
            params.append(category)
    if search:
        query += " AND (LOWER(name) LIKE ? OR LOWER(category) LIKE ? OR LOWER(description) LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])

    with get_db() as db:
        rows = db.fetchall(query + " ORDER BY id ASC", tuple(params))

    if sort == "price_asc":
        rows.sort(key=lambda r: r["price"])
    elif sort == "price_desc":
        rows.sort(key=lambda r: r["price"], reverse=True)
    elif sort == "rating":
        rows.sort(key=lambda r: (float(r.get("rating") or 0), int(r.get("reviews_count") or 0)), reverse=True)
    elif sort == "discount":
        rows.sort(
            key=lambda r: ((r.get("mrp") or r["price"]) - r["price"]) / max(r.get("mrp") or r["price"], 1),
            reverse=True,
        )

    return jsonify(rows)


@app.route("/api/auth/me", methods=["GET"])
def auth_me():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"user": None})
    with get_db() as db:
        user = db.fetchone(
            "SELECT id, name, email, phone FROM users WHERE id = ?", (user_id,)
        )
    if not user:
        session.pop("user_id", None)
        return jsonify({"user": None})
    return jsonify({"user": user})


@app.route("/api/auth/register", methods=["POST"])
def auth_register():
    data = request.get_json() or {}
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    phone = str(data.get("phone", "")).strip()
    password = str(data.get("password", ""))

    if not name or not email or not phone or len(password) < 6:
        return jsonify({"error": "Fill all fields and use a password of at least 6 characters."}), 400

    pw_hash = generate_password_hash(password)
    integrity_errors = (sqlite3.IntegrityError,)
    if psycopg2 is not None:
        integrity_errors = (sqlite3.IntegrityError, psycopg2.IntegrityError)

    try:
        with get_db() as db:
            now = datetime.now().isoformat(timespec="seconds")
            if db.is_pg:
                row = db.fetchone(
                    "INSERT INTO users (name, email, phone, password_hash, created_at) VALUES (?, ?, ?, ?, ?) RETURNING id",
                    (name, email, phone, pw_hash, now),
                )
                user_id = row["id"]
            else:
                cur = db.execute(
                    "INSERT INTO users (name, email, phone, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                    (name, email, phone, pw_hash, now),
                )
                user_id = cur.lastrowid
                cur.close()
    except integrity_errors:
        return jsonify({"error": "An account with this email already exists. Try signing in."}), 409

    session.permanent = True
    session["user_id"] = user_id
    return jsonify({"user": {"id": user_id, "name": name, "email": email, "phone": phone}}), 201


@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json() or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    with get_db() as db:
        user = db.fetchone("SELECT * FROM users WHERE email = ?", (email,))

    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    session.permanent = True
    session["user_id"] = user["id"]
    return jsonify({
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "phone": user["phone"],
        }
    })


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout():
    session.pop("user_id", None)
    return jsonify({"message": "Logged out."})


@app.route("/api/orders", methods=["POST"])
def create_order():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Please sign in to place an order."}), 401

    data = request.get_json() or {}
    items = data.get("items", [])

    required_fields = ["customer_name", "phone", "address", "pincode", "payment_method"]
    if not items or any(not str(data.get(f, "")).strip() for f in required_fields):
        return jsonify({"error": "Please fill all shipping fields and add at least one toy."}), 400

    customer_name = data["customer_name"].strip()
    customer_phone = data["phone"].strip()
    payment_method = data["payment_method"].strip()

    with get_db() as db:
        total_amount = 0
        verified_items = []

        for item in items:
            try:
                product_id = int(item["id"])
                qty = int(item.get("qty", 0))
            except (KeyError, TypeError, ValueError):
                return jsonify({"error": "Invalid product in cart."}), 400

            product = db.fetchone("SELECT * FROM products WHERE id = ?", (product_id,))
            if not product or qty <= 0:
                return jsonify({"error": "Invalid product in cart."}), 400
            if product["stock"] < qty:
                return jsonify({"error": f"Only {product['stock']} left in stock for {product['name']}."}), 400

            total_amount += product["price"] * qty
            verified_items.append({
                "id": product["id"],
                "name": product["name"],
                "price": product["price"],
                "qty": qty,
            })

        for item in verified_items:
            db.execute(
                "UPDATE products SET stock = stock - ? WHERE id = ?",
                (item["qty"], item["id"]),
            ).close()

        order_code = f"TOY-{int(datetime.now().timestamp())}"
        now = datetime.now().isoformat(timespec="seconds")
        db.execute("""
            INSERT INTO orders (
                user_id, order_code, customer_name, phone, address, pincode,
                payment_method, items_json, total_amount, status,
                courier_name, tracking_number, tracking_url, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            order_code,
            customer_name,
            customer_phone,
            data["address"].strip(),
            data["pincode"].strip(),
            payment_method,
            json.dumps(verified_items),
            total_amount,
            "Confirmed",
            "",
            "",
            "",
            now,
            now,
        )).close()

    item_summary = ", ".join(f"{i['name']} x{i['qty']}" for i in verified_items)
    if len(item_summary) > 45:
        item_summary = f"{len(verified_items)} item(s)"

    sms_text = (
        f"ToyBox Order Confirmed! ID: {order_code}. "
        f"Items: {item_summary}. Total: Rs.{total_amount} ({payment_method}). "
        f"Thank you for shopping with us!"
    )
    sms_sent, _ = send_textbee_sms(
        customer_phone,
        sms_text,
        idempotency_key=f"order-{order_code}",
    )

    return jsonify({
        "message": "Order placed successfully!",
        "order_code": order_code,
        "total_amount": total_amount,
        "sms_sent": sms_sent,
    }), 201


@app.route("/api/my-orders", methods=["GET"])
def my_orders():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    with get_db() as db:
        rows = db.fetchall(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC", (user_id,)
        )

    for order in rows:
        order["items"] = json.loads(order["items_json"])
    return jsonify(rows)


@app.route("/api/orders", methods=["GET"])
def list_orders():
    if not session.get("is_admin"):
        return jsonify({"error": "Unauthorized"}), 401
    with get_db() as db:
        rows = db.fetchall("SELECT * FROM orders ORDER BY id DESC")
    return jsonify(rows)


@app.route("/admin")
def admin_panel():
    if not session.get("is_admin"):
        return render_template_string(ADMIN_LOGIN_HTML, error=None)

    with get_db() as db:
        rows = db.fetchall("SELECT * FROM orders ORDER BY id DESC")
        products = db.fetchall("SELECT * FROM products ORDER BY id ASC")

    for order in rows:
        order["items"] = json.loads(order["items_json"])

    return render_template_string(
        ADMIN_DASHBOARD_HTML,
        orders=rows,
        products=products,
        is_pg=USE_POSTGRES,
        sms_ready=bool(TEXTBEE_API_KEY),
        msg=request.args.get("msg"),
    )


@app.route("/admin/login", methods=["POST"])
def admin_login():
    password = request.form.get("password", "")
    if hmac.compare_digest(password, ADMIN_PASSWORD):
        session.permanent = True
        session["is_admin"] = True
        return redirect(url_for("admin_panel"))
    return render_template_string(ADMIN_LOGIN_HTML, error="Wrong password. Try again."), 401


@app.route("/admin/products/add", methods=["POST"])
def admin_add_product():
    if not session.get("is_admin"):
        return redirect(url_for("admin_panel"))

    name = request.form.get("name", "").strip()
    category = request.form.get("category", "Educational").strip()
    age_group = request.form.get("age_group", "4-7").strip()
    emoji = request.form.get("emoji", "🎁").strip() or "🎁"
    badge = request.form.get("badge", "").strip()
    image_url = sanitize_url(request.form.get("image_url", ""), allow_static=True)
    description = request.form.get("description", "").strip()

    try:
        price = max(1, int(request.form.get("price", 0)))
        mrp = max(price, int(request.form.get("mrp", price)))
        stock = max(0, int(request.form.get("stock", 10)))
    except ValueError:
        return redirect(url_for("admin_panel", msg="Invalid price or stock number."))

    if not name or not description:
        return redirect(url_for("admin_panel", msg="Toy name and description are required."))

    with get_db() as db:
        db.execute("""
            INSERT INTO products
            (name, category, age_group, price, mrp, stock, emoji, description, rating, reviews_count, badge, image_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (name, category, age_group, price, mrp, stock, emoji, description, 4.7, 15, badge, image_url)).close()

    return redirect(url_for("admin_panel", msg=f"Added '{name}' to your store!"))


@app.route("/admin/products/update/<int:product_id>", methods=["POST"])
def admin_update_product(product_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_panel"))

    image_url = sanitize_url(request.form.get("image_url", ""), allow_static=True)
    try:
        price = max(1, int(request.form.get("price", 0)))
        mrp = max(price, int(request.form.get("mrp", price)))
        stock = max(0, int(request.form.get("stock", 0)))
    except ValueError:
        return redirect(url_for("admin_panel", msg="Invalid price or stock value."))

    with get_db() as db:
        db.execute(
            "UPDATE products SET price = ?, mrp = ?, stock = ?, image_url = ? WHERE id = ?",
            (price, mrp, stock, image_url, product_id),
        ).close()

    return redirect(url_for("admin_panel", msg="Product updated!"))


@app.route("/admin/test-sms", methods=["POST"])
def admin_test_sms():
    if not session.get("is_admin"):
        return redirect(url_for("admin_panel"))
    phone = request.form.get("phone", "").strip()
    ok, detail = send_textbee_sms(phone, "ToyBox SMS test successful! Your store notifications are live.")
    msg = f"Test SMS queued for {phone}!" if ok else f"Test SMS failed: {detail}"
    return redirect(url_for("admin_panel", msg=msg))


@app.route("/admin/status/<int:order_id>", methods=["POST"])
def update_order_status(order_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_panel"))

    new_status = request.form.get("status", "Confirmed")
    courier_name = request.form.get("courier_name", "").strip()
    tracking_number = request.form.get("tracking_number", "").strip()
    tracking_url = sanitize_url(request.form.get("tracking_url", ""))
    notify_sms = request.form.get("notify_sms") == "1"
    msg = None

    if new_status in VALID_STATUSES:
        now = datetime.now().isoformat(timespec="seconds")
        with get_db() as db:
            order = db.fetchone("SELECT * FROM orders WHERE id = ?", (order_id,))
            db.execute("""
                UPDATE orders
                SET status = ?, courier_name = ?, tracking_number = ?, tracking_url = ?, updated_at = ?
                WHERE id = ?
            """, (new_status, courier_name, tracking_number, tracking_url, now, order_id)).close()

        msg = f"Updated {order['order_code']} to {new_status}." if order else "Order updated."
        if notify_sms and order:
            extra = f" via {courier_name}" if courier_name else ""
            awb = f" AWB: {tracking_number}." if tracking_number else ""
            sms_text = (
                f"ToyBox Update: Order {order['order_code']} is now {new_status}{extra}.{awb} "
                f"Total: Rs.{order['total_amount']}."
            )
            ok, detail = send_textbee_sms(order["phone"], sms_text)
            msg = (
                f"Order {order['order_code']} updated to {new_status} (SMS sent)."
                if ok
                else f"Order {order['order_code']} updated to {new_status} (SMS failed: {detail})."
            )

    return redirect(url_for("admin_panel", msg=msg) if msg else url_for("admin_panel"))


@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    return redirect(url_for("admin_panel"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
