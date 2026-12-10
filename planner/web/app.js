// todo-planner PWA: oggi · todo · week. No build step; the server API with the Bearer token kept on this device.
const $app = document.getElementById("app");
const WD = ["dom", "lun", "mar", "mer", "gio", "ven", "sab"];
const WD_SHORT = ["lu", "ma", "me", "gi", "ve", "sa", "do"];
const MONTHS = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"];
const TIER = { da_fare: "[!]", se_tempo: "[ ]", bonus: "[+]" };
const KIND = { priorita: "priorità", riscaldamento: "riscaldamento", svago: "svago" };

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const token = () => localStorage.getItem("tp-token") || "";
const hm = (min) => { const h = Math.floor(min / 60), m = min % 60; return h ? `${h} h ${String(m).padStart(2, "0")} min` : `${m} min`; };
const dateOf = (iso) => { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d); };
const dm = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;
const bar = (pct, w = 10) => { const n = pct == null ? 0 : Math.round((w * pct) / 100); return "▓".repeat(n) + "░".repeat(w - n); };

class AuthError extends Error {}

async function api(method, path, body) {
  const r = await fetch(path, {
    method, headers: { Authorization: `Bearer ${token()}`, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (r.status === 401) throw new AuthError();
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error((data && data.detail) || `HTTP ${r.status}`);
  return data;
}

// ---------- state ----------
const S = { push: "", view: "oggi", today: null, todos: null, week: null, now: null, nowState: "", editing: null, error: "", timer: null };

function route() {
  const h = location.hash.replace(/^#\/?/, "");
  S.view = ["todo", "week"].includes(h) ? h : "oggi";
  S.editing = null;
  load();
}

async function load() {
  clearTimeout(S.timer);
  if (!token()) return renderLogin();
  try {
    if (S.view === "oggi") S.today = await api("GET", "/api/today");
    if (S.view === "todo") S.todos = (await api("GET", "/api/todos")).todos;
    if (S.view === "week") S.week = await api("GET", "/api/week");
    S.error = "";
  } catch (e) {
    if (e instanceof AuthError) return renderLogin("token non valido");
    S.error = `server non raggiungibile: ${e.message}`;
  }
  render();
  const busy = (S.view === "oggi" && S.today?.in_corso?.length) || (S.view === "week" && S.week?.in_corso?.length);
  S.timer = setTimeout(load, busy ? 4000 : 60000);
}

// ---------- views ----------
function shell(head, body, actions = "") {
  const tab = (v, label) => `<a href="#/${v === "oggi" ? "" : v}" class="${S.view === v ? "on" : ""}" ${S.view === v ? 'aria-current="page"' : ""}>${label}</a>`;
  $app.innerHTML = `${head}${body}${actions}
    <nav aria-label="Sezioni">${tab("oggi", "oggi")}${tab("todo", "todo")}${tab("week", "week")}</nav>`;
}

function render() {
  if (S.view === "todo") return renderTodo();
  if (S.view === "week") return renderWeek();
  return renderToday();
}

function renderToday() {
  const t = S.today;
  if (!t) return shell(`<header><h1>todo</h1></header>`, `<main><p class="empty">${esc(S.error || "carico…")}</p></main>`);
  const d = dateOf(t.data);
  const head = `<header><h1>todo · ${WD[d.getDay()]} ${dm(t.data)}</h1>
    <span class="sub">${t.ora} · ${hm(t.liberi_min)} liberi fino alle ${t.fino_alle}</span></header>`;
  const p = t.piano;
  const thinking = t.in_corso.includes("day");
  let plan;
  if (thinking) plan = `<p class="empty">ci penso…</p>`;
  else if (!p) plan = `<p class="empty">nessun piano per oggi.</p>`;
  else if (!p.blocchi.length) plan = `<p class="empty">${esc(p.nota || "niente da pianificare: le finestre libere di oggi sono finite.")}</p>`;
  else plan = `${p.nota ? `<p class="note">${esc(p.nota)}</p>` : ""}
    <div class="plan">${p.blocchi.map((b, i) => `<span class="t">${b.inizio}</span>
      <label class="${b.fascia} ${b.fatto ? "done" : ""}"><input type="checkbox" data-block="${i}" ${b.fatto ? "checked" : ""}>
      <span>${TIER[b.fascia]} ${esc(b.titolo)} · ${b.min}′${b.minimo && !b.fatto ? `<span class="min">minimo: ${esc(b.minimo)}</span>` : ""}</span></label>`).join("")}</div>
    <span class="legend">[!] da fare   [ ] se c'è tempo   [+] bonus</span>`;
  const bars = t.settimana.length ? `<section class="box bars"><span class="muted">› todo week</span>${goalLines(t.settimana, false)}</section>` : "";
  const close = t.chiusura ? `<section class="box"><span class="muted">› chiusura</span><span>${esc(t.chiusura.riepilogo)}</span></section>` : "";
  const qs = t.domande.length ? `<a href="#/week" class="muted">? ${t.domande.length} ${t.domande.length === 1 ? "domanda in attesa" : "domande in attesa"}</a>` : "";
  const later = t.rimandati.length ? `<span class="muted">rimandati: ${t.rimandati.map(esc).join(" · ")}</span>` : "";
  const body = `<main>
    ${S.error ? `<p class="err">${esc(S.error)}</p>` : ""}
    <section><h2># piano di oggi</h2>${plan}
      <button class="linkbtn" data-act="replan" ${thinking ? "disabled" : ""}>› ripianifica da adesso</button></section>
    ${close}${bars}${nowCard()}${qs}${later}${pushLink()}</main>`;
  const actions = `<div class="actions"><button class="primary" data-act="now">› cosa faccio ora?</button>
    <button class="square" data-act="add" aria-label="Aggiungi todo">+</button></div>`;
  shell(head, body, actions);
}

function nowCard() {
  if (!S.nowState) return "";
  if (S.nowState === "thinking") return `<section class="now"><span class="muted">› todo now</span><span>ci penso…</span></section>`;
  if (S.nowState === "error") return `<section class="now"><span class="muted">› todo now</span><span class="err">${esc(S.error)}</span></section>`;
  const s = S.now;
  return `<section class="now" aria-label="Cosa faccio ora">
    <span class="muted">› todo now</span>
    <strong>→ ${esc(s.cosa)} (${s.durata_min}′)</strong>
    <span>${KIND[s.tipo] || s.tipo}: ${esc(s.perche)}</span>
    <span class="muted">primo passo: ${esc(s.primo_passo)}</span>
    <div class="row"><button class="btn solid" data-now="fatto">[f]atto</button>
      <button class="btn" data-now="altro">[a]ltro</button><button class="btn" data-now="dopo">[d]opo</button></div></section>`;
}

function goalLines(goals, full) {
  const w = Math.max(...goals.map((g) => g.chiave.length));
  const today = new Date();
  return goals.map((g) => {
    const count = g.unita === "%" ? `${g.pct ?? 0}%` : `${fmt(g.fatto)}/${fmt(g.target)}`;
    let extra = "";
    if (full && g.entro) {
      const days = (dateOf(g.entro) - today) / 86400000;
      extra = g.pct >= 100 ? "ok" : `<span class="${days < 7 ? "due-soon" : ""}">entro ${dm(g.entro)}</span>`;
    } else if (full && g.pct >= 100) extra = "ok";
    return `<span>${esc(g.chiave.padEnd(w))}  ${bar(g.pct)}  ${esc(count.padEnd(6))}${extra ? " " + extra : ""}</span>`;
  }).join("");
}
const fmt = (n) => (Number.isInteger(n) ? n : n.toFixed(1));

function renderTodo() {
  const list = S.todos || [];
  const open = list.filter((t) => !t.done), doneToday = list.filter((t) => t.done && t.done_today);
  const head = `<header><h1>todo ls</h1><span class="sub">${open.length} aperti · ${list.filter((t) => t.done).length} fatti</span></header>
    <form class="add" data-form="add"><label for="nuovo" class="muted" style="position:absolute;left:-9999px">Nuovo todo</label>
      <input id="nuovo" name="text" placeholder="› todo add …" autocomplete="off" required><button>add</button></form>`;
  const groups = [];
  for (const t of open) {
    const g = groups.find((x) => x.name === t.section) || (groups.push({ name: t.section, items: [] }), groups.at(-1));
    g.items.push(t);
  }
  const row = (t) => S.editing === t.n
    ? `<form class="edit" data-form="edit" data-n="${t.n}"><input name="text" value="${esc(t.text)}" aria-label="Testo del todo" required>
        <button>salva</button><button type="button" class="ghost" data-act="del" data-n="${t.n}">elimina</button>
        <button type="button" class="ghost" data-act="cancel">annulla</button></form>`
    : `<div class="todo ${t.done ? "done" : ""}"><span class="n">${t.done ? "" : t.n}</span>
        <input type="checkbox" data-todo="${t.n}" ${t.done ? "checked" : ""} aria-label="${esc(t.text)}">
        <button class="txt" data-edit="${t.n}">${esc(t.text)}</button>
        ${t.est_min && !t.done ? `<span class="est">${t.est_min >= 60 && t.est_min % 60 === 0 ? t.est_min / 60 + " h" : t.est_min + "′"}</span>` : ""}</div>`;
  const body = `<main class="todos">
    ${S.error ? `<p class="err">${esc(S.error)}</p>` : ""}
    ${!list.length ? `<p class="empty">lista vuota: aggiungi il primo todo.</p>` : ""}
    ${groups.map((g) => `<section>${g.name ? `<h2># ${esc(g.name.toLowerCase())}</h2>` : ""}${g.items.map(row).join("")}</section>`).join("")}
    ${doneToday.length ? `<section><h2># fatti oggi</h2>${doneToday.map(row).join("")}</section>` : ""}</main>`;
  shell(head, body);
}

function renderWeek() {
  const w = S.week;
  if (!w) return shell(`<header><h1>todo week</h1></header>`, `<main><p class="empty">${esc(S.error || "carico…")}</p></main>`);
  const p = w.piano;
  const thinking = w.in_corso.includes("week");
  const range = p ? `${Number(p.inizio.slice(8, 10))}–${Number(p.fine.slice(8, 10))} ${MONTHS[Number(p.fine.slice(5, 7)) - 1]}` : "";
  const head = `<header><h1>todo week${range ? " · " + range : ""}</h1>
    <span class="sub">${p ? esc(p.fase) + (p.scadenza_fase ? ` · scadenza fase ${dm(p.scadenza_fase)}` : "") : "nessun piano della settimana"}</span></header>`;
  const goals = w.obiettivi.length ? `<section class="bars" style="gap:6px;font-size:13px;line-height:1.5"><h2 style="margin-bottom:2px"># obiettivi della settimana</h2>
      ${goalLines(w.obiettivi, true)}<span class="muted" style="margin-top:4px">fonte: Piano d'azione dic 2026 – lug 2027</span></section>` : "";
  const days = `<section style="gap:6px"><h2 style="margin-bottom:2px"># giorni · piani completati</h2><div class="days">
    ${w.giorni.map((d, i) => `<span class="${d.oggi ? "today" : d.completato_pct == null && d.data > w.giorni.find((x) => x.oggi)?.data ? "future" : ""}">
      <span class="col">${d.completato_pct != null ? `<span class="fill" style="height:${Math.max(d.completato_pct, 2)}%"></span>` : ""}</span>${WD_SHORT[i]}</span>`).join("")}</div></section>`;
  const prop = p && p.proposta.length ? `<section class="box"><span class="muted">› proposta per i prossimi giorni</span>
    ${p.proposta.map((x) => `<span>${WD_SHORT[(dateOf(x.giorno).getDay() + 6) % 7]}  ${x.cose.map(esc).join(" · ")}</span>`).join("")}
    ${p.nota ? `<span class="muted">${esc(p.nota)}</span>` : ""}</section>` : (p && p.nota ? `<p class="note">${esc(p.nota)}</p>` : "");
  const qs = w.domande.length ? `<section class="q"><h2 style="margin-bottom:2px"># domande in attesa · ${w.domande.length}</h2>
    ${w.domande.map((q) => `<span>${esc(q.testo)}</span><div class="row">${q.opzioni.map((o) => `<button class="btn" data-q="${q.id}" data-a="${esc(o)}">${esc(o)}</button>`).join("")}</div>`).join("")}</section>` : "";
  const body = `<main style="gap:18px">${S.error ? `<p class="err">${esc(S.error)}</p>` : ""}
    ${thinking ? `<p class="empty">ci penso…</p>` : ""}${goals}${days}${prop}${qs}${estimates(w.stime)}</main>`;
  const actions = `<div class="actions"><button class="primary dark" data-act="replan-week" ${thinking ? "disabled" : ""}>› ripianifica la settimana</button></div>`;
  shell(head, body, actions);
}

function estimates(st) {
  if (!st || !st.ultimi.length) return "";
  const head = st.fattore == null ? `ancora pochi dati (${st.campioni})`
    : `le attività durano ×${String(st.fattore).replace(".", ",")} rispetto alle stime · ${st.campioni} misure`;
  return `<section style="gap:6px;font-size:13px;line-height:1.5"><h2 style="margin-bottom:2px"># stime e tempi reali</h2>
    <span>${head}</span>${st.ultimi.map((s) => `<span class="muted">${esc(s.todo)} · ${s.stima_min}′ → ${s.reale_min}′</span>`).join("")}</section>`;
}

function renderLogin(msg = "") {
  $app.innerHTML = `<div class="login"><h1>todo</h1>
    <span class="muted">Il token è TODO_TOKEN nel file .env del server. Resta su questo dispositivo.</span>
    <form data-form="login"><label for="tok" style="position:absolute;left:-9999px">Token</label>
      <input id="tok" name="token" type="password" autocomplete="current-password" placeholder="token" required><button>entra</button></form>
    ${msg ? `<span class="err">${esc(msg)}</span>` : ""}</div>`;
  document.getElementById("tok").focus();
}

// ---------- notifications ----------
const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

function pushLink() {
  if (!pushSupported()) return window.isSecureContext ? "" : `<span class="muted">notifiche: servono HTTPS (tailscale serve)</span>`;
  if (S.push === "on") return `<button class="linkbtn" data-act="push-test">› notifiche attive · prova</button>`;
  if (S.push === "denied") return `<span class="muted">notifiche bloccate nelle impostazioni del browser</span>`;
  return `<button class="linkbtn" data-act="push-on">› attiva le notifiche</button>`;
}

async function pushState() {
  if (!pushSupported()) return;
  if (Notification.permission === "denied") { S.push = "denied"; return; }
  const reg = await navigator.serviceWorker.ready;
  S.push = (await reg.pushManager.getSubscription()) ? "on" : "";
}

const keyBytes = (b64) => { const s = atob(b64.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (b64.length % 4)) % 4)); return Uint8Array.from(s, (c) => c.charCodeAt(0)); };

async function pushOn() {
  if ((await Notification.requestPermission()) !== "granted") { S.push = "denied"; return render(); }
  const { key } = await api("GET", "/api/push/key");
  const reg = await navigator.serviceWorker.ready;
  const sub = (await reg.pushManager.getSubscription()) || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
  await api("POST", "/api/push/subscribe", { subscription: sub.toJSON() });
  S.push = "on"; render();
}

// ---------- «cosa faccio ora?» ----------
async function askNow() {
  S.nowState = "thinking"; render();
  try {
    let data = await api("GET", "/api/now?wait=0");
    for (let i = 0; data.pending && i < 8; i++) data = await api("GET", "/api/now?wait=20");
    if (data.pending) throw new Error("nessun suggerimento pronto: riprova tra poco");
    S.now = data.suggestion; S.nowState = "ready";
  } catch (e) {
    if (e instanceof AuthError) return renderLogin("token non valido");
    S.error = e.message; S.nowState = "error";
  }
  render();
}

async function answerNow(action) {
  const s = S.now;
  S.nowState = action === "altro" ? "thinking" : ""; render();
  try {
    await api("POST", `/api/now/${action}`, { suggestion: s });
    if (action === "altro") return askNow();
  } catch (e) { S.error = e.message; }
  load();
}

// ---------- events ----------
$app.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-act],[data-now],[data-edit],[data-q]");
  if (!el) return;
  try {
    if (el.dataset.now) return answerNow(el.dataset.now);
    if (el.dataset.edit) { S.editing = Number(el.dataset.edit); render(); document.querySelector(".edit input")?.focus(); return; }
    if (el.dataset.q) { el.disabled = true; await api("POST", `/api/questions/${el.dataset.q}`, { risposta: el.dataset.a }); return load(); }
    const act = el.dataset.act;
    if (act === "now") return askNow();
    if (act === "push-on") { el.disabled = true; return pushOn(); }
    if (act === "push-test") {
      el.disabled = true; el.textContent = "› invio…";
      const { sent } = await api("POST", "/api/push/test");
      el.textContent = sent ? "› notifica inviata" : "› non inviata: riattiva le notifiche";
      if (!sent) S.push = "";
      setTimeout(render, 4000); return;
    }
    if (act === "add") { location.hash = "#/todo"; setTimeout(() => document.getElementById("nuovo")?.focus(), 150); return; }
    if (act === "replan") { el.disabled = true; await api("POST", "/api/plan?replan=true"); return load(); }
    if (act === "replan-week") { el.disabled = true; await api("POST", "/api/week/plan"); return load(); }
    if (act === "cancel") { S.editing = null; return render(); }
    if (act === "del") {
      const t = S.todos.find((x) => x.n === Number(el.dataset.n));
      S.todos = (await api("DELETE", `/api/todos/${t.n}?text=${encodeURIComponent(t.text)}`)).todos;
      S.editing = null; return render();
    }
  } catch (err) { S.error = err instanceof AuthError ? "token non valido" : err.message; render(); }
});

