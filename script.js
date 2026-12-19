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
