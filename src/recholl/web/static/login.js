// Opened from the bot's /web link: /login#<token>. Trade the token for an HttpOnly cookie,
// drop it from the address bar and history at once, then open Today.
const token = location.hash.slice(1);
history.replaceState(null, "", location.pathname);

function expired() {
  document.getElementById("wait").hidden = true;
  document.getElementById("expired").hidden = false;
}

if (!token) {
  expired();
} else {
  fetch("/api/session", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
  })
    .then((reply) => (reply.ok ? location.replace("/today") : expired()))
    .catch(expired);
}
