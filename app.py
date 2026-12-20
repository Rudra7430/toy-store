import hmac
import json
import os
import sqlite3
from datetime import datetime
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

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "toybox-change-this-secret-key")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "toystore.db")


def get_db():
    conn = sqlite3.connect(DB_NAME, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                phone TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                age_group TEXT NOT NULL,
                price INTEGER NOT NULL,
                stock INTEGER NOT NULL,
                emoji TEXT NOT NULL,
                description TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                created_at TEXT NOT NULL
            )
        """)

        cols = [row["name"] for row in conn.execute("PRAGMA table_info(orders)").fetchall()]
        if "user_id" not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN user_id INTEGER")

        count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        if count == 0:
            starter_toys = [
                ("1:64 Alloy Die-Cast Supercar", "Die-Cast", "4-7", 299, 20, "🏎️", "Metal body pull-back sports car with opening doors."),
                ("Solar Robotics 6-in-1 STEM Kit", "STEM", "8+", 899, 12, "🤖", "Build 6 solar-powered robots—no batteries required."),
                ("Wooden Montessori Rainbow Stacker", "Educational", "0-3", 549, 15, "🌈", "Non-toxic natural wood arches for motor skill development."),
                ("RC Off-Road Stunt Monster Truck", "RC Toys", "8+", 1499, 8, "🚙", "2.4GHz rechargeable remote control car with shock absorbers."),
                ("Plush Astronaut Teddy (35cm)", "Plush", "0-3", 449, 18, "🧸", "Ultra-soft washable cotton plushie, BIS safety certified."),
                ("Magnetic Building Tiles (42 Pcs)", "Educational", "4-7", 1199, 10, "🧱", "3D translucent magnetic blocks for creative structures.")
            ]
            conn.executemany(
                "INSERT INTO products (name, category, age_group, price, stock, emoji, description) VALUES (?, ?, ?, ?, ?, ?, ?)",
                starter_toys
            )
        conn.commit()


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
      display: flex; align-items: center; justify-content: space-between; gap: 0.85rem;
      padding: 1rem 5%; background: #ffffff; box-shadow: 0 2px 10px rgba(0,0,0,0.06);
      position: sticky; top: 0; z-index: 10; flex-wrap: wrap;
    }
    .logo { font-size: 1.4rem; font-weight: 800; color: #ff5722; }
    #searchInput {
      flex: 1; min-width: 180px; max-width: 400px; padding: 0.6rem 1rem;
      border: 1px solid #cbd5e1; border-radius: 999px; outline: none;
    }
    .nav-actions { display: flex; align-items: center; gap: 0.55rem; flex-wrap: wrap; }
    .nav-user { font-size: 0.9rem; font-weight: 600; color: #334155; }
    .nav-btn {
      background: #f1f5f9; color: #0f172a; border: 1px solid #cbd5e1; padding: 0.55rem 0.95rem;
      border-radius: 999px; font-weight: 600; cursor: pointer; font-size: 0.88rem;
    }
    .nav-btn:hover { background: #e2e8f0; }
    .cart-btn {
      background: #1e293b; color: #fff; border: none; padding: 0.6rem 1.15rem;
      border-radius: 999px; font-weight: 600; cursor: pointer; font-size: 0.9rem;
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
      width: 100%; max-width: 420px; background: #fff; border-radius: 14px;
      padding: 1.5rem; box-shadow: 0 20px 40px rgba(0,0,0,0.2);
      max-height: 90vh; overflow-y: auto;
    }
    .modal-box.wide { max-width: 620px; }
    .drawer-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.4rem; }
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
    .checkout-form, .auth-form { display: flex; flex-direction: column; gap: 0.7rem; }
    .checkout-form input, .checkout-form textarea, .checkout-form select,
    .auth-form input {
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
      font-weight: 600; display: flex; flex-direction: column; gap: 0.6rem;
    }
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
    .my-order-card {
      border: 1px solid #e2e8f0; border-radius: 12px; padding: 1rem;
      margin-bottom: 0.9rem; background: #f8fafc; display: flex; flex-direction: column; gap: 0.5rem;
    }
    .my-order-top { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.4rem; }
    .status-pill {
      padding: 0.22rem 0.65rem; border-radius: 999px; font-size: 0.78rem; font-weight: 700;
    }
    .status-Confirmed { background: #dbeafe; color: #1d4ed8; }
    .status-Shipped { background: #fef3c7; color: #b45309; }
    .status-Delivered { background: #dcfce7; color: #15803d; }
    .status-Cancelled { background: #fee2e2; color: #b91c1c; }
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
        <p>Log in or create a free account to place your order and view your exact order details &amp; delivery status anytime.</p>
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

    function escapeHtml(str) {
      return String(str ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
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

      myOrdersList.innerHTML = orders.map(o => `
        <div class="my-order-card">
          <div class="my-order-top">
            <strong>${escapeHtml(o.order_code)}</strong>
            <span class="status-pill status-${escapeHtml(o.status)}">${escapeHtml(o.status)}</span>
          </div>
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
      `).join("");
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

      orderMsgEl.innerHTML = `
        <div>Order Confirmed! ID: ${escapeHtml(result.order_code)} | Total: ₹${result.total_amount}</div>
        <button type="button" class="view-orders-btn" id="viewJustPlacedBtn">View Order Details</button>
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
    .top { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 1rem; margin-bottom: 1.5rem; }
    .btn { background: #1e293b; color: #fff; padding: 0.55rem 1rem; border-radius: 8px; text-decoration: none; font-weight: 600; border: none; cursor: pointer; }
    .btn-red { background: #dc2626; }
    .order-card { background: #fff; border-radius: 12px; padding: 1.25rem; margin-bottom: 1rem; box-shadow: 0 2px 10px rgba(0,0,0,0.05); }
    .row { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem; margin-bottom: 0.6rem; }
    .items { background: #f8fafc; padding: 0.7rem; border-radius: 8px; margin: 0.6rem 0; font-size: 0.92rem; }
    select { padding: 0.4rem 0.6rem; border-radius: 6px; border: 1px solid #cbd5e1; }
    .save-btn { background: #16a34a; color: #fff; border: none; padding: 0.45rem 0.85rem; border-radius: 6px; cursor: pointer; font-weight: 600; }
  </style>
</head>
<body>
  <div class="top">
    <h1>📦 ToyBox Orders ({{ orders|length }})</h1>
    <div style="display:flex; gap:0.6rem;">
      <a href="/" class="btn">View Store</a>
      <a href="/admin/logout" class="btn btn-red">Logout</a>
    </div>
  </div>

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
      <form method="POST" action="/admin/status/{{ o.id }}" style="display:flex; align-items:center; gap:0.5rem;">
        <label>Status:</label>
        <select name="status">
          {% for st in ['Confirmed', 'Shipped', 'Delivered', 'Cancelled'] %}
            <option value="{{ st }}" {% if o.status == st %}selected{% endif %}>{{ st }}</option>
          {% endfor %}
        </select>
        <button type="submit" class="save-btn">Update</button>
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

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()
    return jsonify([dict(row) for row in rows])


@app.route("/api/auth/me", methods=["GET"])
def auth_me():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"user": None})
    with get_db() as conn:
        user = conn.execute(
            "SELECT id, name, email, phone FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if not user:
        session.pop("user_id", None)
        return jsonify({"user": None})
    return jsonify({"user": dict(user)})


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
    try:
        with get_db() as conn:
            cur = conn.execute(
                "INSERT INTO users (name, email, phone, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (name, email, phone, pw_hash, datetime.now().isoformat(timespec="seconds"))
            )
            user_id = cur.lastrowid
            conn.commit()
    except sqlite3.IntegrityError:
        return jsonify({"error": "An account with this email already exists. Try logging in."}), 409

    session["user_id"] = user_id
    return jsonify({"user": {"id": user_id, "name": name, "email": email, "phone": phone}}), 201


@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json() or {}
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    session["user_id"] = user["id"]
    return jsonify({
        "user": {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "phone": user["phone"]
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

    with get_db() as conn:
        total_amount = 0
        verified_items = []

        for item in items:
            product = conn.execute("SELECT * FROM products WHERE id = ?", (item["id"],)).fetchone()
            qty = int(item.get("qty", 0))
            if not product or qty <= 0:
                return jsonify({"error": "Invalid product in cart."}), 400
            if product["stock"] < qty:
                return jsonify({"error": f"Only {product['stock']} left in stock for {product['name']}."}), 400

            line_total = product["price"] * qty
            total_amount += line_total
            verified_items.append({
                "id": product["id"],
                "name": product["name"],
                "price": product["price"],
                "qty": qty
            })

        for item in verified_items:
            conn.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (item["qty"], item["id"]))

        order_code = f"TOY-{int(datetime.now().timestamp())}"
        conn.execute("""
            INSERT INTO orders (user_id, order_code, customer_name, phone, address, pincode, payment_method, items_json, total_amount, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            order_code,
            data["customer_name"].strip(),
            data["phone"].strip(),
            data["address"].strip(),
            data["pincode"].strip(),
            data["payment_method"].strip(),
            json.dumps(verified_items),
            total_amount,
            "Confirmed",
            datetime.now().isoformat(timespec="seconds")
        ))
        conn.commit()

    return jsonify({
        "message": "Order placed successfully!",
        "order_code": order_code,
        "total_amount": total_amount
    }), 201


