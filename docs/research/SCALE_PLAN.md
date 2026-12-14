# Muchos bots en esta máquina: límites reales y cómo llegar lo más lejos posible

Estado: **decisiones tomadas el 2026-12-14** (sección 8); el modo «LLM solo con público» y el campo sin LLM
están implementados (sección 9). Análisis del 2026-12-13 (Claude).
Complementa [RO_GAMEPLAY_DESIGN](RO_GAMEPLAY_DESIGN.md). La primera sirve para que los bots jueguen como
jugadores; esta, para que haya muchos a la vez sin perder eso.

## 1. Respuesta corta

- **Hoy, sin cambios:** 3 bots funcionan con mucho margen. El límite práctico está en torno a **8–10**. No lo
  pone el hardware, sino tres cosas del diseño:
  - el chat con Gemma va en colas por proceso, sin coordinar;
  - la cuota diaria de Groq;
  - un bloqueo anti-DDoS del servidor si entran muchos a la vez.
- **Con los cambios de la sección 5:**
  - **20–30 bots conectados a la vez** mientras sigues usando el PC;
  - **40–60** si se cierran las aplicaciones pesadas de escritorio;
  - una **población de 60–100 personajes** que entran y salen por turnos, como jugadores reales.
- **Lo que limita de verdad es el LLM, no el juego.** Correr el cliente y el servidor por bot es barato. Lo
  caro es que cada bot piense y hable con un modelo grande. La clave es **repartir la inteligencia según dónde
  importa**, igual que un juego reparte el detalle gráfico. No hace falta recortar jugabilidad.

## 2. La máquina

| Recurso | Valor | Nota |
|---|---|---|
| CPU | Ryzen 9 5900HX, 8 núcleos / 16 hilos | portátil: con carga sostenida baja de frecuencia |
| RAM | 31,9 GB; **~9 GB libres** con tus apps abiertas | Chrome, Epic, Unity, ChatGPT, etc. ocupan ~20 GB |
| GPU | RTX 3080 Laptop, 16 GB | límite acordado ≤ 14 336 MiB (ComfyUI la comparte) |
| Disco | D: 139 GB libres; **C: solo 14 GB** | revisar dónde escriben Ollama y los temporales |

## 3. Cuánto cuesta cada pieza (medido en R5 salvo indicación)

| Pieza | Coste | ¿Crece con N bots? |
|---|---|---|
| Cliente OpenKore (Perl) | ~100 MB de RAM, ~6 % de un núcleo | sí, lineal |
| Supervisor `run_r1.py` (Python) | ~50–80 MB **(estimado, sin medir)** | sí, lineal |
| rAthena (login + char + map) y MariaDB | ~35 MB en total; map-server 21 MB | apenas; aguanta cientos de jugadores |
| Gemma 4 12B en Ollama | ~8–9 GB de VRAM (GPU de 2,4 → 11,9 GB en las pruebas) | **no**: un modelo compartido |
| Tiempo de Gemma por línea de chat | ~2–3 s de GPU | sí: es el **cuello de botella** |
| Groq (planner de campo) | ~1 k tokens por decisión; cuota 180 k/día | sí: ~180 decisiones/día **para todos** |

**Capacidad por recurso, con la arquitectura actual:**

- **CPU:** ~0,1 núcleo por bot. Con la mitad de los hilos libres para ti, unos **60–80 bots**. No es el límite.
- **RAM:** ~170 MB por bot. Con 9 GB libres menos 0,5 de reserva, **~45 bots**; liberando 10 GB más, ~100.
- **GPU (chat):** Gemma genera ~1 200 líneas/h si no hace otra cosa.
  - Hoy cada bot dice 12–30 líneas/h, así que la GPU se satura con **40–100 bots hablando**.
  - Y no tiene que estar al 100 %: comparte la GPU con ComfyUI, y una respuesta debe salir en pocos segundos
    para parecer natural.
- **Groq:** a ~6 decisiones por bot y día (hoy, en cada subida de nivel), la cuota alcanza para **~30 bots**.
  Por encima, el sistema pasa a Gemma, que compite con el chat.

