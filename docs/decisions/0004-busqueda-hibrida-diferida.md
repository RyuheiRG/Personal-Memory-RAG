# ADR 0004 — Búsqueda híbrida: FTS5 primero y Chroma diferido

**Estado:** Aceptado (Fase 1).

## Contexto

La recuperación debe combinar coincidencia léxica, semántica y filtros. Chroma
aporta similitud vectorial, pero añade una dependencia, un segundo almacén y
riesgo de deriva. Antes de incorporarlo hay que demostrar que la ingesta,
persistencia y búsqueda léxica con SQLite + FTS5 son fiables.

## Decisión

- **Fase 3:** solo búsqueda léxica con FTS5 y filtros en SQLite. No se añade
  Chroma ni tablas vectoriales.
- **Puerta de salida de Fase 3:** solo tras probar y aprobar los criterios de
  `implementation-plan.md` se inicia la Fase 4.
- **Fase 4:** Chroma como proyección derivada y reconstruible, una colección
  por huella de `EmbeddingProfile`, vectores calculados fuera y pasados
  explícitamente, telemetría desactivada, estado en `chunk_embeddings`.
- La aplicación fusiona candidatos léxicos y vectoriales con RRF y aplica
  filtros temporales/estructurados en SQLite. La búsqueda no invoca un LLM y
  degrada a léxica si Chroma no está disponible.

## Alternativas descartadas

- **Chroma desde el inicio:** introduce complejidad antes de validar la verdad
  persistente y la búsqueda básica.
- **Solo búsqueda vectorial:** peor precisión en nombres, fechas y términos
  exactos; índice no reconstruible sin proveedor.
- **Servidor de búsqueda dedicado:** sobredimensionado para un usuario local.

## Consecuencias

- La recuperación semántica se retrasa; FTS5 no cubre bien sinónimos o
  paráfrasis hasta la Fase 4. Es un coste aceptado.
- El reindexado vectorial tiene coste de cómputo, pero es idempotente y no
  afecta a la fuente de verdad.
- Cambiar de modelo de embedding exige nuevo perfil y reindexado.

Detalle: [`../architecture.md`](../architecture.md#53-chroma-diferido-y-condicionado-fase-4).
