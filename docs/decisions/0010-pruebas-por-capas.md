# ADR 0010 — Pruebas por capas con proveedores fake deterministas

**Estado:** Aceptado (Fase 1).

## Contexto

Hay que confiar en ingestión, búsqueda, evidencia y borrado sin usar datos
personales reales ni depender de servicios externos inestables o de pago.

## Decisión

Probar por capas: unitarias de dominio, contrato de puertos, integración con
SQLite/FTS5 (y Chroma en Fase 4), e2e de CLI, pruebas MCP y pruebas de
seguridad. Usar proveedores fake deterministas, reloj inyectable, directorios
temporales y fixtures sintéticos versionados. Las pruebas contra proveedores
reales son opt-in y desactivadas por defecto. La puerta de Fase 3 exige pruebas
ejecutadas y aprobación explícita antes de Chroma. Una fase no se cierra si sus
criterios no están probados.

## Alternativas descartadas

- **Solo pruebas e2e con proveedores reales:** lentas, no deterministas y
  arriesgadas para datos personales.
- **Solo pruebas unitarias:** no detectan fallos de SQLite, FTS5 o migraciones.
- **Omitir pruebas de contrato de Chroma:** permitiría mezclar perfiles o
  romper la reconstrucción sin detectarlo.

## Consecuencias

- Suite rápida y repetible sin red ni secretos.
- Los fakes pueden divergir de proveedores reales; se mitiga con pruebas de
  contrato opt-in.
- Mantener fixtures y dobles tiene coste, compensado por la confianza en las
  invariantes críticas.

Detalle: [`../implementation-plan.md`](../implementation-plan.md#5-estrategia-de-pruebas).
