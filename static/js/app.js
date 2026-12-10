const state = {
  products: [],
  categories: ["Semua"],
  selectedCategory: "Semua",
  searchQuery: "",
  paymentChannels: {},
  customer: null,
  cart: JSON.parse(localStorage.getItem("bandeng_cart") || "{}"), // { productId: qty }
  complaintWa: "085780137039",
};

const rp = (n) => "Rp " + Number(n || 0).toLocaleString("id-ID");

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.error || "Terjadi kesalahan.");
    err.data = data;
    err.status = res.status;
    throw err;
  }
  return data;
}

function saveCart() {
  localStorage.setItem("bandeng_cart", JSON.stringify(state.cart));
  updateCartUI();
}

function getCartItems() {
  const items = [];
  for (const [pidStr, qty] of Object.entries(state.cart)) {
    const pid = Number(pidStr);
    const prod = state.products.find((p) => p.id === pid);
    if (prod && qty > 0) {
      items.push({ product: prod, quantity: qty, lineTotal: prod.price * qty });
    }
  }
  return items;
}

function updateCartUI() {
  const items = getCartItems();
  const totalQty = items.reduce((s, it) => s + it.quantity, 0);
  const subtotal = items.reduce((s, it) => s + it.lineTotal, 0);

  document.getElementById("navCartCount").textContent = totalQty;
  const bar = document.getElementById("mobileBottomBar");
  if (totalQty > 0) {
    bar.style.display = "flex";
    document.getElementById("mobileBarItems").textContent = `${totalQty} item di keranjang`;
    document.getElementById("mobileBarTotal").textContent = rp(subtotal);
  } else {
    bar.style.display = "none";
  }
}

function changeQty(productId, delta) {
  const prod = state.products.find((p) => p.id === productId);
  if (!prod) return;
  const cur = Number(state.cart[productId] || 0);
  const next = Math.max(0, Math.min(prod.stock, cur + delta));
  if (next === 0) {
    delete state.cart[productId];
  } else {
    state.cart[productId] = next;
  }
  saveCart();
  renderProducts();
  if (document.getElementById("cartOverlay").classList.contains("open")) {
    renderCartModal();
  }
}

function renderCategories() {
  const wrap = document.getElementById("categoryChips");
  wrap.innerHTML = state.categories
    .map(
      (cat) => `
      <button class="chip ${cat === state.selectedCategory ? "active" : ""}" onclick="selectCategory('${escapeHtml(cat)}')">
        ${escapeHtml(cat)}
      </button>
    `
    )
    .join("");
}

function selectCategory(cat) {
  state.selectedCategory = cat;
  renderCategories();
  renderProducts();
}

function onFilterChange() {
  state.searchQuery = document.getElementById("searchInput").value.trim().toLowerCase();
  renderProducts();
}

function renderProducts() {
  const grid = document.getElementById("productGrid");
  const filtered = state.products.filter((p) => {
    const matchCat = state.selectedCategory === "Semua" || p.category === state.selectedCategory;
    const matchQ =
      !state.searchQuery ||
      p.name.toLowerCase().includes(state.searchQuery) ||
      p.description.toLowerCase().includes(state.searchQuery);
    return matchCat && matchQ;
  });

  if (filtered.length === 0) {
    grid.innerHTML = `<div style="grid-column:1/-1; text-align:center; padding:40px; color:var(--text-muted);">Produk tidak ditemukan.</div>`;
    return;
  }

  grid.innerHTML = filtered
    .map((p) => {
      const qty = Number(state.cart[p.id] || 0);
      return `
      <article class="product-card">
        <div class="product-img-wrap">
          <img src="${escapeHtml(p.image_url)}" alt="${escapeHtml(p.name)}" loading="lazy" />
          <span class="product-cat">${escapeHtml(p.category)}</span>
        </div>
        <div class="product-body">
          <h3 class="product-title">${escapeHtml(p.name)}</h3>
          <p class="product-desc">${escapeHtml(p.description)}</p>
          <div class="product-meta">
            <span>Berat: ${p.weight_gram}g</span>
            <span>Stok: ${p.stock}</span>
          </div>
          <div class="product-footer">
            <span class="price">${rp(p.price)}</span>
            ${
              qty > 0
                ? `<div class="qty-stepper">
                    <button type="button" onclick="changeQty(${p.id}, -1)">−</button>
                    <span>${qty}</span>
                    <button type="button" onclick="changeQty(${p.id}, 1)">+</button>
                  </div>`
                : `<button type="button" class="btn btn-primary btn-sm" ${p.stock <= 0 ? "disabled" : ""} onclick="changeQty(${p.id}, 1)">
                    ${p.stock <= 0 ? "Habis" : "+ Keranjang"}
                  </button>`
            }
          </div>
        </div>
      </article>
      `;
    })
    .join("");
}

