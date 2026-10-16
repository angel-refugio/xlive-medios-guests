# Plan — Fase 4: Buscador y filtros

**Estado: completada el 2026-10-16.** Migraciones 0011 a 0013 aplicadas a PostgreSQL y verificadas con los datos reales (180 videos, 40 invitados, 138 candidatos pendientes): `normalized_name` correcto en todos los registros, los conteos de la búsqueda coinciden con la BD (40 invitados; 9 con contactos) y las búsquedas tardan menos de 0.3 s. Pruebas: backend 800, frontend 188. Quedan fuera de la fase, y se anotan para después: ver la pantalla en un navegador real (filtros fijos y panel de celular; las pruebas no aplican CSS), los comentarios del Ing. Israel al demo, y la ventana de detalle de invitado y video (opcional). La fase 3 quedó completada con la nota de la v6 pendiente (ver `docs/PHASE3_PLAN.md`). Este plan sale de `PROJECT_BRIEF.md` (Fase 4, FR-010), de lo hablado el 2026-10-12 y 2026-10-16 y de lo que ya existe en el código. Las decisiones están en "Decisiones tomadas".

### Avance
1. Búsqueda de invitados revisados (`app/services/search.py`, migración 0011) — hecho.
2. Alcance no revisados / ambos (migración 0012) — hecho.
3. `GET /search/guests` — hecho.
4. Pantalla "Buscar" (filtros fijos, panel en celular, vistas "Por invitado" y "Por video") — hecho. Para la vista por video se agregó `GET /search/videos` (no estaba en el plan). La ventana de detalle quedó fuera: la tarjeta enlaza a la ficha del invitado y al detalle del video que ya existen.
5. Búsqueda por texto en los selectores de 200 — hecho como parámetro `q` de `GET /guests` y `GET /videos` (en lugar de un endpoint aparte); se aplicó en participaciones, cola de contactos y "Parte de otro video".
6. Cierre — docs, índices de rendimiento (migración 0013) y verificación con la BD real — hecho. Con datos sintéticos de 3,500 videos las búsquedas pasaron de 3–11 s a menos de 0.1 s (SQLite); con los datos reales en PostgreSQL tardan menos de 0.3 s.

## Objetivo

Que el administrador encuentre rápido a los invitados y sus apariciones sin buscar uno por uno:
por ejemplo "cantantes de cierta edad de cierta alcaldía" o "quiénes son actores". Cada resultado
muestra al invitado, sus participaciones (video, programa, tipo de video, fecha) y un indicador de
si tiene contactos.

Además, poder ver un resultado **sin haber revisado los ~3,500 videos**: la búsqueda puede
limitarse a lo revisado, a lo no revisado (candidatos de la IA) o a ambos.

## Alcance

**Dentro**
- Pantalla "Buscar" con filtros combinados y búsqueda libre (FR-010).
- Selector de alcance: **revisados** (valor por defecto) / **no revisados** / **ambos**.
- Endpoint de búsqueda de solo lectura, pensado para que la Fase 5 lo reutilice para exportar.
- Búsqueda por texto en los selectores de invitado y video que hoy cargan solo los primeros 200
  (cola de contactos de Staging Review y participaciones; ver `docs/PHASE2_PLAN.md`).

**Fuera (no se hace aquí)**
- Exportar a Excel/CSV (Fase 5). El resultado ya lleva la columna de estado para que exista.
- Mostrar los valores de los contactos: solo un indicador (ver "Contactos protegidos").
- Seguimiento de re-contacto (Fase 6), carga histórica masiva (Fase 7).
- Fusionar categorías (FR-004): sigue sin decidir.

## Qué hay hoy (punto de partida)

- `GET /guests` y `GET /videos` solo paginan; no filtran por texto, edad, alcaldía ni categoría
  (`videos` filtra por `source` y `guest_status`).
- `Guest` guarda `approx_age`, `borough_id` y categorías N↔N. El video guarda `video_type_id`,
  `program_id` y `event_borough_id`. `Participation` une invitado y video.
- Los invitados **no revisados** no están en `guests`: son filas de `staging_guest_candidates`
  (estado `pending`) con nombre, confianza, `category_match` (texto sugerido) y su video. No tienen
  edad ni alcaldía; esos datos se llenan al revisar.
- Los videos que son copia de un duplicado (📱) se ocultan con `_duplicate_copy_clause`
  (`app/services/staging_review.py`); la búsqueda debe respetar esa regla.
- Las pruebas del backend corren en SQLite; la app real, en PostgreSQL. La búsqueda no puede
  depender de funciones exclusivas de PostgreSQL.

