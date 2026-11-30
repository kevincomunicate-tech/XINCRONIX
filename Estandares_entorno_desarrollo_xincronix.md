# Xincronix — Guía de estándares y entorno de desarrollo

| Control documental | Valor |
| --- | --- |
| Código | Por asignar |
| Versión | 1.0 (propuesta) |
| Fecha | 30 de noviembre de 2026 |
| Proyecto | Xincronix |
| Responsable propuesto | Equipo de desarrollo |
| Estado | Propuesta de estándar del equipo, pendiente de aprobación |
| Referencia de código | Rama `main` del repositorio público; hash exacto no verificado en esta revisión |

## 1. Objetivo y alcance

Establecer un entorno reproducible para construir, probar y mantener Xincronix: una plataforma web para gestionar proyectos de software con tareas, tablero, calendario, documentos, invitaciones, reportes, carga masiva de datos, comunicación del equipo e integraciones opcionales con Google, Gemini y GitHub.

La guía sirve a los integrantes del equipo que desarrollan, prueban y presentan el proyecto. Se fundamenta en el código de `main` (commit `8ecd216`) y en los documentos de la negociación. Las instrucciones de instalación y los archivos existentes se distinguen de los acuerdos propuestos; estos últimos no deben interpretarse como configuraciones ya aplicadas.

## 2. Herramientas y versiones

| Herramienta | Versión o referencia real | Uso |
| --- | --- | --- |
| Python | 3.11 o superior (el README recomienda 3.13) | Lenguaje de la aplicación. |
| Django | 5.2.19 (`requirements.txt`) | Framework web: ORM, autenticación, formularios, plantillas y migraciones. |
| django-allauth | 65.21.1 | Inicio de sesión con Google. |
| python-dotenv | 1.2.4 | Carga la configuración desde `.env`. |
| requests | 2.34.2 | Consultas HTTP a Gemini y GitHub. |
| openpyxl | 3.1.5 | Exportación de reportes a Excel. |
| reportlab | 4.2.5 | Exportación de reportes a PDF. |
| Pillow | 13.0.0 | Procesamiento de imágenes y fotos de perfil. |
| Controlador MySQL | `mysqlclient==2.3.1` (instalación opcional; no aparece fijado en `requirements.txt`) | Conexión a MySQL o MariaDB cuando se selecciona ese motor. |
| SQLite | Incluido en Python; no requiere paquete adicional | Base de datos predeterminada (`db.sqlite3`). |
| Controlador PostgreSQL | `psycopg[binary]>=3.1.12,<4` (instalación opcional; no aparece fijado en `requirements.txt`) | Conexión a PostgreSQL cuando se selecciona ese motor. |
| Git y GitHub | Sin versión fijada | Control de cambios y revisión por pull request. |

Las dependencias principales y sus versiones fijadas están en `requirements.txt`. Los controladores de MySQL/MariaDB y PostgreSQL se instalan aparte cuando se elige uno de esos motores. No se identifican `pyproject.toml` ni `uv.lock` en la raíz del repositorio; la instalación documentada utiliza `pip`.

## 3. Arquitectura y organización del código

Xincronix es una aplicación web monolítica desarrollada con Django y organizada en apps. La configuración central está en `config/`; las funcionalidades se distribuyen entre `cuentas`, `dashboard`, `administracion`, `comunicacion` y `sitio`. El repositorio mantiene plantillas y recursos estáticos compartidos.

