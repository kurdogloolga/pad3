"use strict";

const API_BASE = "/api";
const SESSION_KEY = "learn.session";
const SVG_NS = "http://www.w3.org/2000/svg";

const state = {
  session: loadSession(),
  profile: null,
  renderId: 0,
  pollTimer: null,
};

class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

/* ---------- Session ---------- */

function loadSession() {
  try {
    const session = JSON.parse(sessionStorage.getItem(SESSION_KEY));
    if (session && session.token && session.role && session.expiresAt > Date.now()) return session;
  } catch (error) {
    /* ignore corrupted storage */
  }
  sessionStorage.removeItem(SESSION_KEY);
  return null;
}

function saveSession(session) {
  state.session = session;
  if (session) sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
  else sessionStorage.removeItem(SESSION_KEY);
}

function isAdmin() {
  return Boolean(state.session && state.session.role === "admin");
}

function logout(expired = false) {
  saveSession(null);
  state.profile = null;
  if (location.hash) history.replaceState(null, "", location.pathname + location.search);
  renderApp();
  if (expired) toast("Сессия истекла. Войдите снова.", "error");
}

/* ---------- DOM helpers ---------- */

function h(tag, props, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") element.className = value;
    else if (key.startsWith("on")) element.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "value") element.value = value;
    else if (key === "checked") element.checked = Boolean(value);
    else if (value === true) element.setAttribute(key, "");
    else element.setAttribute(key, value);
  }
  append(element, children);
  return element;
}

function append(element, children) {
  for (const child of [children].flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return element;
}

const ICONS = {
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M14 14h7v7h-7z M3 14h7v7H3z",
  book: "M4 19.5A2.5 2.5 0 0 1 6.5 17H20 M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z",
  bell: "M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9 M13.73 21a2 2 0 0 1-3.46 0",
  user: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2 M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
  settings: "M4 21v-7 M4 10V3 M12 21v-9 M12 8V3 M20 21v-5 M20 12V3 M1 14h6 M9 8h6 M17 16h6",
  logout: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4 M16 17l5-5-5-5 M21 12H9",
  check: "M20 6L9 17l-5-5",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z M21 21l-4.35-4.35",
  plus: "M12 5v14 M5 12h14",
  arrowLeft: "M19 12H5 M12 19l-7-7 7-7",
  arrowRight: "M5 12h14 M12 5l7 7-7 7",
  lock: "M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4",
  layers: "M12 2L2 7l10 5 10-5-10-5z M2 17l10 5 10-5 M2 12l10 5 10-5",
  chevron: "M6 9l6 6 6-6",
  award: "M12 15a7 7 0 1 0 0-14 7 7 0 0 0 0 14z M8.21 13.89L7 23l5-3 5 3-1.21-9.12",
  eye: "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  eyeOff: "M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94 M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19 M1 1l22 22",
  edit: "M12 20h9 M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z",
  clock: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 6v6l4 2",
  inbox: "M22 12h-6l-2 3h-4l-2-3H2 M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z",
  play: "M6 4l14 8-14 8V4z",
  alert: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 8v4 M12 16h.01",
  info: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 16v-4 M12 8h.01",
  x: "M18 6L6 18 M6 6l12 12",
  external: "M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6 M15 3h6v6 M10 14L21 3",
  target: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 18a6 6 0 1 0 0-12 6 6 0 0 0 0 12z M12 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  zap: "M13 2L3 14h9l-1 8 10-12h-9l1-8z",
};

function icon(name, extraClass = "") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", `icon ${extraClass}`.trim());
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG_NS, "path");
  path.setAttribute("d", ICONS[name] || ICONS.info);
  svg.append(path);
  return svg;
}

function plural(count, forms) {
  const n = Math.abs(count) % 100;
  const last = n % 10;
  if (n > 10 && n < 20) return forms[2];
  if (last > 1 && last < 5) return forms[1];
  if (last === 1) return forms[0];
  return forms[2];
}

const lessonsLabel = (count) => `${count} ${plural(count, ["урок", "урока", "уроков"])}`;
const coursesLabel = (count) => `${count} ${plural(count, ["курс", "курса", "курсов"])}`;

function displayName() {
  const name = state.profile && state.profile.display_name;
  if (name) return name;
  if (!state.session) return "";
  const local = state.session.email.split("@")[0];
  return local.charAt(0).toUpperCase() + local.slice(1);
}

function initials(text) {
  const words = String(text || "?").replace(/[@._-]+/g, " ").trim().split(/\s+/);
  return words.slice(0, 2).map((word) => word.charAt(0).toUpperCase()).join("") || "?";
}

const PALETTES = [
  ["#6366f1", "#22d3ee"],
  ["#f43f5e", "#f59e0b"],
  ["#10b981", "#0ea5e9"],
  ["#8b5cf6", "#ec4899"],
  ["#0ea5e9", "#6366f1"],
  ["#f97316", "#e11d48"],
];

function paint(element, id) {
  const [from, to] = PALETTES[Math.abs(Number(id) - 1) % PALETTES.length];
  element.style.setProperty("--c1", from);
  element.style.setProperty("--c2", to);
  return element;
}

function courseCover(course, extraClass = "") {
  const letter = String(course.title || "?").trim().charAt(0).toUpperCase();
  return paint(
    h("div", { class: `cover ${extraClass}`.trim(), "aria-hidden": "true" }, h("span", { class: "cover-letter" }, letter), icon("book", "cover-icon")),
    course.id,
  );
}

function chip(text, tone = "", iconName = null) {
  return h("span", { class: `chip ${tone}`.trim() }, iconName ? icon(iconName) : null, text);
}

function toast(message, kind = "info") {
  const icons = { success: "check", error: "alert", info: "info" };
  const node = h(
    "div",
    { class: `toast ${kind}`, role: kind === "error" ? "alert" : "status" },
    icon(icons[kind] || "info"),
    h("span", {}, message),
    h("button", { class: "toast-close", type: "button", "aria-label": "Закрыть", onclick: () => node.remove() }, icon("x")),
  );
  document.getElementById("toasts").append(node);
  setTimeout(() => node.remove(), 5000);
}

