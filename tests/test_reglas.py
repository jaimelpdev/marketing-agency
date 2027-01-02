"""Pruebas rápidas y sin internet de las reglas de la agencia.  Uso: python tests/test_reglas.py"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import bolsa  # noqa: E402
import brain  # noqa: E402
import confianza  # noqa: E402
import limpieza  # noqa: E402
import reglas  # noqa: E402
import rendimiento  # noqa: E402
import seguidores  # noqa: E402

TZ = ZoneInfo("Europe/Madrid")
PROD = {"nombre": "LAPRIQ", "cta": "Descárgala gratis desde el enlace de la bio"}
JAIME = {"id": "u_4163e9db06d1"}


def guion(*frases, tipo="reel", tema="Frenada"):
    return {"tipo": tipo, "tema": tema, "beats": [{"t": f, "img": ""} for f in frases]}


class Reglas(unittest.TestCase):
    def test_gancho_simulador(self):
        self.assertTrue(reglas.gancho_malo("En iRacing, haz esto para salir mejor"))
        self.assertTrue(reglas.gancho_malo("En Assetto Corsa, tu campo de visión te hace frenar tarde"))
        self.assertFalse(reglas.gancho_malo("En ACC, si atacas el vértice temprano, pierdes velocidad"))
        self.assertFalse(reglas.gancho_malo("Si cortas gas de golpe, estás regalando el control"))

    def test_nada_inventado(self):
        for t in ("Miles de pilotos ya la usan", "Con 4,8 estrellas", "Recomendada por profesionales", "Resultados garantizados"):
            self.assertTrue(reglas.INVENTADO.search(t), t)
        for t in ("Tiene 15 días de garantía", "Los pilotos ya saben frenar tarde", "Funciona con 20 simuladores"):
            self.assertFalse(reglas.INVENTADO.search(t), t)
        self.assertTrue(reglas.PROMESA.search("Comenta FRENO y te paso la guía"))
        self.assertFalse(reglas.PROMESA.search("La clase premium de neumático"))

    def test_guion(self):
        ok = guion("Si frenas tarde, pierdes la salida.", "Frena antes y suelta poco a poco.", "Notarás que el morro entra solo.", "Sígueme para frenar mejor en cada curva.")
        self.assertEqual(reglas.fallos_guion(ok), [])
        self.assertTrue(reglas.fallos_guion(guion(*["palabra " * 20] * 4)))
        self.assertTrue(reglas.fallos_guion(ok, PROD))
        self.assertEqual(reglas.fallos_guion(guion("Frena antes.", "Respóndeme con tu curva.", tipo="historia")), [])

    def test_cerrar(self):
        p = guion("Si frenas tarde, pierdes la salida.", "Frena antes.", "Tienes el enlace en mi perfil.")
        reglas.cerrar(p)
        self.assertEqual(p["beats"][-1]["t"], "Sígueme para frenar mejor en cada curva.")
        self.assertEqual(len(p["beats"]), 3)
        q = guion("Si frenas tarde, pierdes la salida.", "Frena antes.", "La academia te lo enseña.", "Descárgala gratis desde el enlace de la bio.")
        reglas.cerrar(q, PROD, ["x", "LAPRIQ te enseña en qué curva pierdes tiempo.", PROD["cta"]])
        self.assertIn("LAPRIQ", q["beats"][-2]["t"])
        self.assertEqual(reglas.fallos_guion(q, PROD), [])

    def test_memoria_sin_promesas(self):
        m = brain.limpiar({"series": [{"nombre": "Desafío", "descripcion": "Comparte tu setup; recopilamos respuestas y premiamos la creatividad"}],
                           "promesas_pendientes": ["Lanzar encuesta en historias"], "ideas": ["Reel de frenada"], "hitos": []})
        self.assertNotIn("premia", m["series"][0]["descripcion"])
        self.assertEqual((m["promesas_pendientes"], m["ideas"]), ([], ["Reel de frenada"]))

    def test_cuota_producto(self):
        c = {"reel": [0, 0], "carrusel": [0, 0]}
        self.assertEqual(sum(brain.toca_producto(c, "reel") for _ in range(10)), 5)
        self.assertFalse(brain.toca_producto(c, "historia"))

    def test_aprendizajes_enteros(self):
        f = REPO / "content/users/u_4163e9db06d1/aprendizajes_agencia.md"
        self.assertIn(f.read_text(encoding="utf-8").strip()[-60:], brain.learned(JAIME))


class Guionista(unittest.TestCase):
    """El guionista con una IA simulada: primero incumple, luego cumple, y el revisor estropea el cierre."""

    def setUp(self):
        self.orig = {k: getattr(brain, k) for k in ("writer_json", "guardar_entrada", "saber_para", "entradas_recientes")}
        brain.guardar_entrada = lambda *a: None
        brain.saber_para = lambda *a, **k: ""
        brain.entradas_recientes = lambda *a, **k: []
        self.pedidos = []

    def tearDown(self):
        for k, v in self.orig.items():
            setattr(brain, k, v)

    def escribir(self, respuestas, revisor, producto=False, corta=None):
        cola = list(respuestas)

        def ia(prompt, *a, **k):
            self.pedidos.append(prompt)
            if prompt.startswith("Eres guionista"):
                return {"tema": "Frenada en recta", "gancho": "x", "frases": cola.pop(0)}
            if prompt.startswith("Este es el guion"):
                return {"mejor": "En iRacing, frena siempre de esta manera tan fácil", "es_el_actual": False}
            if prompt.startswith("Acorta"):
                return {"frases": corta or []}
            return {"frases": revisor, "caption": "", "nota": 8}
        brain.writer_json = ia
        p = {"tipo": "reel", "tema": "Frenada", "producto": producto}
        self.assertTrue(brain.write_script(p, JAIME, "", lambda *a: None))
        return p

    BIEN = ["Si frenas girando, pierdes agarre delante en cada curva.", "Se arregla cambiando solo el orden de las cosas.", "Frena primero con el volante recto y el pedal firme.",
            "Suelta el freno poco a poco mientras empiezas a girar.", "Notarás que el morro entra solo y sin arrastrarse.", "Sígueme para frenar mejor en cada curva."]

    def test_reel_normal(self):
        largo = ["Si frenas girando, pierdes agarre delante en cada curva."] + ["Esta frase sobra y alarga el vídeo sin contar nada nuevo de verdad."] * 6
        p = self.escribir([largo, self.BIEN], self.BIEN[:-1] + ["Tienes más consejos en el enlace de mi perfil."])
        self.assertIn("no cumplía", self.pedidos[1])
        self.assertEqual(p["beats"][0]["t"], self.BIEN[0])  # el gancho que nombra el simulador se descarta
        self.assertTrue(p["beats"][-1]["t"].startswith("Sígueme para"))
        self.assertEqual(reglas.fallos_guion(p), [])

    def test_reel_producto(self):
        cta = brain.producto(JAIME)["cta"].rstrip(".") + "."  # la llamada real del producto (cambia con «Comenta LAPRIQ»)
        fr = self.BIEN[:-1] + ["LAPRIQ te dice en qué curva frenas tarde.", cta]
        p = self.escribir([fr], self.BIEN[:-1] + ["La academia te dice en qué curva frenas tarde.", cta], producto=True, corta=fr)
        self.assertIn("LAPRIQ", p["beats"][-2]["t"])
        self.assertLessEqual(reglas.palabras(p), reglas.MAX_PALABRAS)

    def test_se_acorta(self):
        gordo = [self.BIEN[0]] + [x + " Y esto de aquí es relleno que sobra." for x in self.BIEN[1:-1]] + [self.BIEN[-1]]
        p = self.escribir([self.BIEN], gordo, corta=self.BIEN)
        self.assertLessEqual(reglas.palabras(p), reglas.MAX_PALABRAS)


class Calendario(unittest.TestCase):
    def test_hora(self):
        for n in range(6):
            self.assertEqual(rendimiento.hora_reel({"id": "nadie"}, TZ, [{}] * n), "14:00")

    def test_un_reel_al_dia(self):
        now = datetime(2026, 12, 24, 1, 0, tzinfo=TZ)
        q = [{"tipo": "reel", "status": s, "publishAt": (now + timedelta(days=d, hours=h)).isoformat()}
             for s, d, h in (("hueco", 1, 5), ("scheduled", 1, 13), ("hueco", 2, 13), ("hueco", 2, 15))]
        self.assertTrue(bolsa.un_reel_al_dia(q, now, TZ, lambda *a: None))
        self.assertEqual([x["status"] for x in q], ["scheduled", "hueco"])


class Medidas(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.roots = rendimiento.ROOT, seguidores.ROOT, confianza.ROOT
        rendimiento.ROOT = seguidores.ROOT = confianza.ROOT = Path(self.td.name)

    def tearDown(self):
        rendimiento.ROOT, seguidores.ROOT, confianza.ROOT = self.roots
        self.td.cleanup()

    def test_anuladas(self):
        now = datetime(2026, 12, 24, 12, tzinfo=TZ)
        d = Path(self.td.name) / "content/users/u"
        d.mkdir(parents=True)
        fecha = (now - timedelta(days=4)).isoformat()
        (d / "rendimiento.json").write_text(json.dumps({"posts": {"quitada": {"fecha": fecha, "tipo": "reel", "tema": "x"}}}))
        pedidas = []

        def api(m, p, b):
            pedidas.append(b["path"])
            return {"analytics": {"views": 100, "reach": 90}}
        led = rendimiento.update({"id": "u"}, [{"zernioPostId": "viva", "status": "scheduled", "publishAt": fecha, "tipo": "carrusel", "confianza": "gratis"}], api, lambda *a: None, now)
        self.assertTrue(led["posts"]["quitada"]["anulada"])
        self.assertEqual(led["posts"]["viva"]["confianza"], "gratis")
        self.assertEqual(led["posts"]["viva"]["m"]["views"], 100)
        self.assertFalse([p for p in pedidas if "quitada" in p])
        self.assertEqual(rendimiento.confianza_stats({"id": "u"})["confianza"]["alcance"], 90)

    def test_seguidores(self):
        user = {"id": "u", "social": [{"id": "a1", "platform": "instagram"}]}
        filas = [{"date": f"2026-12-{d:02d}", "followers": 2580 + d} for d in range(1, 21)]
        seguidores.update(user, lambda *a: {"stats": {"a1": filas}}, lambda *a: None)
        self.assertEqual(seguidores.ganados(user), (2600, 7))
        self.assertIn("2600", seguidores.texto(user))

        def falla(*a):
            raise RuntimeError("403")
        self.assertEqual(len(seguidores.update(user, falla, lambda *a: None)["dias"]), 20)


class Confianza(unittest.TestCase):
    def setUp(self):
        self.conf = confianza.load(JAIME)
        self.now = datetime(2026, 12, 24, 1, 0, tzinfo=TZ)
        import rendimiento
        self._rl = rendimiento.load
        rendimiento.load = lambda u: {}  # la prueba no depende de lo que la cuenta haya publicado de verdad
        self.addCleanup(lambda: setattr(rendimiento, "load", self._rl))
        confianza.WEBS.clear()
        for w, u in self.conf["webs"].items():  # la web simulada dice todo lo que se le exige
            confianza.WEBS[u] = confianza._plano(" ".join(f for x in self.conf["piezas"] + self.conf["lineas"] + [self.conf["sello"]] for f in x["exige"].get(w, [])))

    def test_rotacion_y_descanso(self):
        q, vistas = [], []
        for k in range(len(self.conf["piezas"])):
            now = self.now + timedelta(days=9 * k)
            p = confianza.siguiente(JAIME, q, now)
            vistas.append(p["id"])
            q.append({"confianza": p["id"], "status": "scheduled", "publishAt": now.isoformat()})
            self.assertIsNone(confianza.siguiente(JAIME, q, now + timedelta(days=2)))
        self.assertEqual(sorted(vistas), sorted(p["id"] for p in self.conf["piezas"]))

    def test_web_cambiada(self):
        confianza.WEBS[self.conf["webs"]["descargar"]] = "ahora cuesta 5 euros"
        self.assertEqual(confianza.sello(JAIME), "")
        self.assertNotIn(confianza.siguiente(JAIME, [], self.now, lambda *a: None)["id"], ("instalar", "gratis"))

    def test_frase_de_la_app(self):
        for x in self.conf["frases_app"]:
            for u in self.conf["webs"].values():
                confianza.WEBS[u] += " " + confianza._plano(" ".join(f for v in x["exige"].values() for f in v))
        for tema in ("Trail braking", "Vértice tardío", "Presión de neumáticos", "FOV", "Telemetría", "Diferencial", "Algo raro"):
            texto, url = confianza.frase_app(JAIME, tema)
            self.assertTrue(texto.startswith("LAPRIQ") and url.startswith("https://"), tema)
        p = guion("Si frenas mal, pierdes la salida.", "Frena recto.", "Suelta poco a poco.", "LAPRIQ mide tus periféricos.", PROD["cta"] + ".")
        self.assertTrue(confianza.poner_frase(JAIME, p, PROD))
        self.assertEqual(len(p["beats"]), 5)
        self.assertNotIn("periféricos", " ".join(p["guion"]))
        self.assertEqual(reglas.fallos_guion(p, PROD), [])
        cap = confianza.frase_en_pie(JAIME, "Frena mejor\n\nLapriq mide tus periféricos.\n" + PROD["cta"], "Frenada", PROD)
        self.assertNotIn("periféricos", cap)
        self.assertIn(PROD["cta"], cap)

    def test_textos(self):
        for p in self.conf["piezas"]:
            v = confianza.aplicar(JAIME, {}, p)
            self.assertTrue(4 <= len(v["escenas"]) <= 6)
            for e in v["escenas"]:
                self.assertTrue(e["visual"].startswith("CAPTURA https://"), (p["id"], e["titulo"]))
                self.assertLessEqual(len(e["texto"]), 110)
            todo = json.dumps(p, ensure_ascii=False)
            self.assertFalse(reglas.INVENTADO.search(todo) or reglas.PROMESA.search(todo), p["id"])


class BolsaHuecos(unittest.TestCase):
    """Huecos del calendario: historias con guiones de reel y el margen para que Kerbo presente el reel."""
    def setUp(self):
        import daily
        import hf_video
        import stock
        self.td = tempfile.TemporaryDirectory()
        self.daily, self.stock, self.hf = daily, stock, hf_video
        self.orig = (daily.CONTENT, stock.fuente, hf_video.disponible, bolsa.assemble_sin_pc, bolsa.add_slots, bolsa.en_marcha)
        daily.CONTENT = Path(self.td.name)
        (daily.CONTENT / "users" / "u").mkdir(parents=True)
        stock.fuente = lambda user, d: "pexels"
        hf_video.disponible = lambda: False
        bolsa.add_slots = lambda *a, **k: False
        bolsa.en_marcha = lambda user, bid: False
        self.montados = []

        def montar(user, bid, log=print):
            bl = bolsa.load("u")
            b = next(x for x in bl if x["id"] == bid)
            b.update({"status": "lista", "listo": datetime.now().isoformat(timespec="minutes"), "media": ["m.mp4"], "voz_ok": True})
            bolsa.save("u", bl)
            self.montados.append((bid, b["tipo"]))
            return True
        bolsa.assemble_sin_pc = montar

    def tearDown(self):
        (self.daily.CONTENT, self.stock.fuente, self.hf.disponible, bolsa.assemble_sin_pc, bolsa.add_slots, bolsa.en_marcha) = self.orig
        self.td.cleanup()

    def _b(self, bid, tipo, status="pendiente", **kw):
        return {"id": bid, "tipo": tipo, "status": status, "tema": bid, "created": bid, "veo": {"clips": [{"t": "x"}]},
                "beats": [{"t": "Si frenas tarde, pierdes tiempo."}], **kw}

    def test_historia_con_guion_de_reel(self):
        bolsa.save("u", [self._b("r1", "reel"), self._b("r2", "reel")])
        when = (datetime.now(TZ) + timedelta(hours=5)).isoformat()
        queue = [{"id": "h", "tipo": "historia", "status": "hueco", "publishAt": when}]
        bolsa.fill({"id": "u"}, queue, TZ, log=lambda *a: None)
        self.assertEqual(self.montados, [("r1", "historia")])
        self.assertEqual(queue[0]["bolsa"], "r1")
        self.assertEqual(next(b for b in bolsa.load("u") if b["id"] == "r1").get("caption"), "")

    def test_no_se_queda_sin_reels(self):
        bolsa.save("u", [self._b("r1", "reel")])  # con un solo guion de reel, no se gasta en una historia
        when = (datetime.now(TZ) + timedelta(hours=5)).isoformat()
        bolsa.fill({"id": "u"}, [{"id": "h", "tipo": "historia", "status": "hueco", "publishAt": when}], TZ, log=lambda *a: None)
        self.assertEqual(self.montados, [])

    def test_margen_para_kerbo(self):
        (self.daily.CONTENT / "users" / "u" / "kerbo.json").write_text("{}")
        listo = datetime.now().isoformat(timespec="minutes")
        bolsa.save("u", [self._b("r1", "reel", "lista", listo=listo, media=["m.mp4"])])
        lejos = (datetime.now(TZ) + timedelta(hours=20)).isoformat()
        q = [{"id": "h", "tipo": "reel", "status": "hueco", "publishAt": lejos}]
        bolsa.fill({"id": "u"}, q, TZ, log=lambda *a: None)
        self.assertEqual(q[0]["status"], "hueco")  # recién montado y hueco lejano: espera a Kerbo
        cerca = (datetime.now(TZ) + timedelta(hours=2)).isoformat()
        q = [{"id": "h", "tipo": "reel", "status": "hueco", "publishAt": cerca}]
        bolsa.fill({"id": "u"}, q, TZ, log=lambda *a: None)
        self.assertEqual(q[0].get("bolsa"), "r1")  # hueco cercano: no se espera



class BancoConsejos(unittest.TestCase):
    def test_guion_caducado_devuelve_su_consejo(self):
        import tempfile, json as _j
        import brain, bolsa
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "entradas.json"
            f.write_text(_j.dumps([{"d": "2026-11-01", "e": "ZONA MUERTA DEL VOLANTE"}, {"d": "2026-11-01", "e": "TRAIL BRAKING"}]))
            orig = brain._entradas_file
            brain._entradas_file = lambda u: f
            try:
                b = [{"id": "b-1", "status": "pendiente", "created": "2026-11-01", "entrada": "Zona muerta del volante"},
                     {"id": "b-2", "status": "descartada", "created": "2026-11-01", "entrada": "TRAIL BRAKING"},
                     {"id": "b-3", "status": "lista", "created": "2026-11-01", "entrada": "X"}]
                quedan = bolsa.prune(b, "2026-12-24", {"id": "u"})
                self.assertEqual([x["id"] for x in quedan], ["b-3"])
                self.assertEqual([x["e"] for x in _j.loads(f.read_text())], ["TRAIL BRAKING"])
            finally:
                brain._entradas_file = orig


class TemasSinTratar(unittest.TestCase):
    def test_no_ofrece_como_nuevo_lo_ya_publicado(self):
        import json as _j
        with tempfile.TemporaryDirectory() as td:
            ud = Path(td)
            (ud / "queue.json").write_text(_j.dumps([{"tema": "Subviraje en curvas", "publishAt": "2026-01-02T14:00:00+01:00", "status": "published"}]))
            (ud / "bolsa.json").write_text("[]")
            orig_k, orig_f = brain.knowledge_topics, brain._entradas_file
            brain.knowledge_topics = lambda u: ["Subviraje (el morro no gira)", "Banderas", "Zona muerta del volante"]
            (ud / "entradas.json").write_text(_j.dumps([{"d": "2026-01-01", "e": "ZONA MUERTA DEL VOLANTE"}]))
            brain._entradas_file = lambda u: ud / "entradas.json"
            try:
                txt = brain.rotation_text(ud, {"id": "u"})
            finally:
                brain.knowledge_topics, brain._entradas_file = orig_k, orig_f
            linea = [l for l in txt.splitlines() if "aún no se han tratado" in l][0]
            self.assertIn("Banderas", linea)
            self.assertNotIn("Subviraje", linea)
            self.assertNotIn("Zona muerta", linea)


class BolsaLlena(unittest.TestCase):
    def test_bolsa_llena_no_gasta_consejos(self):
        import daily, veo, reglas as rg
        with tempfile.TemporaryDirectory() as td:
            orig = (daily.CONTENT, veo.plan_clips, rg.fallos_guion, brain._entradas_file)
            daily.CONTENT = Path(td)
            (Path(td) / "users" / "u").mkdir(parents=True)
            f = Path(td) / "entradas.json"
            f.write_text(json.dumps([{"d": "2026-12-24", "e": "BANDERAS"}]))
            brain._entradas_file = lambda u: f
            veo.plan_clips = lambda p: [{"t": "x"}]
            rg.fallos_guion = lambda *a, **k: []
            try:
                bl = [{"id": f"b-2026-12-1{i}-01-reel", "tipo": "reel", "status": "pendiente"} for i in range(8)] + \
                     [{"id": f"b-2026-12-2{i}-01-historia", "tipo": "historia", "status": "pendiente"} for i in range(6)]
                bolsa.save("u", bl)
                bolsa.add({"id": "u"}, [{"tipo": "reel", "tema": "Banderas", "entrada": "BANDERAS", "beats": []}], "2026-12-24", lambda *a: None)
                self.assertFalse(any(x.get("tema") == "Banderas" for x in bolsa.load("u")))
                self.assertEqual(json.loads(f.read_text()), [])
            finally:
                daily.CONTENT, veo.plan_clips, rg.fallos_guion, brain._entradas_file = orig


class Limpieza(unittest.TestCase):
    """Reglas que se repiten o se contradicen: se retiran las aprendidas, nunca las notas del dueño."""
    MEM = {"aprendizajes": ["Los ganchos «Si haces X, pierdes Y» duplican la retención", "Los reels de 60‑75 palabras funcionan bien; no recortar demasiado",
                            "Reels de más de 75 palabras retienen menos", "Publica carruseles los martes"],
           "que_evitar": ["Reels de 90 palabras", "Publicar carruseles los martes por la tarde"], "promesas_pendientes": ["Cerrar con «Mañana vemos otro tip de telemetría»"]}

    def pasar(self, respuesta, notas=(), mem=None):
        orig, self.llamadas = brain.writer_json, []

        def ia(prompt, *a, **k):
            self.llamadas.append(prompt)
            return respuesta
        brain.writer_json = ia
        mem = mem or json.loads(json.dumps(self.MEM))
        try:
            return limpieza.pasar(mem, list(notas), "", lambda *a: None, hoy="2027-01-02"), mem
        finally:
            brain.writer_json = orig

    def num(self, trozo):
        return int(next(l for l in self.llamadas[-1].splitlines() if trozo in l and l[0].isdigit()).split(".")[0])

    def test_choques_con_las_reglas_fijas(self):
        _, mem = self.pasar({"parejas": []})
        self.assertEqual(len(mem["aprendizajes"]), 3)
        self.assertIn("Reels de más de 75 palabras retienen menos", mem["aprendizajes"])
        self.assertEqual(mem["promesas_pendientes"], [])
        self.assertEqual(len(mem["que_evitar"]), 2)  # «evita 90 palabras» no contradice nada
        self.assertEqual({x["motivo"] for x in mem["reglas"]["quitadas"]}, {"choca"})

    def test_repetidas(self):
        self.assertTrue(limpieza.repetida("Publicar los reels a las 14:00 siempre", "Siempre publicar reels a las 14:00"))
        self.assertFalse(limpieza.repetida("Publicar los reels a las 14:00", "Publicar los reels a las 20:30"))
        self.assertFalse(limpieza.repetida("Nombra el simulador en el gancho", "No nombra el simulador en el gancho"))

    def test_la_ia_no_manda_sobre_el_dueno(self):
        nota = "Los martes solo historias"
        self.pasar({"parejas": []}, [nota])
        a, b = self.num("Publica carruseles"), self.num(nota)
        _, mem = self.pasar({"parejas": [{"quitar": b, "queda": a, "tipo": "choca"}]}, [nota])  # del revés: se corrige
        self.assertNotIn("Publica carruseles los martes", mem["aprendizajes"])
        self.assertEqual(mem["reglas"]["avisos"], [])
        _, mem = self.pasar({"parejas": [{"quitar": b, "queda": 1, "tipo": "choca"}]}, [nota])
        self.assertEqual(mem["reglas"]["avisos"][0]["t"], nota)  # solo se avisa

    def test_respuesta_rara_no_vacia_la_memoria(self):
        todas = {"parejas": [{"quitar": i, "queda": 1, "tipo": "choca"} for i in range(6, 11)] + [{"quitar": 99, "queda": 1, "tipo": "choca"}, {"quitar": "x"}, 7]}
        _, mem = self.pasar(todas)
        self.assertGreaterEqual(sum(len(mem[k]) for k in limpieza.LISTAS), 3)

    def test_no_repite_el_trabajo(self):
        _, mem = self.pasar({"parejas": []})
        cambio, mem = self.pasar({"parejas": []}, mem=mem)
        self.assertFalse(cambio or self.llamadas)
        _, mem = self.pasar({"otra": "cosa"})  # la IA no contesta bien: no se insiste hasta mañana
        cambio, mem = self.pasar({"parejas": []}, mem=mem)
        self.assertFalse(cambio or self.llamadas)
        self.assertIn("60‑75", limpieza.retiradas(mem))


class Verificador(unittest.TestCase):
    """El último del equipo: no escribe, solo da el visto bueno o lo devuelve."""
    SABER = "FRENADA: frena recto y suelta el freno poco a poco al girar."

    def control(self, verificador, arreglo=None, saber=SABER):
        cola, orig = list(verificador), brain.writer_json

        def ia(prompt, *a, **k):
            if prompt.startswith("Eres el VERIFICADOR"):
                return cola.pop(0)
            return {"frases": arreglo or {}}
        brain.writer_json = ia
        p = guion("Si frenas girando, pierdes agarre delante.", "Suelta el freno de golpe al girar.", "Sígueme para frenar mejor en cada curva.")
        try:
            return brain.control_final(p, None, "", lambda *a: None, saber), p
        finally:
            brain.writer_json = orig

    def test_ok_y_sin_revisar(self):
        self.assertEqual(self.control([{"fallos": []}])[0], "ok")
        self.assertEqual(self.control([{"nada": 1}])[0], "sin revisar")
        self.assertEqual(self.control([], saber="")[0], "sin revisar")
        self.assertEqual(self.control([{"fallos": [{"n": 3, "motivo": "x"}, {"n": "z"}]}])[0], "ok")  # el cierre no se juzga

    def test_arregla_solo_lo_marcado(self):
        mal = {"fallos": [{"n": 2, "motivo": "es al revés"}]}
        r, p = self.control([mal, {"fallos": []}], {"1": "No toques esto.", "2": "Suelta el freno poco a poco al girar."})
        self.assertEqual(r, "arreglado")
        self.assertEqual(p["guion"][:2], ["Si frenas girando, pierdes agarre delante.", "Suelta el freno poco a poco al girar."])

    def test_no_pasa_lo_que_sigue_mal(self):
        mal = {"fallos": [{"n": 2, "motivo": "es al revés"}]}
        self.assertEqual(self.control([mal, mal], {"2": "Suelta el freno muy rápido al girar."})[0], "falla")
        self.assertEqual(self.control([mal], {"2": "Suelta un 40 % del freno."})[0], "falla")  # cifra inventada: no se acepta
        self.assertEqual(self.control([mal, {"x": 1}], {"2": "Suelta el freno despacio al girar."})[0], "falla")  # nadie ha confirmado el arreglo

    def test_lo_que_falla_no_entra_en_la_bolsa(self):
        import daily
        import veo
        with tempfile.TemporaryDirectory() as td:
            orig = (daily.CONTENT, veo.plan_clips, brain._entradas_file)
            daily.CONTENT, f = Path(td), Path(td) / "entradas.json"
            (Path(td) / "users" / "u").mkdir(parents=True)
            f.write_text(json.dumps([{"d": "2027-01-02", "e": "FRENADA"}]))
            brain._entradas_file, veo.plan_clips = (lambda u: f), (lambda p: [{"t": "x", "prompt": "y"}])
            try:
                fr = ("Si frenas girando, pierdes agarre.", "Frena recto.", "Sígueme para frenar mejor en cada curva.")
                malo = {**guion(*fr, tema="Mala"), "entrada": "FRENADA", "equipo": {"verifica": "falla", "fallos": ["es al revés"]}}
                bueno = {**guion(*fr, tema="Buena"), "equipo": {"verifica": "ok"}}
                bolsa.add({"id": "u"}, [malo, bueno], "2027-01-02", lambda *a: None)
                self.assertEqual([x["tema"] for x in bolsa.load("u")], ["Buena"])
                self.assertEqual(bolsa.summary("u")[0]["equipo"], {"verifica": "ok"})
                self.assertEqual(json.loads(f.read_text()), [])
            finally:
                daily.CONTENT, veo.plan_clips, brain._entradas_file = orig


class Insertos(unittest.TestCase):
    def test_elige_del_guion_y_nunca_gancho_ni_final(self):
        import estudio, shutil as _sh
        orig = _sh.which
        estudio.shutil.which = lambda x: "/usr/bin/node"
        try:
            marcados = 0
            for k in range(60):
                segs = [{"t": "Si frenas tarde pierdes la curva."}, {"t": "Baja la presión un 30 % al girar"},
                        {"t": "Frena, suelta y gira antes"}, {"t": "Sígueme para más."}]
                if estudio.elegir({"id": "u-test"}, f"b-{k}", "reel", segs, lambda *a: None):
                    marcados += 1
                    con = [i for i, x in enumerate(segs) if x.get("inserto")]
                    self.assertEqual(len(con), 1)
                    self.assertNotIn(con[0], (0, 3))
                    e = segs[con[0]]["inserto"]
                    self.assertIn(e["estilo"], estudio.ESTILOS)
                    if e["tipo"] == "dato":
                        self.assertEqual(e["hasta"], 30)
            self.assertTrue(10 < marcados < 50)  # solo en parte de los reels
        finally:
            estudio.shutil.which = orig

    def test_no_inventa(self):
        import estudio
        self.assertIsNone(estudio._dato("El neumático trabaja mejor caliente"))
        self.assertIsNone(estudio._verbos("Frena con calma"))


class AnunciosYApp(unittest.TestCase):
    """La app se vigila sola y los anuncios solo dicen lo que su web demuestra."""
    PAG = '''<b data-latest>1.5.0</b><div class="vgroup is-latest" id="v150"><span>Versión 1.5.0</span><time datetime="2027-01-30">x</time>
<p class="vgroup__sum">Resumen.</p><article class="post"><figure><img src="../assets/img/a.jpg" alt=""><figcaption>Pie</figcaption></figure>
<span class="post__kicker">Radio</span><h3>Una radio que te conoce</h3><p>Texto uno.</p></article>
<article class="post"><span class="post__kicker">Aula</span><h3>Lecciones más cortas</h3><p>Texto dos.</p></article>
<article class="post"><span class="post__kicker">Arreglo</span><h3>Un arreglo</h3><p>Nada.</p></article></div>
<div class="vgroup" id="v141"><span>Versión 1.4.1</span><article><h3>Otra</h3><p>B</p></article></div>'''

    def test_lee_novedades(self):
        import app_vigila
        v, g = app_vigila.leer_novedades(self.PAG, "https://x.dev/novedades/")
        self.assertEqual((v, [x["version"] for x in g], len(g[0]["piezas"])), ("1.5.0", ["1.5.0", "1.4.1"], 3))
        self.assertEqual(g[0]["piezas"][0]["imagen"], "https://x.dev/assets/img/a.jpg")
        self.assertEqual(g[0]["piezas"][0]["texto"], "Texto uno.")

    def test_anuncio_de_version_solo_con_la_web(self):
        import anuncios
        import app_vigila
        _, g = app_vigila.leer_novedades(self.PAG, "https://x.dev/novedades/")
        p = anuncios.de_version({"novedades": g})
        self.assertEqual(len(p["lineas"]), len(p["escenas"]))
        self.assertEqual(p["lineas"][1:3], ["Una radio que te conoce.", "Lecciones más cortas."])
        self.assertNotIn("arreglo", " ".join(p["lineas"]).lower())
        self.assertIsNone(anuncios.de_version({"novedades": g[1:]}))

    def test_funcion_retirada_aparta_el_anuncio(self):
        import anuncios
        app = {"funciones": [{"id": "hud", "vigente": False}, {"id": "curvas"}]}
        self.assertEqual(anuncios.sirve({"usa": ["hud"]}, app), ["hud"])
        self.assertEqual(anuncios.sirve({"usa": ["curvas"]}, app), [])

    def test_nada_de_la_app_sin_cifrar(self):
        """El repositorio es público: los guiones, escenas, clips y vídeos de los anuncios solo pueden estar sellados."""
        import subprocess
        from pathlib import Path
        raiz = Path(__file__).resolve().parent.parent
        fs = subprocess.run(["git", "ls-files"], cwd=raiz, capture_output=True, text=True).stdout.split("\n")
        self.assertEqual([f for f in fs if f.endswith("/anuncios.json") or f.startswith("estudio/anuncio") or "/anuncios/" in f or "/v141_" in f], [])
        for f in (raiz / "content" / "users").glob("*/*.sellado"):
            self.assertEqual(f.read_bytes()[:8], b"AGSELLO1")

    def test_hueco_no_pisa_otra_publicacion(self):
        import anuncios
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Madrid")
        ahora = datetime(2027, 1, 2, 3, tzinfo=tz)
        dia = lambda n: (ahora + timedelta(days=n)).replace(hour=14).isoformat()  # noqa: E731
        cola = [{"tipo": "reel", "status": "scheduled", "publishAt": dia(0)}, {"tipo": "carrusel", "status": "hueco", "publishAt": dia(1)},
                {"tipo": "reel", "status": "hueco", "publishAt": dia(3)}]
        q, c = anuncios.hueco(cola, ahora, ahora, "14:00", tz)
        self.assertEqual((q, c.day), (None, 4))
        q, c = anuncios.hueco(cola + [{"tipo": "reel", "status": "scheduled", "publishAt": dia(2)}], ahora, ahora, "14:00", tz)
        self.assertEqual((q["publishAt"], c.day), (dia(3), 5))


class PromesasFalsas(unittest.TestCase):
    def test_enlace_no_es_de_consejos(self):
        self.assertTrue(reglas.PROMESA.search("Tienes más consejos para mejorar tus tiempos en el enlace de mi perfil"))
        self.assertFalse(reglas.PROMESA.search("Comenta LAPRIQ y te paso el enlace por privado"))

class HuecoDeCarrusel(unittest.TestCase):
    def test_pasa_a_reel(self):
        from datetime import datetime, timedelta, timezone

        import bolsa
        now = datetime.now(timezone.utc)
        f = lambda h: (now + timedelta(hours=h)).isoformat()  # noqa: E731
        q = [{"tipo": "carrusel", "status": "hueco", "publishAt": f(5), "redes": ["IG"]}, {"tipo": "carrusel", "status": "scheduled", "publishAt": f(50)},
             {"tipo": "reel", "status": "scheduled", "publishAt": f(-100), "redes": ["IG", "TikTok"], "tiktokAt": f(5)}]
        self.assertTrue(bolsa.carruseles_vacios(q, now, lambda *_: None))
        self.assertEqual([x["tipo"] for x in q], ["reel", "carrusel", "reel"])
        self.assertNotIn("redes", q[0])
        self.assertTrue(bolsa.tiktok_ocupado(q, q[0]))
        self.assertFalse(bolsa.carruseles_vacios(q, now, lambda *_: None))


class Visor(unittest.TestCase):
    """Los vídeos sin publicar van cifrados y nunca se pierde ninguno."""

    def test_ida_y_vuelta(self):
        import json as _j
        import os as _o
        import subprocess
        import tempfile
        from pathlib import Path

        import visor
        antes = (visor.ROOT, visor.MEDIA)
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            visor.ROOT, visor.MEDIA, visor._claves["u_x"] = r, r / "docs" / "media", _o.urandom(32)
            try:
                git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=r, check=True, capture_output=True, text=True).stdout  # noqa: E731
                git("init", "-q")
                b = visor.MEDIA / "u_x" / "bolsa"
                for n in ("visto", "futuro", "borrar"):
                    (b / n).mkdir(parents=True)
                    (b / n / "video.mp4").write_bytes(n.encode() * 50)
                (r / "content/users/u_x").mkdir(parents=True)
                (r / "content/users/u_x/queue.json").write_text(_j.dumps([
                    {"status": "scheduled", "publishAt": "2020-01-01T10:00:00+00:00", "media": ["media/u_x/bolsa/visto/video.mp4"]},
                    {"status": "scheduled", "publishAt": "2999-01-01T10:00:00+00:00", "media": ["media/u_x/bolsa/futuro/video.mp4"]}]))
                git("add", "-A"); git("commit", "-qm", "a")
                visor.migrar(lambda *_: None); git("add", "-A"); git("commit", "-qm", "b")
                self.assertEqual(sorted(x for x in git("ls-files", "docs").split()), [f"docs/media/u_x/bolsa/{x}" for x in ("borrar/video.mp4.sellado", "futuro/video.mp4.sellado", "visto/video.mp4")])
                igual = (b / "futuro/video.mp4.sellado").read_bytes()
                visor.abrir(lambda *_: None)
                self.assertEqual((b / "futuro/video.mp4").read_bytes(), b"futuro" * 50)
                (b / "borrar/video.mp4").unlink()
                (b / "nuevo").mkdir(); (b / "nuevo/video.mp4").write_bytes(b"n")
                visor.guardar(lambda *_: None)
                self.assertEqual((b / "futuro/video.mp4.sellado").read_bytes(), igual)
                self.assertEqual(sorted(str(x.relative_to(b)) for x in b.rglob("*") if x.is_file()), ["futuro/video.mp4.sellado", "nuevo/video.mp4.sellado", "visto/video.mp4"])
                visor.guardar(lambda *_: None)  # repetirlo no borra nada
                self.assertTrue((b / "futuro/video.mp4.sellado").exists())
            finally:
                visor.ROOT, visor.MEDIA = antes
                visor._claves.pop("u_x", None)


if __name__ == "__main__":
    unittest.main(verbosity=1)
