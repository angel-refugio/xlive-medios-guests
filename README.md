# X Live Medios

Base de datos de invitados/talento del canal de YouTube `@xlivemedios`, con una app web
para consultarla y administrarla. Requisitos completos en `PROJECT_BRIEF.md`;
reglas de trabajo en `CLAUDE.md`.

## Estado
- Fase 1 (Diseño y fundación): completada.
- Fase 2 (Autenticación y CRUD base): completada. La app permite iniciar sesión como
  administrador y administrar catálogos, invitados (con categorías y contactos), videos
  cargados a mano y participaciones (invitado ↔ video), todo desde la interfaz.
- Fase 3 (pipeline de ingesta con IA + Staging Review): completada (backend y frontend,
  ver `docs/PHASE3_PLAN.md`). Trae videos del canal, propone invitados/contactos/"sin
  invitados" con reglas de regex y un LLM local (Ollama), y la app permite aceptar, editar o
  rechazar cada candidato antes de que se vuelva dato final. Sin disparador automático todavía
  (FR-011, se dispara a demanda); aviso de privacidad (LFPDPPP) pendiente con el dueño del
  canal antes de la carga histórica masiva de la Fase 7.

- Fase 4 (Buscador y filtros): ver `docs/PHASE4_PLAN.md`. La pantalla **Buscar** encuentra invitados
  (o videos) por texto, talento, programa, contacto y fechas, entre los revisados, los sin revisar
  (propuestas de la IA) o ambos. Los contactos solo se indican, no se muestran. Los selectores de
  invitado y video tienen búsqueda por texto. Completada el 2026-10-16 (migraciones 0011 a 0013);
  quedan opcionales la ventana de detalle y los comentarios del Ing. al demo.
- Fase 5 (Exportación): completada el 2026-10-16, ver `docs/PHASE5_PLAN.md`. El botón **Exportar** de Buscar
  baja los resultados en **CSV o PDF** (tablas), a elección del administrador, y pide su contraseña en cada
  exportación. El archivo incluye los datos de contacto. Requiere `reportlab` (`pip install -r requirements.txt`).

## Estructura
```
backend/    FastAPI + SQLAlchemy + Alembic (ver docs/ARCHITECTURE.md)
frontend/   React (Vite) + Vitest
docs/       ARCHITECTURE.md, DATA_MODEL.md, PHASE2_PLAN.md, PHASE3_PLAN.md, PHASE4_PLAN.md, PHASE5_PLAN.md
docker-compose.yml   PostgreSQL + pgAdmin
```

## Configuración
1. Copiar `.env.example` a `.env` y completar los valores. Nunca subir `.env` a Git.
   Para la app: `JWT_SECRET` (cadena aleatoria de al menos 32 caracteres; se genera con
   `python -c "import secrets; print(secrets.token_urlsafe(48))"`), `ADMIN_USERNAME` y
   `ADMIN_PASSWORD`. El backend lee el `.env` de la raíz automáticamente.
   Para correr la ingesta de la Fase 3 (opcional; el resto de la app funciona sin esto):
   `YOUTUBE_API_KEY` y Ollama corriendo en local con el modelo de `OLLAMA_MODEL`
   (`qwen2.5:3b` por defecto) ya descargado (`ollama pull qwen2.5:3b`).
2. Base de datos (raíz del proyecto): `docker compose --env-file .env up -d`
3. Backend (desde `backend/`):
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   python -m alembic upgrade head
   python -m scripts.create_admin      # crea el administrador con ADMIN_USERNAME / ADMIN_PASSWORD
   python -m uvicorn app.main:app --reload --port 8010
   ```
   La documentación interactiva de la API queda en `http://localhost:8010/docs`. Se usa el 8010 para no chocar con otros proyectos que ocupan el 8000.
4. Frontend (desde `frontend/`):
   ```powershell
   npm install
   npm run dev                         # http://localhost:5180 (el proxy /api apunta al backend)
   ```

