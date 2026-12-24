# Plan de implementación — Personal-Memory-RAG

Documento normativo de fases, puertas de validación y criterios de aceptación.
Cada fase requiere aprobación explícita del usuario antes de empezar. No se
declara una fase terminada si sus criterios no han sido probados.

## 1. Reglas generales

- Antes de cada fase se presentan archivos a modificar, objetivos, riesgos y
  criterios de aceptación; después se implementa solo esa fase.
- No se avanza a la siguiente fase sin aprobación explícita.
- La Fase 4 (Chroma) está bloqueada hasta superar la **puerta de salida de la
  Fase 3** y obtener aprobación.
- Los datos de prueba son sintéticos y viven en directorios temporales. Nunca
  se usan datos personales reales ni secretos en el repositorio.
- Toda dependencia nueva se justifica con su necesidad, alternativas y coste.
  SQLite se usa con `sqlite3` sin ORM; Chroma no se añade hasta la Fase 4.
- Las decisiones y los criterios se mantienen sincronizados: si una fase
  cambia un contrato, se actualizan documentos, ADRs y pruebas en la misma
  fase.
- **Definición de terminado:** criterios de aceptación verificados con pruebas
  ejecutadas, lint y tipado cuando exista código, documentación coherente, sin
  datos personales ni secretos en artefactos, y operaciones destructivas con
  confirmación y auditoría.

## 2. Resumen de fases

| Fase | Objetivo | Salida clave |
|---|---|---|
| 1 | Documentación arquitectónica y ADRs | Este conjunto de documentos |
| 2 | Esqueleto, configuración, logging, migraciones, `doctor` y pruebas | Base ejecutable sin dominio |
| 3 | Ingesta, originales, SQLite, chunks, FTS5, búsqueda léxica | **Puerta de validación** |
| 4 | Embeddings, Chroma por perfil, búsqueda híbrida RRF y reindexado | Búsqueda semántica condicionada a la puerta |
| 5 | Claims, evidencia, extracción con LLM como propuesta y revisión | Memoria estructurada trazable |
| 6 | Entidades y vínculos estructurados | Solo con caso de uso validado |
| 7 | Servidor MCP local por stdio | Solo lectura |
| 8 | API FastAPI local | Lectura en `127.0.0.1` |
| 9 | Frontend React + Vite + TypeScript | Interfaz sobre la API |

La escritura controlada por MCP es una extensión condicional **fuera** de estas
nueve fases y requiere aprobación específica.

## 3. Fases

### Fase 1 — Documentación arquitectónica y ADRs (completada)

**Archivos:** `AGENTS.md`, `README.md`, `.gitignore`, `docs/architecture.md`,
`docs/data-model.md`, `docs/security.md`, `docs/implementation-plan.md`,
`docs/decisions/README.md` y los diez ADRs `docs/decisions/0001` a `0010`.

**Objetivos:** fijar arquitectura, modelo, esquema, seguridad, fases, pruebas y
decisiones; proteger el repositorio desde el inicio.

**Riesgos:** contradicciones documentales, diseño prematuro o falsa sensación
de seguridad. Mitigación: revisión cruzada, separación de detalle normativo y
ADR, y riesgos residuales explícitos.

**Criterios de aceptación:**

- Los diez principios están trazados a documentos, ADRs y pruebas previstas.
- Cada ADR es conciso y contiene contexto, decisión, alternativas y
  consecuencias; no duplica el detalle de los documentos principales.
- `architecture.md` define responsabilidades de transacciones, migraciones,
  repositorios y concurrencia de SQLite.
- Existe una puerta verificable entre Fases 3 y 4; Chroma no figura como
  dependencia, tabla ni criterio de la Fase 3 salvo como trabajo futuro.
- `data-model.md`, `security.md`, ADR 0006 y este plan comparten la política de
  evidencia: conservar claims con evidencia suficiente, retraer solo por debajo
  del mínimo, bloquear con confirmación adicional claims `accepted`, y separar
  retracción de purga.
- MCP es solo lectura en Fase 7; los límites de escritura futura están
  definidos y fuera de las fases comprometidas.
- `Personal-Memory-RAG` es el nombre del repositorio y `personal_memory` el del
  paquete en toda la documentación.
- `.gitignore` cubre directorio de datos, SQLite/WAL/SHM, blobs, Chroma,
  `.env`, claves, logs, backups y artefactos locales, sin ignorar migraciones
  SQL ni archivos fuente.
