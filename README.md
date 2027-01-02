# 🧠 Agencia de marketing IA

Una agencia de marketing que funciona sola para varias personas a la vez:

1. **Planifica la semana** como una agencia de verdad: qué días publicar y cuáles descansar, qué formato usar (reel, historia, post o carrusel) y a qué hora, sin saturar a la audiencia.
2. **Crea el contenido:** textos, imágenes con IA, vídeos animados, **locución** cuando el vídeo explica algo y **música** acorde a cada pieza.
3. **Publica en Instagram, TikTok y YouTube** de cada persona a la hora elegida, sin que nadie tenga que abrir nada.

Cada persona solo tiene que **entrar en la web con un código de invitación**, pegar su web para que la agencia saque su ADN de marca y conectar sus redes con un clic (cualquier cuenta de Instagram, TikTok o YouTube). La IA, las imágenes y la publicación usan **tus** claves, que están guardadas en el servidor y nunca llegan al navegador.

```
 Web (GitHub Pages)  ──►  Servidor (Cloudflare Worker)  ◄──  GitHub Actions
 cada persona entra,      guarda tus claves, cuentas,        planifica, crea los vídeos
 configura su marca y     marcas y tokens de Instagram       y publica a su hora
 conecta Instagram
```

Todo funciona con planes gratuitos: GitHub Actions y Pages, Cloudflare Workers, Groq, Pollinations, las voces de Microsoft (edge-tts) y y [Zernio](https://zernio.com) para publicar en redes (gratis para las 2 primeras cuentas conectadas, publicaciones ilimitadas).

---

## 🛠️ Puesta en marcha (solo tú, una vez)

### 1. Servidor (Cloudflare Workers, gratis)
Necesitas Node.js instalado y una cuenta gratuita de Cloudflare.

**Opción rápida (recomendada):** un instalador lo hace todo y te va pidiendo las claves:
```bash
cd worker
npm install
npm run setup
```

**Opción manual:**
```bash
cd worker
npm install
npx wrangler login
npx wrangler kv namespace create KV        # copia el "id" que te devuelve en wrangler.toml
npx wrangler secret put GROQ_API_KEY       # tu clave de console.groq.com
npx wrangler secret put POLLINATIONS_TOKEN # opcional: token gratis de enter.pollinations.ai
npx wrangler secret put ADMIN_TOKEN        # inventa una contraseña larga (la usará GitHub Actions)
npx wrangler secret put INVITE_CODES       # códigos de invitación separados por comas: "jaime-2026,laura-7f3k"
npx wrangler deploy
```
Al terminar te dará una dirección como `https://agencia-marketing.TU-SUBDOMINIO.workers.dev`.
- Revisa en `worker/wrangler.toml` que `APP_URL` y `APP_ORIGINS` apunten a tu GitHub Pages.
- Pon esa dirección en **`docs/config.json`** (campo `api`) y súbelo.

### 2. Redes sociales (Zernio, recomendado)
Zernio hace de intermediario aprobado por Instagram, TikTok y YouTube, así que **cualquier cuenta** se conecta con un clic, sin apps de Meta ni revisiones.
1. Crea una cuenta gratis en [zernio.com](https://zernio.com) y genera una **API key** (*Settings → API Keys*).
2. Guárdala en el servidor y vuelve a desplegar:
   ```bash
   cd worker
   npx wrangler secret put ZERNIO_API_KEY
   npx wrangler deploy
   ```
3. Listo: en la web, **👤 Cuenta → 📲 Redes sociales → ＋ Instagram / ＋ TikTok / ＋ YouTube**.

Cada persona tiene su propio perfil en Zernio. La agencia sube los vídeos e imágenes y deja cada pieza **programada** a su hora: reels y vídeos van a las tres redes (TikTok y YouTube solo admiten vídeo), posts, carruseles e historias solo a Instagram.

### 3. Que la agencia arranque al momento (recomendado)
GitHub a veces retrasa horas (o no lanza) las tareas programadas de un repositorio nuevo. Con este token el servidor pone a trabajar a la agencia en cuanto alguien pulsa un botón en la app, y cada mañana lanza la planificación diaria:
1. github.com → *Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token*.
2. *Repository access*: **Only select repositories** → `marketing-agency`. *Permissions → Actions*: **Read and write**. Caducidad: la que quieras (al caducar, crea otro).
3. Guárdalo en el servidor y despliega:
   ```bash
   cd worker
   npx wrangler secret put GITHUB_TOKEN
   npx wrangler deploy
   ```

### 2b. Alternativa: app propia de Meta (solo Instagram, opcional)
Meta ya no permite en apps nuevas el inicio de sesión "solo Instagram". Se usa el **inicio de sesión unificado** (Facebook Login para empresas):
1. developers.facebook.com → crea una app con el caso de uso **Administrar mensajes y contenido en Instagram** y vincúlala a tu porfolio empresarial.
2. En *Casos de uso → API de Instagram → API setup with Unified login*: crea la configuración (plantilla) y registra la URL de redirección
   `https://TU-WORKER.workers.dev/auth/instagram/callback`.
3. Guarda en el servidor el **secreto de la app** (*Configuración de la app → Información básica → Clave secreta*):
   `npx wrangler secret put IG_APP_SECRET`
   (El ID de la app y el de la configuración ya vienen en `worker/src/index.js`; si creas otra app, cámbialos con las variables `IG_APP_ID` y `META_CONFIG_ID`).
4. Mientras la app no pase la revisión de Meta, solo pueden conectarse personas con un **rol en la app** (*Roles de la app → Roles → Testers*). Cada persona necesita una cuenta de Instagram **profesional** vinculada a un porfolio empresarial que administre.

Los tokens de este sistema no caducan.

### 3. GitHub
- **Settings → Pages → Source: GitHub Actions.** Tu web queda en `https://jaimelpdev.github.io/marketing-agency/`.
- **Settings → Secrets and variables → Actions:**
  - Secretos: `GROQ_API_KEY`, `AGENCIA_ADMIN_TOKEN` (la misma contraseña que `ADMIN_TOKEN`) y, si quieres, `POLLINATIONS_TOKEN`.
  - Variable: `AGENCIA_API` = la dirección de tu Worker.
- Sube pistas de música libres de derechos a `assets/music/<ambiente>/`. Los ambientes son `energetica`, `chill`, `epica`, `emotiva`, `divertida` y `tension`; con 2 o 3 pistas por carpeta basta.

### 4. Invitar a alguien
Pásale la dirección de la web y uno de tus códigos de invitación. Cada código sirve una sola vez. También puedes crear códigos nuevos al momento:
```bash
curl -X POST -H "Authorization: Bearer TU_ADMIN_TOKEN" https://agencia-marketing.TU-SUBDOMINIO.workers.dev/admin/invite
```

---

## 👤 Para quien usa la agencia (2 minutos)
1. Abre la web y entra con tu **código de invitación** y tu nombre.
2. Pega tu web y pulsa **Analizar mi marca**. Revisa el ADN de marca y pulsa **Todo listo**.
3. Pulsa **Conectar Instagram**.
4. ¡Listo! En **👤 Cuenta** puedes:
   - pausar o activar el piloto automático;
   - poner el máximo de publicaciones por semana y por día;
   - elegir qué formatos puede usar;
   - ver lo programado y lo publicado.

Guarda tu **clave de acceso** (en Cuenta) para entrar desde otro dispositivo.

---

## 🔁 Cómo funciona cada día
- **🧠 Planificar** (cada mañana): para cada persona con Instagram conectado y el piloto automático activado, si no le quedan piezas programadas más allá de mañana, planifica su próxima semana y crea todo el contenido.
- **📤 Publicar** (cada 20 minutos): publica lo que ya toca, a través del servidor. Si algo falla, lo reintenta hasta 4 veces. La app muestra el estado de cada pieza.
- Los archivos ya publicados se borran solos a los 10 días.
- Para lanzarlo a mano: *Actions → 🧠 Planificar → Run workflow*. Puedes elegir una sola persona y forzar un plan nuevo.
- Para probar sin publicar: crea la variable `DRY_RUN` con valor `1`.

## 🔊 Sonido
- En **👤 Cuenta → Sonido de los vídeos** cada persona elige: 🤖 que decida la agencia, 🎙 solo voz, 🎵 solo música o 🎙+🎵 voz y música.
- **Voz:** locuciones neuronales gratuitas de Microsoft (edge-tts), con el guion que escribe la agencia.
- **Música:** si pones tus pistas en `assets/music/<ambiente>/` (energetica, chill, epica, emotiva, divertida, tension) se usan esas. Si no, la agencia busca **canciones reales con licencia libre para uso comercial** (CC0 o CC BY, sobre todo de Jamendo, a través de Openverse) según el ambiente de cada vídeo, empieza la canción ya dentro (sin la intro lenta) y nivela el volumen. Con CC BY se acredita al artista en el texto del post; el vídeo no lleva marca de agua. Las historias, que no tienen texto, solo usan canciones CC0 (sin obligación de acreditar). Las pistas se guardan en `content/music/` y se van reutilizando.

## 🎬 Modo Faceless (estilo principal de reels e historias)
El estilo que más visitas da en vídeo corto sin cara: **imágenes generadas con IA a pantalla completa** (9:16) que cambian cada 2-3 segundos con movimiento suave de cámara, **voz narrando** de principio a fin con música baja de fondo, y **subtítulos grandes en el centro** palabra a palabra, con la palabra que se dice resaltada y contorno fuerte. Sin títulos, pegatinas, gráficos ni marcos.
- **Guion:** narración continua de 15-22 s en segunda persona, con tono de quien quiere enseñar. Gancho en el primer segundo y medio, 90% de valor real del nicho y cierre invitando a seguir la cuenta. Solo 1 de cada 4 vídeos menciona el enlace del perfil, y de forma natural. Se mantiene la regla anti-inventos.
- **Imagen = lo que se dice:** la narración se trocea en frases y cada una lleva su propia imagen, que muestra literalmente lo que dice esa frase, con un estilo visual común (plano, luz, paleta) y las mismas personas, objetos y lugar en todo el vídeo. Sirve para cualquier negocio: una academia, una tienda o un hotel.
- Se usa en todos los reels e historias; carruseles y posts siguen con su diseño, pero sus imágenes también pasan por el director de arte. Se cambia en **Ajustes → Estilo de vídeo: Faceless (recomendado) / Clásico**.
- Con `POLLINATIONS_TOKEN` las imágenes se generan mucho más rápido (sin él, unos 15 s por imagen).

## 📷 Fotos reales y diseño «cine»
- **Diseño cine (el principal):** foto real a pantalla completa con movimiento de cámara, degradado y tipografía grande abajo a la izquierda, sin pegatinas ni adornos. Lo usan dos de cada tres piezas; el resto alterna los demás diseños, donde la foto aparece como tarjeta enmarcada.
- **De dónde salen las fotos**, por orden: 1) **tus fotos** (pestaña *Marca → 📸 Fotos de tu marca*: productos, equipo, local; hasta 24, con una descripción para que la agencia sepa cuándo usar cada una); 2) **fotos reales de banco de imágenes** (Pexels, gratis y sin atribución) si existe el secreto `PEXELS_API_KEY`; 3) imágenes generadas con IA.
- **Activar Pexels:** crea una clave gratis en pexels.com/api y añádela en GitHub → *Settings → Environments → github-pages → Add secret* con el nombre `PEXELS_API_KEY`.
- Sirve para cualquier negocio: la agencia pide para cada escena una foto concreta (una persona haciendo algo, un producto, un lugar) según la marca.

