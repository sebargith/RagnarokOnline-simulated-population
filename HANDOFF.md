# Relevo — Ragnarok Agents
Codex en `codex/single-agent-plan`. Etapa 1 abierta. Ocho bloques adelantados hasta `344a5dd`, solo lectura de fuentes y diffs para la revisión.
El usuario tiene el hardware ocupado. No ejecutar pruebas, repeticiones, clientes, modelos ni servicios por ahora.

## Objetivo actual
Construir una comunidad persistente de jugadores en Ragnarok pre-Renewal.
[Plan aprobado de cinco etapas y criterios de aceptación](docs/ROADMAP.md).
La memoria de proximidad, los filtros del panel y el bloqueo de tratos dudosos cambian al próximo arranque.
Peticiones, iniciativa, actividades, conocimiento y web siguen apagados en `config/community.json`.
Conciliación, promoción de novato y horarios son opcionales en flota. No repetir una promoción con marcador pendiente.
Thief y Merchant siguen fuera del catálogo. [Guía y límites](docs/USER_GUIDE.txt).
Próximo paso al liberar hardware en [CURRENT_STATE](docs/CURRENT_STATE.md). Actualizar las pruebas pendientes
y contrastar los bloqueos de Bram y Nilo del 23 de diciembre antes de la sesión de 20 min. Causa sin confirmar.
Después validar por separado al novato y al explorador sin plan de grupo. No se activó ni probó ningún bloque.

## Decisiones y operación
- Usuario en español, chat de juego en inglés. Traveler participa como cualquier otro jugador.
- rAthena mantiene la verdad del juego. OpenKore ejecuta acciones frecuentes con R1/R2.
  Supervisor por personaje en `scripts/run_r1.py`. Memoria, relaciones y observaciones aisladas.
- Campo local por defecto. Planificador opcional Groq con respaldo Gemma local. Sin monitor LLM en tandas largas.
- Antes de ejecutar, revisar procesos, puertos y recursos compartidos. El código de arranque de rAthena y
  MariaDB está en `scripts/m1.py` de la raíz. No mezclar cambios de otros directorios de trabajo.
- Los registros brutos pueden incluir conversaciones privadas. No subirlos ni publicar datos de acceso.
- La tanda de cuatro horas sigue aplazada. Las sesiones previas no acreditan la versión actual.

## Referencias
- [Personajes, resultados y riesgos](docs/CURRENT_STATE.md) y [arquitectura](docs/ARCHITECTURE.md).
- Historial detallado de operación y decisiones anteriores conservado en `git show 4cf194e:HANDOFF.md`.
- Registro local en `D:/Ragnarok Agents/.ai/chats/INDEX.md`.
