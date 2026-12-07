# AGENTS.md — backend_WebBaaUx

## 1. Directiva de mantenimiento (obligatoria)

> **Antes de editar cualquier archivo dentro de `backend_WebBaaUx/`, DEBES leer este `AGENTS.md` completo.** Es la fuente de verdad operativa del backend.
>
> Si tu cambio afecta **dependencias (`requirements.txt`), modelos (`app/models/`), migraciones (`alembic/versions/`), schemas (`app/schemas/`), rutas (`app/api/routes/`, `app/api/router.py`), variables de entorno (`app/core/config.py`, `.env.example`) o reglas de negocio (`app/services/`, `app/repositories/`)**, debes **actualizar este archivo en el mismo cambio/commit**. No dejes documentación desincronizada.
>
> No inventes stack, endpoints ni variables. Todo lo aquí descrito fue verificado contra el código actual.

---

## 2. Stack y variables de entorno

### Stack exacto

| Componente | Versión (`requirements.txt`) | Notas |
| --- | --- | --- |
| Python | **3.12** (`.python-version`, CI) | README dice 3.11+, pero CI fija 3.12 |
| FastAPI | `>=0.115,<1.0` | App en `app/main.py` |
| Uvicorn | `>=0.32,<1.0` (`[standard]`) | Servidor ASGI |
| SQLAlchemy | `>=2.0.36,<3.0` | ORM 2.x, `DeclarativeBase` |
| Alembic | `>=1.14,<2.0` | Migraciones |
| Pydantic | `>=2.9,<3.0` | v2 (`ConfigDict`, `field_validator`) |
| pydantic-settings | `>=2.5,<3.0` | `app/core/config.py` |
| email-validator | `>=2.2,<3.0` | `EmailStr` |
| PyJWT | `>=2.9,<3.0` | Tokens JWT (`HS256`) |
| bcrypt | `>=4.2,<5.0` | Hash de contraseñas |
| python-multipart | `>=0.0.12,<1.0` | Uploads |
| httpx | `>=0.27,<1.0` | Tests/TestClient |
| tzdata | `>=2024.1` | `America/Merida` en Windows |
| pywebpush | `>=2.0.0,<3.0` | Web Push (VAPID) en `app/services/push.py` |
| psycopg[binary] | `>=3.2,<4.0` | Driver PostgreSQL/Neon |
| pytest | `>=8.3,<9.0` | Suite (`tests/`) |

### Variables de entorno

Definidas en `app/core/config.py` (`Settings`, prefijo por nombre en MAYÚSCULAS, carga `.env`). En `.env.example` solo hay nombres/ejemplos; **nunca** copies valores reales de `.env`.

`.env.example` está organizado por secciones comentadas (aplicación y entorno, base de datos, seguridad/JWT, CORS e imágenes, inicialización y demo, IA, Web Push) e incluye los valores para local frente a producción (Render + Neon + Vercel) y los comandos para generar `SECRET_KEY` y el par VAPID. **Ya documenta explícitamente `VAPID_*` y `SUPERADMIN_*`**; cualquier variable nueva debe añadirse a ese archivo en el mismo cambio.

| Variable | Propósito | Default en `config.py` |
| --- | --- | --- |
| `APP_NAME` | Nombre de la app | `baaUx` |
| `ENVIRONMENT` | `development` / `test` / `production`; controla reset tokens y rate limit | `development` |
| `API_PREFIX` | Prefijo base de la API | `/api` |
| `DATABASE_URL` | Cadena SQLAlchemy | `sqlite:///./baaux.db` |
| `SECRET_KEY` | Firma de JWT | `dev-secret-change-me` (inseguro por defecto) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Vigencia de tokens | `10080` (7 días) |
| `ALGORITHM` | Algoritmo JWT | `HS256` |
| `CORS_ORIGINS` | Orígenes permitidos, separados por coma | `http://localhost:5173,http://127.0.0.1:5173` |
| `UPLOAD_DIR` | Carpeta de imágenes (relativa a `BASE_DIR` o absoluta) | `uploads` |
| `MAX_UPLOAD_MB` | Límite de carga | `5` |
| `AUTO_CREATE_TABLES` | `Base.metadata.create_all` al arrancar | `true` |
| `SEED_DEMO` | Ejecuta `seed_demo_data()` al arrancar | `true` |
| `GEMINI_API_KEY` | Clave de Google Gemini para `POST /api/offers/ai-draft`; vacío deshabilita la IA | `""` |
| `GEMINI_MODEL` | Modelo Gemini usado por `app/services/ai_offers.py` | `gemini-2.5-flash` |
| `VAPID_PUBLIC_KEY` | Llave pública VAPID para Web Push; vacía deshabilita el envío | `""` |
| `VAPID_PRIVATE_KEY` | Llave privada VAPID para Web Push; vacía deshabilita el envío | `""` |
| `VAPID_SUBJECT` | Claim `sub` de VAPID (correo o URL) | `mailto:hola@baaux.app` |

