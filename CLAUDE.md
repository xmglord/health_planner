# health_planner

Sistema de un solo usuario para dieta y entrenamiento, planteado como producto escalable. Reemplaza
un flujo con dos agentes de Claude en web que usan Google Sheets como base de datos. **El problema
no es la falta de app ni de parser: es que hoy el LLM lleva las cuentas.** Los cálculos, el
inventario y el histórico tienen que vivir en código, y el registro de entrenamiento tiene que ser
estructurado por serie.

## Language

- **Conversation with the user: Spanish.**
- **Everything else: English** — documentation (`docs/`, ADRs), code, identifiers, file names,
  commit messages, comments.
- File and folder names: lowercase, `snake_case`, no spaces.

## Repositorio público

Este repo es público (decidido 2026-12-03). En cada sesión, antes de escribir un archivo o un
mensaje de commit:

- **Nada de datos personales de salud ni de registros reales** en código, docs, tests, fixtures,
  vectores ni mensajes de commit: pesos, composición corporal, ingestas, comidas, metas propias,
  fases de dieta, ayunos, temas clínicos, rutina y horarios, ni cifras leídas de
  producción o de las exportaciones.
- **Ejemplos, vectores y pruebas usan valores ficticios** y el catálogo sintético. Un caso
  inspirado en un día real conserva la forma, nunca los números.
- **Los datos reales viven solo** en la base de producción y en el repo privado
  `health_planner_data`. Lo medido en producción se reporta al usuario en la conversación, no se
  escribe aquí.
- Tampoco: correos, nombres de los proyectos de claude.ai, el empleador ni rutas del home.
- Si un hallazgo o una decisión necesita un dato real para entenderse, se escribe en abstracto
  ("el inventario acumulaba fracciones") y el detalle va al repo de datos.
- **Candado:** `scripts/check_public.py` corre en pre-commit, commit-msg y pre-push (`pre-commit
  install` los instala los tres) y en CI como respaldo. Lee la lista privada
  `health_planner_data/public_denylist.txt`; sin ella falla. Cuando aparezca un dato personal
  nuevo que la lista no cubra, se agrega ahí, no aquí.

## Reglas no negociables

1. **El LLM nunca produce números.** El catálogo de productos (datos de etiqueta) y, como respaldo,
   una base de alimentos externa son la fuente de verdad. El LLM solo mapea texto o fotos a
   entradas y expone su confianza. Totales, calorías, macros, inventario y **progresión de
   entrenamiento** son aritmética o reglas en código, reproducibles y auditables. Las estimaciones
   desde foto se guardan marcadas como estimadas, nunca mezcladas en silencio con lo pesado.
2. **Offline-first en el cliente Android.** Sin conexión se sigue registrando y consultando. El
   camino por chat requiere conexión por naturaleza.
3. **Portabilidad al primer día.** Todo en contenedores, configuración por variables de entorno,
   cero rutas absolutas, base de datos en volumen con backup/restore probado. Migrar de host debe
   ser: subir imagen, restaurar dump, apuntar DNS.
4. **Sin consejo médico.** Fórmulas estándar documentadas y con límites sanos. Nada de déficits
   agresivos ni objetivos fuera de rango razonable. Ayunos, medicamentos y temas clínicos quedan
   fuera del producto.

## Decisiones cerradas

- **Rumbo (ADR 0001, 2026-11-17):** backend de dominio expuesto primero como **servidor MCP** al
  cliente de Claude del usuario; **dieta es el primer incremento**, entrenamiento el segundo, y
  después un **cliente Android nativo** para registrar sesiones offline. Se importan las hojas
  actuales para conservar el histórico.
- **Báscula:** entrada manual. No automatizar.
- **Rigor:** Docker, CI con pruebas, pre-commit y documentación **acompañan al primer incremento
  vertical, no lo preceden**. El pipeline nace ejercitado por código real.
- **Infraestructura:** su primera versión vive en este repo (el MCP remoto necesita hosting desde
  el incremento 1); se extrae a un repo template después. Se instancia y diverge; nunca es
  dependencia compartida.
- **Costo de operación (2026-11-18):** idealmente **< 10 USD/mes** en total; es una meta, no un
  tope duro: se puede pasar con razón explícita. Toda decisión con costo recurrente lo declara en
  USD/mes, junto con el riesgo de que suba.
- **Dominio (2026-11-18):** `xmglord.com`, personal y reutilizable entre proyectos (Cloudflare
  Registrar, DNS en Cloudflare). El MCP vive en **`health.xmglord.com`** (elegido 2026-11-20; conector
  `https://health.xmglord.com/mcp`), que no cambia. La URL del conector es el `resource` de OAuth: no debe
  depender del proveedor de hosting.
- **Backend (ADR 0002, 2026-11-18):** Python 3.13 sobre el SDK oficial `mcp` 2.x, con su servidor
  de autorización. Las cuentas que Android tenga que hacer offline se especifican una vez como
  vectores de prueba compartidos.
- **Base de datos (ADR 0003, 2026-11-18):** SQLite en volumen, con Litestream a R2 y la restauración
  probada en CI; SQL portable (SQLAlchemy Core + Alembic) para poder migrar a Postgres si algún día
  hay multiusuario.
