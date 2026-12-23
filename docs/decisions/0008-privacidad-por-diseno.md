# ADR 0008 — Privacidad por diseño

**Estado:** Aceptado (Fase 1).

## Contexto

El sistema almacena conversaciones y diario íntimo. Una fuga por Git, logs,
telemetría o un proveedor remoto activado sin intención sería grave.

## Decisión

Mantener los datos fuera del repositorio en `PERSONAL_MEMORY_HOME`, protegidos
por `.gitignore`. Los logs y la auditoría usan lista blanca de campos y nunca
incluyen contenido, consultas, prompts, citas ni claves. Los secretos viven
solo en variables de entorno y se redactan en errores. Los proveedores remotos
son opt-in explícito, sin fallback automático, y su uso queda en procedencia.
La telemetría de dependencias como Chroma se desactiva. Las operaciones
destructivas exigen confirmación; retraer una claim no borra su texto y la
purga es explícita.

## Alternativas descartadas

- **Nube por defecto o telemetría activada:** contradice el carácter
  local-first.
- **Registrar prompts y contenido para depurar:** riesgo de fuga permanente.
- **Eliminar automáticamente todo lo derivado al borrar una fuente:** perdería
  memoria con otras evidencias; se prefiere retracción y purga separadas.

## Consecuencias

- El usuario es responsable de copias de seguridad y cifrado del disco.
- No se garantiza borrado físico irrecuperable (WAL, backups, caché).
- La depuración es menos detallada por defecto; se acepta a cambio de
  privacidad.

Detalle: [`../security.md`](../security.md).
