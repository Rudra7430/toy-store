from contextlib import contextmanager
from datetime import datetime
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


def sanitize_url(url):
    url = str(url or "").strip()
    if not url:
        return ""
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
        headers=headers
