# Plan — Lote de prueba de 30 videos (antes de la carga histórica, Fase 7)

**Estado: ensayo ejecutado el 2026-10-30 con 5 lotes de 30 (150 videos nuevos), sin revisar.** El usuario autorizó a Claude a ejecutarlo esa vez y a decidir, con su criterio, si seguía después del primer lote. Ver «Resultados del ensayo» al final. Las piezas de código del plan (sync, cohortes, reporte, deshacer y orden única) están hechas y probadas.

## Objetivo

Probar de punta a punta, con videos que el sistema no ha visto, el camino que usará la Fase 7: **YouTube → BD → extracción con Claude Code (instrucciones v6 en borrador, con los catálogos reales) → Staging Review → datos validados**. Y medir cuatro cosas para decidir si se puede subir a los ~3,500:

1. **Calidad** de lo que propone la IA (invitados, programa, conductores, contactos, talento).
2. **Costo y tiempo de la extracción** (tokens, llamadas, minutos).
3. **Esfuerzo humano de revisión** (minutos por video): es lo que más pesa en la Fase 7.
4. **Si la v6 sirve** (el talento propuesto con evidencia) o hay que ajustarla.

## Lo que ya está listo

- BD en la migración 0014; respaldo `pre_0014` en `backend/data/backups/`.
- Instrucciones v6 (borrador) y `--from-db --with-catalog` (manda a Claude los programas, conductores y talentos reales de la app). Pruebas: backend 942, frontend 250.
- `YOUTUBE_API_KEY` configurada; Claude Code instalado (2.1.314). No hace falta `ANTHROPIC_API_KEY` (la extracción por API se hace al final del proyecto).
- Staging Review ya muestra y asigna el talento propuesto; Buscar permite asignar categorías en lote.

## Lo que falta (código pequeño, con pruebas mías; necesita tu visto bueno)

Hoy no hay un camino directo para que los 30 videos nuevos lleguen a la BD sin analizarse y se elijan solos. Son tres piezas chicas:

- **A. Crear en la BD los videos de una muestra, sin analizarlos** (`scripts/sample_videos` solo guarda un JSON; `import_claude_results --create-missing` crea los videos *después* de extraer, pero la extracción `--from-db` los necesita *antes*). Esta pieza es también el arranque de la Fase 7.
- **B. Filtro `--only-new` en `run_claude_pilot`.** Sin él, `--from-db --limit 30` toma los 30 videos de menor id de la BD (los más antiguos, varios ya revisados) y no los nuevos.
- **C. Reporte de solo lectura del lote** (`scripts/lote_report.py`): calcula las métricas de calidad de abajo a partir de la BD, para no contarlas a mano.

## Pasos (los comandos, desde `backend/` con el entorno virtual activo)

0. **Respaldo** de la BD antes de importar (`pre_lote30`): lo hago yo con `pg_dump`, o con el comando que ya usamos para `pre_0014`. Es lo que permite deshacer el lote.
1. **Muestra**: `python -m scripts.sample_videos --count 30` → `data/samples/sample_<fecha>.json`. Excluye los 150 videos de muestras anteriores, así que son videos distintos.
2. **Crear en la BD** los 30 videos (pieza A). Quedan sin analizar (`last_ingested_at` vacío).
3. **Prueba corta**: `python -m scripts.run_claude_pilot --from-db --with-catalog --instructions v6 --only-new --limit 5` (pieza B). Un solo lote de 5 videos para confirmar que Claude devuelve el JSON de la v6, que el importador lo entiende y que el talento llega con evidencia. Si falla, se corrige antes de gastar los 30.
4. **Lote completo**: el mismo comando con `--limit 30` (2 llamadas de hasta 15 videos; los ya procesados se saltan). Opcional: `--price-in` y `--price-out` con los precios vigentes (de la página de Anthropic) para estimar el costo equivalente. Guarda en `data/pilot_v6_db/`.
5. **Importar a Staging Review**: primero `python -m scripts.import_claude_results data/pilot_v6_db --dry-run` y, si todo cuadra, sin `--dry-run`. Todo entra como candidato `pendiente`; nada pasa a las tablas finales sin revisión.
6. **Revisar los 30 en Staging Review** con cronómetro (minutos totales y por video). Asignar el talento cuando la evidencia lo sustente; no corregir "en silencio": lo que se corrige es justo lo que mide el reporte.
7. **Reporte** (pieza C) y **decisión** (abajo).

