# Arquitectura — Personal-Memory-RAG

Documento normativo de la arquitectura. Las decisiones y sus trade-offs están
en [`docs/decisions/`](decisions/README.md); el esquema detallado en
[`data-model.md`](data-model.md), los controles de privacidad en
[`security.md`](security.md) y las fases en
[`implementation-plan.md`](implementation-plan.md).

## 1. Alcance

Aplicación local-first para un solo usuario, en Python, organizada como
monolito modular. En la Fase 1 solo existe documentación: no hay código de
aplicación, dependencias, base de datos ni frontend.

La arquitectura separa cuatro responsabilidades:

- **Dominio:** modelos, enums e invariantes sin E/S ni frameworks.
- **Aplicación:** casos de uso y puertos; orquesta transacciones y validaciones.
- **Adaptadores:** SQLite/FTS5, blobs, Chroma (Fase 4), proveedores de IA,
  importadores y servidor MCP.
- **Interfaces:** CLI Typer, futura API FastAPI y futuro frontend React.

## 2. Vista de componentes

```text
Interfaces / entrada         Aplicación                         Adaptadores
┌──────────────┐      ┌────────────────────────┐      ┌─────────────────────┐
│ CLI (Typer)  │─────▶│ Casos de uso           │─────▶│ SQLite + FTS5       │
├──────────────┤      │  ingesta, búsqueda,    │      ├─────────────────────┤
│ MCP stdio    │─────▶│  memoria, revisión,    │─────▶│ Blobs de originales │
│ (solo lect.) │      │  borrado, reindexado   │      ├─────────────────────┤
├──────────────┤      └───────────┬────────────┘      │ Chroma (Fase 4)     │
│ API FastAPI  │                  │ puertos           ├─────────────────────┤
│ (futura)     │                  ▼                   │ Embeddings / LLM    │
└──────────────┘      ┌────────────────────────┐      └─────────────────────┘
                      │ Dominio                │
                      │ modelos e invariantes  │
                      └────────────────────────┘
```

Regla de dependencias: `domain` no importa ninguna otra capa; `application`
depende de `domain` y define puertos; los adaptadores implementan puertos; las
interfaces invocan casos de uso. `bootstrap.py` es el único punto de
composición. Un test de arquitectura verificará que no existan imports en
sentido contrario.

### Estructura objetivo del repositorio

```text
Personal-Memory-RAG/
├── AGENTS.md, README.md, .gitignore
├── pyproject.toml, uv.lock            # Fase 2
├── docs/
├── src/personal_memory/
│   ├── domain/
│   ├── application/
│   │   ├── ports/
│   │   └── use_cases/
│   ├── adapters/
│   │   ├── persistence/sqlite/
│   │   │   └── migrations/
│   │   ├── persistence/chroma/         # Fase 4, tras puerta de Fase 3
│   │   ├── providers/embeddings/
│   │   ├── providers/llm/
│   │   ├── importers/
│   │   └── mcp/                        # Fase 7
│   ├── interfaces/cli/                 # Fase 2
│   ├── interfaces/api/                 # Fase 8
│   └── bootstrap.py
├── tests/
│   ├── unit/ contract/ integration/ e2e/ security/ fixtures/
└── web/                                # Fase 9
```

## 3. Almacenamiento y fuentes de verdad

Directorio de datos, fuera del repositorio y configurable con
`PERSONAL_MEMORY_HOME`:

```text
<data_dir>/
├── memory.db (+ WAL/SHM)               # verdad relacional
├── originals/sha256/<prefijo>/<hash>   # blobs inmutables
├── chroma/                             # derivado, descartable (Fase 4)
├── config.toml                         # configuración sin secretos
└── logs/                               # opcional, sin contenido personal
```

- **Originales:** bytes exactos, inmutables, direccionados por SHA-256. Un
  nombre de archivo original es solo metadato, nunca una ruta.
- **SQLite:** fuentes, partes, chunks, claims, evidencia, auditoría y estado de
  indexación. Es la fuente de verdad para todo lo que no es el blob original.
- **FTS5:** índice léxico derivado, mantenido por triggers en la misma
  transacción que los chunks o claims.
- **Chroma:** proyección vectorial derivada y reconstruible desde chunks y un
  perfil de embedding. Nunca es fuente de verdad.
- **Secretos:** solo variables de entorno; nunca en SQLite, `config.toml`,
  logs ni repositorio.