- No se crea código, base de datos, dependencias ni frontend; solo los archivos
  enumerados.

### Fase 2 — Esqueleto y base técnica (completada)

**Entregables:** `pyproject.toml` y lockfile; paquete `src/personal_memory`
con capas vacías y `bootstrap.py`; configuración tipada con
`PERSONAL_MEMORY_HOME`; logging con lista blanca de campos; runner de
migraciones SQL y `UnitOfWork` base; CLI mínima con `doctor`; arnés de pruebas,
linter, tipado y test de dirección de dependencias; `.env.example`.

**Riesgos:** dependencias innecesarias, fuga de configuración en logs, runner
de migraciones que migre en lectura. Mitigación: justificar cada dependencia,
probar redacción de logs y conexiones de solo lectura.

**Criterios de aceptación:**

- `doctor` verifica Python, SQLite, FTS5 y JSON1, permisos del directorio de
  datos y versión de esquema cuando exista, sin mostrar secretos ni contenido.
  Si el directorio no existe, advierte y comprueba el ancestro existente sin
  crear archivos ni directorios.
- Los logs usan lista blanca; un campo desconocido provoca un error controlado
  sin incluir su nombre ni su valor y no se descarta silenciosamente.
- El runner prevalida todos los archivos SQL y aplica las pendientes en una
  única transacción atómica que incluye `schema_migrations`, el esquema y los
  registros de versión, nombre, checksum y fecha. Si una migración falla, se
  revierte todo lo realizado en esa ejecución y se conserva el estado previo.
  Las pruebas cubren migraciones vacías, SQL malformado, inconsistencias entre
  archivos y registros aplicados y fallo de una migración posterior a otra
  exitosa. Una conexión de solo lectura rechaza esquemas incompatibles y nunca
  migra.
- Los tests de arquitectura fallan si `domain` o `application` importan capas
  prohibidas.
- No existe dependencia de Chroma, ni código de dominio, ni esquema de negocio.

### Fase 3 — Ingesta, persistencia y búsqueda léxica

**Entregables:** migración `0001`; almacén de blobs content-addressed;
importadores Markdown/TXT y conversaciones JSONL con esquema común documentado;
normalización y chunker deterministas versionados; triggers y consultas FTS5;
búsqueda léxica con filtros de tipo y fecha; borrado de fuente con confirmación
y auditoría; comandos CLI de importación, búsqueda, inspección y borrado;
`doctor` con comprobaciones de integridad. Sin Chroma, sin embeddings, sin LLM
y sin claims.

**Riesgos:** offsets inexactos, pérdida de originales, consultas FTS
inyectadas, bloqueos de SQLite, borrado incompleto. Mitigación: pruebas de
rondas exactas, parámetros enlazados, transacciones cortas y pruebas de fallo.

**Criterios de aceptación — puerta de salida hacia Fase 4:**

- Importar crea blob inmutable + fuente + partes + chunks; reimportar el mismo
  contenido no duplica la fuente; los datos y la búsqueda persisten tras
  reiniciar el proceso.
- Todo chunk y toda cita futura cumplen `text == part.text[char_start:char_end]`;
  re-chunkear con la misma versión produce los mismos IDs.
- FTS5 recupera por términos y filtros; reconstruir el índice produce los
  mismos IDs recuperables; consultas con comillas, operadores y texto
  malicioso están cubiertas y parametrizadas.
- Los filtros temporales excluyen fechas desconocidas salvo
  `include_undated`; no se sustituyen por la fecha de la fuente.
- Borrar una fuente exige confirmación, elimina fuente/partes/chunks/FTS y el
  blob (o deja huérfano detectable si falla el archivo) y audita sin contenido.
- `doctor` detecta blobs huérfanos, hashes incorrectos y desajustes de offsets.
- No existe adaptador, tabla, dependencia ni llamada a Chroma; la suite pasa
  sin ningún servicio externo.
- Se presentan evidencias de pruebas y se obtiene aprobación explícita antes de
  la Fase 4.

### Fase 4 — Embeddings y búsqueda semántica (condicionada)

**Entregables:** puerto `EmbeddingProvider`; `EmbeddingProfile` con huella;
adaptador local (Ollama) y fake determinista; adaptador Chroma con telemetría
desactivada; migración `0002`; estados `pending`/`embedded`/`failed`;
`chunk_embeddings`; búsqueda híbrida con RRF y filtros SQL; reindexado completo
y reparación de pendientes. Cualquier adaptador remoto requiere opt-in y
configuración aprobada; nunca es fallback.

