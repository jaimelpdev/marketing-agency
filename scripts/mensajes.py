"""Conversación por mensaje privado para quien comenta la palabra clave (Comenta LAPRIQ y te paso el enlace).

Pedido en content/users/<id>/mensajes.json (lo crea Jaime o la agencia):
  {"palabra": "LAPRIQ", "producto": "LAPRIQ", "web": "https://lapriq.pages.dev/descargar/"}
La agencia monta en Zernio (API oficial de Meta):
 1. una automatización de comentarios: quien comenta la palabra (o la escribe por privado) recibe un mensaje con un botón;
 2. un flujo de conversación: pregunta su nivel → un consejo de su nivel + el enlace → al día siguiente, cómo le ha ido,
    con ayuda si se ha atascado.
Al quedar activo, los reels de producto cierran con «Comenta LAPRIQ y te paso el enlace» (producto.md).
Todo lo que dice el flujo es verdad comprobada en la web del producto (confianza.json); nada de inventar."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import daily  # noqa: E402

CTA = "Comenta {palabra} y te paso el enlace"
VERSION = 2  # sube al cambiar los textos: la agencia actualiza el flujo que ya está activo


def _z(method, path, body=None):
    return daily.api("POST", "/admin/zernio", {"method": method, "path": path, **({"body": body} if body is not None else {})})


def _msg(nid, texto, botones=None):
    cfg = {"messageType": "text", "text": texto[:640]}
    if botones:
        cfg["buttons"] = botones
    return {"id": nid, "type": "send_message", "config": cfg}


def flujo(cuenta, perfil, palabra, nombre, web):
    """Grafo de la conversación (nodos y uniones) para POST /workflows."""
    pb = lambda t, p: {"type": "postback", "title": t[:20], "payload": p}  # noqa: E731
    url = lambda t: {"type": "url", "title": t[:20], "url": web}  # noqa: E731
    n = [
        {"id": "t", "type": "trigger", "config": {"triggerType": "inbound_message", "keywords": [f"quiero {palabra.lower()}"],
                                                  "matchType": "contains", "onlyFirstMessage": False}},
        _msg("nivel", f"¡Genial! 🏁 Para darte algo útil además de {nombre}: ¿cómo vas al volante?",
             [pb("Estoy empezando", "NIVEL_INICIO"), pb("Voy bastante bien", "NIVEL_MEDIO"), pb("Busco décimas", "NIVEL_PRO")]),
        {"id": "w1", "type": "wait_for_reply", "config": {"saveAs": "nivel", "timeoutMinutes": 1440}},
        {"id": "c1", "type": "condition", "config": {"rules": [
            {"id": "inicio", "variable": "postback.payload", "operator": "equals", "value": "NIVEL_INICIO"},
            {"id": "medio", "variable": "postback.payload", "operator": "equals", "value": "NIVEL_MEDIO"},
            {"id": "pro", "variable": "postback.payload", "operator": "equals", "value": "NIVEL_PRO"}]}},
        _msg("m_inicio", "Consejo para empezar: frena en recta y suelta el freno poco a poco al girar. Si giras con el freno a fondo, "
             f"el coche no entra.\n\n{nombre} te guía desde cero con una sesión de ejemplo, gratis y sin tarjeta (Windows 10 y 11).\n\nAl instalar, Windows te enseñará un aviso azul porque la app es nueva y no lleva firma de pago: toca «Más información» y luego «Ejecutar de todas formas». Se descarga de la página oficial de versiones en GitHub y no pide permisos de administrador. Aquí la tienes:",
             [url("Descargar gratis")]),
        _msg("m_medio", "Consejo: en las curvas lentas, no cortes gas de golpe a la salida; dosifícalo y la trasera no se te irá.\n\n"
             f"{nombre} analiza cada vuelta curva a curva y te dice dónde pierdes tiempo. Gratis para empezar.\n\nAl instalar, Windows te enseñará un aviso azul porque la app es nueva y no lleva firma de pago: toca «Más información» y luego «Ejecutar de todas formas». Se descarga de la página oficial de versiones en GitHub y no pide permisos de administrador. Aquí la tienes:",
             [url("Descargar gratis")]),
        _msg("m_pro", "Consejo: compara tu velocidad mínima en cada vértice con tu mejor vuelta; ahí suelen estar las décimas.\n\n"
             f"{nombre} lee la telemetría del simulador y te lo explica curva a curva. Gratis para empezar.\n\nAl instalar, Windows te enseñará un aviso azul porque la app es nueva y no lleva firma de pago: toca «Más información» y luego «Ejecutar de todas formas». Se descarga de la página oficial de versiones en GitHub y no pide permisos de administrador. Aquí la tienes:",
             [url("Descargar gratis")]),
        {"id": "tag_i", "type": "add_tag", "config": {"tag": "nivel-inicio"}},
        {"id": "tag_m", "type": "add_tag", "config": {"tag": "nivel-medio"}},
        {"id": "tag_p", "type": "add_tag", "config": {"tag": "nivel-pro"}},
        {"id": "espera", "type": "delay", "config": {"delayMinutes": 1440}},
        _msg("seguimiento", f"¡Hola otra vez! ¿Pudiste probar {nombre}?",
             [pb("Sí, ya la tengo", "YA"), pb("Me he atascado", "AYUDA"), pb("Aún no", "AUN_NO")]),
        {"id": "w2", "type": "wait_for_reply", "config": {"saveAs": "seguimiento", "timeoutMinutes": 2880}},
        {"id": "c2", "type": "condition", "config": {"rules": [
            {"id": "ya", "variable": "postback.payload", "operator": "equals", "value": "YA"},
            {"id": "ayuda", "variable": "postback.payload", "operator": "equals", "value": "AYUDA"}]}},
        _msg("m_ya", "¡Bien! 🏎 Un truco: al acabar una vuelta, pregúntale «Explícame esta curva» y te dice qué cambiar. "
             "Y si quieres más consejos así, en el perfil subo uno cada día."),
        _msg("m_ayuda", "Vaya 😅 Lo más común: si Windows enseña un aviso azul, toca «Más información» → «Ejecutar de todas formas» "
             "(sale porque la app es nueva y no lleva firma de pago). Necesitas Windows 10 u 11 de 64 bits y unos 300 MB libres.\n\n"
             "Si no es eso, cuéntame en un mensaje en qué paso te has quedado y lo miramos."),
        {"id": "w3", "type": "wait_for_reply", "config": {"saveAs": "problema", "timeoutMinutes": 2880}},
        {"id": "tag_ayuda", "type": "add_tag", "config": {"tag": "necesita-ayuda"}},
        _msg("m_gracias", "¡Gracias! Lo he apuntado y te respondo por aquí en cuanto pueda."),
        _msg("m_aun", "Sin prisa 🙂 Aquí tienes el enlace para cuando te venga bien:", [url("Descargar gratis")]),
        {"id": "fin", "type": "end"},
    ]
    e = [("t", "nivel"), ("nivel", "w1"), ("w1", "c1", "reply"), ("w1", "fin", "timeout"),
         ("c1", "m_inicio", "inicio"), ("c1", "m_medio", "medio"), ("c1", "m_pro", "pro"), ("c1", "m_medio", "default"),
         ("m_inicio", "tag_i"), ("m_medio", "tag_m"), ("m_pro", "tag_p"),
         ("tag_i", "espera"), ("tag_m", "espera"), ("tag_p", "espera"),
         ("espera", "seguimiento"), ("seguimiento", "w2"), ("w2", "c2", "reply"), ("w2", "fin", "timeout"),
         ("c2", "m_ya", "ya"), ("c2", "m_ayuda", "ayuda"), ("c2", "m_aun", "default"),
         ("m_ya", "fin"), ("m_aun", "fin"), ("m_ayuda", "w3"), ("w3", "tag_ayuda", "reply"), ("w3", "fin", "timeout"),
         ("tag_ayuda", "m_gracias"), ("m_gracias", "fin")]
    edges = [{"id": f"e{k}", "source": x[0], "target": x[1], **({"sourceHandle": x[2]} if len(x) > 2 else {})} for k, x in enumerate(e)]
    return {"profileId": perfil, "accountId": cuenta, "platform": "instagram", "name": f"Comenta {palabra}: conversación",
            "nodes": n, "edges": edges}


def automatizacion(cuenta, perfil, palabra, nombre, wid):
    return {"profileId": perfil, "accountId": cuenta, "name": f"Comenta {palabra}", "trigger": "comment",
            "keywords": [palabra, palabra.lower()], "matchMode": "word", "alsoMatchInDms": True,
            "dmMessage": f"¡Hola {{{{first_name}}}}! 👋 Gracias por comentar. Te paso {nombre} ahora mismo, toca el botón:",
            "buttons": [{"type": "postback", "title": "Pásamelo", "payload": f"zernio:workflow:{wid}"}],
            "commentReply": "¡Te lo he mandado por privado! 📩", "isActive": True}


def _cta_producto(uid, palabra):
    f = daily.CONTENT / "users" / uid / "producto.md"
    if f.exists():
        t = f.read_text(encoding="utf-8")
        t2 = re.sub(r"^cta:.*$", "cta: " + CTA.format(palabra=palabra), t, count=1, flags=re.M)
        if t2 != t:
            f.write_text(t2, encoding="utf-8")
            daily.log(f"  ✍ Los reels de producto cierran ahora con «{CTA.format(palabra=palabra)}»")


def main():
    usuarios = None
    for f in sorted((daily.CONTENT / "users").glob("*/mensajes.json")):
        uid, cfg = f.parent.name, json.loads(f.read_text(encoding="utf-8"))
        if cfg.get("estado") == "activo" and cfg.get("version", 1) >= VERSION:
            continue
        if usuarios is None:
            usuarios = {u["id"]: u for u in daily.api("GET", "/admin/users").get("users", [])}
        user = usuarios.get(uid) or {}
        ig = next((a for a in user.get("social") or [] if a.get("platform") == "instagram"), None)
        if not ig or not user.get("zernioProfileId"):
            cfg.update({"estado": "error", "error": "sin Instagram conectado"})
            f.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
            continue
        palabra, nombre = cfg.get("palabra", "LAPRIQ"), cfg.get("producto", "LAPRIQ")
        web = cfg.get("web", "https://lapriq.pages.dev/descargar/")
        if cfg.get("estado") == "activo" and cfg.get("workflow"):  # ya funciona: solo se cambian los textos
            try:
                wid = cfg["workflow"]
                cuerpo = flujo(ig["id"], user["zernioProfileId"], palabra, nombre, web)
                try:
                    _z("POST", f"/workflows/{wid}/pause")
                except Exception:  # noqa: BLE001
                    pass
                _z("PUT", f"/workflows/{wid}", {k: cuerpo[k] for k in ("name", "nodes", "edges")})
                _z("POST", f"/workflows/{wid}/activate")
                cfg.update({"version": VERSION})
                daily.log(f"✅ Conversación {wid} actualizada (versión {VERSION})")
            except Exception as e:  # noqa: BLE001
                daily.log(f"✗ No se pudo actualizar la conversación: {str(e)[:300]}")
            f.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
            continue
        try:
            w = _z("POST", "/workflows", flujo(ig["id"], user["zernioProfileId"], palabra, nombre, web))
            wid = (w.get("workflow") or w).get("id") or (w.get("workflow") or w).get("_id")
            _z("POST", f"/workflows/{wid}/activate")
            a = _z("POST", "/comment-automations", automatizacion(ig["id"], user["zernioProfileId"], palabra, nombre, wid))
            aid = (a.get("automation") or a).get("id") or (a.get("automation") or a).get("_id")
            cfg.pop("error", None)
            cfg.update({"estado": "activo", "version": VERSION, "workflow": wid, "automatizacion": aid, "avisos": a.get("warnings")})
            daily.log(f"✅ Comenta {palabra}: conversación {wid} y automatización {aid} activas")
            _cta_producto(uid, palabra)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            cfg.update({"estado": "error", "error": msg[:400]})
            daily.log(f"✗ No se pudo activar «Comenta {palabra}»: {msg[:300]}")
            if "INBOX_REQUIRED" in msg:
                daily.log("  → Zernio pide la bandeja de mensajes (Inbox) en tu plan para esto.")
        f.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
