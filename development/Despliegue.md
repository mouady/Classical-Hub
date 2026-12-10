# Arranque, despliegue y releases

## Local en Linux o WSL

Usa Python 3.13, MariaDB y las herramientas de compilación que requieren las dependencias de Python. En Ubuntu instala `build-essential`, `libffi-dev` y `patch` si faltan. Desde la raíz del repositorio, prepara un `.env` a partir de `.env.local.example` y activa el entorno virtual.

```bash
cp .env.local.example .env
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install -e ./rosemary
```

Configura en MariaDB las bases indicadas en `MARIADB_DATABASE` y `MARIADB_TEST_DATABASE` y concede permisos al usuario de `MARIADB_USER` en ambas. Usa el host, el puerto y las credenciales de tu `.env`. Por ejemplo, con los nombres de la plantilla y MariaDB en la misma máquina, ejecuta como administrador de la base de datos lo siguiente y sustituye la contraseña del ejemplo por la del `.env`.

```sql
CREATE DATABASE IF NOT EXISTS uvlhubdb CHARACTER SET utf8mb4;
CREATE DATABASE IF NOT EXISTS uvlhubdb_test CHARACTER SET utf8mb4;
CREATE USER IF NOT EXISTS 'uvlhubdb_user'@'localhost' IDENTIFIED BY 'contraseña-local';
GRANT ALL ON uvlhubdb.* TO 'uvlhubdb_user'@'localhost';
GRANT ALL ON uvlhubdb_test.* TO 'uvlhubdb_user'@'localhost';
```

Aplica las migraciones. Ejecuta el seeder únicamente sobre la base de desarrollo recién creada.

```bash
flask --app app db upgrade
PYTHONPATH="$PWD" rosemary db:seed -y
flask --app app run
```

Consulta `http://localhost:5000/api/v1/datasets/` para comprobar los datos de ejemplo. Las tres plantillas de desarrollo seleccionan Fakenodo para las operaciones de Zenodo.

## Docker

Ejecuta estos comandos desde la raíz. Usa un `.env` distinto por entorno. Los dos Compose publican Nginx en el puerto 80 y comparten nombres de contenedor. Detén uno antes de iniciar el otro.

- **Desarrollo.** Copia `.env.docker.example` a `.env` y ejecuta `docker compose --env-file .env -f docker/docker-compose.dev.yml up -d --build`. El arranque crea la base de pruebas, migra la base de desarrollo y carga ejemplos cuando la base de desarrollo aún está vacía.
- **Producción.** Copia `.env.docker.production.example` a `.env` y sustituye los valores de ejemplo por los de ese entorno. Construye con `docker build -f docker/images/Dockerfile.prod -t classical-hub:latest .`, o configura `CLASSICAL_HUB_IMAGE` con el nombre y tag publicados y descarga esa imagen. Arranca con `docker compose --env-file .env -f docker/docker-compose.prod.yml up -d db web nginx`. El arranque aplica las migraciones y conserva los datos de producción.

Comprueba `http://localhost/api/v1/datasets/` y ejecuta `docker compose --env-file .env -f <archivo-compose> exec web flask --app app db current` para comprobar la revisión de la base.

## Vagrant

Con Vagrant y VirtualBox instalados, copia `.env.vagrant.example` a `.env` en la raíz y ejecuta desde `vagrant/`:

```bash
vagrant validate
vagrant up --provider=virtualbox
```

El aprovisionamiento ejecuta Ansible dentro de Ubuntu, instala las dependencias en un entorno virtual en el invitado y arranca `classical-hub-dev.service`. Ese servicio usa el `.env` compartido del clon. El aprovisionamiento migra MariaDB y carga ejemplos si la base de desarrollo está vacía. Consulta `http://localhost:5000/api/v1/datasets/`. Para diagnosticar un arranque, usa `vagrant ssh -c 'sudo journalctl -u classical-hub-dev --no-pager -n 50'`. Si cambias dependencias o los nombres de las bases, ejecuta `vagrant provision` para aplicar el cambio.

## Render