```text
XINCRONIX/
├── config/                  # Configuración del proyecto (settings.py, urls.py, wsgi.py, asgi.py)
│   ├── monitoreo.json       # Configuración del panel de monitoreo
│   └── politica_accesos.json
├── cuentas/                 # Usuarios, login, registro, recuperar contraseña, roles globales
├── dashboard/               # Proyectos, tareas, tablero, calendario, documentos, invitaciones, integraciones
├── administracion/          # Área administrativa propia: cuentas, reportes, monitoreo y carga masiva
├── comunicacion/            # Chat, mensajes directos, notificaciones, videollamadas y modelos de soporte
├── sitio/                   # Portada pública
├── templates/               # Plantillas globales (base_dashboard.html, base_auth.html, 403.html)
├── static/                  # CSS, JavaScript e imágenes
├── docs/                    # Guías del proyecto (integraciones.md, monitoreo.md)
├── requirements.txt
├── .env.example
├── manage.py
├── iniciar_servidor.bat     # Arranque en Windows
├── correr_pruebas.bat       # Pruebas en Windows
└── instalar_controladores.bat / descargar_env.bat
```

| Archivo | Responsabilidad | Ejemplo en el proyecto |
| --- | --- | --- |
| `models.py` | Campos, relaciones, restricciones y reglas del modelo. | `dashboard/models.py` (Proyecto, Tarea, ProyectoMiembro). |
| `forms.py` | Validación de datos que llegan del formulario. | `dashboard/forms.py` (límites de documentos). |
| `views*.py` | Petición y respuesta, permisos y llamada a servicios. | `dashboard/views_tablero.py`, `dashboard/views_calendario.py`. |
| `servicios.py`, `servicios` de cada app | Operaciones con reglas de negocio. | `cuentas/servicios.py` (último superusuario). |
| `politica.py`, `middleware.py`, `decoradores.py` | Acceso por rol y por sección. | `cuentas/politica.py`, `cuentas/middleware.py`. |
| `signals.py` | Respaldo de reglas al guardar o borrar. | `cuentas/signals.py`. |
| `gemini.py`, `github.py`, `views_integraciones.py` | Comunicación con servicios externos. | `dashboard/gemini.py`, `dashboard/github.py`. |
| `migrations/` | Historial de cambios de la base. | `dashboard/migrations/0001_initial.py` a `0007`. |

Reglas de organización propuestas:
- No hacer llamadas HTTP desde los modelos. Las llamadas a servicios externos van en módulos propios, como `gemini.py` o `github.py`.
- No repetir la regla de acceso en cada vista: la sección se protege en un solo lugar (`cuentas/middleware.py` y `cuentas/politica.py`).
- No duplicar la validación de permisos en JavaScript ni en plantillas; el servidor es el que decide.

## 4. Preparación del entorno

### 4.1. Windows (recomendado para el equipo)

1. Instalar Python 3.13 y agregarlo al PATH.
2. Abrir PowerShell en la carpeta del proyecto y ejecutar `iniciar_servidor.bat`. El script crea `.venv`, instala las dependencias, aplica migraciones y arranca el servidor en `http://127.0.0.1:8000/`.
3. Para correr las pruebas, ejecutar `correr_pruebas.bat`.

### 4.2. Linux o macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

`createsuperuser` pide correo, nombre, apellido y contraseña. Abrir `http://127.0.0.1:8000/`.

Si `mysqlclient` no se instala en Windows, puede faltar el compilador de C++. En ese caso, usar SQLite (`DB_ENGINE=sqlite`) para desarrollo y pruebas.

### 4.3. Variables de entorno

El archivo `.env` se crea desde `.env.example`. No se sube al repositorio. Después de modificarlo, se reinicia el servidor Django para cargar los nuevos valores.

| Variable | Valor de referencia | Finalidad |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | Valor largo y privado | Firma de sesiones y tokens. |
| `DJANGO_DEBUG` | `True` en desarrollo | Muestra errores detallados. En producción debe ser `False`. |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Hosts permitidos. |
| `DJANGO_HTTPS` | `False` en desarrollo | Activa cookies seguras y redirección a HTTPS. |
| `DB_ENGINE` | `sqlite` (por defecto), `mysql` o `postgresql` | Motor de la base. |
| `SQLITE_FILE` | `db.sqlite3` | Archivo de la base SQLite. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | Según el motor | Conexión a MariaDB o PostgreSQL (XAMPP: usuario `root`, host `127.0.0.1`, puerto `3306`). |
| `DJANGO_EMAIL_BACKEND`, `DEFAULT_FROM_EMAIL` | Consola en desarrollo | Backend y remitente de los correos. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Vacíos si no se usa Google | Inicio de sesión con Google. |
| `GEMINI_API_KEY` | Vacía si no se usa el asistente | Asistente con Gemini. |
| `GITHUB_TOKEN` | Vacío si no se necesita | Consultas administrativas de repositorios privados; los públicos pueden consultarse sin token. |