## Diseño

### Qué devuelve la búsqueda
Un resultado por **invitado** (nombre normalizado), con:
`id` (null si no está revisado), nombre, `status` (`reviewed` / `unreviewed`), categorías,
edad aproximada, alcaldía, cantidad de contactos (solo el número) y la lista de participaciones
(video, programa, tipo, alcaldía del evento, fecha).

### Filtros (FR-010)
| Filtro | Se aplica a | Nota |
|---|---|---|
| Texto libre `q` | nombre del invitado, título del video | sin importar mayúsculas ni acentos |
| Tipo de talento (categorías) | solo revisados | varias a la vez = cualquiera. Medido el 2026-10-12: ningún candidato sin revisar trae `category_match` (0 de 138), así que en no revisados este filtro no encuentra nada hasta decidir la pregunta abierta de la v6 (ver `docs/PHASE3_PLAN.md`) |
| Programa | video | el campo más lleno hoy (43 de 180 videos) |
| Tiene contacto (sí / no) y tipo de contacto | invitado | solo cuenta y tipos; nunca valores |
| Fecha de publicación (desde / hasta) | video | siempre existe (viene de YouTube) |
| Alcance | revisados / no revisados / ambos | por defecto, revisados |

**Filtros ocultos en la primera versión** (decidido 2026-10-16: con los datos actuales no aportan y
solo ocupan espacio). Se vuelven a mostrar cuando la carga masiva (Fase 7) los llene:
- Rango de edad (`age_min`, `age_max`) del invitado: 1 de 40 invitados tiene edad.
- Alcaldía del invitado: 0 datos.
- Alcaldía del evento: 0 datos.
- Tipo de video: 0 datos.

Los campos siguen en el modelo y en la captura manual; solo se oculta el filtro en el buscador.
El filtro "Video" (por id) se queda como parte de la búsqueda de texto y de la vista "Por video".

### Búsqueda sin acentos, portable
Se agrega una columna con el nombre normalizado (`normalize_name`, la misma función que usan los
catálogos) en `guests` y en `staging_guest_candidates`, llenada por el servicio y rellenada por
la migración. Así "Lopez" encuentra "López" en SQLite y en PostgreSQL, sin la extensión `unaccent`.
Para los títulos de video se hace lo mismo (columna normalizada) solo si la prueba con datos reales
lo pide.

### Contactos protegidos
Los contactos están ocultos por defecto: verlos, buscarlos o exportarlos pide la contraseña del
admin (`CLAUDE.md`). Esa protección aún no existe y su diseño es pregunta abierta. En esta fase la
búsqueda **no** muestra ni busca valores de contactos: solo "tiene N contactos".

### Pantalla (demo del 2026-10-12)

Hay un demo navegable con los videos reales (copia fija, solo lectura; contactos sin valores) que se
comparte con el Ing. Israel para que proponga qué agregar o quitar. La pantalla real adapta ese diseño; los
cambios que pida el Ing. se anotan aquí antes de codificar.

- **Aviso inicial** para quien revisa: casi no hay contactos, los "sin revisar" son propuestas de la
  IA, edad y alcaldía están casi vacías. En la app real queda como aviso breve, no como bloque fijo.
- **Disposición y responsive** (decidido 2026-10-16: la app debe funcionar en cualquier dispositivo y
  tamaño de pantalla). En escritorio y tablet, filtros a la izquierda y resultados a la derecha; la
  columna de filtros queda **fija en pantalla** (`position: sticky`, altura de la ventana, con scroll
  interno si no cabe) y solo los resultados hacen scroll, aunque haya muchos videos. En celular los
  filtros no se apilan arriba: un botón "Filtros" abre un panel y los resultados ocupan todo el ancho.
  Tema oscuro, mismos colores de la app.
- **Alcance** como selector de tres botones (Revisados / Sin revisar / Ambos), arriba de los filtros.
- **Dos vistas:** "Por invitado" y "Por video" (cierra la pregunta 4 como propuesta: se incluyen las dos).
- **Tarjeta de invitado:** nombre, etiqueta Revisado / Sin revisar, talento, edad, alcaldía, línea de
  contactos y sus participaciones (con enlace "Ver en YouTube"). Las apariciones sin revisar de un
  invitado revisado se marcan una por una. Borde punteado en los sin revisar.
- **Tarjeta de video:** título, fecha, tipo, programa, alcaldía del evento, enlace a YouTube e
  invitados (con la misma etiqueta de estado).
- **Detalle al hacer clic** (ventana encima de la lista, se cierra con Esc): del invitado, con
  contactos y todas sus participaciones; del video, con duración, descripción e invitados. Se navega
  de uno a otro.