Variables leídas por el seed (`app/db/seed.py`, vía `os.getenv`, no en `config.py`): `SUPERADMIN_EMAIL` (default `superadmin@baaux.app`), `SUPERADMIN_PASSWORD` (default `demo1234`); ambos documentados en `.env.example` (sección “Inicialización y datos demo”) y solo se leen al crear los datos iniciales. Variable usada solo por tests: `TEST_DATABASE_URL` (habilita `tests/test_pg_concurrency.py`). En tests (`tests/conftest.py`) se fuerzan `ENVIRONMENT=test`, `AUTO_CREATE_TABLES=false`, `SEED_DEMO=false`.

### Dataset demo estático (`app/db/seed.py`)

- `demo@baaux.app` (Frutería La Huerta) y `chelo@baaux.app` (Abarrotes Doña Chelo) se crean con `is_demo=True`, `demo_expires_at` a 60 días y horarios/fidelización configurados.
- El catálogo demo son 14 ofertas con `public_id` estable (`mango-ataulfo`, `pan-dulce-tanda`, etc.), imágenes locales `/demo/mango.svg`, `/demo/pan.svg`, `/demo/comida.svg` y `/demo/fruta.svg`, y una mezcla de estados (activas, agotada, vencida) para los filtros del panel.
- `DEMO_RESERVATIONS` inserta 33 reservas con `public_code` fijo (`BAA-DEMO01`…), estados `pending`/`confirmed`/`picked_up`/`cancelled`; las activas se reprograman en cada arranque si ya vencieron.
- `ensure_demo_loyalty` crea clientes demo (incluye clientes derivados de reservas recogidas), cuentas, movimientos de puntos y 2 recompensas por comercio.
- `ensure_demo_extras` es idempotente y se ejecuta aunque la base ya tenga usuarios: repara el flag `is_demo`, las imágenes y completa reservas/fidelidad sin duplicar filas.
- Con `is_demo=True`, `get_current_business` bloquea POST/PUT/PATCH/DELETE del comercio; el dataset se presenta en solo lectura. Excepción deliberada: `POST /api/reservations/confirm-pickup/{code}` se permite para poder demostrar el escaneo/validación de un QR sembrado. Los clientes sí pueden seguir creando reservas sobre ofertas demo.
- Los % de descuento, stock, vistas (`OfferView` de los últimos 7 días) y reservas alimentan `/dashboard` y `/analytics` sin datos sintéticos extra.

---

## 3. Comandos operativos

```powershell
# Entorno virtual (Windows PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env

# Servidor local (:8000)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
# API: http://127.0.0.1:8000/api | Docs: /api/docs | Health: /api/health

# Migraciones Alembic (la URL sale de DATABASE_URL, no de alembic.ini)
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "descripcion"
.\.venv\Scripts\python.exe -m alembic heads        # head único: e2f3a4b5c6d7

# Pruebas (SQLite temporal, no toca baaux.db)
.\.venv\Scripts\python.exe -m pytest -q

# Pruebas de concurrencia en PostgreSQL real (opcional)
docker compose -f docker-compose.test.yml up -d
$env:TEST_DATABASE_URL="postgresql+psycopg://test:test@localhost:54329/baaux_test"
.\.venv\Scripts\python.exe -m pytest -q tests/test_pg_concurrency.py
```

`pytest.ini`: `pythonpath = .`, `testpaths = tests`. `.github/workflows/ci.yml` corre `pytest -q` en Python 3.12.

---

## 4. Arquitectura en capas y convenciones

### Flujo obligatorio

`routes (app/api/routes/*)` → `services (app/services/*)` → `repositories (app/repositories/*)` → `models (app/models/*)`

