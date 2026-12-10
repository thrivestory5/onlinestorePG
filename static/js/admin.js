const rp = (n) => "Rp " + Number(n || 0).toLocaleString("id-ID");

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.error || "Terjadi kesalahan.");
    err.status = res.status;
    throw err;
  }
  return data;
}

function switchAdminTab(tab) {
  document.getElementById("tabOrders").style.display = tab === "orders" ? "block" : "none";
  document.getElementById("tabProducts").style.display = tab === "products" ? "block" : "none";
  document.getElementById("tabCustomers").style.display = tab === "customers" ? "block" : "none";

  document.getElementById("tabBtnOrders").classList.toggle("active", tab === "orders");
  document.getElementById("tabBtnProducts").classList.toggle("active", tab === "products");
  document.getElementById("tabBtnCustomers").classList.toggle("active", tab === "customers");
}

async function submitAdminLogin(e) {
  e.preventDefault();
  const alertEl = document.getElementById("adminLoginAlert");
  alertEl.innerHTML = "";
  try {
    await api("/api/admin/login", {
      method: "POST",
      body: JSON.stringify({
        username: document.getElementById("adminUser").value.trim(),
        password: document.getElementById("adminPass").value,
      }),
    });
    await checkAdminSession();
  } catch (err) {
    alertEl.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
  }
}

async function adminLogout() {
  await api("/api/admin/logout", { method: "POST" });
  document.getElementById("adminLoginWrap").style.display = "block";
  document.getElementById("adminDashboardWrap").style.display = "none";
  document.getElementById("btnAdminLogout").style.display = "none";
}

async function loadStats() {
  const res = await api("/api/admin/dashboard");
  const s = res.stats;
  document.getElementById("statsGrid").innerHTML = `
    <div class="stat-card">
      <div class="stat-label">Total Pesanan</div>
      <div class="stat-val">${s.total_orders}</div>
    </div>
    <div class="stat-card">
      <div class="stat-label">Konfirmasi PG (Baru)</div>
      <div class="stat-val" style="color:var(--accent);">${s.awaiting_admin_confirm}</div>
    </div>
    <div class="stat-card">
      <div class="stat-label">Pendapatan Terbayar</div>
      <div class="stat-val" style="color:var(--success);">${rp(s.total_revenue)}</div>
    </div>
    <div class="stat-card">
      <div class="stat-label">Total Member</div>
      <div class="stat-val">${s.total_customers}</div>
    </div>
  `;
}

function badgeClass(status) {
  if (status === "PAID" || status === "SELESAI" || status === "DIKONFIRMASI_PG") return "status-paid";
  if (status === "DIBATALKAN" || status === "MISMATCH") return "status-danger";
  if (status === "DIPROSES_ADMIN" || status === "DIKIRIM") return "status-info";
  return "status-pending";
}

