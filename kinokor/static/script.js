let allSessions = [], current = null, seatsData = [], user = null;
let selected = new Set(), activeCat = "Барлығы", query = "", authMode = "login";
let timer = null, deadline = 0, seatPoller = null;

const $ = (id) => document.getElementById(id);
const money = (n) => Number(n).toLocaleString("ru-RU") + " ₸";
const catClass = { "Кино": "c-film", "Концерт": "c-concert", "Театр": "c-theatre", "Спорт": "c-sport" };

async function api(url, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(url, opts);
  let data = {};
  try { data = await res.json(); } catch (e) {}
  return { ok: res.ok, status: res.status, data };
}

/* ---------- модальдар ---------- */
function openModal(m) { m.hidden = false; document.body.classList.add("lock"); }
function closeModal(m) {
  if (m.id === "pay" && timer) cancelPay();
  if (m.id === "booking") stopSeatPoll();
  m.hidden = true;
  if (![...document.querySelectorAll(".modal")].some(x => !x.hidden)) document.body.classList.remove("lock");
}
document.querySelectorAll(".modal").forEach(m => {
  m.addEventListener("click", (e) => { if (e.target === m) closeModal(m); });
  m.querySelector(".close").onclick = () => closeModal(m);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.querySelectorAll(".modal").forEach(m => { if (!m.hidden) closeModal(m); });
});

/* ---------- аккаунт ---------- */
async function loadMe() {
  const r = await api("/api/me");
  user = r.data.user || null;
  renderNav();
  renderBuyBox();
}

function navBtn(text, cls, fn) {
  const b = document.createElement("button");
  b.className = "nbtn " + (cls || "");
  b.textContent = text;
  b.onclick = fn;
  return b;
}

function renderNav() {
  const nav = $("nav");
  nav.innerHTML = "";
  if (user) {
    const name = document.createElement("span");
    name.className = "uname";
    name.textContent = user.full_name;
    nav.append(name, navBtn("Билеттерім", "", openMyTickets), navBtn("Шығу", "", async () => {
      await api("/api/logout", {});
      await loadMe();
    }));
  } else {
    nav.append(navBtn("Кіру", "", () => openAuth("login")), navBtn("Тіркелу", "fill", () => openAuth("register")));
  }
}

function renderBuyBox() {
  $("buy-guest").hidden = !!user;
  $("buy-user").hidden = !user;
  if (user) $("buyer").textContent = `Сатып алушы: ${user.full_name} (${user.email})`;
}

function openAuth(mode) {
  authMode = mode;
  const reg = mode === "register";
  $("auth-title").textContent = reg ? "Тіркелу" : "Кіру";
  $("a-submit").textContent = reg ? "Тіркелу" : "Кіру";
  $("a-switch").textContent = reg ? "Аккаунт бар ма? Кіру" : "Аккаунт жоқ па? Тіркелу";
  $("l-name").hidden = !reg;
  $("l-phone").hidden = !reg;
  $("a-pass").autocomplete = reg ? "new-password" : "current-password";
  setAuthMsg("");
  openModal($("auth"));
}
function setAuthMsg(t) { $("a-msg").textContent = t; $("a-msg").className = "msg" + (t ? " err" : ""); }

$("a-switch").onclick = () => openAuth(authMode === "login" ? "register" : "login");
$("btn-login-first").onclick = () => openAuth("login");
$("a-submit").onclick = async () => {
  setAuthMsg("");
  const body = { email: $("a-email").value, password: $("a-pass").value };
  if (authMode === "register") { body.full_name = $("a-name").value; body.phone = $("a-phone").value; }
  const r = await api(authMode === "register" ? "/api/register" : "/api/login", body);
  if (!r.ok) return setAuthMsg(r.data.error || "Қате болды");
  $("a-pass").value = "";
  closeModal($("auth"));
  await loadMe();
};

