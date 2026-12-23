# ADR 0001 — Monolito modular local-first

**Estado:** Aceptado (Fase 1).

## Contexto

Personal-Memory-RAG es una aplicación personal, de un solo usuario, que debe
funcionar en local, proteger datos privados y ser fácil de mantener y respaldar.
No hay requisitos de escala horizontal ni de equipos independientes.

## Decisión

Construir un monolito modular en Python con capas `domain`, `application`,
`adapters` e `interfaces`. Las dependencias apuntan hacia dentro: el dominio no
conoce E/S ni frameworks; los casos de uso definen puertos; los adaptadores los
implementan; `bootstrap.py` compone. CLI, MCP y la futura API son entradas que
invocan casos de uso, no dueños de lógica. El paquete es `personal_memory`.

## Alternativas descartadas

- **Microservicios:** coste operativo y de consistencia innecesario para un
  usuario local.
- **Script monolítico sin capas:** rápido al inicio, pero mezcla proveedores,
  persistencia y reglas, dificultando pruebas y cambios de proveedor.

## Consecuencias

- Despliegue y copias de seguridad simples; una sola base de verdad.
- El acoplamiento se controla con reglas de import y un test de arquitectura.
- La UI futura se integra por API sin conocer SQLite ni proveedores.

Detalle: [`../architecture.md`](../architecture.md).