- Routers solo orquestan: dependencias de auth, validación Pydantic y llamada a servicio.
- `repositories/` contiene consultas SQLAlchemy; `services/` contiene reglas de negocio y transacciones.
- **Excepciones reales (deuda):** `app/api/routes/admin.py` y `app/api/routes/branches.py` acceden directo a `db`; `app/api/routes/customer_auth.py` y `public.py` mezclan queries inline. Al tocar esos archivos, respeta el estilo existente pero no amplíes el bypass.

### Fechas

- `UTCDateTime` (`app/db/base.py`): guarda `datetime` **naive en UTC** y devuelve **aware en UTC**. Úsalo en todos los campos de fecha de modelos.
- `utcnow()` (`app/db/base.py`) es la única fuente de “ahora” (UTC aware).
- Zona de negocio `America/Merida` (UTC-6) en `app/schemas/offer.py`, `app/services/offers.py` y `app/services/reservations.py`: las ofertas pueden vencer **hoy o dentro de los próximos 7 días locales** (siempre con fecha/hora futura) y las reservas respetan `Business.opens_at`/`closes_at`. Fallback `timezone(timedelta(hours=-6))` si falta tzdata.

### Horarios y reglas de reservación

- `Business.opens_at`/`closes_at` usan `"HH:MM"` 24h y se definen juntos (`app/services/auth.py` valida `closes_at > opens_at`).
- `create_public` (`app/services/reservations.py`) aplica límites anti-acaparamiento: **máximo 3 unidades por reserva** (nunca más que el stock disponible) y **máximo 2 reservas activas `confirmed` no vencidas por `customer_id`** (`MAX_ACTIVE_RESERVATIONS = 2`). `count_active_confirmed` (`app/repositories/reservations.py`) solo cuenta `status == "confirmed"` con `expires_at` nulo o futuro, para que una reserva vencida aún no barrida no consuma un cupo. No hay bloqueo por repetir la misma oferta: el cliente puede tener 2 apartados activos de la misma oferta o de ofertas/comercios distintos; el 3.º responde `409 active_reservation_limit`.
- No-show progresivo: solo cuentan reservas `expired` con `expires_at` en los últimos 7 días. Un vencimiento no sanciona; con **2 o más** y menos de 24 h desde el último `expires_at` responde `403 no_show_block` con la hora de reactivación. Las cancelaciones a tiempo (`cancel_by_customer`) liberan stock y **nunca** cuentan como no-show.
- Ventana de recogida: si el comercio está abierto y faltan **>= 15 min** para cerrar, `pickup_at = now` y `expires_at = min(now + 1h, cierre_hoy, offer.expires_at)`. Si está cerrado (o faltan < 15 min), se agenda `next_open` (hoy si aún no abre, mañana si ya cerró), se exige `offer.expires_at >= next_open + 15 min` (si no, `400 offer_expires_before_open`) y `expires_at = min(next_open + 1h, cierre_de_ese_día, offer.expires_at)`. Sin horario: `pickup_at = now` y `expires_at = min(now + 1h, offer.expires_at)`.
- `confirm_pickup` tolera **15 minutos** después de `expires_at`: acepta reservas aún `confirmed` o `expired` dentro de esa ventana, siempre que haya stock libre para reasignar la unidad si ya había expirado.
- Cancelación por comercio (`update_status` → `cancelled`): libera la unidad, registra `Notification` al cliente indicando que se agotó en tienda y no cuenta como no-show.

### Dinero y cantidades

- Todos los importes monetarios son **enteros en centavos** (`*_cents`): `price_cents`, `original_price_cents`, `revenue_cents`, `amount_due_cents`, `*_price_cents`. Nunca uses floats para dinero.
- Puntos de fidelización son enteros (`points`, `points_award`, `points_redeemed`).

### Multi-tenant

- Aislamiento por `business_id`: el comercio se resuelve desde el token (`get_current_business` → `Business.owner_id`). Toda query de ofertas/reservas/sucursales debe filtrar por `business_id` o validar propiedad vía `Offer.business_id`.
- El cliente (`Customer`) es global (no pertenece a un comercio); su aislamiento es por `customer_id`.
- `SuperAdmin` opera globalmente.

### Reglas de migraciones (PostgreSQL / Neon)

