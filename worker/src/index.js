/**
 * Agencia de marketing IA · servidor (Cloudflare Worker)
 *
 * - Guarda TUS claves (Groq, Pollinations) como secretos: nunca llegan al navegador.
 * - Cuentas por invitación: cada persona entra con un código y recibe una clave de acceso.
 * - Guarda la configuración de marca de cada persona (KV).
 * - Conecta Instagram con OAuth ("Instagram API con inicio de sesión de Instagram").
 *   Los tokens de Instagram se quedan aquí; GitHub Actions publica pidiéndoselo al servidor.
 * - Renueva los tokens de Instagram con un cron diario.
 */

const IG_GRAPH = "https://graph.instagram.com";
const FB_GRAPH = "https://graph.facebook.com";
const IG_VER = "v23.0";
// App de Meta (inicio de sesión unificado / Facebook Login para empresas). No son secretos.
const DEFAULT_META_APP_ID = "1803279604212539";
const DEFAULT_META_CONFIG_ID = "1282938940682283";
const appId = env => String(env.IG_APP_ID || DEFAULT_META_APP_ID).trim();
const configId = env => String(env.META_CONFIG_ID || DEFAULT_META_CONFIG_ID).trim();
const FALLBACK_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.6-27b"];

// ---------- utilidades ----------
function corsHeaders(req, env) {
  const origin = req.headers.get("Origin") || "";
  const allowed = String(env.APP_ORIGINS || "").split(",").map(s => s.trim()).filter(Boolean);
  const ticketRoute = /^\/clip-ticket\//.test(new URL(req.url).pathname);  // subida con vale: desde Google Flow
  const ok = !allowed.length || allowed.includes(origin) || origin === "null" || (ticketRoute && origin === "https://labs.google") || (ticketRoute && origin === "https://flow.google.com");
  return {
    "access-control-allow-origin": ok ? (origin || "*") : allowed[0],
    "access-control-allow-headers": "authorization,content-type",
    "access-control-allow-methods": "GET,POST,PUT,DELETE,OPTIONS",
    "access-control-max-age": "86400",
    "vary": "Origin",
  };
}
const json = (data, status = 200, extra = {}) =>
  new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json; charset=utf-8", ...extra } });
const err = (status, code, message) => json({ error: { code, message } }, status);

function randomId(bytes = 24) {
  const a = new Uint8Array(bytes);
  crypto.getRandomValues(a);
  return Array.from(a, b => b.toString(16).padStart(2, "0")).join("");
}
function bearer(req) {
  const h = req.headers.get("authorization") || "";
  return h.startsWith("Bearer ") ? h.slice(7).trim() : "";
}
function today() { return new Date().toISOString().slice(0, 10); }
function timingSafeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

async function getUser(env, id) { return id ? await env.KV.get("user:" + id, "json") : null; }
async function putUser(env, u) { await env.KV.put("user:" + u.id, JSON.stringify(u)); }
async function listUserIds(env) {
  const ids = [];
  let cursor;
  do {
    const r = await env.KV.list({ prefix: "user:", cursor });
    r.keys.forEach(k => ids.push(k.name.slice(5)));
    cursor = r.list_complete ? undefined : r.cursor;
  } while (cursor);
  return ids;
}
async function sessionUser(req, env) {
  const tok = bearer(req);
  if (!tok || !tok.startsWith("ak_")) return null;
  const id = await env.KV.get("session:" + tok);
  return id ? await getUser(env, id) : null;
}
function publicUser(u) {
  return {
    id: u.id, name: u.name, created: u.created, config: u.config || null,
    ig: u.ig ? { connected: true, username: u.ig.username, expires: u.ig.expires } : { connected: false },
    status: u.status || null,
    requests: u.requests || null,
    photos: u.photos || [],
    veo: u.veo || {},
    resetAt: u.config ? null : (u.resetAt || null),
    usage: u.usage && u.usage.day === today() ? u.usage : { day: today(), llm: 0, img: 0 },
  };
}
async function spend(env, u, kind) {
  const limit = Number(kind === "llm" ? env.LLM_PER_DAY || 60 : env.IMG_PER_DAY || 300);
  if (!u.usage || u.usage.day !== today()) u.usage = { day: today(), llm: 0, img: 0 };
  if ((u.usage[kind] || 0) >= limit) return false;
  u.usage[kind] = (u.usage[kind] || 0) + 1;
  await putUser(env, u);
  return true;
}

// ---------- Groq ----------
async function groq(env, prompt, model, jsonMode = true) {
  const r = await fetch("https://api.groq.com/openai/v1/chat/completions", {
    method: "POST",
    headers: { "content-type": "application/json", authorization: "Bearer " + env.GROQ_API_KEY },
    body: JSON.stringify({
      model, temperature: 0.9, max_completion_tokens: 8192,
      ...(jsonMode ? { response_format: { type: "json_object" } } : {}),
      messages: [
        { role: "system", content: "Eres un experto en marketing de Instagram en español. Respondes siempre SOLO con JSON válido." },
        { role: "user", content: prompt },
      ],
    }),
  });
  const j = await r.json().catch(() => ({}));
  return { ok: r.ok, status: r.status, j };
}
async function askLLM(env, prompt) {
  const models = [env.GROQ_MODEL, ...FALLBACK_MODELS].filter((m, i, a) => m && a.indexOf(m) === i);
  let last = "sin respuesta";
  for (const m of models) {
    let res = await groq(env, prompt, m, true);
    const msg = (res.j.error && res.j.error.message) || "";
    if (!res.ok && res.status === 400 && /json|response_format/i.test(msg)) res = await groq(env, prompt, m, false);
    if (res.ok) return { text: res.j.choices?.[0]?.message?.content || "", model: m };
    if (res.status === 429) return { rate_limited: true, message: msg };
    last = msg || "HTTP " + res.status;
    if (!(res.status === 404 || /model/i.test(msg))) break; // solo probamos otro modelo si el problema es el modelo
  }
  throw new Error(last);
}