Las integraciones son opcionales: sin credenciales, el resto del sistema funciona y las páginas correspondientes indican qué configuración falta. Se documentan en `docs/integraciones.md`. El `.env.example` también contempla `GEMINI_MODEL`, `GEMINI_MODEL_RESPALDO`, `GEMINI_LIMITE_POR_HORA` y `VIDEOLLAMADAS_URL_BASE`.

### 4.4. Motor de base de datos

- **SQLite (por defecto):** un archivo `db.sqlite3`, sin servidor de base de datos.
- **MySQL o MariaDB:** configurar `DB_ENGINE=mysql` y las variables `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` y `DB_PORT`. En XAMPP suele utilizarse el puerto `3306`; la base debe existir antes de iniciar la aplicación.
- **PostgreSQL:** configurar `DB_ENGINE=postgresql` y los mismos datos de conexión; el puerto habitual es `5432`.

El controlador correspondiente debe instalarse en el entorno virtual cuando se use MySQL/MariaDB o PostgreSQL. Django se conecta directamente al motor; phpMyAdmin es una herramienta de administración y no es un requisito de Django.

Los modelos y las migraciones son los mismos con cualquier motor. Cambiar de motor no requiere cambiar el código.

## 5. Estándares de codificación del equipo

### 5.1. Convenciones

El código actual mezcla nombres en español para el dominio con nombres técnicos de Django en inglés. Se mantiene esa convención:

| Elemento | Regla | Ejemplo real |
| --- | --- | --- |
| Modelos | Sustantivos en singular, en español | `Proyecto`, `Tarea`, `ProyectoMiembro` |
| Campos | En español, `snake_case` | `fecha_vencimiento`, `asignado_a` |
| Vistas y URLs | Verbo o sustantivo en español | `proyecto_detalle`, `invitacion_crear`, `tarea_mover` |
| Métodos de Django | En inglés, como exige el framework | `save`, `clean`, `get_queryset` |
| Comentarios y docstrings | En español, explican decisiones | `cuentas/signals.py` |
| Mensajes al usuario | En español | «Solo puedes asignar la tarea a un integrante del proyecto.» |

Reglas propuestas:
- Indentación de 4 espacios y codificación UTF-8.
- Imports ordenados: biblioteca estándar, terceros y propios del proyecto.
- No hay un formateador configurado en el repositorio. Antes de exigir uno, el equipo debe acordarlo.
- Evitar funciones muy largas: si una vista supera una pantalla, mover la lógica a un servicio.

### 5.2. Reglas del dominio

- **Superusuario:** siempre debe quedar al menos un superusuario activo. La regla se aplica en el modelo (`UsuarioQuerySet`), en las señales (`cuentas/signals.py`) y en las vistas. No se puede borrar ni desactivar al último.
- **Roles globales:** `admin`, `usuario` y `supervisor`. El superusuario siempre tiene rol `admin`.
- **Roles por proyecto:** líder, colaborador (editor) y solo lectura (lector). `Proyecto.permisos()` define qué puede hacer cada uno.
- **Responsables:** una tarea solo puede asignarse a un miembro del proyecto. Si un miembro sale, sus tareas quedan sin responsable.
- **Invitaciones:** vencen a los 7 días; no se puede invitar a uno mismo ni a alguien que ya es miembro; una invitación pendiente no se repite.
- **Carga masiva:** todo o nada. Máximo 2 MB y 2000 filas. Usuarios cargados sin contraseña entran con «Recuperar contraseña».
- **Reportes:** solo se consultan campos de un catálogo cerrado (`administracion/reportes.py`), hasta 4 criterios y 20 000 filas. Los valores que empiezan con `=`, `+`, `-` o `@` se neutralizan en Excel.
- **Documentos:** extensiones permitidas y máximo 10 MB (`dashboard/forms.py`).
- **Canvas:** máximo 512 KB y 20 niveles de profundidad del contenido.
- **Monitoreo:** nunca muestra contraseñas, tokens ni claves de sesión (`config/monitoreo.json`).
- **Servicios externos:** Gemini con 45 segundos de espera, límite de preguntas por persona y por hora, y respaldo de modelos. GitHub con 10 segundos de espera y caché de 10 minutos. Las pruebas no llaman a la API real.

