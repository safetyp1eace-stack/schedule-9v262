/* =========================================================
   9В-262 Schedule Web App — Frontend Controller
   Default theme: Графит Bento (persisted in localStorage)
   ========================================================= */

const THEME_STORAGE_KEY = "schedule_9v262_theme";

const THEMES = [
  {
    id: "bento",
    name: "Графит Bento",
    tag: "Основной",
    desc: "Матовый графит, модульный дашборд и яркий лаймовый акцент",
    bg: "#0F1012",
    fg: "#F4F4F6",
    accent: "#CCF734",
    accentFg: "#0B0C0E",
    metaColor: "#0F1012",
  },
  {
    id: "obsidian",
    name: "Обсидиан Glass",
    tag: "Тёмный",
    desc: "Глубокий ночной фон со стеклом и неоново-ледяными кабинетами",
    bg: "#070B14",
    fg: "#F1F5F9",
    accent: "#38BDF8",
    accentFg: "#06131F",
    metaColor: "#070B14",
  },
  {
    id: "swiss",
    name: "Швейцарский Табло",
    tag: "Светлый",
    desc: "Максимальная чёткость днём, длительность перемен и синие кабинеты",
    bg: "#F2F4F7",
    fg: "#0F172A",
    accent: "#1D4ED8",
    accentFg: "#FFFFFF",
    metaColor: "#F2F4F7",
  },
  {
    id: "frost",
    name: "Утренний Фрост",
    tag: "Светлый",
    desc: "Воздушные карточки с цветными полосками по предметам",
    bg: "#EAF0F8",
    fg: "#172033",
    accent: "#4F46E5",
    accentFg: "#FFFFFF",
    metaColor: "#EAF0F8",
  },
];

const CAT_STRIPE_COLORS = {
  math: "#3B82F6",
  sci: "#10B981",
  it: "#8B5CF6",
  hum: "#F59E0B",
  lang: "#EC4899",
  sport: "#06B6D4",
  obzr: "#64748B",
};

const appState = {
  theme: getSavedTheme(),
  overview: null,
  activeTab: null, // 'today' | 'tomorrow' | 'custom_date' | 'week1' | 'week2'
  customDay: null,
  weekDayIdx: 0,
  weekShowAll: false,
  syncing: false,
  vkModalPhotoIdx: 0,
  vkModalRotation: 0,
  vkModalDay: null,
  toastTimer: null,
};

function getSavedTheme() {
  try {
    const val = localStorage.getItem(THEME_STORAGE_KEY);
    if (THEMES.some((t) => t.id === val)) return val;
  } catch (e) {}
  return "bento";
}

function applyTheme(themeId, notify = false) {
  const found = THEMES.find((t) => t.id === themeId) || THEMES[0];
  appState.theme = found.id;
  document.documentElement.setAttribute("data-theme", found.id);
  const meta = document.getElementById("meta-theme-color");
  if (meta) meta.setAttribute("content", found.metaColor);
  try {
    localStorage.setItem(THEME_STORAGE_KEY, found.id);
  } catch (e) {}
  renderThemeGrid();
  if (appState.overview) renderApp();
  if (notify) showToast(`Тема «${found.name}» сохранена`);
}

function showToast(text) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = text;
  el.classList.remove("hidden");
  clearTimeout(appState.toastTimer);
  appState.toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
}

function openModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("hidden");
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.add("hidden");
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    ["theme-modal", "bells-modal", "vk-modal", "upload-modal"].forEach(closeModal);
  }
});

function esc(str) {
  if (str == null) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function pluralPairs(n) {
  if (n === 0) return "0 пар";
  if (n === 1) return "1 пара";
  if (n >= 2 && n <= 4) return `${n} пары`;
  return `${n} пар`;
}

function formatVkTime(ts) {
  if (!ts) return "";
  try {
    const d = new Date(ts * 1000);
    return d.toLocaleString("ru-RU", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      timeZone: "Europe/Moscow",
    });
  } catch (e) {
    return "";
  }
}