- Booleanos en SQL crudo: **`TRUE`/`FALSE`** (no `1`/`0`) para compatibilidad PG. En `op.add_column` usa `sa.true()`/`sa.false()` o `server_default="0"/"1"` solo cuando el tipo lo tolere.
- **Prohibido** usar funciones exclusivas de SQLite (`date()`, `datetime()`, `strftime()`, `julianday()`) en migraciones.
- SQL específico de PG (`pg_get_serial_sequence`, `setval`) debe ir **guardado** por `if op.get_bind().dialect.name == "postgresql":` (patrón real en `alembic/versions/e373e2737def_*.py` y `1b67f41a0917_*.py`).
- La cadena debe quedar en **un solo head**. Head actual: **`e2f3a4b5c6d7`** (`business_hours` + `push_subscriptions`). No edites migraciones ya aplicadas; crea una nueva.

---

## 5. Modelo de datos, autenticación y endpoints

### Entidades SQLAlchemy (`app/models/`)

| Modelo | Tabla | Relaciones / campos clave |
| --- | --- | --- |
| `User` | `users` | `business` 1:1 (`Business.owner_id`) |
| `Business` | `businesses` | `owner_id→users`; `offers` 1:N; flags `is_active`, `is_admin`, `is_demo`, `demo_expires_at`, fidelización (`loyalty_enabled`, `points_per_currency`, `points_per_purchase`); horario local `opens_at`/`closes_at` (`"HH:MM"`, nullable, ambos o ninguno) |
| `Branch` | `branches` | `business_id→businesses`; `is_default`, `slug` |
| `Offer` | `offers` | `business_id`, `branch_id`, `public_id` (único); `reservations` 1:N, `views` 1:N; puntos/canje (`points_enabled`, `points_award`, `redeem_*`); `payment_mode` (`in_store`/`prepaid`) |
| `OfferView` | `offer_views` | `offer_id→offers` (métricas) |
| `Reservation` | `reservations` | `offer_id`, `branch_id`, `customer_id→customers`; `public_code` único; estado/pago, `expires_at`, puntos y descuento por canje |
| `Customer` | `customers` | Cuenta global de cliente; `reset_token`, `reset_expires` |
| `CustomerFavorite` | `customer_favorites` | `customer_id`+`offer_id` únicos (`uq_customer_favorite`) |
| `LoyaltyAccount` | `loyalty_accounts` | `customer_id`+`business_id`; `points` |
| `PointsMovement` | `points_movements` | `account_id→loyalty_accounts`; `delta`, `reason`, `reference` |
| `Reward` / `RewardRedemption` | `rewards` / `reward_redemptions` | `business_id` / `reward_id`, `customer_id`; `code` único |
| `Notification` | `notifications` | `recipient_role` (`customer`/`business`), `customer_id`, `business_id`, `dedupe_key` único |
| `PushSubscription` | `push_subscriptions` | `role` (`business`/`customer`), `business_id`/`customer_id` nullable, `endpoint` único, `p256dh`, `auth`, `created_at` |
| `Plan` / `Subscription` | `plans` / `subscriptions` | `business_id`, `plan_id`; `period` (`monthly`/`annual`), `expires_at`, `next_renewal_at`, `extra_branches_authorized` |
| `SuperAdmin` | `super_admins` | Identidad separada con token propio |
| `CommercialConfig` | `commercial_config` | Fila única `id=1` (precios comerciales, `trial_days`, `demo_enabled`) |
| `Payment` | `payments` | `business_id`, `subscription_id`, `amount_cents` |
| `ContractRequest` | `contract_requests` | Solicitudes de contrato públicas |
| `AuditLog` | `audit_logs` | `actor_user_id`, `business_id`, `reservation_id`, `action` |

`app/models/__init__.py` registra todos los modelos (requerido por Alembic y `Base.metadata`).

### Guards de autenticación (`app/api/deps.py`)

| Guard | Valida | Token (`kind`) |
| --- | --- | --- |
| `get_current_user` | `User` activo | `merchant` (`decode_access_token`) |
| `get_current_customer` | `Customer` activo | `customer` (`decode_customer_token`) |
| `get_current_business` | `Business` del `owner`; si `is_demo`: expira (`demo_expires_at<utcnow`) → 403; **bloquea POST/PUT/PATCH/DELETE** (`modo demostración de solo lectura`), salvo `POST /reservations/confirm-pickup/{code}` para demostrar la validación QR | merchant |
| `get_current_admin` | `Business.is_admin == True` | merchant |
| `get_current_superadmin` | `SuperAdmin` activo; **compat**: también acepta merchant con `is_admin` | `superadmin` + `merchant` legacy |

