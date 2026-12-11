# Diario del equipo --- EGC 2026/2027

**Asignatura:** Evolución y Gestión de la Configuración (EGC)  
**Curso académico:** 2026/2027  
**Tutor asignado:** Jesús Moreno

> NOTA: Tener en cuenta que las enmiendas que se vayan realizando a lo largo de la vida del proyecto aplican SIN RETROACTIVIDAD, de modo que el proceder que haya sido anterior a una enmienda no se considera incorrecto. Cada enmienda cita la parte que deja de ser válida y desarrolla la nueva forma de proceder. Por tanto, el equipo debe estar atento a las enmiendas y aplicarlas a partir de su fecha de publicación.


# Actas de reuniones

El equipo se reúne los lunes a las 12:30 en el aula. Son reuniones breves para revisar la evolución general del proyecto y, tras cada seguimiento con el tutor, los puntos de mejora. Durante la ejecución del proyecto se celebraron además dos reuniones de una hora para tratar aspectos concretos de la ejecución.

| Fecha | Horario y lugar | Tipo | Temas tratados |
| --- | --- | --- | --- |
| Lunes 09/11/2026 | 12:30, en el aula | Seguimiento | Revisión de los puntos que indicó el tutor en el seguimiento |
| Lunes 23/11/2026 | 12:30, en el aula | Periódica | Evolución general del proyecto y puntos de mejora tras el seguimiento |
| Lunes 30/11/2026 | 12:30, en el aula | Periódica | Evolución general del proyecto y puntos de mejora tras el seguimiento |
| Jueves 03/12/2026 | 17:00–18:00 | Ejecución | Discusión de elementos de la ejecución del proyecto |
| Jueves 10/12/2026 | 17:00–18:00 | Ejecución | Discusión de elementos de la ejecución del proyecto |


# Registro de decisiones importantes

El [informe de pruebas](Pruebas.md) recoge la cobertura por Work Item, el recuento para la evaluación y los comandos de ejecución.

## [19/11/2026]

### Despliegue continuo (CD) y protección de `main`

El equipo mantiene dos entornos desplegados en Render y utiliza Enzonic como servicio de base de datos.

