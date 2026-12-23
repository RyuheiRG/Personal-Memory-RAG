# ADR 0005 — Proveedores intercambiables y embeddings desacoplados

**Estado:** Aceptado (Fase 1).

## Contexto

Los modelos cambian y el usuario debe poder usar proveedores locales o
remotos. Si el índice vectorial depende de la función de embedding de Chroma o
el dominio conoce un SDK concreto, cambiar de proveedor se vuelve costoso y se
mezclan espacios vectoriales.

## Decisión

Definir los puertos `EmbeddingProvider` y `LLMProvider` en la capa de
aplicación, con adaptadores locales (Ollama), compatibles con OpenAI y fakes
deterministas para pruebas. Cada `EmbeddingProfile` tiene huella propia
(proveedor, modelo, dimensiones, preprocesado) y colección separada; los
vectores se pasan explícitamente a Chroma. Los proveedores remotos están
desactivados por defecto, requieren opt-in explícito y nunca son fallback
automático. La procedencia de cada salida de LLM se registra. El modelo no
recibe herramientas ni acceso de escritura.

## Alternativas descartadas

- **Llamar SDK de proveedor desde casos de uso:** acoplamiento y pruebas
  dependientes de red.
- **Usar la función de embedding implícita de Chroma:** mezcla proveedor e
  índice y dificulta reconstruir.
- **Un único proveedor fijo:** impide uso local/remoto y pruebas deterministas.

## Consecuencias

- Más adaptadores que mantener, compensado por contratos y pruebas compartidas.
- Cambiar de embedding requiere reindexar el perfil, no reescribir dominio.
- Se renuncia a automatismos específicos de proveedor; la privacidad y el
  control quedan en la aplicación.

Detalle: [`../architecture.md`](../architecture.md#55-proveedores-de-ia).
