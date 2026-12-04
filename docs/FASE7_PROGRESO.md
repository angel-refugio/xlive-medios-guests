# Fase 7 — Carga histórica masiva: progreso

**Estado al 2026-12-04:** en curso; 2026 cargado hasta noviembre. Se decidió cargar **desde 2022 en adelante**, por semestres, del más reciente al más viejo. Lo de **2023 y anteriores queda pendiente** (se retoma en otra sesión). Los videos de 2020–2021 se dejaron fuera a propósito y se pueden agregar después con `--until 2022-01-01`.

## Cómo se carga una tanda

Una tanda = un semestre. Cada una lleva respaldo antes y se puede deshacer con `rollback_lote`. Se corre desde `backend/` con el entorno activo y Docker arriba:

```
python -m scripts.sync_videos --name 2024_1 --mode all --since 2024-01-01 --until 2024-07-01 --dry-run   # solo cuenta
python -m scripts.carga --name 2024_1 --mode all --since 2024-01-01 --until 2024-07-01 --only backup
python -m scripts.carga --name 2024_1 --mode all --since 2024-01-01 --until 2024-07-01 --only sync
python -m scripts.carga --name 2024_1 --mode all --since 2024-01-01 --until 2024-07-01 --only extract       # Claude Code, ~5-9 min
python -m scripts.carga ... --only import_dry     # simula; revisar
python -m scripts.carga ... --only import --yes
python -m scripts.carga ... --only duplicates
python -m scripts.carga ... --only report
```

`--until` no se incluye. Todo entra a Staging Review como **candidato pendiente**; nada pasa a las tablas finales sin revisión humana. La importación lee solo la cohorte del lote (`--cohort`), por eso tarda segundos.

## Tandas hechas

| Tanda | Videos | Extracción | Costo ref. (USD) | Notas |
|---|---|---|---|---|
| 2026-1 (ene–jun 2026) | 313 | 18 min (con 5 de prueba antes) | 1.83 | 2 contactos; 38 talentos propuestos |
| 2025-2 (jul–dic 2025) | 217 | 282 s | 2.66 | 0 contactos; 23 talentos |
| 2025-1 (ene–jun 2025) | 236 | 430 s | 3.76 | 25 contactos, 24 dudosos; 50 talentos (descripciones más ricas) |
| 2024-2 (jul–dic 2024) | 297 | 509 s | 4.98 | 0 contactos; 10 talentos |
| 2024-1 (ene–jun 2024) | 287 | 506 s | 6.17 | 1 contacto; 7 talentos |
| 2026-2 (jul–nov 2026) | 106 | 161 s | 6.66 | 130 candidatos de invitado; 0 contactos; 20 talentos; 64 videos en pares 📱 |

El costo de referencia es el acumulado que reporta la carpeta de resultados, no el de cada tanda (2026-2 sumó cerca de 0.49).

Más los 330 videos anteriores (ensayo de 150 y los 180 de antes). Total en la BD: **1,786 videos** de los 3,403 del canal.

## Lo que falta cargar (dentro del alcance)

| Año | En el canal | En la BD | Falta |
|---|---|---|---|
| 2022 | 395 | 35 | ~360 |
| 2023 | 522 | 54 | ~468 |
| 2024 | 635 | 635 | completo |
| 2025 | 492 | 492 | completo |
| 2026 | 494 | 492 | ~2 (desde diciembre de 2026) |

**Pendiente por orden:** 2023-2, 2023-1, 2022-2, 2022-1. Por indicación del usuario, **2023 y anteriores quedan para otra sesión**.

## Qué se halló

- **El cuello de botella es la revisión humana,** no la extracción: unos 1,600 videos siguen sin revisar (1,715 candidatos de invitado y 48 de contacto pendientes). Aún falta el cronómetro (`--review-minutes`) para medir el costo real.
- **Casi no hay contactos ni talento en los textos de YouTube.** Los comunicados de prensa (descripciones largas) son la excepción y funcionan muy bien. La plantilla que se le pidió al Ing. no se ha usado.
- **Los programas se escriben de varias formas** en los títulos. La importación junta las variantes de un programa nuevo bajo una sola ortografía. Crear el programa en Catálogos **no** actualiza las sugerencias pendientes que lo proponían como nuevo: hay que volver a importar esos videos (`import_claude_results` con una cohorte reducida, primero `--dry-run` y con respaldo; así se hizo el 2026-12-04 con «La hora Rasta» y «MERCA PURA»). Los videos analizados antes de crear un programa pueden quedar con otro programa sugerido y hay que corregirlos (se hizo con «Entre las Estrellas», «Música Expansiva» y «Rock and Rul»).
- **El 2022–2024 trae menos copias 📱** que 2025–2026.

## Catálogos al 2026-12-04

39 programas, 25 talentos, 11 conductores. No se crearon a propósito: «Estrellas» (19 videos de 2024-1, a decidir si es «Con Las Estrellas», «Entre las Estrellas» o aparte), el talento genérico «Artista» y los talentos profesionales (Abogado, Médico, Coach, CEO…).

## Seguridad pendiente antes de abrir el túnel a otras personas

- Regenerar la clave de YouTube (se imprimió en la salida de una sesión antes de silenciar el log de `httpx`; ya está corregido).
- Límite de intentos de contraseña y clave JWT más larga (la del `.env` tiene 20 bytes).
- Respaldar `backend/data/backups` a otro lugar (la BD vive en un volumen de Docker).
- Aviso de privacidad (LFPDPPP): el usuario decidió dejarlo fuera del desarrollo; el sistema se usa de forma local en la oficina.
