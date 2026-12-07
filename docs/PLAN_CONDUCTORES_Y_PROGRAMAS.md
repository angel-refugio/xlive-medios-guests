# Plan: búsqueda por conductor, unificación de nombres y programas

**Estado:** aprobado por el usuario el 2026-12-07; etapas 1 a 3 terminadas; la 4 espera la hoja del Ing.
Se hace dentro de la Fase 7 como cambio pedido en la revisión con el Ing.

## Qué se pidió

1. Una sección de búsqueda por conductor, con alcance revisados / no revisados / ambos. En no
   revisados, el conductor es propuesto y el video se marca como no revisado.
2. La lista de conductores sale de los videos ya revisados.
3. Unificar nombres: mayúsculas, espacios y variantes ("DJ Rayas" y "Rayas").
4. Detectar programas en videos que hoy no tienen uno, con la lista que dé el Ing.

## Hallazgos (consulta de solo lectura, 2026-12-07)

- No se guarda qué conductor aparece en cada video; solo los conductores de cada programa.
- "DJ Rayas" aparece escrito junto ("DjRayas") en 122 videos y separado en 52 (sumando por forma).
  La búsqueda ignora mayúsculas pero no espacios.
- Unos 210 videos no tienen un programa del catálogo (118 proponen uno nuevo, 92 ninguno).
- El catálogo tiene "Masculinamente" y "Masculina-mente".

## Nombres de conductores

| Oficial | Incluye | Estado |
|---|---|---|
| DJ Rayas | Rayas | confirmado |
| Lesly Zombie | Lesli Zombie | confirmado |
| Ivan Rayo | Rayo | confirmado |
| Mr Kala Crime | Kala Mr Crime, MC Kala Mr Crime, MC KALA, KALA MC | provisional |
| Sergio Soto | Sergio Soto "El Mexicano" | provisional |
| Shock | Shocker | provisional |
| DJ Coscu | COSCU | provisional |

Sin unir hasta confirmar: "Mauricio Rayas", "Rul / Rull / Raul Rul" y "Kala Crime House".
Las diferencias de mayúsculas, acentos, espacios y puntos se unen solas al comparar.
Toda unión es reversible: las propuestas originales no se reescriben.

## Etapas

Cada etapa se entrega con sus pruebas y se puede usar por separado.

### 1. Guardar el conductor por video (primero: evita perder datos al revisar)
- Migración (con respaldo antes): tabla `video_hosts` (video, conductor, nombre como venía).
- Staging Review guarda los conductores en el video y en el programa.
- La edición del video permite corregirlos; la unión de duplicados 📱 los hereda.
- Script para rellenar los videos ya revisados, primero en simulación. Los conductores agregados a
  mano antes de este cambio pueden faltar y se agregan desde la edición.

### 2. Unificar nombres
- Clave de comparación sin mayúsculas, acentos, espacios ni signos.
- Tabla `host_aliases`; en Catálogos → Conductores, agregar o quitar otros nombres y "Unir con…".
- La importación y Staging Review reconocen los alias y proponen el nombre oficial.
- La caja de texto libre encuentra "DjRayas" al buscar "dj rayas", y los alias como palabra completa.

### 3. Vista "Por conductor" en Buscar
- Lista de conductores de videos revisados; alcance revisados (por defecto), no revisados, ambos.
- Filtro de fechas (el de programa se quitó el 2026-12-07 a petición del usuario). Resultados con título, fecha, programa e invitados. Exportación a CSV y PDF con la
  contraseña del admin (agregada el 2026-12-07).
- Etiqueta "Video no revisado · conductor propuesto". Las copias 📱 no aparecen.
- Revisado = una persona guardó el conductor en el video. No revisado = propuesta pendiente de la
  ingesta (los nombres "dudosos" no cuentan).

### 4. Programas (depende de la respuesta del Ing.)
- Cargar al catálogo los programas confirmados y unir las variantes.
- Script que compara nombres y siglas con título y descripción de los videos pendientes sin
  programa, sin IA. Primero en simulación; con respaldo; solo cambia propuestas, no datos revisados.
- Corregir el duplicado "Masculinamente" / "Masculina-mente".

## Pendiente del Ing.

Llenar `backend/data/review/programas_conductores_2026-12-07.xlsx` (fuera de Git). Las etapas 1 a 3
no dependen de esto.

## Fuera de este plan

Despliegue en el dominio del Ing. y pendientes de seguridad (ver `FASE7_PROGRESO.md`).