async function openMyTickets() {
  const box = $("mt-list");
  box.textContent = "Жүктелуде...";
  openModal($("mytickets"));
  const r = await api("/api/my-tickets");
  box.innerHTML = "";
  if (!r.ok || !r.data.length) { box.textContent = "Әзірге билет жоқ."; return; }

  const orderCounts = {};
  r.data.forEach(t => { orderCounts[t.order_id] = (orderCounts[t.order_id] || 0) + 1; });

  r.data.forEach(t => {
    const el = document.createElement("div");
    el.className = "tk";
    el.innerHTML = `
      <div class="tkinfo">
        <b></b>
        <span class="m1"></span>
        <span class="m2"></span>
        <span class="code"></span>
        <div class="tk-actions"></div>
      </div>
      <div class="qr"></div>`;
    el.querySelector("b").textContent = t.title;
    el.querySelector(".m1").textContent = `${t.start_time} · ${t.venue}, ${t.hall}`;
    el.querySelector(".m2").textContent = `${t.row_number}-қатар, ${t.seat_number}-орын · ${money(t.price)} · тапсырыс №${t.order_id}`;
    el.querySelector(".code").textContent = t.code ? "Код: " + t.code : "";

    const actions = el.querySelector(".tk-actions");

    const pdfLink = document.createElement("a");
    pdfLink.className = "tk-btn";
    pdfLink.href = `/api/tickets/${t.id}/pdf`;
    pdfLink.target = "_blank";
    pdfLink.textContent = "PDF билет";
    actions.appendChild(pdfLink);

    if (orderCounts[t.order_id] > 1) {
      const ordLink = document.createElement("a");
      ordLink.className = "tk-btn";
      ordLink.href = `/api/orders/${t.order_id}/pdf`;
      ordLink.target = "_blank";
      ordLink.textContent = `Тапсырыс №${t.order_id} (PDF)`;
      actions.appendChild(ordLink);
    }

    if (t.can_refund) {
      const refBtn = document.createElement("button");
      refBtn.type = "button";
      refBtn.className = "tk-btn danger";
      refBtn.textContent = "Қайтару";
      refBtn.onclick = async () => {
        if (!confirm(`«${t.title}» (${t.row_number}-қатар, ${t.seat_number}-орын) билетін қайтаруға сенімдісіз бе?`)) return;
        refBtn.disabled = true;
        refBtn.textContent = "Қайтарылуда...";
        const res = await api(`/api/tickets/${t.id}/refund`, {});
        if (!res.ok) {
          alert(res.data.error || "Қайтару мүмкін болмады");
          refBtn.disabled = false;
          refBtn.textContent = "Қайтару";
          return;
        }
        alert(`Билет сәтті қайтарылды (${money(res.data.amount)}).`);
        await openMyTickets();
        if (current) await loadSeats(true);
      };
      actions.appendChild(refBtn);
    }

    if (t.code && typeof QRCode !== "undefined") new QRCode(el.querySelector(".qr"), { text: t.code, width: 84, height: 84 });
    box.appendChild(el);
  });
}

/* ---------- сеанстар ---------- */
const MONTHS = ["қаңтар","ақпан","наурыз","сәуір","мамыр","маусым","шілде","тамыз","қыркүйек","қазан","қараша","желтоқсан"];
const MON_SHORT = ["қаң","ақп","нау","сәу","мам","мау","шіл","там","қыр","қаз","қар","жел"];
const WD = ["Жс","Дс","Сс","Ср","Бс","Жм","Сн"];
const WD_FULL = ["жексенбі","дүйсенбі","сейсенбі","сәрсенбі","бейсенбі","жұма","сенбі"];
let counts = {}, dayList = [], selDay = "", city = "";
const pad = (n) => String(n).padStart(2, "0");
const fmt = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseDay = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parseDay(s); d.setDate(d.getDate() + n); return fmt(d); };

async function init() {
  await loadMe();
  const r = await api("/api/dates");
  r.data.forEach(x => { counts[x.day] = x.n; dayList.push(x.day); });
  const today = fmt(new Date());
  const start = dayList.find(d => d >= today) || dayList[dayList.length - 1] || today;
  if (dayList.length) { $("d-pick").min = dayList[0]; $("d-pick").max = dayList[dayList.length - 1]; }
  const cr = await api("/api/cities");
  (cr.data || []).forEach(c => { const o = document.createElement("option"); o.value = o.textContent = c.name; $("city").appendChild(o); });
  $("city").onchange = () => { city = $("city").value; loadSessions(); };
  renderFilters();
  setDay(start);
}