JWT: `app/core/security.py` (`create_*_token`, `decode_*_token`), roles por claim `kind`. Sin revocación ni refresh (stateless).

### Endpoints bajo `/api` (según `app/api/router.py`)

| Grupo | Prefijo | Endpoints |
| --- | --- | --- |
| Sistema | — | `GET /health` |
| Merchant auth | `/auth` | `POST /register`, `POST /login`, `GET /me`, `PATCH /account` |
| Cliente auth | `/customer/auth` | `POST /register`, `POST /login`, `POST /reset-request`, `POST /reset`, `GET /me`, `PATCH /me` |
| Cliente | `/customer` | `GET /reservations`, `POST /reservations/{code}/cancel`, `GET /favorites`, `POST /favorites/{public_id}`, `DELETE /favorites/{public_id}` |
| Comercio | `/business` | `GET ""`, `PATCH ""`, `GET /subscription` |
| Sucursales | — | `GET/POST /business/branches`, `PATCH /business/branches/{id}`, `POST /business/branches/{id}/status`, `GET /superadmin/branches` |
| Ofertas | `/offers` | `GET ""`, `POST ""`, `POST /ai-draft` (borrador con IA; guard `get_current_business`), `GET /{id}`, `PATCH /{id}`, `PATCH /{id}/status` |
| Reservas | `/reservations` | `GET ""`, `GET /lookup`, `GET /{id}`, `POST /{id}/correct-delivery`, `POST /confirm-pickup/{code}`, `POST /{id}/redeem`, `PATCH /{id}/status` |
| Métricas | — | `GET /dashboard`, `GET /analytics?days=` |
| Catálogo público | `/public` | `GET /commercial`, `POST /contract-requests`, `GET /offers?demo=`, `GET /offers/colonies?demo=`, `GET /offers/{public_id}?demo=`, `POST /offers/{public_id}/reservations` (requiere `get_current_customer`), `GET /reservations/{code}`, `GET /businesses/{slug}?demo=` |
| Superadmin | `/admin` | `overview`, `businesses` (GET/POST/GET{id}/PATCH{id}), `businesses/{id}/status`, `audit`, `reservations`, `summary`, `plans` (GET/POST/PATCH{id}/assign), `commercial` (GET/PATCH), `payments` (GET/POST), `subscriptions` (GET, `{id}/status`, `{id}/period`), `demo` (GET, `{id}/extend`), `contract-requests` (GET, `{id}/status`) |
| Superadmin auth | `/superadmin/auth` | `POST /login`, `GET /me` |
| Fidelización | — | `GET /customer/points`, `GET /customer/points/{business_id}/movements`, `GET /customer/rewards`, `POST /customer/rewards/{reward_id}/redeem`, `GET/POST /business/rewards`, `GET /business/movements`, `PATCH /business/loyalty` |
| Notificaciones | — | `GET /customer/notifications`, `/unread-count`, `POST /{id}/read`, `/read-all`; equivalentes `/business/notifications...` |
| Web Push | `/push` | `GET /vapid-public-key`, `POST /subscribe`, `DELETE /unsubscribe` (acepta sesión de comercio o cliente) |
| Archivos | `/uploads` | `POST /image` (JPG/PNG/WebP, verificación de firma, `MAX_UPLOAD_MB`) |

### Catálogo público y modo demo

- `GET /api/public/offers`, `/offers/colonies`, `/offers/{public_id}` y `/businesses/{slug}` aceptan `demo: bool = false`.
- Por defecto `demo=false` filtra estricto `Business.is_demo.is_(False)`: los comercios demo **nunca** aparecen en el catálogo real.
- Con `?demo=true` **no** se filtra por `is_demo`: el catálogo combina ofertas/comercios reales (`is_demo=False`) y demo (`is_demo=True`). En el listado `offer_repo.public_paginate` ordena primero `Business.is_demo.asc()` (reales antes que demo) y después por `Offer.expires_at.asc()`, de modo que una oferta real recién publicada queda arriba.
- `offer_repo.public_paginate` y `colonies_with_offers` solo aplican `Business.is_demo.is_(False)` cuando `demo=false`; `offer_service.public_detail` y `business_page` (`routes/public.py`) responden 404 únicamente cuando `demo=false` y el recurso es de un comercio demo.
- `offer_service.public_detail` exige `Offer.status == "active"`: una oferta `paused` o `closed` responde 404. `expired` y `sold_out` son estados efectivos calculados, por lo que la oferta sí se devuelve con `status` = `expired`/`sold_out`; `OfferDetailPage` muestra su ficha con aviso “Oferta vencida”/“Oferta agotada” y deshabilita el apartado.
- `TopOffer` (`GET /dashboard`, `GET /analytics`) incluye `effective_status` calculado con `effective_status(offer, reserved)` para que el panel oculte los enlaces a ofertas que ya no están activas en el catálogo público.
- La verificación vive en `tests/test_public_demo.py`: con `demo=false` solo aparecen reales y los demo quedan ocultos; con `?demo=true` se devuelven ambos en ofertas, detalle, colonias y página de comercio, con las ofertas reales primero.

