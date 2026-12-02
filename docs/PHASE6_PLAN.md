# Plan — Fase 6: Seguimiento de re-contacto

**Estado: opción A completada el 2026-10-30. La opción B (registro de contactos del equipo) fue DESCARTADA por el usuario el 2026-12-02: no se implementa.** La fase 6 queda cerrada con la opción A. Pruebas al cerrar la opción A: backend 854, frontend 213.

## Objetivo

Saber cuánto tiempo lleva sin salir cada invitado, para decidir a quién conviene volver a invitar o contactar. Hoy el sistema dice quién es el invitado y en qué videos salió, pero no hace cuánto fue la última vez.

## Alcance de la opción A (hecha)

Todo se calcula con datos que ya existen; no hay tablas ni migraciones nuevas.

- **Última participación** = fecha del video más reciente en el que el invitado tiene una participación **revisada**. No cuentan las copias de videos duplicados (📱) ni las propuestas sin revisar. Un invitado sin participaciones revisadas con fecha no tiene última participación y no lleva indicador.
- **Insignia** en la tarjeta del invitado (Buscar, vista por invitado). El texto de la insignia dice el nivel, no solo el color:
  - `recent` — menos de 6 meses: «Reciente».
  - `amber` — de 6 a 11 meses: «6 meses o más sin salir».
  - `red` — 12 meses o más: «12 meses o más sin salir».
  Los umbrales (6 y 12) son propuesta del proyecto y se cambian en un solo lugar: `app/services/recontact.py` (`AMBER_MONTHS`, `RED_MONTHS`).
- **Filtro «Sin salir hace»** (6, 12 o 24 meses o más) en Buscar; la API acepta cualquier número de 1 a 600 (`not_seen_months`). Solo existe en la vista por invitado; la búsqueda de videos lo ignora. Deja fuera a quien no tiene fecha de última participación y a los invitados sin registrar (las propuestas de la IA).
- **Exportación** (CSV y PDF, vista por invitado): dos columnas nuevas, «Última participación» (con la antigüedad) y «Seguimiento» (el texto de la insignia), el filtro `not_seen_months` y una línea en el resumen del PDF. Lo sin revisar queda en blanco.

## Decisiones

- La última participación es un dato del invitado: no cambia si en la búsqueda se filtra por fechas o por programa (la lista de participaciones sí se filtra).
- Los meses son completos (de 30 de octubre a 29 de noviembre son 0 meses). El filtro y la insignia usan la misma regla.
- Sin indicador en lo sin revisar (decisión del usuario): una propuesta de la IA no es un dato confirmado.

## Opción B (descartada el 2026-12-02, no se implementa)

Registrar los contactos reales que hace el equipo: cuándo se contactó a un invitado, quién, por qué medio y qué respondió. Requiere tabla nueva, pantalla y pruebas. Antes hay que confirmar con el Ing. si el equipo lo usaría; el 2026-10-30 el usuario informó que no existe ninguna lista de contactos, ni física ni digital, y que las descripciones de YouTube no traen redes ni contactos (la plantilla no se ha usado).

## Fuera de esta fase

La lista «fichas por completar» (invitados sin categoría, edad, alcaldía o contacto) y la categoría propuesta por la IA se propusieron pero no se pidieron: no se hacen sin acuerdo.
