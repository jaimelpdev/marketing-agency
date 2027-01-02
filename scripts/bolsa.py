"""Bolsa de vídeos (modo «Veo obligatorio»).

La estrategia ya no ata cada vídeo a un día: escribe guiones de reels e historias y los mete en la bolsa.
Cada día se generan en Google Flow los clips que dé el cupo gratis (acumulando para los días siguientes).
Cuando un guion tiene todos sus clips, la agencia lo monta. En cada hueco de vídeo del calendario se publica
el mejor vídeo ya montado de ese tipo; si no hay ninguno listo, ese hueco no se publica."""
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

MAX_EDAD_DIAS = 21  # los clips se guardan 30 días en el servidor
MAX_PEND = 15


def _paths(uid):
    import daily
    udir = daily.CONTENT / "users" / uid
    return udir, udir / "bolsa.json"


def load(uid):
    import daily
    return daily.load_json(_paths(uid)[1], [])


def save(uid, bolsa):
    import daily
    daily.save_json(_paths(uid)[1], bolsa)


def final_app(user, captura, out):
    """El final de un reel de producto: captura real de la app y, si sigue siendo verdad, el rótulo que quita dudas."""
    import confianza
    import veo
    return {"clip": veo.image_clip(captura["url"], out), "t": captura["t"], "sello": confianza.sello(user), "fijo": True}


def incumple(b):
    """Lo que un guion de la bolsa incumple de las reglas de la cuenta (vacío = bien)."""
    import reglas
    if b.get("tipo") != "reel":
        return []
    v = b.get("veo") or {}
    cap = (v.get("captura") or {}).get("t", "")
    texto = " ".join([c.get("t", "") for c in v.get("clips") or []] + [cap])
    out = []
    n = len(texto.split())
    if n > reglas.TOPE:
        out.append(f"{n} palabras (máximo {reglas.MAX_PALABRAS})")
    primera = re.split(r"(?<=[.!?])\s+", texto.strip())[0]
    g = reglas.gancho_malo(b.get("gancho")) or reglas.gancho_malo(primera)
    if g:
        out.append("el gancho " + g)
    if reglas.INVENTADO.search(texto + " " + str(b.get("caption", ""))) or reglas.PROMESA.search(texto + " " + str(b.get("caption", ""))):
        out.append("afirma o promete algo que no se puede demostrar ni cumplir")
    return out


MAX_REHACER = 2  # guiones que se reescriben por ejecución (cada uno gasta cupo de la IA)


def depurar(user, log=print):
    """Marca para reescribir los guiones de reel aún sin clips que no cumplen las reglas. Pocos cada vez."""
    uid = user["id"]
    if "veo" not in user:  # sin saber qué clips hay subidos, mejor no tocar nada
        return 0
    bolsa = load(uid)
    n = sum(1 for b in bolsa if b.get("status") == "rehacer_guion")
    antes = n
    malos = [(b, incumple(b)) for b in bolsa if b.get("status") == "pendiente" and not en_marcha(user, b["id"]) and not b.get("rehacer")]
    for b, mal in sorted([x for x in malos if x[1]], key=lambda x: -len(x[1])):
        if n >= MAX_REHACER:
            break
        b["status"], b["motivo"] = "rehacer_guion", "; ".join(mal)[:200]
        n += 1
        log(f"  📏 Guion a reescribir «{b.get('tema', '')}»: {b['motivo']}")
    import brain
    import confianza
    prod = brain.producto(user)
    puestas = 0
    for b in bolsa:  # guiones de producto aún sin montar: la frase de la app, comprobada y con su captura
        cap = (b.get("veo") or {}).get("captura")
        if not prod or not cap or b.get("status") != "pendiente" or b.get("tipo") != "reel":
            continue
        texto, url = confianza.frase_app(user, b.get("tema"))
        if texto and url and not cap["t"].startswith(texto):
            b["veo"]["captura"] = {"t": f"{texto} {prod['cta'].rstrip('.')}.", "url": url}
            b["caption"] = confianza.frase_en_pie(user, b.get("caption", ""), b.get("tema"), prod)
            puestas += 1
    if puestas:
        log(f"  🛡 {puestas} guion(es) de la bolsa con la frase de la app comprobada")
    if n > antes or puestas:
        save(uid, bolsa)
    return n - antes


