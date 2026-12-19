import json
import os
import sqlite3
from datetime import datetime
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "toystore.db")


def get_db():
    conn = sqlite3.connect(DB_NAME)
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


# Initialize database automatically on startup (works locally and on Gunicorn/Render)
init_db()


@app.route("/")
def home():
    return render_template("index.html")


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