$app.addEventListener("change", async (e) => {
  const el = e.target;
  try {
    if (el.dataset.block !== undefined) {
      const b = S.today.piano.blocchi[Number(el.dataset.block)];
      S.today = await api("POST", "/api/plan/block", { titolo: b.titolo, fatto: el.checked });
      return render();
    }
    if (el.dataset.todo !== undefined) {
      const t = S.todos.find((x) => x.n === Number(el.dataset.todo));
      S.todos = (await api("PATCH", `/api/todos/${t.n}`, { text: t.text, done: el.checked })).todos;
      return render();
    }
  } catch (err) { S.error = err.message; load(); }
});

$app.addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, text = (new FormData(f).get("text") || new FormData(f).get("token") || "").trim();
  if (!text) return;
  try {
    if (f.dataset.form === "login") { localStorage.setItem("tp-token", text); return load(); }
    if (f.dataset.form === "add") { S.todos = (await api("POST", "/api/todos", { text })).todos; render(); document.getElementById("nuovo").focus(); return; }
    if (f.dataset.form === "edit") {
      const t = S.todos.find((x) => x.n === Number(f.dataset.n));
      S.todos = (await api("PATCH", `/api/todos/${t.n}`, { text: t.text, new_text: text })).todos;
      S.editing = null; return render();
    }
  } catch (err) { S.error = err instanceof AuthError ? "token non valido" : err.message; render(); }
});

// f / a / d on the suggestion card, like `todo now`
document.addEventListener("keydown", (e) => {
  if (S.nowState !== "ready" || e.target.matches("input") || e.ctrlKey || e.metaKey || e.altKey) return;
  const action = { f: "fatto", a: "altro", d: "dopo" }[e.key.toLowerCase()];
  if (action) answerNow(action);
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
window.addEventListener("hashchange", route);
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").then(() => pushState()).then(() => S.view === "oggi" && S.today && render()).catch(() => {});
route();