### 5.3. Plantillas, CSS y JavaScript

- Heredar de `templates/base_dashboard.html` o `templates/base_auth.html`.
- Estilos compartidos en `static/css/`. Scripts en `static/js/`.
- Las peticiones que cambian estado usan `POST` con el token CSRF. El tablero (`static/js/tablero.js`) envía el token en el encabezado `X-CSRFToken`.
- No poner reglas de permisos ni cálculos de negocio en JavaScript.

### 5.4. Dependencias y migraciones

- Agregar una librería: escribir su línea `nombre==versión` en `requirements.txt` y ejecutar `pip install -r requirements.txt`.
- Para cambios de modelos:

```bash
python manage.py makemigrations
python manage.py migrate
python manage.py makemigrations --check --dry-run
```

- Revisar la migración generada antes de commitearla. No modificar una migración ya compartida; crear una nueva.
- Incluir en el mismo cambio el modelo, la migración y sus pruebas.

## 6. Control de versiones y colaboración

### 6.1. Ramas

El repositorio utiliza `main` como rama principal. Se observan ramas de trabajo con el prefijo `feature/`. Se propone mantener ese patrón y complementar con ramas `fix/` y `docs/`:

| Rama | Propósito | Ejemplo |
| --- | --- | --- |
| `main` | Versión estable | `main` |
| `feature/<tema>` | Funcionalidad nueva | `feature/carga-masiva-csv` |
| `fix/<tema>` | Corrección | `fix/invitaciones-vencidas` |
| `docs/<tema>` | Documentación | `docs/estandares-desarrollo` |

No hacer commits directos a `main`. Integrar por pull request. No usar `push --force` sobre `main`.

### 6.2. Commits

Formato propuesto: `tipo: resumen breve`. En el historial reciente aparecen commits como `feat: tablero tipo Jira, calendario, estadísticas, equipo y notificaciones`. Tipos: `feat`, `fix`, `docs`, `test`, `refactor`.

No subir: `.env`, `db.sqlite3`, la carpeta `media/` ni volcados `*.sql`. El `.gitignore` ya los excluye; conviene revisar `git status` antes de cada commit.

### 6.3. Identidad y flujo de trabajo

```bash
git config --local user.name "Tu nombre"
git config --local user.email "tu-correo-de-github@ejemplo.com"
git switch main
git pull --ff-only origin main
git switch -c feature/mi-tema
# Desarrollar y probar
python manage.py test
git status
git add <archivos>
git commit -m "feat: descripción breve"
git push -u origin feature/mi-tema
```

Cada integrante commitea con su propia identidad. La identidad no se comparte.

### 6.4. Pull request

Antes de pedir revisión, la descripción debe indicar: qué cambia, cómo se probó (comando y resultado) y si hay migraciones nuevas. El revisor verifica permisos, validaciones, casos límite y que no haya datos sensibles.

## 7. Pruebas y aseguramiento de calidad

### 7.1. Cómo se ejecutan

```bash
python manage.py test
```

En Windows, `correr_pruebas.bat` usa SQLite en memoria, aunque el `.env` apunte a otro motor. Las pruebas no tocan la base de datos real.

