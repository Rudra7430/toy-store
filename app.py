import json
import os
import sqlite3
from datetime import datetime
from flask import Flask, Response, jsonify, request

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "toystore.db")


def get_db():
    conn = sqlite3.connect(DB_NAME, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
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
      display: flex; align-items: center; justify-content: space-between; gap: 1rem;
      padding: 1rem 5%; background: #ffffff; box-shadow: 0 2px 10px rgba(0,0,0,0.06);
      position: sticky; top: 0; z-index: 10; flex-wrap: wrap;
    }
    .logo { font-size: 1.4rem; font-weight: 800; color: #ff5722; }
    #searchInput {
      flex: 1; min-width: 180px; max-width: 420px; padding: 0.6rem 1rem;
      border: 1px solid #cbd5e1; border-radius: 999px; outline: none;
    }
    .nav-actions { display: flex; align-items: center; gap: 0.75rem; }
    .orders-link { color: #475569; text-decoration: none; font-size: 0.9rem; font-weight: 600; }
    .orders-link:hover { color: #ff5722; }
    .cart-btn {
      background: #1e293b; color: #fff; border: none; padding: 0.65rem 1.2rem;
      border-radius: 999px; font-weight: 600; cursor: pointer;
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
      position: fixed; inset: 0; background: rgba(15, 23, 42, 0.5);
      display: flex; justify-content: flex-end; z-index: 20;
    }
    .hidden { display: none !important; }
    .drawer {
      width: 100%; max-width: 420px; background: #fff; height: 100%;
      padding: 1.5rem; overflow-y: auto; display: flex; flex-direction: column; gap: 1rem;
    }
    .drawer-header { display: flex; justify-content: space-between; align-items: center; }
    .icon-btn { background: none; border: none; font-size: 1.8rem; cursor: pointer; }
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
    .checkout-form { display: flex; flex-direction: column; gap: 0.7rem; }
    .checkout-form input, .checkout-form textarea, .checkout-form select {
      padding: 0.65rem; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 0.95rem;
    }
    .place-order-btn {
      background: #16a34a; color: #fff; border: none; padding: 0.85rem;
      border-radius: 8px; font-weight: 700; font-size: 1rem; cursor: pointer;
    }
    .order-message {
      padding: 0.9rem; border-radius: 8px; background: #dcfce7; color: #166534; font-weight: 600;
    }
  </style>
</head>
<body>
  <header class="navbar">
    <div class="logo">🧸 ToyBox</div>
    <input type="text" id="searchInput" placeholder="Search cars, STEM, plush..." />
    <div class="nav-actions">
      <a href="/api/orders" target="_blank" class="orders-link">Orders JSON</a>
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

  <div id="cartOverlay" class="overlay hidden">
    <div class="drawer">
      <div class="drawer-header">
        <h2>Your Cart</h2>
        <button id="closeCartBtn" class="icon-btn">&times;</button>
      </div>
      <div id="cartItems" class="cart-items"></div>
      <div class="cart-summary"><strong>Total: ₹<span id="cartTotal">0</span></strong></div>
      <form id="checkoutForm" class="checkout-form">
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

  <script>
    let products = [];
    let cart = JSON.parse(localStorage.getItem("toybox_cart") || "[]");
    let selectedAge = "all";

    const grid = document.getElementById("productGrid");
    const cartOverlay = document.getElementById("cartOverlay");
    const cartItemsEl = document.getElementById("cartItems");
    const cartTotalEl = document.getElementById("cartTotal");
    const cartCountEl = document.getElementById("cartCount");
    const orderMsgEl = document.getElementById("orderMessage");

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
          <div class="card-emoji">${p.emoji}</div>
          <span class="badge">${p.category} • Ages ${p.age_group}</span>
          <h3>${p.name}</h3>
          <p>${p.description}</p>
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
            <strong>${item.name}</strong><br />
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
    document.getElementById("closeCartBtn").addEventListener("click", () => {
      cartOverlay.classList.add("hidden");
    });

    document.getElementById("checkoutForm").addEventListener("submit", async (e) => {
      e.preventDefault();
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
        alert(result.error || "Could not place order.");
        return;
      }

      cart = [];
      saveCart();
      e.target.reset();
      loadProducts();
      orderMsgEl.textContent = `Order Confirmed! ID: ${result.order_code} | Total: ₹${result.total_amount}`;
      orderMsgEl.classList.remove("hidden");
    });

    loadProducts();
    renderCart();
  </script>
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


@app.route("/api/orders", methods=["POST"])
def create_order():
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
            INSERT INTO orders (order_code, customer_name, phone, address, pincode, payment_method, items_json, total_amount, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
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


@app.route("/api/orders", methods=["GET"])
def list_orders():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    return jsonify([dict(row) for row in rows])


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
