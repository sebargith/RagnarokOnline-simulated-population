# Arquitectura — camino principal R2

Vigente desde 2026-11-03 (revisión R1/R2, [research/PROJECT_REVIEW-2026-11.md](research/PROJECT_REVIEW-2026-11.md)).
La arquitectura anterior (demos M, agente nativo P) está en [archive/ARCHITECTURE-2026-11.md](archive/ARCHITECTURE-2026-11.md).

## Principio

OpenKore `--ai=auto` hace todo lo que sabe hacer (navegar, combatir, descansar, curarse, vender, comprar, huir,
reaparecer). El resto del sistema solo **elige** entre opciones validadas y **mide**. Un LLM nunca controla la acción.

```
config/r1-policy*.json ──build_r1_profile.py──▶ perfil OpenKore (config.txt, mon_control, items_control, routeweights)
                                                         │
run_r1.py (supervisor, 1 por personaje) ──reload──▶ OpenKore auto + plugins r1_* ──▶ rAthena
        ▲                                                │
        └──────────── events.jsonl (observador) ◀────────┘        r1_panel.py ── solo lectura ──▶ ventana
```

## Piezas

- **Política como datos.** `config/r1-policy*.json` declara reglas (cazar, descansar, vender, comprar, huir, equipar).
  `scripts/build_r1_profile.py` la traduce de forma determinista; lo que no tiene equivalente nativo sale como hueco
  explícito. `agent/gear_plan.py` y las tablas de tiendas NPC (E1–E3) deciden qué comprar y equipar.
- **Supervisor** `scripts/run_r1.py` (perfil, puerto y registro propios por personaje):
  - `watch` lee `events.jsonl` de forma incremental (`EventTail`: offset + identidad del archivo; rota a 16 MB);
  - guardias: muertes repetidas, bucles, recursos (GPU cada 60 s, RAM), recarga no aplicada, tiempo;
  - la recarga exige confirmar mapa, número de aliados y huella de las reglas de ataque y teletransporte.
    La selección de destinos y rutas usa fuerza individual. El apoyo solo afecta a objetivos en el campo actual.
  - el planner elige campo entre `field_options` al empezar, al subir de nivel, al morir y al cambiar de clase;
    cada muerte marca su mapa en `danger.json` (se evita durante 3 niveles);
  - `first-job` (Job 10) y `class-refit` usan el puente para lo irreversible y rehacen la política.
- **Plugins OpenKore** (`bridge/r1/`, registro común `bridge/lib/R1Log.pm`, eventos JSON UTF-8):
  - `r1_observer` observa el grupo, la posición de origen y el destino. Distingue entre compañeros del mapa
    y aliados visibles a 14 casillas o menos. La posición comunicada por el grupo y la vida caducan por separado.
  - `r1_follow` observa el avance propio e intenta una recuperación local antes de abandonar el seguimiento.
    Restringe el inicio de nuevas peleas si el perfil aún cuenta con ayuda que ha dejado de estar cerca.
  - `r1_social` (R3 S1): solo lee; registra `chat` (público/grupo/susurro, ≤ 240), `seen` (otro jugador con nombre
    entra o sale de la vista), `party_invite`, `party_change`, `deal_offer` y `deal_result`. Los personajes ocultos
    por el servidor (el observador gráfico) no llegan al cliente y no aparecen;
  - `r1_reload`: toma `reload.request` de forma atómica y recarga el perfil;
  - `r1_flee`: sin Fly Wing, huye por la ruta nativa sin atacar;
  - `r1_equip`: equipa el plan de equipo por ranura, con reintentos acotados (`equip_requested`, `equip_gave_up`);
  - `r1_live`: solo mientras la vista de juego lo pide (`live.want`), reemplaza `live.json` 5 veces por segundo con
    posición, ruta, monstruos, jugadores, NPC y portales; sin vista no escribe nada.
- **Puente** `bridge/openkore/m1_bridge.pl` (`--ai=manual`): solo pasos irreversibles (tutorial, Job Changer, comercio
  explícito). Con `local_recovery: false` no activa la curación ni la exploración propias.
- **Panel** `scripts/r1_panel.py` + `tools/r1_panel.html`: servidor local de solo lectura sobre `events.jsonl`,
  abierto como ventana de Edge `--app`; se apaga solo tras 90 s sin peticiones. Elige entre todos los bots,
  muestra estadísticas de la sesión (las mismas funciones que el supervisor) y abre la vista de juego
  (`tools/r1_view.html`): el mapa real desde `vendor/openkore/fields` con el bot, su ruta y lo que ve.

## Conversación y revisión de sesiones

Los hilos de conversación se separan por interlocutor y canal. Cada borrador conserva su destino. Al cambiar
de grupo se descartan los hilos del grupo anterior. El historial común de relaciones no aporta citas al modelo.
Los eventos locales de entrada sí contienen texto de chat y son privados.

