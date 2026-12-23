# ADR 0006 — Memoria estructurada, evidencia y retracción parcial

**Estado:** Aceptado (Fase 1).

## Contexto

Un resumen libre mezcla hechos con interpretaciones y tiende a convertir
salidas de modelos en verdades. Además, una claim puede apoyarse en varias
fuentes: eliminar una no debe borrar automáticamente conocimiento que aún tiene
respaldo.

## Decisión

Modelar claims con tipo epistémico (`fact`, `observation`, `interpretation`,
`hypothesis`, `pattern`, `unknown`) y estado de revisión (`proposed`,
`accepted`, `rejected`, `superseded`, `retracted`). Toda claim requiere
evidencia verificada por offsets y cita exacta; el mínimo es una evidencia
`supports` (dos para `pattern`). Las generadas por modelo nacen `proposed`; el
enunciado no se edita in-place: una corrección es una claim nueva relacionada.

Al borrar una fuente se eliminan solo sus evidencias: la claim conserva estado
si mantiene el mínimo; si una `proposed` cae por debajo pasa a `retracted`; si
una `accepted` quedaría retirada, el borrado se bloquea salvo confirmación
explícita adicional; `rejected`, `superseded` y `retracted` no cambian. Retraer
no purga: el enunciado permanece hasta una purga destructiva separada.

## Alternativas descartadas

- **Resúmenes libres o scores de confianza:** no trazables ni verificables.
- **Cascada automática de claims al borrar fuente:** pierde conocimiento con
  otra evidencia válida.
- **Retirar automáticamente ante cualquier evidencia perdida:** demasiado
  agresivo; también se descarta mantener claims activas sin apoyo.

## Consecuencias

- Más revisión humana y fricción al borrar fuentes con claims aceptadas.
- Las claims retiradas conservan texto derivado: se necesita una operación de
  purga explícita para borrarlo.
- Las invariantes de umbral se validan en dominio y pruebas; no se pueden
  expresar completas con un trigger SQLite simple.

Detalle: [`../data-model.md`](../data-model.md#4-claims-evidencia-y-borrado).