async function loadAdminOrders() {
  const q = document.getElementById("adminOrderSearch").value.trim();
  const status = document.getElementById("adminOrderStatusFilter").value;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (status) params.set("status", status);

  const res = await api("/api/admin/orders?" + params.toString());
  const tbody = document.getElementById("adminOrdersBody");
  const mobileWrap = document.getElementById("adminOrdersMobile");
  if (!res.orders.length) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding:24px; color:var(--text-muted);">Belum ada pesanan.</td></tr>`;
    mobileWrap.innerHTML = `<div class="admin-card" style="text-align:center; color:var(--text-muted);">Belum ada pesanan.</div>`;
    return;
  }

  const statusOptions = (cur) => `
    <option value="DIKONFIRMASI_PG" ${cur === "DIKONFIRMASI_PG" ? "selected" : ""}>DIKONFIRMASI_PG</option>
    <option value="DIPROSES_ADMIN" ${cur === "DIPROSES_ADMIN" ? "selected" : ""}>DIPROSES_ADMIN</option>
    <option value="DIKIRIM" ${cur === "DIKIRIM" ? "selected" : ""}>DIKIRIM</option>
    <option value="SELESAI" ${cur === "SELESAI" ? "selected" : ""}>SELESAI</option>
    <option value="DIBATALKAN" ${cur === "DIBATALKAN" ? "selected" : ""}>DIBATALKAN</option>
  `;

  mobileWrap.innerHTML = res.orders
    .map((o) => {
      const tx = o.payment_transaction;
      const itemsHtml = o.items
        .map((it) => `<div>• ${escapeHtml(it.product_name)} ×${it.quantity} (${rp(it.line_total)})</div>`)
        .join("");
      return `
      <article class="admin-card">
        <div class="admin-card-head">
          <div>
            <strong>${escapeHtml(o.order_number)}</strong>
            <div style="font-size:0.78rem; color:var(--text-muted);">${new Date(o.created_at).toLocaleString("id-ID")}</div>
          </div>
          <span class="status-badge ${badgeClass(o.order_status)}">${escapeHtml(o.order_status)}</span>
        </div>
        <div style="font-size:0.88rem;">
          <strong>${escapeHtml(o.customer_name)}</strong>
          <span style="font-family:monospace; font-size:0.78rem; background:var(--surface-alt); padding:2px 6px; border-radius:6px; margin-left:4px;">
            ${escapeHtml(o.member_code)}
          </span>
          <div style="color:var(--text-muted); font-size:0.82rem;">WA: ${escapeHtml(o.customer_whatsapp)}</div>
          <div style="color:var(--text-muted); font-size:0.82rem;">${escapeHtml(o.shipping_address)}</div>
        </div>
        <div style="font-size:0.86rem; background:var(--surface-alt); padding:10px; border-radius:10px;">
          ${itemsHtml}
        </div>
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;">
          <strong style="font-size:1.05rem; color:var(--primary);">${rp(o.total_amount)}</strong>
          ${
            tx
              ? `<span class="status-badge ${badgeClass(o.payment_status)}">PG: ${escapeHtml(o.payment_status)} (${rp(tx.paid_amount)})</span>`
              : `<span class="status-badge status-pending">${escapeHtml(o.payment_method)}</span>`
          }
        </div>
        <div class="admin-card-actions">
          <select id="stm-${o.id}" class="form-control">${statusOptions(o.order_status)}</select>
          <button class="btn btn-primary btn-block" onclick="confirmOrderStatus(${o.id}, 'stm-${o.id}')">Simpan Status Pesanan</button>
        </div>
      </article>
      `;
    })
    .join("");

  tbody.innerHTML = res.orders
    .map((o) => {
      const tx = o.payment_transaction;
      const itemsHtml = o.items
        .map((it) => `<div>• ${escapeHtml(it.product_name)} ×${it.quantity} (${rp(it.line_total)})</div>`)
        .join("");

      return `
      <tr>
        <td>
          <strong>${escapeHtml(o.order_number)}</strong><br/>
          <small style="color:var(--text-muted);">${new Date(o.created_at).toLocaleString("id-ID")}</small>
        </td>
        <td>
          <strong>${escapeHtml(o.customer_name)}</strong><br/>
          <span style="font-family:monospace; font-size:0.78rem; background:var(--surface-alt); padding:2px 6px; border-radius:6px;">
            Member: ${escapeHtml(o.member_code)}
          </span><br/>
          <small>${escapeHtml(o.customer_whatsapp)}</small><br/>
          <small style="color:var(--text-muted);">${escapeHtml(o.shipping_address)}</small>
        </td>
        <td>${itemsHtml}</td>
        <td>
          <strong>${rp(o.total_amount)}</strong><br/>
          <small>Metode: ${escapeHtml(o.payment_method)}</small><br/>
          ${
            tx
              ? `<small style="font-family:monospace;">Ref: ${escapeHtml(tx.gateway_ref)}</small><br/>
                 <span class="status-badge ${badgeClass(o.payment_status)}">PG: ${escapeHtml(o.payment_status)} (${rp(tx.paid_amount)})</span>`
              : ""
          }
        </td>
        <td>
          <span class="status-badge ${badgeClass(o.order_status)}">${escapeHtml(o.order_status)}</span>
          ${o.admin_note ? `<div style="font-size:0.76rem; color:var(--text-muted); margin-top:4px;">Catatan: ${escapeHtml(o.admin_note)}</div>` : ""}
        </td>
        <td>
          <div style="display:flex; flex-direction:column; gap:6px; min-width:165px;">
            <select id="st-${o.id}" class="form-control" style="min-height:36px; padding:4px 8px; font-size:0.84rem;">
              ${statusOptions(o.order_status)}
            </select>
            <button class="btn btn-primary btn-sm" onclick="confirmOrderStatus(${o.id}, 'st-${o.id}')">Simpan Status</button>
          </div>
        </td>
      </tr>
      `;
    })
    .join("");
}

