# Pruebas automáticas de Classical-Hub

## Recuento para la evaluación

| Campo de la hoja de evaluación | Recuento | Criterio |
| --- | ---: | --- |
| #Pruebas | 713 | 678 casos recogidos por Pytest y 35 tareas de carga en Locust. |
| #Unitarias | 258 | Casos marcados con `unit`. |
| #Integración | 358 | 79 casos de `repository`, 115 de `service` y 164 de `integration` (HTTP). |
| #Interfaz | 62 | Casos de Selenium marcados con `e2e`. |
| #Carga | 35 | Tareas `@task` de Locust repartidas en 10 perfiles `HttpUser`. Los pesos regulan su frecuencia. |

El recuento incluye cada parametrización (`@pytest.mark.parametrize`) como un caso independiente. La [hoja de evaluación](HojaEvaluacion.pdf) recoge los campos principales de la tabla; la fila `#Integración` desglosa los 358 casos de Pytest no unitarios ni de interfaz (`repository` + `service` + `integration`).

## Desglose por módulo

| Módulo | `unit` | `repository` | `service` | `integration` | `e2e` (Selenium) | `load` (Locust) | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `auth` | 37 | 5 | 21 | 15 | 7 | 7 | 92 |
| `dataset` | 93 | 9 | 25 | 43 | 9 | 7 | 186 |
| `explore` | 31 | 32 | 12 | 12 | 13 | 4 | 104 |
| `fakenodo` | 27 | 0 | 0 | 19 | 0 | 1 | 47 |
| `featuremodel` | 6 | 5 | 5 | 3 | 4 | 0 | 23 |
| `flamapy` | 8 | 0 | 7 | 11 | 0 | 5 | 31 |
| `hubfile` | 11 | 11 | 9 | 10 | 0 | 2 | 43 |
| `musicxml` | 13 | 0 | 0 | 6 | 4 | 4 | 27 |
| `profile` | 5 | 7 | 8 | 25 | 10 | 3 | 58 |
| `public` | 0 | 0 | 3 | 5 | 6 | 1 | 15 |
| `team` | 0 | 0 | 0 | 2 | 4 | 1 | 7 |
| `webhook` | 12 | 4 | 6 | 9 | 0 | 0 | 31 |
| `zenodo` | 9 | 6 | 19 | 4 | 5 | 0 | 43 |
| `tests/` (transversal) | 6 | 0 | 0 | 0 | 0 | 0 | 6 |
| **Total** | **258** | **79** | **115** | **164** | **62** | **35** | **713** |

## Cobertura de los Work Items

