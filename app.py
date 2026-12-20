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


def normalize_phone_digits(phone):
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    return digits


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


def sanitize_tracking_url(url):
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

    def executemany(self, query, seq_of_params):
        cur = self.conn.cursor()
        cur.executemany(self._sql(query), seq_of_params)
        cur.close()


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
                stock INTEGER NOT NULL,
                emoji TEXT NOT NULL,
                description TEXT NOT NULL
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

        extra_cols = [
            ("user_id", "INTEGER"),
            ("courier_name", "TEXT DEFAULT ''"),
            ("tracking_number", "TEXT DEFAULT ''"),
            ("tracking_url", "TEXT DEFAULT ''"),
            ("updated_at", "TEXT DEFAULT ''"),
        ]
        if db.is_pg:
            for col_name, col_def in extra_cols:
                db.execute(
                    f"ALTER TABLE orders ADD COLUMN IF NOT EXISTS {col_name} {col_def}"
                ).close()
        else:
            existing_cols = {row["name"] for row in db.fetchall("PRAGMA table_info(orders)")}
            for col_name, col_def in extra_cols:
                if col_name not in existing_cols:
                    db.execute(f"ALTER TABLE orders ADD COLUMN {col_name} {col_def}").close()

        count = db.fetchone("SELECT COUNT(*) AS cnt FROM products")["cnt"]
        if count == 0:
            starter_toys = [
                ("1:64 Alloy Die-Cast Supercar", "Die-Cast", "4-7", 299, 20, "🏎️", "Metal body pull-back sports car with opening doors."),
                ("Solar Robotics 6-in-1 STEM Kit", "STEM", "8+", 899, 12, "🤖", "Build 6 solar-powered robots—no batteries required."),
                ("Wooden Montessori Rainbow Stacker", "Educational", "0-3", 549, 15, "🌈", "Non-toxic natural wood arches for motor skill development."),
                ("RC Off-Road Stunt Monster Truck", "RC Toys", "8+", 1499, 8, "🚙", "2.4GHz rechargeable remote control car with shock absorbers."),
                ("Plush Astronaut Teddy (35cm)", "Plush", "0-3", 449, 18, "🧸", "Ultra-soft washable cotton plushie, BIS safety certified."),
                ("Magnetic Building Tiles (42 Pcs)", "Educational", "4-7", 1199, 10, "🧱", "3D translucent magnetic blocks for creative structures.")
            ]
            db.executemany(
                "INSERT INTO products (name, category, age_group, price, stock, emoji, description) VALUES (?, ?, ?, ?, ?, ?, ?)",
                starter_toys,
            )


