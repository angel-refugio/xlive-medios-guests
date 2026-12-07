# X Live Medios — CLAUDE.md

Detalle completo y preguntas abiertas: `PROJECT_BRIEF.md`.

## Objetivo
Hoy no existe ningún sistema, base de datos ni registro previo de invitados; es la primera vez que se recopila esta información (canal YouTube `@xlivemedios`, contenido desde 2022).
Meta: base de datos de talento/invitados que permita buscar rápido, por ejemplo "cantantes de cierta edad de cierta alcaldía" o "quiénes son actores", porque se trabaja con alcaldías, patrocinadores y eventos y buscar uno por uno es inviable.
Resultado esperado: al buscar "cantantes", cada invitado con sus participaciones (entrevistas/eventos) y datos de contacto (celular, páginas oficiales, patrocinador). Contactos: páginas oficiales extraídas como candidatos + captura manual progresiva; no se importan contactos personales del teléfono ni se inventan.
Organización: categoría, tipo de talento, edad, alcaldía, programa y temporada.

## Alcance
- **Dentro**: sistema de invitados, videos, programas, temporadas, categorías y participaciones + app web de consulta y administración. YouTube solo como fuente de metadatos.
- **Fuera** (sin aprobación explícita): streaming/RTMP/HLS, transcodificación, CDN, hospedaje de video, reemplazo de YouTube.

## Reglas de trabajo
- No inventar requisitos ni datos. No ampliar alcance. Lo ambiguo es pregunta abierta, no se asume.
- Cambios incrementales y verificables. Sin arquitectura multiagente.
- Los campos son opcionales: un video puede no tener invitados (la IA lo marca "sin invitados", reclasificable por un humano) y un invitado puede tener contactos parciales, editables después.
- Categoría del invitado (talento) = catálogo configurable N↔N, opcional, creable desde la app; alcaldías = catálogo de CDMX editable; tipo de video (entrevista/evento/podcast…) es catálogo configurable. No hay temporadas; programa y "parte de otro video" son opcionales. Edad aproximada (búsqueda por rangos); alcaldía del invitado y del evento.
- Todos los videos van bajo el nombre "X Live Medios": nunca mencionar el nombre anterior del canal en el sistema, UI ni datos. Esto no aplica a "Expandete TV": es el nombre de un programa/segmento del catálogo `Program` como cualquier otro (igual que "V2H TV" o "Inzzania TV"), confirmado por el usuario; sus videos se analizan igual que el resto y se asocian a ese programa por catálogo, sin bloqueo ni excepción.
- Contactos del invitado: cualquier tipo del catálogo `contact_types`; "propio / mánager / patrocinador" es la **relación** del contacto (el patrocinador y el mánager son contactos del invitado, no entidades). Fuentes: texto del video (link, @handle, correo, teléfono; sin scraping ni búsquedas externas) y captura manual. Nunca se inventan.
- Sin contactos de conductores: se identifican y no se guardan (si un conductor aparece como invitado, es invitado).
- Contactos protegidos: ocultos por defecto (solo un indicador); verlos, buscarlos, editarlos, aprobarlos o exportarlos pide la contraseña del admin, validada en el backend. Nunca se escriben en logs. Duración del desbloqueo y fase de implementación: pregunta abierta.
- Todo (consultar, revisar, editar) se hace desde la app, sin SQL, según permisos.
- Todo dato extraído por IA es candidato hasta validación humana.
- Trabajar siempre en la fase activa del roadmap; no adelantar fases sin acuerdo.
- **Pruebas**: todo código nuevo lleva pruebas automatizadas (ingesta, BD, lógica de negocio, endpoints) y manejo de errores con mensajes/logs claros que indiquen en qué módulo y función ocurrió el fallo. Las escribo yo; las ejecuta el usuario.
- **Git**: commits locales (Conventional Commits). Yo propongo el commit tras un cambio significativo; el usuario decide. **Nunca `git push`.** Secretos (`.env`, keys) fuera de Git.
- **Terminal**: no ejecutar instalaciones ni pruebas (`pip install`, `npm install`, `pytest`, `docker`…). Indicar el comando al usuario y pedir la salida, resumida si es larga.
- **Idioma**: docs y comentarios en español; código, tablas y endpoints en inglés.
- **Graphify**: si existe `graphify-out/`, usarlo como mapa de contexto antes de explorar archivo por archivo; regenerar con `/graphify .` tras cambios estructurales grandes.

## Stack
- Backend: Python + FastAPI
- BD: PostgreSQL en contenedor Docker; pgAdmin como servicio en `docker-compose.yml` para demo al cliente (DBeaver solo si el usuario lo pide)
- Frontend: React
- Extracción de candidatos: **Claude (API de Anthropic)**, decidido por el usuario el 2026-10-07 según `docs/Propuesta_extracción_invitados_Claude.md` (reemplaza a Ollama `qwen2.5:3b`, que sigue en el código hasta que el piloto de 150 videos y la integración lo sustituyan; no se reemplaza antes del piloto). Solo título y descripción (sin transcripciones), reglas/regex antes del LLM, por lotes agrupados por serie. Claude Code o la API comparten instrucciones, JSON de salida e importador. `ANTHROPIC_API_KEY` en `.env`, nunca en Git. Los contactos se extraen y asocian al invitado en la misma llamada. **El extractor por API se hace al final, después de la carga histórica masiva (Fase 7), que usa Claude Code (`claude -p`)** (decisión del usuario, 2026-10-08)
- Usuario único de la app: "administrador" con todos los permisos (por ahora)
- Fuente de datos: YouTube Data API v3

## Roadmap (fase 6 cerrada con la opción A — plan en `docs/PHASE6_PLAN.md`; la opción B (registro de contactos del equipo) fue descartada por el usuario el 2026-12-02; **fase activa: 7, carga por semestres desde 2022, hechas 2024-1 a 2026-2 (hasta noviembre de 2026); 2023 y anteriores pendientes (otra sesión) — progreso en `docs/FASE7_PROGRESO.md`**; fase 4 en `docs/PHASE4_PLAN.md`; fase 3 en `docs/PHASE3_PLAN.md`; fase 2 en `docs/PHASE2_PLAN.md`; cambio aprobado el 2026-12-07 dentro de la fase 7: búsqueda por conductor, unificación de nombres y programas, en `docs/PLAN_CONDUCTORES_Y_PROGRAMAS.md`)
1. Diseño y fundación (modelo de datos, arquitectura, entorno) — completada
2. Autenticación y CRUD base — completada
3. Pipeline de ingesta (ETL con IA) + Staging Review — completada (2026-10-12); **pendiente: actualizar las instrucciones a v6 en cuanto se revisen ~100 videos y antes de la carga masiva (Fase 7)**
4. Buscador y filtros — completada (2026-10-16)
5. Exportación a CSV y PDF (tablas), con contraseña del admin — completada (2026-10-16)
6. Seguimiento de re-contacto — **opción A completada (2026-10-30)**: tiempo sin salir (última participación, insignia, filtro y columnas en la exportación); **opción B descartada (2026-12-02)**: no se implementa el registro de contactos del equipo
7. Carga histórica masiva — **en curso (2026-12-02)**: alcance desde 2022 (2020–2021 fuera, agregables con `--until 2022-01-01`); 1,786 de 3,403 videos en la BD; faltan 2023 y 2022; la revisión humana (~1,600 videos) es el cuello de botella
8. Pulido, pruebas y entrega