function setDay(day) {
  if (dayList.length) {
    if (day < dayList[0]) day = dayList[0];
    if (day > dayList[dayList.length - 1]) day = dayList[dayList.length - 1];
  }
  selDay = day;
  $("d-pick").value = day;
  renderStrip();
  loadSessions();
}

function renderStrip() {
  const box = $("days");
  box.innerHTML = "";
  const first = addDays(selDay, -2);
  const minDay = dayList.length ? dayList[0] : "";
  const maxDay = dayList.length ? dayList[dayList.length - 1] : "";
  for (let i = 0; i < 14; i++) {
    const day = addDays(first, i);
    const d = parseDay(day);
    const b = document.createElement("button");
    b.type = "button";
    b.className = "day" + (day === selDay ? " on" : "") + (counts[day] ? "" : " none");
    b.innerHTML = `<span class="wd">${WD[d.getDay()]}</span><span class="dn">${d.getDate()}</span><span class="mo">${MON_SHORT[d.getMonth()]}</span>`;
    b.disabled = !!minDay && (day < minDay || day > maxDay);
    b.onclick = () => setDay(day);
    box.appendChild(b);
  }
}

async function loadSessions() {
  const q = query.trim();
  const searching = q.length >= 2;
  const d = parseDay(selDay);
  $("day-title").textContent = searching
    ? `Іздеу: «${q}»`
    : `${d.getDate()} ${MONTHS[d.getMonth()]}, ${WD_FULL[d.getDay()]}`;
  const cq = city ? `&city=${encodeURIComponent(city)}` : "";
  const url = searching
    ? `/api/sessions?q=${encodeURIComponent(q)}&from=${selDay}${cq}`
    : `/api/sessions?date=${selDay}${cq}`;
  const r = await api(url);
  allSessions = r.ok ? r.data : [];
  render();
}

$("d-prev").onclick = () => setDay(addDays(selDay, -1));
$("d-next").onclick = () => setDay(addDays(selDay, 1));
$("d-today").onclick = () => {
  const today = fmt(new Date());
  setDay(dayList.find(x => x >= today) || today);
};
$("d-pick").onchange = (e) => { if (e.target.value) setDay(e.target.value); };

function renderFilters() {
  const cats = ["Барлығы", "Кино", "Концерт", "Театр", "Спорт"];
  $("filters").innerHTML = "";
  cats.forEach(c => {
    const b = document.createElement("button");
    b.textContent = c;
    if (c === activeCat) b.classList.add("on");
    b.onclick = () => { activeCat = c; renderFilters(); render(); };
    $("filters").appendChild(b);
  });
}

function posterUrl(s) {
  return s.poster || `/poster/${s.event_id}.svg`;
}

function groupSessions(list) {
  const map = new Map();
  list.forEach(s => {
    if (!map.has(s.event_id)) map.set(s.event_id, { ...s, sessions: [] });
    map.get(s.event_id).sessions.push(s);
  });
  return [...map.values()];
}