## Pruebas
- Backend (`backend/`): `python -m pytest` (usa SQLite en memoria; no necesita Docker).
- Frontend (`frontend/`): `npm test` (Vitest + Testing Library; simula la API, no necesita el backend).

## Uso rápido de la app
1. Iniciar sesión con el usuario de `ADMIN_USERNAME`.
2. **Catálogos**: crear al menos los tipos de contacto (celular, correo, Instagram, patrocinador…),
   y los tipos de video, programas y categorías que se necesiten. Las alcaldías de la CDMX ya vienen cargadas.
3. **Invitados**: alta con solo el nombre; el resto se completa después. Las categorías nuevas se pueden
   crear al vuelo. Los contactos y las participaciones se agregan desde el detalle del invitado.
4. **Videos**: se cargan a mano (quedan con origen «Manual») o los trae la ingesta de la Fase 3
   (origen «YouTube»). Los videos de prueba manuales se localizan con el filtro «Origen → Manuales»
   y se borran desde su detalle.
5. **Staging Review** (Fase 3): arriba hay un botón "Correr ingesta ahora (5 videos)" — trae videos
   nuevos del canal y los analiza con reglas + IA; el lote está fijo en 5 a propósito
   (demostración rápida) y la corrida tarda varios minutos porque el LLM corre en CPU local, sin
   GPU. Requiere `YOUTUBE_API_KEY` y Ollama corriendo con el modelo de `OLLAMA_MODEL` ya
   descargado. La pestaña **Revisión por video** muestra una tarjeta por video (texto original a
   la izquierda; programa, conductores e invitados editables a la derecha): "Correcto" acepta todo
   de una vez, y se puede corregir un nombre, quitar un candidato, agregar un invitado, marcar
   "Sin invitados" o descartar. La barra de filtros tiene contadores (Pendientes, Con contactos,
   Sin candidatos, Sin invitados, Posibles duplicados) y búsqueda por título. El programa solo se
   sugiere si existe en Catálogos, y los conductores son del programa (sin programa no se
   guardan). Los nombres que la ingesta no pudo clasificar salen en **Dudosos** con "→ invitado" /
   "→ conductor", y los conductores habituales del programa se ofrecen con un clic. Para videos ya
   ingeridos antes de tener sugerencias: `python -m scripts.backfill_suggestions` (solo reglas) o
   `python -m scripts.reprocess_videos --yes` (los vuelve a analizar con el LLM; solo los que nadie ha
   revisado; sin `--yes` solo simula) (desde `backend/`). La pestaña **Contactos
   candidatos** se conserva. Sigue sin existir una ingesta programada; el botón es manual, a propósito.

Reglas de la API que la interfaz respeta: los borrados exigen `?confirm=true` (la app pide confirmación
antes), los listados grandes se paginan (50 por defecto, máximo 200) y los catálogos se desactivan en
lugar de borrarse.

## Limitaciones conocidas (se resuelven en fases posteriores)
- El buscador no filtra por edad, alcaldía ni tipo de video (sin datos todavía; se agregan cuando la
  carga masiva los llene). El título del video se busca con acentos.
- Fusionar categorías (FR-004) quedó sin hacer.
- Sin exportación (Fase 5) ni seguimiento de re-contacto (Fase 6).
- Ingesta sin disparador automático/periódico (FR-011): solo el botón manual de Staging Review,
  con lote fijo en 5. Construir la programada (y hacer el lote configurable) se deja para una
  fase final.
- Aviso de privacidad (LFPDPPP) pendiente con el dueño del canal antes de la carga histórica masiva
  (Fase 7).

## Documentación
- `docs/ARCHITECTURE.md`: arquitectura y decisiones.
- `docs/DATA_MODEL.md`: modelo de datos y diagrama ER.
- `docs/PHASE2_PLAN.md`: plan y decisiones de la Fase 2.
- `docs/PHASE3_PLAN.md`: plan propuesto de la Fase 3.