- **Preproducción (PRE)**. Se despliega desde `trunk`. [Abrir preproducción](https://pre-classical-hub.onrender.com)
- **Producción (PROD)**. Se despliega desde `main`. [Abrir producción](https://prod-classical-hub.onrender.com)

El repositorio tiene un *ruleset* que reserva a @mouady la posibilidad de actualizar `main`.

La [guía de hooks, CI y CD](Flujo-CI-CD.md) recoge cómo activar las comprobaciones locales, consultar los informes de CI y verificar las condiciones de los workflows de publicación y despliegue.

La [guía de despliegue](Despliegue.md) recoge los pasos de arranque y verificación en Local, Docker, Vagrant y Render, así como la publicación de imágenes de una release.

### Enmiendas al acta fundacional

| Enmienda | Texto del acta | Acuerdo vigente |
| --- | --- | --- |
| **Integración continua (CI)** | **Texto sustituido** ([acta fundacional, apartado 5, p. 3](ACTA_EGC_definitiva.pdf#page=3))<br><br>«Configuraremos un flujo de integración continua (CI) que ejecute automáticamente las pruebas al abrir o actualizar una pull request hacia trunk o main. Solo podremos integrar los cambios en estas ramas si todas las pruebas se superan.» | El repositorio tiene un *ruleset* que exige superar tres comprobaciones de CI para integrar cambios en `trunk`. Las comprobaciones obligatorias son `Commits Syntax Checker`, `Pytest` y `Python Lint`. |
| **Formato de rama** | **Texto anterior** ([acta fundacional, apartado 5, p. 2](ACTA_EGC_definitiva.pdf#page=2))<br><br>«El trabajo se organizará mediante ramas de tarea, cada una asociada a un propósito concreto, como una funcionalidad, corrección, mejora de documentación o refactorización. Se evitarán las ramas personales: el nombre de cada rama deberá describir el cambio que contiene.» | La enmienda concreta el formato del nombre de las ramas de tarea.<br><br>Las ramas tienen el formato `tipo/nombre`, donde `tipo` es `feat`, `docs`, `style`, `refactor`, `test` o `fix`. El nombre debe ser descriptivo y en minúsculas, con palabras separadas por guiones. Un ejemplo es `feat/gestor-de-usuarios`. |
| **Flujo de trabajo en GitHub Projects** | **Texto sustituido** ([acta fundacional, apartado 4, p. 2](ACTA_EGC_definitiva.pdf#page=2))<br><br>«Vamos a tener 3 columnas en un Project (Todo, In Progress, In Review, Done). Cuando una issue pasa a In Review necesita ser revisada por un miembro del equipo antes de darla por cerrada. Cuando una issue in review no resulta aprobada se pasa esa issue de nuevo a in progress.» | El tablero del proyecto se organiza en cinco columnas.<br><br>1. **Backlog**. Aquí se añaden las tareas nuevas.<br>2. **In Progress**. Aquí se sitúan las tareas en curso y las que vuelven de revisión para incorporar correcciones.<br>3. **In Review**. La tarea queda pendiente de revisión. Quien la revisa deja un comentario en la issue con el resultado. Si la revisión es favorable, se añade la etiqueta `revisado`. Si requiere cambios, la issue vuelve a **In Progress**. Los autores de la issue son responsables de fusionar sus ramas aprobadas en `trunk` y mover la issue a **PRE (trunk)**.<br>4. **PRE (trunk)**. @mouady valida los cambios en preproducción. Si superan la validación, añade la etiqueta `READY FOR PRO`. Si encuentra algo que corregir, se abre una issue vinculada a la original para resolverlo, y la original permanece en **PRE (trunk)**.<br>5. **Done**. Cuando los cambios de la tarea se integran en `main`, la issue pasa a **Done** y se cierra. |
| **Uso de etiquetas** | **Texto sustituido** ([acta fundacional, apartado 4, p. 2](ACTA_EGC_definitiva.pdf#page=2))<br><br>«Vamos a evitar el uso de las etiquetas ya que en nuestra opinión dan una falsa sensación de seguridad y terminan perdiendo su sentido semántico.» | Las etiquetas complementan el estado del tablero y permiten identificar qué validaciones ha superado una tarea. `revisado` indica que la revisión fue favorable y `READY FOR PRO` indica que los cambios se validaron en preproducción y están listos para pasar a producción. El resultado de la revisión queda documentado en el comentario de la issue. `EPIC` hace referencia a una tarea que agrupa otras tareas relacionadas. |
| **Plantillas para issues de GitHub** | **Acuerdo que se amplía** ([acta fundacional, apartado 4, p. 2](ACTA_EGC_definitiva.pdf#page=2))<br><br>«Gestión de tareas e incidencias: GitHub Issues.» | El equipo adopta dos plantillas para que las tareas nuevas lleguen a **Backlog** con la información necesaria para planificar su resolución y revisarlas. La unica excepción son las issues marcadas como `EPIC`, que pueden ser más generales y no requieren criterios de aceptación verificables.<br><br>- [Tarea de desarrollo](../.github/ISSUE_TEMPLATE/desarrollo.md). Recoge la necesidad, el alcance y los criterios de aceptación verificables que servirán para revisar el cambio.<br>- [Incidencia o arreglo](../.github/ISSUE_TEMPLATE/incidencia.md). Recoge el entorno, los pasos de reproducción, el comportamiento observado y el esperado.<br><br>La distinción entre tareas de desarrollo e incidencias sigue el material docente y facilita la trazabilidad desde el informe hasta la validación. [Gestión de tareas e incidencias](https://egc.us.es/static/uploads/EGC_2026-27_T5_gestiondetareaseincidencias_light.pdf) · [Reto de gestión y depuración de una incidencia](https://egc.us.es/cursos/egc-20262027/documento/reto-de-gestion-y-depuracion-de-una-incidencia) |

## [22/11/2026]

### Tipo de dato del hub: partituras MusicXML

El equipo adapta uvlhub para que, además de modelos UVL, admita partituras de música clásica en formato MusicXML. Esta decisión concreta el tipo de dato que exige el WI-newdataset recogido en el [acta fundacional, apartado 2, p. 1](ACTA_EGC_definitiva.pdf#page=1).

- **Formato aceptado**. Ficheros `.musicxml` sin comprimir. El formato comprimido `.mxl` queda como posible ampliación posterior.
- **Validación**. Los ficheros se validan contra el XSD oficial de MusicXML con `lxml`. Se descarta `music21` como dependencia inicial por su peso en el despliegue de Render.
- **Metadatos y métricas**. Se extraen del propio fichero el título de la obra, el compositor, la tonalidad, el compás, el número de partes y el número de compases.
- **Previsualización**. La página del dataset muestra la partitura renderizada con OpenSheetMusicDisplay.
- **UVL se mantiene**. UVL sigue funcionando como uno de los tipos de dataset, sin regresiones.

El equipo descartó otros formatos por estos motivos:

- **MIDI**. Es binario, describe la interpretación y no la notación, y apenas tiene metadatos.
- **ABC**. Está orientado a música folk y se queda corto para obras orquestales.
- **MEI**. Es más complejo y tiene menos herramientas disponibles.

## [30/11/2026]

### Implementación de Fakenodo como *feature* de desarrollo

El equipo ha optado por implementar **Fakenodo como una *feature* de desarrollo** (`app/features/fakenodo`), registrada en `features_dev` dentro de `[tool.splent]` en `pyproject.toml`.

**Justificación:**

- **Activación selectiva por entorno:** Al declararse en `features_dev` en `pyproject.toml`, `splent_framework` carga el *blueprint* `/fakenodo` únicamente en desarrollo y pruebas, manteniendo el entorno de producción (`features_prod`) libre de rutas de simulación sin necesidad de configuraciones adicionales.
- **Menor complejidad operativa y de infraestructura:** Evita añadir, construir y mantener un servicio adicional en `docker/docker-compose.dev.yml`, reduciendo el consumo de recursos en local y simplificando la configuración en el flujo de integración continua (CI).
- **Coherencia con la arquitectura modular y *testing*:** Sigue el patrón estándar del proyecto basado en `splent_framework` y `rosemary`, lo que permite que sus rutas, servicios y pruebas (`app/features/fakenodo/tests`) se descubran y ejecuten directamente junto al resto de la suite en `pytest` (`testpaths = ["app/features", "tests"]`).
- **Desacoplamiento mediante HTTP:** Aunque se ejecute en el mismo proceso Flask, la interacción se realiza vía REST apuntando `ZENODO_API_URL` al prefijo `/fakenodo/api/deposit/depositions`, por lo que el módulo `zenodo` sigue ejercitando peticiones HTTP reales sin acoplarse a la implementación del *mock*.

## Enmienda sobre tipos y prioridades de las issues

La [issue #15](https://github.com/mouady/Classical-Hub/issues/15) amplía el acuerdo de gestión de tareas e incidencias del [acta fundacional, apartado 4](ACTA_EGC_definitiva.pdf#page=2) y la enmienda sobre etiquetas del 19/11/2026. La clasificación se aplica a partir de la publicación de esta enmienda.

| Tipo | Etiqueta | Cuándo se usa |
| --- | --- | --- |
| Tarea de desarrollo | `enhancement` | Para una funcionalidad, mejora o cambio planificado. La plantilla de desarrollo propone esta etiqueta. |
| Incidencia | `bug` | Para un fallo con un comportamiento observado y otro esperado. La plantilla de incidencia propone esta etiqueta. |
| Épica | `EPIC` | Para agrupar issues relacionadas que se pueden planificar y revisar por separado. |

| Prioridad | Etiqueta | Cuándo se usa |
| --- | --- | --- |
| Alta | `prioridad:alta` | Bloquea una entrega, otra tarea o un uso esencial sin alternativa viable. |
| Media | `prioridad:media` | Conviene resolverla en el ciclo de trabajo actual y se puede seguir trabajando mientras tanto. |
| Baja | `prioridad:baja` | Se puede aplazar sin afectar a la entrega ni al uso habitual. |

Al revisar una issue en **Backlog**, la persona responsable asigna un tipo y una prioridad según su impacto y urgencia. Si la issue agrupa otras tareas, asigna `EPIC` como tipo. Cuando cambia la urgencia, sustituye la prioridad anterior. En GitHub Projects, el campo **Labels** muestra las etiquetas de GitHub Issues y permite filtrar el tablero, por ejemplo con `label:bug label:"prioridad:alta"`. [Filtros de GitHub Projects](https://docs.github.com/en/issues/planning-and-tracking-with-projects/customizing-views-in-your-project/filtering-projects)

### Plantilla de commit

Activa la [plantilla de commit](../.gitmessage) desde la raíz de tu clon con `git config commit.template .gitmessage`. Al ejecutar `git commit` sin `-m`, el editor carga la plantilla. Escribe una sola línea con el formato de Conventional Commits 1.0.0, `tipo(ámbito): descripción`, con ámbito opcional y sin cuerpo ni pie. Puedes vincular la issue en esa línea, como en `docs: documentar la gestión de incidencias (#15)`. [Conventional Commits 1.0.0](https://www.conventionalcommits.org/es/v1.0.0/)
