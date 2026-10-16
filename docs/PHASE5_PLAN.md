# Plan — Fase 5: Exportación

**Estado: completada el 2026-10-16** (acordada por el usuario ese mismo día). Verificada con la BD real: contraseña incorrecta → 403, correcta → CSV y PDF con los mismos 9 invitados con contacto que muestra el buscador. Pruebas: backend 824, frontend 201. Pendiente de la revisión humana: abrir un PDF y un CSV reales en el equipo del usuario. Sale de `PROJECT_BRIEF.md`
(Fase 5, FR-017) y de lo pedido por el usuario: exportar a **CSV y PDF (tablas)**, pedir la **contraseña
del administrador al exportar** y mostrar las dos opciones para que el admin elija el formato.

## Objetivo

Que el administrador baje a un archivo lo que ve en **Buscar** (mismos filtros, mismo alcance y misma
vista), por ejemplo "cantantes de Coyoacán" para mandarlo a una alcaldía, un patrocinador o un evento.

## Decisiones (del usuario, 2026-10-16)

- **Formatos:** CSV y PDF con tablas. Sustituye al "Excel/CSV" del brief.
- **Elección en pantalla:** al pulsar **Exportar** se abre una ventana con las dos opciones (CSV / PDF) y
  el campo de contraseña. El admin elige el formato.
- **Contraseña en cada exportación:** se pide siempre, sin ventana de desbloqueo. La valida el backend
  contra el usuario con sesión iniciada; nunca se escribe en logs ni en la URL. Esto cierra la pregunta
  abierta del brief sobre la duración del desbloqueo para el caso de exportar.

## Decisiones tomadas por mí (a confirmar)

- **Los contactos van con sus valores** (tipo: valor) en el archivo, porque la contraseña ya se pidió; es
  la razón de ser de la protección. Es un solo cambio quitarlos si se prefiere exportar sin contactos.
  Los contactos rechazados no se exportan.
- **Se exporta todo el resultado filtrado**, no solo la página que se ve, con un tope de 5,000 filas
  (si hay más, el sistema pide acotar los filtros).
- **Una fila por invitado** (vista "Por invitado") o **por video** (vista "Por video"), como en pantalla.
- **Los datos sin revisar van marcados** ("Sin revisar" en la columna Estado, y una nota en el PDF): son
  propuestas de la IA, no datos confirmados.

## Columnas

**Por invitado:** Estado · Nombre · Talento · Edad · Alcaldía · Contactos · Participaciones.
- *Contactos:* `Instagram: @usuario; Celular: 55…`.
- *Participaciones:* una por video: `Título (fecha, programa) https://www.youtube.com/watch?v=…`; las que
  propone la IA llevan `[Sin revisar]`.

**Por video:** Título · Fecha · Duración · Programa · Tipo de video · Alcaldía del evento · Enlace ·
Invitados (los sin revisar con `(sin revisar)`).

## Diseño

- **Endpoint** `POST /export/search` (POST para que la contraseña viaje en el cuerpo, no en la URL).
  Cuerpo: `{view, format, password, filters}` con los mismos filtros de `/search/*`. Responde el archivo
  (`text/csv` o `application/pdf`) con `Content-Disposition: attachment`.
- **Errores:** contraseña incorrecta → **403** (no 401: el cliente cierra la sesión con un 401);
  más de 5,000 filas → 422 con el mensaje; formato o vista inválidos → 422.
- **Reutiliza** `search_guests` y `search_videos` (paginando por dentro); no duplica la lógica de filtros.
- **CSV:** UTF-8 con BOM (Excel abre bien los acentos), coma como separador, varias participaciones en
  una celda separadas por ` | `. Protección contra fórmulas: una celda que empieza con `= + - @` se
  antecede con `'`.
- **PDF:** hoja carta horizontal, tabla con encabezado repetido en cada página, título, fecha, resumen de
  filtros, total y nota de datos sin revisar. Usa `reportlab` (dependencia nueva en `requirements.txt`).
- **Registro (log):** quién exportó, formato, vista y cuántas filas; nunca la contraseña ni los valores
  de contactos.
- **Pantalla:** botón **Exportar** en Buscar → ventana con formato + contraseña → descarga. Errores en la
  misma ventana (contraseña incorrecta, demasiados resultados).

## Pasos

1. **Servicio de exportación (backend):** arma las tablas (invitados / videos) a partir de la búsqueda,
   con los valores de contactos, y las escribe en CSV y PDF. Pruebas.
2. **Endpoint `POST /export/search`** con la contraseña y los errores. Pruebas de API.
3. **Pantalla:** botón Exportar, ventana con las dos opciones y la contraseña, descarga del archivo.
   Pruebas.
4. **Cierre:** docs (`ARCHITECTURE.md`, `README.md`), verificación con la BD real y revisión de los
   archivos generados.

## Fuera de esta fase

- Excel (`.xlsx`): se sustituyó por CSV + PDF a petición del usuario.
- Ventana de desbloqueo de contactos en pantalla y verlos/editarlos con contraseña: sigue siendo la
  pregunta abierta del brief; aquí solo se aplica a exportar.
- Exportar desde otras pantallas (invitados, videos, Staging Review).

## Dependencias y riesgos

- **Datos personales fuera de la app:** el archivo con contactos ya no se puede esconder. El aviso de
  privacidad (LFPDPPP) sigue pendiente con el Ing. Israel y se vuelve más importante al exportar.
- **Intentos de contraseña:** hoy no hay límite de intentos fallidos al exportar (tampoco en el login);
  queda anotado para la Fase 8.
- **PDF y filas altas:** una fila no puede ser más alta que la página, así que el PDF recorta las listas largas a 8 elementos ("… y N más, completo en el CSV"); detectado con una prueba de 60 participaciones.
- **`reportlab`** debe instalarse en el entorno (`pip install -r requirements.txt`) antes de generar PDF.