def add(user, pieces, today, log=print):
    """Mete en la bolsa los guiones de vídeo del plan (con su lista de clips de Veo)."""
    import daily
    import veo
    uid = user["id"]
    bolsa = load(uid)
    n = 0
    for k, p in enumerate(pieces):
        import reglas
        mal = reglas.fallos_guion(p, {"nombre": p.get("producto_nombre", "")} if p.get("producto") else None)
        if mal:
            log(f"    ✗ «{p.get('tema', '')}» no entra en la bolsa: {'; '.join(mal)}")
            continue
        if (p.get("equipo") or {}).get("verifica") == "falla":  # nadie lo ha visto: su consejo vuelve al banco
            import brain
            if p.get("entrada"):
                brain.liberar_entrada(user, p["entrada"])
            log(f"    🛂 «{p.get('tema', '')}» no entra en la bolsa, el verificador no lo da por bueno: {'; '.join(p['equipo'].get('fallos') or [])}")
            continue
        clips = veo.plan_clips(p)
        if not clips:
            continue
        _pend = lambda t: sum(1 for x in bolsa if x.get("tipo") == t and x.get("status") == "pendiente")  # noqa: E731
        if p["tipo"] == "reel" and _pend("reel") >= 8 and _pend("historia") >= 6:
            # sobran guiones de los dos tipos: este no entra y su consejo vuelve al banco para otro día
            import brain
            if p.get("entrada"):
                brain.liberar_entrada(user, p["entrada"])
            log(f"    ⏸ La bolsa ya va llena: «{p.get('tema', '')}» no entra (su consejo queda libre)")
            continue
        if p["tipo"] == "reel" and _pend("reel") >= 8:
            # sale un reel al día y la bolsa ya tiene de sobra; faltan historias: este guion (y su consejo, que ya
            # no se repetirá) sale como historia en lugar de quedarse semanas esperando
            p = {**p, "tipo": "historia"}
            log(f"    🔁 Ya hay muchos reels esperando: «{p.get('tema', '')}» entra como historia")
        _, captura = veo.split_producto(p)
        seq = 1 + max([int(x["id"].split("-")[4]) for x in bolsa if x["id"].startswith(f"b-{today}-")] or [0])
        bid = f"b-{today}-{seq:02d}-{p['tipo']}"
        caption = (str(p.get("caption", "")) + "\n\n" + str(p.get("hashtags", ""))).strip() if p["tipo"] != "historia" else ""
        bolsa.append({
            "id": bid, "tipo": p["tipo"], "tema": p.get("tema", ""), "gancho": p.get("gancho", ""),
            **({"entrada": p["entrada"]} if p.get("entrada") else {}),
            **({"equipo": p["equipo"]} if p.get("equipo") else {}),
            "caption": caption[:2200], "nota": p.get("nota") or 6, "created": today, "status": "pendiente", "dir": DIRECCION,
            "veo": {"clips": clips,
                    "voz": daily.VOICES.get(p.get("voz") if p.get("voz") in ("mujer", "hombre") else "mujer"),
                    "ritmo": daily.RATES.get(p.get("ritmo_voz") or "normal", "+8%"),
                    "musica": p.get("musica") or "", "hashtags": p.get("hashtags", ""),
                    **({"captura": captura} if captura else {})},
        })
        n += 1
        log(f"    🎥 A la bolsa: {p['tipo']} «{p.get('tema', '')}» ({len(clips)} clips, nota {p.get('nota') or '-'})")
    # como mucho MAX_PEND guiones esperando clips: se quedan los de mejor nota (y, a igualdad, los más nuevos)
    pend = sorted([b for b in bolsa if b.get("status") == "pendiente"], key=lambda b: b["id"], reverse=True)
    pend.sort(key=lambda b: -float(b.get("nota") or 0))
    drop = {b["id"] for b in pend[MAX_PEND:]}
    bolsa = [b for b in bolsa if b["id"] not in drop]
    save(uid, bolsa)
    return n


DIRECCION = 2  # versión de la dirección de arte de los clips (planos según lo que dice cada frase)


def redirect(user, key, log=print):
    """Rehace los prompts de los guiones de la bolsa que aún no tienen ningún clip, con la dirección de arte actual."""
    import re
    import brain
    import veo
    if "veo" not in user:  # el servidor aún no dice qué clips hay subidos: mejor no tocar nada
        return 0
    uid = user["id"]
    bolsa = load(uid)
    have = user.get("veo") or {}
    n = 0
    for b in bolsa:
        if b.get("status") != "pendiente" or b.get("dir", 1) >= DIRECCION or have.get(b["id"]):
            continue
        frases = [f.strip() for c in b["veo"]["clips"] for f in re.split(r"(?<=[.!?])\s+", c["t"]) if f.strip()]
        piece = {"tipo": b["tipo"], "tema": b.get("tema", ""), "beats": [{"t": f} for f in frases]}
        try:
            if brain.art_direct(piece, user, key, log):
                clips = veo.plan_clips(piece)
                if clips:
                    b["veo"]["clips"] = clips
                    b["dir"] = DIRECCION
                    n += 1
                    log(f"    🎯 Planos rehechos para «{b.get('tema', '')}» ({len(clips)} clips)")
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ No se pudieron rehacer los planos de «{b.get('tema', '')}»: {e}")
    if n:
        save(uid, bolsa)
    return n


def prune(bolsa, today, user=None):
    lim = (datetime.fromisoformat(today) - timedelta(days=MAX_EDAD_DIAS)).date().isoformat()
    fuera = [b for b in bolsa if not (b.get("status") == "lista" or b.get("created", today) >= lim)]
    if user:
        import brain
        for b in fuera:  # el consejo de un guion que nunca se publicó vuelve al banco
            if b.get("entrada") and b.get("status") in ("pendiente", "fallo"):  # descartada = suele ser tema repetido: no vuelve
                brain.liberar_entrada(user, b["entrada"])
    return [b for b in bolsa if b not in fuera]


