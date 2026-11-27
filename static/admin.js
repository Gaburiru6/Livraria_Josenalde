(function () {
  "use strict";

  const state = {
    books: [],
    filter: "all",
    search: "",
    editingId: null,
    sellingId: null,
    deletingId: null,
  };

  const storeTitleEl = document.getElementById("store-title");
  const feedbackEl = document.getElementById("admin-feedback");
  const listEl = document.getElementById("admin-books-list");
  const emptyEl = document.getElementById("admin-empty");
  const searchEl = document.getElementById("admin-search");
  const filterTabs = document.querySelectorAll(".tab-btn");

  const statAvailableEl = document.getElementById("stat-available");
  const statReservedEl = document.getElementById("stat-reserved");
  const statSoldEl = document.getElementById("stat-sold");
  const statRevenueEl = document.getElementById("stat-revenue");

  const addForm = document.getElementById("add-book-form");
  const addBtn = document.getElementById("add-book-btn");
  const newTitleEl = document.getElementById("new-title");
  const newAuthorEl = document.getElementById("new-author");
  const newPriceEl = document.getElementById("new-price");
  const newDescEl = document.getElementById("new-desc");
  const logoutBtn = document.getElementById("logout-btn");

  // Edit modal
  const editModal = document.getElementById("edit-modal");
  const editForm = document.getElementById("edit-form");
  const editError = document.getElementById("edit-error");
  const editTitleEl = document.getElementById("edit-title");
  const editAuthorEl = document.getElementById("edit-author");
  const editPriceEl = document.getElementById("edit-price");
  const editDescEl = document.getElementById("edit-desc");
  const editCancelBtn = document.getElementById("edit-cancel-btn");
  const editSaveBtn = document.getElementById("edit-save-btn");

  // Sell modal
  const sellModal = document.getElementById("sell-modal");
  const sellForm = document.getElementById("sell-form");
  const sellSummary = document.getElementById("sell-book-summary");
  const sellError = document.getElementById("sell-error");
  const sellBuyerEl = document.getElementById("sell-buyer");
  const sellCancelBtn = document.getElementById("sell-cancel-btn");
  const sellConfirmBtn = document.getElementById("sell-confirm-btn");

  // Delete modal
  const deleteModal = document.getElementById("delete-modal");
  const deleteSummary = document.getElementById("delete-book-summary");
  const deleteCancelBtn = document.getElementById("delete-cancel-btn");
  const deleteConfirmBtn = document.getElementById("delete-confirm-btn");

  const STATUS_LABEL = {
    available: "Disponível",
    reserved: "Reservado",
    sold: "Vendido",
  };

  function formatBRL(cents) {
    return (Number(cents || 0) / 100).toLocaleString("pt-BR", {
      style: "currency",
      currency: "BRL",
    });
  }

  function formatPriceInput(cents) {
    return (Number(cents || 0) / 100).toFixed(2).replace(".", ",");
  }

  function formatDate(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleString("pt-BR", {
      dateStyle: "short",
      timeStyle: "short",
    });
  }

  function showFeedback(message, type) {
    feedbackEl.textContent = message;
    feedbackEl.className = "alert " + (type === "error" ? "alert-error" : "alert-success");
  }

  async function apiFetch(url, options) {
    const res = await fetch(url, options);
    if (res.status === 401) {
      window.location.href = "/admin/login";
      throw new Error("Sessão expirada.");
    }
    const data = await res.json().catch(function () {
      return {};
    });
    if (!res.ok) {
      throw new Error(data.error || "Erro ao processar solicitação.");
    }
    return data;
  }

  function updateStats() {
    let available = 0;
    let reserved = 0;
    let sold = 0;
    let revenueCents = 0;

    state.books.forEach(function (book) {
      if (book.status === "available") available += 1;
      else if (book.status === "reserved") reserved += 1;
      else if (book.status === "sold") {
        sold += 1;
        revenueCents += Number(book.price_cents || 0);
      }
    });

    statAvailableEl.textContent = String(available);
    statReservedEl.textContent = String(reserved);
    statSoldEl.textContent = String(sold);
    statRevenueEl.textContent = formatBRL(revenueCents);
  }

  function openEditModal(book) {
    state.editingId = book.id;
    editTitleEl.value = book.title;
    editAuthorEl.value = book.author;
    editPriceEl.value = formatPriceInput(book.price_cents);
    editDescEl.value = book.description || "";
    editError.classList.add("hidden");
    editModal.classList.remove("hidden");
    editPriceEl.focus();
  }

  function closeEditModal() {
    state.editingId = null;
    editModal.classList.add("hidden");
  }

  function openSellModal(book) {
    state.sellingId = book.id;
    sellSummary.textContent = book.title + " — " + formatBRL(book.price_cents);
    sellBuyerEl.value = book.reserved_by || "";
    sellError.classList.add("hidden");
    sellModal.classList.remove("hidden");
    sellBuyerEl.focus();
  }

  function closeSellModal() {
    state.sellingId = null;
    sellModal.classList.add("hidden");
  }

  function openDeleteModal(book) {
    state.deletingId = book.id;
    deleteSummary.textContent = 'Tem certeza que deseja apagar "' + book.title + '"? Esta ação não pode ser desfeita.';
    deleteModal.classList.remove("hidden");
  }

  function closeDeleteModal() {
    state.deletingId = null;
    deleteModal.classList.add("hidden");
  }

  async function handleCancelReservation(book) {
    try {
      await apiFetch("/api/admin/books/" + book.id + "/cancel-reservation", {
        method: "POST",
      });
      showFeedback('Livro "' + book.title + '" voltou para disponível.', "success");
      await loadBooks();
    } catch (err) {
      showFeedback(err.message, "error");
    }
  }

  function buildAdminItem(book) {
    const row = document.createElement("article");
    row.className = "card admin-item";

    const info = document.createElement("div");
    info.className = "admin-item-info";

    const titleRow = document.createElement("div");
    titleRow.className = "admin-item-title-row";

    const title = document.createElement("strong");
    title.style.fontSize = "1.05rem";
    title.textContent = book.title;

    const badge = document.createElement("span");
    badge.className = "badge badge-" + book.status;
    badge.textContent = STATUS_LABEL[book.status] || book.status;

    const price = document.createElement("span");
    price.className = "price";
    price.style.fontSize = "1rem";
    price.textContent = formatBRL(book.price_cents);

    titleRow.appendChild(title);
    titleRow.appendChild(badge);
    titleRow.appendChild(price);
    info.appendChild(titleRow);

    const sub = document.createElement("p");
    sub.className = "book-author";
    sub.textContent = book.author + (book.description ? " • " + book.description : "");
    info.appendChild(sub);

    if (book.status === "reserved") {
      const resNote = document.createElement("p");
      resNote.className = "meta-note";
      const parts = ["Reservado por: " + (book.reserved_by || "Aluno")];
      if (book.reserved_contact) parts.push("Contato: " + book.reserved_contact);
      const when = formatDate(book.reserved_at);
      if (when) parts.push("em " + when);
      resNote.textContent = parts.join(" • ");
      info.appendChild(resNote);
    } else if (book.status === "sold") {
      const soldNote = document.createElement("p");
      soldNote.className = "meta-note";
      const parts = [
        book.sold_to ? "Vendido para: " + book.sold_to : "Vendido",
      ];
      const when = formatDate(book.sold_at);
      if (when) parts.push("em " + when);
      soldNote.textContent = parts.join(" • ");
      info.appendChild(soldNote);
    }

    const actions = document.createElement("div");
    actions.className = "admin-item-actions";

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "btn btn-secondary btn-sm";
    editBtn.textContent = "Editar / Preço";
    editBtn.addEventListener("click", function () {
      openEditModal(book);
    });
    actions.appendChild(editBtn);

    if (book.status !== "sold") {
      const sellBtn = document.createElement("button");
      sellBtn.type = "button";
      sellBtn.className = "btn btn-success btn-sm";
      sellBtn.textContent = "Marcar vendido";
      sellBtn.addEventListener("click", function () {
        openSellModal(book);
      });
      actions.appendChild(sellBtn);
    }

    if (book.status === "reserved" || book.status === "sold") {
      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "btn btn-warning btn-sm";
      cancelBtn.textContent =
        book.status === "reserved" ? "Cancelar reserva" : "Voltar p/ disponível";
      cancelBtn.addEventListener("click", function () {
        handleCancelReservation(book);
      });
      actions.appendChild(cancelBtn);
    }

    const deleteBtn = document.createElement("button");
    deleteBtn.type = "button";
    deleteBtn.className = "btn btn-danger btn-sm";
    deleteBtn.textContent = "Apagar";
    deleteBtn.addEventListener("click", function () {
      openDeleteModal(book);
    });
    actions.appendChild(deleteBtn);

    row.appendChild(info);
    row.appendChild(actions);
    return row;
  }

  function renderList() {
    updateStats();
    const query = state.search.trim().toLowerCase();
    const filtered = state.books.filter(function (book) {
      if (state.filter !== "all" && book.status !== state.filter) {
        return false;
      }
      if (!query) return true;
      return (
        book.title.toLowerCase().includes(query) ||
        book.author.toLowerCase().includes(query) ||
        (book.description || "").toLowerCase().includes(query) ||
        (book.reserved_by || "").toLowerCase().includes(query) ||
        (book.sold_to || "").toLowerCase().includes(query)
      );
    });

    listEl.replaceChildren();
    if (filtered.length === 0) {
      emptyEl.textContent =
        state.books.length === 0
          ? "Nenhum livro cadastrado ainda. Use o formulário acima para adicionar o primeiro."
          : "Nenhum livro encontrado com esse filtro.";
      emptyEl.classList.remove("hidden");
      return;
    }

    emptyEl.classList.add("hidden");
    const frag = document.createDocumentFragment();
    filtered.forEach(function (book) {
      frag.appendChild(buildAdminItem(book));
    });
    listEl.appendChild(frag);
  }

  async function loadConfig() {
    try {
      const data = await apiFetch("/api/config");
      if (data.store_title) {
        storeTitleEl.textContent = data.store_title + " — Admin";
        document.title = "Admin — " + data.store_title;
      }
    } catch (_err) {
      // Ignora erro de título.
    }
  }

  async function loadBooks() {
    try {
      const data = await apiFetch("/api/admin/books");
      state.books = Array.isArray(data.books) ? data.books : [];
      renderList();
    } catch (err) {
      showFeedback(err.message, "error");
    }
  }

  addForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    addBtn.disabled = true;
    try {
      const data = await apiFetch("/api/admin/books", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: newTitleEl.value,
          author: newAuthorEl.value,
          price: newPriceEl.value,
          description: newDescEl.value,
        }),
      });
      addForm.reset();
      showFeedback('Livro "' + data.book.title + '" adicionado com sucesso!', "success");
      await loadBooks();
    } catch (err) {
      showFeedback(err.message, "error");
    } finally {
      addBtn.disabled = false;
    }
  });

  editForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!state.editingId) return;
    editSaveBtn.disabled = true;
    editError.classList.add("hidden");

    try {
      const data = await apiFetch("/api/admin/books/" + state.editingId, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: editTitleEl.value,
          author: editAuthorEl.value,
          price: editPriceEl.value,
          description: editDescEl.value,
        }),
      });
      closeEditModal();
      showFeedback('Livro "' + data.book.title + '" atualizado.', "success");
      await loadBooks();
    } catch (err) {
      editError.textContent = err.message;
      editError.classList.remove("hidden");
    } finally {
      editSaveBtn.disabled = false;
    }
  });

  sellForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!state.sellingId) return;
    sellConfirmBtn.disabled = true;
    sellError.classList.add("hidden");

    try {
      const data = await apiFetch("/api/admin/books/" + state.sellingId + "/sell", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ buyer_name: sellBuyerEl.value }),
      });
      closeSellModal();
      showFeedback('Livro "' + data.book.title + '" marcado como vendido!', "success");
      await loadBooks();
    } catch (err) {
      sellError.textContent = err.message;
      sellError.classList.remove("hidden");
    } finally {
      sellConfirmBtn.disabled = false;
    }
  });

  deleteConfirmBtn.addEventListener("click", async function () {
    if (!state.deletingId) return;
    deleteConfirmBtn.disabled = true;
    try {
      await apiFetch("/api/admin/books/" + state.deletingId, {
        method: "DELETE",
      });
      closeDeleteModal();
      showFeedback("Livro apagado.", "success");
      await loadBooks();
    } catch (err) {
      closeDeleteModal();
      showFeedback(err.message, "error");
    } finally {
      deleteConfirmBtn.disabled = false;
    }
  });

  logoutBtn.addEventListener("click", async function () {
    await fetch("/api/auth/logout", { method: "POST" });
    window.location.href = "/admin/login";
  });

  editCancelBtn.addEventListener("click", closeEditModal);
  sellCancelBtn.addEventListener("click", closeSellModal);
  deleteCancelBtn.addEventListener("click", closeDeleteModal);

  [
    [editModal, closeEditModal],
    [sellModal, closeSellModal],
    [deleteModal, closeDeleteModal],
  ].forEach(function (pair) {
    pair[0].addEventListener("click", function (event) {
      if (event.target === pair[0]) pair[1]();
    });
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    if (!editModal.classList.contains("hidden")) closeEditModal();
    if (!sellModal.classList.contains("hidden")) closeSellModal();
    if (!deleteModal.classList.contains("hidden")) closeDeleteModal();
  });

  searchEl.addEventListener("input", function () {
    state.search = searchEl.value;
    renderList();
  });

  filterTabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      filterTabs.forEach(function (btn) {
        btn.classList.remove("active");
      });
      tab.classList.add("active");
      state.filter = tab.getAttribute("data-filter") || "all";
      renderList();
    });
  });

  loadConfig();
  loadBooks();
})();
