// The Today page: cards → Read it → quiz → results, resuming wherever the day stands.
import { T, api, boot, busy, button, el, failed, fmt, rich, screen, showResults } from "./app.js";

let day; // TodayOut

boot(async () => {
  day = await api("POST", "/api/today"); // stores the day, as the reminder does
  if (day.quiz_status === "submitted") return results();
  if (day.quiz_status === "in_progress") return startQuiz();
  if (day.cards.length && !day.read_at) return cards();
  offer();
});

const show = (...nodes) => {
  screen().replaceChildren(...nodes);
  window.scrollTo(0, 0);
};

function cards() {
  const list = day.cards.map((card) => {
    const box = el("article", "card");
    box.append(el("p", "path", card.note_path));
    if (card.heading.length) box.append(el("h3", "", card.heading.join(" › ")));
    box.append(rich("text", card.html));
    return box;
  });
  const read = button(T.read_it, async () => {
    busy(true);
    const out = await api("POST", `/api/days/${day.date}/read`).catch(failed);
    if (!out) return;
    day.read_at = day.read_at || "now";
    offer(out.status === "unknown" ? T.error : null);
  }, "primary");
  show(el("h2", "", fmt(T.cards_for, { date: day.date })), ...list, read);
}

function offer(note) {
  const nodes = [el("h2", "", fmt(T.cards_for, { date: day.date }))];
  if (note) nodes.push(el("p", "notice", note));
  if (day.quiz_id === null) {
    nodes.push(el("p", "", day.cards.length ? T.day_done : T.no_cards));
  } else {
    nodes.push(el("p", "", day.cards.length ? T.quiz_offer : T.no_cards_quiz));
    const go = () => startQuiz().catch(failed);
    nodes.push(button(fmt(T.quiz_start, { count: day.quiz.length }), go, "primary"));
  }
  show(...nodes);
}

async function startQuiz() {
  busy(true);
  const out = await api("POST", `/api/quiz/${day.quiz_id}/start`);
  if (out.status === "open") return question(out.quiz);
  if (out.status === "submitted") return results();
  const notes = { expired: T.quiz_expired, empty: T.quiz_empty };
  show(el("p", "notice", notes[out.status] || T.error));
}

function question(quiz, note) {
  if (!quiz) return show(el("p", "notice", T.error));
  if (quiz.status === "submitted") return results(note);
  const nodes = [];
  if (note) nodes.push(el("p", "notice", note));
  const step = quiz.next;
  if (!step) {
    nodes.push(el("p", "", fmt(T.all_answered, { count: quiz.answered })));
    nodes.push(button(T.submit, () => submit().catch(failed), "primary"));
    return show(...nodes);
  }
  nodes.push(el("p", "muted", fmt(T.question, { number: quiz.number, total: quiz.total })));
  nodes.push(rich("prompt", step.prompt_html));
  const send = (given) => answer(step.id, given).catch(failed);
  if (step.type === "choice") {
    nodes.push(el("p", "muted", T.choice_hint));
    const options = el("div", "options");
    const choices = step.options.map((text, i) => ({ text, html: step.options_html[i] }));
    for (const option of choices) {
      const node = button("", () => send(option.text), "option");
      node.append(rich("", option.html));
      options.append(node);
    }
    nodes.push(options);
  } else {
    const box = el("textarea");
    box.maxLength = 4000;
    box.rows = 6;
    box.setAttribute("aria-label", T.type_answer);
    const confirm = button(T.confirm, () => send(box.value), "primary");
    confirm.disabled = true;
    box.addEventListener("input", () => {
      confirm.disabled = !box.value.trim();
    });
    nodes.push(el("p", "muted", T.type_answer), box, confirm);
  }
  show(...nodes);
}

async function answer(questionId, given) {
  busy(true);
  const body = { question_id: questionId, given };
  const out = await api("POST", `/api/quiz/${day.quiz_id}/answer`, body);
  const notes = { already: T.already, closed: T.closed, changed: T.changed };
  question(out.quiz, notes[out.result]);
}

async function submit() {
  busy(true);
  const out = await api("POST", `/api/quiz/${day.quiz_id}/submit`);
  if (out.result === "submitted" || out.result === "already") return results(null, out.grading);
  if (out.result === "unfinished") {
    return question(await api("GET", `/api/quiz/${day.quiz_id}`), T.unfinished);
  }
  show(el("p", "notice", T.error));
}

function results(note, grading = false) {
  const box = el("div");
  show(...(note ? [el("p", "notice", note)] : []), box);
  return showResults(box, day.quiz_id, grading);
}