function parseDate(value) {
  if (!value) return null;
  const date = new Date(String(value).replace(" ", "T") + "Z");
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatDate(value, dateOnly = false) {
  const date = parseDate(value);
  if (!date) return "";
  return dateOnly
    ? date.toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" })
    : date.toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" });
}

function relativeTime(value) {
  const date = parseDate(value);
  if (!date) return "";
  const seconds = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) return "только что";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} ${plural(minutes, ["минуту", "минуты", "минут"])} назад`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} ${plural(hours, ["час", "часа", "часов"])} назад`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days} ${plural(days, ["день", "дня", "дней"])} назад`;
  return formatDate(value, true);
}

async function withBusy(button, task) {
  button.disabled = true;
  button.classList.add("busy");
  try {
    return await task();
  } finally {
    button.disabled = false;
    button.classList.remove("busy");
  }
}

function loadingView() {
  const card = () => h("div", { class: "card sk-card" }, h("div", { class: "skeleton sk-cover" }), h("div", { class: "skeleton sk-line" }), h("div", { class: "skeleton sk-line short" }));
  return h(
    "div",
    { class: "stack", "aria-busy": "true", "aria-label": "Загрузка" },
    h("div", { class: "skeleton sk-title" }),
    h("div", { class: "grid" }, card(), card(), card()),
  );
}

function errorView(error) {
  return h(
    "div",
    { class: "card state-box error-state", role: "alert" },
    h("span", { class: "state-icon danger" }, icon("alert")),
    h("h3", {}, "Не удалось загрузить данные"),
    h("p", {}, error.message || "Неизвестная ошибка"),
    h("button", { class: "btn secondary", type: "button", onclick: () => renderApp() }, "Повторить"),
  );
}

function emptyView(iconName, title, text, action) {
  return h("div", { class: "card state-box" }, h("span", { class: "state-icon" }, icon(iconName)), h("h3", {}, title), h("p", {}, text), action || null);
}

let fieldCounter = 0;

function field(label, control, { hint = null, target = control, counter = false } = {}) {
  const id = `f-${++fieldCounter}`;
  target.id = id;
  const parts = [h("label", { for: id }, label), control];
  const below = [];
  if (hint) below.push(hint.nodeType ? hint : h("span", { class: "hint" }, hint));
  if (counter && target.maxLength > 0) {
    const count = h("span", { class: "counter" });
    const update = () => {
      count.textContent = `${target.value.length} / ${target.maxLength}`;
    };
    target.addEventListener("input", update);
    update();
    below.push(count);
  }
  if (below.length) parts.push(h("div", { class: "field-foot" }, below));
  return h("div", { class: "field" }, parts);
}

function progressBar(done, total, compact = false) {
  const percent = total ? Math.round((done / total) * 100) : 0;
  const fill = h("div", { class: "bar-fill" });
  fill.style.width = `${percent}%`;
  return h(
    "div",
    { class: `progress ${compact ? "compact" : ""}`.trim() },
    h("div", { class: "bar", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": percent, "aria-label": "Прогресс курса" }, fill),
    h("span", { class: "progress-label" }, total ? `${percent}%` : "—"),
  );
}

function progressRing(percent) {
  const radius = 34;
  const length = 2 * Math.PI * radius;
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 80 80");
  svg.setAttribute("class", "ring");
  svg.setAttribute("aria-hidden", "true");
  for (const [cls, offset] of [["ring-track", 0], ["ring-fill", length * (1 - percent / 100)]]) {
    const circle = document.createElementNS(SVG_NS, "circle");
    circle.setAttribute("class", cls);
    circle.setAttribute("cx", "40");
    circle.setAttribute("cy", "40");
    circle.setAttribute("r", String(radius));
    circle.setAttribute("stroke-dasharray", String(length));
    circle.setAttribute("stroke-dashoffset", String(offset));
    svg.append(circle);
  }
  return h("div", { class: "ring-wrap" }, svg, h("span", { class: "ring-value" }, `${percent}%`));
}

function statTile(iconName, value, label, tone = "") {
  return h("div", { class: `card stat ${tone}`.trim() }, h("span", { class: "stat-icon" }, icon(iconName)), h("div", {}, h("div", { class: "stat-value" }, value), h("div", { class: "stat-label" }, label)));
}

function pageHead(title, subtitle, aside, eyebrow) {
  return h(
    "div",
    { class: "page-head" },
    h("div", {}, eyebrow ? h("div", { class: "eyebrow" }, eyebrow) : null, h("h1", {}, title), subtitle ? h("p", {}, subtitle) : null),
    aside || null,
  );
}

function segmented(options, current, onChange) {
  const buttons = options.map(([value, label]) =>
    h(
      "button",
      {
        type: "button",
        class: value === current ? "active" : "",
        "aria-pressed": String(value === current),
        onclick: (event) => {
          for (const button of buttons) {
            button.classList.toggle("active", button === event.currentTarget);
            button.setAttribute("aria-pressed", String(button === event.currentTarget));
          }
          onChange(value);
        },
      },
      label,
    ),
  );
  return h("div", { class: "segmented", role: "group" }, buttons);
}

/* ---------- API ---------- */

const KNOWN_ERRORS = {
  "Invalid email or password": "Неверный email или пароль.",
  "An account with this email already exists": "Аккаунт с таким email уже существует. Попробуйте войти.",
  "Already enrolled in this course": "Вы уже записаны на этот курс.",
  "Course not found": "Курс не найден.",
  "Lesson not found in this course": "Такого урока нет в курсе. Обновите страницу.",
  "Administrator role required": "Это действие доступно только администратору.",
  "Bearer token required": "Нужно войти в аккаунт.",
  "Invalid or expired access token": "Сессия недействительна. Войдите снова.",
  "Enroll in the course before tracking progress": "Сначала запишитесь на курс.",
  "Database temporarily unavailable": "База данных временно недоступна. Попробуйте позже.",
  "Backend service is unavailable": "Сервис временно недоступен. Попробуйте позже.",
  "Backend service timed out": "Сервис не ответил вовремя. Попробуйте ещё раз.",
  "Course service is unavailable": "Сервис курсов недоступен. Попробуйте позже.",
  "Course service timed out": "Сервис курсов не ответил вовремя. Попробуйте ещё раз.",
  "Course service returned an unexpected response": "Сервис курсов ответил с ошибкой. Попробуйте позже.",
  "Enrollment service is unavailable": "Сервис записей недоступен. Попробуйте позже.",
  "Enrollment service timed out": "Сервис записей не ответил вовремя. Попробуйте ещё раз.",
  "Enrollment service returned an unexpected response": "Сервис записей ответил с ошибкой. Попробуйте позже.",
  "Request body is too large": "Слишком большой объём данных.",
  "Too many requests": "Слишком много запросов. Подождите минуту и попробуйте снова.",
  "At least one field must be provided": "Измените хотя бы одно поле.",
};

const FIELD_NAMES = {
  email: "Email",
  password: "Пароль",
  title: "Название",
  description: "Описание",
  content: "Содержание",
  display_name: "Имя",
  bio: "О себе",
  course_id: "Курс",
  lesson_id: "Урок",
};

function describeError(status, data) {
  const detail = data && data.detail;
  if (typeof detail === "string") return KNOWN_ERRORS[detail] || detail;
  if (Array.isArray(detail) && detail.length) {
    const fields = detail.map((item) => (item.loc || []).slice(1).join(".")).filter(Boolean);
    const names = [...new Set(fields)].map((name) => FIELD_NAMES[name] || name);
    return `Проверьте ${names.length > 1 ? "поля" : "поле"}${names.length ? ` «${names.join("», «")}»` : ""}.`;
  }
  if (status === 404) return "Не найдено.";
  if (status === 504) return "Сервис не ответил вовремя. Попробуйте ещё раз.";
  if (status >= 500) return "Ошибка сервера. Попробуйте позже.";
  return `Ошибка запроса (${status}).`;
}

async function api(path, { method = "GET", body, auth = true, token = null } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const bearer = token || (auth && state.session ? state.session.token : null);
  if (bearer) headers.Authorization = `Bearer ${bearer}`;

  let response;
  try {
    response = await fetch(API_BASE + path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (error) {
    throw new ApiError(0, "Нет соединения с сервером. Проверьте, что платформа запущена.");
  }

  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      data = null;
    }
  }
  if (!response.ok) {
    if (response.status === 401 && !token && auth && state.session) logout(true);
    throw new ApiError(response.status, describeError(response.status, data));
  }
  return data;
}

async function signIn(email, password) {
  const tokens = await api("/auth/login", { method: "POST", body: { email, password }, auth: false });
  // Resolve the role before the session becomes visible to the rest of the app.
  const me = await api("/auth/me", { token: tokens.access_token });
  saveSession({
    token: tokens.access_token,
    email,
    userId: me.id,
    role: me.role,
    expiresAt: Date.now() + tokens.expires_in * 1000,
    seen: 0,
  });
}

async function loadProfile() {
  try {
    state.profile = await api("/users/profiles/me");
    updateUserChip();
  } catch (error) {
    /* the header falls back to the email */
  }
}

function updateUserChip() {
  for (const node of document.querySelectorAll("[data-user-name]")) node.textContent = displayName();
  for (const node of document.querySelectorAll("[data-user-initials]")) node.textContent = initials(displayName());
}

/* ---------- Notification badge ---------- */

async function refreshBadge() {
  if (!state.session) return;
  try {
    const list = await api("/notifications/notifications/me");
    const unread = Math.max(0, list.length - (state.session.seen || 0));
    for (const badge of document.querySelectorAll(".notif-badge")) {
      badge.textContent = unread > 9 ? "9+" : String(unread);
      badge.hidden = unread === 0;
    }
  } catch (error) {
    /* the badge is non-essential */
  }
}

function startPolling() {
  if (state.pollTimer) return;
  state.pollTimer = setInterval(refreshBadge, 10000);
}

function stopPolling() {
  clearInterval(state.pollTimer);
  state.pollTimer = null;
}

/* ---------- Routing ---------- */

function parseRoute() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const name = parts[0] || "catalog";
  const id = Number.parseInt(parts[1], 10);
  return { name, id: Number.isInteger(id) ? id : null };
}

const NAV_ITEMS = [
  { name: "catalog", label: "Каталог", href: "#/catalog", icon: "grid" },
  { name: "learning", label: "Моё обучение", short: "Обучение", href: "#/learning", icon: "book", studentOnly: true },
  { name: "admin", label: "Управление", href: "#/admin", icon: "settings", adminOnly: true },
  { name: "notifications", label: "Уведомления", href: "#/notifications", icon: "bell", badge: true },
  { name: "profile", label: "Профиль", href: "#/profile", icon: "user" },
];

const PAGE_TITLES = {
  catalog: "Каталог курсов",
  course: "Курс",
  learning: "Моё обучение",
  notifications: "Уведомления",
  profile: "Профиль",
  admin: "Управление курсами",
};

function shell(route, main) {
  const activeName = route.name === "course" ? (isAdmin() ? "admin" : "catalog") : route.name;
  const items = NAV_ITEMS.filter((item) => (!item.adminOnly || isAdmin()) && (!item.studentOnly || !isAdmin()));
  const link = (item, cls, mobile) =>
    h(
      "a",
      { href: item.href, class: `${cls} ${item.name === activeName ? "active" : ""}`.trim(), "aria-current": item.name === activeName ? "page" : null },
      h("span", { class: "nav-icon" }, icon(item.icon), item.badge ? h("span", { class: "notif-badge", hidden: true }, "0") : null),
      h("span", { class: "nav-label" }, mobile && item.short ? item.short : item.label),
    );

  return h(
    "div",
    { class: "app-shell" },
    h("a", { class: "skip-link", href: "#main" }, "К содержимому"),
    h(
      "header",
      { class: "topbar" },
      h(
        "div",
        { class: "topbar-inner" },
        h("a", { class: "brand", href: "#/catalog", "aria-label": "Learn Platform — на главную" }, h("span", { class: "brand-mark" }, icon("zap")), h("span", { class: "brand-name" }, "Learn Platform")),
        h("nav", { class: "nav", "aria-label": "Основная навигация" }, items.map((item) => link(item, "nav-link", false))),
        h(
          "div",
          { class: "user-box" },
          h(
            "a",
            { class: "user-chip", href: "#/profile", title: state.session.email },
            h("span", { class: `avatar ${isAdmin() ? "admin" : ""}`.trim(), "data-user-initials": "" }, initials(displayName())),
            h("span", { class: "user-meta" }, h("span", { class: "user-name", "data-user-name": "" }, displayName()), h("span", { class: "user-role" }, isAdmin() ? "Администратор" : "Студент")),
          ),
          h("button", { class: "icon-btn", type: "button", title: "Выйти", "aria-label": "Выйти из аккаунта", onclick: () => logout() }, icon("logout")),
        ),
      ),
    ),
    main,
    h(
      "footer",
      { class: "footer" },
      h("span", {}, "Learn Platform · 6 микросервисов · REST + RabbitMQ"),
      h("a", { href: `${location.protocol}//${location.hostname}:8000/docs`, target: "_blank", rel: "noopener" }, "Документация API", icon("external")),
    ),
    h("nav", { class: "tabbar", "aria-label": "Навигация" }, items.map((item) => link(item, "tab-link", true))),
  );
}