## 4. Riesgos que aparecen al pasar de 3 a muchos

1. **Bloqueo anti-DDoS del servidor.** `conf/packet_athena.conf` tiene `ddos_count: 5` conexiones en
   `ddos_interval: 3000` ms por IP. Todos los bots vienen de 127.0.0.1 y cada entrada abre 3 conexiones (login,
   char, map).
   - Arrancar más de ~2 bots en 3 s probablemente bloquea la IP local durante 10 minutos
     (`ddos_autoreset: 600000`).
   - Con 3 bots no pasó porque arrancaban espaciados.
   - Solución: entrada escalonada (gratis) o `allow: 127.0.0.1` en ese archivo, que es un cambio de servidor
     compartido y **requiere tu OK**.
2. **Colas de LLM por proceso** (auditoría 2026-12, sección 6). Cada supervisor tiene su propia cola contra el
   mismo Ollama. Con muchos bots se pisan y aumentan las esperas. Hace falta **un único broker** con
   prioridades.
3. **Chat público sin turnos.** R5 ordena el chat de grupo, pero el público no. Con 10 bots en un mapa, todos
   oirían a todos y responderían a la vez.
4. **Mapas abarrotados.** Todos reciben las mismas 5 opciones de campo y convergen. Diez bots en `prt_fild08`
   se roban los monstruos y no parece una comunidad.
5. **Crecimiento de registros.** `events.jsonl` por bot crece sin parar. El lector ya es incremental (lote C),
   pero hay que rotar y vigilar el disco C:.
6. **Operación.** Hoy cada bot se lanza y vigila a mano. Con 30 hace falta un lanzador de flota con salud
   agregada; el panel debe enseñar la flota, no solo un bot.
7. **Monotonía.** Treinta Swordman con la misma build y las mismas frases no son una comunidad. La escala sin
   variedad (P3: más clases; temperamentos; horarios) no acerca a la visión.

## 5. Cómo hacerlo bien: diseño para muchos bots

### 5.1 Inteligencia por niveles de detalle (la pieza central)

Un bot no necesita el modelo grande todo el tiempo. Necesita parecer vivo **donde alguien mira o donde pasa
algo importante**. Tres niveles, asignados en cada momento por un planificador barato:

| Nivel | Cuándo | Qué usa |
|---|---|---|
| **Foco** | lo sigue el observador `Visitor` o un humano; hay un humano cerca; primer encuentro; logro (carta, cambio de clase); conversación ya abierta | Gemma 12B, respuesta en ≤ 5 s |
| **Normal** | conversación de grupo entre bots, sin nadie mirando | Gemma con cupo por bot y hora, o un modelo pequeño (4B) si su calidad pasa la prueba |
| **Fondo** | el resto | plantillas por hechos (ya existen: subida de nivel, vuelta de la ciudad, regalo) y ninguna llamada |

Así el coste de GPU crece con **lo que se observa**, no con el número de bots. La credibilidad se mantiene
donde se juzga.

### 5.2 Decisiones deterministas por defecto, LLM en lo dudoso

- **Campo:** argmax de la puntuación más el temperamento, con un desempate distinto por identidad. Al LLM solo
  en empates cercanos o una vez al día por bot (auditoría, sección 6). Con la estancia mínima ya hecha, las
  decisiones bajan más.
- **Comercio, combate, ruta:** ya son deterministas. Siguen así.
- **Resultado:** 50 bots × 1–2 llamadas/día caben en la cuota de Groq con margen.

### 5.3 Un broker de inferencia compartido

Un único proceso local que recibe todas las peticiones (chat, planner y respaldo):
- cola con las prioridades del nivel de detalle;
- cuota de Groq y `retry-after` leídos de las cabeceras;
- un solo slot de Ollama;
- métricas de espera.

`inference/shared_gate.py` ya coordina la cuota y el turno local entre procesos; esto lo completa con cola y
prioridad. **Es el primer requisito para pasar de ~10 bots.**

### 5.4 Población por turnos, no todos a la vez