## 🚀 Contenido para enganchar
- **Subtítulos dinámicos** palabra a palabra, sincronizados con la voz (la palabra que se dice se ilumina en el color de tu marca), porque la mayoría ve los vídeos sin sonido.
- **Gancho con impacto:** tras la portada, el texto entra de golpe con destello, sacudida y rayos; confeti en el cierre.
- **Guiones pensados para retener:** fórmulas de gancho probadas, bucle abierto ("el último es el mejor"), re-enganche a mitad, final con recompensa y CTA de comentar una palabra clave.
- **6 diseños de pantalla** que se van alternando para que dos reels, historias o carruseles no se parezcan: clásico, lista (un top que se va desvelando con lo que falta oculto), tarjetas que entran deslizando, chat en burbujas (estilo POV), panel dividido con número gigante y mascota, y subtítulos enormes palabra a palabra. Los posts alternan entre clásico, tarjeta y dividido. La agencia nunca repite el diseño de la última pieza del mismo tipo.
- **8 aspectos (direcciones de arte)** que sustituyen al fondo oscuro de siempre: brutal (color plano, formas con borde grueso y marco), malla de gradientes, cómic (rayos y trama de puntos), retro (sol y rejilla), papel (hoja, cinta y garabatos), noche (orbes de luz), bandas diagonales y olas. Cada uno se combina con **8 paletas de color vivas** y **4 tratamientos de texto** (contorno, sombra dura, cajas, inclinado): 256 aspectos que, cruzados con las 2.304 plantillas, dan **más de 500.000 combinaciones**. Tu color de marca se mantiene en los resaltados. Dos piezas seguidas nunca repiten aspecto ni paleta. Se desactiva en *Personaliza → Aspecto llamativo*.
- **2.304 plantillas visuales** combinables con los 6 diseños: 8 fondos animados (rayos, rejilla, puntos, ondas, rayas, burbujas, líneas de velocidad o liso) × 6 tratamientos de color × 4 estilos de resaltado × 4 transiciones (barrido, persiana, iris, destello) × 3 estilos de subtítulos. Cada pieza estrena una plantilla que no se ha usado antes y cambia fondo, color y transición respecto a la anterior.
- **Voz:** 9 voces a elegir en la app (españolas, mexicanas y multilingües más expresivas), ritmo y tono según la pieza, y procesado de "micro de creador" (ecualización, compresión y brillo). Los guiones se escriben para sonar hablados.
- **Música:** 12 estilos (energética, hip hop, rock, electrónica, funk, latina, chill, épica, emotiva, divertida, tensión, ambiental), búsquedas variadas y sin repetir canción en las últimas 30 piezas.
- **Pantalla llena y con profundidad:** texto y gráfico se reparten por toda la zona visible (sin media pantalla vacía), los gráficos son más grandes y llevan un foco de luz detrás, y al menos la mitad de los vídeos usan una imagen generada por escena como fondo, con movimiento de cámara.
- **Avisos de retención:** en vídeos de 3 o más consejos aparece «⏳ Quédate · el nº N es el mejor» con puntos de progreso, y el último consejo entra con el sello «🔥 El mejor».
- **Variedad obligatoria:** cada pieza usa un formato narrativo distinto (top, mito vs realidad, POV, antes y después, reto, comparativa, polémica…) y la agencia alterna estilo, fondo, animación del texto, música y gráficos para que ningún día se parezca al anterior.