**Riesgos: mezclar espacios vectoriales, deriva del índice, fuga de datos a un
proveedor remoto, dependencia dura de Chroma. Mitigación: colecciones por perfil,
reconstrucción desde SQLite, opt-in explícito, degradación controlada.

**Criterios de aceptación:**

- No se inicia sin la puerta de Fase 3 aprobada.
- Cada perfil usa su propia colección; no se consultan ni mezclan vectores de
  perfiles distintos; cambiar de modelo exige reindexar.
- Los vectores se generan fuera de Chroma y se pasan explícitamente; no se usa
  su embedding implícito.
- Reconstruir el índice desde chunks y perfil produce los mismos IDs
  recuperables; un vector de texto obsoleto se detecta y reemplaza.
- Si Chroma falla o se elimina, FTS5 sigue respondiendo y la búsqueda informa
  `degraded`; no se pierde verdad.
- La búsqueda híbrida fusiona listas con RRF y filtra por fechas/fuentes en
  SQLite; no invoca un LLM. Los tests usan embeddings fake deterministas y
  Chroma en directorio temporal.
- Sin opt-in explícito no hay llamadas a proveedores remotos ni telemetría.

### Fase 5 — Memoria estructurada, evidencia y revisión

**Entregables:** migración `0003` (`generation_runs`, `claims`, `evidence`,
`claim_relations`, `claims_fts`); puerto `LLMProvider` con fake y adaptador
local; extracción como propuesta con validación de esquema y verificación de
cita/offsets; comandos de revisión (aceptar, rechazar, retirar, marcar
superseded); búsqueda de claims con filtros de tipo/estado; política de borrado
de fuentes con umbrales de evidencia y confirmación reforzada; purga explícita
de claims; pruebas de inyección de prompts y de no fuga en logs.

**Riesgos:** claims inventadas sin apoyo, evidencia no verificable, borrado que
deje memoria activa sin sustento o que borre demasiado. Mitigación: propuestas,
verificación exacta, umbrales y confirmaciones.

**Criterios de aceptación:**

- Toda claim nueva (propuesta o de usuario) tiene evidencia `supports`
  verificada; todo `pattern` tiene al menos dos; una cita u offset incorrecto
  descarta la candidata completa.
- Las claims generadas por modelo quedan `proposed`, con `generation_run` y
  procedencia; ningún camino permite al modelo aceptar, borrar o editar.
- Al eliminar una fuente, una claim con múltiples evidencias que conserva el
  mínimo mantiene tipo y estado; una `proposed` por debajo del mínimo pasa a
  `retracted`; una `accepted` afectada bloquea el borrado salvo confirmación
  adicional; `rejected`, `superseded` y `retracted` no cambian de estado.
- Retraer no borra el enunciado; la purga es una operación separada, confirmada
  y auditada. Reimportar una fuente no reactiva claims retiradas.
- La búsqueda devuelve claims con evidencia y estado; las propuestas se
  etiquetan y no se presentan como aceptadas.
- Las pruebas de prompt injection, logs sin contenido y auditoría sin contenido
  pasan; los proveedores remotos siguen siendo opt-in.

### Fase 6 — Entidades y vínculos (condicional)

**Entregables:** migración `0004` (`entities`, `entity_aliases`,
`claim_entities`) y casos de uso de consulta/vinculación, solo si se aprueba un
caso de uso real validado.

**Riesgos:** entidades inferidas sin evidencia o abstracción sin uso. Mitigación:
no iniciar sin caso de uso; toda vinculación deriva de claims con evidencia y
revisión.

**Criterios de aceptación:** se definen y aprueban junto con el caso de uso
antes de implementar; incluyen pruebas de evidencia, filtros por entidad y no
regresión de búsqueda/borrado.

### Fase 7 — MCP local por stdio (solo lectura)

**Entregables:** servidor MCP por stdio con conexión SQLite de solo lectura;
herramientas de lectura acotadas (búsqueda, consulta de fuente, consulta de
claim y listado reciente); etiquetado de contenido no confiable; límites de
respuesta; configuración de OpenCode documentada; pruebas con cliente MCP.

**Riesgos:** prompt injection desde contenido devuelto, escritura accidental,
migraciones desde el servidor, fuga en logs. Mitigación: solo lectura,
`query_only`, salida acotada, etiqueta de confianza y `stderr`.

