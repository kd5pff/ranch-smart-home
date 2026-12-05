(() => {
  const FAMILY = ["Parent 1", "Parent 2", "Kid 1", "Kid 2"];
  const pendingList = document.getElementById("pending-list");
  const cartList = document.getElementById("cart-list");
  const pendingEmpty = document.getElementById("pending-empty");
  const cartEmpty = document.getElementById("cart-empty");
  const pendingCount = document.getElementById("pending-count");
  const cartCount = document.getElementById("cart-count");
  const favoritesBox = document.getElementById("favorites");
  const whoChips = document.getElementById("who-chips");
  const whoOther = document.getElementById("who-other");
  const qtyInput = document.getElementById("qty-input");
  const statusEl = document.getElementById("status");
  const editDialog = document.getElementById("edit-dialog");
  const settingsDialog = document.getElementById("settings-dialog");
  const favEditList = document.getElementById("fav-edit-list");
  const editForm = document.getElementById("edit-form");

  let items = [];
  let favorites = [];
  let editingId = null;
  let selectedWho = localStorage.getItem("walmart-who") || "Parent 1";

  function setStatus(message, isError) {
    statusEl.textContent = message || "";
    statusEl.classList.toggle("error", Boolean(isError));
  }

  async function api(method, path, body) {
    const options = { method, headers: { Accept: "application/json" } };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(path, options);
    const text = await response.text();
    let data = {};
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = { error: "The server sent an unexpected response." };
      }
    }
    if (!response.ok) {
      throw new Error(data.error || "That didn't work. Try again.");
    }
    return data;
  }

  function currentWho() {
    const typed = whoOther.value.trim();
    if (typed) return typed;
    return selectedWho || null;
  }

  function currentQty() {
    const value = qtyInput.value.trim();
    return value || null;
  }

  function renderWho() {
    whoChips.replaceChildren();
    FAMILY.forEach((name) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.textContent = name;
      btn.setAttribute("aria-pressed", name === selectedWho && !whoOther.value.trim() ? "true" : "false");
      btn.addEventListener("click", () => {
        selectedWho = name;
        whoOther.value = "";
        localStorage.setItem("walmart-who", name);
        renderWho();
      });
      whoChips.appendChild(btn);
    });
  }

  function renderFavorites() {
    favoritesBox.replaceChildren();
    if (!favorites.length) {
      const p = document.createElement("p");
      p.className = "empty";
      p.textContent = "No favorites yet. Open Settings to add some.";
      favoritesBox.appendChild(p);
      return;
    }
    favorites.forEach((fav) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "fav-btn";
      btn.textContent = fav.name;
      btn.addEventListener("click", () => addItem(fav.name));
      favoritesBox.appendChild(btn);
    });
  }

  function formatWhen(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    const now = new Date();
    const sameDay = date.toDateString() === now.toDateString();
    const time = date.toLocaleTimeString("en-US", {
      timeZone: "America/Chicago",
      hour: "numeric",
      minute: "2-digit",
    });
    if (sameDay) return time;
    const day = date.toLocaleDateString("en-US", {
      timeZone: "America/Chicago",
      weekday: "short",
      month: "short",
      day: "numeric",
    });
    return `${day} ${time}`;
  }

  function renderItems() {
    const pending = items.filter((item) => item.status !== "in_cart");
    const cart = items.filter((item) => item.status === "in_cart");
    fillList(pendingList, pending, false);
    fillList(cartList, cart, true);
    pendingEmpty.hidden = pending.length > 0;
    cartEmpty.hidden = cart.length > 0;
    pendingCount.textContent = String(pending.length);
    cartCount.textContent = String(cart.length);
    document.getElementById("clear-cart").disabled = cart.length === 0;
  }

  function fillList(listEl, rows, inCart) {
    listEl.replaceChildren();
    rows.forEach((item) => {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "item";
      btn.addEventListener("click", () => openEdit(item));

      const name = document.createElement("div");
      name.className = "item-name";
      name.textContent = item.name;

      const meta = document.createElement("div");
      meta.className = "item-meta";
      const parts = [];
      if (item.added_by) parts.push(item.added_by);
      const when = formatWhen(item.added_at);
      if (when) parts.push(when);
      if (inCart) parts.push("in the cart");
      meta.textContent = parts.join(" · ");

      const qty = document.createElement("div");
      qty.className = "qty-badge";
      qty.textContent = item.qty || "1";

      btn.appendChild(name);
      btn.appendChild(qty);
      btn.appendChild(meta);
      li.appendChild(btn);
      listEl.appendChild(li);
    });
  }

  function renderFavEditor() {
    favEditList.replaceChildren();
    favorites.forEach((fav, index) => {
      const li = document.createElement("li");
      const name = document.createElement("div");
      name.className = "name";
      name.textContent = fav.name;

      const up = document.createElement("button");
      up.type = "button";
      up.textContent = "↑";
      up.setAttribute("aria-label", `Move ${fav.name} up`);
      up.disabled = index === 0;
      up.addEventListener("click", () => moveFavorite(index, -1));

      const down = document.createElement("button");
      down.type = "button";
      down.textContent = "↓";
      down.setAttribute("aria-label", `Move ${fav.name} down`);
      down.disabled = index === favorites.length - 1;
      down.addEventListener("click", () => moveFavorite(index, 1));

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "remove";
      remove.textContent = "✕";
      remove.setAttribute("aria-label", `Remove ${fav.name}`);
      remove.addEventListener("click", () => removeFavorite(index));

      li.appendChild(name);
      li.appendChild(up);
      li.appendChild(down);
      li.appendChild(remove);
      favEditList.appendChild(li);
    });
  }

  async function refresh() {
    const [list, favs] = await Promise.all([api("GET", "/api/list"), api("GET", "/api/favorites")]);
    items = list.items || [];
    favorites = favs.favorites || [];
    renderFavorites();
    renderItems();
    if (settingsDialog.open) renderFavEditor();
  }

  async function addItem(name) {
    const trimmed = (name || "").trim();
    if (!trimmed) {
      setStatus("Type an item name first.", true);
      return;
    }
    try {
      await api("POST", "/api/items", {
        name: trimmed,
        qty: currentQty(),
        added_by: currentWho(),
      });
      setStatus(`Added ${trimmed}.`);
      await refresh();
    } catch (err) {
      setStatus(err.message, true);
    }
  }

  async function saveFavorites(next) {
    const data = await api("PUT", "/api/favorites", { favorites: next });
    favorites = data.favorites || [];
    renderFavorites();
    renderFavEditor();
  }

  async function moveFavorite(index, delta) {
    const next = favorites.map((fav) => ({ id: fav.id, name: fav.name }));
    const swap = index + delta;
    if (swap < 0 || swap >= next.length) return;
    const tmp = next[index];
    next[index] = next[swap];
    next[swap] = tmp;
    try {
      await saveFavorites(next);
    } catch (err) {
      setStatus(err.message, true);
    }
  }

  async function removeFavorite(index) {
    const next = favorites.filter((_, i) => i !== index).map((fav) => ({ id: fav.id, name: fav.name }));
    try {
      await saveFavorites(next);
    } catch (err) {
      setStatus(err.message, true);
    }
  }

  function openEdit(item) {
    editingId = item.id;
    document.getElementById("edit-name").value = item.name;
    document.getElementById("edit-qty").value = item.qty || "";
    document.getElementById("edit-who").value = item.added_by || "";
    const cartBtn = document.getElementById("edit-cart");
    cartBtn.textContent = item.status === "in_cart" ? "Back on list" : "Mark in cart";
    editDialog.showModal();
  }

  document.getElementById("qty-minus").addEventListener("click", () => {
    const n = Number.parseInt(qtyInput.value, 10);
    if (Number.isFinite(n) && n > 1) qtyInput.value = String(n - 1);
    else if (qtyInput.value === "1") qtyInput.value = "";
    else qtyInput.value = "1";
  });
  document.getElementById("qty-plus").addEventListener("click", () => {
    const n = Number.parseInt(qtyInput.value, 10);
    qtyInput.value = String(Number.isFinite(n) ? n + 1 : 1);
  });

  whoOther.addEventListener("input", renderWho);

  document.getElementById("type-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = document.getElementById("custom-name");
    const name = input.value;
    await addItem(name);
    input.value = "";
    input.focus();
  });

  document.getElementById("clear-cart").addEventListener("click", async () => {
    try {
      await api("POST", "/api/clear-in-cart", {});
      setStatus("Cleared items already in the cart.");
      await refresh();
    } catch (err) {
      setStatus(err.message, true);
    }
  });

  document.getElementById("open-settings").addEventListener("click", () => {
    renderFavEditor();
    settingsDialog.showModal();
  });
  document.getElementById("close-settings").addEventListener("click", () => settingsDialog.close());

  document.getElementById("fav-add-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = document.getElementById("fav-new");
    const name = input.value.trim();
    if (!name) return;
    try {
      await saveFavorites(favorites.concat([{ name }]));
      input.value = "";
    } catch (err) {
      setStatus(err.message, true);
    }
  });

  document.getElementById("edit-cancel").addEventListener("click", () => editDialog.close());
  document.getElementById("edit-delete").addEventListener("click", async () => {
    if (!editingId) return;
    try {
      await api("DELETE", `/api/items/${editingId}`);
      editDialog.close();
      setStatus("Removed from the list.");
      await refresh();
    } catch (err) {
      setStatus(err.message, true);
    }
  });
  document.getElementById("edit-cart").addEventListener("click", async () => {
    if (!editingId) return;
    const item = items.find((row) => row.id === editingId);
    try {
      if (item && item.status === "in_cart") {
        await api("PATCH", `/api/items/${editingId}`, { status: "pending" });
        setStatus("Moved back to the list.");
      } else {
        await api("POST", `/api/items/${editingId}/in-cart`, {});
        setStatus("Marked in the cart.");
      }
      editDialog.close();
      await refresh();
    } catch (err) {
      setStatus(err.message, true);
    }
  });
  editForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!editingId) return;
    try {
      await api("PATCH", `/api/items/${editingId}`, {
        name: document.getElementById("edit-name").value,
        qty: document.getElementById("edit-qty").value,
        added_by: document.getElementById("edit-who").value,
      });
      editDialog.close();
      setStatus("Saved.");
      await refresh();
    } catch (err) {
      setStatus(err.message, true);
    }
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // Expected on plain HTTP LAN: Chrome only treats localhost as a secure context.
    });
  }

  renderWho();
  refresh().catch((err) => setStatus(err.message, true));
  setInterval(() => {
    refresh().catch(() => {});
  }, 4000);
})();