### Paginación estándar (`app/schemas/common.py`)

```json
{ "items": [], "total": 0, "page": 1, "page_size": 10, "pages": 0 }
```

Usado por `offers`, `reservations`, `public` y cliente. `page >= 1`; `page_size` acotado (10/100/12/48 según endpoint).

### Formato de errores

Handlers globales en `app/main.py`; errores de dominio en `app/core/errors.py` (`AppError`, `NotFoundError`, `UnauthorizedError`, `ForbiddenError`, `ConflictError`).

| Caso | Cuerpo |
| --- | --- |
| `AppError` | `{"detail": str, "code": str}` con su `status_code` |
| Validación (422) | `{"detail": "Revisa los datos del formulario.", "code": "validation_error", "errors": [{"field", "message"}]}` |
| HTTPException | `{"detail": str, "code": "http_error"}` |
| Rate limit (429) | `{"detail": "...", "code": "rate_limited"}` (`app/core/ratelimit.py`) |
| No controlado (500) | `{"detail": "Ocurrió un error inesperado...", "code": "internal_error"}` (log con `logger.exception`) |

Rate limiting en `RateLimitMiddleware` (`app/core/ratelimit.py`): límites por `client.host + path`. Ejemplos: `/api/auth/login` 10/60s; `/register` 5/60s; `reset-request` 3/300s; `/public/contract-requests` 5/300s; `/reservations` 60/60s; `/offers/ai-draft` 10/60s; `/uploads/image` 20/60s; `/admin/*` y `/superadmin/*` 120/60s. Desactivado con `ENVIRONMENT=test`.

---

## 6. Deuda técnica y puntos ciegos (hallazgos reales)