async function loadOverview(keepTab = false) {
  try {
    const res = await fetch("/api/overview", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    appState.overview = data;

    if (!keepTab || !appState.activeTab) {
      appState.activeTab = data.recommended_tab || "today";
      appState.weekDayIdx = Math.min(5, data.today.weekday_index);
    }
    renderApp();
    renderBellsModal();
  } catch (err) {
    document.getElementById("app").innerHTML = `
      <div class="empty-card">
        <div class="empty-title">Не удалось загрузить расписание</div>
        <div class="empty-sub">${esc(err.message)}</div>
        <div style="margin-top:14px">
          <button class="btn-accent" onclick="loadOverview(false)">Попробовать снова</button>
        </div>
      </div>
    `;
  }
}

async function selectCustomDate(dateIso) {
  const ov = appState.overview;
  if (!ov) return;
  if (dateIso === ov.today.date) {
    appState.activeTab = "today";
    renderApp();
    return;
  }
  if (dateIso === ov.tomorrow.date) {
    appState.activeTab = "tomorrow";
    renderApp();
    return;
  }
  try {
    const res = await fetch(`/api/day/${encodeURIComponent(dateIso)}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    appState.customDay = await res.json();
    appState.activeTab = "custom_date";
    renderApp();
  } catch (err) {
    showToast("Ошибка загрузки дня: " + err.message);
  }
}

function setTab(tab) {
  appState.activeTab = tab;
  renderApp();
}

function setWeekDay(idx) {
  appState.weekDayIdx = idx;
  appState.weekShowAll = false;
  renderApp();
}

function toggleWeekShowAll() {
  appState.weekShowAll = !appState.weekShowAll;
  renderApp();
}

async function triggerSync() {
  if (appState.syncing) return;
  appState.syncing = true;
  renderApp();
  try {
    const res = await fetch("/api/sync", { method: "POST" });
    const data = await res.json();
    if (data.status === "waiting_token") {
      showToast("VK токен не задан — можно загрузить скрин вручную");
    } else if (data.status === "throttled") {
      showToast(data.message);
    } else if (data.status === "error") {
      showToast("Ошибка ВК: " + (data.message || "проверь токен"));
    } else if (data.updated_dates && data.updated_dates.length > 0) {
      showToast(`Обновлено из ВК: ${data.updated_dates.join(", ")}`);
    } else {
      showToast("Новых постов в ВК пока нет — всё актуально");
    }
    await loadOverview(true);
  } catch (err) {
    showToast("Ошибка синхронизации");
  } finally {
    appState.syncing = false;
    renderApp();
  }
}

function getCurrentDayPayload() {
  const ov = appState.overview;
  if (!ov) return null;
  if (appState.activeTab === "today") return ov.today;
  if (appState.activeTab === "tomorrow") return ov.tomorrow;
  if (appState.activeTab === "custom_date" && appState.customDay) return appState.customDay;
  return null;
}

/* =========================================================
   MODALS: THEME PICKER, BELLS, VK PHOTOS, MANUAL UPLOAD
   ========================================================= */
function openThemeModal() {
  renderThemeGrid();
  openModal("theme-modal");
}

function renderThemeGrid() {
  const grid = document.getElementById("theme-grid");
  if (!grid) return;
  grid.innerHTML = THEMES.map((t) => {
    const selected = appState.theme === t.id;
    return `
      <button class="theme-card ${selected ? "selected" : ""}" onclick="applyTheme('${t.id}', true)">
        <div class="theme-preview" style="background:${t.bg}; color:${t.fg}">
          <span>9В-262</span>
          <span style="background:${t.accent}; color:${t.accentFg}; padding:3px 8px; border-radius:6px;">каб. 146</span>
        </div>
        <div class="theme-card-name">
          <span>${esc(t.name)}</span>
          <span class="tab-badge">${selected ? "Выбрано ✓" : esc(t.tag)}</span>
        </div>
        <div class="theme-card-desc">${esc(t.desc)}</div>
      </button>
    `;
  }).join("");
}

function renderBellsModal() {
  const list = document.getElementById("bells-list");
  if (!list || !appState.overview) return;
  const bells = appState.overview.bells;
  list.innerHTML = Object.keys(bells)
    .map((k) => {
      const b = bells[k];
      return `
        <div class="bell-row">
          <div style="display:flex;align-items:center;gap:10px;">
            <span class="pair-num">${esc(k)} пара</span>
            <span class="mono" style="font-weight:800;font-size:14px;">${esc(b.start)} — ${esc(b.end)}</span>
          </div>
          <span style="font-size:12px;color:var(--text-muted);">
            ${b.break_after ? `перемена ${esc(b.break_after)}` : "конец дня"}
          </span>
        </div>
      `;
    })
    .join("");
}

function openVkModalForDay(dayObj) {
  const ov = appState.overview;
  const target = dayObj || getCurrentDayPayload() || (ov ? ov.tomorrow : null);
  appState.vkModalDay = target;
  appState.vkModalPhotoIdx = 0;
  appState.vkModalRotation = 0;
  renderVkModal();
  openModal("vk-modal");
}

function setVkModalPhoto(idx) {
  appState.vkModalPhotoIdx = idx;
  appState.vkModalRotation = 0;
  renderVkModal();
}

function rotateVkModalPhoto() {
  appState.vkModalRotation = (appState.vkModalRotation + 90) % 360;
  const img = document.getElementById("vk-lightbox-img");
  if (img) {
    img.style.transform = `rotate(${appState.vkModalRotation}deg)`;
  }
}

function renderVkModal() {
  const day = appState.vkModalDay;
  const titleEl = document.getElementById("vk-modal-title");
  const subEl = document.getElementById("vk-modal-sub");
  const bodyEl = document.getElementById("vk-modal-body");
  if (!day || !bodyEl) return;

  titleEl.textContent = `Пост ВК · ${day.date_display} (${day.week_number} неделя)`;
  const postTime = day.vk_post_date ? `Опубликовано ${formatVkTime(day.vk_post_date)}` : "Источник: МИС, ЛиДС";
  subEl.textContent = `${postTime} · Замен по колледжу: ${day.all_substitutions_count || 0} · Для 9В-262: ${day.substitutions_count || 0}`;

  const photos = day.vk_photos || [];
  if (photos.length > 0) {
    const idx = Math.min(appState.vkModalPhotoIdx, photos.length - 1);
    const tabs = `
      <div class="vk-photo-tabs" style="justify-content:space-between;flex-wrap:wrap;">
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          ${
            photos.length > 1
              ? photos
                  .map(
                    (_, i) => `
                  <button class="tab-btn ${i === idx ? "active" : ""}" onclick="setVkModalPhoto(${i})">
                    ${i === 0 ? "1/2 · Кабинеты" : i === 1 ? "2/2 · Лист замен" : `Фото ${i + 1}`}
                  </button>
                `
                  )
                  .join("")
              : ""
          }
        </div>
        <button class="btn-outline-sm" onclick="rotateVkModalPhoto()">Повернуть 90° ↻</button>
      </div>
    `;
    bodyEl.innerHTML = `
      ${tabs}
      <div class="vk-img-wrap">
        <img id="vk-lightbox-img" src="${esc(photos[idx])}" alt="Фото расписания из ВК" style="transition:transform 0.2s ease;" />
      </div>
    `;
  } else {
    // Summary of rooms even when seeded without photo file
    const roomCards = (day.lessons || [])
      .map(
        (l) => `
        <div class="bell-row">
          <div>
            <span class="pair-num">${l.pair} пара</span>
            <strong style="margin-left:8px;">${esc(l.subject)}</strong>
          </div>
          <span class="mono" style="font-weight:800;color:var(--accent);">
            ${l.room ? `каб. ${esc(l.room)}` : "—"}
          </span>
        </div>
      `
      )
      .join("");
    bodyEl.innerHTML = `
      <div class="vk-empty-box">
        <p style="margin:0 0 12px;">
          Картинки появятся здесь автоматически сразу после подключения <b>VK_SERVICE_TOKEN</b> (или если загрузить скрины через кнопку «Загрузить скрины»).
        </p>
        <div style="display:flex;flex-direction:column;gap:8px;">${roomCards}</div>
      </div>
    `;
  }
}

function openUploadModal() {
  const ov = appState.overview;
  const curDay = getCurrentDayPayload() || (ov ? ov.tomorrow : null);
  const dateInput = document.getElementById("manual-date");
  const weekInput = document.getElementById("manual-week");
  const pinWrap = document.getElementById("pin-field-wrap");
  const aiHint = document.getElementById("upload-ai-hint");

  if (curDay && dateInput) dateInput.value = curDay.date;
  if (curDay && weekInput) weekInput.value = String(curDay.week_number || "");
  if (ov && pinWrap) {
    pinWrap.classList.toggle("hidden", !ov.sync.admin_pin_required);
  }
  if (ov && aiHint) {
    aiHint.textContent = ov.sync.ocr_available
      ? "Встроенный OCR активен: просто прикрепи 1–2 скрина из ВК и нажми «Сохранить» — кабинеты и замены распознаются автоматически!"
      : "Прикрепи скрины для просмотра и впиши кабинеты ниже вручную.";
  }

  for (let p = 1; p <= 6; p++) {
    const inp = document.getElementById(`r-pair-${p}`);
    if (!inp) continue;
    const found = curDay ? (curDay.lessons || []).find((l) => l.pair === p) : null;
    inp.value = found && found.room ? found.room : "";
  }
  document.getElementById("manual-msg").textContent = "";
  openModal("upload-modal");
}

async function submitManualUpdate(e) {
  e.preventDefault();
  const form = e.target;
  const btn = document.getElementById("manual-submit-btn");
  const msg = document.getElementById("manual-msg");
  const fd = new FormData(form);

  const rooms = {};
  let hasManualRoom = false;
  for (let p = 1; p <= 6; p++) {
    const val = (document.getElementById(`r-pair-${p}`)?.value || "").trim();
    if (val) {
      rooms[String(p)] = val;
      hasManualRoom = true;
    }
  }
  const hasFiles = (document.getElementById("manual-files")?.files?.length || 0) > 0;
  if (hasManualRoom) {
    fd.set("rooms_json", JSON.stringify(rooms));
  } else if (!hasFiles) {
    msg.textContent = "Прикрепи скриншот или заполни хотя бы один кабинет";
    msg.style.color = "var(--sub-text)";
    return;
  }

  btn.disabled = true;
  btn.textContent = "Сохраняем…";
  msg.textContent = "";

  try {
    const res = await fetch("/api/manual-update", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
    closeModal("upload-modal");
    showToast(data.mode === "ai" ? "Скрины распознаны ИИ и сохранены!" : "Расписание обновлено!");
    await loadOverview(true);
  } catch (err) {
    msg.textContent = err.message;
    msg.style.color = "var(--sub-text)";
  } finally {
    btn.disabled = false;
    btn.textContent = "Сохранить";
  }
}

/* =========================================================
   RENDERING ENGINE
   ========================================================= */
function renderLessonCard(l, nextLesson) {
  const stripeColor = CAT_STRIPE_COLORS[l.category] || CAT_STRIPE_COLORS.obzr;
  const classes = [
    "lesson-card",
    l.state === "active" ? "is-active" : "",
    l.state === "done" ? "is-done" : "",
    l.is_substitution ? "is-sub" : "",
    l.is_cancelled ? "is-cancelled" : "",
  ]
    .filter(Boolean)
    .join(" ");

  let roomHtml = "";
  if (l.is_cancelled) {
    roomHtml = `<span class="room-badge is-cancelled">Пара снята</span>`;
  } else if (l.room) {
    const cls = l.is_remote ? "is-remote" : l.is_substitution ? "is-sub" : "";
    const label = l.is_remote ? esc(l.room) : `каб. ${esc(l.room)}`;
    roomHtml = `<span class="room-badge ${cls}">${label}</span>`;
  } else {
    roomHtml = `<span class="room-badge is-pending">Ждём пост ВК</span>`;
  }

  const subBadge = l.is_substitution
    ? `<div class="sub-pill">⚡ ${esc(l.sub_note || "Замена из ВК")}</div>`
    : "";

  const progressHtml =
    l.state === "active"
      ? `
        <div class="progress-wrap">
          <div class="progress-label">
            <span>Идёт сейчас</span>
            <span class="mono">осталось ${l.minutes_left} мин</span>
          </div>
          <div class="progress-track">
            <div class="progress-fill" style="width:${l.progress}%"></div>
          </div>
        </div>
      `
      : "";

  // Layout adapts slightly for Bento (top row + body) vs list themes (left time + body + right room)
  const isBento = appState.theme === "bento";

  const cardHtml = isBento
    ? `
      <article class="${classes}">
        <div class="lesson-top">
          <div class="pair-meta">
            <span class="pair-num">#${l.pair}</span>
            <span class="pair-time">${esc(l.start)} – ${esc(l.end)}</span>
          </div>
          ${roomHtml}
        </div>
        <div class="lesson-body">
          ${subBadge}
          <div class="lesson-subject">${esc(l.subject)}</div>
          ${l.old_subject ? `<div class="lesson-old">Было: ${esc(l.old_subject)}</div>` : ""}
          <div class="lesson-teacher">
            <span>${esc(l.teacher)}</span>
            ${l.subgroups ? `<span class="subgroups-tag">2 подгруппы</span>` : ""}
          </div>
          ${progressHtml}
        </div>
      </article>
    `
    : `
      <article class="${classes}">
        <div class="cat-stripe" style="background:${l.is_substitution ? "#F59E0B" : stripeColor}"></div>
        <div style="display:flex;align-items:flex-start;gap:14px;min-width:0;flex:1;">
          <div style="flex-shrink:0;min-width:68px;">
            <span class="pair-num">${l.pair} пара</span>
            <div class="pair-time" style="margin-top:6px;">${esc(l.start)}</div>
            <div class="pair-time" style="opacity:0.65;">${esc(l.end)}</div>
          </div>
          <div class="lesson-body">
            ${subBadge}
            <div class="lesson-subject">${esc(l.subject)}</div>
            ${l.old_subject ? `<div class="lesson-old">Было: ${esc(l.old_subject)}</div>` : ""}
            <div class="lesson-teacher">
              <span>${esc(l.teacher)}</span>
              ${l.subgroups ? `<span class="subgroups-tag">2 подгруппы</span>` : ""}
            </div>
            ${progressHtml}
          </div>
        </div>
        <div style="flex-shrink:0;">${roomHtml}</div>
      </article>
    `;

  const breakHtml =
    nextLesson && nextLesson.pair === l.pair + 1 && l.break_after
      ? `<div class="break-bar">Перемена ${esc(l.break_after)}</div>`
      : "";

  return cardHtml + breakHtml;
}

function renderStaticWeekView(weekNum) {
  const days = appState.overview.weeks[String(weekNum)] || [];
  const activeDay = days[appState.weekDayIdx] || days[0];

  const dayTabs = `
    <div class="day-strip six-col">
      ${days
        .map(
          (d, idx) => `
        <button class="day-pill ${!appState.weekShowAll && appState.weekDayIdx === idx ? "active" : ""}" onclick="setWeekDay(${idx})">
          <span class="day-pill-wd">${esc(d.weekday_short)}</span>
          <span class="day-pill-num">${d.lessons_count}</span>
        </button>
      `
        )
        .join("")}
    </div>
  `;

  if (appState.weekShowAll) {
    return `
      ${dayTabs}
      <div class="day-heading">
        <div>
          <h2 class="day-title">Вся ${weekNum} неделя (${weekNum === 1 ? "нечётная" : "чётная"})</h2>
          <div class="day-meta">Основное расписание группы ${esc(appState.overview.group_name)}</div>
        </div>
        <button class="chip-btn" onclick="toggleWeekShowAll()">По одному дню</button>
      </div>
      <div class="week-overview-grid">
        ${days
          .map(
            (d) => `
          <div class="week-day-box">
            <div class="week-day-head">
              <span class="week-day-title">${esc(d.weekday_name)}</span>
              <span class="mono" style="font-size:11px;color:var(--text-muted);">${d.time_span || "Выходной"}</span>
            </div>
            ${
              d.lessons.length === 0
                ? `<div style="font-size:13px;color:var(--text-dim);padding:6px 0;">Пар нет — выходной</div>`
                : d.lessons
                    .map(
                      (l) => `
                  <div class="week-mini-row">
                    <span class="week-mini-time">${l.pair}. ${esc(l.start)}</span>
                    <div class="week-mini-subj">
                      <div>${esc(l.subject)}</div>
                      <div class="week-mini-teacher">${esc(l.teacher)}</div>
                    </div>
                  </div>
                `
                    )
                    .join("")
            }
          </div>
        `
          )
          .join("")}
      </div>
    `;
  }

  return `
    ${dayTabs}
    <div class="day-heading">
      <div>
        <h2 class="day-title">${esc(activeDay.weekday_name)}</h2>
        <div class="day-meta">Основное расписание · ${weekNum} неделя (${weekNum === 1 ? "нечётная" : "чётная"})</div>
      </div>
      <div style="display:flex;align-items:center;gap:8px;">
        ${activeDay.time_span ? `<span class="day-span-pill">${esc(activeDay.time_span)}</span>` : ""}
        <button class="chip-btn" onclick="toggleWeekShowAll()">Вся неделя</button>
      </div>
    </div>
    ${
      activeDay.lessons.length === 0
        ? `
          <div class="empty-card">
            <div class="empty-title">Выходной день</div>
            <div class="empty-sub">В ${esc(activeDay.weekday_name.toLowerCase())} у группы ${esc(appState.overview.group_name)} пар нет</div>
          </div>
        `
        : `<div class="lessons-grid">${activeDay.lessons
            .map((l, i) => renderLessonCard(l, activeDay.lessons[i + 1]))
            .join("")}</div>`
    }
  `;
}

function renderApp() {
  const ov = appState.overview;
  if (!ov) return;

  const curTheme = THEMES.find((t) => t.id === appState.theme) || THEMES[0];
  const dayPayload = getCurrentDayPayload();
  const isWeekView = appState.activeTab === "week1" || appState.activeTab === "week2";

  const tomorrowLabel = ov.tomorrow_is_sunday ? "Понедельник" : "Завтра";
  const tomorrowShortDate = ov.tomorrow.date.slice(8, 10) + "." + ov.tomorrow.date.slice(5, 7);
  const tomorrowStatusText = ov.tomorrow.substitutions_count > 0
    ? `Есть замены (${ov.tomorrow.substitutions_count})!`
    : ov.tomorrow.has_rooms
    ? "Кабинеты готовы ✓"
    : ov.tomorrow.lessons_count === 0
    ? "Выходной"
    : "Ждём пост из ВК";

  const displayWeek = dayPayload
    ? dayPayload.week_number
    : appState.activeTab === "week1"
    ? 1
    : 2;

  // Smart notification banner
  let bannerHtml = "";
  if (appState.activeTab === "today" && ov.today.live_banner) {
    bannerHtml = `
      <div class="smart-banner">
        <div class="smart-banner-left">
          <span class="live-dot"></span>
          <span><b>${esc(ov.today.live_banner.text)}</b>${ov.today.live_banner.room ? ` · каб. ${esc(ov.today.live_banner.room)}` : ""}</span>
        </div>
        <span class="mono" style="font-size:12px;font-weight:800;">${esc(ov.now_hhmm)}</span>
      </div>
    `;
  } else if (appState.activeTab === "today" && ov.tomorrow.has_rooms) {
    bannerHtml = `
      <div class="smart-banner clickable" onclick="setTab('tomorrow')">
        <div class="smart-banner-left">
          <span class="live-dot"></span>
          <span>На <b>${tomorrowLabel.toLowerCase()} (${esc(ov.tomorrow.weekday_short)}, ${tomorrowShortDate})</b> уже выложили кабинеты — не надо ждать 00:00</span>
        </div>
        <span class="smart-banner-cta">Смотреть</span>
      </div>
    `;
  } else if (appState.activeTab === "tomorrow" && ov.auto_reason && ov.recommended_tab === "tomorrow") {
    bannerHtml = `
      <div class="smart-banner">
        <div class="smart-banner-left">
          <span class="live-dot"></span>
          <span>${esc(ov.auto_reason)}</span>
        </div>
        <button class="btn-outline-sm" onclick="setTab('today')">Сегодня</button>
      </div>
    `;
  }

  // Rolling 7-day calendar strip (for Today / Tomorrow / Custom Date)
  const rollingStrip = !isWeekView
    ? `
      <div class="day-strip">
        ${ov.upcoming_days
          .map((d) => {
            const isSel = dayPayload && dayPayload.date === d.date;
            return `
              <button class="day-pill ${isSel ? "active" : ""}" onclick="selectCustomDate('${d.date}')">
                <span class="day-pill-wd">${esc(d.weekday_short)}</span>
                <span class="day-pill-num">${d.day_num}</span>
                <span class="day-pill-dots">
                  ${d.has_rooms ? `<span class="dot-room" title="Есть кабинеты из ВК"></span>` : ""}
                  ${d.substitutions_count > 0 ? `<span class="dot-sub" title="Есть замены"></span>` : ""}
                </span>
              </button>
            `;
          })
          .join("")}
      </div>
    `
    : "";

  // Main Content Area
  let mainHtml = "";
  if (isWeekView) {
    mainHtml = renderStaticWeekView(appState.activeTab === "week1" ? 1 : 2);
  } else if (dayPayload) {
    const vkInfoLine = dayPayload.has_vk_data
      ? dayPayload.substitutions_count > 0
        ? `ВК · есть замены для 9В-262 (${dayPayload.substitutions_count})`
        : dayPayload.has_rooms
        ? `Кабинеты из ВК · замен для 9В-262 нет (по колледжу: ${dayPayload.all_substitutions_count})`
        : `Пост ВК загружен · посмотри оригинал фото`
      : `Основное расписание · кабинеты подтянутся, как только выйдет пост ВК`;

    mainHtml = `
      <div class="day-heading">
        <div>
          <h2 class="day-title">${esc(dayPayload.date_display)}</h2>
          <div class="day-meta">
            <span>${esc(dayPayload.week_label)}</span>
            <span>·</span>
            <span>${esc(vkInfoLine)}</span>
          </div>
        </div>
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          ${
            dayPayload.time_span
              ? `<span class="day-span-pill">${pluralPairs(dayPayload.lessons_count)} · ${esc(dayPayload.time_span)}</span>`
              : `<span class="day-span-pill">Выходной</span>`
          }
          <button class="chip-btn" onclick="openVkModalForDay()">Фото из ВК</button>
        </div>
      </div>

      ${
        dayPayload.lessons.length === 0
          ? `
            <div class="empty-card">
              <div class="empty-title">${esc(dayPayload.weekday_name)} — выходной</div>
              <div class="empty-sub">У группы ${esc(ov.group_name)} в этот день пар нет. Можно выспаться!</div>
            </div>
          `
          : `<div class="lessons-grid">${dayPayload.lessons
              .map((l, idx) => renderLessonCard(l, dayPayload.lessons[idx + 1]))
              .join("")}</div>`
      }
    `;
  }

  document.getElementById("app").innerHTML = `
    <!-- Top Utility Bar -->
    <div class="utility-bar">
      <div class="utility-left">
        <span class="mono" style="font-weight:700;">СПб ${esc(ov.now_hhmm)}</span>
        <span>·</span>
        <span>${ov.sync.vk_configured ? "Авто-ВК включён" : "Ручной / демо-режим ВК"}</span>
      </div>
      <div class="utility-right">
        <button class="chip-btn" onclick="openModal('bells-modal')">Звонки</button>
        <button class="chip-btn" onclick="openUploadModal()">+ Скрин / Каб.</button>
        <button class="chip-btn" onclick="triggerSync()" ${appState.syncing ? "disabled" : ""}>
          <span class="${appState.syncing ? "spin" : ""}">↻</span>
          <span>${appState.syncing ? "Проверяем…" : "Обновить ВК"}</span>
        </button>
        <button class="chip-btn" onclick="openThemeModal()" title="Сменить стиль сайта">
          <span class="swatch-dot"></span>
          <span>${esc(curTheme.name)}</span>
        </button>
      </div>
    </div>

    <!-- Top Bento Dashboard -->
    <section class="bento-hero">
      <div class="bento-tile bento-tile-wide">
        <div>
          <div class="group-code">${esc(ov.group_name)}</div>
          <div class="group-sub">${esc(ov.college_name)}</div>
        </div>
        <div>
          <div class="week-pill">${displayWeek} НЕДЕЛЯ</div>
          <div class="week-sub">${displayWeek === 2 ? "Чётная" : "Нечётная"}</div>
        </div>
      </div>

      <button class="bento-tile interactive" onclick="setTab('tomorrow')">
        <div class="tile-kicker">
          <span>${tomorrowLabel}</span>
          ${ov.tomorrow.has_rooms ? `<span class="live-dot"></span>` : ""}
        </div>
        <div>
          <div class="tile-main">${tomorrowShortDate} · ${esc(ov.tomorrow.weekday_short)}</div>
          <div class="tile-foot ${ov.tomorrow.has_rooms ? "accent" : ""}">${esc(tomorrowStatusText)}</div>
        </div>
      </button>

      <button class="bento-tile interactive" onclick="openVkModalForDay()">
        <div class="tile-kicker">
          <span>Группа ВК</span>
          <span>↗</span>
        </div>
        <div>
          <div class="tile-main">МИС, ЛиДС</div>
          <div class="tile-foot">Кабинеты и замены</div>
        </div>
      </button>
    </section>

    ${bannerHtml}

    <!-- Main Navigation Tabs -->
    <nav class="nav-row">
      <div class="tabs-bar">
        <button class="tab-btn ${appState.activeTab === "today" ? "active" : ""}" onclick="setTab('today')">
          <span>Сегодня</span>
          <span class="tab-badge">${esc(ov.today.weekday_short)}</span>
        </button>
        <button class="tab-btn ${appState.activeTab === "tomorrow" ? "active" : ""}" onclick="setTab('tomorrow')">
          <span>${tomorrowLabel}</span>
          ${
            ov.tomorrow.substitutions_count > 0
              ? `<span class="tab-badge sub-alert">замена!</span>`
              : ov.tomorrow.has_rooms
              ? `<span class="tab-badge">каб. ✓</span>`
              : `<span class="tab-badge">${tomorrowShortDate}</span>`
          }
        </button>
        <button class="tab-btn ${appState.activeTab === "week1" ? "active" : ""}" onclick="setTab('week1')">
          <span>1 неделя</span>
        </button>
        <button class="tab-btn ${appState.activeTab === "week2" ? "active" : ""}" onclick="setTab('week2')">
          <span>2 неделя</span>
        </button>
      </div>
    </nav>

    ${rollingStrip}

    <main>${mainHtml}</main>

    <footer class="footer-bar">
      <div>
        Расписание ${esc(ov.group_name)} · Источник: <a href="${esc(ov.vk_group_url)}" target="_blank" rel="noopener" style="text-decoration:underline;">vk.com/club187395167</a>
      </div>
      <div class="footer-actions">
        <span>Стиль «${esc(curTheme.name)}» сохранён в браузере</span>
      </div>
    </footer>
  `;
}

// Initial boot + auto-refresh every 60 seconds so live progress & new VK posts appear automatically
loadOverview(false);
setInterval(() => loadOverview(true), 60000);
