<p align="center">
  <img src="development/classicalhub-readme.svg" alt="ClassicalHub" width="360">
</p>

# Classical-Hub

[![Pytest](https://github.com/mouady/Classical-Hub/actions/workflows/CI_pytest.yml/badge.svg?branch=main)](https://github.com/mouady/Classical-Hub/actions/workflows/CI_pytest.yml)
[![Python Lint](https://github.com/mouady/Classical-Hub/actions/workflows/CI_lint.yml/badge.svg?branch=main)](https://github.com/mouady/Classical-Hub/actions/workflows/CI_lint.yml)
[![Commits Syntax Checker](https://github.com/mouady/Classical-Hub/actions/workflows/CI_commits.yml/badge.svg?branch=main)](https://github.com/mouady/Classical-Hub/actions/workflows/CI_commits.yml)
[![Bandit](https://github.com/mouady/Classical-Hub/actions/workflows/CI_bandit.yml/badge.svg?branch=main)](https://github.com/mouady/Classical-Hub/actions/workflows/CI_bandit.yml)

Classical-Hub es un repositorio abierto de partituras de música clásica. Admite partituras en formato **MusicXML** y modelos de características en formato **UVL**, los valida y los publica en Zenodo con un DOI. En desarrollo, la publicación la atiende **Fakenodo**, un Zenodo simulado.

El proyecto parte de [uvlhub](https://www.uvlhub.io), desarrollado por DiversoLab. Este README es la documentación técnica del proyecto y el manual de la aplicación.

| Recurso | Enlace |
| --- | --- |
| Preproducción (`trunk`) | <https://pre-classical-hub.onrender.com> |
| Producción (`main`) | <https://prod-classical-hub.onrender.com> |
| Tablero del proyecto | [ClassicalHub Project](https://github.com/users/mouady/projects/7) |
| Releases | [Última release](https://github.com/mouady/Classical-Hub/releases/latest) |

## Contenido

- [Equipo](#equipo)
- [Funcionalidades](#funcionalidades)
- [Instalación y arranque](#instalación-y-arranque)
- [Manual de uso](#manual-de-uso)
- [Solución de problemas](#solución-de-problemas)
- [Cómo trabajamos](#cómo-trabajamos)
- [Pruebas](#pruebas)
- [Documentación del equipo](#documentación-del-equipo)

## Equipo

Proyecto de la asignatura Evolución y Gestión de la Configuración (EGC) de la Universidad de Sevilla, curso 2026/2027. Tutor: Jesús Moreno.

| Integrante | GitHub | Rol |
| --- | --- | --- |
| Mohamed Ahmed El Ouadih | [mouady](https://github.com/mouady) | Jefe de proyecto |
| Pablo Weiskirchen García | [pwgus](https://github.com/pwgus) | Desarrollo |
| Sandra Silva Amaya | [MML9796](https://github.com/MML9796) | Desarrollo |
| David Simón Gómez | [Dsimong](https://github.com/Dsimong) | DevOps |

## Funcionalidades

Los seis Work Items del proyecto están en producción desde la release 1.2.0.

| Work Item | Qué aporta | Issue |
| --- | --- | --- |
| WI-newdataset (común) | Nuevo tipo de dataset: partituras MusicXML validadas con el XSD oficial, con metadatos extraídos del fichero y vista de la partitura | [#1](https://github.com/mouady/Classical-Hub/issues/1) |
| WI-fakenodo (común) | Fakenodo: Zenodo simulado para publicar datasets con DOI sin depender del servicio real | [#2](https://github.com/mouady/Classical-Hub/issues/2) |
| WI-Github/Zip (alta) | Importación de ficheros desde un ZIP o desde un repositorio público de GitHub | [#3](https://github.com/mouady/Classical-Hub/issues/3) |
| WI-2FA (alta) | Autenticación en dos pasos con códigos TOTP y códigos de recuperación | [#4](https://github.com/mouady/Classical-Hub/issues/4) |
| WI-OwnDataset (media) | Creación de un dataset propio con modelos de otros datasets publicados, conservando su procedencia | [#5](https://github.com/mouady/Classical-Hub/issues/5) |
| WI-AdvancedSearch (media) | Búsqueda con filtros combinables y URL compartible | [#6](https://github.com/mouady/Classical-Hub/issues/6) |

Además, la interfaz tiene una identidad visual propia ([#29](https://github.com/mouady/Classical-Hub/issues/29)).

## Instalación y arranque

### Docker

Es la forma más rápida. Necesitas Docker con Docker Compose y el puerto 80 libre. Desde la raíz del repositorio:

```bash
cp .env.docker.example .env
docker compose --env-file .env -f docker/docker-compose.dev.yml up -d --build
```

Abre <http://localhost>. El primer arranque crea la base de pruebas, aplica las migraciones y carga los datos de ejemplo si la base está vacía. Para detener el entorno, ejecuta `docker compose -f docker/docker-compose.dev.yml down`.

### Usuarios y datos de ejemplo

| Usuario | Contraseña | Notas |
| --- | --- | --- |
| `user1@example.com` | `1234` | John Doe |
| `user2@example.com` | `1234` | Jane Doe |
| `user3@example.com` | `tess-factor-2fa` | 2FA activada. Añade la clave `UFMNPKDJQX33TDR4GKGLFYGMCPPAMFDT` a tu app de autenticación para generar los códigos |

Los datos de ejemplo incluyen tres datasets MusicXML (Bach, Mozart y Beethoven) y cuatro datasets UVL (*Sample dataset 1* a *4*).

### Otros entornos

La [guía de despliegue](development/Despliegue.md) detalla cada entorno y cómo verificarlo.

- **Local.** Python 3.13 y MariaDB. Copia `.env.local.example` a `.env`, crea un entorno virtual, instala `requirements.txt` y Rosemary (`pip install -e ./rosemary`), crea las bases de datos y ejecuta `flask --app app db upgrade`, `PYTHONPATH="$PWD" rosemary db:seed -y` y `flask --app app run`. La aplicación queda en <http://localhost:5000>.
- **Vagrant.** Con Vagrant y VirtualBox, copia `.env.vagrant.example` a `.env` y ejecuta `vagrant up --provider=virtualbox` desde `vagrant/`. Ansible aprovisiona Ubuntu, MariaDB y la aplicación, que queda en <http://localhost:5000>.
- **Render.** PRE se despliega desde `trunk` y PROD desde `main`, con `docker/images/Dockerfile.render`. El contenedor aplica las migraciones al arrancar.

### Variables de entorno

Las plantillas `.env.*.example` traen valores válidos para cada entorno de desarrollo.

| Variable | Uso |
| --- | --- |
| `FLASK_ENV` | `development` o `production`. Decide qué *features* se cargan y la URL de Zenodo por defecto |
| `DOMAIN` | Dominio con el que se construyen los enlaces DOI de los datasets |
| `MARIADB_HOSTNAME`, `MARIADB_PORT`, `MARIADB_DATABASE`, `MARIADB_TEST_DATABASE`, `MARIADB_USER`, `MARIADB_PASSWORD` | Conexión con MariaDB |
| `MARIADB_SSL_CA` | Certificado para conectar con MariaDB por TLS verificado |
| `ZENODO_API_URL` | API de depósitos donde se publican los datasets. Las plantillas de desarrollo apuntan a Fakenodo |
| `ZENODO_ACCESS_TOKEN` | Token de acceso a Zenodo, cuando se publica en el servicio real |
| `FAKENODO_PRE_ENABLED` | Con `1` y `FLASK_ENV=production`, activa Fakenodo dentro del propio servicio |
| `SECRET_KEY` | Clave de sesión. Obligatoria en producción |
| `WEBHOOK_TOKEN` | Token del webhook de despliegue. Sin él, el endpoint rechaza las peticiones |
| `WORKING_DIR` | Raíz de la aplicación: `/workspace/` en Docker, `/vagrant/` en Vagrant y vacía en local |

## Manual de uso

### Cuenta y perfil

1. Pulsa **Sign up**, rellena nombre, apellidos, correo y contraseña, y envía el formulario.
2. Para entrar, pulsa **Login** e introduce correo y contraseña. **Remember me** mantiene la sesión abierta.
3. En el menú de tu nombre, arriba a la derecha, **My profile** muestra tus datos, tus datasets y el estado de la autenticación en dos pasos. **Edit profile**, en el menú lateral, permite cambiar nombre, apellidos, ORCID y afiliación.

### Subir un dataset

1. En el menú lateral, pulsa **Upload dataset**. Arriba a la derecha, elige el tipo: **UVL** o **MusicXML**.
2. En **Basic info**, rellena el título y la descripción, ambos de al menos tres caracteres. El tipo de publicación, el DOI relacionado y las etiquetas separadas por comas son opcionales.
3. En **Authors** apareces tú como autor. **Add author** añade más autores, con nombre, afiliación y ORCID.
4. Arrastra los ficheros a la zona **Drop files here to upload**. Se admiten ficheros `.musicxml` o `.uvl`, según el tipo, de hasta 10 MB cada uno.
5. Cada fichero se valida al subirlo:
   - **MusicXML:** se comprueba contra el XSD oficial de MusicXML y se extraen la obra, el compositor, la tonalidad, el compás y el número de partes y de compases. La obra y el compositor se pueden corregir antes de publicar.
   - **UVL:** se comprueba con flamapy. **Show info** permite añadir título, descripción, tipo de publicación, DOI, etiquetas, versión de UVL y autores propios del modelo.
   - Un fichero no válido se rechaza con el aviso *MusicXML not valid* o *UVL not valid*. **Delete score** o **Delete model** quita un fichero ya subido.
6. Marca la casilla de aceptación de **Publish dataset** y pulsa **Upload dataset**. El dataset se publica y aparece en **My datasets** con su DOI.

**Dónde se publica.** Depende de la configuración del entorno:

- En Local, Docker y Vagrant, las plantillas de `.env` apuntan `ZENODO_API_URL` a Fakenodo, así que los DOI son simulados (`10.5072/zenodo.N`).
- Con `FLASK_ENV=production` y `FAKENODO_PRE_ENABLED=1`, como en PRE, la aplicación publica en su propio Fakenodo.
- En otro caso, publica en `ZENODO_API_URL` o, por defecto, en Zenodo, con `ZENODO_ACCESS_TOKEN`.

Si la página de subida muestra el aviso *Limited connection to the Zenodo API*, el servicio de publicación no responde. El dataset se guarda igualmente y queda en **My datasets**, en *Unsynchronized datasets*, sin DOI.

### Importar desde un ZIP o desde GitHub

En la página de subida, el bloque de importación añade ficheros sin arrastrarlos uno a uno. Sirve para los dos tipos de dataset.

- **ZIP file.** Elige un `.zip` y pulsa **Import ZIP**. Límites: 50 MB el archivo, 10 MB cada fichero y 100 MB descomprimido.
- **Public GitHub repository.** Escribe la URL de un repositorio público, por ejemplo `https://github.com/mouady/Classical-Hub`, y pulsa **Import from GitHub**. **Branch** y **Folder** son opcionales. También se acepta una URL con la rama y la carpeta, como `https://github.com/<owner>/<repo>/tree/<rama>/<carpeta>`.

Al terminar aparece un informe con tres listas:

- **Imported:** ficheros válidos, que se añaden al dataset como si se hubieran arrastrado.
- **Rejected:** ficheros del tipo correcto que no superan la validación, con el motivo. También se rechazan las rutas inseguras dentro del ZIP.
- **Ignored:** ficheros de otro tipo, que no se tienen en cuenta.

Después, completa los metadatos y publica como en el apartado anterior.

### Consultar un dataset

Cada dataset publicado tiene su página en `/doi/<doi>/`, a la que se llega desde **Explore**, **My datasets** o el enlace del DOI.

- **Ficha:** título, descripción, autores, etiquetas, enlace al registro de Zenodo o Fakenodo y DOI, que se copia con un clic. **Cite ClassicalHub** genera la cita en BibTeX, RIS, APA o texto. **Download all** descarga todos los ficheros en un ZIP.
- **Datasets MusicXML:** **Sheet music preview** dibuja la partitura en el navegador con OpenSheetMusicDisplay. Cada partitura muestra sus métricas y ofrece **Preview**, **View XML**, **Check XSD** y **Download**.
- **Datasets UVL:** cada modelo ofrece **View**, **Check** (comprobación de sintaxis con flamapy) y **Export** a UVL, Glencoe, DIMACS y SPLOT.

### Crear un dataset propio

Un dataset curado reúne modelos UVL de otros datasets publicados. Cada modelo conserva su procedencia.

1. Con la sesión iniciada, abre un dataset UVL publicado y marca **Seleccionar** en los modelos que quieras. La selección se guarda en tu sesión y puedes seguir eligiendo en otros datasets.
2. El botón **Crear dataset con seleccionados** y la entrada **Crear dataset curado** del menú lateral muestran cuántos modelos llevas. **Limpiar selección** vacía la selección.
3. Pulsa **Crear dataset con seleccionados**. El formulario lista los modelos elegidos con su dataset y su DOI de origen. **Retirar** quita un modelo.
4. Rellena los metadatos y pulsa **Crear y publicar dataset curado**. Los ficheros se copian al nuevo dataset, que se publica con su propio DOI.
5. En la página del nuevo dataset, cada modelo indica su **Dataset original** y su **DOI original**, con enlaces.

### Buscar datasets

**Explore**, en el menú lateral, lista los datasets publicados. El buscador de la barra superior lleva a la misma página con el texto ya escrito. Los resultados se actualizan mientras cambias los filtros.

| Filtro | Qué hace |
| --- | --- |
| Búsqueda por texto | Busca cada palabra en el título, la descripción, los autores, los nombres de fichero, la obra, el compositor, la tonalidad y las etiquetas |
| Publication type | Tipo de publicación del dataset |
| Dataset type | Solo MusicXML o solo UVL |
| Author | Nombre, afiliación u ORCID de algún autor |
| Tags | Etiquetas separadas por comas. Basta con que el dataset tenga una de ellas |
| Published from / until | Intervalo de fechas de creación |
| Number of models / scores | Mínimo y máximo de ficheros del dataset |
| Number of features | Mínimo y máximo de características (datasets UVL) |
| Sort | Más recientes o más antiguos primero |

Los filtros se combinan entre sí y se guardan en la URL, por ejemplo `/explore?dataset_type=musicxml&tags=piano&min_models=2`. Al compartir esa dirección, quien la abra verá los mismos filtros y resultados. **Clear filters** los borra todos.

### Autenticación en dos pasos

**Activarla**

1. En **My profile**, pulsa **Enable two-factor authentication**.
2. Escanea el código QR con una app de autenticación, como Google Authenticator, Aegis o Microsoft Authenticator. Si no puedes escanearlo, teclea la clave que aparece debajo.
3. Escribe el código de seis dígitos que muestra la app y pulsa **Enable two-factor authentication**.
4. Guarda los diez **códigos de recuperación**. Cada uno sirve una sola vez y no se vuelven a mostrar. **Copy codes** los copia al portapapeles. Termina con **I have saved my codes**.

**Iniciar sesión**

1. Introduce correo y contraseña como siempre.
2. En la pantalla **Two-factor authentication**, escribe el código de la app o uno de tus códigos de recuperación y pulsa **Verify**.
3. Tienes cinco intentos y cinco minutos. Si se agotan, vuelve a introducir correo y contraseña.

**Desactivarla.** En **My profile**, pulsa **Disable two-factor authentication** y confirma con un código de la app o de recuperación.

### API REST

| Petición | Respuesta |
| --- | --- |
| `GET /api/v1/datasets/` | Lista de datasets publicados |
| `GET /api/v1/datasets/<id>` | Un dataset |

Ejemplo de un elemento de la lista:

```json
{
  "dataset_id": 1,
  "created": "2026-12-10T22:02:09",
  "name": "J. S. Bach — Selected Keyboard Works (BWV 846 & BWV Anh. 114)",
  "doi": "http://localhost/doi/10.5072/classical.bach.1",
  "files": [
    {"file_id": 1, "file_name": "bach_prelude_bwv846.musicxml", "size": "6.84 KB"}
  ]
}
```

## Solución de problemas

| Problema | Qué hacer |
| --- | --- |
| Docker no arranca porque el puerto 80 está ocupado | Detén el servicio que lo usa. Los Compose de desarrollo y de producción usan el mismo puerto y los mismos nombres de contenedor, así que no pueden estar activos a la vez |
| El arranque falla con `ERROR 1045 (28000)` | El host, el puerto o las credenciales `MARIADB_*` no coinciden con los de la base de datos. Consulta la [guía de despliegue](development/Despliegue.md#render) |
| Aparece *Limited connection to the Zenodo API* o el dataset queda sin DOI | `ZENODO_API_URL` no apunta a un servicio accesible. En Docker debe ser `http://nginx/fakenodo/api/deposit/depositions`. En Local y Vagrant, `http://localhost:5000/fakenodo/api/deposit/depositions` |
| Los enlaces DOI llevan a otro servidor | Revisa `DOMAIN`. Los enlaces se construyen con ese valor |
| Un código de la app de autenticación se rechaza | Comprueba la hora del móvil. Se aceptan el código actual, el anterior y el siguiente, en intervalos de 30 segundos |
| **Copy codes** no copia los códigos | El navegador solo permite copiar en HTTPS o en `localhost`. Cópialos a mano |

## Cómo trabajamos

El equipo sigue **EGCFlow**, el modelo de ramas de la asignatura. El [Diario](development/Diario.md) recoge los acuerdos y sus enmiendas.

- **Ramas.** `trunk` integra el trabajo terminado y se despliega en PRE. `main` es la línea de entregas, se despliega en PROD y cada entrega lleva un tag semántico. Las tareas se desarrollan en ramas `tipo/nombre`, con `tipo` igual a `feat`, `fix`, `docs`, `style`, `refactor` o `test`. Solo [mouady](https://github.com/mouady) puede actualizar `main`. Los cambios se integran sin pull requests internas. La plantilla de pull request es para contribuciones externas.
- **Issues.** Hay plantillas para tareas de desarrollo y para incidencias, etiquetas de tipo (`enhancement`, `bug`, `EPIC`) y de prioridad (`prioridad:alta`, `prioridad:media`, `prioridad:baja`). El tablero tiene cinco columnas: Backlog, In progress, In review, PRE (trunk) y Done (PROD). La etiqueta `REVISADO` marca una revisión favorable y `READY FOR PRO`, la validación en PRE.
- **Commits.** Una sola línea en formato [Conventional Commits 1.0.0](https://www.conventionalcommits.org/es/v1.0.0/): `tipo(ámbito): descripción`.

Activa los hooks y la plantilla de commit desde la raíz del clon:

```bash
git config core.hooksPath .githooks
git config commit.template .gitmessage
```

| Hook | Comprobación |
| --- | --- |
| `commit-msg` | El mensaje sigue el formato de Conventional Commits en una línea |
| `pre-commit` | `flake8`, `black` e `isort` sobre los ficheros Python preparados |
| `pre-push` | Impide borrar o reescribir el historial remoto de `main` y `trunk` |

**Integración y despliegue continuos.** La [guía de hooks, CI y CD](development/Flujo-CI-CD.md) explica cada workflow.

| Workflow | Qué hace |
| --- | --- |
| Commits Syntax Checker | Comprueba el formato de los mensajes de commit |
| Python Lint | `flake8`, `black` e `isort` sobre `app` y `rosemary` |
| Pytest | Pruebas unitarias y de integración con MariaDB y cobertura de `app` |
| Bandit | Análisis de seguridad, de carácter informativo |
| Publish release images | Publica la imagen de cada release en Docker Hub y GHCR. **Desactivado** |
| Deploy on Webhook | Despliega mediante webhook tras un Pytest correcto en `main`. **Desactivado** |

Para integrar en `trunk` hay que superar Commits Syntax Checker, Python Lint y Pytest. Render despliega PRE y PROD directamente desde `trunk` y `main`.

## Pruebas

Las pruebas viven junto a cada *feature*, en `app/features/<feature>/tests/`, y se marcan por tipo. Con el entorno Docker en marcha, ejecútalas dentro del contenedor de la aplicación:

```bash
docker exec -it web_app_container rosemary test
docker exec -it web_app_container rosemary test dataset --integration
docker exec -it web_app_container rosemary selenium --driver chrome
docker exec -it web_app_container rosemary locust
```

- `rosemary test [feature]` ejecuta Pytest. Los indicadores `--unit`, `--repository`, `--service`, `--integration`, `--e2e` y `--all` eligen el tipo.
- `rosemary selenium [feature]` ejecuta las pruebas de interfaz en el *grid* de Selenium contra la aplicación y sus datos de ejemplo.
- `rosemary locust [feature]` arranca Locust para las pruebas de carga, en <http://localhost:8089>.

Recuento de la release 1.2.0, obtenido con `pytest --collect-only` y las tareas de los `locustfile.py`:

| Tipo | Pruebas |
| --- | ---: |
| Unitarias | 258 |
| Repositorio | 78 |
| Servicio | 115 |
| Integración | 163 |
| Interfaz (Selenium) | 57 |
| Carga (tareas de Locust) | 29 |
| **Total** | **700** |

## Documentación del equipo

| Documento | Contenido |
| --- | --- |
| [Diario del equipo](development/Diario.md) | Actas de reuniones, decisiones y enmiendas al acta fundacional |
| [Acta fundacional](development/ACTA_EGC_definitiva.pdf) | Equipo, Work Items elegidos, roles y normas de trabajo |
| [Guía de despliegue](development/Despliegue.md) | Arranque y verificación en Local, Docker, Vagrant y Render, y publicación de releases |
| [Guía de hooks, CI y CD](development/Flujo-CI-CD.md) | Activación de los hooks, informes de CI y requisitos de CD |