**Criterios de aceptación:**

- El servidor no abre puertos de red ni ejecuta migraciones; usa conexión de
  solo lectura y rechaza esquemas incompatibles.
- No existen herramientas de escritura, borrado, SQL arbitrario ni acceso a
  rutas. Las respuestas tienen tamaño máximo y contenido marcado como no
  confiable.
- `stdout` contiene solo protocolo; logs y errores van a `stderr` y están
  saneados. Las pruebas cubren listado de herramientas, límites y que una
  fuente con instrucciones maliciosas no altera el comportamiento.

### Fase 8 — API FastAPI local

**Entregables:** aplicación FastAPI en `127.0.0.1` que expone casos de uso de
lectura; autenticación local; configuración de CORS restringida; pruebas de
contrato HTTP.

**Riesgos:** exposición en red, XSS desde contenido, filtración de claves.
Mitigación: loopback por defecto, autenticación, CORS restringido y escape.

**Criterios de aceptación:** no escucha fuera de loopback sin opt-in; requiere
autenticación; no devuelve secretos ni detalles internos; contenido no confiable
se etiqueta y se escapa; las pruebas de API reutilizan datos sintéticos.

### Fase 9 — Frontend React + Vite + TypeScript

**Entregables:** aplicación `web/` que consume la API local; búsqueda,
visualización de fuentes/claims con evidencia y flujos de revisión/borrado con
confirmación cuando la API los exponga.

**Riesgos:** XSS, fuga de datos al navegador, acciones destructivas accidentales.
Mitigación: escape, sin claves ni acceso directo a SQLite/Chroma, confirmaciones
y pruebas de UI.

**Criterios de aceptación:** todo contenido recuperado se escapa; no hay claves
ni acceso directo a almacenes; las acciones destructivas muestran confirmación
y resultado; las pruebas e2e usan API y datos sintéticos.

### Extensión futura — MCP con escritura controlada (no comprometida)

Fuera de las nueve fases. Requiere propuesta, análisis de amenazas y aprobación
específicos. Límites normativos en
[`decisions/0009-mcp-local-por-stdio.md`](decisions/0009-mcp-local-por-stdio.md)
y [`security.md`](security.md#8-mcp-local): escritura deshabilitada por defecto;
solo ingesta de contenido/metadatos sin rutas ni red y propuestas `proposed` con
evidencia verificada; nunca borrado, revisión, migraciones, SQL arbitrario ni
secretos.

## 4. Dependencias previstas

No se instala ninguna en Fase 1. Las candidatas se justifican y aprueban en su
fase: `uv` para entorno y lockfile; `Typer` para CLI; `pytest`, `ruff` y
`mypy` para calidad; configuración tipada con Pydantic si aporta validación
necesaria; `chromadb` solo en Fase 4; SDK MCP solo en Fase 7; `fastapi` y
`uvicorn` solo en Fase 8; React/Vite/TypeScript solo en Fase 9. Los adaptadores
de proveedores usan HTTP estándar o SDK mínimos justificados; las pruebas usan
fakes, no servicios externos.

## 5. Estrategia de pruebas

- **Unitarias:** dominio puro (offsets, temporalidad, umbrales de evidencia,
  RRF, transiciones de estado, validación de citas) con reloj y proveedores
  fake deterministas.
- **Contrato:** suites reutilizables para repositorios, `LexicalIndex`,
  `VectorIndex`, `EmbeddingProvider` y `LLMProvider`; las pruebas contra
  proveedores reales son opt-in, desactivadas por defecto y nunca usan datos
  personales.
- **Integración:** SQLite temporal con migraciones y FTS5; ingesta →
  persistencia → búsqueda; Chroma temporal en Fase 4; borrados y recuperación
  ante fallos.
- **E2E de CLI:** `CliRunner` contra directorio temporal y proveedores fake;
  confirman borrados, salidas y códigos de error.
- **MCP:** cliente contra servidor stdio; solo lectura, límites, etiqueta de
  contenido no confiable y stdout limpio.
- **Seguridad:** path traversal, consultas FTS maliciosas, límites de tamaño,
  evidencias fuera de rango, prompt injection en fuentes, redacción de logs y
  errores; verificación de que `.gitignore` no oculta migraciones ni fuente.
- **Datos y determinismo:** fixtures sintéticos versionados en el repo; los
  datos reales solo se prueban localmente y nunca se versionan. No se persigue
  un porcentaje de cobertura como sustituto de probar invariantes.