function renderApp() {
  const app = document.getElementById("app");
  const renderId = ++state.renderId;

  if (!state.session) {
    stopPolling();
    document.title = "Вход · Learn Platform";
    app.replaceChildren(authView());
    return;
  }

  const route = parseRoute();
  const main = h("main", { class: "content", id: "main", tabindex: "-1" }, loadingView());
  app.replaceChildren(shell(route, main));
  document.title = `${PAGE_TITLES[route.name] || PAGE_TITLES.catalog} · Learn Platform`;
  startPolling();
  refreshBadge();
  if (!state.profile) loadProfile();

  const views = {
    catalog: () => catalogView(),
    course: () => (route.id ? courseView(route.id) : catalogView()),
    learning: () => (isAdmin() ? adminView() : learningView()),
    notifications: () => notificationsView(),
    profile: () => profileView(),
    admin: () => (isAdmin() ? adminView() : catalogView()),
  };
  const view = views[route.name] || views.catalog;

  view()
    .then((node) => {
      if (renderId === state.renderId) main.replaceChildren(node);
    })
    .catch((error) => {
      if (renderId === state.renderId && state.session) main.replaceChildren(errorView(error));
    });
}

/* ---------- Auth view ---------- */

function authView() {
  let mode = "login";
  const card = h("div", { class: "auth-card" });

  function draw() {
    const isLogin = mode === "login";
    const error = h("div", { class: "form-error", role: "alert", hidden: true });
    const email = h("input", { type: "email", required: true, autocomplete: "email", placeholder: "name@example.com" });
    const password = h("input", {
      type: "password",
      required: true,
      minlength: isLogin ? 1 : 8,
      maxlength: 128,
      autocomplete: isLogin ? "current-password" : "new-password",
      placeholder: isLogin ? "Ваш пароль" : "Минимум 8 символов",
    });
    const reveal = h("button", { type: "button", class: "input-action", "aria-label": "Показать пароль", title: "Показать пароль" }, icon("eye"));
    reveal.addEventListener("click", () => {
      const show = password.type === "password";
      password.type = show ? "text" : "password";
      reveal.replaceChildren(icon(show ? "eyeOff" : "eye"));
      reveal.setAttribute("aria-label", show ? "Скрыть пароль" : "Показать пароль");
      reveal.title = show ? "Скрыть пароль" : "Показать пароль";
    });

    let hint = null;
    if (!isLogin) {
      hint = h("span", { class: "hint" }, icon("check"), "Не менее 8 символов");
      password.addEventListener("input", () => hint.classList.toggle("ok", password.value.length >= 8));
    }

    const submit = h("button", { class: "btn block lg", type: "submit" }, isLogin ? "Войти" : "Создать аккаунт", icon("arrowRight"));
    const switchMode = (value) => {
      mode = value;
      draw();
    };

    const form = h(
      "form",
      {
        onsubmit: async (event) => {
          event.preventDefault();
          error.hidden = true;
          try {
            await withBusy(submit, async () => {
              if (!isLogin) {
                await api("/auth/register", { method: "POST", body: { email: email.value.trim(), password: password.value }, auth: false });
              }
              await signIn(email.value.trim(), password.value);
            });
            location.hash = "#/catalog";
            renderApp();
            toast(isLogin ? "С возвращением!" : "Аккаунт создан. Добро пожаловать!", "success");
          } catch (err) {
            error.replaceChildren(icon("alert"), h("span", {}, err.message));
            error.hidden = false;
          }
        },
      },
      error,
      field("Email", email),
      field("Пароль", h("div", { class: "input-wrap" }, password, reveal), { target: password, hint }),
      submit,
    );

    const tab = (value, label) =>
      h("button", { type: "button", class: `tab ${mode === value ? "active" : ""}`, "aria-pressed": String(mode === value), onclick: () => switchMode(value) }, label);

    card.replaceChildren(
      h("div", { class: "auth-head" }, h("h2", {}, isLogin ? "С возвращением!" : "Создайте аккаунт"), h("p", {}, isLogin ? "Войдите, чтобы продолжить обучение." : "Регистрация займёт меньше минуты.")),
      h("div", { class: "tabs" }, tab("login", "Вход"), tab("register", "Регистрация")),
      form,
      h(
        "p",
        { class: "auth-switch" },
        isLogin ? "Нет аккаунта? " : "Уже есть аккаунт? ",
        h("button", { type: "button", class: "link-btn", onclick: () => switchMode(isLogin ? "register" : "login") }, isLogin ? "Зарегистрируйтесь" : "Войдите"),
      ),
    );
    requestAnimationFrame(() => email.focus());
  }

  draw();
  const feature = (iconName, title, text) => h("li", {}, h("span", { class: "feature-icon" }, icon(iconName)), h("div", {}, h("strong", {}, title), h("span", {}, text)));
  return h(
    "div",
    { class: "auth-wrap" },
    h(
      "section",
      { class: "auth-hero" },
      h("div", { class: "brand light" }, h("span", { class: "brand-mark" }, icon("zap")), h("span", { class: "brand-name" }, "Learn Platform")),
      h(
        "div",
        { class: "auth-hero-body" },
        h("h1", {}, "Учитесь в своём темпе"),
        h("p", {}, "Каталог курсов, пошаговые уроки и отслеживание прогресса — в одном месте."),
        h(
          "ul",
          { class: "features" },
          feature("grid", "Каталог курсов", "Выбирайте курс и записывайтесь в один клик"),
          feature("target", "Прогресс по урокам", "Отмечайте пройденное и видьте, сколько осталось"),
          feature("bell", "Уведомления", "Подтверждение записи приходит автоматически"),
        ),
      ),
      h("div", { class: "auth-hero-foot" }, "Учебный проект · микросервисная архитектура"),
    ),
    h("section", { class: "auth-panel" }, card),
  );
}

