# Hooks, integración continua y despliegue

## Activar los hooks

Desde la raíz del clon ejecuta `git config core.hooksPath .githooks`. Usa el entorno Python del proyecto con las dependencias de `requirements.txt` instaladas y `python` en el `PATH`.

| Hook | Comprobación |
| --- | --- |
| `commit-msg` | Comprueba que el mensaje tenga una sola línea en formato `tipo(ámbito): descripción`, con ámbito opcional. Para una integración con commit de merge, pasa también un mensaje convencional a Git. |
| `pre-commit` | Ejecuta `flake8`, `black --check` e `isort --check-only` sobre los archivos Python que se van a confirmar. Si solo has preparado parte de un archivo, revisa esa versión del archivo. |
| `pre-push` | Rechaza el borrado y la reescritura del historial remoto de `main` y `trunk`. GitHub comprueba los permisos y las reglas de las ramas permanentes durante los avances normales de EGCFlow. |

## Consultar CI

En GitHub Actions, **Pytest** ejecuta las pruebas unitarias y de integración y muestra en el registro la cobertura de líneas y ramas de `app`. Descarga el informe XML desde el artefacto `pytest-coverage`.

**Bandit** analiza el código Python de la aplicación y de Rosemary. Publica sus resultados en el resumen y en el artefacto `bandit-report`. El análisis es informativo porque el código actual ya contiene hallazgos que requieren revisión, incluidos `B324` y `B602`.

## Verificar los prerrequisitos de CD

- **Webhook de despliegue.** El workflow espera un resultado satisfactorio de Pytest en `main`. Antes de llamar al webhook, comprueba que el SHA probado sigue siendo la punta de `main`. Una respuesta HTTP de error deja el job en fallo.
- **Docker Hub.** Al publicar una release, el workflow ejecuta Pytest sobre el commit de su tag. Solo si termina correctamente se ejecuta el job que construye y publica la imagen desde ese mismo commit.