- **Hosting (ADR 0004, 2026-11-18):** Fly.io, una máquina de 512 MB siempre encendida y un volumen,
  detrás de un subdominio propio; ~4.70 USD/mes. El plan de salida es Render.
- **Autorización (ADR 0005, 2026-11-18):** servidor OAuth dentro del proceso; clientes por CIMD con
  lista blanca de los de Claude y DCR apagado (confirmado por el spike 4a, 2026-11-19); login con
  Google para una sola cuenta. Los documentos CIMD van **fijados en el repo**, no se descargan:
  `claude.ai` le pone challenge de Cloudflare a Fly (enmienda del 2026-11-20).
- **Arquitectura del incremento 1 (2026-11-18):** invariantes, esquema, herramientas MCP y
  estimación de metas en `docs/02-architecture.md`.
- **Tooling de desarrollo (ADR 0006, 2026-11-20):** pip + pip-tools con hashes, Ruff, mypy
  `--strict`, pytest, gitleaks; todo en contenedor salvo pre-commit. Versiones exactas y con al
  menos 7 días publicadas. Se evita concentrar el tooling en Astral/OpenAI: Ruff es la excepción.
- **Requerimientos del incremento 1 (Fase 3, 2026-11-20):** escenarios, contratos, vectores de
  prueba, import y cutover, no funcionales, evaluación del agente y definición de terminado en
  `docs/03-requirements.md`; los vectores y su referencia en `test_vectors/`.
- **Progresión de entrenamiento (ADR 0007, 2026-12-11):** las reglas de la tarea 7 tal cual; el
  RIR se registra sin ajustar la carga hasta decidirlo con datos. Enmienda del 2026-12-16 abajo.
- **Garmin (ADR 0008, 2026-12-16):** python-garminconnect fijado, dentro del backend en Fly con
  tokens de un login propio; sin API Personal; se llama a Garmin solo a pedido desde el chat.
  Caminos: planeada → re-etiquetada (siempre confirmada en el chat) → manual.
  El backend es el registro; Garmin, un espejo.
- **Arquitectura del incremento 2 (2026-12-16):** sección 7 de `docs/02-architecture.md`. Los
  requerimientos de fuerza están aprobados (2026-12-25, `docs/03-requirements.md` §8); los de
  carrera ya se pueden escribir (el spike 6 pasó el 2026-12-24).
- **Enmienda al ADR 0007 (2026-12-16):** reglas de carrera R2–R8 y drop sets que progresan por
  tramo. Intervalos con el protocolo de la fuente: la evidencia gana sobre la costumbre.
- **Enmiendas a los ADR 0007 y 0008 (2026-12-24):** los saltos de carga de más de 10% exigen 2 reps
  sobre el tope y se revierten si la sesión queda corta; en peso corporal el 10% se mide contra
  cuerpo + carga; "quedarse corto" es el promedio de las series; la descarga es solo del ejercicio
  estancado; re-etiquetar en Garmin sin entrenamiento planeado siempre pide confirmación.
- **Leer etiquetas con la API de Claude (ADR 0010, 2026-12-25):** primer componente que llama a un
  modelo. Foto desde la app → el servidor la lee con Haiku 5.5 → el usuario revisa y guarda. El modelo
  solo copia lo impreso; tope de 5 USD al mes en el servidor; la foto no se guarda.
- **El día a día vive en la app (ADR 0011, 2026-12-26):** claude.ai queda para análisis y Claude Code
  para mejoras. El código hace el trabajo pesado al planear y un modelo barato (Haiku) solo
  interpreta notas o propone combinaciones, nunca cantidades. Todo lo que llama a un modelo lleva la
  marca menta con estrella. Orden: despensa y edición del plan → semana de dieta → semana de
  entrenamiento con carrera → comer fuera con foto.
- **Inferencia local / `InferenceProvider`:** fuera de la ruta crítica mientras el LLM sea el
  cliente de Claude del usuario. Vuelve solo si un componente del sistema llama a un modelo.

## Decisiones NO tomadas — no asumir

- Lectura de datos del reloj desde Android → **antes del incremento 3**, sin verificar

## Proceso

Fases con puerta explícita: 0 marco ✅ → 1 investigación ✅ (2026-11-18) → 2 arquitectura
+ ADRs ✅ (2026-11-19) → 3 requerimientos ✅ (2026-11-20) → **4 implementación por incrementos
verticales** → 5 validación. Estado y tareas: `docs/00-phase-plan.md`.

**No avanzar de fase sin aprobación explícita del usuario.** Al cerrar cada fase: resumen de lo
decidido, supuestos abiertos, y qué se necesita del usuario para seguir.

La Fase 4 avanza por **incrementos verticales que funcionan**, nunca por capas.

## Estructura

```
docs/           documentación por fase (01-research.md, 02-architecture.md, ...)
docs/adr/       decisiones arquitectónicas, una por archivo
spikes/         experimentos medidos (fuera de la ruta crítica)
test_vectors/   vectores de prueba compartidos y su implementación de referencia (ADR 0002)
```

Datos reales del usuario: ver "Repositorio público".

## Entorno

GPU de desarrollo con 6 GB de VRAM (~4.6 GiB útiles, medido); solo importa si la inferencia local
vuelve a la ruta crítica.
