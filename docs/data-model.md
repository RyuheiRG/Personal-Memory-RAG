# Modelo de datos y esquema SQLite — Personal-Memory-RAG

Documento normativo del dominio y del almacenamiento. El DDL es el diseño
objetivo; no se ejecuta ni existe base de datos hasta la Fase 3, y cada
migración se aplica en la fase indicada. Las reglas de transacciones y
concurrencia están en [`architecture.md`](architecture.md#4-sqlite-responsabilidades).

## 1. Principios del modelo

- El blob original es la fuente de verdad y es inmutable.
- El texto de una `SourcePart` es una extracción normalizada versionada; los
  offsets de chunks y evidencias se refieren siempre a ese texto exacto.
- Todo derivado (normalización, chunks, FTS, embeddings, claims) es
  reconstruible o revisable y lleva versión o procedencia.
- Lo desconocido se representa como `NULL` o `unknown`; nunca se infiere.
- Las claims no se editan en su enunciado o tipo: una corrección es una claim
  nueva relacionada. Solo cambian estado y vínculos de revisión.

## 2. Entidades y objetos de valor

| Concepto | Campos principales | Notas |
|---|---|---|
| `Source` | id, kind, title?, author?, occurred (start/end/precision/tz/raw), original_sha256, size, mime, imported_at, importer_version, metadata | Original inmutable. `author` o fecha ausentes son `NULL`. `kind`: `journal_entry`, `conversation`, `note`, `document`. |
| `SourcePart` | id, source_id, ordinal, speaker?, occurred (opcional), text, text_sha256, normalizer_version | Unidad interna (párrafo o mensaje). El texto normalizado es el espacio de coordenadas de citas y chunks. |
| `Chunk` | id, part_id, ordinal, char_start, char_end, text, text_sha256, chunker_version | Derivado determinista; el id se deriva de parte, offsets y versión del chunker. |
| `EmbeddingProfile` | id (huella), provider, model, dimensions, config_hash, distance_metric | Identifica un espacio vectorial; nunca se mezclan perfiles. |
| `ChunkEmbedding` | profile_id, chunk_id, text_sha256, status, embedded_at?, error_code? | Estado del índice derivado; no guarda vectores. |
| `GenerationRun` | id, purpose, provider, model, prompt_version, status, fechas, error_code? | Procedencia de una extracción; sin prompts ni respuestas crudas por defecto. |
| `Claim` | id, kind, statement, status, event (start/end/precision/tz/raw), author_type, generation_run_id?, fechas | Afirmación estructurada con tipo epistémico y estado de revisión. |
| `Evidence` | id, claim_id, part_id, char_start, char_end, quote, stance, created_at | Cita verificada contra `SourcePart.text`. |
| `ClaimRelation` | from_claim_id, to_claim_id, relation, created_at | Relaciones entre claims: `supports`, `contradicts`, `refines`, `supersedes`. |
| `Entity` / `EntityAlias` | id, kind, canonical_name; alias | Fase 6, condicionada a un caso de uso validado. |
| `ClaimEntity` | claim_id, entity_id, role | Vinculación de claims a entidades. |
| `AuditEntry` | id, at, actor, action, entity_type?, entity_id?, detail_json | Solo IDs, acciones y contadores; nunca contenido personal. |

### Taxonomía epistémica (`Claim.kind`)

| Tipo | Significado |
|---|---|
| `fact` | Proposición afirmada explícitamente en una fuente; no implica verdad objetiva. |
| `observation` | Regularidad, diferencia o hecho visible en las fuentes, sin causalidad. |
| `interpretation` | Significado o valoración; debe presentarse como interpretación. |
| `hypothesis` | Explicación tentativa no establecida. |
| `pattern` | Recurrencia a través de fuentes, partes o momentos. |
| `unknown` | Laguna o pregunta explícita; conserva la evidencia de dónde se observa. |

### Estados de una Claim (`Claim.status`)

| Estado | Significado |
|---|---|
| `proposed` | Candidata pendiente de revisión. Las generadas por modelo nacen aquí. |
| `accepted` | Revisada y aceptada por el usuario como memoria vigente. |
| `rejected` | Revisada y descartada; no se recupera por defecto. |
| `superseded` | Reemplazada por otra claim; la relación `supersedes` va de la claim nueva a la reemplazada en `claim_relations`. |
| `retracted` | Ya no tiene apoyo suficiente o fue retirada; se conserva como historial, no como memoria vigente. |

Aceptar una hipótesis no cambia su `kind`. `rejected`, `superseded` y
`retracted` son estados finales en el flujo normal; una corrección se crea como
claim nueva. Las claims `proposed` y `accepted` son las activas para búsqueda;
las propuestas siempre se etiquetan y nunca se presentan como aceptadas.

## 3. Identidad y tiempo

- IDs de fuentes, partes, claims, evidencias y ejecuciones: UUID en `TEXT`.
  Los chunks usan un hash determinista de `(part_id, char_start, char_end,
  chunker_version)` para que re-chunkear sea idempotente.
- Timestamps del sistema (`imported_at`, `created_at`, etc.): UTC ISO-8601 con
  `Z`.
- Fechas de acontecimiento: `occurred_start`, `occurred_end`, precisión
  (`unknown`, `year`, `month`, `day`, `minute`, `second`), zona si consta y
  expresión original (`_raw`). Si la precisión es `unknown`, los extremos son
  `NULL` y `_raw` puede conservar la expresión textual.
- La conversión a UTC solo se hace si la zona horaria es conocida. Si no se
  conoce, se conserva la hora civil tal como consta y no se asume zona.
  `occurred_start`/`occurred_end` son comparables solo dentro de la misma
  convención; el dominio valida el orden y la coherencia con la precisión.
- La fecha de una fuente (`Source.occurred_*`) no es la fecha de un
  acontecimiento descrito en una claim (`Claim.event_*`). No se copia ni se
  infiere una a partir de la otra. Una fecha desconocida permanece desconocida.

**Filtros temporales en búsqueda:** los chunks se filtran por la fecha de su
fuente/parte; las claims por `Claim.event_*`. Un registro con fecha desconocida
se excluye cuando hay filtro temporal salvo que se solicite explícitamente
`include_undated`. Si la zona es desconocida, la comparación se hace por fecha
civil y se marca la ambigüedad; nunca se convierte silenciosamente a UTC.

## 4. Claims, evidencia y borrado

### 4.1 Evidencia válida y mínimos

- Una evidencia es válida si su claim existe, su parte y fuente existen, y
  `quote` coincide exactamente con `part.text[char_start:char_end]` con
  `char_end > char_start`. La inmutabilidad de las partes hace estables los
  offsets; `doctor` puede reverificar la integridad.
- Solo la postura `supports` cuenta para el mínimo. `contradicts` y `context`
  se conservan como información, pero por sí solas no sostienen una claim.
- Toda claim debe tener al menos **una** evidencia `supports` válida en su
  creación. Los `pattern` requieren al menos **dos** evidencias `supports`
  válidas. El umbral se valida en el dominio y en base de datos no se puede
  imponer con un trigger simple; se prueba en integración y con consultas de
  integridad en `doctor`.
- Las claims generadas por modelo se persisten como `proposed` con
  `author_type = 'model'` y una `GenerationRun`. Las candidatas cuya evidencia
  no se puede verificar se descartan completas; no se guardan a medias.

### 4.2 Política de borrado de una fuente

Eliminar una fuente es una operación destructiva con confirmación explícita.
El caso de uso, en una única transacción SQLite:

1. Localiza las evidencias cuya `part_id` pertenece a la fuente y las elimina.
2. Evalúa cada claim afectada según la tabla siguiente.
3. Elimina partes y chunks (los triggers mantienen FTS5); después, la fuente.
4. Registra la acción en `audit_log` sin contenido personal.

| Situación de la claim tras quitar la evidencia | Resultado |
|---|---|
| Conserva al menos el mínimo de evidencias `supports` válidas (1 general, 2 `pattern`) | Conserva tipo y estado; solo pierde la evidencia eliminada. |
| `proposed` queda por debajo del mínimo | Pasa a `retracted`; se registra la causa en auditoría. |
| `accepted` quedaría por debajo del mínimo | El borrado se **bloquea** y muestra el impacto; requiere una confirmación explícita adicional del usuario. Si se confirma, pasa a `retracted`. |
| `rejected`, `superseded` o ya `retracted` | Conserva su estado; las evidencias eliminadas no lo cambian. |

- **Retraer no es purgar:** `retracted` conserva el enunciado de la claim y su
  historial. Borrar una fuente no elimina automáticamente claims derivadas que
  conservan otra evidencia ni borra el texto de las retiradas.
- La purga de claims (borrado físico de enunciados y evidencias) es una
  operación destructiva separada, con confirmación explícita, que no forma
  parte del borrado de una fuente.
- El blob original se borra después del commit de SQLite. Si el borrado del
  archivo falla, queda un huérfano detectable; `doctor` puede listarlo y una
  limpieza confirmada lo elimina. Nunca debe quedar una fuente apuntando a un
  blob ausente.
- Reimportar el mismo contenido tras un borrado crea una fuente y IDs nuevos;
  no reactiva claims retiradas.

## 5. Esquema SQLite por migraciones

`sqlite3` sin ORM. El runner crea y posee `schema_migrations(version, name,
applied_at)`; las migraciones numeradas crean el resto. Los `CHECK` de enums,
tamaños y offsets son obligatorios; las invariantes cruzadas se validan en
aplicación y pruebas. Los timestamps de sistema son `TEXT` ISO-8601 UTC.

### Migración `0001` — fuentes y chunks (Fase 3)

Tablas: `sources`, `source_parts`, `chunks`, `chunks_fts`, `audit_log`.

```sql
CREATE TABLE sources (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('journal_entry','conversation','note','document')),
  title TEXT,
  author TEXT,                         -- NULL = desconocido; nunca inferido
  occurred_start TEXT,
  occurred_end TEXT,
  occurred_precision TEXT NOT NULL DEFAULT 'unknown'
    CHECK (occurred_precision IN ('unknown','year','month','day','minute','second')),
  occurred_tz TEXT,
  occurred_raw TEXT,
  original_sha256 TEXT NOT NULL UNIQUE,
  original_size INTEGER NOT NULL CHECK (original_size >= 0),
  mime_type TEXT,
  imported_at TEXT NOT NULL,
  importer_version TEXT NOT NULL,
  metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
  CHECK (
    (occurred_precision = 'unknown' AND occurred_start IS NULL AND occurred_end IS NULL)
    OR (occurred_precision <> 'unknown' AND occurred_start IS NOT NULL)
  )
);
CREATE INDEX idx_sources_occurred_start ON sources(occurred_start);

CREATE TABLE source_parts (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
  speaker TEXT,
  occurred_start TEXT,
  occurred_end TEXT,
  occurred_precision TEXT NOT NULL DEFAULT 'unknown'
    CHECK (occurred_precision IN ('unknown','year','month','day','minute','second')),
  occurred_tz TEXT,
  occurred_raw TEXT,
  text TEXT NOT NULL,
  text_sha256 TEXT NOT NULL,
  normalizer_version TEXT NOT NULL,
  UNIQUE (source_id, ordinal)
);

CREATE TABLE chunks (
  id TEXT PRIMARY KEY,
  part_id TEXT NOT NULL REFERENCES source_parts(id) ON DELETE CASCADE,
  ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
  char_start INTEGER NOT NULL CHECK (char_start >= 0),
  char_end INTEGER NOT NULL CHECK (char_end > char_start),
  text TEXT NOT NULL,
  text_sha256 TEXT NOT NULL,
  chunker_version TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (part_id, char_start, char_end, chunker_version)
);

CREATE VIRTUAL TABLE chunks_fts USING fts5(
  text,
  content='chunks',
  content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2'
);
-- Triggers AFTER INSERT/DELETE/UPDATE en chunks sincronizan chunks_fts.
-- Reconstrucción: INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild');

CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  actor TEXT NOT NULL CHECK (actor IN ('user','system','mcp')),
  action TEXT NOT NULL,
  entity_type TEXT,
  entity_id TEXT,
  detail_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(detail_json))
);
```

### Migración `0002` — seguimiento vectorial (Fase 4, tras la puerta)

Solo se aplica cuando la Fase 3 está aprobada. No guarda vectores.

```sql
CREATE TABLE embedding_profiles (
  id TEXT PRIMARY KEY,                 -- huella del perfil
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  dimensions INTEGER NOT NULL CHECK (dimensions > 0),
  config_hash TEXT NOT NULL UNIQUE,
  distance_metric TEXT NOT NULL CHECK (distance_metric = 'cosine'),
  created_at TEXT NOT NULL
);

CREATE TABLE chunk_embeddings (
  profile_id TEXT NOT NULL REFERENCES embedding_profiles(id) ON DELETE CASCADE,
  chunk_id TEXT NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
  text_sha256 TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','embedded','failed')),
  embedded_at TEXT,
  error_code TEXT,
  PRIMARY KEY (profile_id, chunk_id)
);
CREATE INDEX idx_chunk_embeddings_status ON chunk_embeddings(profile_id, status);
```

### Migración `0003` — claims, evidencia y relaciones entre claims (Fase 5)

Tablas: `generation_runs`, `claims`, `evidence`, `claim_relations`,
`claims_fts`. `claim_relations` vive aquí porque `superseded` necesita su
vínculo desde el primer día.

```sql
CREATE TABLE generation_runs (
  id TEXT PRIMARY KEY,
  purpose TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  prompt_version TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('running','completed','failed')),
  started_at TEXT NOT NULL,
  finished_at TEXT,
  error_code TEXT
);

CREATE TABLE claims (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL
    CHECK (kind IN ('fact','observation','interpretation','hypothesis','pattern','unknown')),
  statement TEXT NOT NULL CHECK (length(trim(statement)) > 0),
  status TEXT NOT NULL
    CHECK (status IN ('proposed','accepted','rejected','superseded','retracted')),
  event_start TEXT,
  event_end TEXT,
  event_precision TEXT NOT NULL DEFAULT 'unknown'
    CHECK (event_precision IN ('unknown','year','month','day','minute','second')),
  event_tz TEXT,
  event_raw TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  author_type TEXT NOT NULL CHECK (author_type IN ('user','model')),
  generation_run_id TEXT REFERENCES generation_runs(id) ON DELETE SET NULL,
  CHECK (
    (event_precision = 'unknown' AND event_start IS NULL AND event_end IS NULL)
    OR (event_precision <> 'unknown' AND event_start IS NOT NULL)
  )
);
CREATE INDEX idx_claims_status_kind ON claims(status, kind);

CREATE TABLE evidence (
  id TEXT PRIMARY KEY,
  claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  part_id TEXT NOT NULL REFERENCES source_parts(id) ON DELETE RESTRICT,
  char_start INTEGER NOT NULL CHECK (char_start >= 0),
  char_end INTEGER NOT NULL CHECK (char_end > char_start),
  quote TEXT NOT NULL CHECK (length(quote) > 0),
  stance TEXT NOT NULL CHECK (stance IN ('supports','contradicts','context')),
  created_at TEXT NOT NULL,
  UNIQUE (claim_id, part_id, char_start, char_end)
);
CREATE INDEX idx_evidence_claim ON evidence(claim_id);
CREATE INDEX idx_evidence_part ON evidence(part_id);

CREATE VIRTUAL TABLE claims_fts USING fts5(
  statement,
  content='claims',
  content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2'
);
-- Triggers AFTER INSERT/DELETE/UPDATE en claims sincronizan claims_fts.

CREATE TABLE claim_relations (
  from_claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  to_claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  relation TEXT NOT NULL CHECK (relation IN ('supports','contradicts','refines','supersedes')),
  created_at TEXT NOT NULL,
  -- En supersedes: from = claim nueva, to = claim reemplazada.
  PRIMARY KEY (from_claim_id, to_claim_id, relation),
  CHECK (from_claim_id <> to_claim_id)
);
```

`evidence.part_id` usa `ON DELETE RESTRICT`: el borrado de una fuente no puede
saltarse el caso de uso que retira claims. El borrado de una claim (purga)
cascadea sus evidencias y relaciones.

### Migración `0004` — entidades y vínculos (Fase 6, condicional)

Solo se implementa si existe un caso de uso validado para consultar y
relacionar entidades.

```sql
CREATE TABLE entities (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('person','place','organization','topic','event','other')),
  canonical_name TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (kind, canonical_name)
);

CREATE TABLE entity_aliases (
  entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
  alias TEXT NOT NULL,
  PRIMARY KEY (entity_id, alias)
);
CREATE INDEX idx_entity_aliases_alias ON entity_aliases(alias);

CREATE TABLE claim_entities (
  claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE RESTRICT,
  role TEXT NOT NULL DEFAULT 'mentioned'
    CHECK (role IN ('subject','object','mentioned')),
  PRIMARY KEY (claim_id, entity_id, role)
);
```

### FTS5: reglas de consulta

- `chunks_fts` y `claims_fts` son índices derivados con `content='...'` y
  `content_rowid='rowid'`; los triggers de insert/update/delete viven en la
  misma migración que la tabla fuente.
- Las consultas se construyen con parámetros enlazados y tokens escapados;
  nunca se pasa la entrada del usuario directamente a `MATCH`.
- `INSERT INTO <fts>(<fts>) VALUES('rebuild')` reconstruye desde la tabla
  fuente. El runner y `doctor` comprueban que FTS5 y JSON1 estén disponibles.

## 6. Mapeo a Chroma (Fase 4)

- Colección por huella de `EmbeddingProfile`; nunca se comparten vectores de
  perfiles distintos.
- ID de vector = `chunk.id`. Metadatos mínimos: `chunk_id`, `part_id`,
  `source_id`. El texto no se guarda en Chroma; se hidrata desde SQLite.
- Los vectores se generan con `EmbeddingProvider` y se pasan explícitamente;
  no se usa la función de embedding implícita de Chroma. La distancia es
  coseno.
- `chunk_embeddings` registra estado y `text_sha256`; un cambio de chunk o de
  perfil deja el vector obsoleto. El reindexado reconstruye la colección desde
  chunks y perfil, de forma idempotente.
- La telemetría de Chroma se desactiva. Si Chroma se pierde o corrompe, se
  elimina la colección y se reconstruye; FTS5 sigue operativo.

## 7. Invariantes verificables

1. `sources.original_sha256` es único; el blob referenciado existe y su hash
   coincide con el nombre.
2. `chunk.text == part.text[char_start:char_end]`; `text_sha256` coincide.
3. Toda evidencia cumple `quote == part.text[char_start:char_end]` y su claim
   existe.
4. Toda claim `proposed` o `accepted` tiene al menos el mínimo de evidencias
   `supports` válidas (1 general, 2 `pattern`).
5. Si una claim está `superseded`, existe una relación `supersedes` desde la
   claim reemplazante (`from_claim_id`) hacia ella (`to_claim_id`); no hay
   relaciones de una claim consigo misma.
6. No existen claims activas huérfanas tras un borrado de fuente; las que
   caen por debajo del mínimo quedan `retracted` y auditadas.
7. Los índices FTS5 pueden reconstruirse y producir los mismos IDs
   recuperables.
8. `audit_log`, `generation_runs` y logs no contienen texto de fuentes,
   enunciados, citas, prompts ni claves.