/* ---------- Catalog ---------- */

async function catalogView() {
  const student = !isAdmin();
  const [courses, enrollments] = await Promise.all([
    api("/courses/courses?limit=100"),
    student ? api("/enrollments/enrollments") : Promise.resolve([]),
  ]);
  const enrolledIds = new Set(enrollments.map((item) => item.course_id));
  const doneById = new Map();
  if (enrollments.length) {
    const lists = await Promise.all(enrollments.map((item) => api(`/progress/progress/${item.course_id}`).catch(() => [])));
    enrollments.forEach((item, index) => doneById.set(item.course_id, lists[index].filter((entry) => entry.completed).length));
  }

  let filter = "all";
  const list = h("div", { class: "grid" });
  const search = h("input", { type: "search", placeholder: "Найти курс", "aria-label": "Поиск курсов" });

  function draw() {
    const query = search.value.trim().toLowerCase();
    const shown = courses.filter((course) => {
      if (filter === "mine" && !enrolledIds.has(course.id)) return false;
      if (filter === "new" && enrolledIds.has(course.id)) return false;
      return `${course.title} ${course.description}`.toLowerCase().includes(query);
    });
    if (shown.length) {
      list.replaceChildren(...shown.map((course) => courseCard(course, enrolledIds.has(course.id), doneById.get(course.id) || 0)));
      return;
    }
    let empty;
    if (!courses.length) {
      empty = emptyView(
        "layers",
        "Курсов пока нет",
        student ? "Администратор скоро добавит первые курсы." : "Создайте первый курс — он сразу появится в каталоге.",
        student ? null : h("a", { class: "btn", href: "#/admin" }, icon("plus"), "Создать курс"),
      );
    } else if (query) {
      empty = emptyView("search", "Ничего не найдено", `По запросу «${search.value.trim()}» курсов нет. Попробуйте другое слово.`);
    } else if (filter === "mine") {
      empty = emptyView("book", "Вы ещё не записаны на курсы", "Откройте любой курс и нажмите «Записаться».");
    } else {
      empty = emptyView("award", "Вы записаны на все курсы", "Новые курсы появятся здесь, как только их добавят.");
    }
    list.replaceChildren(empty);
  }
  search.addEventListener("input", draw);
  draw();

  const controls = h(
    "div",
    { class: "toolbar" },
    student
      ? segmented(
          [["all", "Все курсы"], ["mine", `Мои · ${enrolledIds.size}`], ["new", "Доступные"]],
          filter,
          (value) => {
            filter = value;
            draw();
          },
        )
      : null,
    h("label", { class: "search" }, icon("search"), search),
  );

  return h(
    "div",
    { class: "stack" },
    pageHead(
      "Каталог курсов",
      `${coursesLabel(courses.length)} на платформе${student && enrolledIds.size ? ` · вы учитесь на ${enrolledIds.size}` : ""}`,
      null,
      student ? `Здравствуйте, ${displayName()}!` : "Администратор",
    ),
    controls,
    list,
  );
}