init_db()

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ToyBox Store — Fun & Safe Toys</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: system-ui, -apple-system, sans-serif; }
    body { background: #f7f8fc; color: #1e293b; }
    .navbar {
      display: flex; align-items: center; justify-content: space-between; gap: 0.75rem;
      padding: 1rem 5%; background: #ffffff; box-shadow: 0 2px 10px rgba(0,0,0,0.06);
      position: sticky; top: 0; z-index: 10; flex-wrap: wrap;
    }
    .logo { font-size: 1.4rem; font-weight: 800; color: #ff5722; }
    #searchInput {
      flex: 1; min-width: 170px; max-width: 360px; padding: 0.6rem 1rem;
      border: 1px solid #cbd5e1; border-radius: 999px; outline: none;
    }
    .nav-actions { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; }
    .nav-user { font-size: 0.9rem; font-weight: 600; color: #334155; }
    .nav-btn {
      background: #f1f5f9; color: #0f172a; border: 1px solid #cbd5e1; padding: 0.52rem 0.9rem;
      border-radius: 999px; font-weight: 600; cursor: pointer; font-size: 0.86rem;
    }
    .nav-btn:hover { background: #e2e8f0; }
    .cart-btn {
      background: #1e293b; color: #fff; border: none; padding: 0.58rem 1.1rem;
      border-radius: 999px; font-weight: 600; cursor: pointer; font-size: 0.88rem;
    }
    .hero { text-align: center; padding: 2.5rem 5% 1.5rem; }
    .hero h1 { font-size: 2rem; margin-bottom: 0.5rem; }
    .hero p { color: #64748b; margin-bottom: 1.25rem; }
    .filters { display: flex; justify-content: center; flex-wrap: wrap; gap: 0.6rem; }
    .filter-btn {
      padding: 0.5rem 1rem; border-radius: 999px; border: 1px solid #cbd5e1;
      background: #fff; cursor: pointer; font-weight: 600;
    }
    .filter-btn.active { background: #ff5722; color: #fff; border-color: #ff5722; }
    .product-grid {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
      gap: 1.5rem; padding: 1.5rem 5% 3rem;
    }
    .card {
      background: #fff; border-radius: 14px; padding: 1.25rem;
      box-shadow: 0 4px 14px rgba(0,0,0,0.05); display: flex; flex-direction: column; gap: 0.6rem;
    }
    .card-emoji {
      font-size: 3.5rem; text-align: center; background: #fff7ed;
      padding: 1.2rem; border-radius: 10px;
    }
    .badge {
      display: inline-block; font-size: 0.75rem; background: #e0f2fe; color: #0369a1;
      padding: 0.2rem 0.6rem; border-radius: 999px; width: fit-content; font-weight: 600;
    }
    .card p { font-size: 0.9rem; color: #475569; flex: 1; }
    .stock-text { font-size: 0.8rem; color: #64748b; }
    .card-footer { display: flex; justify-content: space-between; align-items: center; margin-top: 0.5rem; }
    .price { font-size: 1.2rem; font-weight: 800; color: #0f172a; }
    .add-btn {
      background: #ff5722; color: #fff; border: none; padding: 0.55rem 1rem;
      border-radius: 8px; cursor: pointer; font-weight: 600;
    }
    .add-btn:disabled { background: #94a3b8; cursor: not-allowed; }

    .overlay {
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.55);
      display: flex; justify-content: flex-end; z-index: 20;
    }
    .modal-overlay {
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.6);
      display: flex; align-items: center; justify-content: center; padding: 1rem; z-index: 30;
    }
    .hidden { display: none !important; }
    .drawer {
      width: 100%; max-width: 430px; background: #fff; height: 100%;
      padding: 1.5rem; overflow-y: auto; display: flex; flex-direction: column; gap: 1rem;
    }
    .modal-box {
      width: 100%; max-width: 440px; background: #fff; border-radius: 14px;
      padding: 1.5rem; box-shadow: 0 20px 40px rgba(0,0,0,0.2);
      max-height: 90vh; overflow-y: auto;
    }
    .modal-box.wide { max-width: 640px; }
    .drawer-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.6rem; }
    .icon-btn { background: none; border: none; font-size: 1.8rem; cursor: pointer; color: #334155; }
    .cart-item {
      display: flex; justify-content: space-between; align-items: center;
      padding: 0.6rem 0; border-bottom: 1px solid #e2e8f0; gap: 0.5rem;
    }
    .qty-controls { display: flex; align-items: center; gap: 0.5rem; }
    .qty-controls button {
      width: 26px; height: 26px; border-radius: 6px; border: 1px solid #cbd5e1;
      background: #f8fafc; cursor: pointer; font-weight: 700;
    }
    .cart-summary { font-size: 1.2rem; text-align: right; }
    .checkout-form, .auth-form, .track-form { display: flex; flex-direction: column; gap: 0.7rem; }
    .checkout-form input, .checkout-form textarea, .checkout-form select,
    .auth-form input, .track-form input {
      padding: 0.68rem; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 0.95rem;
    }
    .place-order-btn {
      background: #16a34a; color: #fff; border: none; padding: 0.85rem;
      border-radius: 8px; font-weight: 700; font-size: 1rem; cursor: pointer;
    }
    .primary-btn {
      background: #ff5722; color: #fff; border: none; padding: 0.78rem 1rem;
      border-radius: 8px; font-weight: 700; font-size: 0.96rem; cursor: pointer; width: 100%;
    }
    .login-gate {
      background: #fff7ed; border: 1px solid #fed7aa; border-radius: 10px;
      padding: 1rem; text-align: center; display: flex; flex-direction: column; gap: 0.75rem;
    }
    .login-gate p { font-size: 0.92rem; color: #9a3412; }
    .order-message {
      padding: 0.95rem; border-radius: 8px; background: #dcfce7; color: #166534;
      font-weight: 600; display: flex; flex-direction: column; gap: 0.5rem;
    }
    .sms-note { font-size: 0.84rem; font-weight: 500; color: #14532d; }
    .view-orders-btn {
      background: #15803d; color: #fff; border: none; padding: 0.55rem 0.9rem;
      border-radius: 6px; font-weight: 600; cursor: pointer; width: fit-content;
    }
    .tabs { display: flex; gap: 0.5rem; margin-bottom: 1rem; }
    .tab-btn {
      flex: 1; padding: 0.6rem; border: 1px solid #cbd5e1; border-radius: 8px;
      background: #f8fafc; font-weight: 700; cursor: pointer; color: #475569;
    }
    .tab-btn.active { background: #1e293b; color: #fff; border-color: #1e293b; }
    .auth-error {
      background: #fee2e2; color: #b91c1c; padding: 0.65rem; border-radius: 8px;
      font-size: 0.88rem; margin-bottom: 0.75rem; font-weight: 600;
    }

    /* Order Cards + Visual Tracker */
    .my-order-card {
      border: 1px solid #e2e8f0; border-radius: 12px; padding: 1rem;
      margin-bottom: 0.95rem; background: #f8fafc; display: flex; flex-direction: column; gap: 0.65rem;
    }
    .my-order-top { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.4rem; }
    .status-pill {
      padding: 0.22rem 0.65rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700;
    }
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
    .track-ext-btn:hover { background: #1d4ed8; }
    .my-order-items {
      background: #fff; border: 1px solid #e2e8f0; border-radius: 8px;
      padding: 0.65rem 0.8rem; font-size: 0.9rem;
    }
    .my-order-meta { font-size: 0.86rem; color: #475569; line-height: 1.45; }
  </style>
</head>
<body>
  <header class="navbar">
    <div class="logo">🧸 ToyBox</div>
    <input type="text" id="searchInput" placeholder="Search cars, STEM, plush..." />
    <div class="nav-actions">
      <button class="nav-btn" id="openTrackBtn">🚚 Track Order</button>
      <span id="navUserName" class="nav-user hidden"></span>
      <button class="nav-btn" id="openAuthBtn">Login / Sign Up</button>
      <button class="nav-btn hidden" id="openOrdersBtn">My Orders</button>
      <button class="nav-btn hidden" id="logoutBtn">Logout</button>
      <button class="cart-btn" id="openCartBtn">Cart (<span id="cartCount">0</span>)</button>
    </div>
  </header>

  <section class="hero">
    <h1>Discover Toys Kids Love</h1>
    <p>BIS-certified educational toys, collectibles &amp; RC racers delivered across India.</p>
    <div class="filters">
      <button class="filter-btn active" data-age="all">All Ages</button>
      <button class="filter-btn" data-age="0-3">0–3 Years</button>
      <button class="filter-btn" data-age="4-7">4–7 Years</button>
      <button class="filter-btn" data-age="8+">8+ Years</button>
    </div>
  </section>

  <main>
    <div id="productGrid" class="product-grid"></div>
  </main>

  <!-- Cart Drawer -->
  <div id="cartOverlay" class="overlay hidden">
    <div class="drawer">
      <div class="drawer-header">
        <h2>Your Cart</h2>
        <button id="closeCartBtn" class="icon-btn">&times;</button>
      </div>
      <div id="cartItems" class="cart-items"></div>
      <div class="cart-summary"><strong>Total: ₹<span id="cartTotal">0</span></strong></div>

      <div id="checkoutLoginGate" class="login-gate">
        <p>Log in or create a free account to place your order and track delivery status anytime.</p>
        <button type="button" class="primary-btn" id="cartLoginBtn">Login / Sign Up to Checkout</button>
      </div>

      <form id="checkoutForm" class="checkout-form hidden">
        <h3>Delivery Details</h3>
        <input type="text" id="customerName" placeholder="Full Name" required />
        <input type="tel" id="phone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required />
        <textarea id="address" rows="2" placeholder="Full Street Address & City" required></textarea>
        <input type="text" id="pincode" placeholder="6-digit PIN Code" pattern="[0-9]{6}" required />
        <select id="paymentMethod" required>
          <option value="COD">Cash on Delivery (COD)</option>
          <option value="UPI">UPI / Online Payment</option>
        </select>
        <button type="submit" class="place-order-btn">Place Order</button>
      </form>

      <div id="orderMessage" class="order-message hidden"></div>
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
        <button type="button" class="tab-btn active" id="loginTabBtn">Login</button>
        <button type="button" class="tab-btn" id="signupTabBtn">Sign Up</button>
      </div>
      <div id="authError" class="auth-error hidden"></div>

      <form id="loginForm" class="auth-form">
        <input type="email" id="loginEmail" placeholder="Email Address" required />
        <input type="password" id="loginPassword" placeholder="Password" required />
        <button type="submit" class="primary-btn">Log In</button>
      </form>

      <form id="signupForm" class="auth-form hidden">
        <input type="text" id="signupName" placeholder="Full Name" required />
        <input type="email" id="signupEmail" placeholder="Email Address" required />
        <input type="tel" id="signupPhone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required />
        <input type="password" id="signupPassword" placeholder="Password (min 6 characters)" minlength="6" required />
        <button type="submit" class="primary-btn">Create Account</button>
      </form>
    </div>
  </div>

  <!-- My Orders Modal -->
  <div id="ordersModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2>📦 My Orders</h2>
        <button id="closeOrdersBtn" class="icon-btn">&times;</button>
      </div>
      <div id="myOrdersList"><p>Loading your orders...</p></div>
    </div>
  </div>

  <!-- Public Track Order Modal -->
  <div id="trackModal" class="modal-overlay hidden">
    <div class="modal-box wide">
      <div class="drawer-header">
        <h2>🚚 Track Your Order</h2>
        <button id="closeTrackBtn" class="icon-btn">&times;</button>
      </div>
      <form id="trackForm" class="track-form" style="margin-bottom:1rem;">
        <input type="text" id="trackOrderCode" placeholder="Order ID (e.g. TOY-1766...)" required />
        <input type="tel" id="trackPhone" placeholder="10-digit Mobile Number used on order" pattern="[0-9]{10}" required />
        <button type="submit" class="primary-btn">Check Status</button>
      </form>
      <div id="trackError" class="auth-error hidden"></div>
      <div id="trackResult"></div>
    </div>
  </div>

  <script>
    let products = [];
    let cart = JSON.parse(localStorage.getItem("toybox_cart") || "[]");
    let selectedAge = "all";
    let currentUser = null;

    const grid = document.getElementById("productGrid");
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

    const trackModal = document.getElementById("trackModal");
    const trackForm = document.getElementById("trackForm");
    const trackErrorEl = document.getElementById("trackError");
    const trackResultEl = document.getElementById("trackResult");

    function escapeHtml(str) {
      return String(str ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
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
      const res = await fetch("/api/auth/me");
      const data = await res.json();
      currentUser = data.user || null;
      updateAuthUI();
    }

    function updateAuthUI() {
      const navUserName = document.getElementById("navUserName");
      const openAuthBtn = document.getElementById("openAuthBtn");
      const openOrdersBtn = document.getElementById("openOrdersBtn");
      const logoutBtn = document.getElementById("logoutBtn");
      const loginGate = document.getElementById("checkoutLoginGate");
      const checkoutForm = document.getElementById("checkoutForm");

      if (currentUser) {
        navUserName.textContent = `Hi, ${currentUser.name.split(" ")[0]}`;
        navUserName.classList.remove("hidden");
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
        navUserName.classList.add("hidden");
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

    async function loadProducts() {
      const search = document.getElementById("searchInput").value.trim();
      const res = await fetch(`/api/products?age=${encodeURIComponent(selectedAge)}&search=${encodeURIComponent(search)}`);
      products = await res.json();
      renderProducts();
    }

    function renderProducts() {
      if (!products.length) {
        grid.innerHTML = "<p>No toys found matching your search.</p>";
        return;
      }
      grid.innerHTML = products.map(p => `
        <div class="card">
          <div class="card-emoji">${escapeHtml(p.emoji)}</div>
          <span class="badge">${escapeHtml(p.category)} • Ages ${escapeHtml(p.age_group)}</span>
          <h3>${escapeHtml(p.name)}</h3>
          <p>${escapeHtml(p.description)}</p>
          <span class="stock-text">${p.stock > 0 ? `${p.stock} in stock` : "Sold out"}</span>
          <div class="card-footer">
            <span class="price">₹${p.price}</span>
            <button class="add-btn" onclick="addToCart(${p.id})" ${p.stock === 0 ? "disabled" : ""}>
              ${p.stock > 0 ? "Add to Cart" : "Out of Stock"}
            </button>
          </div>
        </div>
      `).join("");
    }

    function saveCart() {
      localStorage.setItem("toybox_cart", JSON.stringify(cart));
      renderCart();
    }

    function addToCart(productId) {
      const product = products.find(p => p.id === productId);
      if (!product) return;
      const existing = cart.find(item => item.id === productId);
      if (existing) {
        if (existing.qty < product.stock) existing.qty += 1;
      } else {
        cart.push({ id: product.id, name: product.name, price: product.price, qty: 1 });
      }
      saveCart();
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
      cartTotalEl.textContent = totalPrice;

      if (!cart.length) {
        cartItemsEl.innerHTML = "<p>Your cart is empty.</p>";
        return;
      }
      cartItemsEl.innerHTML = cart.map(item => `
        <div class="cart-item">
          <div>
            <strong>${escapeHtml(item.name)}</strong><br />
            <small>₹${item.price} × ${item.qty}</small>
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

      const res = await fetch("/api/my-orders");
      if (!res.ok) {
        myOrdersList.innerHTML = "<p>Please log in again to view your orders.</p>";
        return;
      }
      const orders = await res.json();
      if (!orders.length) {
        myOrdersList.innerHTML = "<p style='color:#64748b; padding:1rem 0;'>You haven't placed any orders yet.</p>";
        return;
      }
      myOrdersList.innerHTML = orders.map(renderOrderCard).join("");
    }

    document.querySelectorAll(".filter-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".filter-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        selectedAge = btn.dataset.age;
        loadProducts();
      });
    });

    document.getElementById("searchInput").addEventListener("input", loadProducts);
    document.getElementById("openCartBtn").addEventListener("click", () => {
      orderMsgEl.classList.add("hidden");
      cartOverlay.classList.remove("hidden");
    });
    document.getElementById("closeCartBtn").addEventListener("click", () => cartOverlay.classList.add("hidden"));

    document.getElementById("openAuthBtn").addEventListener("click", () => openAuthModal("login"));
    document.getElementById("cartLoginBtn").addEventListener("click", () => openAuthModal("login"));
    document.getElementById("closeAuthBtn").addEventListener("click", () => authModal.classList.add("hidden"));
    loginTabBtn.addEventListener("click", () => openAuthModal("login"));
    signupTabBtn.addEventListener("click", () => openAuthModal("signup"));

    document.getElementById("openOrdersBtn").addEventListener("click", openMyOrders);
    document.getElementById("closeOrdersBtn").addEventListener("click", () => ordersModal.classList.add("hidden"));

    document.getElementById("openTrackBtn").addEventListener("click", () => {
      trackErrorEl.classList.add("hidden");
      trackResultEl.innerHTML = "";
      trackModal.classList.remove("hidden");
    });
    document.getElementById("closeTrackBtn").addEventListener("click", () => trackModal.classList.add("hidden"));

    trackForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      trackErrorEl.classList.add("hidden");
      trackResultEl.innerHTML = "<p style='color:#64748b;'>Checking order status...</p>";

      const res = await fetch("/api/track-order", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          order_code: document.getElementById("trackOrderCode").value,
          phone: document.getElementById("trackPhone").value
        })
      });
      const data = await res.json();
      if (!res.ok) {
        trackResultEl.innerHTML = "";
        trackErrorEl.textContent = data.error || "Order not found.";
        trackErrorEl.classList.remove("hidden");
        return;
      }
      trackResultEl.innerHTML = renderOrderCard(data);
    });

    document.getElementById("logoutBtn").addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST" });
      currentUser = null;
      document.getElementById("customerName").value = "";
      document.getElementById("phone").value = "";
      updateAuthUI();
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
      if (!res.ok) return showAuthError(data.error || "Login failed.");
      currentUser = data.user;
      loginForm.reset();
      authModal.classList.add("hidden");
      updateAuthUI();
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
        : "Save your Order ID above to track progress anytime.";

      orderMsgEl.innerHTML = `
        <div>Order Confirmed! ID: ${escapeHtml(result.order_code)} | Total: ₹${result.total_amount}</div>
        <div class="sms-note">${smsText}</div>
        <button type="button" class="view-orders-btn" id="viewJustPlacedBtn">Track / View Order</button>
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
    body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; display: grid; place-items: center; min-height: 100vh; margin: 0; }
    .box { background: #1e293b; padding: 2rem; border-radius: 14px; width: 90%; max-width: 360px; box-shadow: 0 10px 30px rgba(0,0,0,0.3); }
    h1 { font-size: 1.4rem; margin-bottom: 1rem; }
    input { width: 100%; padding: 0.75rem; border-radius: 8px; border: 1px solid #475569; background: #0f172a; color: #fff; margin-bottom: 1rem; box-sizing: border-box; }
    button { width: 100%; padding: 0.75rem; border: none; border-radius: 8px; background: #ff5722; color: #fff; font-weight: 700; cursor: pointer; }
    .err { color: #f87171; margin-bottom: 0.8rem; font-size: 0.9rem; }
    a { color: #94a3b8; display: block; text-align: center; margin-top: 1rem; font-size: 0.85rem; text-decoration: none; }
  </style>
</head>
<body>
  <div class="box">
    <h1>🔒 ToyBox Admin</h1>
    {% if error %}<div class="err">{{ error }}</div>{% endif %}
    <form method="POST" action="/admin/login">
      <input type="password" name="password" placeholder="Enter Admin Password" required autofocus />
      <button type="submit">Log In</button>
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
  <title>ToyBox Admin — Orders</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #f1f5f9; color: #0f172a; margin: 0; padding: 1.5rem 5%; }
    .top { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 1rem; margin-bottom: 1.2rem; }
    .pills { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.4rem; }
    .pill { display: inline-block; padding: 0.28rem 0.7rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700; }
    .pill-ok { background: #dcfce7; color: #166534; }
    .pill-warn { background: #fef3c7; color: #92400e; }
    .btn { background: #1e293b; color: #fff; padding: 0.55rem 1rem; border-radius: 8px; text-decoration: none; font-weight: 600; border: none; cursor: pointer; }
    .btn-red { background: #dc2626; }
    .notice { background: #e0f2fe; color: #075985; padding: 0.75rem 1rem; border-radius: 10px; margin-bottom: 1rem; font-weight: 600; font-size: 0.92rem; }
    .test-box { background: #fff; border-radius: 12px; padding: 1rem 1.25rem; margin-bottom: 1.25rem; box-shadow: 0 2px 10px rgba(0,0,0,0.05); display: flex; align-items: center; flex-wrap: wrap; gap: 0.6rem; }
    .test-box input { padding: 0.48rem 0.7rem; border-radius: 6px; border: 1px solid #cbd5e1; }
    .order-card { background: #fff; border-radius: 12px; padding: 1.25rem; margin-bottom: 1rem; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
    .row { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.6rem; }
    .items { background: #f8fafc; padding: 0.7rem; border-radius: 8px; margin: 0.6rem 0; font-size: 0.92rem; }
    .admin-update-form { display: flex; flex-direction: column; gap: 0.6rem; margin-top: 0.75rem; padding-top: 0.75rem; border-top: 1px solid #e2e8f0; }
    .admin-inputs { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 0.55rem; }
    .admin-inputs select, .admin-inputs input { padding: 0.5rem 0.65rem; border-radius: 6px; border: 1px solid #cbd5e1; font-size: 0.88rem; }
    .admin-actions { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 0.6rem; }
    .save-btn { background: #16a34a; color: #fff; border: none; padding: 0.5rem 1rem; border-radius: 6px; cursor: pointer; font-weight: 600; }
  </style>
</head>
<body>
  <div class="top">
    <div>
      <h1 style="margin:0;">📦 ToyBox Orders ({{ orders|length }})</h1>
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

  {% if sms_ready %}
    <form method="POST" action="/admin/test-sms" class="test-box">
      <strong>📲 Test SMS:</strong>
      <input type="tel" name="phone" placeholder="10-digit Mobile Number" pattern="[0-9]{10}" required />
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
        <div class="admin-inputs">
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
            <span style="font-size:0.82rem; color:#64748b;">Updates show live in My Orders &amp; Track Order.</span>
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
    search = request.args.get("search", "").strip().lower()

    query = "SELECT * FROM products WHERE 1=1"
    params = []

    if age and age != "all":
        query += " AND age_group = ?"
        params.append(age)
    if search:
        query += " AND (LOWER(name) LIKE ? OR LOWER(category) LIKE ?)"
        params.extend([f"%{search}%", f"%{search}%"])
    query += " ORDER BY id ASC"

    with get_db() as db:
        rows = db.fetchall(query, tuple(params))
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
        return jsonify({"error": "An account with this email already exists. Try logging in."}), 409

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
        return jsonify({"error": "Please log in to place an order."}), 401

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


@app.route("/api/track-order", methods=["POST"])
def track_order():
    data = request.get_json() or {}
    order_code = str(data.get("order_code", "")).strip().upper()
    phone_digits = normalize_phone_digits(data.get("phone", ""))

    if not order_code or len(phone_digits) != 10:
        return jsonify({"error": "Enter a valid Order ID and 10-digit mobile number."}), 400

    with get_db() as db:
        order = db.fetchone(
            "SELECT * FROM orders WHERE UPPER(order_code) = ?", (order_code,)
        )

    if not order:
        return jsonify({"error": "No order found matching that Order ID and phone number."}), 404

    saved_digits = normalize_phone_digits(order.get("phone", ""))
    if not hmac.compare_digest(saved_digits, phone_digits):
        return jsonify({"error": "No order found matching that Order ID and phone number."}), 404

    return jsonify({
        "order_code": order["order_code"],
        "customer_name": order["customer_name"],
        "phone": order["phone"],
        "address": order["address"],
        "pincode": order["pincode"],
        "payment_method": order["payment_method"],
        "total_amount": order["total_amount"],
        "status": order["status"],
        "courier_name": order.get("courier_name") or "",
        "tracking_number": order.get("tracking_number") or "",
        "tracking_url": order.get("tracking_url") or "",
        "created_at": order["created_at"],
        "updated_at": order.get("updated_at") or order["created_at"],
        "items": json.loads(order["items_json"]),
    })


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

    for order in rows:
        order["items"] = json.loads(order["items_json"])

    return render_template_string(
        ADMIN_DASHBOARD_HTML,
        orders=rows,
        is_pg=USE_POSTGRES,
        sms_ready=bool(TEXTBEE_API_KEY),
        msg=request.args.get("msg"),
    )


@app.route("/admin/login", methods=["POST"])
def admin_login():
    password = request.form.get("password", "")
    if hmac.compare_digest(password, ADMIN_PASSWORD):
        session["is_admin"] = True
        return redirect(url_for("admin_panel"))
    return render_template_string(ADMIN_LOGIN_HTML, error="Wrong password. Try again."), 401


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
    tracking_url = sanitize_tracking_url(request.form.get("tracking_url", ""))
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
