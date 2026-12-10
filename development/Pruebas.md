# Pruebas automáticas de Classical-Hub

## Recuento para la evaluación

| Campo de la hoja de evaluación | Recuento | Criterio |
| --- | ---: | --- |
| #Pruebas | 448 | 419 casos recogidos por Pytest y 29 tareas de carga. |
| #Unitarias | 125 | Casos marcados con `unit`. |
| #Interfaz | 49 | Casos de Selenium marcados con `e2e`. |
| #Carga | 29 | Tareas de Locust en nueve perfiles de usuario. Los pesos de las tareas regulan su frecuencia. |

Los otros 245 casos de Pytest son 57 de repositorio, 83 de servicio y 105 de integración. El recuento incluye cada parametrización como un caso. La [hoja de evaluación](HojaEvaluacion.pdf) agrupa las pruebas en los cuatro campos de la tabla.

## Cobertura de los Work Items

La auditoría se hizo sobre `trunk` (`76afdc9`) y los cambios de la [issue #17](https://github.com/mouady/Classical-Hub/issues/17).

| Work Item | Evidencia y cobertura pendiente |
| --- | --- |
| [#1 MusicXML](https://github.com/mouady/Classical-Hub/issues/1) | El registro de tipos, la validación y la vista de dataset tienen pruebas para UVL. La carga, la extracción de metadatos y la previsualización de MusicXML requieren la implementación de ese tipo en `trunk`. |
| [#2 Fakenodo](https://github.com/mouady/Classical-Hub/issues/2) | Pruebas unitarias e integración de depósitos, archivos y DOI. Se añadió una prueba que publica desde el formulario de dataset y verifica la ficha y su enlace usando Fakenodo por HTTP. Selenium comprueba la conexión y la limpieza del depósito temporal. Locust mide la creación, carga, publicación, lectura y eliminación de depósitos de prueba. |
| [#3 GitHub/ZIP](https://github.com/mouady/Classical-Hub/issues/3) | La validación de ficheros UVL individuales ya cuenta con pruebas. La importación de ZIP y repositorios requiere sus endpoints y su formulario en `trunk`. |
| [#4 2FA](https://github.com/mouady/Classical-Hub/issues/4) | Hay pruebas de inicio de sesión por contraseña. La activación, el segundo factor, la recuperación y la desactivación quedan pendientes del flujo TOTP en `trunk`. |
| [#5 Dataset propio](https://github.com/mouady/Classical-Hub/issues/5) | Pytest cubre la selección y la creación con el servicio, incluida la copia y la procedencia. Se añadió una prueba de repositorio para conservar el DOI si desaparece el dataset de origen y un escenario de carga para seleccionar y limpiar un modelo en sesión. El formulario y la visualización de la procedencia quedan pendientes de la integración de [la rama de selección y creación](https://github.com/mouady/Classical-Hub/tree/feat/selection-creation-origin-links). |
| [#6 Búsqueda avanzada](https://github.com/mouady/Classical-Hub/issues/6) | Las suites de repositorio, servicio, HTTP, Selenium y Locust cubren la búsqueda existente. Los filtros nuevos de autor, fecha, selección múltiple de etiquetas y propiedades quedan pendientes de los cambios en `trunk`. |

## Última ejecución verificada

| Suite | Entorno | Resultado |
| --- | --- | --- |
| Pytest | Python 3.13 y MariaDB 12.0.2 en Docker | 370 aprobados. |
| Selenium | Chrome en Selenium Grid con el catálogo de ejemplo y Fakenodo | 48 aprobados y un caso omitido porque comprueba el rechazo del sandbox. |
| Locust | `DatasetUser` y `FakenodoUser`, seis usuarios durante 45 segundos | 401 peticiones, cero fallos, p95 de 16 ms y aproximadamente 9,1 peticiones por segundo. Se verificaron 10 selecciones, 10 limpiezas de sesión y 63 ciclos completos de publicación y eliminación en Fakenodo. |

Las latencias corresponden a una red Docker local con datos de ejemplo. La base de carga se separó de la que usó Selenium.

## Reproducir la ejecución

En un clon de pruebas, prepara `.env` a partir de `.env.docker.example` y configura `ZENODO_API_URL=http://nginx_web_server_container/fakenodo/api/deposit/depositions`. Levanta el perfil de desarrollo con los datos de ejemplo. La aplicación y el ejecutor de Selenium deben usar el mismo valor de `ZENODO_API_URL`.

```bash
docker compose -f docker/docker-compose.dev.yml up -d --build
docker compose -f docker/docker-compose.dev.yml exec web sh -c \
  'FLASK_ENV=testing MARIADB_DATABASE="$MARIADB_TEST_DATABASE" pytest --ignore-glob="*selenium*"'
docker compose -f docker/docker-compose.dev.yml exec web rosemary selenium --driver chrome
```

Para verificar un módulo con Rosemary, usa `rosemary selenium zenodo --driver chrome` para la interfaz de la conexión a Fakenodo o `rosemary selenium dataset --driver chrome` para las pantallas de datasets. Con Fakenodo operativo, el caso que inspecciona el mensaje de error del sandbox se omite de forma explícita.

Para repetir la medición de carga de los dos módulos ampliados, ejecuta en el contenedor `web` el siguiente comando. Usa el catálogo de ejemplo para que se ejecuten las acciones de selección y descarga. Locust devuelve un código de error si hay solicitudes fallidas y exporta las latencias y los contadores de errores en CSV.

```bash
locust -f app/features/dataset/tests/locustfile.py,app/features/fakenodo/tests/locustfile.py \
  --host http://nginx_web_server_container --headless --users 6 --spawn-rate 3 \
  --run-time 45s --stop-timeout 10 --exit-code-on-error 1 --csv /tmp/work-items \
  DatasetUser FakenodoUser
```

Para consultar los recuentos de Pytest, usa `pytest --collect-only -q` y repite con `-m unit`, `-m repository`, `-m service`, `-m integration` o `-m e2e`. `rosemary locust dataset` y `rosemary locust fakenodo` lanzan el perfil indicado para una ejecución interactiva.