def _proximos(uid, dias=3):
    """Familias de tema de lo que se publica en los próximos días (para no juntar dos piezas de lo mismo)."""
    import brain
    try:
        q = json.loads((_paths(uid)[0] / "queue.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    hoy = datetime.now().date().isoformat()
    lim = (datetime.now() + timedelta(days=dias)).date().isoformat()
    return [brain.familia(x["tema"]) for x in sorted(q, key=lambda x: x.get("publishAt", ""))
            if x.get("tema") and hoy <= str(x.get("publishAt", ""))[:10] <= lim and x.get("status") in ("pending", "scheduled", "prueba")]


def _variar(uid, pend):
    """Reordena sin descartar nada: cada guion va detrás de otro de una familia de tema distinta
    (y distinta de lo que se publica en los próximos días); los que ya tienen clips o «rehacer» siguen delante."""
    import brain
    recientes = _proximos(uid)[-2:]
    resto, out = list(pend), []
    while resto:
        k = next((i for i, b in enumerate(resto) if brain.familia(b.get("tema")) not in recientes), 0)
        b = resto.pop(k)
        out.append(b)
        recientes = (recientes + [brain.familia(b.get("tema"))])[-2:]
    return out


def summary(uid, have=None):
    """Lo que ve la app y la tarea de Veo: guiones pendientes de clips (ordenados por prioridad) y vídeos listos."""
    bolsa = load(uid)
    pend = [b for b in bolsa if b.get("status") == "pendiente"]
    lista = [b for b in bolsa if b.get("status") == "lista"]
    # prioridad: primero el tipo del que hay menos vídeos listos, luego la mejor nota y luego el más antiguo
    stock = {t: sum(1 for b in lista if b["tipo"] == t) for t in ("reel", "historia")}
    pend.sort(key=lambda b: (stock.get(b["tipo"], 0), len(incumple(b)), -float(b.get("nota") or 0), b.get("created", "")))
    pend = _variar(uid, pend)
    out = [{"id": b["id"], "tipo": b["tipo"], "tema": b.get("tema", ""), "nota": b.get("nota"), "status": "pendiente",
            **({"rehacer": b["rehacer"]} if b.get("rehacer") else {}), **({"equipo": b["equipo"]} if b.get("equipo") else {}),
            "veo": {"clips": [{"t": c.get("t", "")[:300], "prompt": c.get("prompt", "")[:1400], "dur": c.get("dur", 8)} for c in b["veo"]["clips"]]}}
           for b in pend[:20]]
    out += [{"id": b["id"], "tipo": b["tipo"], "tema": b.get("tema", ""), "nota": b.get("nota"), "status": "lista",
             **({"cover": b["cover"]} if b.get("cover") else {}), **({"equipo": b["equipo"]} if b.get("equipo") else {}),
             "guion": " ".join(c.get("t", "") for c in (b.get("veo") or {}).get("clips") or [])[:700],
             **({"prediccion": {k: b["prediccion"].get(k) for k in ("viral", "gancho", "retencion", "mejora")}} if b.get("prediccion") else {})}
            for b in lista[:20]]
    return out


def assemble(user, bid, log=print):
    """Monta un guion de la bolsa con sus clips (ya subidos al servidor) y lo deja listo para un hueco."""
    import daily
    import veo
    uid = user["id"]
    bolsa = load(uid)
    b = next((x for x in bolsa if x["id"] == bid), None)
    if not b or b.get("status") not in ("pendiente", "lista"):
        log(f"  — {bid}: ya no está en la bolsa.")
        return False
    v = b["veo"]
    log(f"🎬 Montando de la bolsa «{b.get('tema', '')}» con {len(v['clips'])} clips de Veo")
    with tempfile.TemporaryDirectory() as td:
        segs = []
        for k, c in enumerate(v["clips"]):
            path = Path(td) / f"c{k}.mp4"
            daily.fetch_clip(uid, bid, k, path)
            segs.append({"clip": path, "t": c["t"]})
        malos = review_clips(user, b, segs, log)
        if malos:
            reject_clips(user, bolsa, b, malos, log)
            return False
        try:  # los clips buenos, a la galería para poder reutilizarlos
            import galeria
            galeria.guardar(user, bid, v["clips"], segs, log)
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Galería: {str(e)[:120]}")
        if v.get("captura"):  # el final del vídeo de producto: captura real de la app
            try:
                segs.append(final_app(user, v["captura"], Path(td) / "captura.mp4"))
                log("    📸 Final con captura real de la app")
            except Exception as e:  # noqa: BLE001
                log(f"    ⚠ No se pudo usar la captura ({e}); el vídeo acaba sin ella")
        folder = daily.DOCS / "media" / uid / "bolsa" / bid
        if folder.exists():
            shutil.rmtree(folder)
        try:  # a veces, una frase del medio se enseña con una escena animada por código (estudio.py)
            import estudio
            estudio.elegir(user, bid, b["tipo"], segs, log)
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Insertos: {str(e)[:100]}")
        total, meta = veo.compose(segs, v.get("voz") or daily.VOICES["hombre"], v.get("ritmo") or "+8%", v.get("musica") or "energetica",
                                  folder / "video.mp4", log, music_free_only=b["tipo"] == "historia", hook=b.get("gancho", ""))
    import music_lib
    credit = music_lib.credit((meta or {}).get("track") if isinstance(meta, dict) else None) if b["tipo"] != "historia" else ""
    b["media"] = [str((folder / "video.mp4").relative_to(daily.DOCS))]
    if (folder / "cover.jpg").exists():
        b["cover"] = str((folder / "cover.jpg").relative_to(daily.DOCS))
    if credit and b.get("caption"):
        b["caption"] = (b["caption"] + "\n\n" + credit)[:2200]
    b["status"] = "lista"
    b.pop("rehacer", None)
    b["listo"] = datetime.now().isoformat(timespec="minutes")
    save(uid, bolsa)
    log(f"    ✓ Listo para publicar: {total:.1f}s · música: {(meta or {}).get('title', 'ninguna')}")
    return True


def assemble_stock(user, bid, log=print):
    """Como assemble, pero con vídeo de archivo de Pexels en vez de clips de Veo (días sin el PC del dueño)."""
    import daily
    import stock
    import veo
    uid = user["id"]
    bolsa = load(uid)
    b = next((x for x in bolsa if x["id"] == bid), None)
    if not b or b.get("status") != "pendiente":
        return False
    frases = stock.frases_de(b)
    if len(frases) < 2:
        return False
    v = b["veo"]
    log(f"🎞 Montando sin Flow (galería de Veo + Pexels) «{b.get('tema', '')}»: {len(frases)} planos")
    with tempfile.TemporaryDirectory() as td:
        try:
            segs = stock.build(user, frases, b.get("tema", ""), td, os.environ.get("GROQ_API_KEY", ""), log, origen=bid)
        except Exception as e:  # noqa: BLE001
            log(f"    ✗ Sin vídeo de archivo: {str(e)[:150]}")
            return False
        if v.get("captura"):
            try:
                segs.append(final_app(user, v["captura"], Path(td) / "captura.mp4"))
            except Exception as e:  # noqa: BLE001
                log(f"    ⚠ No se pudo usar la captura ({e})")
        folder = daily.DOCS / "media" / uid / "bolsa" / bid
        if folder.exists():
            shutil.rmtree(folder)
        try:  # a veces, una frase del medio se enseña con una escena animada por código (estudio.py)
            import estudio
            estudio.elegir(user, bid, b["tipo"], segs, log)
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Insertos: {str(e)[:100]}")
        total, meta = veo.compose(segs, v.get("voz") or daily.VOICES["hombre"], v.get("ritmo") or "+8%", v.get("musica") or "energetica",
                                  folder / "video.mp4", log, music_free_only=b["tipo"] == "historia", hook=b.get("gancho", ""))
    import music_lib
    credit = music_lib.credit((meta or {}).get("track") if isinstance(meta, dict) else None) if b["tipo"] != "historia" else ""
    b["media"] = [str((folder / "video.mp4").relative_to(daily.DOCS))]
    if (folder / "cover.jpg").exists():
        b["cover"] = str((folder / "cover.jpg").relative_to(daily.DOCS))
    if credit and b.get("caption"):
        b["caption"] = (b["caption"] + "\n\n" + credit)[:2200]
    b.update({"status": "lista", "fuente": "galeria+pexels", "listo": datetime.now().isoformat(timespec="minutes")})
    save(uid, bolsa)
    log(f"    ✓ Listo con vídeo de archivo: {total:.1f}s")
    return True


def en_marcha(user, bid):
    """True si ese guion ya tiene clips subidos (de Flow o de la gráfica del PC): no se monta sin PC, se espera."""
    return bool((user.get("veo") or {}).get(bid))


def assemble_sin_pc(user, bid, log=print):
    """Días sin el PC del dueño: cada clip del guion se intenta hacer con un modelo de vídeo abierto en Hugging Face
    (animando un fotograma de la galería); lo que no salga, con planos de la galería y Pexels."""
    import daily
    import galeria
    import hf_video
    import stock
    import veo
    if not hf_video.disponible():
        return assemble_stock(user, bid, log)
    uid = user["id"]
    bolsa = load(uid)
    b = next((x for x in bolsa if x["id"] == bid), None)
    if not b or b.get("status") != "pendiente":
        return False
    v = b["veo"]
    key = os.environ.get("GROQ_API_KEY", "")
    log(f"🤖 Montando sin Flow (IA de Hugging Face + galería) «{b.get('tema', '')}»: {len(v['clips'])} clips")
    hechos, otros = 0, 0
    with tempfile.TemporaryDirectory() as td:
        segs = []
        try:
            for k, c in enumerate(v["clips"]):
                frases_c = stock.frases_de({"veo": {"clips": [c]}})
                # 1º la galería de Veo (planos reales ya revisados); la IA de Hugging Face solo si la galería no tiene con qué
                gal = galeria.elegir(user, frases_c, key, log, origen_evitar=bid) if frases_c else []
                if gal and all(gal):
                    for f, pl in zip(frases_c, gal):
                        segs.append({"clip": galeria.cortar(pl, Path(td) / f"g{k}_{len(segs)}.mp4", td), "t": f})
                        galeria.EN_USO["ids"].add(pl["id"])
                        galeria.EN_USO["descs"].add(pl["desc"])
                    galeria.marcar_usos(uid, gal)
                    log(f"    🗂 Clip {k + 1}: planos de la galería")
                    otros += 1
                    continue
                desc = galeria.planos_de(c.get("prompt"), c.get("dur"))[0][2]
                img = None
                try:
                    img = galeria.fotograma_archivo(user, desc, key, log, Path(td) / f"f{k}.jpg")
                except Exception as e:  # noqa: BLE001
                    log(f"    ⚠ Sin fotograma de partida ({str(e)[:80]})")
                ctx = re.search(r"(The person is.*|Setting:.*)$", str(c.get("prompt", "")), re.S)
                animado = galeria._animado(user)
                estilo = "Stylized 3D animated film shot, cartoon art style, vibrant colours, clearly not live action. " if animado else ""
                # el estilo va delante: el prompt se recorta por el final y ahí estaba la coletilla del dibujo 3D
                prompt_ia = (estilo + desc.rstrip(".") + ". " + (ctx.group(1) if ctx else ""))[:900]  # un solo plano: el modelo no sabe hacer cortes
                raw = hf_video.generar(prompt_ia, img, Path(td) / f"raw{k}.mp4", 5, log) if hf_video.disponible() else None
                if raw:
                    seg = hf_video.a_vertical(raw, Path(td) / f"c{k}.mp4", float(c.get("dur") or 8))
                    if animado:  # el clip de IA también se queda en la galería animada (casi no tenía planos)
                        try:
                            galeria.guardar(user, f"{bid}-hf{k}", [{"prompt": desc + ". stylized 3D animation", "dur": 5, "t": frases_c[0] if frases_c else ""}],
                                            [{"clip": seg}], log)
                        except Exception as e:  # noqa: BLE001
                            log(f"    ⚠ Galería: {str(e)[:100]}")
                    # el clip de IA (5-6 s) cubre la primera frase; el resto, con la galería o Pexels para no estirarlo
                    if len(frases_c) > 1:
                        segs.append({"clip": seg, "t": frases_c[0]})
                        sub = Path(td) / f"r{k}"
                        sub.mkdir()
                        segs += stock.build(user, frases_c[1:], b.get("tema", ""), sub, key, log, origen=bid)
                    else:
                        segs.append({"clip": seg, "t": c.get("t", "")})
                    hechos += 1
                    continue
                sub = Path(td) / f"s{k}"
                sub.mkdir()
                segs += stock.build(user, stock.frases_de({"veo": {"clips": [c]}}), b.get("tema", ""), sub, key, log, origen=bid)
                otros += 1
        except Exception as e:  # noqa: BLE001
            log(f"    ✗ Sin vídeo: {str(e)[:150]}")
            return False
        if v.get("captura"):
            try:
                segs.append(final_app(user, v["captura"], Path(td) / "captura.mp4"))
            except Exception as e:  # noqa: BLE001
                log(f"    ⚠ No se pudo usar la captura ({e})")
        folder = daily.DOCS / "media" / uid / "bolsa" / bid
        if folder.exists():
            shutil.rmtree(folder)
        try:  # a veces, una frase del medio se enseña con una escena animada por código (estudio.py)
            import estudio
            estudio.elegir(user, bid, b["tipo"], segs, log)
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ Insertos: {str(e)[:100]}")
        total, meta = veo.compose(segs, v.get("voz") or daily.VOICES["hombre"], v.get("ritmo") or "+8%", v.get("musica") or "energetica",
                                  folder / "video.mp4", log, music_free_only=b["tipo"] == "historia", hook=b.get("gancho", ""))
    import music_lib
    credit = music_lib.credit((meta or {}).get("track") if isinstance(meta, dict) else None) if b["tipo"] != "historia" else ""
    b["media"] = [str((folder / "video.mp4").relative_to(daily.DOCS))]
    if (folder / "cover.jpg").exists():
        b["cover"] = str((folder / "cover.jpg").relative_to(daily.DOCS))
    if credit and b.get("caption"):
        b["caption"] = (b["caption"] + "\n\n" + credit)[:2200]
    fuente = ("ia-hf" + ("+galeria+pexels" if otros else "")) if hechos else "galeria+pexels"
    b.update({"status": "lista", "fuente": fuente, "listo": datetime.now().isoformat(timespec="minutes")})
    save(uid, bolsa)
    log(f"    ✓ Listo sin Flow: {total:.1f}s ({hechos} clip(s) de IA, {otros} con galería/Pexels)")
    return True


HORA = {"reel": "14:00", "historia": "09:00"}


def add_slots(queue, bolsa, now, tz, log=print, days=3, user=None):
    """Si hay vídeos montados esperando y en los próximos días no hay hueco de ese tipo, crea uno (un reel y una
    historia al día como mucho, a la hora habitual de la cuenta): así lo que genera Veo cada día no se queda parado."""
    from collections import Counter
    listos = Counter(b["tipo"] for b in bolsa if b.get("status") == "lista")
    huecos = Counter(q["tipo"] for q in queue if q.get("status") == "hueco")
    added = False
    pend = Counter(b["tipo"] for b in bolsa if b.get("status") == "pendiente")
    import stock
    for tipo in ("reel", "historia"):
        libres = listos.get(tipo, 0) - huecos.get(tipo, 0)
        extra = pend.get(tipo, 0) if user and any(stock.fuente(user, (now + timedelta(days=d)).date()) == "pexels" for d in range(1, days + 1)) else 0
        if libres <= 0 and extra <= 0:
            continue
        horas = Counter(datetime.fromisoformat(q["publishAt"]).astimezone(tz).strftime("%H:%M") for q in queue if q.get("tipo") == tipo and q.get("publishAt"))
        hora = horas.most_common(1)[0][0] if horas else HORA[tipo]
        for d in range(1, days + 1):
            day = (now + timedelta(days=d)).date()
            de_archivo = libres <= 0 and extra > 0 and stock.fuente(user, day) == "pexels"
            if libres <= 0 and not de_archivo:
                continue
            mismos = ("reel", "post", "carrusel") if tipo == "reel" else ("historia",)  # un solo contenido de feed al día
            if any(q.get("tipo") in mismos and q.get("status") not in ("removed", "cancelled", "failed", "sin_veo")
                   and datetime.fromisoformat(q["publishAt"]).astimezone(tz).date() == day for q in queue):
                continue
            h_slot = hora
            if tipo == "reel":
                try:  # prueba de horario de los reels (rendimiento.hora_reel)
                    import rendimiento
                    h_slot = rendimiento.hora_reel(user, tz, queue, now) if user else hora
                except Exception:  # noqa: BLE001
                    pass
            hh, mm = map(int, h_slot.split(":"))
            when = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            queue.append({"id": f"{day.isoformat()}-auto-{tipo}", "date": now.date().isoformat(), "source": "bolsa", "tipo": tipo, "tema": "",
                          "publishAt": when.isoformat(), "caption": "", "media": [], "status": "hueco", "attempts": 0})
            if de_archivo:
                extra -= 1
            else:
                libres -= 1
            added = True
            log(f"  ➕ Hueco nuevo de {tipo} el {when.strftime('%d/%m %H:%M')} para un vídeo de Veo ya montado" if not de_archivo else f"  ➕ Hueco nuevo de {tipo} el {when.strftime('%d/%m %H:%M')} (se montará con vídeo de archivo)")
    return added


def carruseles_vacios(queue, now, log=print):
    """Un carrusel descartado (fotos realistas, texto roto…) deja un hueco que nada rellenaba y ese día Instagram se quedaba
    sin publicar: su hueco pasa a ser de reel."""
    n = 0
    for q in queue:
        if q.get("status") == "hueco" and q.get("tipo") in ("carrusel", "post") and datetime.fromisoformat(q["publishAt"]) > now:
            q["tipo"] = "reel"
            for k in ("redes", "img_rehecha", "img_ok", "img_avisos"):
                q.pop(k, None)
            log(f"  🔁 El carrusel del {q['publishAt'][:16]} se descartó: en su lugar saldrá un reel")
            n += 1
    return bool(n)


def tiktok_ocupado(queue, h):
    """¿Ya sale otro vídeo en TikTok ese día? (los reels antiguos de Instagram se suben allí otro día)"""
    dia = datetime.fromisoformat(h["publishAt"]).date()
    return any(q is not h and q.get("status") == "scheduled" and "TikTok" in (q.get("redes") or [])
               and datetime.fromisoformat(q.get("tiktokAt") or q["publishAt"]).date() == dia for q in queue)


def un_reel_al_dia(queue, now, tz, log=print):
    """Quita los huecos de reel de un día que ya tiene otro reel (dos el mismo día se quitan vistas)."""
    vistos, quitar = set(), []
    fecha = lambda q: datetime.fromisoformat(q["publishAt"]).astimezone(tz)  # noqa: E731
    futuros = [q for q in queue if q.get("tipo") == "reel" and q.get("status") in ("pending", "scheduled", "prueba", "esperando_veo", "hueco") and fecha(q) > now]
    for q in sorted(futuros, key=lambda q: (q.get("status") == "hueco", q["publishAt"])):  # lo ya montado manda sobre los huecos
        if fecha(q).date() in vistos and q.get("status") == "hueco":
            quitar.append(q)
        vistos.add(fecha(q).date())
    for q in quitar:
        queue.remove(q)
        log(f"  ↷ Hueco de reel del {fecha(q).strftime('%d/%m %H:%M')} quitado: ese día ya hay otro reel")
    return bool(quitar)


MAX_REPETIR = 2  # cada clip se puede rechazar como mucho 2 veces; a la tercera se acepta (para no atascar la bolsa)


def _frames(path, n=3):
    import base64
    import subprocess
    try:
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                 capture_output=True, text=True).stdout.strip() or 8)
    except ValueError:
        d = 8.0
    out = []
    for f in [0.15, 0.5, 0.85][:n]:
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{d * f:.2f}", "-i", str(path), "-frames:v", "1",
                            "-vf", "scale=360:-2", "-f", "image2", "-c:v", "mjpeg", "-"], capture_output=True)
        if r.stdout:
            out.append("data:image/jpeg;base64," + base64.b64encode(r.stdout).decode())
    return out