// ---------- Instagram ----------
async function igCall(method, path, token, params = {}, host = IG_GRAPH) {
  const url = new URL(`${host}/${IG_VER}/${path}`);
  let init = { method };
  if (method === "GET") {
    Object.entries({ ...params, access_token: token }).forEach(([k, v]) => url.searchParams.set(k, v));
  } else {
    init.body = new URLSearchParams({ ...params, access_token: token });
    init.headers = { "content-type": "application/x-www-form-urlencoded" };
  }
  const r = await fetch(url, init);
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.error) throw new Error((j.error && j.error.message) || "Instagram HTTP " + r.status);
  return j;
}

// ---------- Zernio (conector de redes: Instagram, TikTok, YouTube…) ----------
const ZERNIO = "https://zernio.com/api/v1";
const SOCIAL_PLATFORMS = ["instagram", "tiktok", "youtube"];
async function zernio(env, method, path, body) {
  if (!env.ZERNIO_API_KEY) throw new Error("El conector de redes aún no está configurado (falta ZERNIO_API_KEY).");
  const r = await fetch(ZERNIO + path, {
    method, headers: { authorization: "Bearer " + String(env.ZERNIO_API_KEY).trim(), ...(body ? { "content-type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((j.error && (j.error.message || j.error)) || j.message || ("Zernio HTTP " + r.status));
  return j;
}
async function ensureProfile(env, u) {
  if (u.zernioProfileId) return u.zernioProfileId;
  let id = null;
  try {
    const found = await zernio(env, "GET", "/profiles?externalId=" + encodeURIComponent(u.id));
    const list = found.profiles || found.data || (Array.isArray(found) ? found : []);
    if (list[0]) id = list[0]._id || list[0].id;
  } catch (e) { }
  if (!id) {
    const c = await zernio(env, "POST", "/profiles", { name: (u.name || u.id).slice(0, 60), externalId: u.id });
    id = (c.profile && (c.profile._id || c.profile.id)) || c._id || c.id;
  }
  u.zernioProfileId = id;
  await putUser(env, u);
  return id;
}
async function socialAccounts(env, u) {
  if (!u.zernioProfileId || !env.ZERNIO_API_KEY) return [];
  const r = await zernio(env, "GET", "/accounts?profileId=" + encodeURIComponent(u.zernioProfileId));
  const list = r.accounts || r.data || (Array.isArray(r) ? r : []);
  return list.filter(a => a.isActive !== false).map(a => ({ id: a._id || a.id, platform: a.platform, username: a.username || a.displayName || "" }));
}

async function refreshIgTokens(env, force = false) {
  const out = [];
  for (const id of await listUserIds(env)) {
    const u = await getUser(env, id);
    if (!u || !u.ig || !u.ig.token || u.ig.host === FB_GRAPH || !u.ig.expires) continue; // los tokens de Facebook para empresas no caducan
    const left = (u.ig.expires || 0) - Date.now();
    if (!force && left > 20 * 86400e3) continue;
    try {
      const r = await fetch(`${IG_GRAPH}/refresh_access_token?grant_type=ig_refresh_token&access_token=${encodeURIComponent(u.ig.token)}`);
      const j = await r.json();
      if (!j.access_token) throw new Error((j.error && j.error.message) || "sin token");
      u.ig.token = j.access_token;
      u.ig.expires = Date.now() + (j.expires_in || 5184000) * 1000;
      u.ig.error = null;
      out.push({ id, ok: true });
    } catch (e) {
      u.ig.error = String(e.message || e);
      out.push({ id, ok: false, error: u.ig.error });
    }
    await putUser(env, u);
  }
  return out;
}

// ---------- rutas ----------
// Anula ya en las redes (Zernio) una pieza programada. Devuelve false solo si Zernio falla de verdad.
async function cancelPost(env, item) {
  if (!item || !item.zernioPostId || !env.ZERNIO_API_KEY) return true;
  try { await zernio(env, "DELETE", "/posts/" + encodeURIComponent(item.zernioPostId)); }
  catch (e) { if (!/404|not found/i.test(String(e.message))) return false; }
  item.status = "cancelled"; delete item.zernioPostId; return true;
}

// Pone a trabajar a la agencia en GitHub Actions al momento (si hay GITHUB_TOKEN); si no, lo hará la revisión periódica.
async function kickAgency(env) {
  if (!env.GITHUB_TOKEN) return false;
  if (await env.KV.get("kick:recent")) return true; // ya se lanzó hace nada: esa ejecución lo atenderá
  const repo = env.GITHUB_REPO || "jaimelpdev/marketing-agency";
  try {
    const r = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/planificar.yml/dispatches`, {
      method: "POST",
      headers: { authorization: "Bearer " + env.GITHUB_TOKEN, accept: "application/vnd.github+json", "user-agent": "agencia-marketing-ia", "content-type": "application/json" },
      body: JSON.stringify({ ref: env.GITHUB_BRANCH || "main" }),
    });
    if (r.status === 204) { await env.KV.put("kick:recent", "1", { expirationTtl: 90 }); return true; }
  } catch (e) { }
  return false;
}

async function handle(req, env) {
  const url = new URL(req.url);
  const p = url.pathname.replace(/\/+$/, "") || "/";
  const method = req.method;

  if (p === "/" || p === "/health") return json({ ok: true, service: "agencia-marketing-ia" });
  if (p === "/pending" && method === "GET") {
    // Solo dice si hay trabajo pendiente (lo consulta GitHub Actions cada 20 min). No expone datos.
    for (const id of await listUserIds(env)) {
      const u = await getUser(env, id);
      const r = u && u.requests;
      if (r && (r.reset || r.replan || (r.redo && r.redo.length) || (r.create && r.create.length) || (r.remove && r.remove.length) || (r.veo && r.veo.length))) return json({ pending: true });
    }
    return json({ pending: false });
  }

  // ===== cuentas =====
  if (p === "/api/join" && method === "POST") {
    const b = await req.json().catch(() => ({}));
    const code = String(b.code || "").trim();
    const name = String(b.name || "").trim().slice(0, 60) || "Sin nombre";
    if (!code) return err(400, "bad_request", "Falta el código de invitación.");
    const staticCodes = String(env.INVITE_CODES || "").split(",").map(s => s.trim()).filter(Boolean);
    const dyn = await env.KV.get("invite:" + code);
    const usedStatic = await env.KV.get("invite_used:" + code);
    const valid = dyn === "1" || (staticCodes.includes(code) && !usedStatic);
    if (!valid) return err(403, "bad_invite", "Código de invitación no válido o ya usado.");
    const id = "u_" + randomId(6);
    const key = "ak_" + randomId(24);
    const user = { id, name, created: new Date().toISOString(), config: null, ig: null, status: null };
    await putUser(env, user);
    await env.KV.put("session:" + key, id);
    if (dyn === "1") await env.KV.delete("invite:" + code); else await env.KV.put("invite_used:" + code, id);
    return json({ key, user: publicUser(user) });
  }

  if (p.startsWith("/api/")) {
    const u = await sessionUser(req, env);
    if (!u) return err(401, "unauthorized", "Sesión no válida. Vuelve a entrar con tu clave de acceso.");

    if (p === "/api/me" && method === "GET") return json(publicUser(u));

    if (p === "/api/config" && method === "PUT") {
      const raw = await req.text();
      if (raw.length > 60000) return err(413, "too_large", "Configuración demasiado grande.");
      let b; try { b = JSON.parse(raw); } catch { return err(400, "bad_request", "JSON no válido."); }
      if (!b || typeof b.config !== "object") return err(400, "bad_request", "Falta config.");
      u.config = b.config;
      u.updated = new Date().toISOString();
      await putUser(env, u);
      return json({ ok: true });
    }

    if (p === "/api/llm" && method === "POST") {
      const b = await req.json().catch(() => ({}));
      const prompt = String(b.prompt || "");
      if (!prompt || prompt.length > 30000) return err(400, "bad_request", "Petición vacía o demasiado larga.");
      if (!(await spend(env, u, "llm"))) return err(429, "rate_limited", "Has llegado al límite diario de la agencia. Vuelve mañana.");
      try {
        const r = await askLLM(env, prompt);
        if (r.rate_limited) return err(429, "rate_limited", "La IA está saturada. Prueba en un minuto.");
        return json({ text: r.text, model: r.model });
      } catch (e) { return err(502, "llm_error", String(e.message || e)); }
    }

    if (p === "/api/image" && method === "GET") {
      const q = String(url.searchParams.get("q") || "").slice(0, 600);
      const seed = String(url.searchParams.get("seed") || "1").replace(/\D/g, "").slice(0, 9) || "1";
      const w = Math.min(1920, Number(url.searchParams.get("w")) || 1080), h = Math.min(1920, Number(url.searchParams.get("h")) || 1920);
      if (!q) return err(400, "bad_request", "Falta la descripción.");
      if (!(await spend(env, u, "img"))) return err(429, "rate_limited", "Límite diario de imágenes alcanzado.");
      const src = `https://image.pollinations.ai/prompt/${encodeURIComponent(q)}?width=${w}&height=${h}&nologo=true&seed=${seed}` +
        (env.POLLINATIONS_TOKEN ? `&token=${encodeURIComponent(env.POLLINATIONS_TOKEN)}` : "");
      const r = await fetch(src, { headers: env.POLLINATIONS_TOKEN ? { authorization: "Bearer " + env.POLLINATIONS_TOKEN } : {} });
      if (!r.ok) return err(r.status === 429 ? 429 : 502, "image_error", "El generador de imágenes no respondió (" + r.status + ").");
      return new Response(r.body, { status: 200, headers: { "content-type": r.headers.get("content-type") || "image/jpeg", "cache-control": "private, max-age=86400" } });
    }

    // ===== peticiones que procesa GitHub Actions (rehacer, reiniciar) =====
    if (p === "/api/redo" && method === "POST") {
      const b = await req.json().catch(() => ({}));
      const id = String(b.id || "");
      const item = ((u.status && u.status.queue) || []).find(q => q.id === id);
      if (!item) return err(404, "not_found", "No encuentro esa pieza.");
      if (!["pending", "scheduled", "hueco", "esperando_veo", "sin_veo", "failed", "prueba"].includes(item.status) || new Date(item.publishAt) < new Date()) return err(400, "bad_request", "Solo se pueden rehacer piezas que aún no se han publicado.");
      u.requests = u.requests || {};
      const redo = (u.requests.redo || []).filter(x => x !== id);
      if (redo.length >= 10) return err(429, "rate_limited", "Ya hay muchas piezas rehaciéndose. Espera a que terminen.");
      if (!(await cancelPost(env, item))) return err(502, "upstream", "No se pudo anular la versión anterior en las redes. Prueba otra vez.");
      if (item.status === "cancelled") item.status = "pending";
      u.requests.redo = redo.concat(id);
      await putUser(env, u);
      return json({ ok: true, requests: u.requests, status: u.status, started: await kickAgency(env) });
    }
    if (p === "/api/create" && method === "POST") {
      // Pieza pedida desde el chat: la agencia la crea y la programa en cuanto pueda
      const b = await req.json().catch(() => ({}));
      const tipos = ["reel", "historia", "post", "carrusel", "auto"];
      const tipo = tipos.includes(b.tipo) ? b.tipo : "auto";
      const tema = String(b.tema || "").slice(0, 200), notas = String(b.notas || "").slice(0, 600);
      if (!tema && !notas) return err(400, "bad_request", "Dime de qué quieres la publicación.");
      let cuando = b.cuando ? new Date(b.cuando) : null;
      if (!cuando || isNaN(cuando) || cuando < new Date(Date.now() + 25 * 60e3)) cuando = null; // "ahora" = en cuanto esté lista
      if (cuando && cuando > new Date(Date.now() + 30 * 864e5)) return err(400, "bad_request", "Como mucho, con 30 días de antelación.");
      u.requests = u.requests || {};
      const list = (u.requests.create || []);
      if (list.length >= 5) return err(429, "rate_limited", "Ya hay 5 publicaciones en preparación. Espera a que terminen.");
      const item = { id: "c" + randomId(5), tipo, tema, notas, cuando: cuando ? cuando.toISOString() : null, pedido: new Date().toISOString() };
      u.requests.create = list.concat(item);
      await putUser(env, u);
      return json({ ok: true, item, requests: u.requests, started: await kickAgency(env) });
    }
    // ===== vale de subida (1 hora) para mandar clips directamente desde Google Flow sin la clave de la cuenta =====
    const tkm = p.match(/^\/api\/clips\/([\w-]+)\/ticket$/);
    if (tkm && method === "POST") {
      const item = veoItem(u, tkm[1]);
      if (!item || !item.veo) return err(404, "not_found", "Esa pieza no tiene clips de Veo.");
      const t = randomId(18);
      await env.KV.put(`ticket:${t}`, JSON.stringify({ uid: u.id, iid: tkm[1] }), { expirationTtl: 3600 });
      return json({ ticket: t, upload: `/clip-ticket/${t}/` });
    }
    // ===== clips de vídeo generados con Veo (Google Flow) para montar una pieza =====
    const clm = p.match(/^\/api\/clips\/([\w-]+)\/(\d)$/);
    if (clm) {
      const iid = clm[1], k = Number(clm[2]);
      const item = veoItem(u, iid);
      if (!item || !item.veo || !Array.isArray(item.veo.clips) || k >= item.veo.clips.length) return err(404, "not_found", "Esa pieza no tiene ese clip.");
      u.veo = u.veo || {};
      const have = new Set(u.veo[iid] || []);
      if (method === "POST") return storeClip(env, u, item, k, await req.arrayBuffer());
      if (method === "DELETE") {
        await env.KV.delete(`clip:${u.id}:${iid}:${k}`);
        have.delete(k);
        u.veo[iid] = [...have].sort();
        await putUser(env, u);
        return json({ ok: true, veo: u.veo });
      }
    }

    // ===== fotos propias de la marca (productos, equipo, local…) =====
    if (p === "/api/photos" && method === "POST") {
      const b = await req.json().catch(() => ({}));
      const m = /^data:image\/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)$/.exec(String(b.data || ""));
      if (!m) return err(400, "bad_request", "Imagen no válida.");
      if (m[2].length > 950000) return err(413, "too_large", "La foto pesa demasiado.");
      u.photos = u.photos || [];
      if (u.photos.length >= 24) return err(400, "bad_request", "Máximo 24 fotos. Borra alguna para subir más.");
      const ph = { id: "f" + randomId(4), desc: String(b.desc || "foto de la marca").slice(0, 120), type: "image/" + m[1] };
      await env.KV.put("photo:" + u.id + ":" + ph.id, m[2]);
      u.photos.push(ph);
      await putUser(env, u);
      return json({ ok: true, photos: u.photos });
    }
    const phm = p.match(/^\/api\/photos\/(f[\w]+)$/);
    if (phm && method === "DELETE") {
      u.photos = (u.photos || []).filter(x => x.id !== phm[1]);
      await env.KV.delete("photo:" + u.id + ":" + phm[1]);
      await putUser(env, u);
      return json({ ok: true, photos: u.photos });
    }
    if (phm && method === "PUT") {
      const b = await req.json().catch(() => ({}));
      const f = (u.photos || []).find(x => x.id === phm[1]);
      if (!f) return err(404, "not_found", "No encuentro esa foto.");
      f.desc = String(b.desc || f.desc).slice(0, 120);
      await putUser(env, u);
      return json({ ok: true, photos: u.photos });
    }
    if (phm && method === "GET") {
      const f = (u.photos || []).find(x => x.id === phm[1]);
      const d = f && await env.KV.get("photo:" + u.id + ":" + f.id);
      if (!d) return err(404, "not_found", "No encuentro esa foto.");
      return json({ id: f.id, desc: f.desc, src: "data:" + f.type + ";base64," + d });
    }
    if (p === "/api/delete" && method === "POST") {
      // Eliminar una pieza programada: se anula ya en las redes y la agencia borra sus archivos
      const b = await req.json().catch(() => ({}));
      const id = String(b.id || "");
      const q = (u.status && u.status.queue) || [];
      const item = q.find(x => x.id === id);
      if (!item) return err(404, "not_found", "No encuentro esa pieza.");
      if (!["pending", "scheduled", "failed", "prueba", "hueco", "esperando_veo", "sin_veo"].includes(item.status)) return err(400, "bad_request", "Esa pieza ya está publicada; bórrala desde la propia red social.");
      if (!(await cancelPost(env, item))) return err(502, "upstream", "Zernio no ha podido anular la publicación. Prueba otra vez.");
      u.status.queue = q.filter(x => x.id !== id);
      u.requests = u.requests || {};
      u.requests.remove = (u.requests.remove || []).filter(x => x !== id).concat(id).slice(-50);
      u.requests.redo = (u.requests.redo || []).filter(x => x !== id);
      await putUser(env, u);
      return json({ ok: true, requests: u.requests, status: u.status, started: await kickAgency(env) });
    }
    if (p === "/api/replan" && method === "POST") {
      // lo que estaba programado se anula YA en las redes: no se publica nada viejo mientras se rehace
      const now = Date.now(), up = ((u.status && u.status.queue) || []).filter(x => ["pending", "scheduled"].includes(x.status) && new Date(x.publishAt).getTime() > now);
      let fails = 0;
      for (const it of up) { if (!(await cancelPost(env, it))) fails++; else if (it.status === "cancelled") it.status = "pending"; }
      if (fails) return err(502, "upstream", "No se pudieron anular " + fails + " publicaciones en las redes. Prueba otra vez.");
      u.requests = { ...(u.requests || {}), replan: new Date().toISOString(), redo: [] };
      await putUser(env, u);
      return json({ ok: true, requests: u.requests, started: await kickAgency(env) });
    }
    if (p === "/api/cancel-request" && method === "POST") {
      const b = await req.json().catch(() => ({}));
      if (u.requests) {
        if (b.id) { u.requests.redo = (u.requests.redo || []).filter(x => x !== b.id); u.requests.create = (u.requests.create || []).filter(x => x.id !== b.id); }
        else { delete u.requests.replan; u.requests.redo = []; }
        await putUser(env, u);
      }
      return json({ ok: true, requests: u.requests || null });
    }
    if (p === "/api/reset" && method === "POST") {
      // Se borra la marca, el plan y el historial. Se conservan la clave de acceso y las redes conectadas.
      u.config = null;
      u.status = null;
      u.requests = { reset: new Date().toISOString() };
      u.resetAt = u.requests.reset;
      u.updated = new Date().toISOString();
      await putUser(env, u);
      return json({ ok: true, started: await kickAgency(env) });
    }

    if (p === "/api/social" && method === "GET") {
      try { return json({ enabled: !!env.ZERNIO_API_KEY, accounts: await socialAccounts(env, u) }); }
      catch (e) { return err(502, "social_error", String(e.message || e)); }
    }
    if (p === "/api/social/connect" && method === "POST") {
      const b = await req.json().catch(() => ({}));
      const platform = String(b.platform || "");
      if (!SOCIAL_PLATFORMS.includes(platform)) return err(400, "bad_request", "Red no soportada.");
      try {
        const profileId = await ensureProfile(env, u);
        const back = String(env.APP_URL || "").replace(/#.*$/, "") + "#social-ok";
        const r = await zernio(env, "GET", `/connect/${platform}?profileId=${encodeURIComponent(profileId)}&redirect_url=${encodeURIComponent(back)}`);
        const authUrl = r.authUrl || r.url || (r.data && r.data.authUrl);
        if (!authUrl) throw new Error("Zernio no devolvió el enlace de conexión.");
        return json({ url: authUrl });
      } catch (e) { return err(502, "social_error", String(e.message || e)); }
    }
    if (p === "/api/social/disconnect" && method === "POST") {
      const b = await req.json().catch(() => ({}));
      try {
        const mine = await socialAccounts(env, u);
        if (!mine.some(a => a.id === b.accountId)) return err(404, "not_found", "Cuenta no encontrada.");
        await zernio(env, "DELETE", "/accounts/" + encodeURIComponent(b.accountId));
        return json({ ok: true });
      } catch (e) { return err(502, "social_error", String(e.message || e)); }
    }

    if (p === "/api/ig/start" && method === "POST") {
      if (!env.IG_APP_SECRET) return err(501, "not_configured", "Instagram aún no está configurado en el servidor (falta IG_APP_SECRET).");
      const state = randomId(16);
      await env.KV.put("oauth:" + state, u.id, { expirationTtl: 900 });
      const auth = new URL(`https://www.facebook.com/${IG_VER}/dialog/oauth`);
      auth.searchParams.set("client_id", appId(env));
      auth.searchParams.set("config_id", configId(env));
      auth.searchParams.set("redirect_uri", `${url.origin}/auth/instagram/callback`);
      auth.searchParams.set("response_type", "code");
      auth.searchParams.set("override_default_response_type", "true");
      auth.searchParams.set("state", state);
      return json({ url: auth.toString() });
    }

    if (p === "/api/ig/disconnect" && method === "POST") {
      u.ig = null;
      await putUser(env, u);
      return json({ ok: true });
    }

    if (p === "/api/logout" && method === "POST") {
      await env.KV.delete("session:" + bearer(req));
      return json({ ok: true });
    }
    return err(404, "not_found", "Ruta no encontrada.");
  }

  // ===== vuelta de Instagram =====
  if (p === "/auth/instagram/callback" && method === "GET") {
    const back = (frag) => Response.redirect(`${env.APP_URL || "/"}#${frag}`, 302);
    const state = url.searchParams.get("state") || "";
    const code = url.searchParams.get("code");
    const uid = state ? await env.KV.get("oauth:" + state) : null;
    if (!uid || !code) return back("ig-error");
    await env.KV.delete("oauth:" + state);
    const u = await getUser(env, uid);
    if (!u) return back("ig-error");
    try {
      const secret = String(env.IG_APP_SECRET || "").trim();
      const tok = await fetch(`${FB_GRAPH}/${IG_VER}/oauth/access_token?` + new URLSearchParams({
        client_id: appId(env), client_secret: secret, redirect_uri: `${url.origin}/auth/instagram/callback`, code,
      }));
      const tj = await tok.json();
      if (!tj.access_token) throw new Error(tj.error?.message || "sin token");
      const token = tj.access_token;
      // Cuentas de Instagram que la persona ha concedido
      let igIds = [];
      try {
        const dbg = await fetch(`${FB_GRAPH}/${IG_VER}/debug_token?` + new URLSearchParams({ input_token: token, access_token: `${appId(env)}|${secret}` }));
        const dj = await dbg.json();
        const scopes = (dj.data && dj.data.granular_scopes) || [];
        const pick = s => (scopes.find(x => x.scope === s) || {}).target_ids || [];
        igIds = [...pick("instagram_content_publish"), ...pick("instagram_basic")];
      } catch (e) { }
      if (!igIds.length) {
        const pages = await igCall("GET", "me/accounts", token, { fields: "instagram_business_account" }, FB_GRAPH).catch(() => ({ data: [] }));
        igIds = (pages.data || []).map(p => p.instagram_business_account && p.instagram_business_account.id).filter(Boolean);
      }
      if (!igIds.length) throw new Error("No se concedió ninguna cuenta de Instagram");
      const igId = String(igIds[0]);
      const info = await igCall("GET", igId, token, { fields: "username" }, FB_GRAPH).catch(() => ({}));
      u.ig = { id: igId, username: info.username || igId, token, host: FB_GRAPH, expires: tj.expires_in ? Date.now() + tj.expires_in * 1000 : null, connected: new Date().toISOString() };
      await putUser(env, u);
      return back("ig-ok");
    } catch (e) {
      console.log("OAuth Instagram:", e.message);
      return back("ig-error");
    }
  }

  // ===== administración (GitHub Actions) =====
  if (p.startsWith("/admin/")) {
    if (!env.ADMIN_TOKEN || !timingSafeEqual(bearer(req), env.ADMIN_TOKEN)) return err(401, "unauthorized", "Admin no autorizado.");

    // Imagen de calidad con FLUX (Workers AI, gratis hasta el cupo diario). La usa la agencia al crear el contenido.
    if (p === "/admin/image" && method === "POST") {
      if (!env.AI) return err(501, "no_ai", "Falta el enlace [ai] en wrangler.toml.");
      const b = await req.json().catch(() => ({}));
      const prompt = String(b.prompt || "").slice(0, 2000);
      if (!prompt) return err(400, "bad_request", "Falta el prompt.");
      try {
        const out = await env.AI.run("@cf/black-forest-labs/flux-1-schnell", { prompt, steps: 8, seed: Number(b.seed) || 1 });
        const b64 = out && out.image;
        if (!b64) return err(502, "no_image", "El generador no devolvió imagen.");
        const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
        return new Response(bin, { headers: { "content-type": bin[0] === 0x89 ? "image/png" : "image/jpeg", "cache-control": "no-store" } });
      } catch (e) {
        const m = String(e && e.message || e);
        return err(/neuron|limit|quota|429|4006/i.test(m) ? 429 : 502, "ai_error", m.slice(0, 200));
      }
    }

    if (p === "/admin/users" && method === "GET") {
      const out = [];
      for (const id of await listUserIds(env)) {
        const u = await getUser(env, id);
        if (!u) continue;
        let social = [];
        try { social = await socialAccounts(env, u); } catch (e) { }
        out.push({ id: u.id, name: u.name, config: u.config, requests: u.requests || null, veo: u.veo || {}, ig: { connected: !!(u.ig && u.ig.token), username: u.ig && u.ig.username }, zernioProfileId: u.zernioProfileId || null, social });
      }
      return json({ users: out });
    }
    const rd = p.match(/^\/admin\/requests\/([\w-]+)\/done$/);
    if (rd && method === "POST") {
      const u = await getUser(env, rd[1]);
      if (!u) return err(404, "not_found", "Usuario no encontrado.");
      const b = await req.json().catch(() => ({}));
      const r = u.requests || {};
      if (b.reset && r.reset === b.reset) delete r.reset;
      if (b.replan && r.replan === b.replan) delete r.replan;
      if (Array.isArray(b.redo)) r.redo = (r.redo || []).filter(x => !b.redo.includes(x));
      if (Array.isArray(b.remove)) r.remove = (r.remove || []).filter(x => !b.remove.includes(x));
      if (Array.isArray(r.remove) && !r.remove.length) delete r.remove;
      if (Array.isArray(b.veo)) { r.veo = (r.veo || []).filter(x => !b.veo.includes(x)); if (!r.veo.length) delete r.veo; }
      if (Array.isArray(b.create)) r.create = (r.create || []).filter(x => !b.create.includes(x.id));
      if (Array.isArray(r.create) && !r.create.length) delete r.create;
      if (Array.isArray(r.redo) && !r.redo.length) delete r.redo;
      u.requests = Object.keys(r).length ? r : null;
      await putUser(env, u);
      return json({ ok: true, requests: u.requests });
    }
    const acl = p.match(/^\/admin\/clips\/([\w-]+)\/([\w-]+)\/(\d)$/);
    if (acl && method === "DELETE") {  // control de calidad: la agencia rechaza un clip y Flow lo vuelve a generar
      const u = await getUser(env, acl[1]);
      if (!u) return err(404, "not_found", "No existe ese usuario.");
      await env.KV.delete(`clip:${acl[1]}:${acl[2]}:${acl[3]}`);
      u.veo = u.veo || {};
      u.veo[acl[2]] = (u.veo[acl[2]] || []).filter(x => x !== Number(acl[3]));
      await putUser(env, u);
      return json({ ok: true, veo: u.veo[acl[2]] });
    }
    if (acl && method === "GET") {
      const buf = await env.KV.get(`clip:${acl[1]}:${acl[2]}:${acl[3]}`, "arrayBuffer");
      if (!buf) return err(404, "not_found", "No encuentro ese clip.");
      return new Response(buf, { headers: { "content-type": "video/mp4", "cache-control": "no-store" } });
    }
    const aph = p.match(/^\/admin\/photos\/([\w-]+)$/);
    if (aph && method === "GET") {
      const u = await getUser(env, aph[1]);
      if (!u) return err(404, "not_found", "Usuario no encontrado.");
      const out = [];
      for (const f of u.photos || []) { const d = await env.KV.get("photo:" + u.id + ":" + f.id); if (d) out.push({ id: f.id, desc: f.desc, src: "data:" + f.type + ";base64," + d }); }
      return json({ photos: out });
    }
    if (p === "/admin/invite" && method === "POST") {
      const code = "inv-" + randomId(4);
      await env.KV.put("invite:" + code, "1");
      return json({ code });
    }
    if (p === "/admin/ig" && method === "POST") {
      const b = await req.json().catch(() => ({}));
      const u = await getUser(env, b.userId);
      if (!u || !u.ig || !u.ig.token) return err(400, "no_instagram", "Este usuario no tiene Instagram conectado.");
      try {
        let r;
        const host = u.ig.host || IG_GRAPH;
        if (b.action === "container") r = await igCall("POST", `${u.ig.id}/media`, u.ig.token, b.params || {}, host);
        else if (b.action === "status") r = await igCall("GET", String(b.id), u.ig.token, { fields: "status_code,status" }, host);
        else if (b.action === "publish") r = await igCall("POST", `${u.ig.id}/media_publish`, u.ig.token, { creation_id: String(b.id) }, host);
        else return err(400, "bad_request", "Acción desconocida.");
        return json(r);
      } catch (e) { return err(502, "instagram_error", String(e.message || e)); }
    }
    const m = p.match(/^\/admin\/status\/([\w-]+)$/);
    if (m && method === "PUT") {
      const u = await getUser(env, m[1]);
      if (!u) return err(404, "not_found", "Usuario no encontrado.");
      const b = await req.json().catch(() => ({}));
      const memoria = b.memoria && typeof b.memoria === "object" ? JSON.parse(JSON.stringify(b.memoria).slice(0, 20000) || "null") : (u.status && u.status.memoria) || null;
      u.status = { updated: new Date().toISOString(), memoria, estrategia: String(b.estrategia || (u.status && u.status.estrategia) || ""), queue: (Array.isArray(b.queue) ? b.queue.slice(0, 60) : []).filter(x => !new Set((u.requests && u.requests.remove) || []).has(x && x.id)), // las eliminadas no vuelven
        bolsa: Array.isArray(b.bolsa) ? b.bolsa.slice(0, 40) : ((u.status && u.status.bolsa) || []) };  // guiones de vídeo esperando sus clips de Veo
      await putUser(env, u);
      return json({ ok: true });
    }
    if (p === "/admin/zernio" && method === "POST") {
      const b = await req.json().catch(() => ({}));
      const m = String(b.method || "GET").toUpperCase(), path = String(b.path || "");
      const okPath = (/^\/(posts(\/[\w-]+)?|media\/presign|accounts(\/[\w-]+(\/posts)?)?|comment-automations(\/[\w-]+)?|workflows(\/[\w-]+(\/(activate|pause))?)?)(\?[\w=&%.-]*)?$/.test(path)
        || (m === "GET" && /^\/analytics(\?[\w=&%.-]*)?$/.test(path))) && !path.includes("..");
      if (!okPath || !["GET", "POST", "PUT", "DELETE"].includes(m)) return err(400, "bad_request", "Ruta de Zernio no permitida.");
      try { return json(await zernio(env, m, path, b.body)); }
      catch (e) { return err(502, "social_error", String(e.message || e)); }
    }
    if (p === "/admin/refresh-tokens" && method === "POST") return json({ results: await refreshIgTokens(env, true) });
    return err(404, "not_found", "Ruta no encontrada.");
  }
  return err(404, "not_found", "Ruta no encontrada.");
}

// Pieza con clips de Veo: de lo programado o de la bolsa de guiones de vídeo
function veoItem(u, id) {
  const st = u.status || {};
  return (st.queue || []).find(q => q.id === id) || (st.bolsa || []).find(q => q.id === id) || null;
}

// Guarda un clip de Veo y, cuando están todos los de la pieza, pide a la agencia que la monte.
async function storeClip(env, u, item, k, buf) {
  const iid = item.id;
  if (item.publishAt && new Date(item.publishAt) < new Date(Date.now() + 15 * 60e3)) return err(400, "bad_request", "Esta pieza ya se publica en nada; no da tiempo a montarla.");
  if (buf.byteLength < 10000) return err(400, "bad_request", "El vídeo está vacío o no es válido.");
  if (buf.byteLength > 24 * 1024 * 1024) return err(413, "too_large", "El clip pesa más de 24 MB. Descárgalo en 720p.");
  await env.KV.put(`clip:${u.id}:${iid}:${k}`, buf, { expirationTtl: 30 * 86400 });
  u.veo = u.veo || {};
  const have = new Set(u.veo[iid] || []);
  have.add(k);
  u.veo[iid] = [...have].sort();
  let started = false;
  if (u.veo[iid].length >= item.veo.clips.length) {  // ya están todos: a montar
    u.requests = u.requests || {};
    u.requests.veo = (u.requests.veo || []).filter(x => x !== iid).concat(iid);
    started = true;
  }
  await putUser(env, u);
  if (started) started = await kickAgency(env);
  return json({ ok: true, veo: u.veo, requests: u.requests || null, started });
}

async function handleTicket(req, env, t, k) {
  if (req.method !== "POST") return err(405, "method", "Usa POST.");
  const tk = await env.KV.get(`ticket:${t}`, "json");
  if (!tk) return err(401, "unauthorized", "El vale de subida no existe o ha caducado.");
  const u = await getUser(env, tk.uid);
  if (!u) return err(404, "not_found", "Cuenta no encontrada.");
  const item = veoItem(u, tk.iid);
  if (!item || !item.veo || !Array.isArray(item.veo.clips) || k >= item.veo.clips.length) return err(404, "not_found", "Esa pieza no tiene ese clip.");
  return storeClip(env, u, item, k, await req.arrayBuffer());
}

export default {
  async fetch(req, env) {
    const cors = corsHeaders(req, env);
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
    let res;
    const tm = new URL(req.url).pathname.match(/^\/clip-ticket\/([\w-]+)\/(\d)$/);
    try { res = tm ? await handleTicket(req, env, tm[1], Number(tm[2])) : await handle(req, env); }
    catch (e) { res = err(500, "server_error", String(e.message || e)); }
    if (res.status >= 300 && res.status < 400) return res; // redirecciones
    const h = new Headers(res.headers);
    Object.entries(cors).forEach(([k, v]) => h.set(k, v));
    return new Response(res.body, { status: res.status, headers: h });
  },
  async scheduled(event, env, ctx) {
    // Una vez al día (wrangler.toml): renueva tokens y pone en marcha la planificación diaria,
    // aunque GitHub retrase o no lance sus tareas programadas. Si ya hay plan, la agencia no hace nada.
    ctx.waitUntil(Promise.all([refreshIgTokens(env), env.KV.delete("kick:recent").then(() => kickAgency(env))]));
  },
};