function updateAuthUI() {
  const btnAuth = document.getElementById("btnAuthNav");
  const btnOrders = document.getElementById("btnOrdersNav");
  const banner = document.getElementById("memberBanner");
  const waBtn = document.getElementById("waComplaintBtn");

  if (state.customer) {
    btnAuth.textContent = `Member: ${state.customer.member_code}`;
    btnOrders.style.display = "inline-flex";
    banner.style.display = "block";
    document.getElementById("bannerName").textContent = state.customer.full_name;
    document.getElementById("bannerContact").textContent = `${state.customer.email} • ${state.customer.whatsapp}`;
    document.getElementById("bannerCode").textContent = state.customer.member_code;

    const msg = encodeURIComponent(
      `Halo Admin Bandeng Nusantara, saya ${state.customer.full_name} (Kode Member: ${state.customer.member_code}) ingin menyampaikan aduan/pertanyaan:`
    );
    waBtn.href = `https://wa.me/6285780137039?text=${msg}`;
  } else {
    btnAuth.textContent = "Masuk / Daftar";
    btnOrders.style.display = "none";
    banner.style.display = "none";
    waBtn.href = `https://wa.me/6285780137039?text=${encodeURIComponent("Halo Admin Bandeng Nusantara, saya ingin menyampaikan aduan/pertanyaan:")}`;
  }
}

function openModal(id) {
  document.getElementById(id).classList.add("open");
}

function closeModal(id) {
  document.getElementById(id).classList.remove("open");
}

function closeOverlayOnBackdrop(e, id) {
  if (e.target.id === id) closeModal(id);
}

function openAuthModal(tab = "login") {
  document.getElementById("authAlert").innerHTML = "";
  if (state.customer) {
    document.getElementById("authModalTitle").textContent = "Profil & Kartu Member";
    document.getElementById("authFormsWrap").style.display = "none";
    document.getElementById("profileWrap").style.display = "block";
    document.getElementById("profName").textContent = state.customer.full_name;
    document.getElementById("profCode").textContent = state.customer.member_code;
    document.getElementById("profEmail").textContent = state.customer.email;
    document.getElementById("profWa").textContent = state.customer.whatsapp;
    document.getElementById("profAddress").textContent = state.customer.address;
  } else {
    document.getElementById("authModalTitle").textContent = "Masuk atau Daftar Member";
    document.getElementById("authFormsWrap").style.display = "block";
    document.getElementById("profileWrap").style.display = "none";
    switchAuthTab(tab);
  }
  openModal("authOverlay");
}

function switchAuthTab(tab) {
  const isLogin = tab === "login";
  document.getElementById("tabLoginBtn").classList.toggle("active", isLogin);
  document.getElementById("tabRegisterBtn").classList.toggle("active", !isLogin);
  document.getElementById("loginForm").style.display = isLogin ? "block" : "none";
  document.getElementById("registerForm").style.display = isLogin ? "none" : "block";
}