def review_clips(user, b, segs, log=print):
    """Revisa con visión cada clip de Veo antes de montarlo. Devuelve los índices con un fallo grave."""
    import brain
    persona = str(user.get("persona_veo") or "")
    intentos = b.setdefault("intentos", {})
    malos = []
    for k, s in enumerate(segs):
        if int(intentos.get(str(k), 0)) >= MAX_REPETIR:
            continue
        frames = _frames(s["clip"])
        pedido = b["veo"]["clips"][k].get("prompt", "")[:900]
        ok, fallos = brain.vision_check(frames, (
            "Son 3 fotogramas (principio, mitad y final) de un clip de vídeo vertical para un reel de Instagram.\n"
            f"Mientras se ve, la voz dice: «{s['t'][:400]}»\nSe le pidió al generador de vídeo: «{pedido}»\n"
            + (f"La persona debe ser siempre: {persona}.\n" if persona else "") + "\n" + brain.FALLOS_GRAVES), log)
        if not ok:
            malos.append(k)
            log(f"    🔍 Clip {k + 1} rechazado: {'; '.join(fallos)[:160]}")
    return malos


def reject_clips(user, bolsa, b, malos, log=print):
    """Borra del servidor los clips con fallos para que Flow los vuelva a generar, y deja el guion pendiente."""
    import daily
    intentos = b.setdefault("intentos", {})
    for k in malos:
        intentos[str(k)] = int(intentos.get(str(k), 0)) + 1
        try:
            daily.api("DELETE", f"/admin/clips/{user['id']}/{b['id']}/{k}")
        except Exception as e:  # noqa: BLE001
            log(f"    ⚠ No se pudo borrar el clip {k + 1} del servidor ({str(e)[:80]}); lo hará la tarea de Flow")
    b["rehacer"] = sorted(set(b.get("rehacer", [])) | set(malos))
    b["status"] = "pendiente"
    save(user["id"], bolsa)
    log(f"    ↺ «{b.get('tema', '')}»: {len(malos)} clip(s) a repetir en Flow; se montará cuando estén")