Los servidores reales no tienen a todos sus jugadores conectados. Una población de **60–100 personajes**, cada
uno con un horario (sesiones de 1–3 h, picos por la tarde, días libres) y **20–30 conectados a la vez**, da:
- un mundo más creíble: caras que vuelven, gente que «se va a dormir», novatos que llegan;
- la mitad o un tercio del coste de tenerlos a todos dentro.

La memoria de relaciones ya persiste entre sesiones, así que reencontrarse tiene sentido.

### 5.5 Grupos como unidad social

- **Grupo de chat:** se mantiene el grupo de 3–4 con turnos de R5. Una conversación por grupo a la vez.
- **Chat público:** turnos **por cercanía y conversación**, no por mapa: responde quien es nombrado; ante una
  pregunta abierta, una demora variable, y los demás callan si otro ya respondió. Dos parejas lejanas pueden
  hablar a la vez. (Corregido el 2026-12-14 tras la revisión externa.)
- **Mapas:** cada bot penaliza los campos congestionados según **lo que él mismo ha visto** (jugadores vistos,
  tiempo entre objetivos, intentos fallidos), sin tabla global de ocupación, para respetar el aislamiento.
  Antes, probar `checkMonsterCleanness` de OpenKore. (Corregido el 2026-12-14.)

### 5.6 Un proceso para muchos bots (cuando haga falta)

Pasar de N supervisores Python a **un proceso de flota** que gestione N controladores ahorra ~50–80 MB por bot y
deja la coordinación en memoria (broker, turnos, ocupación). Cada cliente OpenKore sigue siendo su propio
proceso, porque es lo que aísla un fallo. Solo es necesario por encima de ~30 bots; antes basta un lanzador.

### 5.7 Lanzador y panel de flota

- **Lanzador:** `fleet.py start --population config/fleet.json`. Entrada escalonada (≥ 2 s entre bots, por el
  anti-DDoS), registro de quién está dentro, parada limpia y salud agregada (parado, bucle de muerte, sin
  progreso).
- **Panel:** vista de flota (tabla con mapa, nivel, estado y última línea dicha) además de la vista de un bot,
  en la misma ventana.

### 5.8 Variedad como requisito de escala

Cada personaje nuevo nace con clase objetivo, build, temperamento, horario y persona propios, generados a
partir de su identidad y guardados con él. Depende de P3 (más clases). Sin variedad, más bots no se ven como
más comunidad.

## 6. Dónde recortar, y dónde no

**Recortes que casi no se notan:**

| Recorte | Ahorro | Coste en credibilidad |
|---|---|---|
| Plantillas en vez de LLM para líneas rutinarias de bots en segundo plano | GPU | bajo: nadie las lee en directo |
| LLM de campo solo en empates o una vez al día | cuota de Groq | ninguno: hoy elige entre opciones ya puntuadas |
| Población por turnos (20–30 conectados) | RAM, CPU, GPU | **mejora** la credibilidad |
| Modelo pequeño para el nivel Normal (si pasa la prueba de calidad) | GPU, latencia | bajo o medio: medir antes |
| Muestreo de eventos menos frecuente para bots sin foco | CPU, disco | ninguno visible |
| Cliente gráfico solo para el observador (ya es así) | GPU, RAM | ninguno |

**Lo que no se recorta**, porque es la visión:
- sin @comandos ni premios;
- comercio conciliado con el servidor;
- identidades y memorias aisladas;
- progresión a tasas 1×;
- cada bot juega su propio cliente.

## 7. Escalones, cada uno con su prueba

| Escalón | Requisitos | Aceptación |
|---|---|---|
| **5 bots** | entrada escalonada; dos personajes nuevos de clases distintas (P3) | 1 h sin bloqueos del servidor; GPU ≤ 14 336 MiB; RAM libre ≥ 0,5 GiB |
| **10 bots** | broker de inferencia (5.3); turnos en el chat público (5.5); ocupación en la puntuación de campo; lanzador de flota | 1 h; espera p95 del chat ≤ 5 s; ≤ 3 bots de grupos distintos por mapa; 0 intervenciones |
| **20–30 conectados** | niveles de detalle (5.1); población por turnos (5.4); panel de flota | 4 h; cuota de Groq < 80 %; GPU ocupada < 60 % de media |
| **50+** | proceso de flota (5.6); medir de nuevo la RAM; posiblemente un LLM de pago o una segunda máquina para el chat | a fijar con las cifras del escalón anterior |