async function submitLogin(e) {
  e.preventDefault();
  const alertEl = document.getElementById("authAlert");
  alertEl.innerHTML = "";
  try {
    const res = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        identifier: document.getElementById("loginIdentifier").value.trim(),
        password: document.getElementById("loginPassword").value,
      }),
    });
    state.customer = res.customer;
    updateAuthUI();
    closeModal("authOverlay");
    showToast(`Selamat datang kembali, ${res.customer.full_name}!`);
  } catch (err) {
    alertEl.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function submitRegister(e) {
  e.preventDefault();
  const alertEl = document.getElementById("authAlert");
  alertEl.innerHTML = "";
  try {
    const res = await api("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({
        full_name: document.getElementById("regName").value.trim(),
        whatsapp: document.getElementById("regWa").value.trim(),
        email: document.getElementById("regEmail").value.trim(),
        address: document.getElementById("regAddress").value.trim(),
        password: document.getElementById("regPassword").value,
      }),
    });
    state.customer = res.customer;
    updateAuthUI();
    openAuthModal(); // Show generated member card immediately!
    document.getElementById("authAlert").innerHTML = `<div class="alert alert-success">Pendaftaran berhasil! Simpan Kode Member Anda: <strong>${escapeHtml(res.customer.member_code)}</strong></div>`;
  } catch (err) {
    alertEl.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function logoutCustomer() {
  await api("/api/auth/logout", { method: "POST" });
  state.customer = null;
  updateAuthUI();
  closeModal("authOverlay");
  showToast("Anda telah keluar.");
}

function openCartModal() {
  document.getElementById("cartAlert").innerHTML = "";
  renderCartModal();
  openModal("cartOverlay");
}

function renderCartModal() {
  const items = getCartItems();
  const wrap = document.getElementById("cartItemsWrap");
  const coSec = document.getElementById("checkoutSection");

  if (items.length === 0) {
    wrap.innerHTML = `<div style="text-align:center; padding:28px 10px; color:var(--text-muted);">Keranjang Anda masih kosong. Yuk pilih olahan bandeng favorit!</div>`;
    coSec.style.display = "none";
    return;
  }

  wrap.innerHTML = items
    .map(
      (it) => `
      <div style="display:flex; align-items:center; justify-content:space-between; gap:10px; padding:10px 0; border-bottom:1px solid var(--border);">
        <div style="flex:1;">
          <div style="font-weight:700; font-size:0.95rem;">${escapeHtml(it.product.name)}</div>
          <div style="font-size:0.82rem; color:var(--text-muted);">${rp(it.product.price)} × ${it.quantity}</div>
        </div>
        <div class="qty-stepper">
          <button type="button" onclick="changeQty(${it.product.id}, -1)">−</button>
          <span>${it.quantity}</span>
          <button type="button" onclick="changeQty(${it.product.id}, 1)">+</button>
        </div>
        <div style="font-weight:700; min-width:86px; text-align:right;">${rp(it.lineTotal)}</div>
      </div>
    `
    )
    .join("");

  const subtotal = items.reduce((s, it) => s + it.lineTotal, 0);
  const shipping = subtotal >= 150000 ? 0 : 15000;
  const total = subtotal + shipping;

  document.getElementById("coSubtotal").textContent = rp(subtotal);
  document.getElementById("coShipping").textContent = shipping === 0 ? "GRATIS" : rp(shipping);
  document.getElementById("coTotal").textContent = rp(total);
  coSec.style.display = "block";

  if (state.customer) {
    document.getElementById("coAuthPrompt").style.display = "none";
    document.getElementById("checkoutForm").style.display = "block";
    const addrEl = document.getElementById("coAddress");
    if (!addrEl.value) addrEl.value = state.customer.address;

    const sel = document.getElementById("coPaymentChannel");
    sel.innerHTML = Object.entries(state.paymentChannels)
      .map(([k, v]) => `<option value="${k}">${escapeHtml(v.label)}</option>`)
      .join("");
  } else {
    document.getElementById("coAuthPrompt").style.display = "block";
    document.getElementById("checkoutForm").style.display = "none";
  }
}

async function submitCheckout(e) {
  e.preventDefault();
  const alertEl = document.getElementById("cartAlert");
  alertEl.innerHTML = "";
  const items = getCartItems();
  if (items.length === 0) return;

  const subtotal = items.reduce((s, it) => s + it.lineTotal, 0);
  const shipping = subtotal >= 150000 ? 0 : 15000;
  const clientTotal = subtotal + shipping;

  try {
    const res = await api("/api/orders", {
      method: "POST",
      body: JSON.stringify({
        items: items.map((it) => ({ product_id: it.product.id, quantity: it.quantity })),
        client_total: clientTotal,
        shipping_address: document.getElementById("coAddress").value.trim(),
        payment_channel: document.getElementById("coPaymentChannel").value,
        notes: document.getElementById("coNotes").value.trim(),
      }),
    });

    state.cart = {};
    saveCart();
    renderProducts();
    closeModal("cartOverlay");
    openPaymentGatewayModal(res.order, res.payment_gateway);
  } catch (err) {
    alertEl.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
}

function openPaymentGatewayModal(order, pg) {
  const el = document.getElementById("pgContent");
  el.innerHTML = `
    <div id="pgAlert"></div>
    <div class="alert alert-info">
      <strong>Verifikasi Harga Database Aktif:</strong> Nominal tagihan dikunci sesuai harga barang di database (<strong>${rp(pg.expected_amount)}</strong>).
    </div>
    <div class="summary-box">
      <div class="summary-row"><span>No. Pesanan</span><strong>${escapeHtml(order.order_number)}</strong></div>
      <div class="summary-row"><span>Ref Payment Gateway</span><strong style="font-family:monospace;">${escapeHtml(pg.gateway_ref)}</strong></div>
      <div class="summary-row"><span>Metode</span><strong>${escapeHtml(pg.channel_label)}</strong></div>
      <div class="summary-row"><span>No. VA / Kode Bayar</span><strong style="font-family:monospace; color:var(--primary);">${escapeHtml(pg.virtual_account)}</strong></div>
      <div class="summary-row total"><span>Total Wajib Dibayar</span><span>${rp(pg.expected_amount)}</span></div>
    </div>

    <div class="form-group">
      <label>Nominal Pembayaran (Simulasi Payment Gateway)</label>
      <input id="pgPaidInput" class="form-control" type="number" value="${pg.expected_amount}" />
      <small style="color:var(--text-muted); display:block; margin-top:4px;">
        Server akan memastikan nominal bayar sama persis dengan total pesanan di database (${rp(pg.expected_amount)}).
      </small>
    </div>

    <button id="pgPayBtn" class="btn btn-accent btn-block" onclick="confirmGatewayPayment('${escapeHtml(pg.gateway_ref)}', '${escapeHtml(pg.signature)}')">
      Bayar &amp; Konfirmasi Sekarang
    </button>
  `;
  openModal("pgOverlay");
}

async function confirmGatewayPayment(gatewayRef, signature) {
  const alertEl = document.getElementById("pgAlert");
  alertEl.innerHTML = "";
  const paidAmount = Number(document.getElementById("pgPaidInput").value || 0);
  try {
    const res = await api("/api/payment/gateway/callback", {
      method: "POST",
      body: JSON.stringify({
        gateway_ref: gatewayRef,
        paid_amount: paidAmount,
        payment_status: "PAID",
        signature,
      }),
    });
    document.getElementById("pgContent").innerHTML = `
      <div class="alert alert-success">
        <strong>Pembayaran Berhasil &amp; Terverifikasi!</strong><br/>
        ${escapeHtml(res.message)}
      </div>
      <div class="summary-box">
        <div class="summary-row"><span>No. Pesanan</span><strong>${escapeHtml(res.detail.order_number)}</strong></div>
        <div class="summary-row"><span>Nominal Terbayar</span><strong>${rp(res.detail.paid_amount)}</strong></div>
        <div class="summary-row"><span>Status</span><span class="status-badge status-paid">LUNAS • MASUK ADMIN PANEL</span></div>
      </div>
      <button class="btn btn-primary btn-block" onclick="closeModal('pgOverlay'); openOrdersModal();">Lihat Status Pesanan</button>
    `;
    await loadCatalog();
  } catch (err) {
    alertEl.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function openOrdersModal() {
  openModal("ordersOverlay");
  const wrap = document.getElementById("ordersContent");
  wrap.innerHTML = "Memuat riwayat pesanan...";
  try {
    const res = await api("/api/my-orders");
    if (!res.orders || res.orders.length === 0) {
      wrap.innerHTML = `<div style="text-align:center; padding:24px; color:var(--text-muted);">Belum ada pesanan.</div>`;
      return;
    }
    wrap.innerHTML = res.orders
      .map((o) => {
        const tx = o.payment_transaction;
        const canPay = o.payment_status !== "PAID" && tx;
        return `
        <div style="border:1px solid var(--border); border-radius:14px; padding:14px; margin-bottom:12px;">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px;">
            <strong style="font-size:0.95rem;">${escapeHtml(o.order_number)}</strong>
            <span class="status-badge ${o.payment_status === "PAID" ? "status-paid" : "status-pending"}">${escapeHtml(o.order_status)}</span>
          </div>
          <div style="font-size:0.84rem; color:var(--text-muted); margin-bottom:8px;">
            ${o.items.map((it) => `${escapeHtml(it.product_name)} ×${it.quantity}`).join(", ")}
          </div>
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <strong>Total: ${rp(o.total_amount)}</strong>
            ${
              canPay
                ? `<button class="btn btn-accent btn-sm" onclick='closeModal("ordersOverlay"); openPaymentGatewayModal(${JSON.stringify(o)}, ${JSON.stringify({
                    gateway_ref: tx.gateway_ref,
                    channel_label: o.payment_method,
                    virtual_account: tx.gateway_ref,
                    expected_amount: o.total_amount,
                    signature: "",
                  })})'>Bayar Sekarang</button>`
                : `<span style="font-size:0.8rem; color:var(--success); font-weight:700;">Pembayaran: ${escapeHtml(o.payment_status)}</span>`
            }
          </div>
        </div>
        `;
      })
      .join("");
  } catch (err) {
    wrap.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function loadCatalog() {
  const data = await api("/api/products");
  state.products = data.products || [];
  state.categories = data.categories || ["Semua"];
  state.paymentChannels = data.payment_channels || {};
  renderCategories();
  renderProducts();
  updateCartUI();
}

async function init() {
  try {
    const [_, me] = await Promise.all([loadCatalog(), api("/api/auth/me")]);
    state.customer = me.customer;
    updateAuthUI();
  } catch (err) {
    console.error(err);
  }
}

init();