function render() {
  const list = allSessions.filter(s =>
    activeCat === "Барлығы" || s.category === activeCat);
  const events = groupSessions(list);
  $("count").textContent = `${events.length} іс-шара · ${list.length} сеанс`;
  const box = $("sessions");
  box.innerHTML = "";
  if (!events.length) { box.innerHTML = `<div class="empty">${query.trim().length >= 2 ? "Ештеңе табылмады." : "Бұл күні сеанс жоқ. Басқа күнді таңдаңыз."}</div>`; return; }
  events.forEach(ev => {
    const first = ev.sessions[0];
    const [date] = first.start_time.split(" ");
    const venues = [...new Set(ev.sessions.map(s => s.venue))];
    const prices = ev.sessions.map(s => s.price);
    const priceText = money(Math.min(...prices)) + (new Set(prices).size > 1 ? "-ден" : "");
    const el = document.createElement("button");
    el.className = "card";
    el.innerHTML = `
      <div class="poster ${catClass[ev.category] || "c-film"}">
        <img alt="" loading="lazy">
        <span class="badge"></span>
        <span class="date">${date.slice(0, 5)}</span>
        <span class="letter"></span>
      </div>
      <div class="body">
        <h3></h3><div class="meta"></div>
        <div class="times"></div>
        <div class="foot"><span class="ns">${ev.sessions.length} сеанс</span><span class="price">${priceText}</span></div>
      </div>`;
    const img = el.querySelector("img");
    img.onload = () => { const l = el.querySelector(".letter"); if (l) l.remove(); };
    img.onerror = () => {
      const fb = `/poster/${ev.event_id}.svg`;
      if (!img.src.endsWith(fb)) img.src = fb; else img.remove();
    };
    img.src = posterUrl(ev);
    el.querySelector(".badge").textContent = ev.category;
    el.querySelector(".letter").textContent = ev.title.charAt(0);
    el.querySelector("h3").textContent = ev.title;
    el.querySelector(".meta").textContent = venues.length === 1
      ? `${first.city}, ${first.venue}` : `${first.city} · ${venues.length} орын`;
    const times = el.querySelector(".times");
    ev.sessions.slice(0, 4).forEach(s => {
      const t = document.createElement("span");
      t.textContent = s.start_time.split(" ")[1];
      times.appendChild(t);
    });
    if (ev.sessions.length > 4) {
      const m = document.createElement("span");
      m.className = "more";
      m.textContent = `+${ev.sessions.length - 4}`;
      times.appendChild(m);
    }
    el.onclick = () => openEvent(ev);
    box.appendChild(el);
  });
}
let searchTimer;
$("search").addEventListener("input", (e) => {
  query = e.target.value;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadSessions, 250);
});

/* ---------- іс-шара → сеанс таңдау → орын таңдау ---------- */
const bookingSheet = $("booking").querySelector(".sheet");
const sheetBody = bookingSheet.querySelector(".sheet-body");
const picker = document.createElement("div");
picker.id = "bk-sessions";
picker.className = "picker";
bookingSheet.insertBefore(picker, sheetBody);
const bkPoster = document.createElement("img");
bkPoster.id = "bk-poster";
bkPoster.className = "bk-poster";
bkPoster.alt = "";
bkPoster.onerror = () => {
  const fb = `/poster/${curEvent.event_id}.svg`;
  if (!bkPoster.src.endsWith(fb)) bkPoster.src = fb; else bkPoster.hidden = true;
};
bookingSheet.querySelector(".sheet-head").prepend(bkPoster);
let curEvent = null;

function dayLabel(ddmmyyyy) {
  const [dd, mm, yy] = ddmmyyyy.split(".").map(Number);
  const d = new Date(yy, mm - 1, dd);
  return `${dd} ${MONTHS[mm - 1]}, ${WD_FULL[d.getDay()]}`;
}

function renderPicker() {
  picker.innerHTML = "";
  if (!curEvent || curEvent.sessions.length < 2) return;
  const title = document.createElement("div");
  title.className = "ptitle";
  title.textContent = "Сеансты таңдаңыз";
  picker.appendChild(title);
  const days = new Map();
  curEvent.sessions.forEach(s => {
    const day = s.start_time.split(" ")[0];
    if (!days.has(day)) days.set(day, []);
    days.get(day).push(s);
  });
  days.forEach((list, day) => {
    const row = document.createElement("div");
    row.className = "pday";
    row.innerHTML = `<div class="pdate"></div><div class="pslots"></div>`;
    row.querySelector(".pdate").textContent = dayLabel(day);
    const slots = row.querySelector(".pslots");
    list.forEach(s => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "slot" + (current && current.id === s.id ? " on" : "");
      b.innerHTML = `<b></b><small></small><em></em>`;
      b.querySelector("b").textContent = s.start_time.split(" ")[1];
      b.querySelector("small").textContent = `${s.venue} · ${s.hall}`;
      b.querySelector("em").textContent = money(s.price);
      b.onclick = () => pickSession(s);
      slots.appendChild(b);
    });
    picker.appendChild(row);
  });
}

