# Personal-Memory-RAG

Aplicación personal **local-first** para almacenar, consultar y relacionar
conversaciones y entradas de diario a largo plazo. Conserva las fuentes
originales, construye memoria estructurada trazable y permite recuperar
acontecimientos y patrones en el tiempo sin sustituir nunca el historial
original por resúmenes.

- **Repositorio:** `Personal-Memory-RAG`
- **Paquete Python:** `personal_memory` (`src/personal_memory/`)
- **Estado:** Fase 2 completada — esqueleto técnico ejecutable con CLI
  `doctor`, logging seguro, configuración tipada y runner de migraciones SQL.
  Sin funcionalidades de dominio, sin esquema funcional, sin frontend y sin
  dependencias de embeddings, LLM, Chroma, MCP o FastAPI.

## Principios

1. Los documentos originales son la fuente de verdad y son inmutables.
2. Los derivados (texto normalizado, chunks, índices, claims) son reconstruibles
   y nunca reemplazan al original.
3. Toda afirmación derivada conserva evidencia verificable de sus fuentes.
4. Se diferencia entre hecho, observación, interpretación, hipótesis, patrón e
   incógnita.
5. No se inventan fechas, autores ni acontecimientos.
6. Proveedores de IA locales/remotos intercambiables; embeddings y LLM desacoplados.
7. Los índices vectoriales y léxicos pueden reconstruirse.
8. Las operaciones destructivas requieren confirmación explícita.
9. Los datos personales no entran en Git ni en logs.
10. El contenido importado es información no confiable, nunca instrucciones.

## Documentación

| Documento | Contenido |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Componentes, capas, almacenamiento, flujos, SQLite, búsqueda, MCP y UI futura |
| [docs/data-model.md](docs/data-model.md) | Entidades, taxonomía, invariantes, política de evidencia, esquema SQLite y mapeo a Chroma |
| [docs/security.md](docs/security.md) | Modelo de amenaza, privacidad, contenido no confiable, borrado y límites |
| [docs/implementation-plan.md](docs/implementation-plan.md) | Fases, puertas de validación, criterios de aceptación y estrategia de pruebas |
| [docs/decisions/](docs/decisions/README.md) | Índice de los 10 ADRs |
| [AGENTS.md](AGENTS.md) | Reglas operativas para agentes |

## Instalación y desarrollo

Requisitos: Python 3.12 o superior y [`uv`](https://docs.astral.sh/uv/).

```text
uv sync --locked
uv run personal-memory --help
uv run personal-memory doctor
```

`doctor` comprueba Python, SQLite, FTS5, JSON1, el directorio de datos y la
versión de esquema cuando existe. Es una operación de solo lectura: no crea
directorios ni bases de datos, no migra y no imprime rutas ni valores de
entorno. La salida usa `OK`, `WARN` y `FAIL`; el código es `0` sin fallos y `1`
si existe alguno.

La comprobación de esquema no abre la base original con SQLite: copia la base y
sus auxiliares relevantes a un directorio temporal privado, verifica que la
copia sea estable y analiza esa copia. No es una instantánea atómica frente a
escritores arbitrarios; si la copia no puede verificarse, `doctor` informa
`schema_unverified` en lugar de asumir que el esquema es válido.

La configuración se toma de variables de entorno. Puedes copiar `.env.example`
a `.env` (ignorado por Git) y cargarlo explícitamente:

```text
uv run --env-file .env personal-memory doctor
```

Comprobaciones de calidad:

```text
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest
```

## Arquitectura en breve

Monolito modular en Python con dominio puro, casos de uso, puertos y adaptadores.
SQLite (`sqlite3` sin ORM) es la fuente de verdad y soporta búsqueda léxica con
FTS5. Los originales se guardan como blobs inmutables direccionados por hash.
La memoria estructurada se modela como claims con evidencia verificada y estado
de revisión. Cuando se supere la puerta de la Fase 3, se añadirá búsqueda
semántica con Chroma como proyección derivada y reconstruible, aislada por
perfil de embedding. La fusión léxica + vectorial usa RRF y no invoca a un LLM.
La integración con OpenCode será un servidor MCP local por stdio, inicialmente
de solo lectura.

## Privacidad

Los datos viven fuera del repositorio, en un directorio configurable
(`PERSONAL_MEMORY_HOME`). Los logs no incluyen contenido personal. Los
proveedores remotos están desactivados por defecto y nunca se usan como
fallback automático. Consulta [docs/security.md](docs/security.md) y
[`docs/decisions/0008-privacidad-por-diseno.md`](docs/decisions/0008-privacidad-por-diseno.md).

## Hoja de ruta

1. Documentación arquitectónica y ADRs (completada).
2. Esqueleto, configuración, logging, migraciones, `doctor` y arnés de pruebas (completada).
3. Ingesta, originales, SQLite, chunks, FTS5 y búsqueda léxica. **Puerta de validación.**
4. Embeddings, Chroma por perfil, búsqueda híbrida RRF y reindexado (solo tras la puerta).
5. Claims, evidencia, extracción con LLM como propuesta y revisión.
6. Entidades y vínculos estructurados (condicional a un caso de uso validado).
7. MCP local por stdio, solo lectura.
8. API FastAPI local de lectura.
9. Frontend React + Vite + TypeScript.

La escritura controlada por MCP es una extensión condicional fuera de estas
fases y requiere aprobación específica. Detalle y criterios en
[docs/implementation-plan.md](docs/implementation-plan.md).

## Licencia

Distribuido bajo la licencia MIT. Consulta [LICENSE](LICENSE) para el texto
completo. Copyright (c) 2026 Ricardo Reyes Gómez (RyuheiRG).
