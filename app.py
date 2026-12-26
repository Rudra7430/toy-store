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
    ("1:64 Alloy Die-Cast Supercar", "Die-Cast", "4-7", 299, 499, 20, "🏎️", "Precision metal-body pull-back sports car with opening doors and rubber grip tires.", 4.7, 142, "Featured", "/static/images/supercar.png"),
    ("Solar Robotics 6-in-1 STEM Kit", "STEM", "8+", 899, 1399, 12, "🤖", "Build 6 solar-powered working robots including a space rover, boat, and windmill with no batteries required.", 4.6, 86, "Popular", "/static/images/solar-rover.png"),
    ("Wooden Montessori Rainbow Stacker", "Educational", "0-3", 549, 799, 15, "🌈", "Hand-finished natural beechwood nesting arches coated with child-safe, water-based matte pigments.", 4.8, 63, "Featured", "/static/images/rainbow-stacker.png"),
    ("RC Off-Road Stunt Monster Truck", "RC Toys", "8+", 1499, 2499, 8, "🚙", "2.4GHz rechargeable 4WD remote control truck with coil shock absorbers and front LED headlights.", 4.5, 110, "Popular", "/static/images/rc-truck.png"),
    ("Plush Astronaut Teddy (35cm)", "Plush", "0-3", 449, 699, 18, "🧸", "Ultra-soft washable cotton plush companion with stitched details, BIS safety certified.", 4.7, 94, "", ""),
    ("Magnetic Building Tiles (42 Pcs)", "Educational", "4-7", 1199, 1899, 10, "🧱", "3D translucent magnetic geometric tiles designed for open-ended architectural and STEM play.", 4.8, 158, "Featured", ""),
    ("Die-Cast 5-Car Racing Collector Pack", "Die-Cast", "4-7", 799, 1199, 16, "🏁", "Set of 5 authentic 1:64 scale alloy race cars featuring metallic finishes and smooth axles.", 4.9, 214, "Popular", ""),
    ("1:32 Alloy Muscle Car (Light & Sound)", "Die-Cast", "4-7", 649, 999, 14, "🚗", "Heavy die-cast metal coupe with realistic engine audio, working headlights, and pull-back drive.", 4.6, 72, "", ""),
    ("2.4GHz High-Speed Drift RC Sports Car", "RC Toys", "8+", 1899, 2999, 9, "⚡", "4WD drift racer reaching 25 km/h with swappable drift and grip tires plus dual rechargeable batteries.", 4.7, 89, "", ""),
    ("Mini Hand-Sensor Hover Drone", "RC Toys", "8+", 1299, 1999, 11, "🛸", "360-degree obstacle-avoidance induction drone enclosed in a soft protective cage for indoor flight.", 4.4, 51, "New", ""),
    ("Electronic Circuit Explorer Lab (100+ Projects)", "STEM", "8+", 1349, 1999, 13, "🔬", "Snap-together electronics kit for safely building alarms, FM radios, fans, and light sensors.", 4.8, 61, "", ""),
    ("Beginner Astronomical Space Telescope", "STEM", "8+", 1599, 2499, 7, "🔭", "Lightweight refractor telescope with 20x, 30x, and 40x eyepieces, compass, and tabletop tripod.", 4.5, 38, "", ""),
    ("Magnetic Folding Wooden Chess & Ludo Set", "Board Games", "8+", 599, 899, 22, "♟️", "2-in-1 travel-friendly magnetic strategy board with carved pieces and lined storage slots.", 4.6, 129, "", ""),
    ("3x3 High-Speed Stickerless Magic Cube", "Board Games", "4-7", 249, 399, 35, "🧊", "Anti-pop corner-cutting speed cube pre-lubricated for smooth, effortless turning.", 4.7, 312, "", ""),
    ("Reversible Mood Octopus Plushie (25cm)", "Plush", "0-3", 349, 599, 25, "🐙", "Double-sided flip plush toy crafted from hypoallergenic, velvety-soft fabric.", 4.6, 184, "", ""),
    ("Musical Baby Activity Walker & Piano", "Educational", "0-3", 1099, 1699, 10, "🎹", "Sit-to-stand learning walker with a detachable musical keyboard, turning gears, and lockable wheels.", 4.5, 47, "", ""),
    ("Deluxe 150-Piece Art & Sketch Briefcase", "Educational", "4-7", 699, 1199, 19, "🎨", "Organized art studio case with oil pastels, watercolors, markers, crayons, and colored pencils.", 4.6, 98, "", ""),
    ("Foldable Kids Pop-Up Rocket Play Tent", "Outdoor", "0-3", 999, 1599, 12, "🚀", "Spacious space-themed indoor and outdoor playhouse with breathable mesh panels and carry bag.", 4.7, 74, "New", ""),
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
  <title>ToyBox — Curated Toys &amp; Collectibles</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --ink: #0f172a;
      --ink-2: #334155;
      --muted: #64748b;
      --accent: #0f172a;
      --blue: #2563eb;
      --glass: rgba(255, 255, 255, 0.68);
      --glass-strong: rgba(255, 255, 255, 0.84);
      --glass-border: rgba(255, 255, 255, 0.88);
      --line: rgba(15, 23, 42, 0.08);
      --shadow-sm: 0 4px 20px rgba(15, 23, 42, 0.04);
      --shadow-md: 0 14px 36px rgba(15, 23, 42, 0.07);
      --shadow-lg: 0 24px 54px rgba(15, 23, 42, 0.12);
    }

    * { box-sizing: border-box; margin: 0; padding: 0; }
    html { scroll-behavior: smooth; }
    body {
      font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      color: var(--ink);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      background-color: #f3f6fb;
      background-image:
        radial-gradient(at 8% 6%, rgba(191, 219, 254, 0.65) 0px, transparent 48%),
        radial-gradient(at 92% 10%, rgba(224, 231, 255, 0.72) 0px, transparent 46%),
        radial-gradient(at 52% 46%, rgba(241, 245, 249, 0.9) 0px, transparent 58%),
        radial-gradient(at 86% 88%, rgba(207, 250, 254, 0.55) 0px, transparent 48%);
      background-attachment: fixed;
      -webkit-font-smoothing: antialiased;
    }

    /* Frosted Glass Utility */
    .glass {
      background: var(--glass);
      backdrop-filter: blur(22px) saturate(165%);
      -webkit-backdrop-filter: blur(22px) saturate(165%);
      border: 1px solid var(--glass-border);
      box-shadow: var(--shadow-sm);
    }

    /* Floating Header */
    .header-wrap {
      position: sticky;
      top: 0;
      z-index: 30;
      padding: 0.85rem 4% 0;
    }
    .navbar {
      max-width: 1320px;
      margin: 0 auto;
      padding: 0.65rem 1.15rem;
      border-radius: 18px;
      background: rgba(255, 255, 255, 0.74);
      backdrop-filter: blur(24px) saturate(180%);
      -webkit-backdrop-filter: blur(24px) saturate(180%);
      border: 1px solid rgba(255, 255, 255, 0.92);
      box-shadow: 0 8px 30px rgba(15, 23, 42, 0.05), inset 0 1px 0 rgba(255, 255, 255, 0.9);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      flex-wrap: wrap;
    }

    .brand {
      display: flex;
      align-items: center;
      gap: 0.6rem;
      cursor: pointer;
      text-decoration: none;
      color: var(--ink);
    }
    .brand-mark {
      width: 34px;
      height: 34px;
      border-radius: 10px;
      background: var(--ink);
      color: #fff;
      display: grid;
      place-items: center;
      box-shadow: 0 6px 14px rgba(15, 23, 42, 0.16);
    }
    .brand-name {
      font-size: 1.12rem;
      font-weight: 700;
      letter-spacing: -0.03em;
    }

    .search-wrap {
      flex: 1;
      min-width: 210px;
      max-width: 440px;
      position: relative;
      display: flex;
      align-items: center;
    }
    .search-icon {
      position: absolute;
      left: 0.9rem;
      color: var(--muted);
      pointer-events: none;
      display: grid;
      place-items: center;
    }
    .search-wrap input {
      width: 100%;
      height: 40px;
      padding: 0 1rem 0 2.55rem;
      border-radius: 12px;
      border: 1px solid rgba(15, 23, 42, 0.09);
      background: rgba(255, 255, 255, 0.65);
      font-size: 0.88rem;
      color: var(--ink);
      outline: none;
      transition: all 0.2s ease;
    }
    .search-wrap input::placeholder { color: #94a3b8; }
    .search-wrap input:focus {
      background: rgba(255, 255, 255, 0.96);
      border-color: rgba(37, 99, 235, 0.4);
      box-shadow: 0 0 0 4px rgba(37, 99, 235, 0.08);
    }

    .nav-actions { display: flex; align-items: center; gap: 0.45rem; flex-wrap: wrap; }
    .icon-pill {
      height: 38px;
      padding: 0 0.85rem;
      border-radius: 11px;
      border: 1px solid rgba(15, 23, 42, 0.08);
      background: rgba(255, 255, 255, 0.62);
      color: var(--ink-2);
      font-size: 0.84rem;
      font-weight: 500;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 0.42rem;
      transition: all 0.16s ease;
    }
    .icon-pill:hover {
      background: rgba(255, 255, 255, 0.95);
      color: var(--ink);
      border-color: rgba(15, 23, 42, 0.16);
    }
    .cart-pill {
      height: 38px;
      padding: 0 0.95rem;
      border-radius: 11px;
      border: 1px solid var(--ink);
      background: var(--ink);
      color: #fff;
      font-size: 0.84rem;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 0.48rem;
      transition: all 0.16s ease;
    }
    .cart-pill:hover { background: #1e293b; transform: translateY(-1px); }
    .pill-badge {
      background: rgba(255, 255, 255, 0.18);
      color: #fff;
      font-size: 0.74rem;
      font-weight: 600;
      min-width: 20px;
      height: 20px;
      border-radius: 999px;
      display: grid;
      place-items: center;
      padding: 0 5px;
    }
    .icon-pill .pill-badge {
      background: rgba(15, 23, 42, 0.07);
      color: var(--ink);
    }

    /* Main Layout */
    .container {
      max-width: 1320px;
      width: 92%;
      margin: 1.5rem auto 4rem;
      flex: 1;
    }

    /* Glass Hero Panel */
    .hero-card {
      border-radius: 26px;
      padding: 2.6rem 3rem;
      background: rgba(255, 255, 255, 0.62);
      backdrop-filter: blur(26px) saturate(170%);
      -webkit-backdrop-filter: blur(26px) saturate(170%);
      border: 1px solid rgba(255, 255, 255, 0.92);
      box-shadow: 0 18px 46px rgba(15, 23, 42, 0.06), inset 0 1px 0 rgba(255, 255, 255, 0.95);
      display: grid;
      grid-template-columns: 1.15fr 0.95fr;
      gap: 2.5rem;
      align-items: center;
      margin-bottom: 1.5rem;
    }
    .eyebrow {
      display: inline-flex;
      align-items: center;
      gap: 0.4rem;
      font-size: 0.76rem;
      font-weight: 600;
      color: var(--blue);
      background: rgba(37, 99, 235, 0.08);
      border: 1px solid rgba(37, 99, 235, 0.14);
      padding: 0.3rem 0.75rem;
      border-radius: 999px;
      margin-bottom: 1.1rem;
      letter-spacing: 0.01em;
    }
    .hero-copy h1 {
      font-size: clamp(2rem, 3.6vw, 3.1rem);
      font-weight: 700;
      letter-spacing: -0.04em;
      line-height: 1.1;
      color: var(--ink);
      margin-bottom: 1rem;
    }
    .hero-copy p {
      font-size: 1rem;
      line-height: 1.65;
      color: var(--ink-2);
      max-width: 500px;
      margin-bottom: 1.65rem;
    }
    .hero-actions { display: flex; flex-wrap: wrap; gap: 0.75rem; }
    .btn-primary {
      background: var(--ink);
      color: #fff;
      border: 1px solid var(--ink);
      padding: 0.78rem 1.45rem;
      border-radius: 12px;
      font-size: 0.9rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.16s ease;
    }
    .btn-primary:hover { background: #1e293b; transform: translateY(-1px); }
    .btn-glass {
      background: rgba(255, 255, 255, 0.75);
      color: var(--ink);
      border: 1px solid rgba(15, 23, 42, 0.12);
      padding: 0.78rem 1.45rem;
      border-radius: 12px;
      font-size: 0.9rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.16s ease;
    }
    .btn-glass:hover { background: #fff; border-color: rgba(15, 23, 42, 0.25); }

    /* Hero Feature Stage */
    .hero-feature {
      background: rgba(255, 255, 255, 0.78);
      border: 1px solid rgba(255, 255, 255, 0.95);
      border-radius: 20px;
      padding: 1.25rem;
      box-shadow: 0 12px 32px rgba(15, 23, 42, 0.06);
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.85rem;
    }
    .feature-tile {
      background: rgba(248, 250, 252, 0.9);
      border: 1px solid rgba(15, 23, 42, 0.05);
      border-radius: 14px;
      padding: 0.85rem;
      cursor: pointer;
      transition: all 0.18s ease;
      display: flex;
      flex-direction: column;
      gap: 0.55rem;
    }
    .feature-tile:hover {
      background: #fff;
      box-shadow: 0 8px 20px rgba(15, 23, 42, 0.07);
      transform: translateY(-2px);
    }
    .feature-tile.main-tile {
      grid-column: 1 / -1;
      flex-direction: row;
      align-items: center;
      gap: 1rem;
    }
    .feature-thumb {
      height: 105px;
      border-radius: 10px;
      background: #ffffff;
      display: grid;
      place-items: center;
      overflow: hidden;
      border: 1px solid rgba(15, 23, 42, 0.04);
    }
    .feature-tile.main-tile .feature-thumb { width: 132px; height: 112px; flex-shrink: 0; }
    .feature-thumb img { width: 100%; height: 100%; object-fit: cover; }
    .feature-emoji { font-size: 2.7rem; }
    .feature-cat { font-size: 0.7rem; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .feature-title { font-size: 0.86rem; font-weight: 600; color: var(--ink); line-height: 1.3; }
    .feature-price { font-size: 0.92rem; font-weight: 700; color: var(--ink); }

    /* Calm Standards Bar */
    .standards-bar {
      border-radius: 18px;
      padding: 1rem 1.4rem;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 1rem;
      margin-bottom: 2.2rem;
    }
    .standard-item { display: flex; align-items: center; gap: 0.75rem; }
    .standard-ico {
      width: 36px;
      height: 36px;
      border-radius: 10px;
      background: rgba(255, 255, 255, 0.9);
      border: 1px solid rgba(15, 23, 42, 0.07);
      color: var(--ink);
      display: grid;
      place-items: center;
      flex-shrink: 0;
    }
    .standard-item strong { display: block; font-size: 0.84rem; font-weight: 600; color: var(--ink); }
    .standard-item span { font-size: 0.76rem; color: var(--muted); }

    /* Filter & Controls Bar */
    .catalog-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      flex-wrap: wrap;
      gap: 1rem;
      margin-bottom: 1rem;
    }
    .catalog-header h2 {
      font-size: 1.5rem;
      font-weight: 700;
      letter-spacing: -0.03em;
    }
    .catalog-sub { font-size: 0.86rem; color: var(--muted); margin-top: 0.2rem; }

    .controls-bar {
      border-radius: 16px;
      padding: 0.75rem 1rem;
      margin-bottom: 1.5rem;
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 0.85rem;
    }
    .cat-pills { display: flex; gap: 0.38rem; flex-wrap: wrap; }
    .cat-pill {
      padding: 0.44rem 0.88rem;
      border-radius: 10px;
      border: 1px solid transparent;
      background: transparent;
      color: var(--ink-2);
      font-size: 0.83rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .cat-pill:hover { background: rgba(255, 255, 255, 0.75); color: var(--ink); }
    .cat-pill.active {
      background: var(--ink);
      color: #fff;
      font-weight: 600;
    }

    .right-filters { display: flex; align-items: center; gap: 0.55rem; flex-wrap: wrap; }
    .glass-select {
      height: 36px;
      padding: 0 0.75rem;
      border-radius: 10px;
      border: 1px solid rgba(15, 23, 42, 0.1);
      background: rgba(255, 255, 255, 0.82);
      color: var(--ink);
      font-size: 0.82rem;
      font-weight: 500;
      cursor: pointer;
      outline: none;
    }

    /* Product Grid */
    .product-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
      gap: 1.3rem;
    }
    .p-card {
      border-radius: 20px;
      background: rgba(255, 255, 255, 0.72);
      backdrop-filter: blur(20px) saturate(160%);
      -webkit-backdrop-filter: blur(20px) saturate(160%);
      border: 1px solid rgba(255, 255, 255, 0.92);
      box-shadow: var(--shadow-sm);
      padding: 0.85rem;
      display: flex;
      flex-direction: column;
      gap: 0.85rem;
      transition: transform 0.22s ease, box-shadow 0.22s ease, background 0.22s ease;
      position: relative;
    }
    .p-card:hover {
      background: rgba(255, 255, 255, 0.9);
      transform: translateY(-4px);
      box-shadow: var(--shadow-md);
    }

    .p-media {
      height: 220px;
      border-radius: 14px;
      background: #ffffff;
      border: 1px solid rgba(15, 23, 42, 0.05);
      position: relative;
      overflow: hidden;
      cursor: pointer;
      display: grid;
      place-items: center;
    }
    .p-media img {
      width: 100%;
      height: 100%;
      object-fit: cover;
      transition: transform 0.35s ease;
    }
    .p-card:hover .p-media img { transform: scale(1.04); }

    .p-fallback {
      width: 100%;
      height: 100%;
      background: linear-gradient(180deg, #f8fafc 0%, #f1f5f9 100%);
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 0.35rem;
    }
    .p-emoji-art { font-size: 4rem; line-height: 1; transition: transform 0.25s ease; }
    .p-card:hover .p-emoji-art { transform: translateY(-3px) scale(1.05); }

    .p-media-top {
      position: absolute;
      top: 10px;
      left: 10px;
      right: 10px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      pointer-events: none;
    }
    .p-tag {
      font-size: 0.7rem;
      font-weight: 600;
      padding: 0.24rem 0.6rem;
      border-radius: 8px;
      background: rgba(255, 255, 255, 0.86);
      backdrop-filter: blur(10px);
      color: var(--ink);
      border: 1px solid rgba(15, 23, 42, 0.07);
    }
    .wish-btn {
      pointer-events: auto;
      width: 32px;
      height: 32px;
      border-radius: 999px;
      border: 1px solid rgba(15, 23, 42, 0.08);
      background: rgba(255, 255, 255, 0.86);
      backdrop-filter: blur(10px);
      color: var(--muted);
      cursor: pointer;
      display: grid;
      place-items: center;
      transition: all 0.16s ease;
    }
    .wish-btn:hover { background: #fff; color: #e11d48; transform: scale(1.06); }
    .wish-btn.active { color: #e11d48; background: #fff; }

    .p-body {
      padding: 0 0.25rem 0.25rem;
      display: flex;
      flex-direction: column;
      gap: 0.45rem;
      flex: 1;
    }
    .p-meta {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 0.74rem;
      color: var(--muted);
      font-weight: 500;
    }
    .p-rating { display: inline-flex; align-items: center; gap: 0.22rem; color: var(--ink-2); font-weight: 600; }
    .p-title {
      font-size: 0.96rem;
      font-weight: 600;
      color: var(--ink);
      line-height: 1.38;
      letter-spacing: -0.01em;
      cursor: pointer;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }
    .p-title:hover { color: var(--blue); }
    .p-desc {
      font-size: 0.82rem;
      color: var(--muted);
      line-height: 1.5;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }

    .p-footer {
      margin-top: auto;
      padding-top: 0.75rem;
      border-top: 1px solid var(--line);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 0.6rem;
    }
    .price-block { display: flex; align-items: baseline; gap: 0.4rem; flex-wrap: wrap; }
    .price-now { font-size: 1.15rem; font-weight: 700; color: var(--ink); letter-spacing: -0.02em; }
    .price-mrp { font-size: 0.8rem; color: #94a3b8; text-decoration: line-through; }

    .btn-card-add {
      padding: 0.52rem 0.95rem;
      border-radius: 10px;
      border: 1px solid var(--ink);
      background: var(--ink);
      color: #fff;
      font-size: 0.81rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.16s ease;
      white-space: nowrap;
    }
    .btn-card-add:hover { background: #1e293b; }
    .btn-card-add:disabled {
      background: #e2e8f0;
      border-color: #e2e8f0;
      color: #94a3b8;
      cursor: not-allowed;
    }

    /* Clean Glass Footer */
    .footer-wrap { padding: 0 4% 2rem; }
    .footer {
      max-width: 1320px;
      margin: 0 auto;
      border-radius: 22px;
      padding: 2.2rem 2.4rem 1.5rem;
    }
    .footer-grid {
      display: grid;
      grid-template-columns: 1.4fr 1fr 1fr;
      gap: 2rem;
      margin-bottom: 1.8rem;
    }
    .footer h4 { font-size: 0.88rem; font-weight: 700; color: var(--ink); margin-bottom: 0.75rem; }
    .footer p, .footer li { font-size: 0.83rem; color: var(--muted); list-style: none; line-height: 1.6; margin-bottom: 0.32rem; }
    .footer-bottom {
      padding-top: 1.1rem;
      border-top: 1px solid var(--line);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.5rem;
      font-size: 0.78rem;
      color: var(--muted);
    }

    /* Glass Drawers & Modals */
    .overlay {
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.32);
      backdrop-filter: blur(8px);
      -webkit-backdrop-filter: blur(8px);
      display: flex;
      justify-content: flex-end;
      z-index: 40;
    }
    .modal-overlay {
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.36);
      backdrop-filter: blur(10px);
      -webkit-backdrop-filter: blur(10px);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 1rem;
      z-index: 50;
    }
    .hidden { display: none !important; }

    .drawer {
      width: 100%;
      max-width: 430px;
      height: 100%;
      background: rgba(255, 255, 255, 0.88);
      backdrop-filter: blur(28px) saturate(180%);
      -webkit-backdrop-filter: blur(28px) saturate(180%);
      border-left: 1px solid rgba(255, 255, 255, 0.95);
      padding: 1.5rem;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 1rem;
      box-shadow: -16px 0 48px rgba(15, 23, 42, 0.12);
    }
    .modal-box {
      width: 100%;
      max-width: 440px;
      background: rgba(255, 255, 255, 0.9);
      backdrop-filter: blur(28px) saturate(180%);
      -webkit-backdrop-filter: blur(28px) saturate(180%);
      border: 1px solid rgba(255, 255, 255, 0.95);
      border-radius: 22px;
      padding: 1.6rem;
      box-shadow: var(--shadow-lg);
      max-height: 90vh;
      overflow-y: auto;
    }
    .modal-box.wide { max-width: 680px; }
    .drawer-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding-bottom: 0.85rem;
      border-bottom: 1px solid var(--line);
    }
    .drawer-header h2 { font-size: 1.12rem; font-weight: 700; letter-spacing: -0.02em; }
    .close-btn {
      width: 32px;
      height: 32px;
      border-radius: 999px;
      border: 1px solid var(--line);
      background: rgba(255, 255, 255, 0.8);
      color: var(--ink-2);
      cursor: pointer;
      display: grid;
      place-items: center;
      font-size: 1.2rem;
    }
    .close-btn:hover { background: #fff; color: var(--ink); }

    .cart-item {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 0.75rem 0;
      border-bottom: 1px solid var(--line);
      gap: 0.75rem;
    }
    .qty-controls { display: flex; align-items: center; gap: 0.45rem; }
    .qty-controls button {
      width: 28px;
      height: 28px;
      border-radius: 8px;
      border: 1px solid rgba(15, 23, 42, 0.12);
      background: #fff;
      cursor: pointer;
      font-weight: 600;
      color: var(--ink);
    }
    .cart-summary {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 0.85rem 1rem;
      border-radius: 12px;
      background: rgba(248, 250, 252, 0.9);
      border: 1px solid var(--line);
      font-size: 0.95rem;
    }
    .cart-summary strong { font-size: 1.15rem; }

    .checkout-form, .auth-form { display: flex; flex-direction: column; gap: 0.72rem; }
    .checkout-form input, .checkout-form textarea, .checkout-form select,
    .auth-form input {
      padding: 0.72rem 0.9rem;
      border: 1px solid rgba(15, 23, 42, 0.12);
      border-radius: 11px;
      background: rgba(255, 255, 255, 0.85);
      font-size: 0.9rem;
      color: var(--ink);
      outline: none;
    }
    .checkout-form input:focus, .checkout-form textarea:focus, .auth-form input:focus {
      background: #fff;
      border-color: var(--blue);
      box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.08);
    }
    .btn-full {
      width: 100%;
      padding: 0.82rem 1rem;
      border-radius: 11px;
      border: 1px solid var(--ink);
      background: var(--ink);
      color: #fff;
      font-size: 0.9rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.16s ease;
    }
    .btn-full:hover { background: #1e293b; }

    .login-gate {
      background: rgba(248, 250, 252, 0.92);
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 1.1rem;
      text-align: center;
      display: flex;
      flex-direction: column;
      gap: 0.8rem;
    }
    .login-gate p { font-size: 0.86rem; color: var(--ink-2); line-height: 1.5; }
    .order-message {
      padding: 1rem;
      border-radius: 12px;
      background: #f0fdf4;
      border: 1px solid #bbf7d0;
      color: #166534;
      font-size: 0.9rem;
      font-weight: 600;
      display: flex;
      flex-direction: column;
      gap: 0.55rem;
    }
    .sms-note { font-size: 0.82rem; font-weight: 400; color: #15803d; }

    .tabs {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 0.35rem;
      background: rgba(15, 23, 42, 0.05);
      padding: 0.25rem;
      border-radius: 12px;
      margin: 1rem 0;
    }
    .tab-btn {
      padding: 0.55rem;
      border: none;
      border-radius: 9px;
      background: transparent;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
      color: var(--muted);
    }
    .tab-btn.active { background: #fff; color: var(--ink); box-shadow: 0 2px 6px rgba(15, 23, 42, 0.06); }
    .auth-error {
      background: #fef2f2;
      border: 1px solid #fecaca;
      color: #b91c1c;
      padding: 0.65rem 0.85rem;
      border-radius: 10px;
      font-size: 0.84rem;
      margin-bottom: 0.75rem;
      font-weight: 500;
    }

    /* Quick View Modal */
    .detail-grid { display: grid; grid-template-columns: 1fr 1.15fr; gap: 1.5rem; margin-top: 1.1rem; }
    .detail-art {
      border-radius: 16px;
      min-height: 260px;
      background: #fff;
      border: 1px solid var(--line);
      display: grid;
      place-items: center;
      overflow: hidden;
    }
    .detail-art img { width: 100%; height: 100%; object-fit: cover; }
    .detail-info { display: flex; flex-direction: column; gap: 0.65rem; }
    .detail-specs {
      border-top: 1px solid var(--line);
      border-bottom: 1px solid var(--line);
      padding: 0.75rem 0;
      display: grid;
      gap: 0.4rem;
      font-size: 0.84rem;
      color: var(--ink-2);
    }
    .detail-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 0.6rem; margin-top: 0.35rem; }

    /* Orders + Visual 4-Step Tracker */
    .my-order-card {
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 1.1rem;
      margin-bottom: 1rem;
      background: rgba(255, 255, 255, 0.75);
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
    }
    .my-order-top { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.5rem; }
    .status-pill { padding: 0.24rem 0.7rem; border-radius: 999px; font-size: 0.75rem; font-weight: 600; }
    .status-Confirmed { background: #eff6ff; color: #1d4ed8; }
    .status-Packed { background: #f5f3ff; color: #6d28d9; }
    .status-Shipped { background: #fffbeb; color: #b45309; }
    .status-Delivered { background: #f0fdf4; color: #15803d; }
    .status-Cancelled { background: #fef2f2; color: #b91c1c; }

    .tracker {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 0.35rem;
      background: #fff;
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 0.8rem 0.5rem;
    }
    .track-step {
      display: flex;
      flex-direction: column;
      align-items: center;
      text-align: center;
      font-size: 0.73rem;
      color: #94a3b8;
      font-weight: 500;
      gap: 0.35rem;
    }
    .track-dot {
      width: 24px;
      height: 24px;
      border-radius: 999px;
      background: #e2e8f0;
      color: #64748b;
      display: grid;
      place-items: center;
      font-size: 0.74rem;
      font-weight: 700;
    }
    .track-step.done { color: var(--ink); font-weight: 600; }
    .track-step.done .track-dot { background: var(--ink); color: #fff; }
    .track-step.current .track-dot { box-shadow: 0 0 0 4px rgba(15, 23, 42, 0.14); }
    .cancelled-banner { background: #fef2f2; color: #b91c1c; padding: 0.6rem 0.85rem; border-radius: 10px; font-size: 0.84rem; font-weight: 600; }
    .courier-box {
      background: #f8fafc;
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 0.7rem 0.85rem;
      font-size: 0.84rem;
      color: var(--ink-2);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 0.5rem;
    }
    .track-ext-btn {
      background: var(--ink);
      color: #fff;
      text-decoration: none;
      padding: 0.42rem 0.8rem;
      border-radius: 8px;
      font-weight: 600;
      font-size: 0.78rem;
    }
    .my-order-items {
      background: #fff;
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 0.7rem 0.9rem;
      font-size: 0.86rem;
      display: grid;
      gap: 0.25rem;
    }
    .my-order-meta { font-size: 0.82rem; color: var(--muted); line-height: 1.55; }

    .toast {
      position: fixed;
      bottom: 24px;
      left: 50%;
      transform: translateX(-50%);
      background: rgba(15, 23, 42, 0.9);
      backdrop-filter: blur(12px);
      color: #fff;
      padding: 0.7rem 1.25rem;
      border-radius: 12px;
      font-size: 0.84rem;
      font-weight: 500;
      z-index: 60;
      box-shadow: 0 14px 30px rgba(15, 23, 42, 0.22);
    }

    @media (max-width: 920px) {
      .hero-card { grid-template-columns: 1fr; padding: 1.8rem; }
      .detail-grid { grid-template-columns: 1fr; }
      .footer-grid { grid-template-columns: 1fr; }
    }
    @media (max-width: 640px) {
      .search-wrap { order: 3; max-width: 100%; flex-basis: 100%; }
      .feature-tile.main-tile { flex-direction: column; align-items: stretch; }
      .feature-tile.main-tile .feature-thumb { width: 100%; }
    }
  </style>
</head>
<body>
  <div class="header-wrap">
    <header class="navbar">
      <div class="brand" id="brandHomeBtn">
        <div class="brand-mark">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/></svg>
        </div>
        <span class="brand-name">ToyBox</span>
      </div>

      <form class="search-wrap" id="searchForm">
        <span class="search-icon">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        </span>
        <input type="text" id="searchInput" placeholder="Search die-cast cars, STEM kits, wooden toys..." />
      </form>

      <div class="nav-actions">
        <button class="icon-pill" id="openWishBtn" title="Saved Items">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>
          <span class="pill-badge" id="wishCount">0</span>
        </button>

        <button class="icon-pill" id="openAuthBtn">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>
          <span>Sign In</span>
        </button>

        <button class="icon-pill hidden" id="openOrdersBtn">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/></svg>
          <span id="navUserGreet">My Orders</span>
        </button>

        <button class="icon-pill hidden" id="logoutBtn">Sign Out</button>

        <button class="cart-pill" id="openCartBtn">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="9" cy="21" r="1"/><circle cx="20" cy="21" r="1"/><path d="M1 1h4l2.68 13.39a2 2 0 0 0 2 1.61h9.72a2 2 0 0 0 2-1.61L23 6H6"/></svg>
          <span>Cart</span>
          <span class="pill-badge" id="cartCount">0</span>
        </button>
      </div>
    </header>
  </div>

  <main class="container">
    <!-- Clear Glass Hero -->
    <section class="hero-card">
      <div class="hero-copy">
        <span class="eyebrow">BIS-Certified Collection • Free Pan-India Shipping</span>
        <h1>Thoughtfully crafted toys for curious minds.</h1>
        <p>
          Explore scale die-cast models, solar STEM robotics, and natural wooden classics—carefully selected for durability, safety, and everyday play.
        </p>
        <div class="hero-actions">
          <button class="btn-primary" id="heroShopBtn">Explore Collection</button>
          <button class="btn-glass" id="heroStemBtn">Browse STEM Kits</button>
        </div>
      </div>

      <div class="hero-feature" id="heroShowcase"></div>
    </section>

    <!-- Store Standards -->
    <section class="standards-bar glass">
      <div class="standard-item">
        <div class="standard-ico">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><polyline points="9 12 11 14 15 10"/></svg>
        </div>
        <div><strong>BIS Certified Safety</strong><span>Non-toxic, child-tested materials</span></div>
      </div>
      <div class="standard-item">
        <div class="standard-ico">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="1" y="3" width="15" height="13"/><polygon points="16 8 20 8 23 11 23 16 16 16 16 8"/><circle cx="5.5" cy="18.5" r="2.5"/><circle cx="18.5" cy="18.5" r="2.5"/></svg>
        </div>
        <div><strong>Free Shipping Across India</strong><span>Tracked dispatch on every order</span></div>
      </div>
      <div class="standard-item">
        <div class="standard-ico">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="20" height="14" rx="2"/><line x1="2" y1="10" x2="22" y2="10"/></svg>
        </div>
        <div><strong>COD &amp; UPI Supported</strong><span>Flexible checkout options</span></div>
      </div>
      <div class="standard-item">
        <div class="standard-ico">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
        </div>
        <div><strong>Live Order Tracking</strong><span>Real-time updates in My Orders</span></div>
      </div>
    </section>

    <!-- Catalog Section -->
    <section id="catalogSection">
      <div class="catalog-header">
        <div>
          <h2>Shop Collection</h2>
          <p class="catalog-sub" id="resultsText">Loading catalog...</p>
        </div>
      </div>

      <div class="controls-bar glass">
        <div class="cat-pills">
          <button class="cat-pill active" data-cat="all">All</button>
          <button class="cat-pill" data-cat="Die-Cast">Die-Cast</button>
          <button class="cat-pill" data-cat="RC Toys">RC Toys</button>
          <button class="cat-pill" data-cat="STEM">STEM</button>
          <button class="cat-pill" data-cat="Educational">Educational</button>
          <button class="cat-pill" data-cat="Plush">Plush</button>
          <button class="cat-pill" data-cat="Board Games">Board Games</button>
          <button class="cat-pill" data-cat="Outdoor">Outdoor</button>
        </div>

        <div class="right-filters">
          <select class="glass-select" id="ageSelect" aria-label="Filter by age">
            <option value="all">All Ages</option>
            <option value="0-3">Ages 0–3</option>
            <option value="4-7">Ages 4–7</option>
            <option value="8+">Ages 8+</option>
          </select>

          <select class="glass-select" id="sortSelect" aria-label="Sort products">
            <option value="featured">Sort: Featured</option>
            <option value="price_asc">Price: Low to High</option>
            <option value="price_desc">Price: High to Low</option>
            <option value="rating">Highest Rated</option>
          </select>
        </div>
      </div>

      <div id="productGrid" class="product-grid"></div>
    </section>
  </main>

  <div class="footer-wrap">
    <footer class="footer glass">
      <div class="footer-grid">
        <div>
          <h4>ToyBox</h4>
          <p>Curated, BIS-certified collectibles, STEM kits, and educational toys shipped directly to families across India.</p>
        </div>
        <div>
          <h4>Categories</h4>
          <ul>
            <li>Die-Cast Models</li>
            <li>RC Vehicles &amp; Drones</li>
            <li>Solar &amp; Circuit STEM Kits</li>
            <li>Wooden Montessori &amp; Plush</li>
          </ul>
        </div>
        <div>
          <h4>Customer Care</h4>
          <ul>
            <li>Track orders via My Orders</li>
            <li>Cash on Delivery &amp; UPI available</li>
            <li>Free Pan-India delivery</li>
            <li>Quality inspected before dispatch</li>
          </ul>
        </div>
      </div>
      <div class="footer-bottom">
        <span>© 2026 ToyBox Store. All rights reserved.</span>
        <span>Delivered across India</span>
      </div>
    </footer>
  </div>

  <!-- Cart Drawer -->
  <div id="cartOverlay" class="overlay hidden">
    <div class="drawer">
      <div class="drawer-header">
        <h2>Your Cart</h2>
        <button id="closeCartBtn" class="close-btn">&times;</button>
      </div>
      <div id="cartItems"></div>
      <div class="cart-summary">
        <span>Subtotal (Free Shipping)</span>
        <strong>₹<span id="cartTotal">0</span></strong>
      </div>

      <div id="checkoutLoginGate" class="login-gate">
        <p>Sign in or create a free account to complete your order and track shipping updates inside My Orders.</p>
        <button type="button" class="btn-full" id="cartLoginBtn">Sign In to Checkout</button>
      </div>

      <form id="checkoutForm" class="checkout-form hidden">
        <h3 style="font-size:0.95rem; font-weight:600; margin-top:0.2rem;">Shipping Details</h3>
        <input type="text" id="customerName" placeholder="Full Name" required />
        <input type="tel" id="phone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required />
        <textarea id="address" rows="2" placeholder="Street Address, Landmark & City" required></textarea>
        <input type="text" id="pincode" placeholder="6-digit PIN Code" pattern="[0-9]{6}" required />
        <select id="paymentMethod" required>
          <option value="COD">Cash on Delivery (COD)</option>
          <option value="UPI">UPI / Online Payment</option>
        </select>
        <button type="submit" class="btn-full">Place Order</button>
      </form>

      <div id="orderMessage" class="order-message hidden"></div>
    </div>
  </div>

  <!-- Wishlist Modal -->
  <div id="wishModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2>Saved Items</h2>
        <button id="closeWishBtn" class="close-btn">&times;</button>
      </div>
      <div id="wishListBody" style="margin-top:0.6rem;"></div>
    </div>
  </div>

  <!-- Quick-View Product Modal -->
  <div id="productModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2 id="detailModalTitle">Product Details</h2>
        <button id="closeProductBtn" class="close-btn">&times;</button>
      </div>
      <div id="detailModalBody"></div>
    </div>
  </div>

  <!-- Login / Sign Up Modal -->
  <div id="authModal" class="modal-overlay hidden">
    <div class="modal-box">
      <div class="drawer-header">
        <h2 id="authModalTitle">Sign In</h2>
        <button id="closeAuthBtn" class="close-btn">&times;</button>
      </div>
      <div class="tabs">
        <button type="button" class="tab-btn active" id="loginTabBtn">Sign In</button>
        <button type="button" class="tab-btn" id="signupTabBtn">Create Account</button>
      </div>
      <div id="authError" class="auth-error hidden"></div>

      <form id="loginForm" class="auth-form">
        <input type="email" id="loginEmail" placeholder="Email Address" required />
        <input type="password" id="loginPassword" placeholder="Password" required />
        <button type="submit" class="btn-full">Sign In</button>
      </form>

      <form id="signupForm" class="auth-form hidden">
        <input type="text" id="signupName" placeholder="Full Name" required />
        <input type="email" id="signupEmail" placeholder="Email Address" required />
        <input type="tel" id="signupPhone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required />
        <input type="password" id="signupPassword" placeholder="Password (min 6 characters)" minlength="6" required />
        <button type="submit" class="btn-full">Create Account</button>
      </form>
    </div>
  </div>

  <!-- My Orders Modal -->
  <div id="ordersModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2>My Orders</h2>
        <button id="closeOrdersBtn" class="close-btn">&times;</button>
      </div>
      <div id="myOrdersList" style="margin-top:0.85rem;"><p>Loading your orders...</p></div>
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

    const HEART_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.8"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>';
    const HEART_OUTLINE_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg>';
    const STAR_SVG = '<svg width="12" height="12" viewBox="0 0 24 24" fill="#0f172a" stroke="#0f172a" stroke-width="1.5"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>';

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

    function hasValidImg(url) {
      return Boolean(url && (/^https?:\/\//i.test(url) || url.startsWith("/static/")));
    }

    function renderProductMedia(p, compact = false) {
      const fallback = compact
        ? `<div class="feature-emoji">${escapeHtml(p.emoji)}</div>`
        : `<div class="p-fallback"><div class="p-emoji-art">${escapeHtml(p.emoji)}</div></div>`;
      if (hasValidImg(p.image_url)) {
        const hiddenFallback = compact
          ? `<div class="feature-emoji" style="display:none;">${escapeHtml(p.emoji)}</div>`
          : `<div class="p-fallback" style="display:none;"><div class="p-emoji-art">${escapeHtml(p.emoji)}</div></div>`;
        return `<img src="${escapeHtml(p.image_url)}" alt="${escapeHtml(p.name)}" loading="lazy" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';" />${hiddenFallback}`;
      }
      return fallback;
    }

    function renderHeroShowcase() {
      const picks = allProducts.slice(0, 3);
      if (!picks.length) return;
      heroShowcase.innerHTML = picks.map((p, idx) => `
        <div class="feature-tile ${idx === 0 ? "main-tile" : ""}" onclick="openProductModal(${p.id})">
          <div class="feature-thumb">${renderProductMedia(p, true)}</div>
          <div style="display:flex; flex-direction:column; gap:0.22rem;">
            <span class="feature-cat">${escapeHtml(p.category)} • Ages ${escapeHtml(p.age_group)}</span>
            <div class="feature-title">${escapeHtml(p.name)}</div>
            <div class="feature-price">₹${Number(p.price).toLocaleString("en-IN")}</div>
          </div>
        </div>
      `).join("");
    }

    function renderProgressBar(status) {
      if (status === "Cancelled") {
        return `<div class="cancelled-banner">This order was cancelled.</div>`;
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
            ${o.tracking_number ? `<strong>AWB:</strong> ${escapeHtml(o.tracking_number)}` : ""}
          </div>
          ${safeUrl ? `<a href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer" class="track-ext-btn">Track Shipment ↗</a>` : ""}
        </div>
      `;
    }

    function renderOrderCard(o) {
      return `
        <div class="my-order-card">
          <div class="my-order-top">
            <strong style="font-size:0.94rem;">${escapeHtml(o.order_code)}</strong>
            <span class="status-pill status-${escapeHtml(o.status)}">${escapeHtml(o.status)}</span>
          </div>
          ${renderProgressBar(o.status)}
          ${renderCourierBlock(o)}
          <div class="my-order-meta">
            Placed on ${escapeHtml(o.created_at)} • Payment: <strong>${escapeHtml(o.payment_method)}</strong> • Total: <strong>₹${Number(o.total_amount).toLocaleString("en-IN")}</strong>
          </div>
          <div class="my-order-items">
            ${o.items.map(item => `<div>${escapeHtml(item.name)} × ${item.qty} — ₹${Number(item.price * item.qty).toLocaleString("en-IN")}</div>`).join("")}
          </div>
          <div class="my-order-meta">
            <strong>Ship to:</strong> ${escapeHtml(o.customer_name)} (${escapeHtml(o.phone)})<br />
            ${escapeHtml(o.address)} — PIN ${escapeHtml(o.pincode)}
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
        authModalTitle.textContent = "Sign In";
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
        showToast("Removed from saved items");
      } else {
        wishlist.push(productId);
        showToast("Saved for later");
      }
      localStorage.setItem("toybox_wishlist", JSON.stringify(wishlist));
      wishCountEl.textContent = wishlist.length;
      renderProducts();
    }

    function openWishlist() {
      const saved = allProducts.filter(p => wishlist.includes(p.id));
      if (!saved.length) {
        wishListBody.innerHTML = "<p style='color:#64748b; padding:1rem 0; font-size:0.9rem;'>No saved items yet. Click the heart icon on any toy to save it here.</p>";
      } else {
        wishListBody.innerHTML = saved.map(p => `
          <div class="cart-item">
            <div>
              <strong style="font-size:0.92rem;">${escapeHtml(p.name)}</strong><br />
              <small style="color:#64748b;">₹${Number(p.price).toLocaleString("en-IN")} • Ages ${escapeHtml(p.age_group)}</small>
            </div>
            <div style="display:flex; gap:0.45rem;">
              <button class="btn-card-add" onclick="addToCart(${p.id}, false); wishModal.classList.add('hidden');">Add to Cart</button>
              <button class="icon-pill" style="height:34px; padding:0 0.65rem;" onclick="toggleWishlist(event, ${p.id}); openWishlist();">Remove</button>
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
      const label = selectedCategory === "all" ? "All Categories" : selectedCategory;
      resultsText.textContent = `Showing ${products.length} item${products.length === 1 ? "" : "s"} in ${label}`;
      wishCountEl.textContent = wishlist.length;

      if (!products.length) {
        grid.innerHTML = `<div class="glass" style="grid-column:1/-1; padding:2.5rem; border-radius:18px; text-align:center; color:#64748b;">
          No products match your current filter.
          <button class="btn-glass" style="margin-left:0.75rem; padding:0.45rem 0.9rem;" onclick="resetFilters()">Reset Filters</button>
        </div>`;
        return;
      }

      grid.innerHTML = products.map(p => {
        const wished = wishlist.includes(p.id);
        return `
          <article class="p-card">
            <div class="p-media" onclick="openProductModal(${p.id})">
              ${renderProductMedia(p, false)}
              <div class="p-media-top">
                <span class="p-tag">Ages ${escapeHtml(p.age_group)}</span>
                <button class="wish-btn ${wished ? "active" : ""}" onclick="toggleWishlist(event, ${p.id})" aria-label="Save item">
                  ${wished ? HEART_SVG : HEART_OUTLINE_SVG}
                </button>
              </div>
            </div>

            <div class="p-body">
              <div class="p-meta">
                <span>${escapeHtml(p.category)}</span>
                <span class="p-rating">${STAR_SVG} ${Number(p.rating || 4.6).toFixed(1)}</span>
              </div>
              <h3 class="p-title" onclick="openProductModal(${p.id})">${escapeHtml(p.name)}</h3>
              <p class="p-desc">${escapeHtml(p.description)}</p>

              <div class="p-footer">
                <div class="price-block">
                  <span class="price-now">₹${Number(p.price).toLocaleString("en-IN")}</span>
                  ${p.mrp > p.price ? `<span class="price-mrp">₹${Number(p.mrp).toLocaleString("en-IN")}</span>` : ""}
                </div>
                <button class="btn-card-add" onclick="addToCart(${p.id}, false)" ${p.stock === 0 ? "disabled" : ""}>
                  ${p.stock === 0 ? "Sold Out" : "Add to Cart"}
                </button>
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
      document.getElementById("ageSelect").value = "all";
      document.getElementById("sortSelect").value = "featured";
      setCategory("all");
    }

    function openProductModal(productId) {
      const p = products.find(i => i.id === productId) || allProducts.find(i => i.id === productId);
      if (!p) return;
      detailModalTitle.textContent = p.category;
      detailModalBody.innerHTML = `
        <div class="detail-grid">
          <div class="detail-art">${renderProductMedia(p, false)}</div>
          <div class="detail-info">
            <h2 style="font-size:1.3rem; line-height:1.25; letter-spacing:-0.02em;">${escapeHtml(p.name)}</h2>
            <div class="p-meta" style="justify-content:flex-start; gap:0.75rem;">
              <span class="p-rating">${STAR_SVG} ${Number(p.rating || 4.6).toFixed(1)}</span>
              <span>Ages ${escapeHtml(p.age_group)}</span>
              <span>${p.stock > 0 ? "In Stock" : "Out of Stock"}</span>
            </div>
            <div class="price-block" style="margin:0.2rem 0;">
              <span class="price-now" style="font-size:1.55rem;">₹${Number(p.price).toLocaleString("en-IN")}</span>
              ${p.mrp > p.price ? `<span class="price-mrp" style="font-size:0.95rem;">₹${Number(p.mrp).toLocaleString("en-IN")}</span>` : ""}
            </div>
            <p style="font-size:0.88rem; color:#475569; line-height:1.6;">${escapeHtml(p.description)}</p>
            <div class="detail-specs">
              <div><strong>Safety:</strong> BIS-certified, non-toxic materials</div>
              <div><strong>Shipping:</strong> Free Pan-India delivery with tracking</div>
              <div><strong>Payment:</strong> Cash on Delivery (COD) &amp; UPI</div>
            </div>
            <div class="detail-actions">
              <button class="btn-glass" onclick="addToCart(${p.id}, false); productModal.classList.add('hidden');" ${p.stock === 0 ? "disabled" : ""}>Add to Cart</button>
              <button class="btn-primary" onclick="productModal.classList.add('hidden'); addToCart(${p.id}, true);" ${p.stock === 0 ? "disabled" : ""}>Buy Now</button>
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
        showToast(`Added "${product.name}" to cart`);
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
        cartItemsEl.innerHTML = "<p style='color:#64748b; font-size:0.88rem; padding:0.75rem 0;'>Your cart is currently empty.</p>";
        return;
      }
      cartItemsEl.innerHTML = cart.map(item => `
        <div class="cart-item">
          <div>
            <strong style="font-size:0.88rem; font-weight:600;">${escapeHtml(item.name)}</strong><br />
            <small style="color:#64748b;">₹${Number(item.price).toLocaleString("en-IN")} × ${item.qty}</small>
          </div>
          <div class="qty-controls">
            <button onclick="changeQty(${item.id}, -1)">-</button>
            <span style="font-size:0.86rem; min-width:18px; text-align:center;">${item.qty}</span>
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
      myOrdersList.innerHTML = "<p style='color:#64748b; font-size:0.88rem;'>Loading your orders...</p>";

      const res = await fetch("/api/my-orders", { cache: "no-store" });
      if (!res.ok) {
        myOrdersList.innerHTML = "<p style='color:#64748b;'>Please sign in again to view your orders.</p>";
        return;
      }
      const orders = await res.json();
      if (!orders.length) {
        myOrdersList.innerHTML = "<p style='color:#64748b; padding:1rem 0; font-size:0.9rem;'>You have not placed any orders yet.</p>";
        return;
      }
      myOrdersList.innerHTML = orders.map(renderOrderCard).join("");
    }

    // Event Bindings
    document.getElementById("brandHomeBtn").addEventListener("click", resetFilters);
    document.getElementById("heroShopBtn").addEventListener("click", () => {
      document.getElementById("catalogSection").scrollIntoView({ behavior: "smooth" });
    });
    document.getElementById("heroStemBtn").addEventListener("click", () => {
      setCategory("STEM");
      document.getElementById("catalogSection").scrollIntoView({ behavior: "smooth" });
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
    document.getElementById("ageSelect").addEventListener("change", (e) => {
      selectedAge = e.target.value;
      loadProducts();
    });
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
      showToast(`Signed in as ${currentUser.name.split(" ")[0]}`);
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
      showToast("Account created");
    });

    document.getElementById("checkoutForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!currentUser) return openAuthModal("login");
      if (!cart.length) return alert("Add at least one item to your cart first.");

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
        : "You can track live delivery status anytime in My Orders.";

      orderMsgEl.innerHTML = `
        <div>Order Confirmed — ${escapeHtml(result.order_code)} • ₹${Number(result.total_amount).toLocaleString("en-IN")}</div>
        <div class="sms-note">${smsText}</div>
        <button type="button" class="btn-card-add" style="width:fit-content;" id="viewJustPlacedBtn">View in My Orders</button>
      `;
      orderMsgEl.classList.remove("hidden");
      document.getElementById("viewJustPlacedBtn").addEventListener("click", () => {
        cartOverlay.classList.add("hidden");
        openMyOrders();
      });
    });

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
  <title>ToyBox Admin</title>
  <style>
    body {
      font-family: "Inter", system-ui, sans-serif;
      background: radial-gradient(at 15% 15%, #dbeafe 0, transparent 50%), radial-gradient(at 85% 85%, #e0e7ff 0, transparent 50%), #f3f6fb;
      color: #0f172a;
      display: grid;
      place-items: center;
      min-height: 100vh;
      margin: 0;
    }
    .box {
      background: rgba(255, 255, 255, 0.78);
      backdrop-filter: blur(22px);
      border: 1px solid rgba(255, 255, 255, 0.95);
      padding: 2rem;
      border-radius: 20px;
      width: 90%;
      max-width: 360px;
      box-shadow: 0 20px 48px rgba(15, 23, 42, 0.08);
    }
    h1 { font-size: 1.25rem; margin-bottom: 1.1rem; letter-spacing: -0.02em; }
    input {
      width: 100%; padding: 0.75rem 0.9rem; border-radius: 11px;
      border: 1px solid rgba(15, 23, 42, 0.12); background: rgba(255, 255, 255, 0.9);
      color: #0f172a; margin-bottom: 0.95rem; box-sizing: border-box; font-size: 0.92rem;
    }
    button {
      width: 100%; padding: 0.78rem; border: none; border-radius: 11px;
      background: #0f172a; color: #fff; font-weight: 600; cursor: pointer; font-size: 0.92rem;
    }
    .err { color: #b91c1c; margin-bottom: 0.8rem; font-size: 0.85rem; }
    a { color: #475569; display: block; text-align: center; margin-top: 1rem; font-size: 0.84rem; text-decoration: none; }
  </style>
</head>
<body>
  <div class="box">
    <h1>ToyBox Admin</h1>
    {% if error %}<div class="err">{{ error }}</div>{% endif %}
    <form method="POST" action="/admin/login">
      <input type="password" name="password" placeholder="Admin Password" required autofocus />
      <button type="submit">Sign In</button>
    </form>
    <a href="/">← Return to Storefront</a>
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
    body {
      font-family: "Inter", system-ui, sans-serif;
      background: radial-gradient(at 10% 10%, #dbeafe 0, transparent 48%), #f3f6fb;
      color: #0f172a;
      margin: 0;
      padding: 1.8rem 4%;
    }
    .wrap { max-width: 1180px; margin: 0 auto; }
    .top { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 1rem; margin-bottom: 1.4rem; }
    .pills { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.45rem; }
    .pill { display: inline-block; padding: 0.28rem 0.7rem; border-radius: 999px; font-size: 0.76rem; font-weight: 600; }
    .pill-ok { background: #dcfce7; color: #166534; }
    .pill-warn { background: #fef3c7; color: #92400e; }
    .btn { background: #0f172a; color: #fff; padding: 0.55rem 1rem; border-radius: 10px; text-decoration: none; font-weight: 600; font-size: 0.85rem; border: none; cursor: pointer; }
    .btn-outline { background: rgba(255,255,255,0.8); color: #0f172a; border: 1px solid rgba(15,23,42,0.12); }
    .notice { background: #eff6ff; border: 1px solid #bfdbfe; color: #1e40af; padding: 0.75rem 1rem; border-radius: 12px; margin-bottom: 1rem; font-weight: 500; font-size: 0.88rem; }
    .panel {
      background: rgba(255, 255, 255, 0.78);
      backdrop-filter: blur(20px);
      border: 1px solid rgba(255, 255, 255, 0.92);
      border-radius: 16px;
      padding: 1.2rem 1.35rem;
      margin-bottom: 1.15rem;
      box-shadow: 0 6px 24px rgba(15, 23, 42, 0.04);
    }
    .grid-form { display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 0.6rem; margin-top: 0.85rem; }
    .grid-form input, .grid-form select { padding: 0.52rem 0.7rem; border-radius: 8px; border: 1px solid #cbd5e1; font-size: 0.86rem; background: #fff; }
    .prod-row { display: grid; grid-template-columns: 1.4fr 0.6fr 0.6fr 0.5fr 1.6fr auto; gap: 0.5rem; align-items: center; padding: 0.6rem 0; border-bottom: 1px solid rgba(15,23,42,0.06); }
    .prod-row input { padding: 0.45rem 0.6rem; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 0.84rem; width: 100%; box-sizing: border-box; }
    .row { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.55rem; }
    .items { background: rgba(248, 250, 252, 0.9); border: 1px solid rgba(15,23,42,0.06); padding: 0.7rem 0.85rem; border-radius: 10px; margin: 0.65rem 0; font-size: 0.88rem; }
    .admin-update-form { display: flex; flex-direction: column; gap: 0.65rem; margin-top: 0.8rem; padding-top: 0.8rem; border-top: 1px solid rgba(15,23,42,0.07); }
    .admin-actions { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.6rem; }
    .save-btn { background: #0f172a; color: #fff; border: none; padding: 0.5rem 1rem; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 0.84rem; }
    details summary { cursor: pointer; font-weight: 600; font-size: 0.95rem; }
    @media (max-width: 820px) { .prod-row { grid-template-columns: 1fr 1fr; } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <div>
        <h1 style="margin:0; font-size:1.45rem; letter-spacing:-0.02em;">ToyBox Admin — {{ orders|length }} Orders • {{ products|length }} Products</h1>
        <div class="pills">
          <span class="pill {{ 'pill-ok' if is_pg else 'pill-warn' }}">
            {{ 'DB: PostgreSQL (Permanent)' if is_pg else 'DB: SQLite (Temporary)' }}
          </span>
          <span class="pill {{ 'pill-ok' if sms_ready else 'pill-warn' }}">
            {{ 'SMS: TextBee Connected' if sms_ready else 'SMS: Not configured' }}
          </span>
        </div>
      </div>
      <div style="display:flex; gap:0.55rem;">
        <a href="/" class="btn btn-outline">View Store</a>
        <a href="/admin/logout" class="btn">Sign Out</a>
      </div>
    </div>

    {% if msg %}
      <div class="notice">{{ msg }}</div>
    {% endif %}

    <div class="panel">
      <details>
        <summary>+ Add New Product</summary>
        <form method="POST" action="/admin/products/add" class="grid-form">
          <input type="text" name="name" placeholder="Product Name" required />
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
          <input type="text" name="emoji" placeholder="Fallback Emoji" value="🎁" required />
          <input type="text" name="badge" placeholder="Label (Optional)" />
          <input type="text" name="image_url" placeholder="/static/images/photo.png or https://..." />
          <input type="text" name="description" placeholder="Short product description" required style="grid-column: 1 / -1;" />
          <button type="submit" class="save-btn" style="width:fit-content;">Add Product</button>
        </form>
      </details>
    </div>

    <div class="panel">
      <details>
        <summary>Manage Existing Products (Photos, Prices &amp; Stock)</summary>
        <div style="margin-top:0.85rem;">
          {% for p in products %}
            <form method="POST" action="/admin/products/update/{{ p.id }}" class="prod-row">
              <strong style="font-size:0.86rem;">{{ p.name }}</strong>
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
      <form method="POST" action="/admin/test-sms" class="panel" style="display:flex; align-items:center; flex-wrap:wrap; gap:0.65rem;">
        <strong style="font-size:0.9rem;">Test SMS:</strong>
        <input type="tel" name="phone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required style="padding:0.48rem 0.7rem; border-radius:8px; border:1px solid #cbd5e1;" />
        <button type="submit" class="save-btn">Send Test SMS</button>
      </form>
    {% endif %}

    {% if not orders %}
      <div class="panel"><p style="color:#64748b; margin:0;">No orders placed yet.</p></div>
    {% endif %}

    {% for o in orders %}
      <div class="panel">
        <div class="row">
          <strong>{{ o.order_code }}</strong>
          <span style="font-size:0.88rem; color:#475569;">{{ o.created_at }} • <strong style="color:#0f172a;">₹{{ o.total_amount }} ({{ o.payment_method }})</strong></span>
        </div>
        <div style="font-size:0.88rem; color:#334155; line-height:1.5;">
          <strong>{{ o.customer_name }}</strong> — {{ o.phone }}<br />
          {{ o.address }} (PIN: {{ o.pincode }})
        </div>
        <div class="items">
          {% for item in o['items'] %}
            <div>{{ item.name }} × {{ item.qty }} — ₹{{ item.price * item.qty }}</div>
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
              <label style="font-size:0.84rem; display:flex; align-items:center; gap:0.35rem;">
                <input type="checkbox" name="notify_sms" value="1" /> Notify customer via SMS
              </label>
            {% else %}
              <span style="font-size:0.8rem; color:#64748b;">Status changes update live in My Orders.</span>
            {% endif %}
            <button type="submit" class="save-btn">Save Update</button>
          </div>
        </form>
      </div>
    {% endfor %}
  </div>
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
        return jsonify({"error": "Please fill all shipping fields and add at least one item."}), 400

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
        return redirect(url_for("admin_panel", msg="Product name and description are required."))

    with get_db() as db:
        db.execute("""
            INSERT INTO products
            (name, category, age_group, price, mrp, stock, emoji, description, rating, reviews_count, badge, image_url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (name, category, age_group, price, mrp, stock, emoji, description, 4.7, 15, badge, image_url)).close()

    return redirect(url_for("admin_panel", msg=f"Added '{name}' to your store."))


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

    return redirect(url_for("admin_panel", msg="Product updated."))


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
