"""Cerebro de la agencia: memoria a largo plazo y estratega semanal.

- La memoria vive en content/users/<id>/memoria.json (y se copia a la app para verla y usarla en el chat).
- Una vez por semana (o cuando se rehace todo) un "director de estrategia" revisa los resultados reales
  de las redes, la memoria anterior y las notas del dueño, y decide la fase de la marca, el arco de la
  semana, las series, la mezcla de objetivos y lo aprendido.
- El planificador recibe todo eso como contexto (memory_text) y además las piezas dejan huella
  (series, episodios, promesas) para la siguiente vez.
"""
import json
from pathlib import Path
import os
import re
import time
from datetime import datetime, timedelta

import limpieza
import reglas
import requests

GROQ = os.environ.get("GROQ_API_BASE", "https://api.groq.com/openai/v1").rstrip("/")
MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
FASES = ["descubrimiento", "confianza", "comunidad", "conversion"]

DEFAULT = {
    "version": 1, "creada": None, "actualizada": None, "semana": 0,
    "fase": "descubrimiento", "objetivo_mes": "", "arco_semana": {"tema": "", "porque": ""},
    "mezcla": {"alcance": 50, "confianza": 30, "comunidad": 15, "conversion": 5},
    "series": [], "aprendizajes": [], "que_evitar": [], "promesas_pendientes": [], "ideas": [],
    "tono_comunidad": "", "hitos": [], "metricas": {},
}


def load(path):
    try:
        m = json.loads(path.read_text(encoding="utf-8"))
        return limpiar({**DEFAULT, **m})
    except Exception:
        return dict(DEFAULT)


def limpiar(mem):
    """Fuera de la memoria lo que la agencia no puede cumplir sola: premios, regalos y encuestas con resultados."""
    mal = lambda t: reglas.PROMESA.search(str(t)) or re.search(r"encuesta", str(t), re.I)  # noqa: E731
    for s in mem.get("series") or []:
        partes = re.split(r"(?<=[.;])\s+", str(s.get("descripcion", "")))
        s["descripcion"] = " ".join(x for x in partes if not mal(x)).strip().rstrip(";") or "Pregunta a la comunidad cómo lo hace, sin premios ni promesas."
    for k in ("promesas_pendientes", "ideas", "hitos"):
        mem[k] = [x for x in mem.get(k) or [] if not mal(x)]
    return mem


def save(path, mem):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mem, ensure_ascii=False, indent=1), encoding="utf-8")


def metrics(published):
    """Resumen de resultados reales por formato y las mejores/peores publicaciones."""
    rows = []
    for p in published:
        m = re.search(r"❤️(\d+)", p.get("tema", ""))
        c = re.search(r"💬(\d+)", p.get("tema", ""))
        likes, com = int(m.group(1)) if m else None, int(c.group(1)) if c else 0
        if likes is None:
            continue
        rows.append({"tipo": p.get("tipo"), "date": p.get("date"), "eng": likes + 3 * com, "likes": likes, "com": com,
                     "tema": p["tema"].split("] ", 1)[-1][:110]})
    if not rows:
        return {}
    by = {}
    for r in rows:
        by.setdefault(r["tipo"], []).append(r["eng"])
    rows.sort(key=lambda r: -r["eng"])
    return {
        "publicaciones_medidas": len(rows),
        "media_por_formato": {k: round(sum(v) / len(v), 1) for k, v in by.items()},
        "mejores": rows[:5], "peores": rows[-3:] if len(rows) > 5 else [],
        "todas": sorted(rows, key=lambda r: r.get("date") or "", reverse=True)[:60],  # para el análisis semanal
    }


def needs_reflection(mem, force=False):
    if not mem.get("actualizada"):
        return True
    if force:  # rehacer la semana no es una semana nueva: como mucho una revisión al día
        try:
            return datetime.fromisoformat(mem["actualizada"]) < datetime.now() - timedelta(hours=20)
        except Exception:
            return True
    try:
        return datetime.fromisoformat(mem["actualizada"]) < datetime.now() - timedelta(days=6)
    except Exception:
        return True


def groq_json(prompt, key, log=print, tries=4):
    last = None
    for i in range(tries):
        model = MODELS[0] if i < 2 else MODELS[1]
        try:
            base = os.environ.get("GROQ_API_BASE", GROQ).rstrip("/")
            r = requests.post(base + "/chat/completions", timeout=120,
                              headers={"authorization": "Bearer " + key, "content-type": "application/json"},
                              json={"model": model, "temperature": 0.7, "response_format": {"type": "json_object"},
                                    "messages": [{"role": "user", "content": prompt}]})
            if r.status_code == 429:
                last = "límite de Groq"
                log(f"  ⏳ Estratega: Groq saturado, espero… ({model})")
                time.sleep(60)
                continue
            r.raise_for_status()
            txt = r.json()["choices"][0]["message"]["content"]
            a, b = txt.find("{"), txt.rfind("}")
            return json.loads(txt[a:b + 1])
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5)
    txt = gemini_text(prompt, log)
    if txt:
        a, b = txt.find("{"), txt.rfind("}")
        try:
            return json.loads(txt[a:b + 1])
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(f"El estratega no ha podido pensar ({last})")


GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_MODELS = ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
WRITER = {"gemini_ok": None}


def gemini_models(gk, log=print):
    """Los nombres de los modelos cambian con cada generación: se pregunta a Google cuáles hay y se elige el mejor «flash»."""
    try:
        r = requests.get(GEMINI + "/models", timeout=30, headers={"authorization": "Bearer " + gk})
        if r.status_code in (401, 403):
            log(f"    ⚠ Gemini rechaza la clave ({r.status_code}); uso Groq")
            return []
        r.raise_for_status()
        ids = [str(m.get("id", "")).replace("models/", "") for m in r.json().get("data", [])]
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ No pude listar los modelos de Gemini ({str(e)[:100]}); pruebo los conocidos")
        return GEMINI_MODELS
    bad = ("image", "tts", "audio", "live", "embedding", "aqa", "vision", "thinking-exp", "learnlm", "gemma", "robotics", "computer")
    cand = [m for m in ids if m.startswith("gemini-") and "flash" in m and not any(b in m for b in bad)]

    def rank(m):
        v = re.search(r"gemini-(\d+(?:\.\d+)?)", m)
        return (float(v.group(1)) if v else 0, "lite" not in m, "preview" not in m and "exp" not in m, -len(m))
    cand.sort(key=rank, reverse=True)
    lite = [m for m in cand if "lite" in m]
    # primero el «lite»: en el plan gratuito responde siempre y escribe bien; el grande se satura a menudo
    best = lite[:1] + [m for m in cand if "lite" not in m][:1]
    log(f"    🤖 Redacción con Gemini: {', '.join(best) or 'ninguno disponible'}")
    return best


def gemini_text(prompt, log=print, system=""):
    """Texto JSON de Gemini (gratis) o "" si no hay clave o no responde. Lo usa el plan cuando Groq se queda sin cupo."""
    gk = os.environ.get("GEMINI_API_KEY", "").strip()
    if not gk or WRITER["gemini_ok"] is False:
        return ""
    if not WRITER.get("models"):
        WRITER["models"] = gemini_models(gk, log)
    for i, model in enumerate((WRITER.get("models") or [])[:2] * 2):
        try:
            msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
            r = requests.post(GEMINI + "/chat/completions", timeout=150,
                              headers={"authorization": "Bearer " + gk, "content-type": "application/json"},
                              json={"model": model, "temperature": 0.8, "response_format": {"type": "json_object"},
                                    "reasoning_effort": "low", "messages": msgs})
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(15 + 10 * i)
                continue
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"] or ""
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Gemini ({model}): {str(e)[:100]}")
            time.sleep(5)
    return ""


VISION = {"n": 0, "rechazos": 0, "off": False}


def vision_check(images, pregunta, log=print, max_calls=60):
    """Control de calidad con visión (Gemini, gratis): enseña las imágenes (data URLs) y pregunta si hay un fallo
    grave. Devuelve (ok, [fallos]). Si no hay Gemini o falla, da por buena la imagen (nunca bloquea la agencia)."""
    gk = os.environ.get("GEMINI_API_KEY", "").strip()
    if not gk or VISION["off"] or VISION["n"] >= max_calls or not images:
        return True, []
    if not WRITER.get("models"):
        WRITER["models"] = gemini_models(gk, log)
    content = [{"type": "text", "text": pregunta + '\n\nResponde SOLO con JSON: {"ok": true|false, "fallos": ["…"]}'}]
    content += [{"type": "image_url", "image_url": {"url": im}} for im in images[:6]]
    for i, model in enumerate((WRITER.get("models") or [])[:2] * 2):
        try:
            VISION["n"] += 1
            r = requests.post(GEMINI + "/chat/completions", timeout=120,
                              headers={"authorization": "Bearer " + gk, "content-type": "application/json"},
                              json={"model": model, "temperature": 0.1, "response_format": {"type": "json_object"},
                                    "reasoning_effort": "low", "messages": [{"role": "user", "content": content}]})
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(10 + 10 * i)
                continue
            if r.status_code in (400, 404):
                continue
            r.raise_for_status()
            j = json.loads(re.search(r"\{.*\}", r.json()["choices"][0]["message"]["content"] or "{}", re.S).group(0))
            fallos = [str(f)[:160] for f in (j.get("fallos") or []) if str(f).strip()]
            ok = bool(j.get("ok", True)) or not fallos
            if not ok:
                VISION["rechazos"] += 1
            return ok, fallos
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Revisión visual ({model}): {str(e)[:100]}")
    return True, []


FALLOS_GRAVES = """Marca ok=false SOLO si hay algún fallo GRAVE de estos (lo demás, aunque no sea perfecto, es ok=true):
a) Lo que se ve no tiene nada que ver con lo que se pidió (por ejemplo, se pidió los pies en los pedales y salen las manos o una cara).
b) Un coche del juego en una posición imposible: girando sobre sí mismo, de lado o mirando hacia la cámara cuando debería alejarse.
c) Más de una pantalla, o la pantalla fuera de su sitio (no está delante del volante), flotando o deformada.
d) Manos, dedos, pies o caras deformes o con partes de más o de menos.
e) Texto legible inventado o logos de marcas reales grandes y visibles (Ferrari, Logitech…).
f) Una persona distinta de la descrita, si se describe una."""


def writer_json(prompt, key, log=print):
    """Redacción (guiones, revisión, diapositivas): Gemini gratis si hay GEMINI_API_KEY (escribe y sabe bastante
    más que los modelos de Groq); si no está o falla, Groq."""
    gk = os.environ.get("GEMINI_API_KEY", "").strip()
    if gk and WRITER["gemini_ok"] is not False and not WRITER.get("models"):
        WRITER["models"] = gemini_models(gk, log)
        if not WRITER["models"]:
            WRITER["gemini_ok"] = False
    if gk and WRITER["gemini_ok"] is not False:
        for i, model in enumerate(WRITER["models"][:2] * 2):
            try:
                r = requests.post(GEMINI + "/chat/completions", timeout=100,
                                  headers={"authorization": "Bearer " + gk, "content-type": "application/json"},
                                  json={"model": model, "temperature": 0.6, "response_format": {"type": "json_object"},
                                        "reasoning_effort": "low",
                                        "messages": [{"role": "user", "content": prompt}]})
                if r.status_code == 400 and "reasoning" in r.text.lower():  # modelo sin ese ajuste
                    r = requests.post(GEMINI + "/chat/completions", timeout=240,
                                      headers={"authorization": "Bearer " + gk, "content-type": "application/json"},
                                      json={"model": model, "temperature": 0.6, "response_format": {"type": "json_object"},
                                            "messages": [{"role": "user", "content": prompt}]})
                if r.status_code in (500, 502, 503, 504):  # saturado: esperar y probar el siguiente
                    log(f"    ⏳ Gemini ({model}) saturado ({r.status_code}), reintento…")
                    time.sleep(15 + 10 * i)
                    continue
                if r.status_code in (401, 403):
                    WRITER["gemini_ok"] = False
                    log(f"    ⚠ Gemini rechaza la clave ({r.status_code}); uso Groq")
                    break
                if r.status_code == 429:
                    time.sleep(20 + 10 * i)
                    continue
                r.raise_for_status()
                txt = r.json()["choices"][0]["message"]["content"]
                a, b = txt.find("{"), txt.rfind("}")
                if not WRITER.get("gemini_ok"):
                    log(f"    ✅ Gemini responde ({model})")
                WRITER["gemini_ok"] = True
                return json.loads(txt[a:b + 1])
            except Exception as e:  # noqa: BLE001
                log(f"    ⚠ Gemini ({model}): {str(e)[:120]}")
                WRITER["fails"] = WRITER.get("fails", 0) + 1
                if WRITER["fails"] >= 6 and not WRITER.get("gemini_ok"):
                    WRITER["gemini_ok"] = False
                    break
                time.sleep(5)
    return groq_json(prompt, key, log)


