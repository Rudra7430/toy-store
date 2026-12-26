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

    def fetchone(self, query,
