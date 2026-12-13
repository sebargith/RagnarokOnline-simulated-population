# E5 — Mercado entre agentes (diseño de una página)

Estado: **hecho 2026-12-13** (aprobado ese día: propuesta mínima; prueba con ajuste declarado). Resultado abajo. Base: R3 cerrado
([evidencia](evidence/R3-two-agents.md)); [PROGRESSION_ECONOMY § E5](PROGRESSION_ECONOMY.md).

## Qué hay hoy

- Regalo entre compañeros de grupo (R3 S5): petición fija por chat de grupo, solo excedente, tope de reciprocidad
  (3 ayudas más dadas que recibidas → deja de ofrecer), intercambio paso a paso en `r1_act`, registro por bot
  conciliado con el inventario guardado del servidor (`agent/deals.py`).
- Precios NPC por objeto en `config/p5-loot.json` (`buy`, y `sell` = la mitad).

## Lo que dicen los datos (sin exagerar)

El botín de los campos actuales (Poring, Pupa, Lunatic, Drops en prt_fild08) es casi todo basura de tienda
(Jellopy 3 z, Clover 5 z, Sticky Mucus 35 z). Lo único que otro agente quiere son **consumibles que el NPC también
vende**: Apple (compra 15 / venta 7), Red Herb (18 / 9), Carrot (15 / 7). Un precio entre ambos beneficia a los dos
(el vendedor cobra más que al NPC, el comprador paga menos y no viaja a la tienda), pero el valor es pequeño:
decenas de Zeny por trato. El equipo y las cartas que caen aquí son raros (≤ 1 %) o se compran al NPC por 50 z.
**E5 a este nivel demuestra el mecanismo, no acelera la progresión de forma medible.** El valor real llegará con
más agentes y campos distintos (escala), donde uno tiene lo que el otro no puede conseguir.

## Propuesta mínima (un resultado, una prueba corta)

1. **Venta cuando no hay regalo.** Entre compañeros se sigue regalando; si el tope de reciprocidad lo impide, el
   que tiene excedente **ofrece venderlo**. Así se respeta la decisión de R3 (regalar entre compañeros) y la venta
   resuelve el desequilibrio.
2. **Precio determinista, sin LLM:** punto medio entre venta y compra NPC, redondeado hacia arriba
   (Apple 11 z, Red Herb 14 z, Carrot 11 z). Solo objetos con precio NPC conocido. Escasez: fuera de esta versión.
3. **Líneas fijas por chat de grupo:** «Could you spare 2 Apple?» → «I can sell 2 Apple for 22 zeny.» →
   «Deal.» o «No thanks.». El comprador acepta solo si el precio ≤ compra NPC y le queda la reserva de Zeny.
4. **Intercambio con pago:** `deal_sell` / `deal_buy` en `r1_act`. El vendedor pone los objetos y el comprador el Zeny
   exacto; cada lado finaliza solo si lo que ve del otro coincide exactamente con lo acordado.
5. **Conciliación:** el registro de cada bot comprueba objetos **y** Zeny contra el servidor (Zeny está en la fila
   del personaje). Un trato sin conciliar bloquea los siguientes, como en S5.
6. **Métrica de valor:** Zeny ganado por el vendedor sobre el NPC + Zeny ahorrado por el comprador, por trato.

## Aceptación (fijada antes de la prueba)

- Prueba corta con `r3_pair.py --goal sale`: una venta completa en la que el comprador paga ≤ precio NPC de compra
  y el vendedor cobra ≥ precio NPC de venta; ambos registros conciliados (objetos y Zeny); 0 tratos sin conciliar.
- Ningún trato fuera de la lista blanca (consumibles con precio NPC; nunca equipo puesto); el comprador nunca baja
  de su reserva de Zeny.
- Para provocar la situación sin falsear necesidades: el tope de reciprocidad ya alcanzado se fija en la memoria
  de relaciones antes de la prueba (registro de prueba explícito, no un hecho del juego). **Decidido:** ajuste
  declarado solo en un archivo de prueba (`runtime/shared/r3-fixture.json`): stock deseado mayor para el comprador y
  tope de reciprocidad alcanzado para el vendedor; no toca la memoria de los bots, consta en el informe y se borra al
  terminar.

## Fuera de alcance

Subastas y regateo con LLM, tiendas de Merchant, cartas, precios por escasez, tres o más bots (escala).

## Resultado (2026-12-13) — ✅

Implementado sin nuevas acciones: `deal_give` / `deal_expect` de `r1_act` llevan un parámetro `zeny` (≤ 1000) en
lugar de los `deal_sell` / `deal_buy` previstos; el comprador añade el Zeny exacto solo cuando la oferta del vendedor
coincide (objeto, cantidad, sin Zeny), y el vendedor finaliza solo si ve ese Zeny. `agent/deals.py` concilia objetos
y Zeny con la fila del personaje; `agent/social.py` decide venta, aceptación (≤ compra NPC y reserva 300 z) y valor.

Prueba `r3_pair.py --goal sale` (informe `runtime/shared/r3-sale-20261213-193324.json`), objetivo en 45 s:

| Criterio | Umbral | Medido |
|---|---|---|
| Venta completa en ambos lados | `act_done complete` × 2 | Tarin `deal_receive`, Nilo `deal_give` |
| Precio | comprador ≤ 54 z, vendedor ≥ 27 z | 42 z (14 z/hierba) |
| Conciliación con el servidor | ambos `completed` | Tarin 22→25 Red Herb, 1018→976 z; Nilo 30→27, 4069→4111 z (= BD) |
| Reserva del comprador | ≥ 300 z | 976 z |
| Valor | — | Nilo +15 z sobre la tienda; Tarin ahorra 12 z |

Fallos encontrados en las pruebas previas y corregidos (cada uno con test):
1. «Deal.» rechazado por el hueco de 5 s entre frases de `r1_act` → las respuestas de grupo se repiten (≤ 3).
2. El vigilante de `run_r1` paraba a ambos bots por «cambio de Zeny fuera de compras» → se exime el Zeny ≤ 1000
   a ±10 s de un trato. Esa ejecución sí completó la venta (19→22, 33→30, ±42 z); los registros quedaron
   pendientes y se cerraron a mano con el log del cliente y la BD (nota en cada fila).
3. Tras el inicio de sesión el primer inventario llega vacío y Nilo rechazó → no se pide ni se responde sin
   inventario cargado.
