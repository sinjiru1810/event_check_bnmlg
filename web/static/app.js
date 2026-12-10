/* Shared frontend logic untuk halaman login & dashboard. */

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    let message = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      if (body.error) message = body.error;
    } catch (_) {}
    throw new Error(message);
  }
  return response.json();
}

/* ------------------------------------------------------------------ utils */
function humanDuration(totalSeconds) {
  const seconds = Math.max(0, Math.round(totalSeconds));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (hours >= 24) return `${Math.floor(hours / 24)} hari ${hours % 24} jam`;
  if (hours > 0) return `${hours} jam ${minutes} menit`;
  if (minutes > 0) return `${minutes} menit`;
  return `${seconds} detik`;
}

function clockTime(unixSeconds) {
  const date = new Date(unixSeconds * 1000);
  return date.toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });
}

function dateTime(unixSeconds) {
  const date = new Date(unixSeconds * 1000);
  return date.toLocaleString("id-ID", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

let toastTimer = null;
function toast(message, kind = "ok") {
  const box = $("#toast");
  if (!box) return;
  box.textContent = message;
  box.className = `toast toast--${kind} is-visible`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    box.className = `toast toast--${kind}`;
  }, 4200);
}

/* ------------------------------------------------------------------ login */
function initLogin() {
  const form = $("#login-form");
  const emailInput = $("#email");
  const button = $("#btn-login");
  const buttonLabel = $(".btn__label", button);
  const notice = $("#notice");
  const noticeText = $("#notice-text");
  const stepsBox = $("#steps");
  const logBox = $("#log");
  const logWrap = $("#log-wrap");
  const cancelButton = $("#btn-cancel");

  let poller = null;
  let finished = false;

  const steps = {
    open: $('[data-step="open"]', stepsBox),
    wait: $('[data-step="wait"]', stepsBox),
    done: $('[data-step="done"]', stepsBox),
  };

  function showNotice(kind, text) {
    notice.className = `notice notice--${kind} is-visible`;
    noticeText.textContent = text;
  }

  function hideNotice() {
    notice.className = "notice";
  }

  function setStep(name, state) {
    const element = steps[name];
    if (!element) return;
    element.classList.remove("is-active", "is-done", "is-error");
    if (state) element.classList.add(`is-${state}`);
  }

  function setBusy(busy) {
    button.disabled = busy;
    button.classList.toggle("is-loading", busy);
  }

  function setCancelVisible(visible) {
    cancelButton.style.display = visible ? "inline-flex" : "none";
  }

  function stopPolling() {
    if (poller) {
      clearInterval(poller);
      poller = null;
    }
  }

  function applyLog(text, running) {
    logBox.textContent = text || "";
    logBox.scrollTop = logBox.scrollHeight;

    if (text.includes("[1/4]")) {
      setStep("open", "done");
      setStep("wait", "active");
      stepsBox.classList.add("is-visible");
      logWrap.classList.add("is-visible");
    }
    if (text.includes("[4/4]")) {
      setStep("open", "done");
      setStep("wait", "active");
    }
    if (text.includes("[OK] Masuk")) {
      setStep("wait", "done");
      setStep("done", "done");
    }
    if (text.includes("[GAGAL]")) {
      setStep("wait", "error");
      setStep("done", "error");
    }

    if (!running && !finished) {
      finished = true;
      stopPolling();
      setBusy(false);
      setCancelVisible(false);

      if (text.includes("[OK] Masuk")) {
        showNotice("ok", "Berhasil masuk. Session tersimpan — mengalihkan ke dashboard…");
        buttonLabel.textContent = "Buka Dashboard";
        button.disabled = false;
        button.onclick = (event) => {
          event.preventDefault();
          window.location.href = "/";
        };
        button.type = "button";
        setTimeout(() => {
          window.location.href = "/";
        }, 2200);
      } else if (text.includes("[GAGAL]")) {
        showNotice(
          "err",
          "Login belum selesai. Jendela browser mungkin tertutup atau waktu habis — coba lagi."
        );
        buttonLabel.textContent = "Coba Lagi";
        stepsBox.classList.add("is-visible");
      } else {
        showNotice("warn", "Proses berhenti tanpa hasil. Coba jalankan lagi.");
        buttonLabel.textContent = "Coba Lagi";
      }
    }
  }

  async function poll() {
    try {
      const data = await api("/api/login/log");
      applyLog(data.log, data.running);

      if (data.running) {
        setCancelVisible(true);
        const idle = data.log_updated_at
          ? Date.now() / 1000 - data.log_updated_at
          : 0;
        if (idle > 120) {
          showNotice(
            "warn",
            "Proses login sudah lama nggak aktif (tab mungkin ditutup). Klik Batalkan lalu coba lagi."
          );
        }
      }
    } catch (error) {
      stopPolling();
      setBusy(false);
      showNotice("err", `Gagal membaca log: ${error.message}`);
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    hideNotice();
    finished = false;
    setBusy(true);
    buttonLabel.textContent = "Membuka browser…";
    stepsBox.classList.add("is-visible");
    setStep("open", "active");
    setStep("wait", null);
    setStep("done", null);

    try {
      const result = await api("/api/login/start", {
        method: "POST",
        body: JSON.stringify({ email: emailInput.value.trim() }),
      });

      if (!result.started) {
        setBusy(false);
        buttonLabel.textContent = "Masuk dengan Microsoft";
        showNotice("warn", result.reason || "Login sudah berjalan.");
        return;
      }

      buttonLabel.textContent = "Menunggu autentikasi…";
      setCancelVisible(true);
      logWrap.classList.add("is-visible");
      poller = setInterval(poll, 1200);
      poll();
    } catch (error) {
      setBusy(false);
      buttonLabel.textContent = "Masuk dengan Microsoft";
      showNotice("err", `Tidak bisa memulai login: ${error.message}`);
    }
  });

  cancelButton.addEventListener("click", async () => {
    cancelButton.disabled = true;
    try {
      const result = await api("/api/login/cancel", { method: "POST" });
      stopPolling();
      finished = true;
      setBusy(false);
      setCancelVisible(false);
      buttonLabel.textContent = "Masuk dengan Microsoft";
      showNotice(
        "warn",
        result.cancelled
          ? "Proses login dibatalkan. Session lama tetap tersimpan."
          : "Nggak ada proses login yang berjalan."
      );
    } catch (error) {
      showNotice("err", `Gagal membatalkan: ${error.message}`);
    } finally {
      cancelButton.disabled = false;
    }
  });

  // Info awal: session sudah ada atau belum
  api("/api/status")
    .then((status) => {
      if (status.running) {
        setBusy(true);
        buttonLabel.textContent = "Menunggu autentikasi…";
        setCancelVisible(true);
        stepsBox.classList.add("is-visible");
        logWrap.classList.add("is-visible");
        finished = false;
        poller = setInterval(poll, 1200);
        poll();
      } else if (status.has_state) {
        showNotice(
          "warn",
          `Session sudah ada (${status.cookie_count} cookie). Login ulang akan menimpanya.`
        );
      }
    })
    .catch(() => {});
}

