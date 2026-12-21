// Tennis-Dashboard als Cloudflare Worker (kostenloser Plan).
//
// Erzeugt von cloudflare/build.py. Änderungen in worker.src.js oder dashboard/index.html machen.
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

const PAGE = "<!DOCTYPE html>\n<html lang=\"de\">\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n<title>Freie Tennisplätze</title>\n<meta name=\"theme-color\" content=\"#16457a\">\n<meta name=\"apple-mobile-web-app-capable\" content=\"yes\">\n<meta name=\"apple-mobile-web-app-title\" content=\"Tennis\">\n<link rel=\"preconnect\" href=\"https://fonts.googleapis.com\">\n<link rel=\"stylesheet\" href=\"https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700&family=Inter:wght@400;600&display=swap\">\n<style>\n:root{color-scheme:light dark;--court:#16457a;--line:#fff;--ball:#dff23a;--bg:light-dark(#f4f6f9,#0d1624);--card:light-dark(#fff,#15233a);--ink:light-dark(#121a26,#e9eef6);--mute:light-dark(#5b6676,#9aa7ba);--rule:light-dark(#e3e7ee,#24344f);--red:light-dark(#fde2e1,#4a1f24);--redink:light-dark(#b42318,#ff9b92)}\n*{box-sizing:border-box;min-width:0}\nbody{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 Inter,system-ui,-apple-system,sans-serif;overflow-x:clip}\nheader{background:var(--court);color:#fff;padding:18px 16px 14px;padding-top:max(18px,env(safe-area-inset-top));position:relative;overflow:hidden}\nheader::after{content:\"\";position:absolute;inset:auto -10% 0 -10%;height:3px;background:var(--line);opacity:.85}\n.wrap{max-width:760px;margin:0 auto}\nh1{font:700 40px/1.05 \"Barlow Condensed\",sans-serif;margin:0}\n.meta{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;margin-top:8px;font-size:14px;opacity:.95}\n.meta b{color:var(--ball)}\nbutton{font:600 14px Inter,sans-serif;border-radius:999px;min-height:40px;padding:0 14px;cursor:pointer}\n#reload{background:var(--ball);color:#16211a;border:0}\n#reload:disabled{cursor:default}\n.chips{display:flex;gap:8px;overflow-x:auto;padding:12px 16px;max-width:760px;margin:0 auto;scrollbar-width:none}\n.chips button{flex:none;background:var(--card);color:var(--ink);border:1px solid var(--rule)}\n.chips button[aria-pressed=true]{background:var(--court);color:#fff;border-color:var(--court)}\nbutton:focus-visible,a:focus-visible{outline:3px solid var(--ball);outline-offset:2px}\nmain{padding:0 16px 40px}\n.day{margin-top:18px}\n.day h2{font:700 24px/1.1 \"Barlow Condensed\",sans-serif;margin:0 0 8px;display:flex;justify-content:space-between;gap:10px;align-items:baseline}\n.day h2 small{font:600 13px Inter,sans-serif;color:var(--mute)}\n.win{background:var(--card);border:1px solid var(--rule);border-radius:12px;margin-bottom:8px;overflow:hidden}\n.win>.hd{display:flex;justify-content:space-between;gap:8px;padding:10px 12px;font-size:14px;color:var(--mute);border-bottom:1px solid var(--rule)}\n.win>.hd strong{color:var(--ink)}\n.win>.hd span{flex:1}\n.win>.hd a{flex:none;color:var(--court);font-weight:600;white-space:nowrap}\n:root[data-theme=dark] .win>.hd a{color:var(--ball)}\n@media(prefers-color-scheme:dark){:root:not([data-theme=light]) .win>.hd a{color:var(--ball)}}\n.slot{display:grid;grid-template-columns:7.2em minmax(0,1fr);gap:4px 10px;padding:10px 12px;border-top:1px solid var(--rule)}\n.slot:first-of-type{border-top:0}\n.slot.red{background:var(--red)}\n.t{font-weight:600;font-variant-numeric:tabular-nums}\n.d{font-size:14px}\n.d div+div{margin-top:2px}\n.tag{display:inline-block;font-size:12px;font-weight:600;color:var(--redink);margin-top:3px}\n.none{padding:10px 12px;font-size:14px;color:var(--mute)}\n.note{margin:14px 0 0;font-size:14px;color:var(--mute)}\n.err{background:var(--red);color:var(--redink);border-radius:12px;padding:10px 12px;margin-top:14px;font-size:14px}\n.empty{margin-top:30px;text-align:center;color:var(--mute)}\n@media(prefers-reduced-motion:no-preference){#reload.busy{animation:p 1s infinite alternate}@keyframes p{to{opacity:.5}}}\n</style>\n</head>\n<body>\n<header><div class=\"wrap\">\n<h1>Freie Tennisplätze</h1>\n<div class=\"meta\"><span id=\"stand\">Lade aktuellen Stand …</span><button id=\"reload\" type=\"button\">Jetzt abfragen</button></div>\n</div></header>\n<nav class=\"chips\" id=\"chips\" aria-label=\"Anlagen filtern\"></nav>\n<main class=\"wrap\">\n<div id=\"list\"></div>\n<p class=\"note\">Nur deine Zeitfenster und Filter, wie in der Mail. <span style=\"background:var(--red);padding:0 5px;border-radius:4px\">Rot</span> = 2 Stunden am Stück. Der Stand kommt vom Mail-Wächter und wird bei jedem seiner Läufe erneuert. Bereits gebuchte Plätze verschwinden beim nächsten Lauf. <a href=\"/logout\" style=\"color:inherit\">Abmelden</a></p>\n</main>\n<script>\n{\nconst $ = id => document.getElementById(id);\nconst esc = s => String(s ?? \"\").replace(/[&<>\"']/g, c => ({\"&\":\"&amp;\",\"<\":\"&lt;\",\">\":\"&gt;\",'\"':\"&quot;\",\"'\":\"&#39;\"}[c]));\nconst DAYS = [\"Sonntag\",\"Montag\",\"Dienstag\",\"Mittwoch\",\"Donnerstag\",\"Freitag\",\"Samstag\"];\nconst MODE = {show:\"jede freie Stunde\", two_hours:\"nur 2 Std. am Stück\", two_courts:\"nur wenn 2 Plätze frei\"};\nlet data = null, off = new Set();\ntry { off = new Set(JSON.parse(localStorage.getItem(\"tennis-off\") || \"[]\")); } catch {}\n\nconst short = n => n.replace(/\\s*\\(.*\\)$/, \"\");\nconst pday = iso => { const [y,m,d] = iso.split(\"-\").map(Number); return new Date(y, m-1, d); };\nconst todayIso = () => { const n = new Date(); return `${n.getFullYear()}-${String(n.getMonth()+1).padStart(2,\"0\")}-${String(n.getDate()).padStart(2,\"0\")}`; };\n\nfunction ago(iso) {\n  const min = Math.round((Date.now() - new Date(iso)) / 60000);\n  const t = new Date(iso).toLocaleTimeString(\"de-DE\", {hour:\"2-digit\", minute:\"2-digit\"});\n  if (min < 1) return `Stand ${t} Uhr, gerade eben`;\n  if (min < 90) return `Stand ${t} Uhr, vor <b>${min} Min.</b>`;\n  return `Stand ${new Date(iso).toLocaleString(\"de-DE\",{weekday:\"short\",day:\"2-digit\",month:\"2-digit\",hour:\"2-digit\",minute:\"2-digit\"})} Uhr, vor <b>${Math.round(min/60)} Std.</b>`;\n}\n\nfunction chips() {\n  $(\"chips\").innerHTML = data.venues.map(v =>\n    `<button type=\"button\" data-v=\"${esc(v.name)}\" aria-pressed=\"${!off.has(v.name)}\">${esc(short(v.name))}</button>`).join(\"\");\n}\n\nfunction render() {\n  if (!data) return;\n  $(\"stand\").innerHTML = ago(data.generated);\n  const today = todayIso();\n  const show = v => !off.has(v);\n  const wins = data.windows.filter(w => w.date >= today && show(w.venue));\n  const days = [...new Set(wins.map(w => w.date))].sort();\n  const html = days.map(day => {\n    const dw = wins.filter(w => w.date === day).sort((a,b) => a.from.localeCompare(b.from) || a.venue.localeCompare(b.venue));\n    const slotsOfDay = data.slots.filter(s => s.date === day && show(s.venue));\n    const d = pday(day);\n    const label = day === today ? \"Heute\" : DAYS[d.getDay()];\n    const cards = dw.map(w => {\n      const ss = slotsOfDay.filter(s => s.venue === w.venue && s.from < w.to && s.to > w.from);\n      const link = ss[0]?.link;\n      const price = ss.find(s => s.price)?.price;\n      const body = ss.length ? ss.map(s => `<div class=\"slot${s.red ? \" red\" : \"\"}\">\n          <div class=\"t\">${esc(s.from)}–${esc(s.to)}</div>\n          <div class=\"d\">${s.detail.split(\" · \").map(x => `<div>${esc(x)}</div>`).join(\"\")}${s.tag ? `<span class=\"tag\">${esc(s.tag)}</span>` : \"\"}</div>\n        </div>`).join(\"\") : `<div class=\"none\">Nichts frei</div>`;\n      return `<section class=\"win\"><div class=\"hd\"><span><strong>${esc(short(w.venue))}</strong> · ${esc(w.from)}–${esc(w.to)} · ${esc(MODE[w.mode] || w.mode)}${price ? ` · ${esc(price)} €` : \"\"}</span>${link ? `<a href=\"${esc(link)}\" target=\"_blank\" rel=\"noopener\">Buchen</a>` : \"\"}</div>${body}</section>`;\n    }).join(\"\");\n    const n = slotsOfDay.length;\n    return `<div class=\"day\"><h2>${esc(label)}, ${d.toLocaleDateString(\"de-DE\",{day:\"2-digit\",month:\"2-digit\"})}<small>${n ? `${n} ${n === 1 ? \"Treffer\" : \"Treffer\"}` : \"nichts frei\"}</small></h2>${cards}</div>`;\n  }).join(\"\");\n  const errs = data.errors?.length ? `<div class=\"err\">Beim letzten Lauf nicht erreichbar: ${data.errors.map(e => esc(e.split(\":\")[0])).join(\", \")}. Dort fehlen Treffer.</div>` : \"\";\n  $(\"list\").innerHTML = errs + (html || `<p class=\"empty\">Keine Zeitfenster für die gewählten Anlagen.</p>`);\n}\n\nasync function load() {\n  $(\"reload\").classList.add(\"busy\");\n  try {\n    const r = await fetch(`data.json?t=${Date.now()}`, {cache: \"no-store\"});\n    if (r.status === 401) { location.reload(); return; }\n    if (r.status === 404) { $(\"stand\").textContent = \"Noch keine Daten. Der nächste Wächter-Lauf liefert sie.\"; return; }\n    if (!r.ok) throw new Error(r.status);\n    data = await r.json();\n    chips(); render();\n  } catch (e) {\n    $(\"stand\").textContent = \"Daten konnten nicht geladen werden. Bitte gleich nochmal versuchen.\";\n  } finally { $(\"reload\").classList.remove(\"busy\"); }\n}\n\n// „Jetzt abfragen“: startet einen Sofort-Lauf und wartet, bis neue Daten ankommen (ca. 1–2 Minuten)\nlet waiting = null;\nasync function refresh() {\n  if (waiting) return;\n  const before = data?.generated;\n  $(\"reload\").classList.add(\"busy\");\n  try {\n    const r = await fetch(\"refresh\", { method: \"POST\" });\n    if (r.status === 401) { location.reload(); return; }\n    if (r.status === 501) { await load(); return; }   // Sofort-Lauf nicht eingerichtet: nur neu laden\n    const j = await r.json().catch(() => ({}));\n    if (!j.ok) throw new Error(j.error || r.status);\n  } catch (e) {\n    $(\"reload\").classList.remove(\"busy\");\n    $(\"stand\").textContent = \"Abfrage konnte nicht gestartet werden. Bitte später nochmal.\";\n    return;\n  }\n  $(\"reload\").disabled = true;\n  const t0 = Date.now();\n  const tick = async () => {\n    const s = Math.round((Date.now() - t0) / 1000);\n    $(\"stand\").textContent = `Frage die Anlagen ab … ${s} s (dauert 1–2 Min.)`;\n    if (s % 15 === 0 && s > 0) {\n      try {\n        const r = await fetch(`data.json?t=${Date.now()}`, {cache: \"no-store\"});\n        if (r.ok) { const d = await r.json(); if (d.generated !== before) { data = d; chips(); render(); return stop(); } }\n      } catch {}\n    }\n    if (s > 300) { stop(); $(\"stand\").textContent = \"Noch keine neuen Daten. Bitte in ein paar Minuten neu öffnen.\"; }\n  };\n  const stop = () => { clearInterval(waiting); waiting = null; $(\"reload\").disabled = false; $(\"reload\").classList.remove(\"busy\"); };\n  waiting = setInterval(tick, 1000);\n}\n$(\"reload\").addEventListener(\"click\", refresh);\n$(\"chips\").addEventListener(\"click\", e => {\n  const b = e.target.closest(\"button\"); if (!b) return;\n  const v = b.dataset.v;\n  off.has(v) ? off.delete(v) : off.add(v);\n  try { localStorage.setItem(\"tennis-off\", JSON.stringify([...off])); } catch {}\n  b.setAttribute(\"aria-pressed\", !off.has(v));\n  render();\n});\n// beim Öffnen und beim Zurückkehren in den Tab/die App frisch laden\ndocument.addEventListener(\"visibilitychange\", () => { if (!document.hidden && !waiting) load(); });\nsetInterval(() => data && ($(\"stand\").innerHTML = ago(data.generated)), 60000);\nload();\n}\n</script>\n</body>\n</html>\n";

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
