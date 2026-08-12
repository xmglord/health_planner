# health_planner

App Android de rutina de ejercicio y dieta, de un solo usuario, planteada como producto escalable.
Reemplaza un flujo manual con dos agentes de Claude en web. **El problema que resuelve no es la
falta de app: es la falta de histórico estructurado y consultable.**

## Language

- **Conversation with the user: Spanish.**
- **Everything else: English** — documentation (`docs/`, ADRs), code, identifiers, file names,
  commit messages, comments.
- File and folder names: lowercase, `snake_case`, no spaces.

## Reglas no negociables

1. **El LLM nunca produce números.** Una base de datos de alimentos es la fuente de verdad. El LLM
   solo mapea texto libre → entradas de esa base, y expone su confianza. Totales, calorías y macros
   son aritmética en código, reproducible y auditable. Aplica igual con modelo local que con API.
2. **Offline-first.** El backend vive fuera del dispositivo; la app debe funcionar sin él. Sin
   backend se sigue registrando y consultando totales; solo se degradan el parseo de texto libre y
   las sugerencias.
3. **Portabilidad al primer día.** Todo en contenedores, configuración por variables de entorno,
   cero rutas absolutas, base de datos en volumen con backup/restore probado. Migrar del host de
   desarrollo a una VM en la nube debe ser: subir imagen, restaurar dump, apuntar DNS.
4. **Sin consejo médico.** Los cálculos usan fórmulas estándar documentadas y con límites sanos.
   Nada de déficits agresivos ni objetivos fuera de rango razonable.

## Decisiones cerradas (Fase 0)

- **Cliente:** Android nativo.
- **Inferencia:** Ollama en desarrollo, API de Anthropic (Haiku 4.5) en producción, **ambas detrás de
  una interfaz `InferenceProvider` intercambiable**. La decisión definitiva se toma con datos del
  spike de Fase 1, no por preferencia.
- **Báscula:** entrada manual. No automatizar.
- **Rigor:** Docker, CI con pruebas, pre-commit y documentación **acompañan al primer incremento
  vertical, no lo preceden**. El pipeline nace ejercitado por código real.
- **Infraestructura:** se extrae a un repo template aparte entre las Fases 2 y 3, una vez decidido
  el stack. Se instancia y diverge; nunca es dependencia compartida.

## Decisiones NO tomadas — no asumir

- Lenguaje y framework del backend → **Fase 2**
- Base de datos de alimentos concreta → **Fase 1**
- Modelo local concreto y su cuantización → **Fase 1** (límite duro: 6 GB de VRAM)
- Esquema de datos → **Fase 2**

## Proceso

Fases con puerta explícita: 0 marco ✅ → **1 investigación** → 2 arquitectura + ADRs → 3
requerimientos → 4 implementación por incrementos verticales → 5 validación.

**No avanzar de fase sin aprobación explícita del usuario.** Al cerrar cada fase: resumen de lo
decidido, supuestos abiertos, y qué se necesita del usuario para seguir.

La Fase 4 avanza por **incrementos verticales que funcionan**, nunca por capas.

## Estructura

```
docs/           documentación por fase (01-research.md, 02-architecture.md, ...)
docs/adr/       decisiones arquitectónicas, una por archivo
```

## Entorno

Hardware objetivo de desarrollo: GPU con **6 GB de VRAM**. Es el techo duro para cualquier modelo
que se ejecute localmente en lugar de detrás de una API.