function courseCard(course, enrolled, done) {
  const total = course.lesson_count || 0;
  let status = null;
  if (enrolled && total && done >= total) status = chip("Пройден", "success", "check");
  else if (enrolled) status = chip("Вы записаны", "accent");
  else if (isAdmin() && !total) status = chip("Нет уроков", "warning");

  return h(
    "article",
    { class: "card course-card" },
    courseCover(course),
    h(
      "div",
      { class: "course-body" },
      h("h3", {}, h("a", { href: `#/course/${course.id}`, class: "stretched" }, course.title)),
      h("p", { class: "desc" }, course.description),
      enrolled ? progressBar(done, total, true) : null,
      h(
        "div",
        { class: "course-foot" },
        h("span", { class: "meta" }, icon("layers"), lessonsLabel(total)),
        status || h("span", { class: "link-cta" }, "Подробнее", icon("arrowRight")),
      ),
    ),
  );
}

/* ---------- Course page ---------- */

async function courseView(courseId) {
  const student = !isAdmin();
  const [course, lessons, enrollments] = await Promise.all([
    api(`/courses/courses/${courseId}`),
    api(`/courses/courses/${courseId}/lessons`),
    student ? api("/enrollments/enrollments") : Promise.resolve([]),
  ]);
  document.title = `${course.title} · Learn Platform`;
  let enrolled = enrollments.some((item) => item.course_id === courseId);
  const completed = new Set();
  if (enrolled) {
    const progress = await api(`/progress/progress/${courseId}`);
    progress.filter((item) => item.completed).forEach((item) => completed.add(String(item.lesson_id)));
  }

  const open = new Set();
  const root = h("div", { class: "stack" });
  const isDone = (lesson) => completed.has(String(lesson.id));
  const nextLesson = () => lessons.find((lesson) => !isDone(lesson));
  const doneCount = () => lessons.filter(isDone).length;

  function focusLesson(lesson) {
    if (!lesson) return;
    requestAnimationFrame(() => {
      const node = document.getElementById(`lesson-${lesson.id}`);
      if (node) node.scrollIntoView({ behavior: "smooth", block: "center" });
    });
  }

  function openNext() {
    const next = nextLesson();
    if (!next) return;
    open.add(next.id);
    draw();
    focusLesson(next);
  }

  async function enroll(button) {
    try {
      await withBusy(button, () => api("/enrollments/enrollments", { method: "POST", body: { course_id: courseId } }));
      toast("Вы записаны на курс! Уведомление придёт через несколько секунд.", "success");
      setTimeout(refreshBadge, 3000);
    } catch (error) {
      if (error.status !== 409) {
        toast(error.message, "error");
        return;
      }
      toast(error.message);
    }
    enrolled = true;
    const next = nextLesson();
    if (next) open.add(next.id);
    draw();
  }

  async function setDone(lesson, done, button, advance = false) {
    try {
      await withBusy(button, () =>
        api("/progress/progress", { method: "PUT", body: { course_id: courseId, lesson_id: String(lesson.id), completed: done } }),
      );
    } catch (error) {
      toast(error.message, "error");
      return;
    }
    if (done) completed.add(String(lesson.id));
    else completed.delete(String(lesson.id));
    const finished = lessons.length > 0 && doneCount() === lessons.length;
    if (advance && done) {
      open.delete(lesson.id);
      const next = nextLesson();
      if (next) open.add(next.id);
      draw();
      focusLesson(next);
    } else {
      draw();
    }
    if (done && finished) toast("Поздравляем! Вы прошли курс полностью.", "success");
  }

  function lessonItem(lesson, index) {
    const done = isDone(lesson);
    const expanded = open.has(lesson.id);
    const locked = student && !enrolled;
    const statusIcon = done ? icon("check") : locked ? icon("lock") : String(index + 1);
    let subtitle = lesson.content ? "Есть материал урока" : "Материал пока не добавлен";
    if (done) subtitle = "Пройден";

    const head = h(
      "button",
      {
        type: "button",
        class: "lesson-head",
        "aria-expanded": String(expanded),
        "aria-controls": `lesson-body-${lesson.id}`,
        onclick: () => {
          if (expanded) open.delete(lesson.id);
          else open.add(lesson.id);
          draw();
        },
      },
      h("span", { class: `lesson-status ${done ? "done" : ""}`.trim() }, statusIcon),
      h("span", { class: "lesson-text" }, h("span", { class: "lesson-title" }, lesson.title), h("span", { class: "lesson-sub" }, subtitle)),
      icon("chevron", "chev"),
    );

    let quick = null;
    if (enrolled) {
      quick = h(
        "button",
        {
          type: "button",
          class: `btn small ${done ? "done-btn" : "secondary"}`,
          title: done ? "Снять отметку" : "Отметить урок пройденным",
          "aria-label": done ? `Снять отметку с урока «${lesson.title}»` : `Отметить урок «${lesson.title}» пройденным`,
          onclick: (event) => setDone(lesson, !done, event.currentTarget),
        },
        icon("check"),
        h("span", { class: "quick-label" }, done ? "Пройден" : "Отметить"),
      );
    }

    let body = null;
    if (expanded) {
      let actions = null;
      if (enrolled && !done) {
        const hasNext = lessons.some((other, otherIndex) => otherIndex > index && !isDone(other));
        actions = h("button", { type: "button", class: "btn", onclick: (event) => setDone(lesson, true, event.currentTarget, true) }, icon("check"), hasNext ? "Урок пройден — к следующему" : "Урок пройден");
      } else if (enrolled && done) {
        actions = h("button", { type: "button", class: "btn ghost small", onclick: (event) => setDone(lesson, false, event.currentTarget) }, "Снять отметку");
      } else if (locked) {
        actions = h("p", { class: "lock-hint" }, icon("lock"), "Запишитесь на курс, чтобы отмечать пройденные уроки.");
      }
      body = h(
        "div",
        { class: "lesson-body", id: `lesson-body-${lesson.id}` },
        lesson.content ? h("div", { class: "lesson-content" }, lesson.content) : h("p", { class: "muted" }, "Материал к этому уроку пока не добавлен."),
        actions ? h("div", { class: "lesson-actions" }, actions) : null,
      );
    }

    return h(
      "li",
      { class: `lesson ${done ? "done" : ""} ${expanded ? "open" : ""}`.replace(/\s+/g, " ").trim(), id: `lesson-${lesson.id}` },
      h("div", { class: "lesson-row" }, head, quick),
      body,
    );
  }

  function sidePanel() {
    if (!student) return adminCoursePanel(course, lessons.length);
    const total = lessons.length;

    if (!enrolled) {
      const button = h("button", { class: "btn block lg", type: "button", onclick: (event) => enroll(event.currentTarget) }, icon("plus"), "Записаться на курс");
      return h(
        "aside",
        { class: "card side-card" },
        h("h3", {}, "Начните обучение"),
        h("p", { class: "muted" }, "Запись бесплатна и откроет отметку прогресса по урокам."),
        h(
          "ul",
          { class: "checklist" },
          h("li", {}, icon("check"), `Доступ ко всем: ${lessonsLabel(total)}`),
          h("li", {}, icon("check"), "Прогресс сохраняется автоматически"),
          h("li", {}, icon("check"), "Уведомление о записи"),
        ),
        button,
      );
    }

    const done = doneCount();
    const percent = total ? Math.round((done / total) * 100) : 0;
    const next = nextLesson();
    let action;
    if (!total) {
      action = h("p", { class: "muted" }, "Уроки скоро появятся — загляните позже.");
    } else if (next) {
      action = h(
        "button",
        { class: "btn block lg continue-btn", type: "button", onclick: openNext },
        icon("play"),
        h("span", { class: "continue-text" }, h("span", {}, done ? "Продолжить" : "Начать обучение"), h("small", {}, `Урок ${lessons.indexOf(next) + 1}: ${next.title}`)),
      );
    } else {
      action = h("div", { class: "done-banner" }, icon("award"), h("div", {}, h("strong", {}, "Курс пройден!"), h("span", {}, "Все уроки завершены. Отличная работа.")));
    }

    return h(
      "aside",
      { class: "card side-card" },
      h("div", { class: "side-progress" }, progressRing(percent), h("div", {}, h("div", { class: "side-big" }, `${done} из ${total}`), h("div", { class: "muted" }, `${plural(total, ["урока", "уроков", "уроков"])} пройдено`))),
      action,
    );
  }

  function draw() {
    const hero = paint(
      h(
        "section",
        { class: "course-hero" },
        h("a", { href: student ? "#/catalog" : "#/admin", class: "back" }, icon("arrowLeft"), student ? "Все курсы" : "Управление"),
        h("h1", {}, course.title),
        h("p", {}, course.description),
        h(
          "div",
          { class: "hero-chips" },
          h("span", { class: "hero-chip" }, icon("layers"), lessonsLabel(lessons.length)),
          enrolled ? h("span", { class: "hero-chip" }, icon("check"), "Вы записаны") : null,
          student ? null : h("span", { class: "hero-chip" }, icon("settings"), "Режим администратора"),
          h("span", { class: "hero-chip" }, icon("clock"), `Создан ${formatDate(course.created_at, true)}`),
        ),
      ),
      course.id,
    );

    let program;
    if (lessons.length) {
      program = h("ol", { class: "lessons" }, lessons.map(lessonItem));
    } else {
      program = h(
        "div",
        { class: "state-box inline" },
        h("span", { class: "state-icon" }, icon("layers")),
        h("h3", {}, "В курсе пока нет уроков"),
        h("p", {}, student ? "Материалы скоро появятся." : "Добавьте первый урок в форме справа."),
      );
    }

    root.replaceChildren(
      hero,
      h(
        "div",
        { class: "course-layout" },
        h(
          "section",
          { class: "card program" },
          h("div", { class: "section-head" }, h("h2", {}, "Программа курса"), lessons.length ? h("span", { class: "meta" }, enrolled ? `${doneCount()} / ${lessons.length} пройдено` : lessonsLabel(lessons.length)) : null),
          enrolled && lessons.length ? progressBar(doneCount(), lessons.length) : null,
          program,
        ),
        sidePanel(),
      ),
    );
  }

  draw();
  return root;
}

