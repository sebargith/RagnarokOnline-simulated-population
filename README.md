# Ragnarok Online AI Agents

Proyecto local de jugadores IA persistentes y socialmente creíbles en un servidor privado Ragnarok Online
pre-Renewal (rAthena). Hoy: dos personajes (Tarin, Nilo) juegan solos con OpenKore `--ai=auto` y una política
declarativa; un supervisor mide y elige campo con un LLM. Siguiente: R3, dos agentes que se comunican y cooperan.

## Empieza aquí

Código vigente en `D:\Ragnarok Agents\m4-continuous`, rama `codex/single-agent-plan` (la raíz es una rama anterior).

- [HANDOFF](HANDOFF.md) — relevo y próxima acción
- [Estado actual](docs/CURRENT_STATE.md) — solo hechos verificados
- [Roadmap](docs/ROADMAP.md) — pistas M/P/R/E y R3
- [Arquitectura](docs/ARCHITECTURE.md) — camino principal R2
- [Guía de uso](docs/USER_GUIDE.txt) · [Reglas de desarrollo](AGENTS.md) · [Contrato del puente](docs/BRIDGE.md)
- Histórico: [docs/archive/](docs/archive/) (incluye los [comandos de las demos M/P](docs/archive/DEMO_COMMANDS.md))

## Camino principal (R1)

Los servicios se arrancan con el `m1.py` de la **raíz** (el de este checkout no encuentra `vendor/`):

```powershell
& 'D:\Ragnarok Agents\.venv\Scripts\python.exe' 'D:\Ragnarok Agents\scripts\m1.py' start
```

Desde `D:\Ragnarok Agents\m4-continuous`, un supervisor por personaje (`tarin`: puerto 8772, `runtime/r1`;
`nilo`: puerto 8773, `runtime/r1-nilo`):

```powershell
& ..\.venv\Scripts\python.exe scripts/run_r1.py preflight --runtime 'D:\Ragnarok Agents\runtime' --character nilo --ram-min-gib 0.5
& ..\.venv\Scripts\python.exe scripts/run_r1.py campaign --runtime 'D:\Ragnarok Agents\runtime' --character nilo --seconds 3600 --ram-min-gib 0.5
& ..\.venv\Scripts\python.exe scripts/run_r1.py progress --runtime 'D:\Ragnarok Agents\runtime' --character nilo
```

Otros subcomandos: `prepare`, `start`, `watch`, `stop`, `report`, `first-job`, `class-refit` (`--help` los describe).
Panel de seguimiento en ventana propia (solo lectura; selector de bots, estadísticas, «Ver en el juego» y «Juego real»):

```powershell
& .\tools\r1-panel.cmd nilo
```

«Juego real» abre el cliente gráfico (`runtime/player-client`) y hace que el personaje observador
`Visitor` (cuenta 2000020, `config/r1-observer.json`) siga al bot elegido en el panel: oculto con
`@hide`, sigue con `@follow` también entre mapas y cambia de bot al cambiar el selector. La sesión
la inicias tú con la cuenta del observador; dentro del juego `@observe Nilo` hace lo mismo. Clic
derecho en el botón lo desactiva. Si existe `runtime/player-client/Play-Observer.cmd`, el botón lo
abre en lugar de `Play-Local.cmd`. Probado el 2026-12-12: este cliente ignora `-t:<clave> <id>` en los
cuatro órdenes probados (con `1rag1` y `1sak1`), así que el inicio de sesión sigue siendo manual. El botón «Cuenta» muestra el usuario y la contraseña del observador
(leídos al pulsar de `PLAYER_ACCOUNT.txt`), ocultos hasta hacer clic y con botón de copiar. Instalación única (tabla `ragnarok.r1_observe` y NPC
`config/npc/r1-observer.txt`), después reiniciar el map-server sin bots conectados:

```powershell
& ..\.venv\Scripts\python.exe scripts/install_observer.py
```

Tests (`RA_SLOW=1` añade la regeneración lenta de zonas a pie):

```powershell
& ..\.venv\Scripts\python.exe -m unittest discover -s tests
```

## Instalación y servicios (desde la raíz)

Use PowerShell 7 at `D:\Ragnarok Agents`. Python 3.11.9, VS 2019 Build Tools/MSVC v142 and SDK 10.0.19041.0 are reused in place. [Version pins](config/versions.json) include the exact rAthena/OpenKore commits, portable archive SHA-256 values, protocol `20130807` and 144-byte character blocks.

One-time setup for a new workspace (initialization refuses existing database data):

```powershell
Set-Location 'D:\Ragnarok Agents'
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe scripts/m1.py acquire
& .\.venv\Scripts\python.exe scripts/m1.py build
& .\.venv\Scripts\python.exe scripts/m1.py configure
& .\.venv\Scripts\python.exe scripts/m1.py initialize
```

`acquire` checks 8 GiB free space, pins source revisions, verifies both binary ZIP hashes, and extracts portable tools under `vendor/`. Native compilation uses two build workers. `configure` restores the local test profiles and reuses generated credentials. Do not run initialization again on this prepared workspace.

Start/observe/stop the existing setup:

```powershell
& .\.venv\Scripts\python.exe scripts/m1.py start
& .\.venv\Scripts\python.exe scripts/m1.py client agent
& .\.venv\Scripts\python.exe scripts/m1.py client peer
& .\.venv\Scripts\python.exe scripts/observe.py agent --seconds 5
& .\.venv\Scripts\python.exe scripts/m1.py status
& .\.venv\Scripts\python.exe scripts/m1.py stop
```

The peer is a temporary headless test client for independent movement/chat observation. It can be omitted outside verification. All six listeners bind to `127.0.0.1`: database `3306`, login `6900`, character `6121`, map `5121`, agent bridge `8765`, peer bridge `8766`. No graphical client or game asset download is required for this proof.

Run unit checks, then the live acceptance harness with both clients started:

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
& .\.venv\Scripts\python.exe scripts/accept_m1.py --seconds 600
```

The live check includes a ten-minute connection/routine, bidirectional chat, invalid/duplicate requests, protocol failures, and an actual map-server shutdown/restart. It writes bounded raw observations and actual results under `runtime/evidence/<UTC-run-id>/`. `--seconds 5` is a development smoke run and does not satisfy M1's duration requirement.

External sources/builds/portable tools are in `vendor/`; mutable databases, credentials, configuration, logs and evidence are in `runtime/`; Python is in `.venv/`. Keep these ignored directories out of Git. M1 leaves existing Ollama/model stores in place and uses no WSL/Docker or inference runtime.

See [BRIDGE](docs/BRIDGE.md) for schemas, confirmation limits, reconnect budgets and known setup fixes. The [M0 audit](docs/evidence/M0-environment.md) is historical environment evidence; M1 records actual implementation results separately.