Cada escalón primero mide (RAM real del supervisor, espera del broker, carga del map-server) y después decide.
Si un umbral no se cumple, se registra y se ajusta el diseño, no el umbral.

## 8. Decisiones del usuario (2026-12-14)

1. **Sin protección anti-DDoS para la IP local.** Es un proyecto local y personal. Aplicado en
   `vendor/rathena/conf/import/packet_conf.txt` (`allow: 127.0.0.1`), sin tocar el archivo original. **Entra en
   vigor en el próximo reinicio de rAthena**, que se hará sin nadie conectado.
2. **Tantos bots como aguante el PC sin saturarlo.** El objetivo es el máximo con GPU ≤ 14 336 MiB, RAM libre
   ≥ 0,5 GiB y la CPU sin llegar al límite mientras el usuario trabaja. Se descubre por escalones, midiendo.
3. **Población máxima:** la mayor que aguante. La población por turnos (5.4) sigue siendo la forma de tener
   más personajes que conectados.
4. **Sin plan de pago.** No hace falta: el LLM queda reservado a cuando hay público (punto siguiente), y la
   decisión de campo deja de usar Groq.
5. **El LLM solo con un jugador real cerca.** Producir conversaciones que nadie leerá no aporta. Se mantienen
   relaciones, grupos, personalidades, planes y comercio entre bots. Esto sustituye a los tres niveles de 5.1:
   queda **Foco** (hay público: Gemma) y **Fondo** (nadie mira: respuestas fijas, sin modelo).

## 9. Implementado (2026-12-14)

- **Público** (`agent/social.py`, `SocialController.audience`). Cuenta como público:
  - para una línea pública, cualquier personaje a la vista que no sea un bot del proyecto (un jugador humano
    o el observador gráfico);
  - para una línea de grupo, un miembro conectado que no sea bot.
- **Con público**, Gemma redacta como en R3–R5. **Sin público**, el bot contesta con una línea fija según lo
  que oyó (`QUIET`: felicitar una subida de nivel, dar la bienvenida a quien vuelve de la ciudad, saludar…) y
  la conversación se cierra a las dos líneas. Las relaciones cuentan la conversación igual; turnos, grupo,
  planes y tratos no cambian.
- **Modo anterior:** `SocialController.AUDIENCE_ONLY = False`, para demostraciones o pruebas de conversación
  entre bots. Las pruebas en vivo de `r3_pair` sobre conversaciones con Gemma necesitan este modo o un
  observador presente.
- **Campo sin LLM por defecto** (`run_r1.local_field`):
  - se queda en el campo actual si puntúa ≥ 90 % del mejor;
  - si no, elige entre los que están a ≤ 5 % del mejor con un desempate por identidad y nivel, para que los
    bots se repartan;
  - el planner de Groq solo con `--field-llm`;
  - la estancia mínima (`MIN_STAY_S`) sigue aplicándose antes.
- **Efecto esperado:** Gemma y Groq dejan de crecer con el número de bots. El coste por bot pasa a ser cliente
  más supervisor (~170 MB, ~0,1 núcleo), así que el límite práctico pasa a ser la RAM: **~45 bots conectados
  con 9 GB libres**, más cerrando aplicaciones. Pendiente de medir en el escalón de 5 y 10 bots.
- **Tests:** 293 OK. Sin verificar en vivo todavía.
- **Fallo conocido:** el observador gráfico oculto (@hide) no llega a `r1_social`, así que no cuenta como
  público. Se corrige con una señal de observación desde el panel (Resultado 1 de
  [EXTERNAL_REVIEW-2026-12-14](EXTERNAL_REVIEW-2026-12-14.md)), que también fija el plan siguiente.