La auditoría refleja el estado integrado con `trunk` (`934c2db`) y los cambios completados en la [issue #17](https://github.com/mouady/Classical-Hub/issues/17).

| Work Item | Cobertura automatizada |
| --- | --- |
| [#1 MusicXML](https://github.com/mouady/Classical-Hub/issues/1) | Pruebas unitarias de validación XSD 4.0 y extracción de metadatos (`app/features/musicxml/tests/test_unit.py`), integración de subida, previsualización, descarga, filtrado en `/explore` y seeders idempotentes (`test_integration.py`), interfaz E2E con Selenium para catálogo en portada, filtro MusicXML, vista de partitura con OSMD/XSD/XML y formulario de subida (`test_selenium.py`), y pruebas de carga con Locust sobre `/explore`, `/doi/10.5072/classical.mozart.2/`, `/musicxml/score/<id>/check` y `/musicxml/score/<id>/raw` (`locustfile.py`). |
| [#2 Fakenodo](https://github.com/mouady/Classical-Hub/issues/2) | Pruebas unitarias e integración de depósitos, subida de ficheros, publicación y DOI (`app/features/fakenodo/tests/`), publicación real por HTTP desde `/dataset/upload` (`app/features/dataset/tests/test_integration.py`), verificación de conexión y limpieza en Selenium (`app/features/zenodo/tests/test_selenium.py`) y escenario de carga de ciclo completo con Locust (`app/features/fakenodo/tests/locustfile.py`). |
| [#3 GitHub/ZIP](https://github.com/mouady/Classical-Hub/issues/3) | Pruebas unitarias del importador ZIP/GitHub (`app/features/dataset/tests/test_importers.py`, `test_unit.py`) e integración HTTP para importación de archivos `.zip` (UVL y MusicXML, rechazos y rutas inseguras) y repositorios de GitHub (`app/features/dataset/tests/test_integration.py`). |
| [#4 2FA](https://github.com/mouady/Classical-Hub/issues/4) | Pruebas unitarias, de repositorio, servicio, integración HTTP, Selenium y Locust para autenticación TOTP, activación/desactivación, códigos de recuperación y gestión en perfil (`app/features/auth/tests/` y `app/features/profile/tests/`). |
| [#5 Dataset propio](https://github.com/mouady/Classical-Hub/issues/5) | Pruebas de repositorio (`app/features/hubfile/tests/test_repository.py`, incluyendo conservación del DOI de origen tras borrado), servicio e integración completa de selección en sesión, creación de datasets curados, colisión de nombres y enlaces de procedencia (`app/features/dataset/tests/test_service.py`, `test_integration.py`), y escenario de carga en `DatasetUser` (`app/features/dataset/tests/locustfile.py`). |
| [#6 Búsqueda avanzada](https://github.com/mouady/Classical-Hub/issues/6) | Pruebas unitarias, de repositorio, servicio, integración HTTP, Selenium y Locust cubriendo filtros por texto, tipo de publicación, tipo de dataset (`musicxml`/`uvl`), autor, rango de fechas, múltiples etiquetas, número de modelos/características y URLs compartibles (`app/features/explore/tests/`). |

## Reproducir la ejecución

En un clon de pruebas, prepara `.env` a partir de `.env.docker.example` y configura `ZENODO_API_URL=http://nginx_web_server_container/fakenodo/api/deposit/depositions`. Levanta el perfil de desarrollo con los datos de ejemplo. La aplicación y el ejecutor de Selenium deben usar el mismo valor de `ZENODO_API_URL`.

```bash
docker compose -f docker/docker-compose.dev.yml up -d --build
docker compose -f docker/docker-compose.dev.yml exec web sh -c \
  'FLASK_ENV=testing MARIADB_DATABASE="$MARIADB_TEST_DATABASE" pytest app/features/ --ignore-glob="*selenium*"'
docker compose -f docker/docker-compose.dev.yml exec web rosemary test
docker compose -f docker/docker-compose.dev.yml exec web rosemary selenium --driver chrome
```

Para verificar un módulo concreto con Rosemary:

```bash
rosemary test musicxml
rosemary selenium musicxml --driver chrome
rosemary selenium explore --driver chrome
rosemary selenium zenodo --driver chrome
rosemary selenium dataset --driver chrome
```

Para ejecutar las pruebas de carga con Locust (modo headless sobre los módulos principales o interactivo con Rosemary):

```bash
locust -f app/features/dataset/tests/locustfile.py,app/features/fakenodo/tests/locustfile.py,app/features/musicxml/tests/locustfile.py \
  --host http://nginx_web_server_container --headless --users 6 --spawn-rate 3 \
  --run-time 45s --stop-timeout 10 --exit-code-on-error 1 --csv /tmp/work-items \
  DatasetUser FakenodoUser MusicXMLUser
```

```bash
rosemary locust dataset
rosemary locust fakenodo
rosemary locust musicxml
rosemary locust explore
```

Para consultar los recuentos directamente con Pytest:

```bash
pytest --collect-only -q
pytest --collect-only -q -m unit
pytest --collect-only -q -m repository
pytest --collect-only -q -m service
pytest --collect-only -q -m integration
pytest --collect-only -q -m e2e
```