## Qué se mide

| Qué | Cómo |
|---|---|
| Invitados: precisión | aceptados / (aceptados + rechazados) de los candidatos |
| Invitados: faltantes | invitados que quien revisa agregó a mano (participaciones sin candidato aceptado) |
| Nombres corregidos | candidato aceptado cuyo invitado final tiene otro nombre |
| Programa y conductores | sugerencias aceptadas / rechazadas; programas nuevos propuestos |
| Contactos | candidatos aceptados, rechazados, dudosos y sin asignar; **ninguno inventado** (todos deben estar en el texto) |
| Talento | propuestas, evidencias descartadas por no estar en el texto, aceptadas tal cual, cambiadas, rechazadas |
| Tokens y costo | resumen de `run_claude_pilot` (entrada, salida, costo de referencia) |
| Tiempo de extracción | minutos de pared por lote |
| Tiempo de revisión | cronómetro del usuario: minutos por video |

## Criterios para decidir (propuestos; el usuario los fija)

- **Invitados**: precisión y cobertura de al menos 90 % (el piloto de 150 dio 93.5 %).
- **Contactos**: cero inventados; los dudosos bien marcados.
- **Talento**: si propone, que acierte (al menos 95 % de lo propuesto aceptado). Un solo caso con evidencia que no dice lo que afirma obliga a revisar las instrucciones.
- **Programa**: al menos 85 % asignado al correcto del catálogo.
- **Si pasa**: se congela la v6 y se pasa a planear la Fase 7. **Si no**: se ajustan las instrucciones y se repite con otros 30 (otra muestra).

## Lo que más importa: el esfuerzo de revisión

La extracción se puede automatizar; revisar no. Con el tiempo medido por video, la Fase 7 cuesta: **minutos por video × 3,500**. Por ejemplo, 1 minuto por video son unas 58 horas de revisión y 1.5 minutos son unas 88. Si el número sale alto, la decisión no es "subir o no subir" sino cómo reducir la revisión: aceptar en bloque lo de alta confianza, revisar primero los videos con contactos, o priorizar los invitados que más se usan.

## Riesgos y cómo se cubren

- **v6 sin evaluar**: es borrador; por eso la prueba de 5 videos antes de los 30 y los criterios de arriba. La v5 sigue siendo la versión por defecto.
- **Videos de 2020–2021**: la muestra es aleatoria y puede traer videos anteriores a 2022 (hay 38 en la BD). Se anotan; el usuario decide si cuentan.
- **Duplicados (📱)**: si la muestra trae un video y su copia, el importador los empareja y se revisa uno solo.
- **Cuota de Claude Code**: el lote usa la suscripción; 30 videos son poco, pero la prueba corta evita gastarla si algo falla.
- **Datos enviados**: se mandan títulos y descripciones públicos de YouTube (incluidos contactos que el canal publicó), igual que en el piloto de 150. El aviso de privacidad (LFPDPPP) sigue pendiente y bloquea la Fase 7, no esta prueba.
- **Deshacer**: restaurar `pre_lote30` (pierde lo hecho después de ese respaldo, así que no se revisa nada más entre el paso 0 y el 7 sin otro respaldo).

## Decisiones que necesita el usuario

1. ¿Se escriben las piezas A, B y C?
2. ¿La muestra es aleatoria nueva (recomendado) o prefieres los videos pendientes que ya están en la BD?
3. ¿Quién revisa los 30 y cuándo? (El cronómetro es parte de la medición.)
4. Tipos de video (entrevista, evento, podcast…): hoy 0 de 180 tienen tipo y el catálogo solo trae "Entrevista"; definirlos antes permite probar también su clasificación.

## Resultados del ensayo (2026-10-30)

**Qué se hizo.** Con `python -m scripts.carga` se corrió el lote 1 (prueba corta de 5 + 25) y, tras auditarlo, los lotes 2 a 5
(`--edge 3`): 150 videos nuevos y distintos, instrucciones v6 (borrador), catálogos reales de la app. Todo quedó como candidato
**pendiente**: se ve y se exporta en Buscar («Sin revisar» y «Ambos») y está en Staging Review. Respaldo previo de cada lote en
`backend/data/backups/pre_lote30_<n>_*.sql`; etiqueta de Git `estable-pre-lote30` para volver al código anterior.