`agent/session_review.py` procesa los eventos al cierre. Solo el informe de flota cruza observaciones de
distintos personajes. Esos datos quedan fuera del control de juego y de la memoria de cada personaje.
La validación de estos cambios está pendiente en la [etapa 1](ROADMAP.md).

## Extensiones pendientes de validación

- El observador registra jugadores vivos visibles hasta 14 casillas. La memoria distingue lo visto de lo oído.
  El panel excluye susurros y mensajes sin canal identificado. La comparación usa las dos últimas sesiones
  disponibles en el mismo archivo de eventos.
- [Favores](../agent/favors.py) interpreta frases completas, conserva un compromiso por personaje y envía
  acciones acotadas a [R1Favor](../bridge/lib/R1Favor.pm). El puente vuelve a consultar al actor visible.
  Un envío de chat acredita un intento de comunicar. Llegar a distancia corta o ver el evento de habilidad
  son evidencias separadas. Las citas usan el selector habitual de campos seguros y la hora local.
- [Conocimiento](../agent/knowledge.py) separa experiencia, reglas propias, testimonios y pistas externas.
  Solo [dos búsquedas fijas](../inference/classic_search.py) pueden salir por SearXNG local, como máximo
  un intento cada seis horas por personaje. Las propuestas quedan en el informe. Ningún resultado da
  permiso para mover al personaje, gastar o escribir en el chat.
- La flota selecciona horarios al inicio. Cada trato pendiente requiere evidencia de cierre y saldos
  compatibles. Tras un envío final dudoso se bloquean nuevos tratos. El [cambio de clase](../scripts/fleet_job.py)
  reserva una única operación, exige el evento de clase y comprueba el perfil con la observación posterior.
  Una interrupción tras crear `first-job.pending` requiere revisión antes de reanudar ese personaje.

## Modelos

`inference/roles.py` (`RoleService`): planner Groq `gpt-oss-120b`, respaldo Gemma 4 12B local en Ollama.
Si ambos rechazan, se usa la política local determinista. Coste ≈ 1,5 k tokens por decisión de campo.
Todos los supervisores comparten `inference/shared_gate.py` (`runtime/shared/inference.sqlite`, configurado en
`config/model-roles.json` → `shared_gate`): presupuesto diario de tokens de Groq (180 k), enfriamiento común tras un
429, y un solo pedido a la vez al modelo local entre procesos. Un rechazo cae al respaldo como un fallo normal.
El Qwen 9B de las demos M3/M4 ya no está en el camino principal.

## Código retirado (lote D, 2026-12-12)

Por decisión del usuario se **borró** (no archivó) el Python que ningún punto de entrada vigente alcanzaba: ciclos
P2/P5 (`solo_cycle`, `run_p2_cycle`, `run_p5_background`), tutorial, demos M1–M4, evaluación del 9B y la búsqueda
web P4 (`web_turn`, `mechanics`), con sus tests y configuración. Queda en Git hasta el commit bba4b7b.
`run_r1.py` ya no importa nada de eso (`agent/field_planner.py`, `scripts/sysinfo.py`).

Se conserva: `agent/walk.py` + `config/walk-zones.json` (alcanzabilidad que usa `hunting.field_options`), los
generadores de tablas (`scripts/build_p5_*.py`, `build_walk_zones.py`), `install_first_job.py`, y `memory`,
`dialogue`, `trade`, `roles` para R3. El puente Perl (`m1_bridge.pl` y `bridge/lib/M1*.pm`) sigue entero: solo lo usa
el cambio de clase, que es irreversible y ya no se puede volver a probar en vivo; se recorta cuando `r1_act` (R3) lo
sustituya.

## Regla de primera clase

El servidor usa un Job Changer propio en Prontera en lugar de las misiones oficiales: ofrece las seis primeras
clases a un Novice Job 10 sin puntos de habilidad pendientes. Es una regla del servidor, no una verificación de
las misiones oficiales. Verificado en vivo: Tarin y Nilo pasaron a Swordman con evento del servidor.

## Entorno

Windows 11 nativo; Ryzen 9 5900HX, RTX 3080 Laptop 16 GiB, ~32 GiB RAM ([M0](evidence/M0-environment.md)).
rAthena (pre-Renewal, PACKETVER 20130807) y MariaDB 10.11 portátil, Strawberry Perl 5.32 (32 bits, XSTools),
Python 3.11 en `D:/Ragnarok Agents/.venv`. Binarios en `vendor/`, datos mutables en `runtime/` (ignorados por Git).
Servicios, puertos, GPU y bases son compartidos: GPU ≤ 14 336 MiB, RAM libre ≥ 0,5 GiB.