En Render, comprueba que PRE sigue `trunk`, PROD sigue `main` y los dos servicios construyen con `docker/images/Dockerfile.render` y el contexto de la raíz. El contenedor aplica las migraciones al arrancar y Gunicorn escucha en `PORT` (por defecto, `10000`). Para validar una entrega, comprueba el SHA y el resultado de las migraciones en la vista del despliegue. Consulta después `/` y `/api/v1/datasets/` en [PRE](https://pre-classical-hub.onrender.com) y [PROD](https://prod-classical-hub.onrender.com).

Si el arranque devuelve `ERROR 1045 (28000)`, comprueba que el host, el puerto y las credenciales `MARIADB_*` del servicio coincidan con los del proveedor de la base de datos. El arranque necesita acceso antes de aplicar las migraciones. [Referencia de MariaDB](https://mariadb.com/docs/server/reference/error-codes/mariadb-error-codes-1000-to-1099/e1045)

## Releases e imágenes

Publica la release de GitHub con un tag semántico que apunte al commit de entrega integrado en `main`. El workflow comprueba que el commit pertenece a `main` y ejecuta Pytest sobre ese commit antes de construir la imagen con el mismo tag.

- **Docker Hub.** `<cuenta>/classical-hub:<tag>`. El workflow usa los secrets de Actions `DOCKER_USER` y `DOCKER_PASSWORD`.
- **GitHub Container Registry.** `ghcr.io/mouady/classical-hub:<tag>`. El workflow usa `GITHUB_TOKEN` con permiso de escritura en Packages.

Cada registro recibe `latest` cuando la release es estable. Para desplegar una versión concreta con Compose, configura `CLASSICAL_HUB_IMAGE` con el tag exacto. La [release 1.1.0](https://github.com/mouady/Classical-Hub/releases/tag/1.1.0) apunta a un commit de `main`. Durante la verificación de la #18, el workflow de imágenes estaba desactivado y faltaban los dos secrets de Docker Hub.

## Resultados de la verificación de la #18

| Entorno | Resultado |
| --- | --- |
| Local en Ubuntu 24.04 (WSL) | Python 3.13 instaló las dependencias, MariaDB llegó a la revisión `5343bbc92d00`, el catálogo devolvió cuatro datasets de ejemplo y Fakenodo respondió con HTTP 200. |
| Docker de desarrollo | El catálogo devolvió los cuatro datasets, Fakenodo respondió con HTTP 200 y la base de pruebas quedó accesible con el usuario de la aplicación. |
| Docker de producción | Nginx y el catálogo respondieron con HTTP 200 después de migrar una base vacía. La página inicial enlazó a la release correspondiente al tag de prueba. |
| Vagrant | `vagrant validate` y `vagrant up --provider=virtualbox` completaron. Ansible aprovisionó MariaDB, aplicó las migraciones y cargó los ejemplos. Tras repetir `vagrant provision`, el catálogo siguió devolviendo los cuatro datasets. |
| Imagen de Render | Migró una base vacía y sirvió la página inicial y el catálogo en el puerto indicado por `PORT`. |
| Render PRE | El intento manual de `76afdc9` falló con `ERROR 1045 (28000): Access denied` antes de las migraciones. Tras actualizar `MARIADB_PASSWORD` con la credencial vigente de Enzonic, Render desplegó `76afdc9` desde `trunk`. Una consulta de solo lectura a `alembic_version` confirmó `5343bbc92d00`. La portada y `/api/v1/datasets/` respondieron con HTTP 200. [Intento fallido](https://dashboard.render.com/web/srv-dbv0q868bjmc73aveieg/deploys/dep-dcdcd8vlot8c73aglamg) · [Despliegue activo](https://dashboard.render.com/web/srv-dbv0q868bjmc73aveieg/deploys/dep-dcde4v0n74is738qvnh0) |
| Render PROD | El primer intento de `2b9168a` desde `main` recibió `ERROR 1045 (28000): Access denied` antes de las migraciones. Una consulta de solo lectura confirmó `001` en Enzonic, la revisión esperada para ese commit. Tras corregir `MARIADB_PASSWORD`, Render desplegó `2b9168a` y quedó **Live**. Los logs confirmaron la conexión a MariaDB y el arranque sin errores de migración. La portada y `/api/v1/datasets/` respondieron con HTTP 200. [Intento fallido](https://dashboard.render.com/web/srv-dbv2bgo8v5cc739upot0/deploys/dep-dcde7davcj2c73a773ag) · [Despliegue validado](https://dashboard.render.com/web/srv-dbv2bgo8v5cc739upot0/deploys/dep-dcdff668bjmc738n0ug0) |
| Release | `1.1.0` apunta a `main`. Una simulación local comprobó ambos nombres de imagen y la actualización de `latest` solo en releases estables. |