**Criterio del lote 1 (fijado antes de mirar los resultados):** todos los videos con resultado y sin fallos de formato; ningún nombre ni
contacto inventado; el talento, solo con evidencia literal; los invitados plausibles en cerca del 90 %; los programas del catálogo bien asignados.
Se cumplió, así que se siguió con los otros cuatro lotes.

| Dato | Resultado |
|---|---|
| Videos con resultado | 150 de 150, sin lotes fallidos ni reintentos |
| Candidatos de invitado | 172 (todos pendientes); en el lote 1, 39 de los que unos 2 eran dudosos (≈ 95 % plausible) |
| Nombres propuestos sin rastro en el texto | 4 de 225, y los 4 son conductores del catálogo (inferidos por la serie), ninguno es invitado |
| Nombres que vienen de un hashtag (`#PACOHUERTA`) | 27 |
| Programa del catálogo asignado | 71 videos; 46 nombres de programa nuevos propuestos |
| Contactos candidatos | 18 (todos dudosos); ninguno inventado: salen de la regex sobre el texto |
| Talento propuesto | 2, ambos con evidencia literal (la v6 no inventa, pero casi no hay talento en el texto) |
| Pares de duplicados 📱 | 1 |
| Videos de 2020 y 2021 | 40 de 150 (27 %) |
| Extracción | 23 llamadas, 168,515 tokens de entrada (casi todo en caché) y 40,448 de salida; costo de referencia 0.70 USD; unos 259 s en total |

**Lo que dice sobre la carga masiva (~3,200 videos nuevos en el canal):**
- **Costo y tiempo de extracción: bajos.** 0.0047 USD y 1.7 s por video: unos 100 minutos y 16 USD de referencia para 3,500 (la suscripción no cobra por token, pero tiene cuota).
- **El cuello de botella es la revisión humana**, que en este ensayo NO se midió (falta el cronómetro de `--review-minutes`). Con 1 minuto por video son unas 58 h; con 1.5, unas 88 h.
- **Casi no hay contactos ni talento en el texto de YouTube** (18 contactos y 2 talentos en 150 videos): esos datos hay que capturarlos con el equipo, no extraerlos.

**Hallazgos a resolver antes de la Fase 7:**
1. **`import` reimporta toda la carpeta `pilot_v6_db` en cada tanda** (en el lote 5 reimportó los 150). Es seguro (respeta lo revisado) pero crece con la escala: conviene importar solo los lotes de la cohorte.
2. **Programas repetidos con variantes** entre los 46 nuevos: «Moto Alerta TV» y «Moto Alerfta TV», «Estrellas» frente a «Con Las Estrellas», «Musica Expansiva». Hay que crear en el catálogo los programas reales antes de la carga masiva, para que la v6 los asigne con el nombre exacto.
   **Resuelto en parte (2026-10-30):** `program_key` ahora trata «&», «and» y «y» como lo mismo y junta letras repetidas («Rull» = «Rul»), y el importador reutiliza la ortografía de un programa nuevo ya propuesto. En los datos: «Raíz y Cultura» pasó a «Raiz & Cultura» (de 12 a 20 videos), 3 propuestas más coincidieron con programas del catálogo y las 11 variantes de «Rock and Rul» quedaron con un solo nombre. Falta crear en el catálogo los programas reales que aún no existen (Música Expansiva, Rock and Rul, Metaverso Sónico, Noches de Sensualite, Rodando en el Rock…).
3. **Conductores del catálogo agregados por la serie** sin que el texto los nombre (4 casos, confianza 0.6 a 0.8). La v6 final debería exigir que el texto del video los mencione.
4. **El nombre de una serie tomado como invitado** («Rock And Rul») y un «XXX» de relleno: lo rechaza quien revisa, pero se puede afinar en las instrucciones.
5. **Alcance de fechas:** 27 % de los videos son de 2020 y 2021, anteriores al canal «desde 2022» del proyecto; el usuario decide si cuentan.
6. **Tipo de video** sigue sin definirse (el catálogo solo tiene «Entrevista»).

**Falta:** revisar estos videos en Staging Review con cronómetro, correr `python -m scripts.lote_report --name lote30_<n> --review-minutes <min>` por lote y fijar los criterios definitivos para subir a la carga masiva. Deshacer un lote sin revisar: `python -m scripts.rollback_lote --name lote30_<n> --apply`.