def _nota(b):
    try:
        import predictor
        return predictor.nota(b)
    except Exception:  # noqa: BLE001
        return float(b.get("nota") or 0) * 10


def fill(user, queue, tz, log=print):
    """Rellena los huecos de vídeo del calendario con los mejores vídeos ya montados de la bolsa.
    Los huecos cuya hora ya ha pasado sin vídeo se marcan como no publicados. Devuelve True si cambió algo."""
    import daily
    uid = user["id"]
    bolsa = load(uid)
    now = datetime.now(tz)
    try:  # predictor propio: nota de gancho/retención/viral a los reels montados, para publicar primero el mejor
        import predictor
        if predictor.revisar_voz(user, bolsa, log) + predictor.puntuar_bolsa(user, bolsa, log):
            save(uid, bolsa)
    except Exception as e:  # noqa: BLE001
        log(f"    (predictor no disponible: {str(e)[:80]})")
    changed = carruseles_vacios(queue, now, log)
    changed = un_reel_al_dia(queue, now, tz, log) or changed
    changed = add_slots(queue, bolsa, now, tz, log, user=user) or changed
    try:  # días sin el PC del dueño: los huecos de las próximas 30 h sin vídeo de Veo listo se montan con Pexels
        import stock
        sin_flow = daily.load_json(daily.CONTENT / "users" / uid / "ajustes.json", {}).get("flow") is False
        # sin Flow no hay que esperar a nadie: se monta con 3 días de margen (da tiempo a Kerbo, al predictor y a escucharlo)
        margen = timedelta(hours=72 if sin_flow else 30)
        for h in sorted([q for q in queue if q.get("status") == "hueco"], key=lambda q: q["publishAt"]):
            when = datetime.fromisoformat(h["publishAt"]).astimezone(tz)
            if not (now < when <= now + margen) or stock.fuente(user, when.date()) != "pexels":
                continue
            ocupados = sum(1 for q in queue if q.get("status") == "hueco" and q["tipo"] == h["tipo"] and q["publishAt"] < h["publishAt"])
            if sum(1 for b in bolsa if b.get("status") == "lista" and b["tipo"] == h["tipo"]) > ocupados:
                continue
            pend_h = [e for e in summary(uid) if e.get("tipo") == h["tipo"] and e.get("status") == "pendiente"]
            if not pend_h and h["tipo"] == "historia":
                # sin guiones de historia en la bolsa (y suelen sobrar de reel): uno de reel sale como historia antes
                # que dejar el hueco sin publicar
                bl = load(uid)
                sobra = sorted([b for b in bl if b.get("tipo") == "reel" and b.get("status") == "pendiente" and not en_marcha(user, b["id"])],
                               key=lambda b: b.get("created", ""))
                if len(sobra) >= 2:
                    b = sobra[0]
                    b.update({"tipo": "historia", "de_reel": True, "caption": ""})
                    save(uid, bl)
                    log(f"  🔁 Sin guiones de historia: «{b.get('tema', '')}» (guion de reel) saldrá como historia")
                    pend_h = [e for e in summary(uid) if e.get("tipo") == "historia" and e.get("status") == "pendiente"]
            pend_h.sort(key=lambda e: en_marcha(user, e["id"]))  # los que Flow/la gráfica ya están haciendo, solo si no hay otro
            for e in pend_h:
                if assemble_sin_pc(user, e["id"], log):
                    changed = True
                    break
            bolsa = load(uid)
        # además, el cupo diario gratis de IA se aprovecha: si no hay ningún reel listo de reserva, se hace uno
        import hf_video
        if hf_video.disponible() and stock.fuente(user, now.date()) and not any(b.get("status") == "lista" and b["tipo"] == "reel" for b in bolsa):
            for e in summary(uid):
                if e.get("tipo") == "reel" and e.get("status") == "pendiente" and not en_marcha(user, e["id"]):
                    if assemble_sin_pc(user, e["id"], log):
                        changed = True
                    break
            bolsa = load(uid)
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠ Vídeo de archivo no disponible: {str(e)[:150]}")
    try:  # lo recién montado también se escucha antes de colocarlo
        import predictor
        if any(b.get("status") == "lista" and not b.get("voz_ok") for b in bolsa) and predictor.revisar_voz(user, bolsa, log):
            save(uid, bolsa)
    except Exception as e:  # noqa: BLE001
        log(f"    (no se pudo escuchar: {str(e)[:80]})")
    for h in sorted([q for q in queue if q.get("status") == "hueco"], key=lambda q: q["publishAt"]):
        when = datetime.fromisoformat(h["publishAt"])
        if when < now + timedelta(minutes=15):
            h["status"] = "sin_veo"
            h["error"] = "No había ningún vídeo de Veo listo para este hueco."
            log(f"  ⏭ Hueco de {h['tipo']} del {when.strftime('%d/%m %H:%M')}: no había vídeo listo, no se publica nada")
            changed = True
            continue
        import brain
        cerca = {brain.familia(q.get("tema")) for q in queue if q is not h and q.get("tema") and q.get("status") in ("pending", "scheduled", "prueba", "published")
                 and abs((datetime.fromisoformat(q["publishAt"]) - when).total_seconds()) < 2 * 86400}
        kerbo = daily.load_json(daily.CONTENT / "users" / uid / "kerbo.json", {})
        def _espera_kerbo(b):
            """Kerbo presenta un reel al día (lo graba en Kaggle, ~1,5 h): un reel recién montado se deja unas horas en
            la bolsa para que le dé tiempo, si su hueco no es inminente; mientras lo graba, espera siempre."""
            if (kerbo.get(b["id"]) or {}).get("estado") == "pendiente":
                return True
            if not (daily.CONTENT / "users" / uid / "kerbo.json").exists() or b["id"] in kerbo or b["tipo"] not in ("reel", "historia"):
                return False
            try:
                reciente = datetime.fromisoformat(b.get("listo", "")).replace(tzinfo=None) > datetime.now() - timedelta(hours=4)
            except ValueError:
                reciente = False
            return reciente and when > now + timedelta(hours=3)

        # solo lo que ya se ha escuchado y dice el guion (si el hueco es inminente, lo que haya)
        cands = sorted([b for b in bolsa if b.get("status") == "lista" and b["tipo"] == h["tipo"] and not _espera_kerbo(b)
                        and (b.get("voz_ok") or when <= now + timedelta(hours=3))],
                       key=lambda b: (brain.familia(b.get("tema")) in cerca, len(incumple(b)), -_nota(b), b.get("listo", "")))
        if cands and brain.familia(cands[0].get("tema")) in cerca and when > now + timedelta(hours=30):
            continue  # solo hay vídeos del mismo tema que lo de alrededor: se espera a que haya otro (si no llega, sale este cerca de la hora)
        if not cands:
            continue
        b = cands[0]
        h.update({"tema": b.get("tema", ""), "caption": b.get("caption", ""), "media": b.get("media", []), "gancho": b.get("gancho", ""),
                  **({"producto": True} if (b.get("veo") or {}).get("captura") else {}),
                  "status": "pending" if (user.get("social") or (user.get("ig") or {}).get("connected")) else "prueba",
                  "bolsa": b["id"], "attempts": 0})
        if b.get("cover"):
            h["cover"] = b["cover"]
        b["status"] = "usada"
        b["usada"] = h["id"]
        changed = True
        log(f"  📌 Hueco de {h['tipo']} del {when.strftime('%d/%m %H:%M')} ← «{b.get('tema', '')}» (nota {b.get('nota')})")
        if h["status"] == "pending" and user.get("social"):
            try:
                pid_z = daily.zernio_schedule(user, h, {"tema": h.get("tema"), "hashtags": b["veo"].get("hashtags", "")}, tz,
                                             solo={"instagram"} if h["tipo"] == "reel" and tiktok_ocupado(queue, h) else None)
                if pid_z:
                    h["status"], h["zernioPostId"] = "scheduled", pid_z
                    log(f"    📅 Programado en {', '.join(h.get('redes') or ['redes'])}: {h['tipo']} · {h['publishAt']}")
            except Exception as e:
                log("    ✗ No se pudo programar en Zernio:", e)
                h["status"], h["error"] = "failed", str(e)[:300]
    if changed:
        save(uid, bolsa)
    return changed