## 🧠 Memoria y estrategia de marca
La agencia piensa en dos pasos:
1. **Director de estrategia (una vez por semana):** revisa los resultados reales de tus redes (me gusta y comentarios), lo publicado, su memoria anterior y tus notas, y decide la **fase de la marca** (descubrimiento → confianza → comunidad → conversión), el **objetivo del mes**, el **arco de la semana**, la **mezcla** de piezas por objetivo (la promoción del producto sube poco a poco), las **series** recurrentes con sus episodios, lo que funciona y lo que hay que evitar, las **promesas** pendientes y las ideas guardadas.
2. **Planificador:** crea las piezas siguiendo esa estrategia, con al menos una pieza de comunidad por semana y la marca apareciendo de forma natural.

Todo se guarda en `content/users/<id>/memoria.json` y se ve en **👤 Cuenta → 🧠 Memoria de la agencia**, donde también puedes dejar **notas** que la agencia respeta siempre (o decírselo al chat: «recuerda que…»). Los reels de una serie llevan su sello («🎬 El error de la semana · EP 3»).

## 💬 Chat con la agencia
Botón 💬 en la web: pídele una publicación al momento ("hazme un reel del trail braking para las 21:00"), ideas, qué hay programado, que rehaga algo, que pause o cambie los ajustes. Cada acción sale como una tarjeta con **✅ Hacerlo** para que nada se publique sin tu confirmación. Las publicaciones pedidas se crean con el mismo motor (vídeo, voz, música, portada) y se programan en tus redes.