| # | Hallazgo | Evidencia / impacto |
| --- | --- | --- |
| 1 | **Endpoints sin `response_model` Pydantic** | `app/api/routes/admin.py` (todos), `branches.py` (`_out`), `loyalty.py` (devuelve ORM `Reward`/dicts), `notifications.py`, `public.py` (`/commercial`), `superadmin_auth.py`, `uploads.py`, `customer.py` (`response_model=dict`). Riesgo de contrato inestable y fuga de columnas. |
| 2 | **Rate limiting en memoria por proceso** | `_hits: dict` global en `app/core/ratelimit.py`; no se comparte entre workers/replicas, se reinicia al reiniciar y se indexa por IP+path (no por usuario/token). |
| 3 | **`with_for_update()` inútil en SQLite** | `app/services/reservations.py` (`create_public`, `confirm_pickup`) bloquea filas; SQLite no lo aplica → riesgo de sobreventa/condiciones de carrera en desarrollo. Protección real solo en PostgreSQL. |
| 4 | **Prueba de concurrencia PG rota/saltada** | `tests/test_pg_concurrency.py`: `pytest.mark.skipif(not TEST_DATABASE_URL)`; además importa `engine` singleton ya fijado a SQLite y usa `User(..., role="owner")` (columna inexistente). No valida PG por defecto. |
| 5 | **Tests validan esquema con `create_all`, no con Alembic** | `tests/conftest.py` usa `Base.metadata.create_all/drop_all`; CI (`ci.yml`) solo corre `pytest`. Las migraciones no se prueban automáticamente. |
| 6 | **`AUTO_CREATE_TABLES=true` + Alembic = drift** | `app/main.py` hace `Base.metadata.create_all` si la flag está activa; mezclar con `alembic upgrade head` puede crear/omitir diferencias de esquema. |
| 7 | **`uploads/` es filesystem local** | `app/main.py` monta `StaticFiles` en `/uploads`; `app/api/routes/uploads.py` escribe a disco. No apto multi-instancia/serverless; sin limpieza de archivos huérfanos. Verificación de firma y tamaño sí existen. |
| 8 | **Reset de contraseña devuelve el token en la respuesta** | `app/api/routes/customer_auth.py`: si `ENVIRONMENT == "development"`, incluye `token` en el JSON (no hay SMTP). `reset_token` se guarda en claro en `customers`. |
| 9 | **Secretos/credenciales demo por defecto** | `SECRET_KEY` default `dev-secret-change-me`; seed crea `demo@baaux.app/demo1234`, `chelo@baaux.app`, superadmin `admin@baaux.app/admin1234` (migración) y `SUPERADMIN_PASSWORD` default `demo1234`; el seed loguea la contraseña demo. |
| 10 | **JWT sin revocación ni refresh** | `app/core/security.py`; expiración por defecto 7 días; logout no invalida tokens. |
| 11 | **Bypass de capas en rutas** | `admin.py` y `branches.py` consultan `db` directamente (reglas de negocio en routers); difícil de testear/reutilizar. |
| 12 | **`get_current_superadmin` acepta merchant con `is_admin`** | `app/api/deps.py` (compat legacy): un `Business.is_admin` obtiene privilegios de superadmin. |
| 13 | **Enumeración en consulta pública de reservas** | `GET /api/public/reservations/{code}` sin auth, limitado solo por rate limit (120/60s) y código de 6 caracteres (`app/utils/text.py`). |
| 14 | **Listas sin paginación estándar** | `admin.py` (límites fijos 100/200), `notifications.py` (`limit=50`), `loyalty.py` movements (`limit=500`) no usan `Page`. |
| 15 | **Regla de recogida y `pickup_at`** | `create_public` agenda `pickup_at` en `now` si está abierto (>= 15 min antes de cerrar) o en `next_open` si está cerrado; `expires_at` se acota por `now + 1h`, el cierre correspondiente y `offer.expires_at`. Las reservas nacen `status="confirmed"`, no `pending`. `confirm_pickup` tolera 15 min extra. |
| 16 | **Background sweep por proceso** | `_reservation_expiry_loop` (`app/main.py`) corre cada 60s por worker; con varios workers hay barridos duplicados (idempotentes por `dedupe_key`, pero con carga extra). |
| 17 | **Dependencia externa de IA** | `POST /api/offers/ai-draft` llama a Gemini (`app/services/ai_offers.py`, `httpx` timeout 15s); sin `GEMINI_API_KEY` responde 503, errores del proveedor se mapean a 502/503 y el rate limit 10/60s protege la cuota gratuita. |
| 18 | **Web Push best-effort** | `app/services/push.py` omite el envío si faltan llaves VAPID o `pywebpush`; errores del proveedor y endpoints `404/410` se registran (y las suscripciones vencidas se eliminan) sin romper la transacción principal. |
| 19 | **Demo de solo lectura para el comercio, no para el cliente** | `is_demo=True` bloquea mutaciones con `get_current_business` (excepto `confirm-pickup` para el flujo QR), pero `POST /public/offers/{id}/reservations` no valida `is_demo`: un cliente puede crear reservas reales sobre el catálogo demo y alterar el stock mostrado. Aceptable para la presentación; si se requiere demo 100% estático, bloquea la reserva en `reservation_service.create_public`. |

### Checklist al cambiar código

1. Actualiza capas en orden: `models` → `alembic/versions` → `schemas` → `repositories` → `services` → `routes`.
2. Dinero en centavos, fechas con `UTCDateTime`/`utcnow`, `America/Merida` para las reglas locales (vencimientos hoy..+7 días, horarios y ventana de recogida).
3. Toda operación de comercio filtra/valida `business_id`; cliente valida `customer_id`.
4. Migración nueva (no editar aplicadas), booleans `TRUE/FALSE`, sin funciones SQLite, mantener un solo `alembic head`.
5. Agrega/actualiza tests en `tests/` y ejecuta `pytest -q`.
6. Si cambias dependencias, modelos, migraciones, schemas, rutas o reglas, **edita este `AGENTS.md` en el mismo cambio**.
7. Web Push: todo envío va envuelto en `try/except` (o `app/services/push.py` captura internamente) para no romper la transacción principal; sin llaves VAPID se omite silenciosamente.