/* -------------------------------------------------------------- dashboard */
function initDashboard() {
  const badge = $("#badge");
  const badgeText = $("#badge-text");
  const statCookies = $("#stat-cookies");
  const statExpiry = $("#stat-expiry");
  const statUpdated = $("#stat-updated");
  const refreshButton = $("#btn-refresh");
  const refreshLabel = $(".btn__label", refreshButton);
  const logoutButton = $("#btn-logout");
  const openBimayButton = $("#btn-open-bimay");

  let latest = null;

  function render(status) {
    latest = status;
    badge.className = "badge";

    if (status.running) {
      badge.classList.add("badge--warn");
      badgeText.textContent = "Login berjalan";
    } else if (!status.has_state) {
      badge.classList.add("badge--err");
      badgeText.textContent = "Belum login";
    } else if (status.expires_at && status.expires_at < status.now) {
      badge.classList.add("badge--err");
      badgeText.textContent = "Session expired";
    } else {
      badge.classList.add("badge--ok");
      badgeText.textContent = "Session aktif";
    }

    statCookies.textContent = status.has_state ? `${status.cookie_count} cookie` : "—";

    if (!status.has_state) {
      statExpiry.textContent = "—";
    } else if (!status.expires_at) {
      statExpiry.innerHTML = 'Sesi browser <small>(tanpa expiry)</small>';
    } else if (status.expires_at < status.now) {
      statExpiry.textContent = "Sudah lewat";
    } else {
      const left = status.expires_at - status.now;
      statExpiry.innerHTML = `${humanDuration(left)} <small>lagi</small>`;
      statExpiry.title = `Berakhir ${dateTime(status.expires_at)} (${clockTime(status.expires_at)})`;
    }

    statUpdated.textContent = status.updated_at ? dateTime(status.updated_at) : "—";
  }

  async function loadStatus() {
    try {
      render(await api("/api/status"));
    } catch (error) {
      toast(`Gagal memuat status: ${error.message}`, "err");
    }
  }

  refreshButton.addEventListener("click", async () => {
    refreshButton.disabled = true;
    refreshButton.classList.add("is-loading");
    refreshLabel.textContent = "Memeriksa…";

    try {
      const result = await api("/api/session/refresh", { method: "POST" });
      render(result.status);
      if (result.ok) {
        toast("Session masih hidup dan sudah diperbarui.", "ok");
      } else {
        toast("Session mati. Jalankan login ulang.", "err");
      }
    } catch (error) {
      toast(`Refresh gagal: ${error.message}`, "err");
    } finally {
      refreshButton.disabled = false;
      refreshButton.classList.remove("is-loading");
      refreshLabel.textContent = "Cek & Refresh Session";
    }
  });

  logoutButton.addEventListener("click", async () => {
    if (!confirm("Hapus session tersimpan? Kamu perlu login ulang setelah ini.")) {
      return;
    }
    try {
      const result = await api("/api/logout", { method: "POST" });
      render(result.status);
      toast("Session dihapus.", "ok");
    } catch (error) {
      toast(`Gagal menghapus: ${error.message}`, "err");
    }
  });

  openBimayButton.addEventListener("click", async () => {
    openBimayButton.disabled = true;
    try {
      const result = await api("/api/login/start", {
        method: "POST",
        body: JSON.stringify({}),
      });
      if (result.started) {
        toast(
          "Jendela BINUS Maya dibuka pakai session tersimpan. Cek taskbar ya.",
          "ok"
        );
      } else {
        toast(result.reason || "Ada proses login yang masih berjalan.", "err");
      }
    } catch (error) {
      toast(`Gagal membuka: ${error.message}`, "err");
    } finally {
      openBimayButton.disabled = false;
    }
  });

  loadStatus();
  setInterval(() => {
    if (latest) render({ ...latest, now: Date.now() / 1000 });
  }, 30000);
}

