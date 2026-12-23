# ADR 0009 — MCP local por stdio, inicialmente solo lectura

**Estado:** Aceptado (Fase 1).

## Contexto

OpenCode debe poder consultar la memoria personal sin abrir puertos de red ni
dar a un agente capacidad de modificar o destruir datos. Más adelante podría
interesar una ingesta controlada, pero debe tener límites estrictos.

## Decisión

Implementar un servidor MCP local por `stdio` en la Fase 7. Inicialmente solo
expone herramientas de lectura, usa conexión SQLite de solo lectura, no migra,
limita el tamaño de respuesta, etiqueta el contenido como no confiable y
registra solo por `stderr`.

Cualquier escritura futura es una extensión separada, no incluida en las fases
comprometidas y sujeta a aprobación y análisis de amenazas. Si se aprueba:
estar deshabilitada por defecto; permitir solo ingesta de texto/metadatos sin
rutas locales, URLs ni red, y propuestas `proposed` con evidencia verificada;
prohibir borrado, purga, revisión de claims, edición de fuentes/evidencias,
migraciones, configuración, secretos, SQL arbitrario y acceso a red; aplicar
límites, rate limit y auditoría con actor `mcp`.

## Alternativas descartadas

- **Servidor HTTP local desde el inicio:** más superficie de ataque y
  autenticación innecesaria.
- **MCP de lectura/escritura desde el principio:** permite que contenido
  malicioso o un agente descuidado modifiquen memoria.
- **Herramientas de borrado o revisión por MCP:** riesgo destructivo no
  compensado por la comodidad.

## Consecuencias

- El agente no puede guardar memoria directamente en la primera integración.
- La extensión de escritura exigirá nuevo diseño, pruebas y aprobación.
- El alcance inicial es más pequeño, pero seguro y auditable.

Detalle: [`../security.md`](../security.md#8-mcp-local).