@app.route("/api/my-orders", methods=["GET"])
def my_orders():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC", (user_id,)
        ).fetchall()

    orders = []
    for r in rows:
        order = dict(r)
        order["items"] = json.loads(order["items_json"])
        orders.append(order)
    return jsonify(orders)


@app.route("/api/orders", methods=["GET"])
def list_orders():
    if not session.get("is_admin"):
        return jsonify({"error": "Unauthorized"}), 401
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    return jsonify([dict(row) for row in rows])


@app.route("/admin")
def admin_panel():
    if not session.get("is_admin"):
        return render_template_string(ADMIN_LOGIN_HTML, error=None)

    with get_db() as conn:
        rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()

    orders = []
    for r in rows:
        order = dict(r)
        order["items"] = json.loads(order["items_json"])
        orders.append(order)

    return render_template_string(ADMIN_DASHBOARD_HTML, orders=orders)


@app.route("/admin/login", methods=["POST"])
def admin_login():
    password = request.form.get("password", "")
    if hmac.compare_digest(password, ADMIN_PASSWORD):
        session["is_admin"] = True
        return redirect(url_for("admin_panel"))
    return render_template_string(ADMIN_LOGIN_HTML, error="Wrong password. Try again."), 401


@app.route("/admin/status/<int:order_id>", methods=["POST"])
def update_order_status(order_id):
    if not session.get("is_admin"):
        return redirect(url_for("admin_panel"))
    new_status = request.form.get("status", "Confirmed")
    if new_status in {"Confirmed", "Shipped", "Delivered", "Cancelled"}:
        with get_db() as conn:
            conn.execute("UPDATE orders SET status = ? WHERE id = ?", (new_status, order_id))
            conn.commit()
    return redirect(url_for("admin_panel"))


@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    return redirect(url_for("admin_panel"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