Los timestamps del sistema se guardan en UTC ISO-8601. Las fechas de
acontecimientos conservan precisión, zona si consta y expresión original; las
reglas están en [`data-model.md`](data-model.md#3-identidad-y-tiempo).

## 4. SQLite: responsabilidades

Se usa `sqlite3` de la biblioteca estándar, sin ORM. El detalle de tablas está
en [`data-model.md`](data-model.md); aquí se fija quién hace qué.

### 4.1 Transacciones

- Cada caso de uso que escribe delimita una unidad de trabajo mediante
  `UnitOfWork`; el repositorio recibe la conexión y nunca hace `commit`,
  `rollback` ni `BEGIN`.
- Las escrituras usan `BEGIN IMMEDIATE`; las lecturas usan transacciones de
  solo lectura o consultas autocontenidas.
- No hay transacciones anidadas. Varias operaciones de un caso de uso (fuente,
  partes, chunks, triggers FTS, auditoría) se confirman atómicamente.
- Las llamadas a proveedores externos (LLM, embeddings) ocurren **fuera** de
  la transacción: llamada → validación en memoria → transacción corta para
  persistir.
- Si una operación requiere archivos y base de datos, el orden es: escribir
  blob de forma atómica y luego confirmar SQLite. Un fallo deja como máximo un
  blob huérfano detectable, nunca una fuente apuntando a un blob ausente.

### 4.2 Migraciones

- SQL versionado y embebido en el paquete, aplicado por un runner propio en
  transacción exclusiva; registra versión, nombre y fecha en
  `schema_migrations`, tabla propiedad del runner.
- Las migraciones son hacia adelante e idempotentes respecto a la versión
  registrada. No se modifican migraciones ya publicadas.
- Solo los comandos con permiso de escritura migran. MCP y conexiones de solo
  lectura comprueban la versión esperada y se niegan a operar si no coincide;
  nunca migran.
- El arranque comprueba que SQLite tenga FTS5 (y JSON1) y falla con un mensaje
  claro si faltan.

### 4.3 Repositorios

- Ejecutan SQL explícito y parametrizado; mapean filas a modelos de dominio.
- No toman decisiones de negocio, no llaman a proveedores ni a otros
  repositorios para ocultar escrituras entre agregados.
- La sincronización de FTS5 se hace con triggers dentro de la misma
  transacción; no existe un índice léxico separado que pueda desincronizarse.
- Las invariantes que cruzan tablas (por ejemplo, claim activa con evidencia
  suficiente) se validan en el caso de uso y en pruebas de integridad.

### 4.4 Concurrencia

- Pragmas de conexión: `journal_mode=WAL`, `foreign_keys=ON`,
  `busy_timeout=5000`, `synchronous=FULL`.
- Varios procesos pueden leer a la vez; SQLite serializa las escrituras. Los
  conflictos de bloqueo se devuelven como error reintentable, no se resuelven
  con reintentos indefinidos.
- Las transacciones de escritura son cortas y no esperan a la red. La
  ingesta, la revisión y el reindexado pueden coexistir con lecturas MCP.
- `synchronous=FULL` prioriza durabilidad de datos personales frente a
  rendimiento; la escala prevista es personal.

ADR: [`0003-sqlite-sin-orm.md`](decisions/0003-sqlite-sin-orm.md).

## 5. Flujos principales

### 5.1 Ingesta y persistencia (Fase 3)

1. El importador lee los bytes indicados por el usuario, detecta el formato
   permitido y calcula SHA-256. Si el hash ya existe, informa del duplicado y
   no crea otra fuente.
2. Se escribe el blob de forma atómica en el almacén direccionado por hash.
3. Se extrae texto normalizado versionado y se crean `SourcePart` y `Chunk`
   deterministas con offsets exactos.
4. En una única transacción SQLite se insertan fuente, partes, chunks y
   auditoría; los triggers actualizan FTS5.
5. La búsqueda léxica queda disponible sin ningún índice externo. Los vectores
   no existen hasta la Fase 4.

La normalización no altera el original; las citas y offsets se verifican contra
el texto de la parte.

### 5.2 Búsqueda léxica e híbrida (Fases 3–5)

- **Fase 3:** FTS5 sobre chunks con consultas parametrizadas y tokens
  escapados; filtros de tipo de fuente y fecha resueltos en SQLite. Sin Chroma
  ni LLM.
- **Fase 4, tras la puerta:** candidatos vectoriales desde Chroma para el
  perfil activo de embedding, además de los léxicos. La aplicación fusiona
  listas con Reciprocal Rank Fusion (RRF) y luego hidrata resultados desde
  SQLite.
- **Fase 5:** las claims se recuperan por FTS5 sobre su enunciado y filtros
  estructurados (tipo, estado, entidad cuando exista). Se presentan con su
  evidencia y estado; lo propuesto no se muestra como hecho aceptado.
- La búsqueda no llama a un LLM. Si el índice vectorial no está disponible, la
  búsqueda léxica sigue funcionando y la respuesta lo indica como `degraded`.

Filtros temporales: los chunks usan la fecha de la fuente/parte; las claims
usan la fecha del acontecimiento afirmado. Si la fecha es desconocida, el
registro se excluye cuando hay filtro temporal salvo que se pida
`include_undated`. Nunca se sustituye silenciosamente por la fecha de la
fuente. Reglas completas en [`data-model.md`](data-model.md#3-identidad-y-tiempo).

### 5.3 Chroma: diferido y condicionado (Fase 4)

Chroma no se implementa ni se añade como dependencia hasta superar la puerta de
salida de la Fase 3 (`implementation-plan.md`). Cuando se apruebe:

- Una colección por huella de `EmbeddingProfile` (proveedor, modelo,
  dimensiones y preprocesado). Nunca se mezclan vectores de perfiles distintos.
- Los vectores se calculan siempre con `EmbeddingProvider` y se pasan
  explícitamente; no se usa la función de embedding implícita de Chroma.
- Solo se guardan vector + metadatos mínimos (`chunk_id`, `part_id`,
  `source_id`); el texto se hidrata desde SQLite.
- `chunk_embeddings` registra `pending`, `embedded` o `failed` y el hash del
  texto para detectar obsolescencia. El reindexado reconstruye la colección
  completa de forma idempotente.
- La telemetría de Chroma se desactiva explícitamente. Los filtros por fuente
  se empujan como IDs permitidos o se resuelven con sobre-muestreo y
  posfiltrado documentado.
- Si Chroma falla, la verdad en SQLite y FTS5 no se ve afectada.

ADR: [`0004-busqueda-hibrida-diferida.md`](decisions/0004-busqueda-hibrida-diferida.md).

### 5.4 Memoria estructurada (Fase 5)

1. El caso de uso prepara un prompt con fragmentos delimitados como datos no
   confiables y llama al `LLMProvider` fuera de transacción.
2. La salida se valida contra un esquema. Cada claim candidata debe incluir
   tipo, enunciado y evidencia localizable; la aplicación comprueba que la
   cita coincide exactamente con el texto de la parte en los offsets
   indicados. Si falla, la candidata se descarta.
3. Las claims válidas se guardan como `proposed` en una transacción corta con
   su `generation_run`. El modelo no puede crear claims `accepted`, editar
   fuentes ni borrar.
4. La revisión humana acepta, rechaza, retira o marca superseded. Solo las
   claims activas con evidencia suficiente son memoria vigente.

Política de borrado y umbrales: [`data-model.md`](data-model.md#4-claims-evidencia-y-borrado).
ADR: [`0006-memoria-estructurada-y-evidencia.md`](decisions/0006-memoria-estructurada-y-evidencia.md).

### 5.5 Proveedores de IA

Puertos `EmbeddingProvider` y `LLMProvider`; adaptadores locales (Ollama) y
compatibles con OpenAI, más fakes deterministas para pruebas. Los proveedores
remotos requieren opt-in explícito, nunca son fallback automático y su uso
queda en la procedencia. El LLM no recibe herramientas ni acceso a base de
datos. Detalle en
[`0005-proveedores-intercambiables.md`](decisions/0005-proveedores-intercambiables.md).

### 5.6 MCP (Fase 7)

Servidor local por stdio, sin puerto de red. En la Fase 7 es **solo lectura**:
conexión SQLite de solo lectura, sin migraciones ni escrituras, respuestas
acotadas y contenido etiquetado como no confiable. Los logs van a `stderr`.

La extensión futura para ingesta controlada y propuestas de memoria no forma
parte de las fases comprometidas. Sus límites están en
[`0009-mcp-local-por-stdio.md`](decisions/0009-mcp-local-por-stdio.md) y
[`security.md`](security.md#8-mcp-local). ADR 0009 es la referencia normativa.

### 5.7 API y frontend futuros

FastAPI (Fase 8) expone casos de uso por HTTP en `127.0.0.1`, inicialmente solo
lectura, con autenticación local y origen restringido. React + Vite +
TypeScript (Fase 9) consume esa API; nunca accede directamente a SQLite,
Chroma ni a claves de proveedores. CORS se limita al origen de desarrollo y no
se expone contenido sin escapar.

## 6. Pruebas y mantenibilidad

Las pruebas se organizan por capas (unitarias, contrato, integración, e2e,
seguridad) con datos sintéticos y proveedores fake deterministas. Las pruebas
en vivo contra proveedores son opt-in. Detalle y criterios en
[`implementation-plan.md`](implementation-plan.md#5-estrategia-de-pruebas) y
ADR [`0010-pruebas-por-capas.md`](decisions/0010-pruebas-por-capas.md).

## 7. Fuera de alcance

Sincronización multi-dispositivo, multiusuario, microservicios, búsqueda
federada, ejecución autónoma de acciones por LLM y reemplazo de originales por
resúmenes. Cualquier ampliación requiere actualizar documentación, ADRs y
criterios antes de implementar.
