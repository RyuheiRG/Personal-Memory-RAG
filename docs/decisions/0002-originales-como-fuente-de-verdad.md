# ADR 0002 — Originales inmutables como fuente de verdad

**Estado:** Aceptado (Fase 1).

## Contexto

Los resúmenes, normalizaciones e índices pueden perder matices o cambiar con
el tiempo. El valor del sistema depende de poder volver siempre al documento
original y de que toda afirmación derivada sea comprobable.

## Decisión

Guardar los bytes originales como blobs inmutables direccionados por SHA-256,
con metadatos en SQLite. El texto normalizado de cada `SourcePart` es un
derivado versionado y el espacio de coordenadas de chunks y evidencias. Chunks,
FTS5, embeddings y claims son reconstruibles o revisables; nunca sustituyen al
original. Reimportar el mismo hash no crea otra fuente.

## Alternativas descartadas

- **Guardar solo texto normalizado o resúmenes:** pérdida irreversible de
  formato y detalles.
- **Guardar originales dentro de SQLite:** dificulta blobs grandes, copias y
  verificación por hash.
- **Documentos editables in-place:** rompe offsets, evidencia y trazabilidad.

## Consecuencias

- Las copias de seguridad deben incluir SQLite y el almacén de blobs.
- Los fallos entre sistema de archivos y base de datos dejan huérfanos
  detectables, nunca fuentes sin original.
- La evidencia se valida contra texto inmutable; eliminar una fuente exige un
  caso de uso explícito y afecta a las claims según la política de evidencia.

Detalle: [`../data-model.md`](../data-model.md).