- **Contactos (protegidos):** con contactos, la tarjeta dice "Contactos: Instagram, Facebook (ocultos
  por seguridad)"; en el detalle, solo los tipos y la nota de seguridad. El demo mostraba además un
  valor tapado (`55********`) solo para ilustrar; **la app real no devuelve los valores**: solo los
  tipos. Sin contactos: "El invitado no tiene contacto".
- Valores vacíos se muestran como "sin dato" / "sin asignar"; los filtros que no aplican a sin revisar
  (tipo de talento) avisan en pantalla.

### Ordenamiento y paginación
Orden alfabético por nombre; páginas de 20 (máximo 100), igual que el resto de la API.

## Pasos

Cada paso es entregable por separado, con pruebas y sin cambiar el modelo salvo donde se indica.

1. **Búsqueda de invitados revisados (backend).** Migración con `normalized_name` en `guests`
   (con relleno) y servicio `app/services/search.py` con todos los filtros. Pruebas: cada filtro
   solo y combinados, acentos, varias categorías, tiene contacto y tipo, rango de fechas,
   invitado sin participaciones, copias ocultas. Los filtros ocultos (edad, alcaldías, tipo de
   video) pueden quedar soportados en el servicio sin mostrarse en la pantalla.
2. **Alcance "no revisados" y "ambos" (backend).** `normalized_name` en
   `staging_guest_candidates`; los candidatos pendientes se agrupan por nombre y se excluyen los de
   videos que son copia. Pruebas: candidatos rechazados o aceptados no aparecen, filtros que no
   aplican, mezcla en "ambos" sin repetir al mismo invitado.
3. **Endpoint `GET /search/guests`** (autenticado) con el contrato de arriba y manejo de errores
   con módulo y función en el mensaje. Pruebas de API: autenticación, validación de parámetros
   (rango de fechas al revés, alcance inválido), paginación.
4. **Pantalla "Buscar" (React).** Sigue el diseño del demo (sección "Pantalla"): filtros con los
   catálogos existentes, selector de alcance, vistas por invitado y por video, etiqueta "sin
   revisar", enlace a YouTube y ventana de detalle de invitado y de video. Responsive: filtros
   fijos en escritorio y panel "Filtros" en celular. Pruebas con el `fakeBackend`.
5. **Búsqueda por texto en los selectores de 200.** Endpoint ligero de autocompletado para
   invitados y videos, usado en la cola de contactos y en participaciones. Pruebas de backend y
   frontend.
6. **Cierre.** Verificación con los datos reales de la BD (consulta solo de lectura), docs
   (`ARCHITECTURE.md`, `README.md`, este plan en "completada") y revisión de rendimiento con
   ~3,500 videos.

Reglas de trabajo de siempre: sin tocar la fase 5, pruebas con cada código nuevo (las ejecuta el
usuario), commits locales y nunca `git push`.

## Decisiones tomadas (2026-10-16)

1. **Contactos:** basta el login de administrador de la app para esta fase. El buscador muestra solo
   el indicador y los tipos ("ocultos por seguridad"), nunca valores. La contraseña por contacto
   (reautenticación del brief) sigue siendo pregunta abierta, pero ya no bloquea esta fase.
2. **Candidato que coincide con un invitado registrado** (mismo nombre exacto): se muestra dentro de
   ese invitado como "participación sin revisar".
3. **Alcance por defecto:** solo revisados; Sin revisar y Ambos quedan como opciones.
4. **Vistas:** "Por invitado" y "Por video".
5. **Edad y alcaldía del invitado:** se quitan los filtros (y los de alcaldía del evento y tipo de
   video) hasta que la carga masiva los llene. Ver "Filtros ocultos".

## Preguntas abiertas

- Comentarios del Ing. Israel al demo y si tiene una lista o agenda de contactos.
- Si el extractor sugiere el talento (pregunta de la v6, `docs/PHASE3_PLAN.md`): de eso depende que
  el filtro de talento sirva en "sin revisar".

## Dependencias y riesgos

- La utilidad real depende de cuántos videos estén revisados; con ~24 revisados, los filtros de
  edad, alcaldía y talento devuelven pocos resultados. Por eso existe el alcance "no revisados".
- Mostrar datos de la IA sin confirmar exige que **siempre** estén marcados como "sin revisar", en
  pantalla y, en la Fase 5, en el archivo exportado.
- El aviso de privacidad (LFPDPPP) sigue pendiente con el Ing. Israel y bloquea la carga masiva,
  no esta fase.