/* ------------------------------------------------------------------ rooms */
function initRooms() {
  const dateInput = $("#f-date");
  const locationSelect = $("#f-location");
  const labCheck = $("#f-lab");
  const button = $("#btn-load");
  const buttonLabel = $(".btn__label", button);
  const tbody = $("#r-body");
  const meta = $("#r-meta");

  const now = new Date();
  dateInput.value = [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0"),
  ].join("-");

  const escapeHtml = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    })[char]);

  const timeOnly = (value) => String(value ?? "").substring(0, 5);

  function render(data) {
    $("#r-shown").textContent = data.counts.shown;
    $("#r-total").textContent = data.counts.peminjaman;
    $("#r-lab").textContent = data.counts.lab_peminjaman;
    $("#r-rooms").textContent = data.counts.lab_rooms;

    meta.textContent =
      `${data.date} · ${data.location} · diambil ${data.scraped_at}` +
      (data.fresh ? "" : " (cache 5 menit)");

    if (!data.rows.length) {
      tbody.innerHTML =
        '<tr><td colspan="7" class="empty">Tidak ada peminjaman untuk tanggal dan filter ini.</td></tr>';
      return;
    }

    tbody.innerHTML = data.rows
      .map((row) => {
        const statusClass = String(row.Status).toLowerCase() === "approved"
          ? "tag--approved"
          : "tag--requested";
        const shift =
          row.ShiftStart != null && row.ShiftEnd != null
            ? `${row.ShiftStart}–${row.ShiftEnd}`
            : "—";
        return `<tr>
          <td><span class="room-code">${escapeHtml(row.Facility_ID)}</span>
              <span class="muted">${escapeHtml(row.Room)}</span></td>
          <td><span class="tag ${statusClass}">${escapeHtml(row.Status)}</span></td>
          <td>${escapeHtml(timeOnly(row.StartTime))}–${escapeHtml(timeOnly(row.EndTime))}</td>
          <td>${escapeHtml(shift)}</td>
          <td>${escapeHtml(row.Name)}<span class="muted">${escapeHtml(row.BinusianID)}</span></td>
          <td>${escapeHtml(row.Description)}<span class="muted">${escapeHtml(row.Notes)}</span></td>
          <td>${escapeHtml(row.Telephone)}</td>
        </tr>`;
      })
      .join("");
  }

  async function load() {
    button.disabled = true;
    button.classList.add("is-loading");
    buttonLabel.textContent = "Memuat…";

    try {
      const params = new URLSearchParams({
        day: dateInput.value,
        location: locationSelect.value,
        lab_only: String(labCheck.checked),
      });
      const data = await api(`/api/rooms?${params.toString()}`);
      render(data);
      toast(`${data.counts.shown} peminjaman ditampilkan.`, "ok");
    } catch (error) {
      tbody.innerHTML =
        `<tr><td colspan="7" class="empty">Gagal memuat: ${escapeHtml(error.message)}</td></tr>`;
      toast(error.message, "err");
    } finally {
      button.disabled = false;
      button.classList.remove("is-loading");
      buttonLabel.textContent = "Muat Data";
    }
  }

  button.addEventListener("click", load);
  load();
}

