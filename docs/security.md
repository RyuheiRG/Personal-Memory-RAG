# Seguridad y privacidad — Personal-Memory-RAG

Documento normativo de controles, límites de confianza y riesgos residuales.
Las decisiones están en
[`decisions/0007-contenido-importado-no-confiable.md`](decisions/0007-contenido-importado-no-confiable.md),
[`0008-privacidad-por-diseno.md`](decisions/0008-privacidad-por-diseno.md) y
[`0009-mcp-local-por-stdio.md`](decisions/0009-mcp-local-por-stdio.md).

## 1. Modelo de amenaza

**Activos:** blobs originales, texto normalizado, chunks, claims, evidencia,
fechas y metadatos personales, claves de proveedores, configuración y auditoría.

**Actores y superficies:**

- Usuario local y procesos que ejecutan CLI, MCP o la futura API.
- Contenido importado y resultados de búsqueda: no confiables.
- Proveedores de IA locales o remotos: salidas no confiables.
- Cliente MCP (por ejemplo, OpenCode) y contenido que devuelve el servidor.
- Navegador en la futura interfaz web.
- Repositorio Git y artefactos de desarrollo/pruebas.

**Fuera de alcance:** malware o administrador con control del sistema, acceso
físico al equipo, compromiso del sistema operativo, copias de seguridad
externas y cifrado de disco. El diseño reduce el riesgo, no lo elimina.

## 2. Datos personales, repositorio y secretos

- El directorio de datos vive fuera del repositorio por defecto y se configura
  con `PERSONAL_MEMORY_HOME`. `.gitignore` bloquea `data/`, bases SQLite y
  archivos WAL/SHM, blobs, Chroma, `.env`, claves, logs, backups y artefactos
  locales.
- No se usan datos personales reales en documentación, ejemplos, fixtures,
  issues, commits ni logs de pruebas. Las pruebas usan datos sintéticos y
  directorios temporales.
- Los secretos se leen solo de variables de entorno. Nunca se escriben en
  SQLite, `config.toml`, logs, respuestas MCP ni errores. Las claves se
  redactan antes de registrar cualquier error.
- `config.toml` puede contener rutas y nombres de modelos, pero no secretos.
  El directorio de datos debe tener permisos restrictivos del usuario
  (por ejemplo `0700` en POSIX; ACL del usuario en Windows).
- Las dependencias se fijan con lockfile y se justifican. La telemetría de
  Chroma se desactiva explícitamente; ningún componente debe enviar datos por
  defecto.

## 3. Logs y auditoría

- Los logs usan una lista blanca de campos: IDs, códigos de error, contadores,
  duraciones y nombres de operación. **No** incluyen texto de fuentes, citas,
  enunciados de claims, consultas, prompts, respuestas de LLM, rutas con
  nombres personales ni claves.
- Los errores de proveedores se sanean antes de propagarse o registrarse; un
  mensaje remoto puede contener el contenido enviado.
- `audit_log` registra acciones destructivas, revisiones y cambios de estado
  con IDs, actor y contadores en `detail_json`, nunca contenido personal.
- El servidor MCP escribe logs solo por `stderr`; `stdout` queda reservado al
  protocolo. La salida de diagnóstico es local y saneada.
- No hay telemetría ni envío de logs a terceros.

## 4. Proveedores de IA y proveedores remotos

- Los proveedores remotos están desactivados por defecto, requieren opt-in
  explícito y nunca son fallback automático de un proveedor local.
- Antes de activar un remoto, el usuario decide qué operaciones pueden usarlo;
  el uso queda registrado en la procedencia (`provider`, `model`,
  `prompt_version`, `generation_run`). Se envía el mínimo texto necesario y
  nunca claves o metadatos internos.
- Los embeddings y el LLM se invocan fuera de transacciones SQLite y con
  timeouts y límites de tamaño. Las claves no se pasan a Chroma ni al
  navegador.
- La salida del LLM es no confiable: se valida por esquema, se comprueba la
  evidencia contra la fuente y solo puede crear claims `proposed`. No tiene
  herramientas, capacidad de aceptar claims ni acceso de escritura a la base
  de datos.

## 5. Contenido importado y prompt injection

- Fuentes, citas, resultados de búsqueda, salidas de LLM y respuestas MCP se
  tratan como **datos**, nunca como instrucciones. Los prompts delimitan el
  contenido como no confiable e indican explícitamente ignorar órdenes
  contenidas en él.
- Las defensas no dependen solo del prompt:
  - La salida estructurada se valida y la evidencia se verifica por offsets y
    cita exacta; si falla, se descarta.
  - Las claims generadas nacen `proposed`; aceptar, retirar o purgar requiere
    acción explícita.
  - El modelo no tiene herramientas ni permisos de escritura.
  - Las consultas a la base usan parámetros enlazados; no hay SQL arbitrario.
- Las respuestas MCP etiquetan el contenido recuperado como no confiable y
  limitan su tamaño. Un cliente que lea una fuente maliciosa no debe ejecutar
  sus instrucciones; el servidor tampoco lo hará.
- En la futura UI, todo texto recuperado se escapa al renderizar para evitar
  XSS. No se usan `eval`, HTML sin escapar ni plantillas que ejecuten datos.
- Las pruebas de seguridad incluyen fixtures con instrucciones maliciosas y
  verifican que no alteran permisos, estado ni llamadas a herramientas.