def reflect(mem, user, history, published, key, log=print):
    """El director de estrategia actualiza la memoria con resultados reales y la visión a largo plazo."""
    conf = user.get("config") or {}
    marca = conf.get("marca") or {}
    notas = ((conf.get("plan") or {}).get("notas") or conf.get("notas") or [])[-20:]
    met = metrics(published)
    past = [f"- {h.get('date', '')} · {h.get('tipo', '')}{' · ' + h['formato'] if h.get('formato') else ''}{' · serie ' + h['serie'] if h.get('serie') else ''} · {h.get('tema', '')}"
            for h in (history.get("items") or [])[-40:]]
    _udir = Path(__file__).resolve().parent.parent / "content" / "users" / str(user.get("id", ""))
    _prev_fam = familia((mem.get("arco_semana") or {}).get("tema", "")) or "-"
    _cnt = {}
    for _t in _recent_topics(_udir, days_back=21, days_fwd=14):
        _cnt[familia(_t)] = _cnt.get(familia(_t), 0) + 1
    _reparto = ", ".join(f"{k} {c}" for k, c in sorted(_cnt.items(), key=lambda x: -x[1])) or "nada aún"
    prompt = f"""Eres el DIRECTOR DE ESTRATEGIA de una agencia de marketing que lleva las redes (Instagram, TikTok, YouTube) de esta marca de forma automática. Piensas a largo plazo: construir una marca querida y una comunidad fiel, y promocionar los productos poco a poco y con naturalidad, nunca como un anuncio constante.

MARCA
{json.dumps(marca, ensure_ascii=False)[:2500]}

NOTAS DEL DUEÑO (tienen prioridad, respétalas siempre)
{chr(10).join('- ' + str(n.get('t', n) if isinstance(n, dict) else n) for n in notas) or '(ninguna)'}

MEMORIA ANTERIOR DE LA AGENCIA
{json.dumps({k: v for k, v in mem.items() if k not in ('metricas', 'reglas')}, ensure_ascii=False)[:5000]}

REGLAS YA RETIRADAS POR CONTRADECIR A OTRA CON MÁS PESO (no las vuelvas a escribir, ni con otras palabras)
{limpieza.retiradas(mem)}

RESULTADOS REALES EN LAS REDES (engagement = me gusta + 3 × comentarios)
{json.dumps({k: v for k, v in met.items() if k != 'todas'}, ensure_ascii=False)[:3000] or '(aún sin datos)'}
{learned(user)}{_hooks(user)}{_seguidores(user)}

LO PUBLICADO Y PROGRAMADO (más reciente al final)
{chr(10).join(past) or '(nada todavía)'}

CÓMO PIENSAS
1. Fases de la marca (avanza solo cuando toque; semana actual {mem.get('semana', 0) + 1}): "descubrimiento" (alcance: ganchos, tips virales, quién eres), "confianza" (enseñar con profundidad, resultados, detrás de las cámaras), "comunidad" (series, retos, preguntas, responder a la audiencia, que la gente se sienta parte), "conversion" (sin perder valor: casos, beneficios, ofertas y llamadas claras al producto). Las 2-3 primeras semanas casi todo es descubrimiento y confianza.
2. La "mezcla" (porcentaje de piezas según objetivo, suma 100) sube la conversión de forma gradual: 0-10% el primer mes, hasta 20-25% cuando ya hay comunidad. Siempre mínimo un 15% de comunidad.
3. Crea 2-4 SERIES recurrentes que den identidad y hábito (por ejemplo "El error de la semana", "Mito o realidad", "Tip rápido"), con su formato y día. Mantén las que funcionan y numera los episodios.
4. Aprende de los resultados: qué formatos, temas, ganchos y horas funcionan mejor, y qué evitar. Sé concreto ("los reels de errores tienen 3× más comentarios que los posts de app").
5. Lleva una lista de promesas pendientes (si se dijo "comenta X y te paso la guía", o "el próximo vídeo…", hay que cumplirlo) y de ideas para próximas semanas.
6b. No propongas series que dependan de que los seguidores envíen cosas (setups, vídeos, preguntas) salvo que las notas del dueño digan que ya las envían.
6. No inventes nada: ni seguidores, ni testimonios, ni ofertas, descuentos, precios o lanzamientos, ni funciones, apps, IA o servicios del negocio que no estén en la marca o en las notas del dueño. Las series que dependan de la comunidad empiezan pidiendo participación.
4b. Si en RESULTADOS REALES pone "(aún sin datos)", NO hay nada publicado todavía: no escribas aprendizajes sobre resultados (alcance, comentarios, horas que funcionan…), ni hitos con cifras de seguidores o visualizaciones, ni retos o desafíos con participación de usuarios. "aprendizajes" debe ir vacío salvo lo que digan las notas del dueño.
7. Define el arco de la semana: un PILAR amplio (por ejemplo "frenar mejor", "configurar el volante", "elegir y ajustar el equipo") que conecte piezas sobre temas DISTINTOS dentro de él; nunca una semana entera sobre un único detalle. El pilar NO puede ser de la misma familia que el de la semana anterior ({_prev_fam}) y debe ser de una familia poco tratada; frenada y telemetría NO pueden ser pilar dos semanas seguidas aunque sean lo que mejor funciona: lo que se copia de las mejores publicaciones es el estilo, no el tema. Ninguna serie puede centrarse en una sola familia (por ejemplo, una serie de la app debe enseñar cosas distintas: setup, presiones, FFB, comparar vueltas…).
REPARTO DE TEMAS RECIENTE (por familias): {_reparto} El "porque" solo puede apoyarse en RESULTADOS REALES (cita qué publicación funcionó) o en las notas del dueño; si no hay datos, di que se elige por variedad. Nunca escribas "los datos muestran…" sin datos reales.
8. Copia lo que ya funciona: mira las MEJORES y PEORES publicaciones reales y di en "aprendizajes" qué tienen en común las mejores (tipo de consejo, si es un ajuste concreto, cómo empieza el gancho, cuánto dura) y qué tienen las peores. La semana debe parecerse a las mejores.
10. CONFIANZA: el objetivo de negocio es que la gente se fíe y se descargue el producto. Eso se gana enseñando bien el oficio, mostrando el producto tal como es (también lo que no hace o lo que es de pago) y resolviendo dudas (si es gratis, cómo se instala, qué pasa con los datos). La agencia publica sola una pieza de dudas cada pocos días: no propongas otra igual.
9. Ni retos con premios, ni colaboraciones, ni sorteos, ni encuestas con promesas que la agencia no puede cumplir sola.

Responde SOLO con JSON válido:
{{"fase":"descubrimiento|confianza|comunidad|conversion","objetivo_mes":"…","arco_semana":{{"tema":"…","porque":"…"}},"mezcla":{{"alcance":0,"confianza":0,"comunidad":0,"conversion":0}},"series":[{{"nombre":"…","formato":"reel|historia|post|carrusel","cuando":"día o frecuencia","descripcion":"…","episodios":0}}],"aprendizajes":["…"],"que_evitar":["…"],"promesas_pendientes":["…"],"ideas":["…"],"tono_comunidad":"cómo hablarle a la comunidad","hitos":["próximos hitos de la marca"],"resumen_para_dueño":"2-3 frases explicando la estrategia de esta semana"}}"""
    j = groq_json(prompt, key, log)
    out = dict(mem)
    if j.get("fase") in FASES:
        out["fase"] = j["fase"]
    for k in ("objetivo_mes", "tono_comunidad", "resumen_para_dueño"):
        if isinstance(j.get(k), str):
            out[k] = j[k][:600]
    if isinstance(j.get("arco_semana"), dict):
        out["arco_semana"] = {"tema": str(j["arco_semana"].get("tema", ""))[:200], "porque": str(j["arco_semana"].get("porque", ""))[:400]}
    mz = j.get("mezcla")
    if isinstance(mz, dict):
        vals = {k: max(0, int(float(mz.get(k, 0) or 0))) for k in ("alcance", "confianza", "comunidad", "conversion")}
        tot = sum(vals.values()) or 1
        out["mezcla"] = {k: round(v * 100 / tot) for k, v in vals.items()}
    if isinstance(j.get("series"), list):
        prev = {s.get("nombre", "").lower(): s for s in mem.get("series", [])}
        ser = []
        for s in j["series"][:4]:
            if not isinstance(s, dict) or not s.get("nombre"):
                continue
            old = prev.get(str(s["nombre"]).lower(), {})
            ser.append({"nombre": str(s["nombre"])[:60], "formato": str(s.get("formato", "reel"))[:12], "cuando": str(s.get("cuando", ""))[:60],
                        "descripcion": str(s.get("descripcion", ""))[:200], "episodios": int(old.get("episodios", 0) or 0)})  # los cuenta la agencia, no la IA
        out["series"] = ser
    for k, n in (("aprendizajes", 10), ("que_evitar", 8), ("promesas_pendientes", 8), ("ideas", 12), ("hitos", 5)):
        if isinstance(j.get(k), list):
            out[k] = [str(x)[:220] for x in j[k] if str(x).strip()][:n]
    PROMESA = re.compile(r"\b(reto|desaf[ií]o|premi|sorteo|colabora|entrevista|influencer|regal)", re.I)
    out["ideas"] = [x for x in out.get("ideas", []) if not PROMESA.search(x)]
    out["hitos"] = [x for x in out.get("hitos", []) if not PROMESA.search(x)]
    if isinstance(out.get("arco_semana"), dict) and not met and re.search(r"los datos|datos muestran|estad[ií]stic", out["arco_semana"].get("porque", ""), re.I):
        out["arco_semana"]["porque"] = "Elegido por variedad y por ser útil para quien empieza."
    if not met:  # nada publicado aún: ni aprendizajes ni hitos inventados, ni series que dependan de seguidores
        own = " ".join(str(n.get("t", n) if isinstance(n, dict) else n) for n in notas).lower()
        out["aprendizajes"] = [a for a in out.get("aprendizajes", []) if any(w in own for w in re.findall(r"\w{6,}", a.lower())[:3])][:3] if own else []
        out["hitos"] = [h for h in out.get("hitos", []) if not re.search(r"\d", h)]
        if "seguidor" not in own:
            out["series"] = [x for x in out.get("series", []) if not re.search(r"seguidor|comunidad env|vuestr|tus setups", x["nombre"] + " " + x["descripcion"], re.I)]
    limpiar(out)
    now = datetime.now().isoformat(timespec="seconds")
    try:
        out["semana"] = max(1, (datetime.now() - datetime.fromisoformat(mem.get("creada") or now)).days // 7 + 1)
    except ValueError:
        out["semana"] = 1
    out["creada"] = mem.get("creada") or now
    out["actualizada"] = now
    out["metricas"] = met
    return out


def memory_text(mem, notas=()):
    """Bloque que se añade a la petición del planificador."""
    if not mem:
        return ""
    ser = "\n".join(f"  · «{s['nombre']}» ({s.get('formato', '')}, {s.get('cuando', '')}): {s.get('descripcion', '')} — van {s.get('episodios', 0)} episodios"
                    for s in mem.get("series", [])) or "  (aún ninguna: crea la primera)"
    lst = lambda k: "\n".join("  · " + x for x in mem.get(k, [])) or "  (nada)"  # noqa: E731
    mz = mem.get("mezcla", {})
    notes = "\n".join("  · " + str(n.get("t", n) if isinstance(n, dict) else n) for n in list(notas)[-20:]) or "  (ninguna)"
    return f"""

MEMORIA Y ESTRATEGIA DE MARCA (decidida por el director de estrategia; síguela)
- Semana {mem.get('semana', 1)} · fase actual: {mem.get('fase', 'descubrimiento').upper()} · objetivo del mes: {mem.get('objetivo_mes', '-')}
- Arco de esta semana: {mem.get('arco_semana', {}).get('tema', '-')} ({mem.get('arco_semana', {}).get('porque', '')})
- Mezcla de objetivos para las piezas: alcance {mz.get('alcance', 0)}% · confianza {mz.get('confianza', 0)}% · comunidad {mz.get('comunidad', 0)}% · conversión {mz.get('conversion', 0)}%. Marca cada pieza con su "objetivo".
- Series recurrentes (úsalas: pon "serie" y el siguiente "episodio"):
{ser}
- Lo que ha funcionado:
{lst('aprendizajes')}
- Evitar:
{lst('que_evitar')}
- Promesas pendientes que hay que cumplir esta semana si encajan:
{lst('promesas_pendientes')}
- Ideas guardadas:
{lst('ideas')}
- Cómo hablarle a la comunidad: {mem.get('tono_comunidad', '-')}
- NOTAS DEL DUEÑO (obligatorio respetarlas):
{notes}
- Promoción de la marca poco a poco: en piezas de alcance y confianza, la marca aparece de forma natural (un ejemplo, un detrás de las cámaras, una mención al final), nunca como anuncio. Solo las piezas de "conversion" llevan el producto al centro, y siempre aportando valor.
- Comunidad: en cada semana debe haber al menos una pieza que haga sentir parte a la audiencia (responder a dudas típicas, "cuéntame cómo lo haces tú…", rituales de la serie), sin retos con premios ni promesas que haya que cumplir después."""


def _hooks(user):
    try:
        import rendimiento
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(((user.get("config") or {}).get("plan") or {}).get("zona_horaria", "Europe/Madrid"))
        return rendimiento.hooks_text(user) + rendimiento.horas_text(user, tz)
    except Exception:  # noqa: BLE001
        return ""


def _seguidores(user):
    out = ""
    try:
        import seguidores
        out = seguidores.texto(user)
    except Exception:  # noqa: BLE001
        pass
    try:
        import embudo
        out += embudo.texto(user)
    except Exception:  # noqa: BLE001
        pass
    return out


def learned(user):
    """Lo que el análisis semanal ha aprendido con datos reales de esta cuenta (aprendizajes_agencia.md)."""
    f = Path(__file__).resolve().parent.parent / "content" / "users" / str(user.get("id", "")) / "aprendizajes_agencia.md"
    if not f.exists():
        return ""
    txt = re.sub(r"^---.*?---\s*", "", f.read_text(encoding="utf-8"), flags=re.S).strip()
    return ("\n- LO QUE HA APRENDIDO LA AGENCIA CON LOS DATOS REALES DE ESTA CUENTA (síguelo; si otra parte de este encargo lo contradice, manda esto):\n" + txt[:9000]) if txt else ""


def best_examples(mem, n=4):
    """Las publicaciones reales que mejor funcionaron (para que el plan se parezca a ellas)."""
    met = (mem or {}).get("metricas") or {}
    best = [f"{b.get('tipo', '')} ({b.get('eng', 0)} interacciones): «{str(b.get('tema', ''))[:110]}»" for b in (met.get("mejores") or [])[:n]]
    worst = [f"{b.get('tipo', '')} ({b.get('eng', 0)}): «{str(b.get('tema', ''))[:90]}»" for b in (met.get("peores") or [])[:3]]
    if not best:
        return ""
    return ("\n- LO QUE MEJOR HA FUNCIONADO DE VERDAD en esta cuenta (imita su ESTILO —consejo concreto y un error reconocible en el gancho— pero NO su tema: el tema lo decide la rotación de familias):\n"
            + "\n".join("  · " + x for x in best)
            + ("\n- Lo que peor funcionó (no lo imites):\n" + "\n".join("  · " + x for x in worst) if worst else ""))


# Familias de temas: sirven para que la cuenta no hable siempre de lo mismo (p. ej. frenada y telemetría).
# El orden importa: gana la primera familia que encaje.
FAMILIAS = [
    ("neumáticos", "neumáticos y presiones", r"neum[aá]tic|presi[oó]n de (los )?neum|presiones"),
    ("telemetría", "telemetría y análisis de vueltas", r"telemetr|compar\w* (tus |las )?vueltas|vuelta de referencia|repetici[oó]n"),
    ("frenada", "frenada y trail braking", r"fren|trail|abs\b"),
    ("acelerador", "acelerador, pesos y equilibrio del coche", r"aceler|transferencia|pesos?\b|subvir|sobrevir|marcha|suavidad|levantar el pie"),
    ("trazada", "trazada, vértices y curvas", r"trazad|v[eé]rtice|curva|mira lejos|anticipaci[oó]n|pianos?\b|l[ií]nea de|referencia|chicane|pista nueva|aprender una pista"),
    ("equipo", "equipo y configuración (FFB, FOV, volante, postura)", r"ffb|force feedback|fov|campo de visi|pantalla|postura|rigidez|cockpit|volante|grados|c[eé]lula|pedal"),
    ("setup", "setup del coche", r"setup|reglaje|ajustes? del coche|lluvia|seco|muelle|amortigua|suspensi|diferencial|barras? estab|altura del coche|aerodin|aler[oó]n|ca[ií]da|convergencia"),
    ("práctica", "práctica, constancia y mentalidad", r"constancia|consisten|pr[aá]ctic|reto|desaf[ií]o|ayudas|una cosa|empezar|carrera|errores comunes|tr[aá]fico|boxes|vuelta perfecta|la pista evoluciona|evoluci[oó]n de la pista"),
]


def familia(tema):
    t = str(tema or "").lower()
    for k, _, rx in FAMILIAS:
        if re.search(rx, t):
            return k
    return "otros"


def _recent_topics(udir, days_back=7, days_fwd=14):
    """Temas publicados, programados o en camino (bolsa) en la ventana dada."""
    now = datetime.now()
    lo, hi = (now - timedelta(days=days_back)).date().isoformat(), (now + timedelta(days=days_fwd)).date().isoformat()
    out = []
    try:
        for x in json.loads((udir / "queue.json").read_text(encoding="utf-8")):
            d = str(x.get("publishAt") or "")[:10]
            if x.get("tema") and lo <= d <= hi and x.get("status") not in ("removed", "cancelled", "sin_veo", "failed"):
                out.append(x["tema"])
    except Exception:  # noqa: BLE001
        pass
    try:
        for x in json.loads((udir / "bolsa.json").read_text(encoding="utf-8")):
            if x.get("tema") and x.get("status") in ("pendiente", "lista"):
                out.append(x["tema"])
    except Exception:  # noqa: BLE001
        pass
    return out


def rotation_text(udir, user):
    """Reglas DURAS de variedad para el planificador: familias saturadas, familias olvidadas y temas sin tocar."""
    recientes = _recent_topics(udir)
    cuenta = {}
    for t in recientes:
        cuenta[familia(t)] = cuenta.get(familia(t), 0) + 1
    nombre = {k: n for k, n, _ in FAMILIAS}
    # saturada = claramente por encima de lo normal (al menos 3 y 1,5 veces la media de las familias)
    media = sum(cuenta.values()) / max(1, len(FAMILIAS))
    tope = max(3, round(media * 1.5))
    sat = {k for k, c in cuenta.items() if k in nombre and c >= tope}
    llenas = [nombre[k] for k, c in sorted(cuenta.items(), key=lambda x: -x[1]) if k in sat]
    vacias = [nombre[k] for k, _, _ in FAMILIAS if cuenta.get(k, 0) == 0]
    # «sin tratar» de verdad: contra TODO lo que ha salido o está en camino (no solo las últimas semanas) y contra los
    # consejos ya usados; antes se ofrecían como nuevos Subviraje, Postura o FOV, que ya se habían publicado
    usados = " ".join(used_topics(udir, days=3650, cap=None)).lower()
    hechas = {_clave_entrada(e) for e in entradas_recientes(user)}
    sin_tocar = [t for t in knowledge_topics(user) if familia(t) not in sat and _clave_entrada(t) not in hechas
                 and not any(w in usados for w in re.findall(r"\w{6,}", t.lower())[:2])]
    txt = "\nROTACIÓN DE TEMAS (obligatorio, por encima del arco de la semana y de lo que mejor funcionó):"
    txt += "\n- Reparto de lo publicado, programado y en la bolsa: " + (", ".join(f"{nombre.get(k, k)} {c}" for k, c in sorted(cuenta.items(), key=lambda x: -x[1])) or "nada aún") + "."
    if llenas:
        txt += "\n- PROHIBIDO en este plan (ya hay de sobra): " + "; ".join(llenas) + ". Ni como tema principal ni de refilón en el gancho."
    if vacias:
        txt += "\n- Familias olvidadas, dales prioridad: " + "; ".join(vacias) + "."
    if sin_tocar:
        txt += "\n- Temas verificados que aún no se han tratado (elige de aquí primero): " + "; ".join(sin_tocar[:14]) + "."
    txt += "\n- Como mucho UNA pieza por familia en este plan; si hay más piezas que familias libres, repite la que menos se haya usado."
    txt += "\n- NIVELES: la cuenta es para pilotos de TODOS los niveles. Reparte las piezas de la semana entre principiante, intermedio y avanzado (mira el «Nivel:» de cada consejo del conocimiento; si no lo pone, deduce el nivel), y que el gancho deje claro a quién va dirigido cuando ayude («si ya vas rápido…», «si acabas de empezar…»)."
    return txt


def used_topics(udir, days=21, cap=25):
    """Temas ya publicados o preparados en las últimas semanas (cola, bolsa e historial), para no repetirse."""
    lim = (datetime.now() - timedelta(days=days)).date().isoformat()
    out = []
    for name in ("queue.json", "bolsa.json"):
        try:
            for x in json.loads((udir / name).read_text(encoding="utf-8")):
                d = str(x.get("date") or x.get("created") or x.get("publishAt") or "")[:10]
                t = str(x.get("tema") or "").strip()
                if t and d >= lim and x.get("status") not in ("removed",):
                    out.append(t)
        except Exception:  # noqa: BLE001
            pass
    seen, res = set(), []
    for t in out:
        k = t.lower()[:40]
        if k not in seen:
            seen.add(k)
            res.append(t)
    return res[-cap:] if cap else res


def after_plan(mem, pieces):
    """Las piezas nuevas dejan huella en la memoria (episodios de series)."""
    if not mem:
        return mem
    ser = {s["nombre"].lower(): s for s in mem.get("series", [])}
    for p in pieces:
        name = str(p.get("serie") or "").lower().strip()
        if name and name in ser:
            ser[name]["episodios"] = int(ser[name].get("episodios", 0) or 0) + 1
    return mem


def public(mem):
    """Lo que se enseña en la app (sin métricas en bruto)."""
    if not mem:
        return None
    keep = ("semana", "fase", "objetivo_mes", "arco_semana", "mezcla", "series", "aprendizajes", "que_evitar",
            "promesas_pendientes", "ideas", "tono_comunidad", "hitos", "resumen_para_dueño", "actualizada", "reglas")
    return {k: mem.get(k) for k in keep}


# voseo rioplatense: formas acentuadas de 2.ª persona que en España no se usan
VOSEO = re.compile(r"\b(?:aplicás|tenés|podés|sabés|querés|hacés|ponés|mirá|fijate|andá|vení|decí|probá|usá|elegí|subí|bajá|sentís|notás|buscás|empezás|frenás|girás|acelerás|ajustás|cambiás|tomá|dejá|pensá|imaginá|sos)\b", re.I)


_VOS_IRR = {"tenés": "tienes", "podés": "puedes", "querés": "quieres", "sentís": "sientes", "elegí": "elige", "vení": "ven",
            "decí": "di", "sos": "eres", "fijate": "fíjate", "andá": "ve", "subí": "sube", "empezás": "empiezas"}


def de_voseo(text):
    """Pasa a tuteo las formas de voseo que se cuelen (aplicás → aplicas)."""
    def fix(m):
        w = m.group(0)
        low = w.lower()
        r = _VOS_IRR.get(low) or (low[:-2] + {"á": "a", "é": "e", "í": "i"}[low[-2]] + "s" if low.endswith(("ás", "és", "ís")) else
                                 {"mirá": "mira", "probá": "prueba", "usá": "usa", "bajá": "baja", "tomá": "toma", "dejá": "deja",
                                  "pensá": "piensa", "imaginá": "imagina"}.get(low, low))
        return r.capitalize() if w[0].isupper() else r
    return VOSEO.sub(fix, str(text))


KNOW_DIR = Path(__file__).resolve().parent.parent / "knowledge"


def producto(user):
    """Lo que el negocio vende, verificado (content/users/<id>/producto.md): nombre, llamada a la acción, texto y capturas."""
    f = Path(__file__).resolve().parent.parent / "content" / "users" / str(user.get("id", "")) / "producto.md"
    if not f.exists():
        return None
    txt = f.read_text(encoding="utf-8")
    head = txt.split("\n---", 1)[0] if txt.startswith("---") else ""
    get = lambda k: (re.search(rf"^{k}:\s*(.+)$", head, re.M) or [None, ""])[1].strip()  # noqa: E731
    caps = [tuple(x.strip() for x in c.split("=>", 1)) for c in re.findall(r'^\s*-\s*"(https?://[^"]+?=>[^"]+)"', head, re.M)]
    body = re.sub(r"^---.*?---\s*", "", txt, flags=re.S).strip()
    return {"nombre": get("nombre"), "cta": get("cta"), "texto": body, "capturas": caps}


CUOTA_PRODUCTO = {"reel": 0.5, "carrusel": 0.34}  # parte de las piezas que termina enseñando el producto


def cuenta_producto(udir):
    """{tipo: [piezas en camino, cuántas son de producto]}, para repartirlas sin que salgan varias seguidas."""
    hoy = datetime.now().date().isoformat()
    out = {t: [0, 0] for t in CUOTA_PRODUCTO}
    for name in ("queue.json", "bolsa.json"):
        try:
            filas = json.loads((udir / name).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for x in filas:
            if x.get("tipo") not in out or x.get("confianza") or (name == "queue.json" and str(x.get("publishAt") or "")[:10] < hoy):
                continue
            if x.get("status") not in (("pending", "scheduled", "published") if name == "queue.json" else ("pendiente", "lista")):
                continue
            out[x["tipo"]][0] += 1
            out[x["tipo"]][1] += bool(x.get("producto") or (x.get("veo") or {}).get("captura"))
    return out


def toca_producto(cuenta, tipo):
    """True si a esta pieza le toca terminar con el producto (y la apunta en la cuenta)."""
    if tipo not in cuenta:
        return False
    n, p = cuenta[tipo]
    ultima = cuenta.setdefault("ultima", {})
    si = (p + 1) / (n + 1) <= CUOTA_PRODUCTO[tipo] and not ultima.get(tipo)  # nunca dos seguidas en el mismo plan
    ultima[tipo] = si
    cuenta[tipo] = [n + 1, p + si]
    return si


def captura_para(prod, texto):
    """La captura del producto que mejor encaja con un texto (por palabras en común); la primera si ninguna."""
    if not prod or not prod.get("capturas"):
        return ""
    ws = set(re.findall(r"\w{5,}", texto.lower()))
    best = max(prod["capturas"], key=lambda c: len(ws & set(re.findall(r"\w{5,}", c[1].lower()))))
    return best[0]


def knowledge_for(user, cap=11000):
    """Banco de conocimiento verificado del sector del negocio (knowledge/*.md, por palabras clave) + lo que el dueño haya escrito."""
    marca = ((user.get("config") or {}).get("marca") or {})
    hay = " ".join(str(marca.get(k, "")) for k in ("name", "about", "aud", "pillars", "tone")).lower()
    parts = []
    for f in sorted(KNOW_DIR.glob("*.md")):
        txt = f.read_text(encoding="utf-8")
        m = re.search(r"claves:\s*\[(.*?)\]", txt)
        claves = [c.strip().lower() for c in (m.group(1).split(",") if m else []) if c.strip()]
        if any(c and c in hay for c in claves):
            parts.append(re.sub(r"^---.*?---\s*", "", txt, flags=re.S).strip())
    own = str(marca.get("conocimiento") or "").strip()
    if own:
        parts.insert(0, "# Del dueño del negocio\n" + own[:4000])
    prod = producto(user)
    if prod:
        parts.insert(0, f"# El producto del negocio ({prod['nombre']}): lo ÚNICO que se puede decir de él\n" + prod["texto"][:4500])
    return "\n\n".join(parts)[:cap] if cap else "\n\n".join(parts)


def saber_para(user, texto, n=22, sin_usar=True):
    """El trozo del conocimiento que necesita UNA pieza: las entradas que más tienen que ver con su texto (y, para
    escribir, solo las aún no usadas), más lo del producto y lo que haya escrito el dueño. Mandar el banco entero en
    cada llamada agota los límites por minuto de los modelos gratis."""
    full = knowledge_for(user, cap=None)
    entradas = [e for e in re.findall(r"^- [^:\n]{4,80}:.*$", full, re.M) if e[2:5].upper() == e[2:5]]
    resto = "\n".join(l for l in full.splitlines() if not re.match(r"^- [^:\n]{4,80}:", l) and not l.startswith("#"))
    usadas = {_clave_entrada(e) for e in entradas_recientes(user)} if sin_usar else set()
    libres = [e for e in entradas if _clave_entrada(e[2:]) not in usadas] or entradas
    ws = set(re.findall(r"\w{4,}", str(texto).lower()))
    libres.sort(key=lambda e: -len(ws & set(re.findall(r"\w{4,}", e.lower()))))
    extra = ""
    for marca in ("# El producto del negocio", "# Del dueño del negocio"):
        m = re.search(re.escape(marca) + r".*?(?=\n# |\Z)", full, re.S)
        if m:
            extra += m.group(0)[:4600] + "\n\n"
    return (extra + "# Consejos verificados\n" + "\n".join(libres[:n]))[:11000] if libres else extra


def knowledge_topics(user):
    """Lista corta de temas del banco de conocimiento, para que el plan elija temas con base real."""
    k = knowledge_for(user, cap=None)
    out = []
    for t in re.findall(r"^- ([^:\n]{4,70}):", k, re.M):
        if t[:3].upper() == t[:3]:
            out.append(t.strip().capitalize())
    return out


def best_hook(piece, user, key, log=print, saber=""):
    """El gancho decide si alguien se queda a ver el vídeo: se escriben varios con fórmulas distintas, se juzgan
    como lo haría un espectador del sector y se pone el mejor como primera frase (si mejora al actual)."""
    beats = piece.get("beats") or []
    if len(beats) < 3:
        return False
    try:
        mem = json.loads((Path(__file__).resolve().parent.parent / "content" / "users" / str(user.get("id", "")) / "memoria.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        mem = {}
    guion = " ".join(str(b.get("t", "")) for b in beats)
    prompt = f"""Este es el guion de un {'reel' if piece.get('tipo') != 'historia' else 'vídeo de historia'} de Instagram:
«{guion[:1500]}»
Primera frase actual (el gancho): «{beats[0].get('t', '')}»
{best_examples(mem)}{_hooks(user)}

1) Escribe 6 ganchos ALTERNATIVOS para la primera frase, cada uno con una fórmula distinta: error común ("Si haces X, pierdes…"), pregunta directa, resultado concreto, mito que se rompe, "nadie te cuenta…", y otro error común distinto del primero.
2) Reglas para todos: de 6 a 12 palabras, sin nombrar el simulador (solo se admite dentro de un "si haces X, pierdes Y"), español de España, tuteo, sin cifras inventadas, sin saludar, sin "¿Sabías que", y que enlace de forma natural con la SEGUNDA frase del guion: «{beats[1].get('t', '')}».
3) Juzga los 6 y el actual como lo haría alguien del sector deslizando el dedo: ¿se queda a mirar? Elige el mejor (puede ser el actual).

Responde SOLO con JSON: {{"ganchos":["…"],"mejor":"el texto exacto del mejor","es_el_actual":true|false,"por_que":"breve"}}"""
    try:
        j = writer_json(prompt, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Ganchos: {e}")
        return False
    best = de_voseo(str(j.get("mejor") or "").strip().strip('"«»'))
    n = len(best.split())
    nums = [x for x in re.findall(r"\d+(?:[.,]\d+)?", best) if x not in guion and x not in (saber or "")]
    antes = str(beats[0].get("t", ""))
    malo = reglas.gancho_malo(best)
    if malo:
        log(f"    🪝 Gancho «{best}» descartado: {malo}")
    largo = piece.get("tipo") == "reel" and n > len(antes.split()) and reglas.palabras(piece) - len(antes.split()) + n > reglas.MAX_PALABRAS
    if j.get("es_el_actual") or malo or largo or not (5 <= n <= 14) or nums or best.lower() == antes.lower():
        log("    🪝 Gancho: se queda el actual")
        return False
    log(f"    🪝 Gancho nuevo: «{best}» (antes: «{beats[0].get('t', '')}») — {str(j.get('por_que', ''))[:80]}")
    beats[0]["t"] = best
    piece["gancho"] = best
    return True


def review_script(piece, negocio, key, log=print, saber=""):
    """Revisor experto: corrige o quita lo que sea falso, dudoso o inventado antes de grabar la voz."""
    fr = [b["t"] for b in piece.get("beats") or []]
    if len(fr) < 2:
        return
    prompt = f"""Eres un experto exigente en el tema de este negocio y revisas el guion de un vídeo corto antes de publicarlo.
NEGOCIO: {negocio}
TEMA: {piece.get('tema', '')}
GUION (una frase por línea):
""" + "\n".join(f"{k + 1}. {x}" for k, x in enumerate(fr)) + f"""
TEXTO DE LA PUBLICACIÓN: {piece.get('caption', '')}
""" + (f"""
CONOCIMIENTO VERIFICADO DEL SECTOR (la referencia para decidir qué es correcto):
{saber}
""" if saber else "") + """
Comprueba cada frase como lo haría un profesional del sector:
- Si hay CONOCIMIENTO VERIFICADO: toda afirmación técnica tiene que estar respaldada por él. Lo que no lo esté (o lo contradiga), cámbialo por lo que dice el conocimiento sobre ese mismo asunto.
- ¿Es técnicamente correcta y un buen consejo? Si es falsa, dudosa o puede llevar a error, reescríbela con un consejo correcto sobre lo mismo.
- ¿Contiene cifras, tiempos, porcentajes, estudios, nombres, funciones del negocio u ofertas que no estén en NEGOCIO? Quítalos (explica la idea sin número).
- ¿Hay relleno vacío o una frase que no aporta? Mejórala con algo concreto y útil.
- Mantén el mismo número de frases, el orden, el tono, el tuteo en español de España y una longitud parecida por frase (6-14 palabras). El guion entero no puede quedar más largo que ahora.
- No toques la última frase salvo que sea falsa: es la llamada a la acción.
- Revisa también el texto de la publicación con las mismas reglas.

Por último, puntúa de 1 a 10 el vídeo YA CORREGIDO como pieza para publicar (gancho que para el scroll, utilidad real, claridad); sé exigente: 8+ solo si de verdad destaca.

Responde SOLO con JSON: {{"frases":["…"],"caption":"…","cambios":["qué corregiste y por qué, muy breve"],"nota":7}}"""
    try:
        j = writer_json(prompt, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Revisor: {e}")
        return
    new = [de_voseo(re.sub(r"\s+", " ", str(x)).strip()) for x in (j.get("frases") or []) if str(x).strip()]
    if len(new) != len(fr) or sum(len(x.split()) for x in new) < 0.7 * sum(len(x.split()) for x in fr):
        log("    ⚠ Revisor: respuesta no válida; se mantiene el guion")
        return
    for b, x in zip(piece["beats"], new):
        b["t"] = x[:220]
    piece["guion"] = [b["t"] for b in piece["beats"]]
    cap = de_voseo(str(j.get("caption") or "").strip())
    if len(cap) > 40:
        piece["caption"] = cap[:600]
    try:
        piece["nota"] = max(1.0, min(10.0, float(j.get("nota"))))
    except (TypeError, ValueError):
        pass
    cambios = [str(c) for c in (j.get("cambios") or []) if str(c).strip()]
    piece.setdefault("equipo", {})["corrige"] = len(cambios)
    log(f"    🔎 Revisor (nota {piece.get('nota', '-')}): {len(cambios)} corrección(es)" + (f" — {'; '.join(cambios)[:220]}" if cambios else ""))


def verificar_guion(piece, prod, key, log=print, saber=""):
    """Verificador: lee el guion ya terminado sin haberlo escrito ni corregido y solo dice qué frases no están respaldadas.
    Devuelve {número de frase: motivo} ({} = todo bien) o None si no se pudo comprobar. Las frases del cierre no entran:
    son fijas (la del producto sale de confianza.json, ya comprobada)."""
    fr = [b["t"] for b in piece.get("beats") or []]
    n = len(fr) - (2 if prod else 1)
    if n < 1 or not saber:
        return None
    prompt = f"""Eres el VERIFICADOR de una agencia. No has escrito este guion y no puedes cambiarlo: solo compruebas si cada frase es verdad.

TEMA: {piece.get('tema', '')}
FRASES A COMPROBAR:
""" + "\n".join(f"{k + 1}. {x}" for k, x in enumerate(fr[:n])) + f"""

CONOCIMIENTO VERIFICADO (lo único que cuenta como prueba):
{saber}

Marca una frase SOLO si:
- contradice el conocimiento o invierte causa y efecto;
- da una cifra, una función o un dato que no está en el conocimiento;
- contradice a otra frase del guion;
- aconseja algo que empeora lo que dice arreglar.
No marques una frase por el estilo, por simplificar, por ser un gancho o por explicar lo mismo con otras palabras.

Responde SOLO con JSON: {{"fallos":[{{"n":1,"motivo":"qué está mal, en menos de 15 palabras"}}]}} (lista vacía si todo está bien)"""
    try:
        j = writer_json(prompt, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Verificador: {str(e)[:120]}")
        return None
    if not isinstance(j, dict) or not isinstance(j.get("fallos"), list):
        return None
    out = {}
    for f in j["fallos"]:
        try:
            k = int(f["n"])
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= k <= n:
            out[k] = str(f.get("motivo") or "sin respaldo")[:160]
    return out


def arreglar_frases(piece, fallos, key, log=print, saber=""):
    """Corrector, segunda vuelta: reescribe solo las frases que el verificador ha marcado."""
    fr = [b["t"] for b in piece["beats"]]
    prompt = f"""Un verificador ha encontrado frases incorrectas en este guion de vídeo. Reescribe SOLO esas frases.

TEMA: {piece.get('tema', '')}
GUION:
""" + "\n".join(f"{k + 1}. {x}" for k, x in enumerate(fr)) + """

FRASES A CORREGIR:
""" + "\n".join(f"{k}: {m}" for k, m in sorted(fallos.items())) + f"""

CONOCIMIENTO VERIFICADO (lo técnico sale solo de aquí):
{saber}

- Misma longitud o más corta, español de España, tuteo, y que siga encajando con las frases de al lado.
- Sin cifras que no estén en el conocimiento. La frase 1 es el gancho: un error y lo que cuesta.
Responde SOLO con JSON: {{"frases":{{"número":"frase nueva"}}}}"""
    try:
        j = writer_json(prompt, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Corrector: {str(e)[:120]}")
        return False
    nuevas = j.get("frases") if isinstance(j, dict) else None
    if not isinstance(nuevas, dict):
        return False
    hecho = False
    for k in fallos:
        x = de_voseo(re.sub(r"\s+", " ", str(nuevas.get(str(k)) or "")).strip())[:220]
        if not x or x == fr[k - 1] or len(x.split()) > len(fr[k - 1].split()) + 2 or any(d not in saber for d in re.findall(r"\d+(?:[.,]\d+)?", x)):
            continue
        if k == 1 and reglas.gancho_malo(x):
            continue
        piece["beats"][k - 1]["t"] = x
        hecho = True
    if hecho:
        piece["guion"] = [b["t"] for b in piece["beats"]]
        if 1 in fallos:
            piece["gancho"] = piece["beats"][0]["t"]
    return hecho


def control_final(piece, prod, key, log=print, saber=""):
    """Verifica, devuelve al corrector lo que falle y verifica otra vez. Apunta el resultado en piece["equipo"]["verifica"]:
    ok · arreglado · falla (no se debe publicar) · sin revisar (la IA no contestó o el tema no tiene base)."""
    eq = piece.setdefault("equipo", {})
    fallos = verificar_guion(piece, prod, key, log, saber)
    if fallos:
        log("    🛂 Verificador: " + "; ".join(f"frase {k}: {m}" for k, m in fallos.items())[:300])
        quedan = verificar_guion(piece, prod, key, log, saber) if arreglar_frases(piece, fallos, key, log, saber) else fallos
        # si la segunda comprobación no contesta, sigue contando el fallo que sí se vio
        eq["verifica"] = "arreglado" if quedan == {} else "falla"
        if eq["verifica"] == "falla":
            eq["fallos"] = list((quedan or fallos).values())[:3]
    else:
        eq["verifica"] = "sin revisar" if fallos is None else "ok"
    log(f"    🛂 Verificación: {eq['verifica']}")
    return eq["verifica"]


USED = {}  # entradas del conocimiento ya usadas en esta ejecución, para no repetir tema en la semana


def _entradas_file(user):
    return Path(__file__).resolve().parent.parent / "content" / "users" / str(user.get("id", "")) / "entradas.json"


def entradas_recientes(user, days=None):
    """Entradas del conocimiento en las que ya se basó algún guion (por defecto, todas: un consejo no se repite nunca)."""
    lim = (datetime.now() - timedelta(days=days)).date().isoformat() if days else ""
    try:
        xs = json.loads(_entradas_file(user).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        xs = []
    return [x["e"] for x in xs if str(x.get("d", "")) >= lim and x.get("e")]


def _clave_entrada(e):
    return re.sub(r"[^a-záéíóúñü ]", "", str(e).split(":")[0].lower()).strip()[:40]


def guardar_entrada(user, entrada):
    f = _entradas_file(user)
    try:
        xs = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        xs = []
    xs.append({"d": datetime.now().date().isoformat(), "e": str(entrada).split(":")[0].strip()[:60]})
    try:
        f.write_text(json.dumps(xs, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def liberar_entrada(user, entrada):
    """Un guion que nunca llegó a publicarse (caducó en la bolsa o se descartó) devuelve su consejo al banco:
    si no, ese consejo se perdería para siempre sin que nadie lo haya visto."""
    f, k = _entradas_file(user), _clave_entrada(entrada)
    if not k:
        return False
    try:
        xs = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    for i in range(len(xs) - 1, -1, -1):  # solo la última vez que se apuntó
        if _clave_entrada(xs[i].get("e", "")) == k:
            del xs[i]
            f.write_text(json.dumps(xs, ensure_ascii=False, indent=1), encoding="utf-8")
            return True
    return False


SEGUIR = reglas.SEGUIR


def acortar(piece, prod, key, log=print):
    """Si tras las correcciones el reel se pasa de palabras, se pide una versión más corta que diga lo mismo."""
    n = reglas.palabras(piece)
    if piece.get("tipo") != "reel" or n <= reglas.MAX_PALABRAS:
        return False
    fr = [b["t"] for b in piece["beats"]]
    fijas = 2 if prod else 1  # el final (producto y descarga, o «sígueme para…») no se toca
    prompt = f"""Acorta este guion de vídeo a {reglas.MAX_PALABRAS - 3} palabras como mucho EN TOTAL. Ahora tiene {n}.
""" + "\n".join(f"{k + 1}. {x}" for k, x in enumerate(fr)) + f"""
- Deja iguales la primera frase y las {fijas} últimas.
- Quita lo que se repite o no hace falta; junta frases si ayuda. No añadas nada ni cambies el consejo técnico.
- Español de España, tuteo, frases completas.
Responde SOLO con JSON: {{"frases":["…"]}}"""
    try:
        j = writer_json(prompt, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ No se pudo acortar: {e}")
        return False
    new = [de_voseo(re.sub(r"\s+", " ", str(x)).strip()) for x in (j.get("frases") or []) if str(x).strip()]
    if len(new) < 4 or not 35 <= sum(len(x.split()) for x in new) <= reglas.MAX_PALABRAS or any(d not in " ".join(fr) for d in re.findall(r"\d+", " ".join(new))):
        log("    ⚠ La versión corta no vale; se queda la que había")
        return False
    new[0], new[-fijas:] = fr[0], fr[-fijas:]
    piece["beats"] = [{"t": x[:220], "img": ""} for x in new]
    piece["guion"] = new
    log(f"    ✂ Guion acortado: de {n} a {reglas.palabras(piece)} palabras")
    return True


def write_script(piece, user, key, log=print):
    """Guionista: reescribe la narración de un vídeo faceless como una explicación útil y concreta,
    frase a frase, con la duración que toca. Una llamada dedicada por vídeo da mucho mejor guion
    que pedir toda la semana de golpe."""
    story = piece.get("tipo") == "historia"
    nmin, nmax, wmin, wmax = (4, 6, 38, 65) if story else (5, 7, 42, reglas.MAX_PALABRAS)  # reels de 22 s como mucho: los más largos retienen bastante menos
    prod = producto(user) if piece.get("producto") else None
    marca = ((user.get("config") or {}).get("marca") or {})
    negocio = json.dumps({k: marca.get(k) for k in ("name", "about", "aud", "pillars", "tone") if marca.get(k)}, ensure_ascii=False)[:1500]
    borrador = " ".join(str(b.get("t", "")) for b in (piece.get("beats") or [])) or " ".join(piece.get("guion") or [])
    saber = saber_para(user, f"{piece.get('tema', '')} {piece.get('gancho', '')} {borrador}")
    base = f"""Eres guionista de vídeos cortos faceless (voz en off sobre imágenes) que consiguen muchas visitas porque ENSEÑAN algo de verdad. Escribe la narración de este vídeo en el idioma del borrador.

NEGOCIO: {negocio}
TEMA: {piece.get('tema', '')}
GANCHO PROPUESTO: {piece.get('gancho', '')}
BORRADOR (mejóralo, no lo copies): {borrador[:900]}
""" + (f"""
CONOCIMIENTO VERIFICADO DEL SECTOR (tu base técnica: el consejo tiene que salir de aquí, ser concreto y no contradecirlo nunca):
{saber}
""" if saber else "") + f"""
CÓMO TIENE QUE SER
0a. No menciones circuitos, curvas, coches ni pilotos concretos (nada de "en Eau Rouge"): el consejo vale para cualquier pista. Tampoco empieces nombrando el simulador ("En iRacing, haz esto…"): esos ganchos son los que menos retienen en esta cuenta. Solo vale dentro de un error con su coste ("En ACC, si haces X, pierdes Y").
0b. PROHIBIDO basarte en estas entradas, porque ya se han usado (un consejo no se repite nunca): {', '.join(dict.fromkeys(USED.get(user.get('id'), []) + entradas_recientes(user))) or 'ninguna todavía'}. Elige una entrada DISTINTA de todas ellas (si el tema solo tiene esas, cambia el tema y el gancho a otra entrada que no esté en la lista).\n0d. Explícalo al nivel del consejo («Nivel:» en el conocimiento): para principiantes, sencillo y sin jerga; para avanzados, sin explicar lo básico.\n0c. Habla SOLO del tema: no metas la frenada si el tema no es de frenada (por ejemplo, un vídeo de telemetría puede hablar del acelerador, del volante o de los sectores, no siempre de dónde frenas).
0. Si hay CONOCIMIENTO VERIFICADO: elige UNA entrada concreta que corresponda al TEMA. Si el tema no está cubierto o contradice el conocimiento, elige la entrada más cercana y cambia el tema y el gancho para que encajen. Todo lo técnico del vídeo sale de esa entrada (puedes explicarla con tus palabras y con ejemplos, nunca añadir afirmaciones técnicas nuevas).
1. UNA sola idea por vídeo, explicada de principio a fin: gancho → por qué pasa → qué hacer exactamente (pasos concretos que el espectador puede aplicar hoy) → qué nota cuando lo hace bien → cierre.
2. Entre {nmin} y {nmax} frases y entre {wmin} y {wmax} palabras en total. Cada frase de 6 a 14 palabras, una idea y UNA imagen posible por frase (algo que se pueda ver: una acción, un objeto, un lugar).
3. Primera frase: gancho que atrapa en un segundo, casi siempre el error que comete quien mira y lo que le cuesta ("Si haces X, estás perdiendo Y"). Sin saludar ni presentarte.
3b. RETENCIÓN (lo que más cuenta en Instagram es que lo vean entero): la segunda frase va directa al grano y promete lo que se va a ver ("y se arregla cambiando una sola cosa"), sin contexto ni introducción. Cada frase avanza: ninguna repite lo dicho con otras palabras. Deja la solución concreta para la segunda mitad, para que haya un motivo para quedarse.
4. Habla de tú, como un amigo que sabe del tema. Lenguaje llano; si usas un término técnico, lo explicas en la misma frase. Nada de frases vacías ("es muy importante", "marca la diferencia") ni relleno.
5. Nada de vender: ni precios, ni ofertas, ni "apúntate". """ + ("""ES UNA HISTORIA: solo la ven quienes YA siguen la cuenta, así que la última frase NO pide seguir la cuenta. Termina invitando a responder a la historia con algo concreto y fácil ("respóndeme con la curva donde más te pasa") o a mirar el último reel del perfil si trata el mismo tema.""" if story else """La última frase es corta, empieza por "Sígueme para" y da un motivo concreto que tenga que ver con este tema ("Sígueme para frenar mejor en cada curva"); nada de "para más consejos".""") + (f"""
5b. ESTE VÍDEO ES DE PRODUCTO: el consejo se enseña igual de bien, pero la PENÚLTIMA frase empieza por "{prod['nombre']}" y dice qué función CONCRETA de las que pone EL PRODUCTO te ayuda justo con este consejo (por ejemplo "{prod['nombre']} te dice en qué curva sueltas el freno de golpe"), sin exagerar ni prometer resultados. Elige, si encaja, una función del plan gratis; si la función es de pago, dilo ("en el plan PRO"). El consejo se entiende y se puede aplicar entero SIN la app: la app solo ayuda a verlo en tus propias vueltas. La ÚLTIMA frase es exactamente: "{prod['cta']}." (esto sustituye a la regla 5).""" if prod else "") + f"""
6. NO inventes cifras, porcentajes, tiempos, estudios, opiniones de usuarios, número de descargas, testimonios ni nombres, ni prometas regalos, guías o premios. Si no estás seguro de un número, explica la idea sin número ("un poco antes", "con menos fuerza").
6b. NO inventes funciones, apps, herramientas, IA ni servicios del negocio: del negocio solo puedes decir lo que pone en NEGOCIO. Si el tema o el borrador hablan de algo que NEGOCIO no menciona, reconviértelo en un consejo práctico del oficio sobre ese mismo asunto (qué hacer tú, paso a paso) sin atribuírselo al negocio.
6c. Español de España: tuteo, NUNCA voseo (prohibido "aplicás", "tenés", "podés", "sabés", "querés", "mirá"…), vocabulario peninsular (coche, no carro; neumático, no llanta; conducir, no manejar).
7. Sin emojis, hashtags, comillas ni @usuarios. Números pequeños con letra.
8. "cierre_bio": frase alternativa de cierre que menciona con naturalidad el enlace del perfil.
9. "caption": texto de la publicación, 2-3 frases cortas que resumen el consejo y terminan con una pregunta a la audiencia. Mismas reglas: sin cifras inventadas, sin vender, sin hashtags.

Responde SOLO con JSON: {{"entrada":"la entrada del conocimiento que explicas (o vacío)","tema":"tema final, corto","gancho":"gancho final (sin cifras)","frases":["…", …],"cierre_bio":"…","caption":"…"}}"""
    extra = ""
    for intento in range(4):
        try:
            j = writer_json(base + extra, key, log)
        except Exception as e:
            log(f"    ⚠ Guionista: {e}")
            return False
        fr = [re.sub(r"\s+", " ", str(x)).strip() for x in (j.get("frases") or []) if str(x).strip()]
        words = sum(len(x.split()) for x in fr)
        nums = [x for x in fr + [str(j.get("gancho") or "")] if re.search(r"\d", x) and not re.search(r"\d", saber or "x")]
        if saber:
            nums = [x for x in fr + [str(j.get("gancho") or "")] if any(n not in saber for n in re.findall(r"\d+(?:[.,]\d+)?", x))]
        if nums:
            extra = f"\n\nTu respuesta anterior tenía cifras que no están en el conocimiento ({nums[0][:80]}). Quita todas las cifras."
            continue
        vos = [w for x in fr for w in VOSEO.findall(x)]
        if vos:
            extra = f"\n\nTu respuesta anterior usaba voseo ({', '.join(sorted(set(vos))[:6])}). Reescríbela en español de España, con tuteo."
            continue
        if story and fr and SEGUIR.search(" ".join(fr[-2:])):
            extra = "\n\nTu respuesta anterior pedía seguir la cuenta, pero las historias solo las ven los seguidores. Cierra invitando a responder a la historia (regla 5)."
            continue
        _usadas = {_clave_entrada(e) for e in USED.get(user.get("id"), []) + entradas_recientes(user)}
        if j.get("entrada") and _clave_entrada(j["entrada"]) in _usadas and not extra.startswith("\n\nLa entrada"):
            extra = f"\n\nLa entrada «{str(j['entrada'])[:60]}» ya se usó hace poco (regla 0b). Elige otra entrada del conocimiento y reescribe el guion sobre ella."
            continue
        if prod and not any(prod["nombre"].lower() in x.lower() for x in fr[-3:]):
            extra = f"\n\nTu respuesta anterior no mencionaba {prod['nombre']} en la penúltima frase (regla 5b). Corrígelo."
            continue
        if prod and prod["cta"] and prod["cta"].lower()[:20] not in fr[-1].lower():
            fr.append(prod["cta"].rstrip(".") + ".")
        words = sum(len(x.split()) for x in fr)
        if not story:  # reglas de la cuenta: duración, gancho y cierre
            mal = reglas.fallos_guion({"tipo": "reel", "beats": [{"t": x} for x in fr]}, prod)
            if words > reglas.MAX_PALABRAS and not any("palabras" in m for m in mal):
                mal.append(f"{words} palabras (máximo {reglas.MAX_PALABRAS})")
            if mal and intento < 3:
                extra = "\n\nTu respuesta anterior no cumplía: " + "; ".join(mal) + ". Corrígelo sin cambiar el consejo."
                continue
        elif reglas.INVENTADO.search(" ".join(fr)) or reglas.PROMESA.search(" ".join(fr)):
            extra = "\n\nTu respuesta anterior afirmaba o prometía algo que no se puede demostrar ni cumplir. Quítalo."
            continue
        if nmin - 1 <= len(fr) <= nmax + 3 and words >= wmin - 8:
            bio = str(j.get("cierre_bio") or piece.get("cierre_bio") or "").strip()
            piece["beats"] = [{"t": de_voseo(x)[:220], "img": ""} for x in fr[:14]]
            piece["guion"] = [b["t"] for b in piece["beats"]]
            if bio:
                piece["cierre_bio"] = bio[:200]
            cap = de_voseo(str(j.get("caption") or "").strip())
            if len(cap) > 40:
                piece["caption"] = cap[:600]
            for k in ("tema", "gancho"):
                v = de_voseo(str(j.get(k) or "").strip())
                if 3 < len(v) < 120:
                    piece[k] = v
            if j.get("entrada"):
                log(f"    📚 Basado en: {str(j['entrada'])[:90]}")
                USED.setdefault(user.get("id"), []).append(str(j["entrada"]).split(":")[0][:60])
                guardar_entrada(user, j["entrada"])
                piece["entrada"] = str(j["entrada"]).split(":")[0].strip()[:60]
            piece["equipo"] = {"investiga": piece.get("entrada", "") if j.get("entrada") else ""}
            best_hook(piece, user, key, log, saber)
            previas = [b["t"] for b in piece["beats"]]
            review_script(piece, negocio, key, log, saber)
            reglas.cerrar(piece, prod, previas)  # si el revisor se ha llevado por delante el cierre, se repone
            if piece["beats"][0]["t"] != previas[0]:  # el revisor corrigió el gancho: la portada tiene que decir lo mismo
                piece["gancho"] = piece["beats"][0]["t"]
            if prod and not story:
                import confianza
                confianza.poner_frase(user, piece, prod)
            acortar(piece, prod, key, log)
            control_final(piece, prod, key, log, saber)
            mal = reglas.fallos_guion(piece, prod)
            if mal:
                log(f"    ⚠ El guion aún incumple: {'; '.join(mal)}")
            return True
        extra = f"\n\nTu respuesta anterior tenía {len(fr)} frases y {words} palabras: NO cumple. Escribe entre {nmin} y {nmax} frases y al menos {wmin} palabras."
    log("    ⚠ Guionista: no cumplió las reglas; se mantiene el original")
    for b in piece.get("beats") or []:
        b["t"] = de_voseo(b.get("t", ""))
    return False


CIRCUITOS = re.compile(r"\b(spa|francorchamps|monza|silverstone|n[uü]rburgring|nordschleife|suzuka|interlagos|imola|barcelona|montmel[oó]|jerez|aragon|le mans|daytona|sebring|bathurst|laguna seca|zandvoort|hungaroring|red bull ring|paul ricard|brands hatch|eau rouge)\b", re.I)
FILLER = re.compile(r"\b(mejora tu|mejorar tu|practica|practicar|anticipa|conduce con|sigue practicando|no te rindas|la clave del éxito|ganar? tiempo|el secreto)\b", re.I)


def _overlap(a, b):
    wa = {w for w in re.findall(r"\w{4,}", a.lower())}
    wb = {w for w in re.findall(r"\w{4,}", b.lower())}
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


def review_slides(piece, user, key, log=print):
    """Revisor experto de carruseles y posts: corrige lo falso, lo contradictorio o lo que no encaja con el tema."""
    es = piece.get("escenas") or []
    if not es:
        return False
    saber = saber_para(user, f"{piece.get('tema', '')} " + " ".join(f"{e.get('titulo', '')} {e.get('texto', '')}" for e in es), n=12, sin_usar=False)
    txt = "\n".join(f"{k + 1}. {e.get('titulo', '')} — {e.get('texto', '')}" for k, e in enumerate(es))
    prompt = f"""Eres un experto del sector que revisa un {'carrusel' if len(es) > 1 else 'post'} de Instagram antes de publicarlo.
TEMA: {piece.get('tema', '')}
DIAPOSITIVAS:
{txt}

CONOCIMIENTO VERIFICADO (la verdad):
{saber[:7000]}

Revisa CADA diapositiva y corrige solo lo que haga falta:
- Lo que sea falso o dudoso según el conocimiento, o que un experto vería mal.
- Título y texto que se contradicen (por ejemplo, el título dice "tarde" y el texto "antes").
- Diapositivas que no encajan con el TEMA (si el tema es el setup, no metas técnica de pilotaje).
- Promesas o cifras inventadas.
Mantén el mismo número de diapositivas, el mismo orden y el estilo (títulos de 2-6 palabras, textos de 8-20). Si una está bien, déjala igual. Español de España, tuteo.

Responde SOLO con JSON: {{"escenas":[{{"titulo":"…","texto":"…"}}],"cambios":["qué corregiste, muy breve"]}}"""
    try:
        j = writer_json(prompt, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Revisor de diapositivas: {e}")
        return False
    nuevas = [e for e in (j.get("escenas") or []) if isinstance(e, dict) and str(e.get("titulo", "")).strip()]
    if len(nuevas) != len(es):
        return False
    for e, n in zip(es, nuevas):
        e["titulo"] = de_voseo(str(n["titulo"]).strip())[:80]
        e["texto"] = de_voseo(str(n.get("texto", e.get("texto", ""))).strip())[:220]
    cambios = [str(c) for c in (j.get("cambios") or []) if str(c).strip()]
    log(f"    🔎 Revisor de diapositivas: {'; '.join(cambios)[:200] if cambios else 'sin cambios'}")
    return True


def write_slides(piece, user, key, log=print):
    """Redactor de carruseles y posts: diapositivas que enseñan una idea concreta, sacada del conocimiento verificado."""
    carr = piece.get("tipo") == "carrusel"
    nmin, nmax = (4, 7) if carr else (1, 1)
    prod = producto(user) if piece.get("producto") and carr else None
    marca = ((user.get("config") or {}).get("marca") or {})
    negocio = json.dumps({k: marca.get(k) for k in ("name", "about", "aud", "pillars", "tone") if marca.get(k)}, ensure_ascii=False)[:1500]
    old = [f"{e.get('titulo', '')}: {e.get('texto', '')}" for e in piece.get("escenas") or []]
    saber = saber_para(user, f"{piece.get('tema', '')} {piece.get('gancho', '')} " + " ".join(old))
    prompt = f"""Eres redactor de {'carruseles' if carr else 'posts de imagen'} de Instagram que la gente guarda porque ENSEÑAN algo útil.
NEGOCIO: {negocio}
TEMA: {piece.get('tema', '')}
GANCHO PROPUESTO: {piece.get('gancho', '')}
BORRADOR: {' | '.join(old)[:900]}
""" + (f"""
CONOCIMIENTO VERIFICADO DEL SECTOR (elige UNA entrada que encaje con el tema, o la más cercana cambiando el tema; todo lo técnico sale de ahí):
{saber}

PROHIBIDO basarte en estas entradas, porque ya se han usado (un consejo no se repite nunca): {', '.join(dict.fromkeys(USED.get(user.get('id'), []) + entradas_recientes(user))) or 'ninguna todavía'}.
""" if saber else "") + f"""
REGLAS
- Entre {nmin} y {nmax} {'diapositivas' if carr else 'bloques'}: cada una con "titulo" (2-6 palabras) y "texto" (8-20 palabras) que se pueda leer de un vistazo.
- {'PORTADA (la 1ª): una promesa o un error CONCRETO del tema ("El error que te hace bloquear en cada frenada"), nada de "el secreto", "trucos" o "ganar tiempo" a secas; su texto dice qué vas a aprender. CONTENIDO (de la 2ª a la penúltima): cada diapositiva enseña UNA cosa DISTINTA y concreta sacada del CONOCIMIENTO: qué pasa, por qué pasa, cómo se hace paso a paso, cómo notar si lo haces bien, el error típico y su arreglo. PROHIBIDO rellenar: nada de diapositivas que solo motivan o repiten otra con otras palabras ("mejora tu pilotaje", "conduce con antelación", "practica cada día", "anticipa cada movimiento"). Si el conocimiento no da para más, haz MENOS diapositivas. CIERRE (la última): resume la idea en una frase y pide guardar el post o comentar.' if carr else 'Un solo bloque con una idea clara, concreta y aplicable sacada del CONOCIMIENTO: el título dice el error o el consejo y el texto explica el cómo. Nada de frases vagas ("mejora tus tiempos", "pierdes valioso tiempo").'}
- Todo lo que dices tiene que ser CORRECTO según el CONOCIMIENTO; si algo no aparece ahí, no lo digas. Nada de exageraciones ("duplica", "triplica", "x2", "el truco definitivo") ni de decir qué hace la app o el producto del negocio si NEGOCIO no lo explica.
- Español de España, tuteo, sin voseo y sin palabras de Latinoamérica (di coche, no carro).
- Nada de cifras, tiempos, porcentajes, ofertas, testimonios ni funciones del negocio que no estén en NEGOCIO o en el CONOCIMIENTO.
- Sin emojis ni hashtags. No menciones circuitos, curvas, coches ni pilotos concretos (sí puedes nombrar el simulador si el consejo vale tal cual en él).
- "caption": 2-3 frases que resumen ESTE MISMO consejo (no otro tema) y acaban con una pregunta.""" + (f"""
- ESTE CARRUSEL ES DE PRODUCTO: la ÚLTIMA diapositiva (en vez del cierre normal) tiene "titulo": "Con {prod['nombre']} lo ves" (o parecido, 2-6 palabras) y "texto": qué función CONCRETA de las que pone EL PRODUCTO te ayuda justo con este consejo, terminando con "{prod['cta']}". Sin exagerar ni prometer resultados.""" if prod else "") + """

Responde SOLO con JSON: {"entrada":"la entrada del conocimiento que explicas","tema":"…","gancho":"…","escenas":[{"titulo":"…","texto":"…"}],"caption":"…"}"""
    for _ in range(4):
        try:
            j = writer_json(prompt, key, log)
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Redactor: {e}")
            return False
        es = [{"titulo": de_voseo(str(x.get("titulo", "")).strip())[:60], "texto": de_voseo(str(x.get("texto", "")).strip())[:200]}
              for x in (j.get("escenas") or []) if isinstance(x, dict) and str(x.get("titulo", "")).strip()]
        txt = " ".join(e["titulo"] + " " + e["texto"] for e in es) + " " + str(j.get("gancho", ""))
        bad = [n for n in re.findall(r"\d+(?:[.,]\d+)?", txt) if n not in (saber or "")]
        relleno = [e["titulo"] for e in es[1:-1] if FILLER.search(e["titulo"] + " " + e["texto"]) and not re.search(r"\b(porque|si |cuando|para que)\b", e["texto"], re.I)]
        dup = [es[k]["titulo"] for k in range(1, len(es)) for m in range(k) if _overlap(es[k]["titulo"] + " " + es[k]["texto"], es[m]["titulo"] + " " + es[m]["texto"]) > 0.6]
        hype = [e["titulo"] for e in es if re.search(r"\b(duplica|triplica|multiplica|x2|definitiv)", e["titulo"] + " " + e["texto"], re.I)]
        hype += [e["titulo"] for e in es if CIRCUITOS.search(e["titulo"] + " " + e["texto"] + " " + str(j.get("tema", "")))]
        relleno += hype
        relleno += [e["titulo"] for e in es if reglas.INVENTADO.search(e["titulo"] + " " + e["texto"]) or reglas.PROMESA.search(e["titulo"] + " " + e["texto"])]
        _usadas = {_clave_entrada(e) for e in USED.get(user.get("id"), []) + entradas_recientes(user)}
        if saber and j.get("entrada") and _clave_entrada(j["entrada"]) in _usadas:
            prompt += f"\n\nLa entrada «{str(j['entrada'])[:60]}» ya se usó: un consejo no se repite nunca. Elige otra entrada que no esté en la lista de prohibidas."
            continue
        if nmin <= len(es) <= nmax + 1 and not bad and not relleno and not dup:
            if j.get("entrada"):
                log(f"    📚 Basado en: {str(j['entrada'])[:90]}")
                USED.setdefault(user.get("id"), []).append(str(j["entrada"]).split(":")[0][:60])
                guardar_entrada(user, j["entrada"])
            prev = piece.get("escenas") or []
            piece["escenas"] = [{**(prev[k] if k < len(prev) else {}), **e} for k, e in enumerate(es[:nmax])]
            review_slides(piece, user, key, log)
            if prod:  # la última diapositiva lleva una captura real de la app, no una imagen inventada
                last = piece["escenas"][-1]
                if prod["nombre"].lower() not in (last.get("titulo", "") + last.get("texto", "")).lower():
                    piece["escenas"].append({"titulo": f"Con {prod['nombre']} lo ves", "texto": prod["cta"]})
                    last = piece["escenas"][-1]
                last["captura"] = captura_para(prod, last.get("texto", "") + " " + piece.get("tema", ""))
            for k in ("tema", "gancho"):
                v = de_voseo(str(j.get(k) or "").strip())
                if 3 < len(v) < 120:
                    piece[k] = v
            cap = de_voseo(str(j.get("caption") or "").strip())
            if len(cap) > 40:
                piece["caption"] = cap[:600]
            return True
        why = (f"cifras inventadas: {', '.join(bad[:4])}" if bad else f"diapositivas de relleno: {', '.join(relleno[:3])}" if relleno
               else f"diapositivas repetidas: {', '.join(dup[:3])}" if dup else f"{len(es)} diapositivas")
        prompt += f"\n\nTu respuesta anterior no cumplía ({why}; recuerda: ni circuitos concretos ni exageraciones). Corrígelo."
    log("    ⚠ Redactor: no cumplió las reglas; se mantiene el borrador")
    return False


HASH_BAN = {"linkenbio", "linkinbio", "viral", "fyp", "foryou", "parati", "reels", "reel", "instagood", "instagram", "explore", "explorepage", "trending", "follow", "like4like"}


def hashtag_pool(user):
    """Hashtags buenos y conocidos del sector (banco de conocimiento, «hashtags:»)."""
    marca = ((user.get("config") or {}).get("marca") or {})
    hay = " ".join(str(marca.get(k, "")) for k in ("name", "about", "aud", "pillars", "tone")).lower()
    pool = []
    for f in sorted(KNOW_DIR.glob("*.md")):
        txt = f.read_text(encoding="utf-8")
        m = re.search(r"claves:\s*\[(.*?)\]", txt)
        claves = [c.strip().lower() for c in (m.group(1).split(",") if m else []) if c.strip()]
        if not any(c and c in hay for c in claves):
            continue
        m2 = re.search(r"^hashtags:\s*\n((?:\s*-\s*\".*\"\s*\n)+)", txt.split("\n---", 1)[0] + "\n", re.M)
        if m2:
            for line in re.findall(r'"(.*?)"', m2.group(1)):
                pool += [w.lower() for w in line.split() if w.strip()]
    return pool


def _tags(raw, marca_name, pool=None):
    out = []
    for h in re.findall(r"#?([A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9_]{3,30})", str(raw or "")):
        t = h.lower()
        if t in HASH_BAN or t in out or t.isdigit():
            continue
        out.append(t)
    if pool:  # solo hashtags conocidos del sector (nada de inventos como #assettoemplace); si faltan, los generales
        ok = [t for t in out if t in pool]
        for t in pool[:2]:
            if len(ok) >= 3:
                break
            if t not in ok:
                ok.append(t)
        out = ok
    brand = re.sub(r"[^a-z0-9ñ]", "", str(marca_name or "").lower())
    if brand and 3 <= len(brand) <= 25:
        out = [t for t in out if t != brand][:4] + [brand]
    return " ".join("#" + t for t in out[:5])


def fix_puntuacion(t):
    """Signos de apertura del español que los modelos se comen: «Llueve y pierdes el control?» → «¿Llueve y…?»."""
    out = []
    for line in str(t or "").split("\n"):
        for close, open_ in (("?", "¿"), ("!", "¡")):
            parts = re.split(r"(\{}+)".format(close), line)
            fixed, prev_end = "", 0
            for k in range(0, len(parts) - 1, 2):
                seg = parts[k]
                if open_ not in seg:
                    m = re.search(r"^(.*(?:[.:;…?!]|→)\s+|\s*(?:→|-|•)?\s*)(.*)$", seg)
                    head, body = (m.group(1), m.group(2)) if m else ("", seg)
                    if body and body[0].isalnum():
                        seg = head + open_ + body
                fixed += seg + parts[k + 1]
            line = fixed + (parts[-1] if len(parts) % 2 else "")
        out.append(line)
    return "\n".join(out)


def _prod_line_ok(cita, prod):
    """La frase del producto tiene que salir de una línea real de EL PRODUCTO (no inventar funciones)."""
    if not prod or not cita:
        return False
    w = set(re.findall(r"\w{4,}", str(cita).lower()))
    if len(w) < 3:
        return False
    for line in re.split(r"\n|(?<=[.;:])\s", prod.get("texto", "")):
        lw = set(re.findall(r"\w{4,}", line.lower()))
        if lw and len(w & lw) / len(w) >= 0.6:
            return True
    return False


def review_caption(cap, contenido, prod, saber, key, log=print):
    """Segundo par de ojos: busca afirmaciones falsas, dudosas, que no dice la publicación o que no hace el producto."""
    prompt = f"""Eres un experto exigente del sector y revisas el pie de foto de una publicación de Instagram antes de publicarla.
PIE DE FOTO:
{cap}

LO QUE DICE LA PUBLICACIÓN: {contenido[:1500]}
{("LO ÚNICO QUE HACE EL PRODUCTO: " + prod["texto"][:4500]) if prod else ""}
CONOCIMIENTO VERIFICADO DEL SECTOR:
{(saber or "")[:5000]}

Marca como fallo SOLO lo que sea de verdad un problema:
- Un consejo técnico falso, dudoso o mal explicado según el conocimiento (o que un experto vería mal).
- Algo que no dice la publicación (el pie solo resume, no añade consejos nuevos).
- Una función o promesa del producto que no está en LO ÚNICO QUE HACE EL PRODUCTO.
- Frases sin sentido, mal escritas o que se contradicen.
Responde SOLO con JSON: {{"ok":true,"fallos":["…"]}}"""
    try:
        j = writer_json(prompt, key, log)
        return bool(j.get("ok")) and not j.get("fallos"), [str(x) for x in (j.get("fallos") or [])][:4]
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ Revisor del pie: {e}")
        return True, []


def write_caption(piece, user, key, log=print):
    """Pie de foto que funciona por sí solo: primera línea que engancha (con las palabras que alguien buscaría),
    el consejo resumido (sirve aunque no veas la publicación), una pregunta o acción concreta para comentar o guardar
    y 3-5 hashtags relevantes. Un revisor comprueba que no haya nada falso ni funciones del producto inventadas."""
    if piece.get("tipo") == "historia":
        return False
    prod = producto(user) if piece.get("producto") else None
    pool = hashtag_pool(user)
    cta_regla = (f'penúltima línea: qué hace {prod["nombre"]} justo para este problema, en una frase y basada en UNA línea concreta de EL PRODUCTO (cópiala en "cita_producto"); última línea, exactamente: "{prod["cta"]}".'
                 if prod else 'última línea: UNA invitación concreta y fácil de cumplir relacionada con el tema: una pregunta cerrada para comentar ("¿Tú frenas en recto o ya girando?"), comentar una palabra, o guardarlo para la próxima sesión. Nada de "link en la bio" ni "sígueme para más".')
    marca = ((user.get("config") or {}).get("marca") or {})
    negocio = json.dumps({k: marca.get(k) for k in ("name", "about", "aud", "tone") if marca.get(k)}, ensure_ascii=False)[:900]
    if piece.get("beats"):
        contenido = " ".join(str(b.get("t", "")) for b in piece["beats"])
    else:
        contenido = " | ".join(f"{e.get('titulo', '')}: {e.get('texto', '')}" for e in piece.get("escenas") or [])
    saber = saber_para(user, f"{piece.get('tema', '')} {contenido}", n=12, sin_usar=False)
    formato = {"reel": "un reel", "carrusel": "un carrusel", "post": "un post de imagen"}.get(piece.get("tipo"), "una publicación")
    gancho = str(piece.get("gancho") or "").strip()
    prompt = f"""Escribe el pie de foto (caption) de Instagram para {formato}.
NEGOCIO: {negocio}
TEMA: {piece.get('tema', '')}
{("GANCHO DEL VÍDEO (lo primero que se oye; NO lo repitas igual en la línea 1): " + gancho) if gancho else ""}
LO QUE DICE LA PUBLICACIÓN: {contenido[:1500]}
{("EL PRODUCTO (lo único que puedes decir de él): " + prod["texto"][:4500]) if prod else ""}

ESTRUCTURA (con saltos de línea)
1. Línea 1 (40-90 caracteres): lo único que se ve antes de «más», así que tiene que hacer pulsar. Nombra el problema o el resultado con las palabras que alguien buscaría en Instagram (la maniobra, la parte del coche, el simulador si lo hay). Ejemplos de forma: "Si bloqueas al frenar, el fallo está en cómo sueltas el pedal" · "Subviraje en curvas lentas: casi siempre es la entrada". No empieces con "¿Sabías que", "Descubre", "En este vídeo" ni "Aprende".
2. Línea en blanco y, en 2-4 líneas que empiecen por "→", el consejo resumido para que sirva aunque no vean la publicación: qué hacer y por qué, en frases cortas y concretas. Solo lo que dice la publicación.
3. Línea en blanco y {cta_regla}

REGLAS
- Español de España correcto, con signos de apertura (¿ ¡), tuteo y sin voseo. Como mucho 1 emoji en todo el texto.
- Nada de cifras que no estén en la publicación, exageraciones ("duplica", "x2", "el truco definitivo") ni promesas.
- "hashtags": de 3 a 5, en minúsculas y sin tildes, relevantes para este tema (uno general del sector y el resto concretos del tema). Nada de #viral, #reels, #linkenbio, #app ni parecidos.{(" Elígelos SOLO de esta lista (si la publicación nombra un simulador, incluye el suyo): " + " ".join("#" + t for t in pool)) if pool else ""}

Responde SOLO con JSON: {{"caption":"…","hashtags":"#… #… #…"{', "cita_producto":"la línea de EL PRODUCTO en que te basas, copiada"' if prod else ''}}}"""
    for intento in range(3):
        try:
            j = writer_json(prompt, key, log)
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Caption: {e}")
            return False
        cap = fix_puntuacion(de_voseo(str(j.get("caption") or "").strip()))
        cap = re.sub(r"[ \t]+\n", "\n", cap)
        cap = re.sub(r"\n{3,}", "\n\n", cap)
        bad = [n for n in re.findall(r"\d+(?:[.,]\d+)?", cap) if n not in contenido and n not in (saber or "")]
        first = cap.split("\n", 1)[0]
        motivos = []
        if bad:
            motivos.append(f"cifras inventadas: {', '.join(bad[:3])}")
        if not (60 <= len(cap) <= 900) or len(first) > 110:
            motivos.append("la línea 1 es demasiado larga o el texto no tiene la longitud pedida")
        if re.match(r"(¿)?(sabías que|descubre|en este vídeo|aprende)", first, re.I):
            motivos.append("la línea 1 empieza con una fórmula prohibida")
        if gancho and _overlap(first, gancho) > 0.8:
            motivos.append("la línea 1 repite el gancho del vídeo")
        if reglas.INVENTADO.search(cap) or reglas.PROMESA.search(cap):
            motivos.append("afirma o promete algo que no se puede demostrar ni cumplir")
        if not prod and re.search(r"link en (la )?bio|sígueme para", cap, re.I):
            motivos.append("llamada a la acción prohibida")
        if prod and not _prod_line_ok(j.get("cita_producto"), prod):
            motivos.append("la frase del producto no sale de una línea real de EL PRODUCTO")
        if not motivos:
            ok, fallos = review_caption(cap, contenido, prod, saber, key, log)
            if not ok and fallos and intento < 2:
                motivos.extend(fallos)
        if not motivos or intento == 2 and not bad and not any("producto" in m or "demostrar" in m for m in motivos) and 60 <= len(cap) <= 900:
            if prod:  # una duda resuelta, con un texto comprobado en la web del producto
                import confianza
                if piece.get("beats"):
                    cap = confianza.frase_en_pie(user, cap, piece.get("tema"), prod)
                extra_c = confianza.linea(user, sum(map(ord, str(piece.get("tema", "")))))
                if extra_c:
                    cap += "\n" + extra_c
            piece["caption"] = cap
            tags = _tags(j.get("hashtags"), marca.get("name") or (prod or {}).get("nombre") or (producto(user) or {}).get("nombre"), pool)
            if tags:
                piece["hashtags"] = tags
            log(f"    🏷 Caption: «{first[:70]}» · {piece.get('hashtags', '')}" + (" (revisado)" if intento else ""))
            return True
        log(f"    ↻ Caption: {'; '.join(motivos)[:160]}")
        prompt += "\n\nTu respuesta anterior tenía estos problemas: " + "; ".join(motivos) + ". Corrígelos sin cambiar lo que estaba bien."
    log("    ⚠ Caption: no cumplió las reglas; se mantiene el anterior")
    piece["hashtags"] = _tags(piece.get("hashtags"), marca.get("name") or (producto(user) or {}).get("nombre"), pool) or piece.get("hashtags", "")
    return False


def beats_of(piece):
    """Momentos de una pieza que no es faceless (gancho, escenas, cierre), para dirigir sus imágenes."""
    out = [{"t": piece.get("gancho", ""), "img": piece.get("visual", "")}]
    for e in piece.get("escenas") or []:
        out.append({"t": f"{e.get('titulo', '')}. {e.get('texto', '')}".strip(". "), "img": e.get("visual", "")})
    return [b for b in out if b["t"]]


SHOTS = [
    "plano general que sitúa: la persona y el lugar completos (solo este uno en todo el vídeo)",
    "primerísimo plano de detalle del objeto o pieza exacta de la que se habla",
    "primer plano de las manos haciendo la acción",
    "plano medio de la persona de frente, con la cara y la expresión que pide la frase",
    "vista por encima del hombro hacia la pantalla o lo que mira la persona",
    "primer plano de los pies o de otra parte del cuerpo haciendo la acción",
    "plano cenital o lateral cercano del equipo en uso",
]


def shot_rules(user):
    """Planos obligados por el contenido de la frase (del banco de conocimiento del sector, «planos:»).
    Devuelve [(regex, plano en inglés)]: si la frase habla de los pedales, se ven los pies; del volante, las manos…"""
    marca = ((user.get("config") or {}).get("marca") or {})
    hay = " ".join(str(marca.get(k, "")) for k in ("name", "about", "aud", "pillars", "tone")).lower()
    out = []
    for f in sorted(KNOW_DIR.glob("*.md")):
        txt = f.read_text(encoding="utf-8")
        m = re.search(r"claves:\s*\[(.*?)\]", txt)
        claves = [c.strip().lower() for c in (m.group(1).split(",") if m else []) if c.strip()]
        if not any(c and c in hay for c in claves):
            continue
        for line in re.findall(r'^\s*-\s*"(.+?=>.+?)"\s*$', txt.split("\n---", 1)[0], re.M):
            keys, shot = line.split("=>", 1)
            out.append((re.compile(r"\b(" + keys.strip() + r")", re.I), shot.strip()))
    return out


def shot_for(text, rules):
    """El plano que pide la frase: la primera regla (en orden de prioridad del banco) cuya palabra clave aparece."""
    for rx, shot in rules:
        if rx.search(text):
            return shot
    return ""


def _subject(shot):
    """Lo esencial de un plano obligado (por ejemplo "feet on the pedals"), para comprobar que la imagen lo respeta."""
    m = re.search(r"(?:of|showing)\s+(?:the\s+)?(?:driver's\s+)?(.+?)(?:\s+(?:of|in|from|at)\s|,|$)", shot.lower())
    return (m.group(1) if m else shot.lower())[:30]


def art_direct(piece, user, key, log=print, beats=None):
    """Director de arte: convierte cada frase hablada de un vídeo faceless en una imagen concreta,
    fotografiable y anclada al mundo del negocio, para que lo que se ve sea lo que se dice."""
    beats = beats if beats is not None else (piece.get("beats") or [])
    if len(beats) < 2:
        return False
    marca = ((user.get("config") or {}).get("marca") or {})
    negocio = json.dumps({k: marca.get(k) for k in ("name", "about", "aud", "pillars") if marca.get(k)}, ensure_ascii=False)[:1200]
    # variedad de planos, como un vídeo editado de verdad: casi todo cerca y como mucho un plano general
    close = SHOTS[1:]
    order = [0, 2, 3, 1, 4, 5]  # detalle, manos, cara, pantalla, pies, cenital
    plan = [close[order[i % len(order)]] for i in range(len(beats))]
    if len(beats) > 3:
        plan[0] = SHOTS[0]
    rules = shot_rules(user)
    forced = [shot_for(str(b.get("t", "")), rules) for b in beats]
    # si el mismo plano obligado se repite, se mantiene el sujeto (lo que se habla) pero cambia el ángulo o el momento
    ANGULOS = ["", "side view, ", "low angle, ", "top-down view, ", "wide close-up, "]
    vistos = {}
    for k, f in enumerate(forced):
        if f:
            n = vistos.get(f, 0)
            vistos[f] = n + 1
            if n:
                forced[k] = ANGULOS[n % len(ANGULOS)] + f
    frases = "\n".join(f"{i + 1}. [PLANO {'OBLIGATORIO' if forced[i] else 'SUGERIDO'}: {forced[i] or plan[i]}] {b.get('t', '')}" for i, b in enumerate(beats))
    prompt = f"""Eres director de arte de vídeos cortos faceless (todo con imágenes generadas por IA). Para cada frase hablada eliges UNA imagen que la ilustre de forma que cualquiera entienda la relación al instante.

NEGOCIO: {negocio}
TEMA DEL VÍDEO: {piece.get('tema', '')}

FRASES (en orden):
{frases}

REGLAS
0. Cada frase trae un PLANO. Si es OBLIGATORIO, la imagen empieza EXACTAMENTE por ese plano (cópialo en inglés tal cual, con su ángulo) y luego dices qué se ve en ese momento, según la frase: si la frase habla de un error, que se vea en el cuerpo o el gesto (el pie soltando de golpe, las manos girando bruscamente, la cara de fastidio); si habla de la solución, el gesto bien hecho. NUNCA pidas que el coche del juego derrape, trompee, gire sobre sí mismo o se salga: las IAs de vídeo lo pintan mal (el coche da vueltas raras o mira al revés). En la pantalla del juego, siempre vista desde dentro del coche, avanzando suave hacia delante (por ejemplo "…, slowly easing off the brake pedal while turning in"). Si es SUGERIDO, sirve para que el vídeo cambie de plano en cada frase. Lo primero es que la imagen muestre LO QUE DICE LA FRASE (si habla de girar el volante, manos en el volante; de frenar, el pie en el freno; de ver la curva, la pantalla). Si el plano sugerido no encaja, elige otro de cerca que sí encaje, sin repetir el plano de la frase anterior y sin más planos generales. Si la frase describe un error, muestra el error; si describe la solución, muestra la solución hecha bien.
1. "mundo": en INGLÉS y en MÁXIMO 18 palabras, el escenario concreto y reconocible de este negocio que aparece en TODAS las imágenes, diciendo SIEMPRE en qué SALA o LUGAR está y con qué NO debe confundirse (por ejemplo, para simracing: "aluminium sim racing rig with bucket seat, steering wheel and pedals inside a bright home gaming room, a big monitor showing a racing game, not a real car interior"; para una tienda de deporte: "sports store with football boots and jerseys on display"; para un hotel: "bright seaside boutique hotel in Mallorca"). Si la imagen pudiera parecer otra cosa genérica (un coche real, una tienda cualquiera), el "mundo" debe dejar claro la diferencia.
2. Cada "img": en INGLÉS sencillo, máximo 28 palabras, EMPEZANDO por el tipo de plano en inglés ("extreme close-up of…", "close-up of hands…", "medium shot of…", "over-the-shoulder view of…") y luego qué se ve y qué está haciendo quién, con el SUJETO principal que se vea grande, nítido y de frente. Una sola idea por imagen. Debe mostrar literalmente la acción u objeto de la frase dentro del "mundo".
2b. PROHIBIDO lo genérico: nada de "a car", "a sports car on a road", "a person smiling", "a city", paisajes ni planos de recurso que valdrían para cualquier vídeo. Cada imagen tiene que contener algo que SOLO tiene sentido con esa frase y con este negocio: la persona del vídeo haciendo esa acción concreta con el equipo o el producto del negocio, el objeto exacto del que se habla en primer plano, o la pantalla/el lugar exacto. Si una imagen podría ilustrar otra frase del vídeo, cámbiala.
3. Si la frase es abstracta o técnica (datos, ajustes, una sensación, un consejo), tradúcela a algo fotografiable: un objeto o una pantalla con gráficos de colores sin texto legible, una mano haciendo la acción, una cara con la emoción, un antes/después visible. Nunca dejes conceptos sin cuerpo como "pressure" o "balance" sin un objeto que los muestre.
4. Sin texto, letras, números ni logos en la imagen: las pantallas solo muestran imagen del juego o gráficos de colores, NUNCA webs, perfiles, menús ni apps con texto. Para frases de cierre ("sígueme", "enlace del perfil") muestra a la persona sonriendo a cámara o un gesto, no una pantalla. Sin famosos. Las personas son anónimas y consistentes (misma persona en todo el vídeo).
5. "estilo": en INGLÉS, la misma fotografía para todo el vídeo: luz brillante y nítida, colores vivos, nada de desenfoques ni oscuridad.

7. "evitar": en INGLÉS, máximo 10 palabras, con qué se podría confundir la imagen y no debe parecerse (por ejemplo "not a real car interior, no dashboard").
6. "persona": en INGLÉS, máximo 12 palabras, cómo es la persona del vídeo (edad aproximada, pelo, ropa), para que sea siempre la misma.

Responde SOLO con JSON: {{"mundo":"…","persona":"…","evitar":"…","estilo":"…","imgs":["…", …]}} con exactamente {len(beats)} elementos en "imgs"."""
    try:
        j = writer_json(prompt, key, log)
    except Exception as e:
        log(f"    ⚠ Director de arte: {e}")
        return False
    imgs = [str(x).strip() for x in (j.get("imgs") or []) if str(x).strip()]
    if len(imgs) < len(beats):
        log(f"    ⚠ Director de arte: devolvió {len(imgs)} de {len(beats)} imágenes; se mantienen las originales")
        return False
    malas = [k for k in range(len(beats)) if forced[k] and _subject(forced[k]) not in imgs[k].lower()]
    if malas:  # una segunda oportunidad, diciéndole exactamente qué imágenes no respetan su plano
        try:
            j2 = writer_json(prompt + "\n\nEn tu respuesta anterior, las imágenes " + ", ".join(str(k + 1) for k in malas)
                             + " NO empezaban por su PLANO OBLIGATORIO. Rehaz la lista completa respetándolos.", key, log)
            imgs2 = [str(x).strip() for x in (j2.get("imgs") or []) if str(x).strip()]
            if len(imgs2) >= len(beats) and sum(1 for k in range(len(beats)) if forced[k] and _subject(forced[k]) not in imgs2[k].lower()) < len(malas):
                j, imgs = {**j, **{k2: v for k2, v in j2.items() if v}}, imgs2
        except Exception:  # noqa: BLE001
            pass
    mundo = str(user.get("escenario_veo") or j.get("mundo") or "").strip()[:300]  # escenario fijo de la marca, si lo tiene
    persona = str(user.get("persona_veo") or j.get("persona") or "").strip()[:110]  # presentador fijo de la marca, si lo tiene
    piece["persona"] = persona
    if user.get("estilo_visual"):
        piece["estilo"] = user["estilo_visual"]  # p. ej. "animado": los clips salen en dibujo 3D como Kerbo
    mundo_no = str(j.get("evitar") or "").strip()[:160]
    for k, (b, im) in enumerate(zip(beats, imgs)):
        if forced[k] and _subject(forced[k]) not in im.lower():
            log(f"    ↺ Plano corregido en la frase {k + 1}: debía ser «{forced[k][:50]}…»")
            im = forced[k]  # sin el resto: mejor un plano sencillo y correcto que uno que mezcle cosas que no van
        # el plano y el sujeto primero (si el escenario va delante, todas salen como plano general); el escenario después
        detalle = re.search(r"\b(close-up|extreme close-up|macro)\b", im, re.I) and re.search(r"\b(feet|foot|hands?|pedals?|wheel|fingers?)\b", im, re.I)
        if detalle:
            # primer plano de pies o manos: nada de describir a la persona ni la sala entera (si no, la IA pinta un retrato
            # y la sala, y el detalle del que se habla desaparece)
            b["img"] = (im.rstrip(".") + ". Tight framing: only that detail fills the image, no face, no monitor, no room"
                        + (". " + mundo_no if mundo_no else ""))[:800]
            continue
        who = ("; the person is " + persona) if persona and re.search(r"\b(person|man|woman|gamer|driver|he|she|his|her|face|racer|player)\b", im, re.I) else ""
        b["img"] = (im.rstrip(".") + who + (". Setting: " + mundo if mundo else "") + (". " + mundo_no if mundo_no else ""))[:800]
    if j.get("estilo"):
        piece["estilo_visual"] = str(j["estilo"])[:200]
    return True


def _entradas_banco(user):
    return [t for t in re.findall(r"^- ([^:\n]{4,80}):", knowledge_for(user, cap=None), re.M) if t[:3].upper() == t[:3]]


def ampliar_conocimiento(user, key, log=print, minimo=30, nuevas=15):
    """Los consejos no se repiten nunca, así que el banco tiene que crecer: cuando quedan menos de `minimo` entradas
    sin usar, un experto propone `nuevas` consejos distintos de los que ya hay y otro los revisa uno a uno; solo se
    guardan los que el revisor da por correctos y seguros."""
    usadas = {_clave_entrada(e) for e in entradas_recientes(user)}
    todas = _entradas_banco(user)
    libres = [t for t in todas if _clave_entrada(t) not in usadas]
    if len(libres) >= minimo or not todas:
        return 0
    marca = ((user.get("config") or {}).get("marca") or {})
    hay = " ".join(str(marca.get(k, "")) for k in ("name", "about", "aud", "pillars", "tone")).lower()
    dest = None
    for f in sorted(KNOW_DIR.glob("*.md")):
        m = re.search(r"claves:\s*\[(.*?)\]", f.read_text(encoding="utf-8"))
        if m and any(c.strip().lower() and c.strip().lower() in hay for c in m.group(1).split(",")):
            dest = f
            break
    if not dest:
        return 0
    log(f"  📚 Quedan {len(libres)} consejos sin usar: amplío el banco de conocimiento")
    prompt = f"""Eres un experto del sector de este negocio y escribes el banco de consejos verificados del que salen sus vídeos.
NEGOCIO: {hay[:800]}
CONSEJOS QUE YA EXISTEN (no repitas ninguno, ni con otras palabras ni con otro enfoque del mismo detalle):
{chr(10).join('- ' + t for t in todas)}

Escribe {nuevas + 5} consejos NUEVOS, concretos y aplicables, repartidos entre temas distintos (técnica, configuración del equipo, ajustes, carrera, aprendizaje…) y entre niveles: un tercio para principiantes, un tercio para nivel intermedio y un tercio para avanzados. Termina el texto de cada uno con «Nivel: principiante», «Nivel: intermedio» o «Nivel: avanzado».
Reglas: solo cosas ampliamente aceptadas por guías y entrenadores reconocidos del sector, nada dudoso ni de opinión; cada consejo dice qué pasa, por qué y qué hacer, y si es útil el error común; sin cifras salvo las que todo el sector da por buenas; sin marcas comerciales, circuitos ni pilotos concretos; español de España.
Responde SOLO con JSON: {{"consejos":[{{"titulo":"TÍTULO EN MAYÚSCULAS","texto":"una o dos frases"}}]}}"""
    try:
        j = writer_json(prompt, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ No se pudo ampliar el conocimiento: {e}")
        return 0
    hechos = {_clave_entrada(t) for t in todas}
    cands = []
    for c in j.get("consejos") or []:
        t, x = str(c.get("titulo", "")).strip().upper()[:70], re.sub(r"\s+", " ", str(c.get("texto", ""))).strip()[:400]
        if len(t) > 3 and len(x) > 30 and ":" not in t and _clave_entrada(t) not in hechos:
            cands.append((t, x))
            hechos.add(_clave_entrada(t))
    if not cands:
        return 0
    rev = f"""Eres un revisor muy exigente del sector de este negocio ({hay[:300]}). Para cada consejo, decide si es CORRECTO, seguro y aceptado por los expertos tal y como está escrito.
Si tiene cualquier error, exageración, cifra dudosa o depende de opiniones, recházalo. Si es correcto pero se puede decir mejor sin cambiar su sentido, da el texto corregido.
{chr(10).join(f'{i}. {t}: {x}' for i, (t, x) in enumerate(cands))}
Responde SOLO con JSON: {{"revision":[{{"n":0,"ok":true,"texto":"texto final (o vacío si se rechaza)","por_que":"breve"}}]}}"""
    try:
        r = writer_json(rev, key, log)
    except Exception as e:  # noqa: BLE001
        log(f"    ⚠ No se pudo revisar el conocimiento nuevo: {e}")
        return 0
    ok = []
    for v in r.get("revision") or []:
        try:
            i = int(v.get("n"))
        except Exception:  # noqa: BLE001
            continue
        if v.get("ok") is True and 0 <= i < len(cands):
            texto = re.sub(r"\s+", " ", str(v.get("texto") or cands[i][1])).strip()[:400]
            ok.append(f"- {cands[i][0]}: {texto}")
    ok = ok[:nuevas]
    if ok:
        with dest.open("a", encoding="utf-8") as fh:
            fh.write(f"\n\n# Ampliado automáticamente ({datetime.now().date().isoformat()}, revisado por un segundo experto)\n" + "\n".join(ok) + "\n")
        log(f"    📚 {len(ok)} consejo(s) nuevos en {dest.name} ({len(cands) - len(ok)} rechazados por el revisor)")
    return len(ok)