async function openEvent(ev) {
  curEvent = ev;
  current = null;
  seatsData = [];
  selected.clear();
  setMsg("");
  bkPoster.hidden = false;
  bkPoster.src = posterUrl(ev);
  $("bk-title").textContent = ev.title;
  $("bk-desc").textContent = ev.description || "";
  $("bk-meta").textContent = [
    ev.sessions.length > 1 ? `${ev.sessions.length} сеанс` : "",
    ev.duration_min ? `${ev.duration_min} мин` : "",
    `${ev.age_limit || 0}+`
  ].filter(Boolean).join(" · ");
  sheetBody.hidden = true;
  renderPicker();
  openModal($("booking"));
  if (ev.sessions.length === 1) await pickSession(ev.sessions[0]);
}

async function pickSession(s) {
  current = s;
  selected.clear();
  setMsg("");
  $("bk-meta").textContent =
    `${s.start_time} · ${s.venue}, ${s.hall}` +
    (s.duration_min ? ` · ${s.duration_min} мин` : "") + ` · ${s.age_limit || 0}+`;
  sheetBody.hidden = false;
  renderPicker();
  await loadSeats();
  if (curEvent && curEvent.sessions.length > 1) sheetBody.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function startSeatPoll() {
  stopSeatPoll();
  seatPoller = setInterval(() => {
    if (current && !$("booking").hidden && $("pay").hidden) loadSeats(true);
  }, 10000);
}

function stopSeatPoll() {
  clearInterval(seatPoller);
  seatPoller = null;
}

async function loadSeats(silent = false) {
  if (!current) return;
  const r = await api(`/api/sessions/${current.id}/seats`);
  if (!r.ok) return;
  seatsData = r.data;

  const takenIds = new Set(seatsData.filter(st => st.taken).map(st => st.id));
  let removed = false;
  selected.forEach(id => {
    if (takenIds.has(id)) {
      selected.delete(id);
      removed = true;
    }
  });
  if (removed && silent) {
    setMsg("Кейбір таңдалған орындар жаңа ғана сатылды немесе брондалды.", false);
  }
  renderHall();
  if (!silent) startSeatPoll();
}

function isArenaHall() {
  if (!current) return false;
  const v = `${current.venue || ""} ${current.hall || ""}`;
  return /arena|арена/i.test(v);
}

function makeSeat(st, r, extra) {
  const b = document.createElement("button");
  b.className = "seat" + (extra ? " " + extra : "") + (st.taken ? " taken" : "") + (selected.has(st.id) ? " sel" : "");
  b.textContent = st.seat_number;
  b.disabled = st.taken;
  b.setAttribute("aria-label", `${r}-қатар, ${st.seat_number}-орын`);
  b.onclick = () => { selected.has(st.id) ? selected.delete(st.id) : selected.add(st.id); renderHall(); };
  return b;
}

function renderHall() {
  const rows = {};
  seatsData.forEach(st => (rows[st.row_number] ||= []).push(st));
  const hall = $("hall");
  const map = hall.closest(".map");
  const arena = isArenaHall();
  map.classList.toggle("arena", arena);
  map.querySelector(".screen-label").textContent = arena ? "Сахна" : "Экран / сахна";
  hall.classList.toggle("arena-hall", arena);
  hall.innerHTML = "";

  const rowKeys = Object.keys(rows).sort((x, y) => x - y);
  const total = rowKeys.length;
  const floorRows = Math.max(1, Math.round(total / 4));

  rowKeys.forEach((r, ri) => {
    const list = rows[r].slice().sort((x, y) => x.seat_number - y.seat_number);
    const row = document.createElement("div");
    row.className = "row";
    row.innerHTML = `<span class="rn">${r}</span>`;

    if (!arena) {
      list.forEach(st => row.appendChild(makeSeat(st, r)));
      hall.appendChild(row);
      return;
    }

    if (ri === 0) {
      const t = document.createElement("div");
      t.className = "zone-title";
      t.textContent = "Партер / фан-зона";
      hall.appendChild(t);
    }
    if (ri === floorRows) {
      const t = document.createElement("div");
      t.className = "zone-title tribune";
      t.textContent = "Трибуна";
      hall.appendChild(t);
    }

    const n = list.length;
    const side = Math.max(1, Math.round(n * 0.25));
    const blocks = [list.slice(0, side), list.slice(side, n - side), list.slice(n - side)];
    const aisle = 22 + ri * 6;
    const curve = 8 + ri * 1.4;
    row.classList.add("arena-row");
    row.style.paddingBottom = Math.round(curve) + "px";
    const mid = (n - 1) / 2;
    let idx = 0;
    blocks.forEach((blk, bi) => {
      const g = document.createElement("div");
      g.className = "block";
      blk.forEach(st => {
        const d = (idx - mid) / (mid || 1);
        const b = makeSeat(st, r, ri < floorRows ? "floor" : "");
        b.style.transform = `translateY(${(-curve * d * d).toFixed(1)}px)`;
        g.appendChild(b);
        idx++;
      });
      row.appendChild(g);
      if (bi < 2) {
        const sp = document.createElement("span");
        sp.className = "aisle";
        sp.style.width = aisle + "px";
        row.appendChild(sp);
      }
    });
    const rr = document.createElement("span");
    rr.className = "rn";
    rr.textContent = r;
    row.appendChild(rr);
    hall.appendChild(row);
  });
  updateSummary();
}

function updateSummary() {
  const picked = seatsData.filter(st => selected.has(st.id));
  const box = $("picked");
  box.innerHTML = "";
  if (!picked.length) box.textContent = "Орын таңдалмаған";
  picked.forEach(st => {
    const chip = document.createElement("span");
    chip.textContent = `${st.row_number}-қатар, ${st.seat_number}`;
    box.appendChild(chip);
  });
  $("total").textContent = picked.length ? money(picked.length * current.price) : "";
  $("btn-buy").disabled = picked.length === 0;
}

function setMsg(text, ok) {
  const m = $("msg");
  m.textContent = text;
  m.className = "msg" + (text ? (ok ? " ok" : " err") : "");
}

/* ---------- брондау (10 минут) және төлем ---------- */
$("btn-buy").onclick = async () => {
  setMsg("");
  const r = await api("/api/hold", { session_id: current.id, seat_ids: [...selected] });
  if (!r.ok) {
    setMsg(r.data.error || "Қате болды", false);
    if (r.status === 401) { await loadMe(); openAuth("login"); }
    await loadSeats();
    return;
  }
  $("pay-sum").textContent = `${current.title}: ${r.data.count} билет, ${money(r.data.total)}`;
  $("pay-msg").textContent = ""; $("pay-msg").className = "msg";
  deadline = Date.now() + r.data.seconds * 1000;
  clearInterval(timer);
  timer = setInterval(tick, 1000);
  tick();
  openModal($("pay"));
};

function tick() {
  const left = Math.max(0, Math.round((deadline - Date.now()) / 1000));
  $("pay-timer").textContent = `${pad(Math.floor(left / 60))}:${pad(left % 60)}`;
  if (left === 0) {
    stopPay();
    closeModal($("pay"));
    selected.clear();
    setMsg("Брондау уақыты өтті. Орындарды қайта таңдаңыз.", false);
    loadSeats();
  }
}
function stopPay() { clearInterval(timer); timer = null; }
async function cancelPay() { stopPay(); await api("/api/release", {}); selected.clear(); await loadSeats(); }

function payErr(t) { const m = $("pay-msg"); m.textContent = t; m.className = "msg err"; }

$("pay-btn").onclick = async () => {
  if (!$("p-exp").value || $("p-cvv").value.length !== 3) return payErr("Мерзімі мен CVV кодын енгізіңіз");
  $("pay-btn").disabled = true;
  const r = await api("/api/buy", { card: $("p-card").value });
  $("pay-btn").disabled = false;
  if (!r.ok) {
    payErr(r.data.error || "Қате болды");
    if (r.status === 410) { stopPay(); closeModal($("pay")); await loadSeats(); }
    return;
  }
  stopPay();
  closeModal($("pay"));
  selected.clear();
  setMsg(`Тапсырыс №${r.data.order_id} төленді: ${r.data.count} билет, ${money(r.data.total)}. QR-код «Билеттерім» бөлімінде.`, true);
  await loadSeats();
};

init();