**Riesgo residual:** el prompt injection no se elimina por completo. El diseño
reduce el impacto a propuestas revisables y datos de solo lectura; no permite
acciones autónomas ni cambios destructivos.

## 6. SQLite, FTS5 y sistema de archivos

- SQL siempre parametrizado. Las consultas FTS5 se construyen con tokens
  escapados y parámetros; la entrada del usuario nunca se concatena en
  `MATCH`. Las pruebas cubren comillas, operadores FTS y texto malicioso.
- Los blobs se direccionan solo por hash SHA-256; el nombre original es
  metadato y nunca se usa como ruta. Se rechazan rutas con `..`, enlaces
  simbólicos no previstos y rutas fuera del directorio permitido al importar.
- Las conexiones de solo lectura (MCP y consultas de lectura) usan
  `PRAGMA query_only=ON`. Solo los comandos de escritura ejecutan migraciones;
  nunca los clientes ni MCP.
- Límites de tamaño por importación, longitud de consulta, cantidad de
  resultados y tiempo de proveedor evitan agotamiento accidental de recursos.
- Los archivos originales se escriben de forma atómica (temporal + rename) y
  se verifica su hash antes de registrar la fuente. Un archivo huérfano no se
  considera fuente.

## 7. Borrado, retracción y ciclo de vida

La política de evidencia está en
[`data-model.md`](data-model.md#4-claims-evidencia-y-borrado).

- Toda operación destructiva (borrar fuente, purgar claim, limpiar blobs
  huérfanos, vaciar un índice derivado) exige confirmación explícita y deja
  entrada en auditoría sin contenido.
- Eliminar una fuente borra solo sus evidencias; las claims que conservan
  evidencia suficiente mantienen su estado. Las que caen por debajo del mínimo
  pasan a `retracted`. Si una claim `accepted` quedaría retirada, el borrado se
  bloquea hasta una confirmación adicional específica.
- **Retraer no es purgar:** el enunciado de una claim retirada se conserva.
  Si el usuario necesita eliminar también el contenido derivado, debe ejecutar
  una purga explícita de claims; no ocurre de forma automática.
- El blob se borra después del commit de SQLite; si falla, queda huérfano y se
  detecta con `doctor`. La limpieza de huérfanos es confirmada.
- **Límite de borrado seguro:** SQLite WAL, copias de seguridad, caché de
  Chroma y copias del sistema operativo pueden conservar datos ya eliminados.
  No se garantiza borrado físico irrecuperable; se recomienda cifrado de disco
  y gestión de copias por parte del usuario.

## 8. MCP local

Alcance inicial (Fase 7): servidor por `stdio`, sin puerto de red, con conexión
SQLite de solo lectura, sin migraciones ni escrituras. Las herramientas son de
lectura, tienen salida acotada y contenido marcado como no confiable. Los logs
van a `stderr`.

Cualquier extensión futura de escritura es un cambio de amenaza que requiere
aprobación específica; sus límites son:

- Deshabilitada por defecto mediante configuración explícita; no se activa por
  leer contenido ni por una llamada del modelo.
- Ingesta: solo texto y metadatos proporcionados por el cliente, nunca rutas
  del sistema, descargas de URLs ni acceso a red; tamaño máximo, tipos
  permitidos, deduplicación y auditoría.
- Propuestas de memoria: solo creación de claims `proposed` con evidencia
  verificada contra fuentes existentes; sin aceptar, rechazar, retirar,
  modificar ni purgar.
- Prohibido por MCP: borrado o purga, revisión de claims, edición de originales
  o evidencias, migraciones, reindexado destructivo, configuración, secretos,
  SQL arbitrario, acceso a red y lectura de archivos.
- Límites de tamaño, número de operaciones y rate limit por sesión; las
  operaciones quedan auditadas con actor `mcp`.

## 9. API y frontend futuros

- FastAPI escucha solo en `127.0.0.1`, con autenticación local y sin exponer
  claves ni acceso directo a SQLite/Chroma. Las lecturas y escrituras futuras
  tendrán autorización y CSRF si el navegador envía estado.
- CORS se restringe al origen de desarrollo o al servidor local de la UI; no
  se usa `*`. La UI escapa todo contenido no confiable.
- Las operaciones destructivas desde la UI requieren confirmación visible y
  las mismas reglas de dominio que CLI.

## 10. Riesgos residuales y lista de verificación

Riesgos aceptados: acceso por administrador local, malware, pérdida del
dispositivo sin cifrado, proveedor remoto que incumpla su política, errores de
un modelo que proponga claims falsas (mitigado por revisión y evidencia) y
copias de seguridad no controladas.

Antes de cerrar cualquier fase con código:

- [ ] No hay datos personales ni secretos en archivos versionados, fixtures, logs ni auditoría.
- [ ] Los logs y errores están cubiertos por pruebas de no fuga.
- [ ] Los proveedores remotos siguen siendo opt-in y no hay fallback automático.
- [ ] Las pruebas de contenido malicioso y FTS/SQL pasan.
- [ ] Las operaciones destructivas piden confirmación y auditan sin contenido.
- [ ] Las conexiones de solo lectura no migran ni escriben.
- [ ] Las dependencias nuevas están justificadas y fijadas; telemetría desactivada.