async function confirmOrderStatus(orderId, selectId = null) {
  const el = document.getElementById(selectId || `st-${orderId}`);
  const status = el.value;
  await api("/api/admin/orders/confirm", {
    method: "POST",
    body: JSON.stringify({ order_id: orderId, order_status: status }),
  });
  showToast("Status pesanan diperbarui.");
  await refreshAllAdmin();
}

async function loadAdminProducts() {
  const res = await api("/api/admin/products");
  const tbody = document.getElementById("adminProductsBody");
  const mobileWrap = document.getElementById("adminProductsMobile");

  mobileWrap.innerHTML = res.products
    .map(
      (p) => `
      <article class="admin-card">
        <div class="admin-card-head">
          <div style="display:flex; align-items:center; gap:10px;">
            <img src="${escapeHtml(p.image_url)}" alt="${escapeHtml(p.name)}" style="width:56px; height:44px; object-fit:cover; border-radius:8px; border:1px solid var(--border); flex-shrink:0;" />
            <div>
              <strong>${escapeHtml(p.name)}</strong>
              <div style="font-size:0.8rem; color:var(--text-muted);">${escapeHtml(p.category)} • ${p.weight_gram}g</div>
            </div>
          </div>
          <span class="status-badge ${p.is_active ? "status-paid" : "status-danger"}">${p.is_active ? "Aktif" : "Nonaktif"}</span>
        </div>
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <div>
            <div style="font-size:1.05rem; font-weight:800; color:var(--primary);">${rp(p.price)}</div>
            <div style="font-size:0.82rem; color:var(--text-muted);">Stok: ${p.stock}</div>
          </div>
          <button class="btn btn-outline" onclick='openProductModal(${JSON.stringify(p)})'>Edit Produk</button>
        </div>
      </article>
    `
    )
    .join("");

  tbody.innerHTML = res.products
    .map(
      (p) => `
      <tr>
        <td>
          <img src="${escapeHtml(p.image_url)}" alt="${escapeHtml(p.name)}" style="width:64px; height:48px; object-fit:cover; border-radius:8px; border:1px solid var(--border); display:block;" />
        </td>
        <td><strong>${escapeHtml(p.name)}</strong></td>
        <td>${escapeHtml(p.category)}</td>
        <td>${p.weight_gram}g</td>
        <td><strong>${rp(p.price)}</strong></td>
        <td>${p.stock}</td>
        <td><span class="status-badge ${p.is_active ? "status-paid" : "status-danger"}">${p.is_active ? "Aktif" : "Nonaktif"}</span></td>
        <td>
          <button class="btn btn-outline btn-sm" onclick='openProductModal(${JSON.stringify(p)})'>Edit</button>
        </td>
      </tr>
    `
    )
    .join("");
}

function openProductModal(p = null) {
  document.getElementById("prodId").value = p ? p.id : "";
  document.getElementById("prodName").value = p ? p.name : "";
  document.getElementById("prodCategory").value = p ? p.category : "Presto";
  document.getElementById("prodWeight").value = p ? p.weight_gram : 400;
  document.getElementById("prodPrice").value = p ? p.price : 40000;
  document.getElementById("prodStock").value = p ? p.stock : 25;
  document.getElementById("prodDesc").value = p ? p.description : "";
  const imgUrl = p && p.image_url ? p.image_url : "/images/bandeng-presto.jpg";
  document.getElementById("prodImageUrl").value = imgUrl;
  document.getElementById("prodImgPreview").src = imgUrl;
  document.getElementById("prodImgFile").value = "";
  document.getElementById("prodUploadStatus").textContent = "Pilih foto untuk upload otomatis ke Vercel Storage.";
  document.getElementById("prodModalTitle").textContent = p ? "Edit Produk & Harga DB" : "Tambah Produk Baru";
  document.getElementById("productOverlay").classList.add("open");
}

async function uploadProductImage(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  const statusEl = document.getElementById("prodUploadStatus");
  statusEl.textContent = "Mengunggah gambar ke Vercel...";
  try {
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error("Gagal membaca file gambar."));
      reader.readAsDataURL(file);
    });
    const res = await api("/api/admin/upload-image", {
      method: "POST",
      body: JSON.stringify({
        filename: file.name,
        content_type: file.type || "image/jpeg",
        data_base64: dataUrl,
      }),
    });
    document.getElementById("prodImageUrl").value = res.url;
    document.getElementById("prodImgPreview").src = res.url;
    statusEl.textContent = `Berhasil tersimpan (${res.storage === "vercel-blob" ? "Vercel Blob CDN" : "Lokal"})`;
    showToast("Gambar berhasil diupload!");
  } catch (err) {
    statusEl.textContent = err.message;
    showToast(err.message);
  }
}

