# ADR 0007 — Contenido importado no confiable y salida de LLM como propuesta

**Estado:** Aceptado (Fase 1).

## Contexto

Las fuentes personales pueden contener texto diseñado para manipular a un
agente o a un modelo (prompt injection). Un LLM también puede inventar fechas,
autores o afirmaciones plausibles. Ambos son datos no confiables.

## Decisión

Tratar fuentes, citas, resultados, salidas de LLM y respuestas MCP como datos,
nunca instrucciones. Delimitar el contenido en prompts e indicar que se ignoren
sus órdenes, sin depender solo de esa indicación: validar la salida por
esquema, verificar la evidencia contra el texto fuente y descartar candidatas
inválidas. El LLM no recibe herramientas ni escritura y solo produce claims
`proposed`. MCP es inicialmente de solo lectura y etiqueta el contenido
recuperado como no confiable. La futura UI escapa el texto.

## Alternativas descartadas

- **Confiar en el prompt del sistema como única defensa:** insuficiente frente
  a inyección.
- **Aceptar automáticamente salidas del LLM:** convierte alucinaciones en
  memoria.
- **Dar herramientas de escritura al modelo:** amplía el impacto de un texto
  malicioso.

## Consecuencias

- El riesgo de inyección no desaparece; se reduce a propuestas revisables y
  datos de solo lectura.
- Se requiere revisión humana y más pasos de validación.
- Se renuncia a flujos autónomos de memoria; la seguridad y la trazabilidad
  priman.

Detalle: [`../security.md`](../security.md#5-contenido-importado-y-prompt-injection).