## 🔎 No repetir contenido
Antes de planificar, la agencia lee las últimas publicaciones de cada red conectada (Instagram, TikTok y YouTube, **incluido lo que subiste a mano**) con sus me gusta y comentarios, y lo junta con lo que ya creó o programó ella. Con eso evita repetir temas, ganchos o enfoques, y aprovecha lo que mejor funciona con ángulos nuevos.

## 🎬 Vídeos animados
- **Gráficos animados en cada consejo** (como los creadores de vídeos educativos): comparación ❌/✅ que entra deslizando, checklist que se va marcando, velocímetro con aguja, barra de progreso, ruta con el coche recorriéndola, diana con flecha y contador. La agencia elige el que mejor explica cada escena.
- **Transiciones** con barrido de color entre escenas, zoom de impacto, acercamiento lento de cámara y partículas de fondo.
- **Efectos de sonido** sincronizados (whoosh en las transiciones, pop al aparecer pegatinas, ding al marcar un paso, golpe de la flecha), mezclados por debajo de la voz y la música.
- Los guiones siguen el estilo de los mejores reels: gancho en el primer segundo, una idea por escena y cierre con recompensa.
- Todo se puede desactivar en *Personaliza*.

## 🏎️ Pegatinas animadas y portadas
- En cada pieza la agencia elige de 3 a 5 emojis que ilustran el tema (por ejemplo 🏎️ 🏁 🛞 para tips de conducción) y salen en el vídeo **recortados como pegatinas** (borde blanco y sombra): rebotan, flotan, aparecen con un pop y los vehículos **cruzan la pantalla** con líneas de velocidad. Se pueden quitar en *Personaliza → Stickers animados*.
- **Portada:** cada reel lleva una portada llamativa (el gancho con la "mascota" enorme y un halo de color). Va como primer fotograma del vídeo, que es el que Instagram y TikTok usan de miniatura, y también se ve en la app.

