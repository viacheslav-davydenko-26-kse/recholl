// Shared by the Today and History pages: API calls, texts, DOM helpers and the results view.
// Text goes into the page only through textContent. The one exception is `rich`, which
// takes the server's escaped `*_html` fields (tests/test_web_page.py checks this).

export const T = {}; // the owner's `page_*` texts from /api/texts, without the prefix

class Expired extends Error {}

export async function api(method, path, body) {
  const init = { method, credentials: "same-origin", headers: {} };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const reply = await fetch(path, init);
  if (reply.status === 401) {
    expired();
    throw new Expired();
  }
  if (!reply.ok) throw new Error(`${method} ${path}: ${reply.status}`);
  return reply.status === 204 ? null : reply.json();
}

export function expired() {
  screen().replaceChildren();
  document.getElementById("nav").hidden = true;
  document.getElementById("expired").hidden = false;
}

export const screen = () => document.getElementById("screen");

export function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

export function rich(cls, safeHtml) {
  const node = el("div", `rich ${cls}`);
  node.innerHTML = safeHtml; // server-escaped subset: b, i, s, u, code, pre, a, blockquote
  for (const a of node.querySelectorAll("a")) {
    a.target = "_blank";
    a.rel = "noopener noreferrer";
  }
  return node;
}

export function button(text, onClick, cls = "") {
  const node = el("button", cls, text);
  node.type = "button";
  node.addEventListener("click", () => onClick(node));
  return node;
}

export const fmt = (text, values) => text.replace(/\{(\w+)\}/g, (_, k) => String(values[k]));

export function busy(on) {
  for (const b of screen().querySelectorAll("button, textarea")) b.disabled = on;
}

// Load the texts, set the language and the nav, then run `main`; any failure shows a retry.
export async function boot(main) {
  try {
    const texts = await api("GET", "/api/texts");
    Object.assign(T, texts.texts);
    document.documentElement.lang = texts.language;
    const here = location.pathname;
    for (const [id, text, path] of [
      ["to-today", T.nav_today, "/today"],
      ["to-history", T.nav_history, "/history"],
    ]) {
      const link = document.getElementById(id);
      link.textContent = text;
      if (here === path) link.setAttribute("aria-current", "page");
    }
    document.getElementById("nav").hidden = false;
    await main();
  } catch (error) {
    failed(error);
  }
}

export function failed(error) {
  if (error instanceof Expired) return;
  console.error(error);
  const retry = button(T.retry || "↻", () => location.reload());
  screen().replaceChildren(el("p", "notice", T.error || "Error"), retry);
}

const MARKS = () => ({
  right: T.mark_right,
  partial: T.mark_partial,
  wrong: T.mark_wrong,
  pending: T.mark_pending,
});

function resultItem(item) {
  const box = el("article", `card result ${item.mark}`);
  const head = el("div", "result-head");
  head.append(el("h3", "", fmt(T.result, { number: item.number })));
  if (item.removed) {
    box.append(head, el("p", "muted", T.removed));
    return box;
  }
  head.append(el("span", `mark ${item.mark}`, MARKS()[item.mark]));
  box.append(head, rich("prompt", item.prompt_html));
  const given = item.type === "open" ? el("p", "given", item.given) : rich("given", item.given_html);
  box.append(el("h4", "", T.your_answer), given);
  if (item.type === "open" && item.score !== null) {
    box.append(el("p", "", fmt(T.score, { score: Math.round(item.score * 100) })));
  }
  if (item.feedback) box.append(el("h4", "", T.feedback), el("p", "given", item.feedback));
  if (item.type === "choice") {
    box.append(el("h4", "", T.correct), rich("given", item.correct_html));
  } else {
    box.append(el("h4", "", T.reference), rich("", item.correct_html));
  }
  if (item.explanation_html) box.append(el("h4", "", T.why), rich("", item.explanation_html));
  return box;
}

// Show a submitted quiz's results in `box`. While open answers are being graded, poll every
// 2 s for up to 2 minutes. `expectGrading`: the submit said grading starts, so keep polling a
// few times even if the first look comes before the grading has begun.
export async function showResults(box, quizId, expectGrading = false) {
  let tries = 0;
  const draw = async (note) => {
    if (!box.isConnected) return;
    const r = await api("GET", `/api/quiz/${quizId}/results`);
    const pending = r.items.some((i) => i.type === "open" && i.mark === "pending" && !i.removed);
    const view = [el("h2", "", fmt(T.results, { date: r.date }))];
    if (r.choice_total) {
      view.push(el("p", "", fmt(T.right, { right: r.right, total: r.choice_total })));
    }
    if (note) view.push(el("p", "notice", note));
    const waiting = r.grading || (expectGrading && pending && tries < 3);
    if (waiting && tries < 60) view.push(el("p", "notice", T.grading));
    if (waiting && tries >= 60) view.push(el("p", "notice", T.grading_slow));
    if (r.failure && !waiting) view.push(el("p", "notice", r.failure === "budget" ? T.grade_budget : T.grade_error));
    if (r.can_grade && !waiting) view.push(button(T.grade_again, regrade));
    view.push(...r.items.map(resultItem));
    box.replaceChildren(...view);
    if (waiting && tries++ < 60) setTimeout(() => draw().catch(failed), 2000);
  };
  const regrade = async (node) => {
    node.disabled = true;
    const g = await api("POST", `/api/quiz/${quizId}/grade`).catch(failed);
    if (!g) return;
    tries = 0;
    expectGrading = g.status === "started";
    const notes = { nothing: T.grade_nothing, no_ai: T.no_ai, busy: null, started: null };
    await draw(notes[g.status] ?? null);
  };
  await draw();
}
