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
    ("1:64 Alloy Die-Cast Supercar", "Die-Cast", "4-7", 299, 499, 20, "🏎️", "Metal body pull-back sports car with opening doors and rubber grip tires.", 4.7, 1420, "Best Seller", ""),
    ("Solar Robotics 6-in-1 STEM Kit", "STEM", "8+", 899, 1399, 12, "🤖", "Build 6 solar-powered working robots—space rover, boat, windmill & more. No batteries required.", 4.6, 864, "ToyBox's Choice", ""),
    ("Wooden Montessori Rainbow Stacker", "Educational", "0-3", 549, 799, 15, "🌈", "Non-toxic natural beechwood nesting arches painted with child-safe water colors.", 4.8, 632, "Best Seller", ""),
    ("RC Off-Road Stunt Monster Truck", "RC Toys", "8+", 1499, 2499, 8, "🚙", "2.4GHz rechargeable 4WD remote control truck with independent shock absorbers and LED headlights.", 4.5, 1105, "Limited Deal", ""),
    ("Plush Astronaut Teddy (35cm)", "Plush", "0-3", 449, 699, 18, "🧸", "Ultra-soft washable cotton plushie with embroidered details, BIS safety certified.", 4.7, 940, "Top Rated", ""),
    ("Magnetic Building Tiles (42 Pcs)", "Educational", "4-7", 1199, 1899, 10, "🧱", "3D translucent magnetic geometric blocks for castles, rockets, and creative STEM structures.", 4.8, 1580, "Best Seller", ""),
    ("Die-Cast 5-Car Racing Collector Pack", "Die-Cast", "4-7", 799, 1199, 16, "🏁", "Set of 5 authentic 1:64 scale alloy race cars with metallic paint and smooth free-wheel axles.", 4.9, 2140, "Best Seller", ""),
    ("1:32 Alloy Muscle Car (Light & Sound)", "Die-Cast", "4-7", 649, 999, 14, "🚗", "Heavy die-cast metal coupe with realistic engine rev sounds, working headlights, and pull-back action.", 4.6, 728, "Limited Deal", ""),
    ("2.4GHz High-Speed Drift RC Sports Car", "RC Toys", "8+", 1899, 2999, 9, "⚡", "4WD drift racer reaching 25 km/h with swappable drift & racing tires plus dual rechargeable batteries.", 4.7, 895, "ToyBox's Choice", ""),
    ("Mini Hand-Sensor Hover Drone", "RC Toys", "8+", 1299, 1999, 11, "🛸", "360-degree obstacle-avoidance induction UFO drone with soft protective cage for safe indoor flying.", 4.4, 512, "New Arrival", ""),
    ("Electronic Circuit Explorer Lab (100+ Projects)", "STEM", "8+", 1349, 1999, 13, "🔬", "Snap-together electronics kit to build alarms, FM radios, flying fans, and light sensors safely.", 4.8, 610, "Top Rated", ""),
    ("Beginner Astronomical Space Telescope", "STEM", "8+", 1599, 2499, 7, "🔭", "Lightweight refractor telescope with 20x/30x/40x eyepieces, compass, and adjustable tabletop tripod.", 4.5, 384, "Limited Deal", ""),
    ("Magnetic Folding Wooden Chess & Ludo Set", "Board Games", "8+", 599, 899, 22, "♟️", "2-in-1 travel-friendly magnetic strategy board with smooth carved pieces and velvet storage slots.", 4.6, 1290, "Best Seller", ""),
    ("3x3 High-Speed Stickerless Magic Cube", "Board Games", "4-7", 249, 399, 35, "🧊", "Anti-pop corner-cutting speed cube pre-lubricated for ultra-smooth competitive turns.", 4.7, 3120, "Best Seller", ""),
    ("Reversible Mood Octopus Plushie (25cm)", "Plush", "0-3", 349, 599, 25, "🐙", "Flip-inside-out double-sided plush companion made with hypoallergenic velvety fabric.", 4.6, 1840, "Limited Deal", ""),
    ("Musical Baby Activity Walker & Piano", "Educational", "0-3", 1099, 1699, 10, "🎹", "Sit-to-stand learning walker with detachable musical keyboard, spinning gears, and lockable wheels.", 4.5, 476, "ToyBox's Choice", ""),
    ("Deluxe 150-Piece Art & Sketch Briefcase", "Educational", "4-7", 699, 1199, 19, "🎨", "Complete creative studio with oil pastels, watercolors, markers, crayons, and colored pencils.", 4.6, 982, "Limited Deal", ""),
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
            for row in db.fetchall("SELECT id, name, mrp FROM products")
        }
        for toy in CATALOG_TOYS:
            name, category, age_group, price, mrp, stock, emoji, desc, rating, reviews, badge, image_url = toy
            if name not in existing:
                db.execute("""
                    INSERT INTO products
                    (name, category, age_group, price, mrp, stock, emoji, description, rating, reviews_count, badge, image_url)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, toy).close()
            elif not existing[name].get("mrp"):
                db.execute("""
                    UPDATE products
                    SET mrp = ?, rating = ?, reviews_count = ?, badge = ?, description = ?
                    WHERE id = ?
                """, (mrp, rating, reviews, badge, desc, existing[name]["id"])).close()


init_db()

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ToyBox — Online Toy Store for Kids &amp; Collectors</title>
  <style>
    :root {
      --nav-dark: #131921;
      --nav-sub: #232f3e;
      --accent: #febd69;
      --accent-hover: #f3a847;
      --btn-yellow: #ffd814;
      --btn-yellow-hover: #f7ca00;
      --btn-orange: #ffa41c;
      --btn-orange-hover: #fa8900;
      --deal-red: #cc0c39;
      --link-blue: #007185;
      --bg: #e3e6e6;
      --text: #0f1111;
      --muted: #565959;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: "Segoe UI", system-ui, -apple-system, sans-serif; }
    body { background: var(--bg); color: var(--text); min-height: 100vh; display: flex; flex-direction: column; }

    /* Top Amazon-style Navbar */
    .top-nav {
      background: var(--nav-dark); color: #fff; padding: 0.55rem 3%;
      display: flex; align-items: center; gap: 0.9rem; position: sticky; top: 0; z-index: 30; flex-wrap: wrap;
    }
    .brand {
      display: flex; align-items: baseline; gap: 0.2rem; text-decoration: none; color: #fff;
      padding: 0.3rem 0.5rem; border: 1px solid transparent; border-radius: 3px; cursor: pointer;
    }
    .brand:hover { border-color: #fff; }
    .brand-name { font-size: 1.45rem; font-weight: 800; letter-spacing: -0.5px; }
    .brand-in { font-size: 0.85rem; color: var(--accent); font-weight: 700; }
    .deliver-to {
      display: flex; flex-direction: column; font-size: 0.72rem; color: #ccc;
      padding: 0.25rem 0.45rem; line-height: 1.2;
    }
    .deliver-to strong { font-size: 0.84rem; color: #fff; }

    .search-bar {
      flex: 1; min-width: 240px; display: flex; height: 40px;
      border-radius: 6px; overflow: hidden; background: #fff;
      box-shadow: 0 0 0 2px transparent; transition: box-shadow 0.15s;
    }
    .search-bar:focus-within { box-shadow: 0 0 0 3px #ff9900; }
    .search-cat {
      background: #e6e6e6; border: none; border-right: 1px solid #cdcdcd;
      padding: 0 0.65rem; font-size: 0.82rem; color: #333; cursor: pointer; max-width: 135px;
    }
    .search-bar input {
      flex: 1; border: none; padding: 0 0.85rem; font-size: 0.94rem; outline: none; color: #111;
    }
    .search-submit {
      background: var(--accent); border: none; padding: 0 1rem; cursor: pointer;
      font-size: 1.05rem; font-weight: 700; color: #111;
    }
    .search-submit:hover { background: var(--accent-hover); }

    .nav-right { display: flex; align-items: center; gap: 0.4rem; }
    .nav-tile {
      background: transparent; color: #fff; border: 1px solid transparent; border-radius: 3px;
      padding: 0.32rem 0.6rem; cursor: pointer; text-align: left; display: flex; flex-direction: column; line-height: 1.15;
    }
    .nav-tile:hover { border-color: #fff; }
    .nav-tile small { font-size: 0.72rem; color: #d1d5db; }
    .nav-tile strong { font-size: 0.86rem; font-weight: 700; }
    .cart-tile {
      display: flex; align-items: center; gap: 0.4rem; background: transparent; color: #fff;
      border: 1px solid transparent; border-radius: 3px; padding: 0.35rem 0.65rem; cursor: pointer;
    }
    .cart-tile:hover { border-color: #fff; }
    .cart-badge-wrap { position: relative; font-size: 1.45rem; line-height: 1; }
    .cart-count {
      position: absolute; top: -6px; right: -8px; background: #f08804; color: #111;
      font-size: 0.75rem; font-weight: 800; min-width: 20px; height: 20px;
      border-radius: 999px; display: grid; place-items: center; padding: 0 4px;
    }

    /* Sub Navbar */
    .sub-nav {
      background: var(--nav-sub); color: #fff; padding: 0.42rem 3%;
      display: flex; align-items: center; gap: 0.35rem; overflow-x: auto; scrollbar-width: none;
    }
    .sub-nav::-webkit-scrollbar { display: none; }
    .sub-link {
      background: transparent; color: #fff; border: 1px solid transparent; border-radius: 3px;
      padding: 0.32rem 0.68rem; font-size: 0.85rem; font-weight: 500; cursor: pointer; white-space: nowrap;
    }
    .sub-link:hover { border-color: #fff; }
    .sub-link.active { background: rgba(255,255,255,0.14); border-color: var(--accent); color: var(--accent); font-weight: 700; }

    /* Hero Banner */
    .hero-wrap {
      background: linear-gradient(120deg, #0f172a 0%, #1e3a5f 55%, #b45309 100%);
      color: #fff; padding: 2.2rem 4% 4.5rem; position: relative;
    }
    .hero-inner {
      max-width: 1380px; margin: 0 auto; display: flex; align-items: center;
      justify-content: space-between; gap: 1.5rem; flex-wrap: wrap;
    }
    .hero-copy { max-width: 660px; }
    .hero-eyebrow {
      display: inline-block; background: var(--deal-red); color: #fff; font-size: 0.75rem;
      font-weight: 800; padding: 0.25rem 0.65rem; border-radius: 4px; letter-spacing: 0.5px;
      text-transform: uppercase; margin-bottom: 0.7rem;
    }
    .hero-copy h1 { font-size: clamp(1.65rem, 3.2vw, 2.55rem); line-height: 1.15; margin-bottom: 0.65rem; }
    .hero-copy p { color: #e2e8f0; font-size: 0.98rem; line-height: 1.5; margin-bottom: 1.1rem; }
    .hero-perks { display: flex; flex-wrap: wrap; gap: 0.8rem 1.4rem; font-size: 0.84rem; color: #fde68a; font-weight: 600; }
    .hero-cta-box {
      background: rgba(255,255,255,0.1); backdrop-filter: blur(8px);
      border: 1px solid rgba(255,255,255,0.2); border-radius: 12px; padding: 1.1rem 1.4rem;
      min-width: 240px; text-align: center;
    }
    .hero-cta-box .big-off { font-size: 2rem; font-weight: 900; color: var(--accent); }
    .hero-cta-box p { font-size: 0.85rem; color: #f8fafc; margin: 0.3rem 0 0.8rem; }
    .hero-cta-btn {
      background: var(--btn-yellow); color: #111; border: none; padding: 0.55rem 1.1rem;
      border-radius: 999px; font-weight: 700; cursor: pointer; font-size: 0.88rem;
    }
    .hero-cta-btn:hover { background: var(--btn-yellow-hover); }

    /* Overlapping Category Cards */
    .main-container { max-width: 1420px; width: 100%; margin: -2.9rem auto 2.5rem; padding: 0 3%; position: relative; z-index: 5; flex: 1; }
    .cat-strip {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
      gap: 1rem; margin-bottom: 1.4rem;
    }
    .cat-card {
      background: #fff; border-radius: 8px; padding: 1rem 1.1rem;
      box-shadow: 0 2px 8px rgba(15,17,17,0.08); cursor: pointer;
      display: flex; align-items: center; gap: 0.85rem; border: 2px solid transparent; transition: all 0.15s;
    }
    .cat-card:hover { transform: translateY(-2px); box-shadow: 0 6px 16px rgba(15,17,17,0.12); }
    .cat-card.active { border-color: #f08804; background: #fffbeb; }
    .cat-icon {
      width: 48px; height: 48px; border-radius: 10px; display: grid; place-items: center;
      font-size: 1.7rem; background: #f3f4f6; flex-shrink: 0;
    }
    .cat-card h3 { font-size: 0.94rem; margin-bottom: 0.15rem; }
    .cat-card span { font-size: 0.78rem; color: var(--link-blue); font-weight: 600; }

    /* Toolbar */
    .toolbar {
      background: #fff; border-radius: 8px; padding: 0.75rem 1.1rem; margin-bottom: 1.2rem;
      display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.8rem;
      box-shadow: 0 1px 4px rgba(15,17,17,0.07);
    }
    .results-text { font-size: 0.9rem; color: var(--text); }
    .results-text strong { color: #c45500; }
    .toolbar-controls { display: flex; align-items: center; gap: 0.65rem; flex-wrap: wrap; }
    .age-pills { display: flex; gap: 0.35rem; flex-wrap: wrap; }
    .age-pill {
      padding: 0.35rem 0.75rem; border-radius: 999px; border: 1px solid #d5d9d9;
      background: #f7fafa; font-size: 0.8rem; font-weight: 600; cursor: pointer; color: #0f1111;
    }
    .age-pill.active { background: #232f3e; color: #fff; border-color: #232f3e; }
    .sort-select {
      padding: 0.4rem 0.7rem; border-radius: 8px; border: 1px solid #d5d9d9;
      background: #f0f2f2; font-size: 0.84rem; font-weight: 600; cursor: pointer;
    }

    /* Product Grid */
    .product-grid {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(255px, 1fr));
      gap: 1.15rem;
    }
    .p-card {
      background: #fff; border-radius: 8px; overflow: hidden;
      border: 1px solid #e5e7eb; display: flex; flex-direction: column;
      transition: box-shadow 0.18s, transform 0.18s; position: relative;
    }
    .p-card:hover { box-shadow: 0 8px 24px rgba(15,17,17,0.12); transform: translateY(-2px); }

    .p-ribbon {
      position: absolute; top: 10px; left: 10px; z-index: 2;
      font-size: 0.72rem; font-weight: 800; padding: 0.22rem 0.55rem; border-radius: 4px;
      letter-spacing: 0.2px;
    }
    .ribbon-best { background: #e47911; color: #fff; }
    .ribbon-deal { background: var(--deal-red); color: #fff; }
    .ribbon-choice { background: #232f3e; color: #fff; }
    .ribbon-new { background: #007185; color: #fff; }

    .p-media {
      height: 195px; display: flex; flex-direction: column; align-items: center; justify-content: center;
      position: relative; cursor: pointer; overflow: hidden; padding: 1rem;
    }
    .p-media img { max-width: 100%; max-height: 100%; object-fit: contain; transition: transform 0.2s; }
    .p-card:hover .p-media img { transform: scale(1.05); }
    .p-emoji-art {
      font-size: 4.4rem; filter: drop-shadow(0 10px 12px rgba(15,23,42,0.18));
      transition: transform 0.2s; line-height: 1;
    }
    .p-card:hover .p-emoji-art { transform: scale(1.08); }
    .p-age-chip {
      position: absolute; bottom: 8px; right: 8px; background: rgba(255,255,255,0.92);
      color: #334155; font-size: 0.7rem; font-weight: 700; padding: 0.18rem 0.5rem;
      border-radius: 999px; border: 1px solid #e2e8f0;
    }

    .theme-diecast { background: radial-gradient(circle at 50% 40%, #fff7ed 0%, #ffedd5 100%); }
    .theme-rc { background: radial-gradient(circle at 50% 40%, #eff6ff 0%, #dbeafe 100%); }
    .theme-stem { background: radial-gradient(circle at 50% 40%, #ecfeff 0%, #cffafe 100%); }
    .theme-edu { background: radial-gradient(circle at 50% 40%, #f0fdf4 0%, #dcfce7 100%); }
    .theme-plush { background: radial-gradient(circle at 50% 40%, #fdf2f8 0%, #fce7f3 100%); }
    .theme-games { background: radial-gradient(circle at 50% 40%, #f5f3ff 0%, #ede9fe 100%); }
    .theme-outdoor { background: radial-gradient(circle at 50% 40%, #fefce8 0%, #fef9c3 100%); }

    .p-body { padding: 0.95rem 1rem 1rem; display: flex; flex-direction: column; gap: 0.42rem; flex: 1; }
    .p-cat-label { font-size: 0.72rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.4px; font-weight: 700; }
    .p-title {
      font-size: 0.96rem; font-weight: 600; color: var(--text); line-height: 1.35; cursor: pointer;
      display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
    }
    .p-title:hover { color: #c7511f; }
    .p-rating { display: flex; align-items: center; gap: 0.35rem; font-size: 0.82rem; }
    .stars { color: #ffa41c; letter-spacing: 1px; font-size: 0.92rem; }
    .rev-count { color: var(--link-blue); font-weight: 500; }

    .p-price-row { display: flex; align-items: baseline; gap: 0.45rem; flex-wrap: wrap; margin-top: 0.15rem; }
    .discount-pct { color: var(--deal-red); font-size: 0.92rem; font-weight: 600; }
    .price-main { font-size: 1.38rem; font-weight: 700; color: var(--text); }
    .price-main sup { font-size: 0.76rem; font-weight: 600; }
    .mrp-text { font-size: 0.78rem; color: var(--muted); }
    .mrp-text s { margin-left: 2px; }

    .assured-row { font-size: 0.78rem; color: var(--muted); display: flex; align-items: center; gap: 0.35rem; flex-wrap: wrap; }
    .assured-badge { color: #007185; font-weight: 800; }
    .stock-ok { font-size: 0.78rem; color: #007600; font-weight: 600; }
    .stock-low { font-size: 0.78rem; color: #b12704; font-weight: 700; }

    .p-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 0.45rem; margin-top: auto; padding-top: 0.55rem; }
    .btn-add-amz {
      background: var(--btn-yellow); border: 1px solid #fcd200; color: #0f1111;
      padding: 0.52rem 0.5rem; border-radius: 999px; font-size: 0.82rem; font-weight: 600; cursor: pointer;
    }
    .btn-add-amz:hover { background: var(--btn-yellow-hover); }
    .btn-buy-amz {
      background: var(--btn-orange); border: 1px solid #ff8f00; color: #0f1111;
      padding: 0.52rem 0.5rem; border-radius: 999px; font-size: 0.82rem; font-weight: 600; cursor: pointer;
    }
    .btn-buy-amz:hover { background: var(--btn-orange-hover); }
    .btn-add-amz:disabled, .btn-buy-amz:disabled { background: #e5e7eb; border-color: #d1d5db; color: #9ca3af; cursor: not-allowed; }

    /* Footer */
    .back-top {
      background: #37475a; color: #fff; text-align: center; padding: 0.85rem;
      font-size: 0.85rem; font-weight: 600; cursor: pointer; border: none; width: 100%;
    }
    .back-top:hover { background: #485769; }
    .footer-main {
      background: var(--nav-sub); color: #ddd; padding: 2.2rem 5%;
      display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1.5rem;
    }
    .footer-main h4 { color: #fff; font-size: 0.95rem; margin-bottom: 0.7rem; }
    .footer-main p, .footer-main li { font-size: 0.83rem; color: #cbd5e1; list-style: none; margin-bottom: 0.4rem; line-height: 1.45; }
    .footer-bottom {
      background: var(--nav-dark); color: #9ca3af; text-align: center;
      padding: 1rem 5%; font-size: 0.8rem;
    }

    /* Drawers & Modals */
    .overlay {
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.58);
      display: flex; justify-content: flex-end; z-index: 40;
    }
    .modal-overlay {
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.65);
      display: flex; align-items: center; justify-content: center; padding: 1rem; z-index: 50;
    }
    .hidden { display: none !important; }
    .drawer {
      width: 100%; max-width: 440px; background: #fff; height: 100%;
      padding: 1.4rem; overflow-y: auto; display: flex; flex-direction: column; gap: 1rem;
    }
    .modal-box {
      width: 100%; max-width: 440px; background: #fff; border-radius: 12px;
      padding: 1.5rem; box-shadow: 0 24px 48px rgba(0,0,0,0.28);
      max-height: 90vh; overflow-y: auto;
    }
    .modal-box.wide { max-width: 680px; }
    .drawer-header { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #e5e7eb; padding-bottom: 0.7rem; margin-bottom: 0.3rem; }
    .icon-btn { background: none; border: none; font-size: 1.8rem; cursor: pointer; color: #334155; line-height: 1; }
    .free-ship-bar {
      background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46;
      padding: 0.6rem 0.8rem; border-radius: 8px; font-size: 0.84rem; font-weight: 600;
    }
    .cart-item {
      display: flex; justify-content: space-between; align-items: center;
      padding: 0.65rem 0; border-bottom: 1px solid #e2e8f0; gap: 0.5rem;
    }
    .qty-controls { display: flex; align-items: center; gap: 0.45rem; }
    .qty-controls button {
      width: 28px; height: 28px; border-radius: 6px; border: 1px solid #cbd5e1;
      background: #f8fafc; cursor: pointer; font-weight: 700;
    }
    .cart-summary { font-size: 1.18rem; text-align: right; }
    .checkout-form, .auth-form { display: flex; flex-direction: column; gap: 0.7rem; }
    .checkout-form input, .checkout-form textarea, .checkout-form select,
    .auth-form input {
      padding: 0.68rem; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 0.94rem;
    }
    .place-order-btn {
      background: var(--btn-yellow); border: 1px solid #fcd200; color: #0f1111;
      padding: 0.85rem; border-radius: 999px; font-weight: 700; font-size: 0.98rem; cursor: pointer;
    }
    .place-order-btn:hover { background: var(--btn-yellow-hover); }
    .primary-btn {
      background: var(--btn-yellow); border: 1px solid #fcd200; color: #0f1111;
      padding: 0.78rem 1rem; border-radius: 8px; font-weight: 700; font-size: 0.95rem; cursor: pointer; width: 100%;
    }
    .primary-btn:hover { background: var(--btn-yellow-hover); }
    .login-gate {
      background: #fffbeb; border: 1px solid #fde68a; border-radius: 10px;
      padding: 1rem; text-align: center; display: flex; flex-direction: column; gap: 0.75rem;
    }
    .login-gate p { font-size: 0.9rem; color: #92400e; }
    .order-message {
      padding: 0.95rem; border-radius: 8px; background: #dcfce7; color: #166534;
      font-weight: 600; display: flex; flex-direction: column; gap: 0.5rem;
    }
    .sms-note { font-size: 0.84rem; font-weight: 500; color: #14532d; }
    .view-orders-btn {
      background: #15803d; color: #fff; border: none; padding: 0.55rem 0.95rem;
      border-radius: 6px; font-weight: 600; cursor: pointer; width: fit-content;
    }
    .tabs { display: flex; gap: 0.5rem; margin: 0.8rem 0 1rem; }
    .tab-btn {
      flex: 1; padding: 0.6rem; border: 1px solid #cbd5e1; border-radius: 8px;
      background: #f8fafc; font-weight: 700; cursor: pointer; color: #475569;
    }
    .tab-btn.active { background: var(--nav-dark); color: #fff; border-color: var(--nav-dark); }
    .auth-error {
      background: #fee2e2; color: #b91c1c; padding: 0.65rem; border-radius: 8px;
      font-size: 0.88rem; margin-bottom: 0.75rem; font-weight: 600;
    }

    /* Quick-View Product Detail Modal */
    .detail-grid { display: grid; grid-template-columns: 1fr 1.25fr; gap: 1.25rem; margin-top: 0.8rem; }
    .detail-art {
      border-radius: 10px; min-height: 220px; display: grid; place-items: center; padding: 1.2rem;
    }
    .detail-art img { max-width: 100%; max-height: 220px; object-fit: contain; }
    .detail-info { display: flex; flex-direction: column; gap: 0.55rem; }
    .detail-bullets { padding-left: 1.1rem; font-size: 0.86rem; color: #334155; display: flex; flex-direction: column; gap: 0.3rem; margin: 0.25rem 0; }

    /* My Orders Cards + Visual Tracker */
    .my-order-card {
      border: 1px solid #e2e8f0; border-radius: 12px; padding: 1rem;
      margin-bottom: 0.95rem; background: #f8fafc; display: flex; flex-direction: column; gap: 0.65rem;
    }
    .my-order-top { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.4rem; }
    .status-pill { padding: 0.22rem 0.65rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700; }
    .status-Confirmed { background: #dbeafe; color: #1d4ed8; }
    .status-Packed { background: #ede9fe; color: #6d28d9; }
    .status-Shipped { background: #fef3c7; color: #b45309; }
    .status-Delivered { background: #dcfce7; color: #15803d; }
    .status-Cancelled { background: #fee2e2; color: #b91c1c; }

    .tracker {
      display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.35rem;
      background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 0.75rem 0.4rem;
    }
    .track-step {
      display: flex; flex-direction: column; align-items: center; text-align: center;
      font-size: 0.75rem; color: #94a3b8; font-weight: 600; gap: 0.3rem;
    }
    .track-dot {
      width: 26px; height: 26px; border-radius: 999px; background: #e2e8f0; color: #64748b;
      display: grid; place-items: center; font-size: 0.78rem; font-weight: 800;
    }
    .track-step.done { color: #15803d; }
    .track-step.done .track-dot { background: #16a34a; color: #fff; }
    .track-step.current .track-dot { box-shadow: 0 0 0 4px #bbf7d0; }
    .cancelled-banner {
      background: #fee2e2; color: #b91c1c; padding: 0.6rem 0.8rem;
      border-radius: 8px; font-size: 0.88rem; font-weight: 700;
    }
    .courier-box {
      background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 8px;
      padding: 0.7rem 0.85rem; font-size: 0.88rem; color: #1e3a8a;
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem;
    }
    .track-ext-btn {
      background: #2563eb; color: #fff; text-decoration: none; padding: 0.45rem 0.85rem;
      border-radius: 6px; font-weight: 700; font-size: 0.82rem; display: inline-block;
    }
    .my-order-items {
      background: #fff; border: 1px solid #e2e8f0; border-radius: 8px;
      padding: 0.65rem 0.8rem; font-size: 0.9rem;
    }
    .my-order-meta { font-size: 0.86rem; color: #475569; line-height: 1.45; }

    .toast {
      position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%);
      background: #131921; color: #fff; padding: 0.7rem 1.25rem; border-radius: 999px;
      font-size: 0.88rem; font-weight: 600; z-index: 60; box-shadow: 0 10px 25px rgba(0,0,0,0.28);
    }

    @media (max-width: 720px) {
      .deliver-to { display: none; }
      .detail-grid { grid-template-columns: 1fr; }
      .hero-wrap { padding-bottom: 3.6rem; }
      .search-bar { order: 3; width: 100%; flex-basis: 100%; }
    }
  </style>
</head>
<body>
  <!-- Top Amazon-Style Header -->
  <header class="top-nav">
    <div class="brand" id="brandHomeBtn">
      <span class="brand-name">ToyBox</span><span class="brand-in">store</span>
    </div>

    <div class="deliver-to">
      <span>Delivering across</span>
      <strong>📍 India</strong>
    </div>

    <form class="search-bar" id="searchForm">
      <select class="search-cat" id="searchCategory">
        <option value="all">All Toys</option>
        <option value="Die-Cast">Die-Cast</option>
        <option value="RC Toys">RC Toys</option>
        <option value="STEM">STEM Kits</option>
        <option value="Educational">Educational</option>
        <option value="Plush">Plushies</option>
        <option value="Board Games">Board Games</option>
        <option value="Outdoor">Outdoor</option>
      </select>
      <input type="text" id="searchInput" placeholder="Search ToyBox — die-cast cars, RC trucks, drones, STEM..." />
      <button type="submit" class="search-submit" aria-label="Search">🔍</button>
    </form>

    <div class="nav-right">
      <button class="nav-tile" id="openAuthBtn">
        <small>Hello, sign in</small>
        <strong>Account &amp; Login</strong>
      </button>

      <button class="nav-tile hidden" id="openOrdersBtn">
        <small id="navUserGreet">Returns</small>
        <strong>&amp; My Orders</strong>
      </button>

      <button class="nav-tile hidden" id="logoutBtn">
        <small>Signed in</small>
        <strong>Logout</strong>
      </button>

      <button class="cart-tile" id="openCartBtn">
        <span class="cart-badge-wrap">🛒<span class="cart-count" id="cartCount">0</span></span>
        <strong style="font-size:0.88rem;">Cart</strong>
      </button>
    </div>
  </header>

  <!-- Sub-Navigation Bar -->
  <nav class="sub-nav">
    <button class="sub-link active" data-cat="all">☰ All Toys</button>
    <button class="sub-link" data-cat="deals">🔥 Today's Deals</button>
    <button class="sub-link" data-cat="Die-Cast">🏎️ Die-Cast Cars</button>
    <button class="sub-link" data-cat="RC Toys">🚙 RC &amp; Drones</button>
    <button class="sub-link" data-cat="STEM">🤖 STEM &amp; Science</button>
    <button class="sub-link" data-cat="Educational">🧱 Montessori &amp; Art</button>
    <button class="sub-link" data-cat="Plush">🧸 Plushies</button>
    <button class="sub-link" data-cat="Board Games">♟️ Board Games</button>
    <button class="sub-link" data-cat="Outdoor">🚀 Play Tents</button>
  </nav>

  <!-- Hero Banner -->
  <section class="hero-wrap">
    <div class="hero-inner">
      <div class="hero-copy">
        <span class="hero-eyebrow">Great ToyBox Festival</span>
        <h1>Top-Rated Collectibles, RC Racers &amp; STEM Kits</h1>
        <p>Handpicked, BIS-certified toys for every age group—from 1:64 alloy die-cast supercars to solar robotics and cuddly plushies.</p>
        <div class="hero-perks">
          <span>✓ FREE Delivery Pan-India</span>
          <span>✓ Cash on Delivery &amp; UPI</span>
          <span>✓ 100% Genuine &amp; BIS Safe</span>
        </div>
      </div>
      <div class="hero-cta-box">
        <div class="big-off">UP TO 42% OFF</div>
        <p>Limited-time deals on Bestsellers</p>
        <button class="hero-cta-btn" id="heroDealsBtn">Shop Today's Deals</button>
      </div>
    </div>
  </section>

  <!-- Main Content -->
  <main class="main-container">
    <!-- Category Showcase Cards -->
    <div class="cat-strip">
      <div class="cat-card" data-cat-card="Die-Cast">
        <div class="cat-icon">🏎️</div>
        <div><h3>Die-Cast Cars</h3><span>Shop collectibles →</span></div>
      </div>
      <div class="cat-card" data-cat-card="RC Toys">
        <div class="cat-icon">🚙</div>
        <div><h3>RC &amp; Drones</h3><span>High-speed fun →</span></div>
      </div>
      <div class="cat-card" data-cat-card="STEM">
        <div class="cat-icon">🤖</div>
        <div><h3>STEM &amp; Robotics</h3><span>Build &amp; learn →</span></div>
      </div>
      <div class="cat-card" data-cat-card="Educational">
        <div class="cat-icon">🧱</div>
        <div><h3>Educational</h3><span>Blocks &amp; art →</span></div>
      </div>
      <div class="cat-card" data-cat-card="Board Games">
        <div class="cat-icon">♟️</div>
        <div><h3>Games &amp; Cubes</h3><span>Family classics →</span></div>
      </div>
    </div>

    <!-- Filter & Sort Toolbar -->
    <div class="toolbar">
      <div class="results-text" id="resultsText">Loading catalog...</div>
      <div class="toolbar-controls">
        <div class="age-pills">
          <button class="age-pill active" data-age="all">All Ages</button>
          <button class="age-pill" data-age="0-3">0–3 Yrs</button>
          <button class="age-pill" data-age="4-7">4–7 Yrs</button>
          <button class="age-pill" data-age="8+">8+ Yrs</button>
        </div>
        <select class="sort-select" id="sortSelect">
          <option value="featured">Sort by: Featured</option>
          <option value="price_asc">Price: Low to High</option>
          <option value="price_desc">Price: High to Low</option>
          <option value="rating">Avg. Customer Review</option>
          <option value="discount">Biggest Discount</option>
        </select>
      </div>
    </div>

    <!-- Product Grid -->
    <div id="productGrid" class="product-grid"></div>
  </main>

  <!-- Footer -->
  <button class="back-top" onclick="window.scrollTo({top: 0, behavior: 'smooth'})">Back to top</button>
  <footer class="footer-main">
    <div>
      <h4>ToyBox Store</h4>
      <p>Your trusted online destination for safe, durable, and inspiring toys delivered across India.</p>
    </div>
    <div>
      <h4>Shop by Category</h4>
      <ul>
        <li>Die-Cast Collectible Cars</li>
        <li>Remote Control &amp; Drones</li>
        <li>STEM &amp; Solar Robotics</li>
        <li>Montessori &amp; Plush Toys</li>
      </ul>
    </div>
    <div>
      <h4>Customer Promise</h4>
      <ul>
        <li>BIS Safety Certified Products</li>
        <li>Free Pan-India Shipping</li>
        <li>Live Tracking in My Orders</li>
        <li>Cash on Delivery &amp; UPI</li>
      </ul>
    </div>
  </footer>
  <div class="footer-bottom">© 2026 ToyBox Store — All Rights Reserved</div>

  <!-- Cart Drawer -->
  <div id="cartOverlay" class="overlay hidden">
    <div class="drawer">
      <div class="drawer-header">
        <h2>Shopping Cart</h2>
        <button id="closeCartBtn" class="icon-btn">&times;</button>
      </div>
      <div class="free-ship-bar">✓ Your order qualifies for FREE Pan-India Delivery!</div>
      <div id="cartItems" class="cart-items"></div>
      <div class="cart-summary">Subtotal: <strong>₹<span id="cartTotal">0</span></strong></div>

      <div id="checkoutLoginGate" class="login-gate">
        <p>Sign in or create a free ToyBox account to place your order and track live delivery inside My Orders.</p>
        <button type="button" class="primary-btn" id="cartLoginBtn">Sign In / Create Account</button>
      </div>

      <form id="checkoutForm" class="checkout-form hidden">
        <h3>Delivery Address</h3>
        <input type="text" id="customerName" placeholder="Full Name" required />
        <input type="tel" id="phone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required />
        <textarea id="address" rows="2" placeholder="House/Flat No, Street, Landmark & City" required></textarea>
        <input type="text" id="pincode" placeholder="6-digit PIN Code" pattern="[0-9]{6}" required />
        <select id="paymentMethod" required>
          <option value="COD">Cash on Delivery (COD)</option>
          <option value="UPI">UPI / Online Payment</option>
        </select>
        <button type="submit" class="place-order-btn">Place Your Order</button>
      </form>

      <div id="orderMessage" class="order-message hidden"></div>
    </div>
  </div>

  <!-- Product Detail Quick-View Modal -->
  <div id="productModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2 id="detailModalTitle">Product Details</h2>
        <button id="closeProductBtn" class="icon-btn">&times;</button>
      </div>
      <div id="detailModalBody"></div>
    </div>
  </div>

  <!-- Login / Sign Up Modal -->
  <div id="authModal" class="modal-overlay hidden">
    <div class="modal-box">
      <div class="drawer-header">
        <h2 id="authModalTitle">Sign In to ToyBox</h2>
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
        <button type="submit" class="primary-btn">Create Your ToyBox Account</button>
      </form>
    </div>
  </div>

  <!-- My Orders Modal -->
  <div id="ordersModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2>📦 Your Orders</h2>
        <button id="closeOrdersBtn" class="icon-btn">&times;</button>
      </div>
      <div id="myOrdersList"><p>Loading your orders...</p></div>
    </div>
  </div>

  <div id="toast" class="toast hidden"></div>

  <script>
    let products = [];
    let cart = JSON.parse(localStorage.getItem("toybox_cart") || "[]");
    let selectedAge = "all";
    let selectedCategory = "all";
    let selectedSort = "featured";
    let currentUser = null;
    let toastTimer = null;

    const grid = document.getElementById("productGrid");
    const resultsText = document.getElementById("resultsText");
    const cartOverlay = document.getElementById("cartOverlay");
    const cartItemsEl = document.getElementById("cartItems");
    const cartTotalEl = document.getElementById("cartTotal");
    const cartCountEl = document.getElementById("cartCount");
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
      toastTimer = setTimeout(() => toastEl.classList.add("hidden"), 2200);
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
      if (b.includes("choice")) return "ribbon-choice";
      if (b.includes("new")) return "ribbon-new";
      return "ribbon-best";
    }

    function renderStars(rating) {
      const r = Number(rating || 4.5);
      const full = Math.floor(r);
      const half = r - full >= 0.4 ? 1 : 0;
      return "★".repeat(full) + (half ? "★" : "") + "☆".repeat(Math.max(0, 5 - full - half));
    }

    function getDiscountPct(price, mrp) {
      if (!mrp || mrp <= price) return 0;
      return Math.round(((mrp - price) / mrp) * 100);
    }

    function renderProductMedia(p) {
      if (p.image_url && (/^https?:\/\//i.test(p.image_url) || p.image_url.startsWith("/static/"))) {
        return `<img src="${escapeHtml(p.image_url)}" alt="${escapeHtml(p.name)}" loading="lazy" />`;
      }
      return `<div class="p-emoji-art">${escapeHtml(p.emoji)}</div>`;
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
            Placed on: ${escapeHtml(o.created_at)} • Payment: <strong>${escapeHtml(o.payment_method)}</strong> • Total: <strong>₹${o.total_amount}</strong>
          </div>
          <div class="my-order-items">
            ${o.items.map(item => `<div>• ${escapeHtml(item.name)} × ${item.qty} — ₹${item.price * item.qty}</div>`).join("")}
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
        navUserGreet.textContent = `Hi, ${currentUser.name.split(" ")[0]}`;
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
        authModalTitle.textContent = "Create ToyBox Account";
      } else {
        loginTabBtn.classList.add("active");
        signupTabBtn.classList.remove("active");
        loginForm.classList.remove("hidden");
        signupForm.classList.add("hidden");
        authModalTitle.textContent = "Sign In to ToyBox";
      }
      authModal.classList.remove("hidden");
    }

    function showAuthError(msg) {
      authErrorEl.textContent = msg;
      authErrorEl.classList.remove("hidden");
    }

    function setCategory(cat) {
      selectedCategory = cat;
      document.querySelectorAll(".sub-link").forEach(el => {
        el.classList.toggle("active", el.dataset.cat === cat);
      });
      document.querySelectorAll(".cat-card").forEach(el => {
        el.classList.toggle("active", el.dataset.catCard === cat);
      });
      const sel = document.getElementById("searchCategory");
      if ([...sel.options].some(o => o.value === cat)) {
        sel.value = cat;
      } else {
        sel.value = "all";
      }
      loadProducts();
    }

    async function loadProducts() {
      const search = document.getElementById("searchInput").value.trim();
      const params = new URLSearchParams({
        age: selectedAge,
        category: selectedCategory,
        search: search,
        sort: selectedSort
      });
      const res = await fetch(`/api/products?${params.toString()}`);
      products = await res.json();
      renderProducts();
    }

    function renderProducts() {
      const catLabel = selectedCategory === "all"
        ? "All Toys"
        : (selectedCategory === "deals" ? "Today's Deals" : selectedCategory);
      resultsText.innerHTML = `Showing <strong>${products.length}</strong> results in <strong>${escapeHtml(catLabel)}</strong>`;

      if (!products.length) {
        grid.innerHTML = `<div style="grid-column:1/-1; background:#fff; padding:2rem; border-radius:8px; text-align:center; color:#565959;">
          No toys matched your filter. <button class="age-pill" style="margin-left:0.5rem;" onclick="resetFilters()">Show All Toys</button>
        </div>`;
        return;
      }

      grid.innerHTML = products.map(p => {
        const disc = getDiscountPct(p.price, p.mrp);
        const lowStock = p.stock > 0 && p.stock <= 5;
        return `
          <article class="p-card">
            ${p.badge ? `<span class="p-ribbon ${getRibbonClass(p.badge)}">${escapeHtml(p.badge)}</span>` : ""}
            <div class="p-media ${getCategoryTheme(p.category)}" onclick="openProductModal(${p.id})">
              ${renderProductMedia(p)}
              <span class="p-age-chip">Ages ${escapeHtml(p.age_group)}</span>
            </div>
            <div class="p-body">
              <span class="p-cat-label">${escapeHtml(p.category)}</span>
              <h3 class="p-title" onclick="openProductModal(${p.id})">${escapeHtml(p.name)}</h3>
              <div class="p-rating">
                <span class="stars">${renderStars(p.rating)}</span>
                <span class="rev-count">${Number(p.rating || 4.6).toFixed(1)} (${Number(p.reviews_count || 120).toLocaleString("en-IN")})</span>
              </div>
              <div class="p-price-row">
                ${disc > 0 ? `<span class="discount-pct">-${disc}%</span>` : ""}
                <span class="price-main"><sup>₹</sup>${Number(p.price).toLocaleString("en-IN")}</span>
                ${disc > 0 ? `<span class="mrp-text">M.R.P.: <s>₹${Number(p.mrp).toLocaleString("en-IN")}</s></span>` : ""}
              </div>
              <div class="assured-row">
                <span class="assured-badge">✓ ToyBox Assured</span> • FREE Delivery
              </div>
              <div class="${p.stock === 0 || lowStock ? "stock-low" : "stock-ok"}">
                ${p.stock === 0 ? "Currently unavailable" : (lowStock ? `Only ${p.stock} left in stock` : "In stock")}
              </div>
              <div class="p-actions">
                <button class="btn-add-amz" onclick="addToCart(${p.id}, false)" ${p.stock === 0 ? "disabled" : ""}>Add to Cart</button>
                <button class="btn-buy-amz" onclick="addToCart(${p.id}, true)" ${p.stock === 0 ? "disabled" : ""}>Buy Now</button>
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
      document.querySelectorAll(".age-pill").forEach(b => b.classList.toggle("active", b.dataset.age === "all"));
      setCategory("all");
    }

    function openProductModal(productId) {
      const p = products.find(item => item.id === productId);
      if (!p) return;
      const disc = getDiscountPct(p.price, p.mrp);
      detailModalTitle.textContent = p.category;
      detailModalBody.innerHTML = `
        <div class="detail-grid">
          <div class="detail-art ${getCategoryTheme(p.category)}">
            ${renderProductMedia(p)}
          </div>
          <div class="detail-info">
            <h2 style="font-size:1.25rem; line-height:1.3;">${escapeHtml(p.name)}</h2>
            <div class="p-rating">
              <span class="stars">${renderStars(p.rating)}</span>
              <span class="rev-count">${Number(p.rating || 4.6).toFixed(1)} • ${Number(p.reviews_count || 120).toLocaleString("en-IN")} ratings</span>
            </div>
            <div class="p-price-row">
              ${disc > 0 ? `<span class="discount-pct" style="font-size:1.1rem;">-${disc}%</span>` : ""}
              <span class="price-main" style="font-size:1.65rem;"><sup>₹</sup>${Number(p.price).toLocaleString("en-IN")}</span>
              ${disc > 0 ? `<span class="mrp-text">M.R.P.: <s>₹${Number(p.mrp).toLocaleString("en-IN")}</s></span>` : ""}
            </div>
            <p style="font-size:0.9rem; color:#334155; line-height:1.5;">${escapeHtml(p.description)}</p>
            <ul class="detail-bullets">
              <li><strong>Recommended Age:</strong> ${escapeHtml(p.age_group)} years</li>
              <li><strong>Safety:</strong> Non-toxic &amp; BIS-certified materials</li>
              <li><strong>Delivery:</strong> FREE Pan-India shipping with live tracking in My Orders</li>
              <li><strong>Availability:</strong> ${p.stock > 0 ? `${p.stock} units ready to ship` : "Out of stock"}</li>
            </ul>
            <div class="p-actions" style="padding-top:0.4rem;">
              <button class="btn-add-amz" onclick="addToCart(${p.id}, false); productModal.classList.add('hidden');" ${p.stock === 0 ? "disabled" : ""}>Add to Cart</button>
              <button class="btn-buy-amz" onclick="productModal.classList.add('hidden'); addToCart(${p.id}, true);" ${p.stock === 0 ? "disabled" : ""}>Buy Now</button>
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
      const product = products.find(p => p.id === productId);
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
        showToast(`Added "${product.name}" to Cart`);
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

      if (!cart.length) {
        cartItemsEl.innerHTML = "<p style='color:#565959;'>Your ToyBox cart is empty.</p>";
        return;
      }
      cartItemsEl.innerHTML = cart.map(item => `
        <div class="cart-item">
          <div>
            <strong style="font-size:0.92rem;">${escapeHtml(item.name)}</strong><br />
            <small style="color:#565959;">₹${Number(item.price).toLocaleString("en-IN")} × ${item.qty}</small>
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
    document.getElementById("heroDealsBtn").addEventListener("click", () => {
      setCategory("deals");
      document.querySelector(".toolbar").scrollIntoView({ behavior: "smooth" });
    });

    document.querySelectorAll(".sub-link").forEach(btn => {
      btn.addEventListener("click", () => setCategory(btn.dataset.cat));
    });
    document.querySelectorAll(".cat-card").forEach(card => {
      card.addEventListener("click", () => {
        setCategory(card.dataset.catCard);
        document.querySelector(".toolbar").scrollIntoView({ behavior: "smooth" });
      });
    });

    document.getElementById("searchForm").addEventListener("submit", (e) => {
      e.preventDefault();
      selectedCategory = document.getElementById("searchCategory").value;
      setCategory(selectedCategory);
    });
    document.getElementById("searchCategory").addEventListener("change", (e) => setCategory(e.target.value));
    document.getElementById("searchInput").addEventListener("input", loadProducts);
    document.getElementById("sortSelect").addEventListener("change", (e) => {
      selectedSort = e.target.value;
      loadProducts();
    });

    document.querySelectorAll(".age-pill").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".age-pill").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        selectedAge = btn.dataset.age;
        loadProducts();
      });
    });

    document.getElementById("openCartBtn").addEventListener("click", () => {
      orderMsgEl.classList.add("hidden");
      cartOverlay.classList.remove("hidden");
    });
    document.getElementById("closeCartBtn").addEventListener("click", () => cartOverlay.classList.add("hidden"));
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
      showToast("Account created!");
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
        <div>Order Confirmed! ID: ${escapeHtml(result.order_code)} | Total: ₹${Number(result.total_amount).toLocaleString("en-IN")}</div>
        <div class="sms-note">${smsText}</div>
        <button type="button" class="view-orders-btn" id="viewJustPlacedBtn">Track in My Orders</button>
      `;
      orderMsgEl.classList.remove("hidden");
      document.getElementById("viewJustPlacedBtn").addEventListener("click", () => {
        cartOverlay.classList.add("hidden");
        openMyOrders();
      });
    });

    checkAuth();
    loadProducts();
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
    body { font-family: system-ui, sans-serif; background: #131921; color: #f8fafc; display: grid; place-items: center; min-height: 100vh; margin: 0; }
    .box { background: #232f3e; padding: 2rem; border-radius: 12px; width: 90%; max-width: 360px; box-shadow: 0 12px 32px rgba(0,0,0,0.35); }
    h1 { font-size: 1.4rem; margin-bottom: 1rem; }
    input { width: 100%; padding: 0.75rem; border-radius: 8px; border: 1px solid #475569; background: #0f172a; color: #fff; margin-bottom: 1rem; box-sizing: border-box; }
    button { width: 100%; padding: 0.75rem; border: none; border-radius: 8px; background: #febd69; color: #111; font-weight: 800; cursor: pointer; }
    .err { color: #f87171; margin-bottom: 0.8rem; font-size: 0.9rem; }
    a { color: #cbd5e1; display: block; text-align: center; margin-top: 1rem; font-size: 0.85rem; text-decoration: none; }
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
    .btn { background: #131921; color: #fff; padding: 0.55rem 1rem; border-radius: 8px; text-decoration: none; font-weight: 600; border: none; cursor: pointer; }
    .btn-red { background: #dc2626; }
    .notice { background: #e0f2fe; color: #075985; padding: 0.75rem 1rem; border-radius: 10px; margin-bottom: 1rem; font-weight: 600; font-size: 0.92rem; }
    .panel { background: #fff; border-radius: 12px; padding: 1.15rem 1.25rem; margin-bottom: 1.25rem; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
    .grid-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 0.6rem; margin-top: 0.75rem; }
    .grid-form input, .grid-form select { padding: 0.52rem 0.68rem; border-radius: 6px; border: 1px solid #cbd5e1; font-size: 0.88rem; }
    .order-card { background: #fff; border-radius: 12px; padding: 1.25rem; margin-bottom: 1rem; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
    .row { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.6rem; }
    .items { background: #f8fafc; padding: 0.7rem; border-radius: 8px; margin: 0.6rem 0; font-size: 0.92rem; }
    .admin-update-form { display: flex; flex-direction: column; gap: 0.6rem; margin-top: 0.75rem; padding-top: 0.75rem; border-top: 1px solid #e2e8f0; }
    .admin-actions { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.6rem; }
    .save-btn { background: #16a34a; color: #fff; border: none; padding: 0.5rem 1rem; border-radius: 6px; cursor: pointer; font-weight: 600; }
    details summary { cursor: pointer; font-weight: 700; font-size: 1rem; }
  </style>
</head>
<body>
  <div class="top">
    <div>
      <h1 style="margin:0;">📦 ToyBox Admin — {{ orders|length }} Orders • {{ product_count }} Toys</h1>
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
        <input type="text" name="emoji" placeholder="Icon Emoji (e.g. 🏎️)" value="🎁" required />
        <input type="text" name="badge" placeholder="Badge (e.g. Best Seller, New Arrival)" />
        <input type="text" name="image_url" placeholder="Image URL or /static/images/photo.png" />
        <input type="text" name="description" placeholder="Short description" required style="grid-column: 1 / -1;" />
        <button type="submit" class="save-btn" style="width:fit-content;">Add Toy to Catalog</button>
      </form>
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
        product_count = db.fetchone("SELECT COUNT(*) AS cnt FROM products")["cnt"]

    for order in rows:
        order["items"] = json.loads(order["items_json"])

    return render_template_string(
        ADMIN_DASHBOARD_HTML,
        orders=rows,
        product_count=product_count,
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