/* ---------------------------------------------------------------- calendar */
function initCalendar() {
  const grid = $("#cal-grid");
  const monthLabel = $("#cal-month");
  const dayTitle = $("#day-title");
  const daySub = $("#day-sub");
  const dayEvents = $("#day-events");
  const importText = $("#import-text");
  const importFile = $("#import-file");

  const pad = (value) => String(value).padStart(2, "0");
  const iso = (date) =>
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;

  const today = new Date();
  let viewYear = today.getFullYear();
  let viewMonth = today.getMonth();
  let selected = iso(today);
  let events = [];

  const escapeHtml = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    })[char]);

  const prettyDate = (value) => {
    const [year, month, day] = value.split("-").map(Number);
    return new Date(year, month - 1, day).toLocaleDateString("id-ID", {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
    });
  };

  function eventClass(event) {
    if (String(event.source).toLowerCase() === "import") return "cal-ev--import";
    if (String(event.status).toLowerCase() === "approved") return "cal-ev--approved";
    return "";
  }

  async function load() {
    try {
      const data = await api("/api/calendar");
      events = data.events;
      render();
    } catch (error) {
      toast(`Gagal memuat kalender: ${error.message}`, "err");
    }
  }

  async function busy(button, action) {
    button.disabled = true;
    button.classList.add("is-loading");
    try {
      await action();
    } catch (error) {
      toast(error.message, "err");
    } finally {
      button.disabled = false;
      button.classList.remove("is-loading");
    }
  }

  function render() {
    monthLabel.textContent = new Date(viewYear, viewMonth, 1).toLocaleDateString(
      "id-ID",
      { month: "long", year: "numeric" }
    );

    const byDate = new Map();
    for (const event of events) {
      const key = event.date;
      if (!byDate.has(key)) byDate.set(key, []);
      byDate.get(key).push(event);
    }
    for (const list of byDate.values()) {
      list.sort((a, b) => String(a.start).localeCompare(String(b.start)));
    }

    const first = new Date(viewYear, viewMonth, 1);
    const offset = (first.getDay() + 6) % 7; // Senin = 0
    const start = new Date(viewYear, viewMonth, 1 - offset);
    const todayIso = iso(new Date());
    const monthPrefix = `${viewYear}-${pad(viewMonth + 1)}`;

    let html = "";
    for (let index = 0; index < 42; index += 1) {
      const current = new Date(start.getFullYear(), start.getMonth(), start.getDate() + index);
      const key = iso(current);
      const list = byDate.get(key) || [];
      const classes = ["cal-day"];
      if (current.getMonth() !== viewMonth) classes.push("is-other");
      if (key === todayIso) classes.push("is-today");
      if (key === selected) classes.push("is-selected");

      const entries = list
        .slice(0, 3)
        .map(
          (event) =>
            `<span class="cal-ev ${eventClass(event)}" title="${escapeHtml(event.title)}">${escapeHtml(event.start)} ${escapeHtml(event.title)}</span>`
        )
        .join("");
      const more = list.length > 3 ? `<span class="cal-more">+${list.length - 3} lagi</span>` : "";

      html += `<div class="${classes.join(" ")}" data-date="${key}">
        <div class="cal-daynum">${current.getDate()}</div>${entries}${more}
      </div>`;
    }
    grid.innerHTML = html;

    const monthEvents = events.filter((event) => String(event.date).startsWith(monthPrefix));
    $("#c-month").textContent = monthEvents.length;
    $("#c-total").textContent = events.length;
    $("#c-rooms").textContent = new Set(monthEvents.map((event) => event.room).filter(Boolean)).size;

    const dayList = (byDate.get(selected) || []).slice().sort((a, b) =>
      String(a.start).localeCompare(String(b.start))
    );
    dayTitle.textContent = prettyDate(selected);
    daySub.textContent = `${dayList.length} event`;

    if (!dayList.length) {
      dayEvents.innerHTML = '<div class="empty">Tidak ada event di tanggal ini.</div>';
    } else {
      dayEvents.innerHTML = dayList
        .map(
          (event) => `<div class="day-event">
            <time>${escapeHtml(event.start)}–${escapeHtml(event.end)}</time>
            <div>
              <strong>${escapeHtml(event.title)}</strong>
              <span>${escapeHtml(event.room)} · ${escapeHtml(event.person)} · ${escapeHtml(event.status)} · ${escapeHtml(event.source)}</span>
            </div>
          </div>`
        )
        .join("");
    }
  }

  grid.addEventListener("click", (event) => {
    const cell = event.target.closest(".cal-day");
    if (!cell) return;
    selected = cell.dataset.date;
    const [year, month] = selected.split("-").map(Number);
    viewYear = year;
    viewMonth = month - 1;
    render();
  });

  $("#cal-prev").addEventListener("click", () => {
    viewMonth -= 1;
    if (viewMonth < 0) { viewMonth = 11; viewYear -= 1; }
    render();
  });
  $("#cal-next").addEventListener("click", () => {
    viewMonth += 1;
    if (viewMonth > 11) { viewMonth = 0; viewYear += 1; }
    render();
  });
  $("#cal-today").addEventListener("click", () => {
    const now = new Date();
    viewYear = now.getFullYear();
    viewMonth = now.getMonth();
    selected = iso(now);
    render();
  });

  $("#btn-sync-output").addEventListener("click", (event) =>
    busy(event.currentTarget, async () => {
      const result = await api("/api/calendar/sync-output", { method: "POST" });
      await load();
      toast(`${result.parsed} event dibaca, ${result.added} baru.`, "ok");
    })
  );

  $("#btn-export").addEventListener("click", async () => {
    try {
      const data = await api("/api/calendar/export?data_from=binusmaya");
      const blob = new Blob([JSON.stringify(data, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `distilled-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      toast(`${data.length} event diekspor ke JSON.`, "ok");
    } catch (error) {
      toast(`Gagal export: ${error.message}`, "err");
    }
  });

  $("#btn-clear").addEventListener("click", async () => {
    if (!confirm("Hapus semua event dari kalender?")) return;
    try {
      const result = await api("/api/calendar/events", { method: "DELETE" });
      await load();
      toast(`${result.cleared} event dihapus.`, "ok");
    } catch (error) {
      toast(error.message, "err");
    }
  });

  $("#btn-sync").addEventListener("click", (event) =>
    busy(event.currentTarget, async () => {
      const result = await api("/api/calendar/sync", {
        method: "POST",
        body: JSON.stringify({
          start: $("#sync-start").value,
          end: $("#sync-end").value,
          location: $("#sync-location").value,
        }),
      });
      await load();
      toast(`${result.days} hari, ${result.added} event baru.`, "ok");
    })
  );

  $("#btn-pick-file").addEventListener("click", () => importFile.click());
  importFile.addEventListener("change", async () => {
    const file = importFile.files && importFile.files[0];
    if (!file) return;
    importText.value = await file.text();
    toast(`File ${file.name} dibaca. Klik Import JSON.`, "ok");
  });

  $("#btn-import").addEventListener("click", (event) =>
    busy(event.currentTarget, async () => {
      if (!importText.value.trim()) {
        toast("Tempel JSON atau pilih file dulu ya.", "err");
        return;
      }
      const result = await api("/api/calendar/import", {
        method: "POST",
        body: JSON.stringify({ text: importText.value }),
      });
      await load();
      toast(`${result.parsed} event terbaca, ${result.added} baru.`, "ok");
    })
  );

  async function loadMailConfig() {
    try {
      const cfg = await api("/api/calendar/mail/config");
      $("#mail-status").textContent = cfg.configured
        ? `${cfg.user} @ ${cfg.host} · ${cfg.mailbox} · auth ${cfg.auth} · polling ${cfg.poll_minutes ? `${cfg.poll_minutes} menit` : "mati"}`
        : "Belum dikonfigurasi. Isi MAIL_IMAP_HOST, MAIL_USER, dan MAIL_PASSWORD (atau MAIL_OAUTH_TOKEN) di .env.";
    } catch (error) {
      $("#mail-status").textContent = `Gagal cek konfigurasi: ${error.message}`;
    }
  }

  $("#btn-mail-fetch").addEventListener("click", (event) =>
    busy(event.currentTarget, async () => {
      const result = await api("/api/calendar/mail/fetch", { method: "POST" });
      await load();

      if (!result.messages.length) {
        $("#mail-results").innerHTML = '<div class="empty">Tidak ada email dengan JSON.</div>';
      } else {
        $("#mail-results").innerHTML = result.messages
          .map(
            (message) => `<div class="day-event">
              <time>${escapeHtml(message.events)} event</time>
              <div>
                <strong>${escapeHtml(message.subject || "(tanpa subjek)")}</strong>
                <span>${escapeHtml(message.from)} · ${escapeHtml(message.attachments.join(", ") || "tanpa attachment")}${message.errors.length ? " · " + escapeHtml(message.errors.join("; ")) : ""}</span>
              </div>
            </div>`
          )
          .join("");
      }

      toast(
        `${result.parsed} event dibaca, ${result.added} baru dari ${result.scanned} email.`,
        "ok"
      );
    })
  );

  $("#sync-start").value = iso(today);
  $("#sync-end").value = iso(new Date(today.getFullYear(), today.getMonth(), today.getDate() + 6));
  loadMailConfig();
  load();
}

/* ------------------------------------------------------------------- boot */
const page = document.body.dataset.page;
if (page === "login") initLogin();
if (page === "dashboard") initDashboard();
if (page === "rooms") initRooms();
if (page === "calendar") initCalendar();