Cobertura (opcional, no está en `requirements.txt`):

```bash
pip install coverage
coverage run --source=cuentas,dashboard,administracion,comunicacion manage.py test
coverage report -m
```

### 7.2. Organización de las pruebas

Las pruebas están junto a cada app y se separan por técnica:

| Técnica | Archivos de ejemplo | Qué verifica |
| --- | --- | --- |
| Caja blanca | `cuentas/test_caja_blanca.py`, `dashboard/test_caja_blanca.py` | Lógica interna: política, permisos, validaciones, propiedades del modelo. |
| Caja negra | `cuentas/test_caja_negra.py`, `dashboard/test_caja_negra.py` | Comportamiento por HTTP, como lo vería una persona. |
| Adversarias | `administracion/test_adversarias.py`, `dashboard/test_adversarias.py` | Entradas malintencionadas, métodos raros, escalada de privilegios. |
| Integridad | `dashboard/test_integridad.py`, `cuentas/test_superusuarios.py` | Reglas de la base y del último superusuario. |
| Módulos | `dashboard/test_tablero_calendario_estadisticas.py`, `comunicacion/test_equipo_y_mensajes.py` | Tablero, calendario, estadísticas, chat y mensajes. |

La cantidad de pruebas puede cambiar entre ramas y versiones. Antes de incluir un número en una entrega, debe contarse sobre la rama y el commit que efectivamente se presentan.

### 7.3. Criterios de diseño

- Organizar cada prueba como: preparar datos, ejecutar la acción y verificar el resultado.
- Usar datos propios de cada prueba; no depender de una cuenta compartida.
- Una prueba de integración usa la base de prueba; una prueba de servicio externo usa un doble, no la red.
- Registrar en la entrega el comando, el resultado y la fecha. No reportar pruebas que no se ejecutaron.

### 7.4. Controles actuales y propuestos

| Control | Situación | Comando o evidencia |
| --- | --- | --- |
| Pruebas automáticas | Existen; el README documenta su ejecución manual | `python manage.py test` o `correr_pruebas.bat` en Windows |
| Cobertura | Opcional | `coverage report -m` |
| Migraciones sin cambios pendientes | Propuesto | `python manage.py makemigrations --check --dry-run` |
| Revisión de despliegue | Propuesto | `python manage.py check --deploy` |
| Integración continua (CI) | No existe en el repositorio | Propuesto para una fase posterior |
| Formateador o linter | No configurado | Por acordar |

## 8. Seguridad

- No subir `.env` ni claves al repositorio. Si una clave se filtra, cambiarla de inmediato.
- En producción: `DJANGO_DEBUG=False`, `DJANGO_HTTPS=True`, `DJANGO_ALLOWED_HOSTS` con el dominio real y `DJANGO_SECRET_KEY` privada.
- **Riesgo conocido:** `DJANGO_DEBUG` vale `True` por defecto. Si el servidor se despliega sin definirla, la aplicación muestra errores detallados.
- **Limitaciones reconocidas en el README:** los documentos se guardan en `media/` y, mientras `DEBUG` esté activo, se pueden abrir por su URL sin iniciar sesión. Tampoco hay límite de intentos de inicio de sesión. Ambas cosas deben resolverse antes de producción.
- El README indica que el panel administrativo propio se encuentra en `/administracion/`; esta versión no expone el panel nativo de Django en `/admin/`.
- El chat consulta periódicamente al servidor y no utiliza WebSockets; para una concurrencia mayor, el README plantea evaluar Django Channels.
- Las videollamadas utilizan Jitsi Meet por defecto, como servicio externo.
- Las respuestas de error no deben mostrar datos personales ni claves.
- Los datos de demostración deben ser ficticios.

## 9. Trazabilidad con el plan de construcción

Las seis fases del presupuesto (documento 02, sección 4) y los módulos que implementan:

| Sprint | Módulos del plan | Estado en `main` |
| --- | --- | --- |
| 1 | Cuentas, roles, política y Google | Implementado; Google sin prueba en vivo. |
| 2 | Proyectos: miembros, invitaciones, permisos, visibilidad y enlace público | Implementado. |
| 3 | Tablero, tareas, calendario, roadmap y estadísticas | Implementado; estadísticas avanzadas pendientes. |
| 4 | Canvas, documentos, correcciones y comunicación | Implementado; el chat tiene pantallas y las reuniones se atienden como llamadas de equipo. |
| 5 | Administración, monitoreo e integridad de datos | Implementado. |
| 6 | Reportes, carga masiva, pruebas y despliegue | Implementado; despliegue pendiente. |

### 9.1. Definición de terminado (propuesta)

Una actividad está terminada cuando:
- [ ] Tiene una historia de usuario con criterios de aceptación.
- [ ] El cambio está en una rama `feature/` y se integró por pull request.
- [ ] `python manage.py test` pasa y el resultado se registra.
- [ ] Hay migración y pruebas cuando el modelo cambió.
- [ ] Se verificaron permisos, validaciones y casos límite pertinentes.
- [ ] La documentación está actualizada y no contiene secretos.

## 10. Verificación de los criterios de la lista de chequeo SENA

| Ítem | Qué pide | Evidencia en el proyecto | Estado |
| --- | --- | --- | --- |
| 5 | Desarrollado con Django o Flask | `requirements.txt`: Django 5.2.19 | Cumple. |
| 6 | Validaciones, control de errores y seguridad básica | Formularios, reglas del modelo, restricciones en la base, CSRF, pruebas adversarias | Parcial: faltan páginas propias de 404 y 500, y el límite de intentos. |
| 8 | Carga masiva de datos | `administracion/importacion.py`, comando `importar_csv` | Cumple. |
| 9 | Consumo de servicios externos | `dashboard/gemini.py`, `dashboard/github.py`, Google con django-allauth | Parcial: sin prueba en vivo de Google. |
| 10 | Reportes con filtros multicriterio y estadísticas | `administracion/reportes.py`, `dashboard/metricas.py`, `dashboard/estadisticas.py` | Parcial: las estadísticas avanzadas están planeadas. |

Los ítems de trabajo en equipo y presentación se demuestran en vivo; no dependen de este documento.

## 11. Ubicación y mantenimiento de la guía

Esta guía se guarda en `docs/estandares-desarrollo.md` y se enlaza desde `README.md`. Cuando cambien las dependencias, el entorno o las reglas de negocio, se actualiza en un pull request.

Las fuentes de verdad son `requirements.txt`, `config/settings.py`, `.env.example`, los archivos `.bat` y el código de cada app.

## 12. Fuentes y referencias

- Código de referencia: rama `main` del repositorio [kevincomunicate-tech/XINCRONIX](https://github.com/kevincomunicate-tech/XINCRONIX). El hash exacto del commit revisado debe registrarse al preparar una entrega reproducible.
- `README.md`, `docs/integraciones.md`, `docs/monitoreo.md`.
- Documentos de la negociación: 01 (concepto), 02 (presupuesto y sprints), 03 (propuesta tecnológica).
- Lista de chequeo SENA (producto y presentación).
- [Django 5.2](https://docs.djangoproject.com/en/5.2/), [migraciones](https://docs.djangoproject.com/en/5.2/topics/migrations/) y [lista de comprobación de despliegue](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/).
- [Git: documentación](https://git-scm.com/docs) y [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/).

## 13. Alcance de esta revisión

Esta versión se actualizó contrastando la guía modelo con el README, `requirements.txt`, `.env.example`, `config/settings.py` y `docs/integraciones.md` disponibles en la rama `main` del repositorio público. No se instaló el proyecto ni se ejecutaron las pruebas en esta revisión. Los datos que dependen de documentos de planeación no disponibles deben confirmarse con el equipo. Las convenciones y controles identificados como propuestas requieren aprobación antes de adoptarse.
