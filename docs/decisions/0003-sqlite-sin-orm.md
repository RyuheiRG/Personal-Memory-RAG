# ADR 0003 — SQLite con `sqlite3`, SQL explícito y migraciones propias

**Estado:** Aceptado (Fase 1).

## Contexto

Se necesita una base transaccional local, búsqueda léxica con FTS5, filtros SQL
y control preciso de invariantes, sin añadir un ORM ni un servidor de base de
datos. El usuario es único y los datos personales exigen durabilidad.

## Decisión

Usar `sqlite3` de la biblioteca estándar, sin ORM. El SQL es explícito y
parametrizado; las migraciones son archivos SQL versionados aplicados por un
runner propio que registra `schema_migrations`. Los casos de uso delimitan
transacciones con `UnitOfWork` y `BEGIN IMMEDIATE`; los repositorios no hacen
commit. Pragmas: WAL, `foreign_keys=ON`, `busy_timeout=5000`,
`synchronous=FULL`. Solo comandos de escritura migran; conexiones de solo
lectura como MCP verifican la versión y nunca migran. Las llamadas a
proveedores externos ocurren fuera de transacción.

## Alternativas descartadas

- **SQLAlchemy/Alembic:** abstracción y dependencias que no compensan el poco
  número de tablas y el control necesario sobre FTS5.
- **PostgreSQL u otra base externa:** más operación y superficie de red para un
  caso local.
- **SQLite sin runner de migraciones:** evolución frágil y difícil de probar.

## Consecuencias

- Mapeo y SQL manuales; se compensan con pruebas de repositorio e integración.
- Control total de triggers FTS5, bloqueos y transacciones.
- Un solo escritor: las escrituras se serializan y las transacciones deben ser
  cortas. `synchronous=FULL` prioriza durabilidad sobre rendimiento.

Detalle: [`../architecture.md`](../architecture.md#4-sqlite-responsabilidades).