function adminCoursePanel(course, lessonCount) {
  const title = h("input", { value: course.title, required: true, minlength: 3, maxlength: 160 });
  const description = h("textarea", { required: true, maxlength: 5000, rows: 4 });
  description.value = course.description;
  const save = h("button", { class: "btn", type: "submit" }, icon("check"), "Сохранить");

  const lessonTitle = h("input", { required: true, maxlength: 160, placeholder: `Урок ${lessonCount + 1}: название` });
  const lessonContent = h("textarea", { maxlength: 20000, rows: 5, placeholder: "Текст урока, ссылки, задания" });
  const add = h("button", { class: "btn", type: "submit" }, icon("plus"), "Добавить урок");

  const editForm = h(
    "form",
    {
      onsubmit: async (event) => {
        event.preventDefault();
        try {
          await withBusy(save, () =>
            api(`/courses/courses/${course.id}`, { method: "PATCH", body: { title: title.value.trim(), description: description.value.trim() } }),
          );
          toast("Курс обновлён.", "success");
          renderApp();
        } catch (error) {
          toast(error.message, "error");
        }
      },
    },
    field("Название", title, { counter: true }),
    field("Описание", description, { counter: true }),
    save,
  );

  const lessonForm = h(
    "form",
    {
      onsubmit: async (event) => {
        event.preventDefault();
        try {
          await withBusy(add, () =>
            api(`/courses/courses/${course.id}/lessons`, { method: "POST", body: { title: lessonTitle.value.trim(), content: lessonContent.value } }),
          );
          toast("Урок добавлен в конец программы.", "success");
          renderApp();
        } catch (error) {
          toast(error.message, "error");
        }
      },
    },
    field("Название урока", lessonTitle),
    field("Содержание", lessonContent, { hint: "Необязательно", counter: true }),
    add,
  );

  return h(
    "aside",
    { class: "side-stack" },
    h("div", { class: "card" }, h("div", { class: "card-title" }, h("span", { class: "card-title-icon" }, icon("plus")), h("h3", {}, "Новый урок")), lessonForm),
    h("div", { class: "card" }, h("div", { class: "card-title" }, h("span", { class: "card-title-icon" }, icon("edit")), h("h3", {}, "Редактировать курс")), editForm),
  );
}

