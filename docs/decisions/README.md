# Decisiones de arquitectura (ADRs)

Índice de los ADRs de **Personal-Memory-RAG**. Cada ADR es conciso: registra
contexto, decisión, alternativas descartadas y consecuencias. El detalle
normativo vive en [`../architecture.md`](../architecture.md),
[`../data-model.md`](../data-model.md),
[`../security.md`](../security.md) e
[`../implementation-plan.md`](../implementation-plan.md).

| ADR | Decisión | Estado |
|---|---|---|
| [0001](0001-monolito-modular-local-first.md) | Monolito modular local-first y dirección de dependencias | Aceptado |
| [0002](0002-originales-como-fuente-de-verdad.md) | Originales inmutables como fuente de verdad; derivados reconstruibles | Aceptado |
| [0003](0003-sqlite-sin-orm.md) | SQLite con `sqlite3`, SQL explícito, migraciones propias y responsabilidades de transacción/concurrencia | Aceptado |
| [0004](0004-busqueda-hibrida-diferida.md) | FTS5 primero; Chroma diferido tras puerta de Fase 3; fusión híbrida RRF | Aceptado |
| [0005](0005-proveedores-intercambiables.md) | Proveedores intercambiables y perfiles de embedding aislados | Aceptado |
| [0006](0006-memoria-estructurada-y-evidencia.md) | Claims tipadas, evidencia obligatoria y retracción parcial | Aceptado |
| [0007](0007-contenido-importado-no-confiable.md) | Contenido importado no confiable y salida de LLM como propuesta | Aceptado |
| [0008](0008-privacidad-por-diseno.md) | Privacidad por diseño: datos fuera de Git/logs y remotos opt-in | Aceptado |
| [0009](0009-mcp-local-por-stdio.md) | MCP local por stdio, solo lectura inicial y límites de escritura futura | Aceptado |
| [0010](0010-pruebas-por-capas.md) | Pruebas por capas con proveedores fake deterministas | Aceptado |

Los ADRs no se modifican retroactivamente en su decisión: un cambio se registra
como ADR nuevo que referencia y reemplaza al anterior.