## 📊 Stickers en historias
Instagram no deja que ningún programa ponga stickers interactivos de verdad (encuestas, preguntas, enlaces): ni esta agencia ni Metricool, Zernio o similares. Por eso la agencia **dibuja el sticker dentro de la historia** (una pregunta abierta para responder por mensaje directo, «link en la bio» o cuenta atrás; nada de encuestas, porque no se podrían votar), y la historia se publica sola.

## 🔄 Rehacer y reiniciar
- **🔄 en una pieza programada:** la agencia la vuelve a crear distinta (mismo formato y hora) y sustituye la anterior también en las redes.
- **🔄 Rehacer la semana:** rehace todo lo que aún no se ha publicado.
- **♻️ Reiniciar cuenta:** borra marca, plan, historial y archivos, y anula lo programado. Se mantienen la clave de acceso y las redes conectadas.
- Las peticiones se atienden solas: cada 20 minutos GitHub mira si hay alguna y pone a trabajar a la agencia (tarda entre 20 y 40 minutos en total).

## 🔒 Seguridad
- Tus claves de Groq y Pollinations y los tokens de Instagram **solo existen en el servidor** (secretos y KV de Cloudflare). La web y el repositorio no los contienen.
- Cada persona tiene un límite diario de uso de IA (`LLM_PER_DAY`, por defecto 60) y de imágenes (`IMG_PER_DAY`, por defecto 300), configurable en `wrangler.toml`, para que nadie gaste todo tu cupo gratuito.
- GitHub Actions accede al servidor con `ADMIN_TOKEN`. Si se filtra, cámbialo en ambos sitios.
- Al guardar tokens de Instagram de otras personas, eres responsable de custodiarlos. Cada persona puede desconectar su cuenta desde la app cuando quiera.

## ⚠️ Límites conocidos
- **Historias:** la API de Instagram no permite stickers interactivos; van dibujados dentro de la historia (ver arriba).
- **Horarios:** GitHub puede retrasar unos minutos las tareas programadas, así que la publicación puede salir entre 5 y 30 minutos después de la hora prevista.
- **Servicios gratuitos:** Groq, Pollinations y edge-tts son gratuitos con límites y pueden cambiar sus condiciones. Con muchas personas, el cupo de Groq se comparte entre todas.
- **El repositorio es público** (lo exige Pages gratis): los vídeos y las colas de publicación son visibles, aunque de todos modos se van a publicar en Instagram.

## 🛡 Confianza: que la gente se fíe y se descargue el producto
- **Piezas de confianza** (`scripts/confianza.py`): cada 8 días o más, un carrusel del plan resuelve una duda sobre el producto (si es gratis, cómo se instala, qué pasa con los datos…). Los textos están en `content/users/<id>/confianza.json`, no los escribe la IA, y las imágenes son capturas reales de `producto.md`.
- **Nada que haya dejado de ser verdad:** antes de usar un texto se lee la web del producto y se comprueba que las frases de `exige` siguen ahí. Si cambian el precio o la garantía, o la web no responde, ese texto no sale. Al cambiar la web, actualiza `confianza.json` y `producto.md`.
- **Reels de producto:** hasta la mitad terminan con la captura de la app y un rótulo comprobado («gratis para empezar, sin tarjeta»). La frase sobre la app también está escrita en `confianza.json` (`frases_app`, una por tema): la IA se inventaba funciones.
- **Nada inventado:** `scripts/reglas.py` rechaza opiniones, número de usuarios, garantías de resultados, premios y «te paso la guía».
- **Se mide:** `rendimiento.json` marca las piezas con `producto` y `confianza`.