/* ---------- My learning ---------- */

async function learningView() {
  const [enrollments, courses] = await Promise.all([api("/enrollments/enrollments"), api("/courses/courses?limit=100")]);
  const byId = new Map(courses.map((course) => [course.id, course]));
  const entries = await Promise.all(
    enrollments
      .filter((enrollment) => byId.has(enrollment.course_id))
      .map(async (enrollment) => {
        const [progress, lessons] = await Promise.all([
          api(`/progress/progress/${enrollment.course_id}`),
          api(`/courses/courses/${enrollment.course_id}/lessons`),
        ]);
        const done = new Set(progress.filter((item) => item.completed).map((item) => String(item.lesson_id)));
        const doneCount = lessons.filter((lesson) => done.has(String(lesson.id))).length;
        const next = lessons.find((lesson) => !done.has(String(lesson.id)));
        return { course: byId.get(enrollment.course_id), lessons, doneCount, next, finished: lessons.length > 0 && !next };
      }),
  );
  entries.sort((a, b) => Number(a.finished) - Number(b.finished) || b.doneCount - a.doneCount);

  const totalDone = entries.reduce((sum, entry) => sum + entry.doneCount, 0);
  const finished = entries.filter((entry) => entry.finished).length;

  const head = pageHead("Моё обучение", "Курсы, на которые вы записаны, и ваш прогресс");
  if (!entries.length) {
    return h(
      "div",
      { class: "stack" },
      head,
      emptyView("book", "Вы пока не записаны на курсы", "Выберите курс в каталоге — прогресс по нему появится здесь.", h("a", { class: "btn", href: "#/catalog" }, icon("grid"), "Открыть каталог")),
    );
  }

  const cards = entries.map(({ course, lessons, doneCount, next, finished: complete }) => {
    let nextText = "Уроки скоро появятся";
    if (complete) nextText = "Все уроки пройдены";
    else if (next) nextText = `Далее: ${next.title}`;
    let label = "Открыть";
    if (next && doneCount === 0) label = "Начать";
    else if (next) label = "Продолжить";
    return h(
      "article",
      { class: "card learn-card" },
      courseCover(course, "small"),
      h(
        "div",
        { class: "learn-body" },
        h("div", { class: "learn-top" }, h("h3", {}, h("a", { href: `#/course/${course.id}`, class: "stretched" }, course.title)), complete ? chip("Пройден", "success", "check") : null),
        progressBar(doneCount, lessons.length),
        h("div", { class: "learn-foot" }, h("span", { class: "meta" }, complete ? icon("award") : icon("play"), nextText), h("span", { class: `btn small ${complete ? "secondary" : ""}`.trim() }, label, icon("arrowRight"))),
      ),
    );
  });

  return h(
    "div",
    { class: "stack" },
    head,
    h(
      "div",
      { class: "stats" },
      statTile("book", entries.length, plural(entries.length, ["курс в обучении", "курса в обучении", "курсов в обучении"])),
      statTile("check", totalDone, plural(totalDone, ["урок пройден", "урока пройдено", "уроков пройдено"]), "green"),
      statTile("award", finished, plural(finished, ["курс завершён", "курса завершено", "курсов завершено"]), "amber"),
    ),
    h("div", { class: "learn-list" }, cards),
  );
}

/* ---------- Notifications ---------- */

