# baaUx — Backend

API REST de baaUx. Responsable de la autenticación, autorización, multi-tenant, ofertas, reservas, entregas, fidelización, suscripciones y auditoría. El frontend vive en un repositorio independiente.

## Tecnologías

- Python 3.11+
- FastAPI, Uvicorn
- SQLAlchemy 2.x y Alembic
- Pydantic 2.x
- PyJWT y bcrypt
- pytest

## Requisitos previos

- Python 3.11 o superior.
- Acceso a terminal (PowerShell en Windows o Bash en macOS/Linux).
- No se necesita PostgreSQL ni Redis para desarrollo local.

## Instalación

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

En macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edita `.env` y genera un `SECRET_KEY` propio:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

**Nunca subas `.env` a Git.** Solo `.env.example` debe versionarse.

## Variables de entorno

| Variable | Descripción | Valor de ejemplo |
| --- | --- | --- |
| `APP_NAME` | Nombre de la aplicación | `baaUx` |
| `ENVIRONMENT` | `development` o `production` | `development` |
| `DATABASE_URL` | Cadena de conexión | `sqlite:///./baaux.db` |
| `SECRET_KEY` | Clave para firmar tokens | valor aleatorio |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Vigencia del token | `10080` |
| `CORS_ORIGINS` | Orígenes permitidos | `http://localhost:5173` |
| `UPLOAD_DIR` | Carpeta de imágenes | `uploads` |
| `MAX_UPLOAD_MB` | Límite de carga | `5` |
| `AUTO_CREATE_TABLES` | Crear tablas al arrancar | `true` |
| `SEED_DEMO` | Cargar datos de demostración | `true` |

## Estructura

```
app/
  api/
    deps.py          dependencias de autenticación y permisos
    router.py        registro de routers
    routes/          endpoints REST
  core/              configuración, seguridad, errores, rate limit y cabeceras
  db/                sesión, base y seed de demostración
  models/            tablas SQLAlchemy
  repositories/      consultas y acceso a datos
  schemas/           contratos Pydantic y validaciones
  services/          reglas de negocio
  utils/             utilidades de texto y códigos
  main.py            aplicación FastAPI
alembic/versions/    migraciones
static/demo/         imágenes del demo
tests/               pruebas automatizadas
```

## Base de datos y migraciones

SQLite se usa en desarrollo. La estructura evita funciones exclusivas de SQLite para facilitar una futura migración a PostgreSQL o Supabase:

```powershell
alembic upgrade head
```

Para crear una nueva migración:

```powershell
alembic revision --autogenerate -m "descripcion"
alembic upgrade head
```

Con `AUTO_CREATE_TABLES=true` y `SEED_DEMO=true`, al iniciar se crean las tablas que falten y se cargan los datos de demostración de forma idempotente. Las fechas del demo se refrescan en cada arranque para que el catálogo no quede vacío.

## Iniciar el servidor

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

- API base: `http://127.0.0.1:8000/api`
- Documentación interactiva: `http://127.0.0.1:8000/api/docs`
- Salud: `http://127.0.0.1:8000/api/health`

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Las pruebas usan una base de datos temporal y no afectan `baaux.db`.

## Autenticación y roles

Hay tres identidades independientes:

| Rol | Tabla | Token |
| --- | --- | --- |
| Superadministrador | `super_admins` | `kind=superadmin` |
| Comercio | `users` + `businesses` | `kind=merchant` |
| Cliente | `customers` | `kind=customer` |

El visitante anónimo puede consultar el catálogo, pero no puede reservar.

Permisos clave:

- El comercio solo accede a su organización y sucursales.
- El cliente solo consulta sus propias reservas, pedidos y puntos.
- El superadministrador administra comercios, planes, suscripciones y auditoría.
- La cuenta Demo es exclusivamente de lectura: cualquier operación de escritura se rechaza en backend.

## Cuentas de desarrollo

Las credenciales de demostración están documentadas en el README general del proyecto. Son solo para desarrollo: cámbialas antes de publicar.

## Errores comunes

| Síntoma | Solución |
| --- | --- |
| `401` al entrar al panel | El token es de otro rol; cierra sesión e inicia con la cuenta correcta. |
| `403` en operaciones del Demo | El modo demostración es de solo lectura. |
| `409 branch_limit` | La sucursal adicional requiere pago confirmado por el superadministrador. |
| El catálogo aparece vacío | Ejecuta el backend: el seed refresca fechas al arrancar. |
| Error de migración en SQLite | No edites migraciones ya aplicadas; crea una nueva con Alembic. |
| `CORS` bloqueado | Verifica `CORS_ORIGINS` y que el frontend use `http://localhost:5173`. |

## Relación con el frontend

El frontend se ejecuta en `http://localhost:5173` y redirige `/api`, `/uploads` y `/demo` a `http://127.0.0.1:8000` mediante Vite. No hace falta configurar la URL del backend en el frontend para desarrollo local.

## Contribuir

1. Crea una rama desde `main`.
2. Haz cambios pequeños y con pruebas cuando la lógica sea nueva.
3. Ejecuta pytest y comprueba que no haya regresiones.
4. Crea migraciones si cambias modelos.
5. No subas secretos, bases de datos ni entornos virtuales.
6. Publica solo con autorización explícita, según `GIT_WORKFLOW_RULES.md`.
