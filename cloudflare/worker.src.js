// Tennis-Dashboard als Cloudflare Worker (kostenloser Plan).
//
// Quelle für worker.js. Nach Änderungen hier oder an dashboard/index.html: python3 cloudflare/build.py
//
// Benötigt im Worker:
//   KV-Bindung  TENNIS   (ein KV-Namespace, speichert den letzten Stand)
//   Secret      PASSWORD (dein Login-Passwort fürs Dashboard)
//   Secret      UPDATE_KEY (derselbe Wert wie das GitHub-Secret DASHBOARD_KEY)
//   Secret      GH_TOKEN (optional: GitHub-Token mit „Actions: Read and write“ auf tennis-watcher,
//               damit der Knopf „Jetzt abfragen“ einen Sofort-Lauf starten kann)
//
// Wege:
//   GET  /           Dashboard (nach Login)
//   GET  /data.json  letzter Stand (nach Login)
//   POST /login      Passwort prüfen, Cookie für 1 Jahr setzen
//   GET  /logout     Cookie löschen
//   POST /refresh    Sofort-Lauf bei GitHub starten (nach Login, höchstens alle 3 Minuten)
//   POST /update     neuer Stand vom GitHub-Lauf (Authorization: Bearer UPDATE_KEY)

const PAGE = __PAGE__;

const COOKIE = "tennis_auth";
const REPO = "tennisbuchungwell-sys/tennis-watcher";
const WORKFLOW = "watch.yml";
const REFRESH_GAP = 3 * 60 * 1000;

async function sha256(s) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, "0")).join("");
}

// zeitkonstanter Vergleich
function same(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

async function token(env) {
  return sha256("tennis-dashboard|" + env.PASSWORD);
}

async function loggedIn(req, env) {
  const c = req.headers.get("Cookie") || "";
  const m = c.match(new RegExp("(?:^|;\\s*)" + COOKIE + "=([a-f0-9]{64})"));
  return !!m && same(m[1], await token(env));
}

const html = (body, status = 200, extra = {}) =>
  new Response(body, { status, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", ...extra } });

function loginPage(wrong) {
  return html(`<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Freie Tennisplätze</title>
<meta name="theme-color" content="#16457a">
<style>
:root{color-scheme:light dark}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#16457a;color:#fff;font:16px/1.5 system-ui,-apple-system,sans-serif}
form{width:min(340px,90vw);display:grid;gap:12px}
h1{margin:0 0 6px;font-size:34px;line-height:1.05}
input{font:16px system-ui;padding:12px;border-radius:10px;border:0;min-height:44px}
button{font:600 16px system-ui;min-height:44px;border:0;border-radius:999px;background:#dff23a;color:#16211a;cursor:pointer}
p{margin:0;color:#ffd3cf}
</style></head><body>
<form method="post" action="/login">
<h1>Freie Tennisplätze</h1>
<input type="password" name="password" autocomplete="current-password" placeholder="Passwort" aria-label="Passwort" autofocus required>
${wrong ? "<p>Falsches Passwort.</p>" : ""}
<button type="submit">Anmelden</button>
</form></body></html>`, wrong ? 401 : 200);
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (!env.PASSWORD || !env.UPDATE_KEY || !env.TENNIS) {
      return html("Worker ist noch nicht fertig eingerichtet: PASSWORD, UPDATE_KEY und KV-Bindung TENNIS fehlen.", 500);
    }

    if (url.pathname === "/update" && req.method === "POST") {
      const auth = req.headers.get("Authorization") || "";
      if (!same(auth, "Bearer " + env.UPDATE_KEY)) return new Response("forbidden", { status: 403 });
      const body = await req.text();
      try {
        const d = JSON.parse(body);
        if (!d.generated || !Array.isArray(d.slots)) throw new Error("Format");
      } catch {
        return new Response("bad json", { status: 400 });
      }
      await env.TENNIS.put("data", body);
      return new Response("ok");
    }

    if (url.pathname === "/login" && req.method === "POST") {
      const f = await req.formData();
      if (!same(String(f.get("password") || ""), env.PASSWORD)) return loginPage(true);
      return new Response(null, {
        status: 303,
        headers: {
          Location: "/",
          "Set-Cookie": `${COOKIE}=${await token(env)}; Path=/; Max-Age=31536000; HttpOnly; Secure; SameSite=Lax`,
        },
      });
    }

    if (url.pathname === "/logout") {
      return new Response(null, { status: 303, headers: { Location: "/", "Set-Cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax` } });
    }

    if (!(await loggedIn(req, env))) {
      if (url.pathname === "/data.json" || url.pathname === "/refresh") return new Response("login", { status: 401, headers: { "Cache-Control": "no-store" } });
      return loginPage(false);
    }

    if (url.pathname === "/refresh" && req.method === "POST") {
      const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
      if (!env.GH_TOKEN) return json({ ok: false, error: "nicht eingerichtet" }, 501);
      const last = Number(await env.TENNIS.get("refresh_at")) || 0;
      if (Date.now() - last < REFRESH_GAP) return json({ ok: true, running: true, since: last });
      const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`, {
        method: "POST",
        headers: {
          Authorization: "Bearer " + env.GH_TOKEN,
          Accept: "application/vnd.github+json",
          "X-GitHub-Api-Version": "2022-11-28",
          "User-Agent": "tennis-dashboard",
          "Content-Type": "application/json",
        },
        // dry_run: nur abfragen und ans Dashboard schicken, keine Mail
        body: JSON.stringify({ ref: "main", inputs: { dry_run: "true" } }),
      });
      if (r.status !== 204) return json({ ok: false, error: `GitHub ${r.status}: ${(await r.text()).slice(0, 200)}` }, 502);
      await env.TENNIS.put("refresh_at", String(Date.now()));
      return json({ ok: true, running: true, since: Date.now() });
    }

    if (url.pathname === "/data.json") {
      const d = await env.TENNIS.get("data");
      if (!d) return new Response("noch keine Daten", { status: 404, headers: { "Cache-Control": "no-store" } });
      return new Response(d, { headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
    }

    if (url.pathname === "/" || url.pathname === "/index.html") return html(PAGE);
    return new Response("nicht gefunden", { status: 404 });
  },
};