async function notificationsView() {
  const list = await api("/notifications/notifications/me");
  const unread = Math.max(0, list.length - (state.session.seen || 0));
  saveSession({ ...state.session, seen: list.length });
  for (const badge of document.querySelectorAll(".notif-badge")) badge.hidden = true;

  const head = pageHead("Уведомления", unread ? `${unread} ${plural(unread, ["новое", "новых", "новых"])}` : "Новых уведомлений нет");
  const note = h("p", { class: "note" }, icon("info"), "Уведомления приходят асинхронно: Enrollment Service публикует событие в RabbitMQ, Notification Service сохраняет его.");

  if (!list.length) {
    return h("div", { class: "stack" }, head, emptyView("inbox", "Уведомлений пока нет", "Запишитесь на курс — подтверждение появится здесь через несколько секунд.", h("a", { class: "btn", href: "#/catalog" }, "К каталогу")), note);
  }

  return h(
    "div",
    { class: "stack" },
    head,
    h(
      "ul",
      { class: "card notice-list" },
      list.map((item, index) =>
        h(
          "li",
          { class: `notice ${index < unread ? "unread" : ""}`.trim() },
          h("span", { class: "notice-icon" }, icon("bell")),
          h("div", { class: "notice-text" }, h("div", {}, item.message), h("time", { class: "meta", title: formatDate(item.created_at) }, relativeTime(item.created_at))),
          index < unread ? h("span", { class: "chip accent" }, "Новое") : null,
        ),
      ),
    ),
    note,
  );
}

/* ---------- Profile ---------- */

async function profileView() {
  const [profile, enrollments] = await Promise.all([
    api("/users/profiles/me"),
    isAdmin() ? Promise.resolve(null) : api("/enrollments/enrollments").catch(() => null),
  ]);
  state.profile = profile;
  updateUserChip();

  const name = h("input", { value: profile.display_name || "", required: true, maxlength: 100, placeholder: "Например, Анна Иванова", autocomplete: "name" });
  const bio = h("textarea", { maxlength: 1000, rows: 5, placeholder: "Чем занимаетесь, что хотите изучить" });
  bio.value = profile.bio || "";
  const save = h("button", { class: "btn", type: "submit" }, icon("check"), "Сохранить изменения");
  const summary = h("div", { class: "card profile-card" });

  function drawSummary() {
    summary.replaceChildren();
    append(summary, [
      h("span", { class: `avatar xl ${isAdmin() ? "admin" : ""}`.trim() }, initials(displayName())),
      h("h2", {}, state.profile.display_name || "Имя не указано"),
      h("p", { class: "muted" }, state.session.email),
      chip(isAdmin() ? "Администратор" : "Студент", isAdmin() ? "accent" : ""),
      state.profile.bio ? h("p", { class: "profile-bio" }, state.profile.bio) : null,
      enrollments ? h("div", { class: "profile-stat" }, h("strong", {}, enrollments.length), plural(enrollments.length, [" курс в обучении", " курса в обучении", " курсов в обучении"])) : null,
    ]);
  }
  drawSummary();

  const form = h(
    "form",
    {
      onsubmit: async (event) => {
        event.preventDefault();
        try {
          state.profile = await withBusy(save, () => api("/users/profiles/me", { method: "PUT", body: { display_name: name.value.trim(), bio: bio.value } }));
          updateUserChip();
          drawSummary();
          toast("Профиль сохранён.", "success");
        } catch (error) {
          toast(error.message, "error");
        }
      },
    },
    field("Имя", name, { hint: "Показывается в шапке сайта", counter: true }),
    field("О себе", bio, { counter: true }),
    save,
  );

  return h(
    "div",
    { class: "stack" },
    pageHead("Профиль", "Личные данные хранит User Service"),
    h("div", { class: "profile-layout" }, summary, h("div", { class: "card" }, h("div", { class: "card-title" }, h("span", { class: "card-title-icon" }, icon("edit")), h("h3", {}, "Личные данные")), form)),
  );
}

/* ---------- Admin ---------- */

async function adminView() {
  const courses = await api("/courses/courses?limit=100");
  const title = h("input", { required: true, minlength: 3, maxlength: 160, placeholder: "Например, Основы Python" });
  const description = h("textarea", { required: true, maxlength: 5000, rows: 4, placeholder: "Чему научится студент на этом курсе" });
  const create = h("button", { class: "btn block", type: "submit" }, icon("plus"), "Создать курс");

  const form = h(
    "form",
    {
      onsubmit: async (event) => {
        event.preventDefault();
        try {
          const course = await withBusy(create, () =>
            api("/courses/courses", { method: "POST", body: { title: title.value.trim(), description: description.value.trim() } }),
          );
          toast("Курс создан. Теперь добавьте в него уроки.", "success");
          location.hash = `#/course/${course.id}`;
        } catch (error) {
          toast(error.message, "error");
        }
      },
    },
    field("Название", title, { hint: "От 3 символов", counter: true }),
    field("Описание", description, { counter: true }),
    create,
  );

  const totalLessons = courses.reduce((sum, course) => sum + (course.lesson_count || 0), 0);
  const emptyCourses = courses.filter((course) => !course.lesson_count).length;

  const rows = courses.map((course) =>
    h(
      "li",
      { class: "admin-row" },
      courseCover(course, "tiny"),
      h("div", { class: "admin-row-text" }, h("a", { href: `#/course/${course.id}`, class: "stretched" }, course.title), h("span", { class: "meta" }, `Создан ${formatDate(course.created_at, true)}`)),
      course.lesson_count ? chip(lessonsLabel(course.lesson_count)) : chip("Нет уроков", "warning"),
      icon("arrowRight", "row-arrow"),
    ),
  );

  return h(
    "div",
    { class: "stack" },
    pageHead("Управление курсами", "Создавайте курсы и наполняйте их уроками"),
    h(
      "div",
      { class: "stats" },
      statTile("layers", courses.length, plural(courses.length, ["курс", "курса", "курсов"])),
      statTile("book", totalLessons, plural(totalLessons, ["урок всего", "урока всего", "уроков всего"]), "green"),
      statTile("alert", emptyCourses, plural(emptyCourses, ["курс без уроков", "курса без уроков", "курсов без уроков"]), emptyCourses ? "amber" : ""),
    ),
    h(
      "div",
      { class: "admin-layout" },
      h("div", { class: "card" }, h("div", { class: "card-title" }, h("span", { class: "card-title-icon" }, icon("plus")), h("h3", {}, "Новый курс")), form),
      h(
        "div",
        { class: "card" },
        h("div", { class: "section-head" }, h("h3", {}, "Все курсы"), h("span", { class: "meta" }, "Нажмите на курс, чтобы добавить уроки")),
        rows.length ? h("ul", { class: "admin-list" }, rows) : h("div", { class: "state-box inline" }, h("span", { class: "state-icon" }, icon("layers")), h("h3", {}, "Курсов пока нет"), h("p", {}, "Создайте первый курс в форме слева.")),
      ),
    ),
  );
}

/* ---------- Start ---------- */

window.addEventListener("hashchange", () => {
  window.scrollTo(0, 0);
  renderApp();
});
renderApp();
