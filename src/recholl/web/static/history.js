// The History page: the same statistics as the bot's /stats, then the days, newest first.
import { T, api, boot, button, el, failed, fmt, screen, showResults } from "./app.js";

boot(async () => {
  const [stats, history] = await Promise.all([
    api("GET", "/api/stats"),
    api("GET", "/api/history"),
  ]);
  const rows = [
    [T.stats_learned, fmt(T.of, { part: stats.cards_learned, whole: stats.cards_total })],
    [T.stats_due, stats.due_today],
    [T.stats_answers, stats.answers_total],
    [T.stats_accuracy, stats.accuracy_percent === null ? T.stats_none : `${stats.accuracy_percent}%`],
  ];
  const table = el("dl", "stats");
  for (const [name, value] of rows) table.append(el("dt", "", name), el("dd", "", value));
  const status = {
    new: T.status_new,
    in_progress: T.status_in_progress,
    submitted: T.status_submitted,
  };
  const days = history.days.map((d) => {
    const box = el("article", "card day");
    const head = el("div", "result-head");
    head.append(el("h3", "", d.date), el("span", "mark", status[d.status]));
    box.append(head, el("p", "", fmt(T.answered, { answered: d.answered, total: d.total })));
    if (d.choice_total) {
      box.append(el("p", "", fmt(T.right, { right: d.right, total: d.choice_total })));
    }
    if (d.accuracy_percent !== null) {
      box.append(el("p", "", `${T.stats_accuracy}: ${d.accuracy_percent}%`));
    }
    if (d.status === "submitted") {
      let details = null;
      const toggle = button(T.show_results, () => {
        if (details) {
          details.remove(); // also stops its polling
          details = null;
          toggle.textContent = T.show_results;
          return;
        }
        details = el("div");
        box.append(details);
        toggle.textContent = T.hide_results;
        showResults(details, d.quiz_id).catch(failed);
      });
      box.append(toggle);
    }
    return box;
  });
  screen().replaceChildren(
    el("h2", "", T.stats_title),
    table,
    el("h2", "", T.history_title),
    ...(days.length ? days : [el("p", "muted", T.history_empty)]),
  );
});
