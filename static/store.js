(function () {
  "use strict";

  const state = {
    books: [],
    filter: "all",
    search: "",
    selectedBookId: null,
  };

  const storeTitleEl = document.getElementById("store-title");
  const booksGridEl = document.getElementById("books-grid");
  const emptyStateEl = document.getElementById("empty-state");
  const feedbackEl = document.getElementById("feedback");
  const searchInputEl = document.getElementById("search-input");
  const filterTabs = document.querySelectorAll(".tab-btn");

  const modalEl = document.getElementById("reserve-modal");
  const modalBookTitleEl = document.getElementById("modal-book-title");
  const modalErrorEl = document.getElementById("modal-error");
  const reserveFormEl = document.getElementById("reserve-form");
  const studentNameEl = document.getElementById("student-name");
  const studentContactEl = document.getElementById("student-contact");
  const cancelModalBtn = document.getElementById("cancel-modal-btn");
  const confirmReserveBtn = document.getElementById("confirm-reserve-btn");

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

  function showFeedback(message, type) {
    feedbackEl.textContent = message;
    feedbackEl.className = "alert " + (type === "error" ? "alert-error" : "alert-success");
  }

  function clearFeedback() {
    feedbackEl.className = "alert hidden";
    feedbackEl.textContent = "";
  }

  function openReserveModal(book) {
    state.selectedBookId = book.id;
    modalBookTitleEl.textContent = book.title + " — " + formatBRL(book.price_cents);
    modalErrorEl.className = "alert alert-error hidden";
    modalErrorEl.textContent = "";
    reserveFormEl.reset();
    modalEl.classList.remove("hidden");
    studentNameEl.focus();
  }

  function closeReserveModal() {
    state.selectedBookId = null;
    modalEl.classList.add("hidden");
  }

  function createBookCard(book) {
    const card = document.createElement("article");
    card.className = "card book-card" + (book.status === "sold" ? " is-sold" : "");

    const body = document.createElement("div");

    const header = document.createElement("div");
    header.className = "book-header";

    const titleWrap = document.createElement("div");
    const title = document.createElement("h2");
    title.className = "book-title";
    title.textContent = book.title;

    const author = document.createElement("p");
    author.className = "book-author";
    author.textContent = book.author;

    titleWrap.appendChild(title);
    titleWrap.appendChild(author);

    const badge = document.createElement("span");
    badge.className = "badge badge-" + book.status;
    badge.textContent = STATUS_LABEL[book.status] || book.status;

    header.appendChild(titleWrap);
    header.appendChild(badge);
    body.appendChild(header);

    if (book.description) {
      const desc = document.createElement("p");
      desc.className = "book-desc";
      desc.textContent = book.description;
      body.appendChild(desc);
    }

    if (book.status === "reserved" && book.reserved_by) {
      const note = document.createElement("p");
      note.className = "meta-note";
      note.textContent = "Reservado por: " + book.reserved_by;
      body.appendChild(note);
    }

    const footer = document.createElement("div");
    footer.className = "book-footer";

    const price = document.createElement("span");
    price.className = "price";
    price.textContent = formatBRL(book.price_cents);
    footer.appendChild(price);

    const actionBtn = document.createElement("button");
    actionBtn.type = "button";
    if (book.status === "available") {
      actionBtn.className = "btn btn-primary";
      actionBtn.textContent = "Reservar";
      actionBtn.addEventListener("click", function () {
        openReserveModal(book);
      });
    } else if (book.status === "reserved") {
      actionBtn.className = "btn btn-secondary";
      actionBtn.textContent = "Reservado";
      actionBtn.disabled = true;
    } else {
      actionBtn.className = "btn btn-secondary";
      actionBtn.textContent = "Vendido";
      actionBtn.disabled = true;
    }
    footer.appendChild(actionBtn);

    card.appendChild(body);
    card.appendChild(footer);
    return card;
  }

  function renderBooks() {
    const query = state.search.trim().toLowerCase();
    const filtered = state.books.filter(function (book) {
      if (state.filter !== "all" && book.status !== state.filter) {
        return false;
      }
      if (!query) {
        return true;
      }
      return (
        book.title.toLowerCase().includes(query) ||
        book.author.toLowerCase().includes(query) ||
        (book.description || "").toLowerCase().includes(query)
      );
    });

    booksGridEl.replaceChildren();
    if (filtered.length === 0) {
      emptyStateEl.textContent =
        state.books.length === 0
          ? "Nenhum livro cadastrado no momento."
          : "Nenhum livro encontrado com esse filtro.";
      emptyStateEl.classList.remove("hidden");
      return;
    }

    emptyStateEl.classList.add("hidden");
    const frag = document.createDocumentFragment();
    filtered.forEach(function (book) {
      frag.appendChild(createBookCard(book));
    });
    booksGridEl.appendChild(frag);
  }

  async function loadConfig() {
    try {
      const res = await fetch("/api/config");
      if (!res.ok) return;
      const data = await res.json();
      if (data.store_title) {
        storeTitleEl.textContent = data.store_title;
        document.title = data.store_title;
      }
    } catch (_err) {
      // Mantém título padrão se falhar.
    }
  }

  async function loadBooks() {
    try {
      const res = await fetch("/api/books");
      if (!res.ok) {
        throw new Error("Não foi possível carregar os livros.");
      }
      const data = await res.json();
      state.books = Array.isArray(data.books) ? data.books : [];
      renderBooks();
    } catch (err) {
      showFeedback(err.message || "Erro ao carregar catálogo.", "error");
    }
  }

  reserveFormEl.addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!state.selectedBookId) return;

    const name = studentNameEl.value.trim();
    const contact = studentContactEl.value.trim();
    if (!name) {
      modalErrorEl.textContent = "Informe seu nome para reservar.";
      modalErrorEl.classList.remove("hidden");
      return;
    }

    confirmReserveBtn.disabled = true;
    modalErrorEl.classList.add("hidden");

    try {
      const res = await fetch("/api/books/" + state.selectedBookId + "/reserve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name, contact: contact }),
      });
      const data = await res.json();
      if (!res.ok) {
        modalErrorEl.textContent = data.error || "Não foi possível concluir a reserva.";
        modalErrorEl.classList.remove("hidden");
        await loadBooks();
        return;
      }

      const reservedTitle = data.book ? data.book.title : "Livro";
      closeReserveModal();
      showFeedback(
        'Reserva confirmada! "' + reservedTitle + '" foi reservado em nome de ' + name + ".",
        "success"
      );
      await loadBooks();
    } catch (_err) {
      modalErrorEl.textContent = "Erro de conexão ao tentar reservar.";
      modalErrorEl.classList.remove("hidden");
    } finally {
      confirmReserveBtn.disabled = false;
    }
  });

  cancelModalBtn.addEventListener("click", closeReserveModal);
  modalEl.addEventListener("click", function (event) {
    if (event.target === modalEl) {
      closeReserveModal();
    }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !modalEl.classList.contains("hidden")) {
      closeReserveModal();
    }
  });

  searchInputEl.addEventListener("input", function () {
    state.search = searchInputEl.value;
    renderBooks();
  });

  filterTabs.forEach(function (tab) {
    tab.addEventListener("click", function () {
      filterTabs.forEach(function (btn) {
        btn.classList.remove("active");
      });
      tab.classList.add("active");
      state.filter = tab.getAttribute("data-filter") || "all";
      clearFeedback();
      renderBooks();
    });
  });

  loadConfig();
  loadBooks();
})();