async function saveProduct(e) {
  e.preventDefault();
  const pid = document.getElementById("prodId").value;
  await api("/api/admin/products", {
    method: "POST",
    body: JSON.stringify({
      id: pid ? Number(pid) : null,
      name: document.getElementById("prodName").value.trim(),
      category: document.getElementById("prodCategory").value.trim(),
      weight_gram: Number(document.getElementById("prodWeight").value),
      price: Number(document.getElementById("prodPrice").value),
      stock: Number(document.getElementById("prodStock").value),
      description: document.getElementById("prodDesc").value.trim(),
      image_url: document.getElementById("prodImageUrl").value.trim() || "/images/bandeng-presto.jpg",
      is_active: true,
    }),
  });
  document.getElementById("productOverlay").classList.remove("open");
  showToast("Produk & harga database berhasil disimpan.");
  await loadAdminProducts();
}

async function loadAdminCustomers() {
  const res = await api("/api/admin/customers");
  const tbody = document.getElementById("adminCustomersBody");
  const mobileWrap = document.getElementById("adminCustomersMobile");
  if (!res.customers.length) {
    tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding:24px; color:var(--text-muted);">Belum ada member terdaftar.</td></tr>`;
    mobileWrap.innerHTML = `<div class="admin-card" style="text-align:center; color:var(--text-muted);">Belum ada member terdaftar.</div>`;
    return;
  }

  mobileWrap.innerHTML = res.customers
    .map(
      (c) => `
      <article class="admin-card">
        <div class="admin-card-head">
          <div>
            <strong>${escapeHtml(c.full_name)}</strong>
            <div style="font-size:0.8rem; color:var(--text-muted);">${escapeHtml(c.email)}</div>
          </div>
          <span style="font-family:monospace; font-weight:800; color:var(--primary); background:var(--surface-alt); padding:4px 8px; border-radius:8px;">
            ${escapeHtml(c.member_code)}
          </span>
        </div>
        <div style="font-size:0.84rem; color:var(--text-muted);">
          <div>WA: ${escapeHtml(c.whatsapp)}</div>
          <div>${escapeHtml(c.address)}</div>
        </div>
        <div style="display:flex; justify-content:space-between; font-size:0.88rem; padding-top:6px; border-top:1px solid var(--border);">
          <span>Order: <strong>${c.order_count}</strong></span>
          <span>Total Belanja: <strong style="color:var(--primary);">${rp(c.total_spent)}</strong></span>
        </div>
      </article>
    `
    )
    .join("");

  tbody.innerHTML = res.customers
    .map(
      (c) => `
      <tr>
        <td><strong style="font-family:monospace; color:var(--primary);">${escapeHtml(c.member_code)}</strong></td>
        <td><strong>${escapeHtml(c.full_name)}</strong></td>
        <td>${escapeHtml(c.email)}<br/><small>${escapeHtml(c.whatsapp)}</small></td>
        <td><small>${escapeHtml(c.address)}</small></td>
        <td>${c.order_count}</td>
        <td><strong>${rp(c.total_spent)}</strong></td>
      </tr>
    `
    )
    .join("");
}

async function refreshAllAdmin() {
  await Promise.all([loadStats(), loadAdminOrders(), loadAdminProducts(), loadAdminCustomers()]);
}

async function checkAdminSession() {
  try {
    await api("/api/admin/me");
  } catch {
    document.getElementById("adminLoginWrap").style.display = "block";
    document.getElementById("adminDashboardWrap").style.display = "none";
    document.getElementById("btnAdminLogout").style.display = "none";
    return;
  }
  document.getElementById("adminLoginWrap").style.display = "none";
  document.getElementById("adminDashboardWrap").style.display = "block";
  document.getElementById("btnAdminLogout").style.display = "inline-flex";
  try {
    await refreshAllAdmin();
  } catch (err) {
    showToast(err.message || "Gagal memuat sebagian data admin.");
  }
}

checkAdminSession();