## 📏 Reglas que se cumplen siempre (`scripts/reglas.py`)
Reels de 65 palabras como mucho (unos 22 s), uno al día y a las 14:00; el simulador solo se nombra dentro de un «si haces X, pierdes Y»; los reels sin producto cierran con «Sígueme para…». Los guiones de la bolsa que no cumplen se reescriben, dos por ejecución. Otra hora u otra prueba de horario: `"horas_prueba": ["14:00", "18:00"]` en `ajustes.json`.

`seguidores.json` guarda los seguidores de cada día. En `rendimiento.json`, `"anulada": true` es una pieza que se quitó antes de publicarse: no cuenta.

## 🧹 Limpieza de reglas (`scripts/limpieza.py`)
Las normas salen de tres sitios: las fijas del código, las notas del dueño y lo que la agencia aprende cada semana. Antes de planificar se buscan las que se repiten o se contradicen. Mandan las fijas, luego las notas y luego lo aprendido, y **solo se retira lo aprendido**: si chocan dos notas, la app avisa. Lo retirado, con su motivo, está en *Marca → Memoria*; «Recuperar» lo guarda como nota. Solo usa IA si algo ha cambiado, y una vez al día como mucho.

## 👥 Equipo de cada guion
🔎 investiga (la ficha del banco de consejos) → ✍️ escribe (`write_script`) → 🩹 corrige (`review_script`) → 🛂 **verifica** (`control_final`). El verificador no escribe: marca las frases sin respaldo, el corrector las rehace y las vuelve a mirar. Si siguen mal, el guion no entra en la bolsa y su consejo vuelve al banco. Si la IA no contesta, queda «sin revisar» y sigue adelante. Gasta una llamada más por guion, tres si hay que arreglar algo.

## 🗂 Tablero
Pestaña con las ideas guardadas, los guiones y las publicaciones en una sola pantalla. Una idea se convierte en publicación desde ahí, y cada guion enseña qué hizo cada miembro del equipo.

## 🧪 Pruebas
```bash
python tests/test_reglas.py               # reglas, confianza, calendario y medidas (sin internet, un segundo)
cd worker && node test/worker.test.mjs   # servidor: cuentas, límites, Instagram, admin
cd .. && pip install -r requirements.txt && python -m playwright install chromium
python tests/run_mock.py                 # recorrido completo simulado: plan → vídeo con voz → publicación
```


## Guionista e imágenes de calidad (FLUX)

- **Guionista**: cada reel e historia faceless pasa por una llamada dedicada (`brain.write_script`) que reescribe la narración como una explicación útil de una sola idea (5-7 frases, 65 palabras como mucho; historias 4-6 frases), sin cifras inventadas ni venta. Después el director de arte pone una imagen a cada frase.
- **Imágenes**: el servidor (Cloudflare Worker) genera las imágenes con FLUX mediante Workers AI (`POST /admin/image`, gratis hasta 10.000 neuronas al día, de sobra para una semana de contenido). Hay que desplegar el worker una vez (`cd worker; npx wrangler deploy`) para activar el enlace `[ai]`. Si no está disponible, se usa el generador anónimo de reserva (peor calidad). Una clave `sk_…` de enter.pollinations.ai en `POLLINATIONS_TOKEN` también da FLUX.


## Modo Veo (vídeo de verdad, gratis)

Para cada reel e historia faceless la agencia prepara de 3 a 5 clips (descripción en inglés lista para copiar y duración de 4, 6 u 8 s), agrupando las frases del guion para no pasar de los 50 créditos diarios gratis de Google Flow (Veo 3.1 Lite = 10 créditos por clip).

1. En la app, en lo programado, pulsa **🎬** en la pieza: verás cada clip con su frase y su descripción.
2. Genéralos en [Google Flow](https://labs.google/flow) con **Veo 3.1 – Lite**, vertical 9:16, y súbelos ahí mismo.
3. Con todos subidos, la agencia (`scripts/veo.py`) los monta con la voz, subtítulos palabra a palabra y música, sustituye la versión con imágenes y la reprograma a la misma hora.

Los clips se guardan 30 días en el KV del servidor (`POST /api/clips/<pieza>/<n>`, máx. 24 MB). Si no subes clips, la pieza sale con imágenes como siempre. Requiere desplegar el servidor (`cd worker; npx wrangler deploy`).
