# Prospecta

Aplicación web local para descubrir, filtrar, extraer, deduplicar y organizar perfiles profesionales usando **Apify** (`b2bsearch/people-database-search`) como proveedor de datos, **PostgreSQL local** (pgAdmin / psql) como base de datos y **OpenRouter + DeepSeek 4.1** para priorizar comercialmente los perfiles (seguro de vida).

- Backend: Python 3.10+ / FastAPI + psycopg 3.
- Frontend: HTML + CSS + JavaScript sin build ni dependencias (servido por FastAPI).
- Base de datos: PostgreSQL local (probado con PostgreSQL 17 en `localhost:5432`).
- Exportación: CSV (UTF-8 con BOM) y Excel (`.xlsx`).

## 1. Base de datos local

La instancia local de PostgreSQL 17 (servicio `postgresql-x64-17`, puerto `5432`) ya tiene creadas:

- Rol: `prospecta` (dueño de las bases, sin privilegios de superusuario).
- Base de datos de la app: `prospecta`.
- Base de datos de pruebas: `prospecta_test`.
- Tablas: `profiles`, `searches`, `search_datasets`, `ai_analyses` (`db/schema.sql`).
- La contraseña generada para el rol `prospecta` está en `.env` (`DATABASE_URL` y `TEST_DATABASE_URL`), ignorado por git.

Puedes abrir pgAdmin → servidor local `PostgreSQL 17` → Databases → `prospecta` para ver las tablas y datos. La app no usa Supabase ni otro servicio externo de base de datos.

Para recrear la base en otra máquina:

```sql
CREATE ROLE prospecta LOGIN PASSWORD 'tu_password';
CREATE DATABASE prospecta OWNER prospecta;
CREATE DATABASE prospecta_test OWNER prospecta;
```

Luego copia `.env.example` a `.env`, ajusta `DATABASE_URL` / `TEST_DATABASE_URL` y ejecuta `db/schema.sql` sobre cada base (Query Tool de pgAdmin o `psql -f db/schema.sql`).

## 2. Instalación y ejecución

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

Abre http://127.0.0.1:8000

Completa en `.env`:

- `APIFY_API_TOKEN`: token de https://console.apify.com/settings/integrations
- `OPENROUTER_API_KEY`: API key de https://openrouter.ai/keys

Pruebas:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Las pruebas de repositorio/API usan `TEST_DATABASE_URL` (base `prospecta_test`) y se omiten si no hay PostgreSQL disponible. Suite actual: 77 pruebas.

### Login de acceso

La app pide usuario y contraseña antes de mostrar cualquier pantalla o API. La sesión se guarda en una cookie firmada con HMAC (`HttpOnly`, `SameSite=Lax`, 24 h por defecto); tras 5 intentos fallidos desde la misma IP se bloquea temporalmente el login. El endpoint `/healthz` y los archivos estáticos quedan públicos para el healthcheck y la pantalla de login; todo lo demás (incluido `/api/*`, exportaciones y criterios IA) requiere sesión. El botón **Salir** está arriba a la derecha.

Para quitar el login más adelante: borra `app/auth.py`, las rutas `/login` y `/api/auth/*` y el middleware `auth_middleware` en `app/main.py`, `static/login.html`, el botón `#logoutBtn` en `static/index.html`/`static/app.js`, y las variables `APP_*`/`AUTH_*`.

## 3. Variables de entorno

| Variable | Descripción |
|---|---|
| `APIFY_API_TOKEN` | Token de Apify (solo backend). |
| `APIFY_PROFILE_PRICE_PER_1000` | Tarifa de referencia USD/1.000 perfiles para la estimación previa (por defecto `6.0`, tier `profile`). El costo real se toma de Apify. |
| `DATABASE_URL` | Cadena de conexión PostgreSQL (`postgresql://prospecta:password@127.0.0.1:5432/prospecta`). |
| `TEST_DATABASE_URL` | Base de datos para pruebas de integración (`prospecta_test`). |
| `DEFAULT_EXECUTION_MODE` | `run` (ejecución estándar, recomendada) o `instant` (Instant API). |
| `APIFY_RUN_TIMEOUT_SECONDS` | Tiempo máximo de espera de una ejecución estándar (por defecto `900`). |
| `APP_USERNAME` | Usuario del login de la app (por defecto `admin`). |
| `APP_PASSWORD` | Contraseña del login. Si está vacía, el login se desactiva (solo desarrollo local). En Docker es obligatoria. |
| `AUTH_SECRET` | Clave aleatoria para firmar la cookie de sesión. |
| `AUTH_SESSION_HOURS` | Duración de la sesión en horas (por defecto `24`). |
| `OPENROUTER_API_KEY` | API key de OpenRouter para el análisis con IA. |
| `OPENROUTER_MODEL` | Modelo de IA (por defecto `deepseek/deepseek-v4.1-flash`). |
| `OPENROUTER_BASE_URL` | URL base de OpenRouter (`https://openrouter.ai/api/v1`). |
| `AI_PROMPT_PATH` | Ruta del prompt editable (por defecto `prompts/life_insurance.md`). |
| `AI_BATCH_SIZE` | Perfiles por llamada a la IA (por defecto `5`). |
| `AI_MAX_PROFILES_PER_RUN` | Tope de perfiles por job de análisis (por defecto `100`). |
| `AI_MAX_OUTPUT_TOKENS` | Tope de tokens de salida por lote (por defecto `2400`). |
| `AI_MAX_PROFILE_CHARS` | Máximo de caracteres de contexto por perfil enviado a la IA (por defecto `12000`). |
| `OPENROUTER_INPUT_PRICE_PER_1M` / `OPENROUTER_OUTPUT_PRICE_PER_1M` | Precios de referencia USD/1M tokens para la estimación previa; el costo real se toma de `usage.cost` si OpenRouter lo devuelve. |
| `HOST` / `PORT` | Por defecto `127.0.0.1:8000`. |

## 4. Estructura

```
app/
  main.py              FastAPI: rutas, validación, exportación, static
  config.py            Variables de entorno y límites
  filters.py           Filtros, validación y mapeo al input oficial del Actor
  apify_client.py      Instant API (POST Bearer), ejecuciones estándar, datasets y cuenta
  openrouter_client.py Cliente OpenRouter (chat completions, JSON, costo real por usage)
  ai_service.py        Prompt, contexto de perfil, lotes, parseo, jobs y costo de IA
  internal_prompt.md   Instrucciones internas y formato JSON (no editable desde la app)
  normalizer.py        Normalización flexible de filas de Apify (sin inventar campos)
  repository.py        Acceso a PostgreSQL con psycopg (perfiles, búsquedas, datasets, IA, stats)
  service.py           Orquestación de búsquedas: estimación, count, dedupe y costos
  exporter.py          CSV y Excel
  errors.py            Errores de aplicación con códigos HTTP
prompts/
  evaluation_criteria.md  Criterios editables de negocio (lo que se edita en la app)

static/                index.html, styles.css, app.js
db/schema.sql          Tablas profiles, searches, search_datasets, ai_analyses e índices
tests/                 Pruebas unitarias, de API, de IA y de integración con PostgreSQL
logs/app.log           Log rotativo de ejecuciones y errores (se crea al iniciar)
```

## 5. Búsqueda y filtros

El formulario convierte las selecciones (varios valores por filtro) al input oficial del Actor:

- **Rol:** `titleKeywords` (hasta 10), `titleMatch` (`automática`, `word`, `substring`), `seniority` (cxo, vp, director, manager, founder, owner, head, partner, senior, entry, intern, other), `departments`.
- **Titular:** `headlineKeywords`, `headlineAlsoKeywords`, `excludeHeadlineKeywords`.
- **Ubicación:** `countries` (códigos ISO, hasta 60), `countryGroups` (eu, eea, dach, nordics, baltics, benelux, cee, cis, post_soviet, mena, gcc, latam), `excludeCountries`, `localityKeywords`.
- **Empresa e industria:** `employerIndustries`, `companyDomains`, `excludeCompanyDomains`, `employeeCountMin/Max`, `includeUnknownEmployerSize`, `employerHqCountries`, `maxPerCompany`.
- **Trayectoria:** `careerStartYearMin/Max`, `currentRoleStartedAfterYear/BeforeYear/AfterDate`, `schools`, `excludeTitleKeywords`, `pastEmployerDomains`, `leftPastEmployerAfterYear/BeforeYear`, `stillThereCounts`.
- **Avanzados:** `mustHave` (`email`, `personalEmail`, `workEmail`), `connectionsMin/Max`, `activeAfter`, `updatedAfter`, `pastTitleKeywords`, `pastEmployerCountries`, `sampleSeed`, `excludeLowSignal`, `requireCurrentPosition`, `onlyBetweenJobs`.

Toda búsqueda de personas envía siempre:

```json
{
  "mode": "people",
  "profileDetail": "profile",
  "compact": false,
  "maxResults": "<cantidad solicitada>"
}
```

Dentro de un mismo campo los valores son OR; entre campos distintos son AND (excepto `headlineAlsoKeywords`, que exige todas sus palabras). Una búsqueda = una ejecución estándar (o una petición Instant API); agregar más filtros no multiplica ejecuciones ni costo.

La interfaz está pensada para el cliente final: muestra solo los filtros principales (Cargo, Ciudad/región, Seniority, Industria, Empresa), esconde el resto en **“Más filtros”** y **fija Colombia siempre** (`countries: ["co"]`) sin mostrar selector de país. La ejecución es siempre estándar y automática: no se muestra selector de método, créditos, costos, previews JSON ni enlaces técnicos.

## 6. Apify: Instant API vs ejecución estándar

### Ejecución estándar (`run`, recomendada por defecto)

- `POST https://api.apify.com/v2/acts/b2bsearch~people-database-search/runs` con `Authorization: Bearer`.
- Espera el estado de la ejecución, lee el dataset (`/v2/datasets/{id}/items`) y el costo real.
- Guarda el `dataset_id` en `search_datasets` y en `searches.apify_dataset_id`.
- En búsquedas siguientes envía `excludeDatasets` (hasta 1.000 dataset IDs) y `excludePersonIds` (hasta 10.000 `person_id` locales).
- Apify actualiza `chargedEventCounts` / `usageTotalUsd` con unos segundos de retraso tras `SUCCEEDED`: la app espera brevemente la liquidación antes de guardar el costo. En **Historial → Actualizar costos** se puede resincronizar el costo real de ejecuciones anteriores.

### Instant API (`instant`, máx. 25 perfiles)

- `POST https://b2bsearch--people-database-search.apify.actor/` con `Authorization: Bearer` y el mismo JSON.
- Lee `items` y `summary` (incluido `summary.costUsd`).
- No admite `excludeDatasets`: usa `excludePersonIds` locales y la deduplicación local.
- Reintenta de forma segura ante `429`/`503` respetando `Retry-After` (máx. 3 intentos), timeout 300 s.

La app no hace bucles para completar una cantidad: si Apify devuelve menos perfiles nuevos, se informa y se detiene.

## 7. Deduplicación en dos niveles (sin LLM)

1. **En origen:** `excludeDatasets` + `excludePersonIds`.
2. **Local antes de guardar:** se consultan `person_id` y `profile_url` en PostgreSQL, se descartan duplicados del lote y `INSERT ... ON CONFLICT DO NOTHING RETURNING id` evita insertar dos veces a la misma persona. Los perfiles existentes no se reinsertan ni se reenriquecen.

Las filas que no son personas (notas del Actor) no se guardan como perfiles: se cuentan como notas en `searches.summary`.

## 8. Base de datos

`db/schema.sql` crea:

- `profiles`: `person_id` único, `profile_url` único, `full_name`, `headline`, `about`, `job_title`, `company_name`, `company_domain`, `location`, `country_code`, `experience` JSONB, `education` JSONB, `skills` JSONB, `connections`, `source_updated_at`, `raw` JSONB (respuesta original completa de Apify), `search_id`, `created_at`, `updated_at`.
- `searches`: `filters`, `actor_input`, `requested_count`, `returned_count`, `delivered_count`, `skipped_count`, `estimated_cost_usd`, `cost_usd`, `status`, `execution_mode`, `apify_run_id`, `apify_dataset_id`, `error`, `summary`, `created_at`, `completed_at`.
- `search_datasets`: `search_id`, `dataset_id` único, `created_at`.
- `ai_analyses`: evaluación IA por perfil (`profile_id` único), estado, probabilidad, banda, contexto, explicación, factores, riesgos, modelo, hash de prompt, tokens, costo y fecha.

La normalización tolera variantes de campos de Apify (p. ej. `experience: [{"work": [...]}]` se aplana a la lista de trabajos) y conserva siempre `raw`.

## 9. Resultados unificados, exportación e historial

La interfaz es una **sola pantalla para el cliente**: arriba los filtros, un botón **Buscar** y debajo la tabla de resultados priorizada por IA. Sin pestañas, sin secciones separadas y sin información técnica.

- **Resultados:** tabla con Perfil (nombre + empresa/ubicación), Cargo, Probabilidad (% y banda) y Por qué la IA eligió ese %; búsqueda por nombre, orden (mayor probabilidad, recientes, nombre), paginación y exportación CSV/Excel del alcance visible.
- **Limpiar lista:** botón que oculta los resultados actuales de la pantalla sin borrar nada de la base de datos (`searches.hidden_at`). Los perfiles siguen guardados y se usan en `excludePersonIds`/`excludeDatasets` y en la deduplicación local; la vista queda vacía (también tras recargar) hasta la siguiente búsqueda, que mostrará solo los clientes nuevos.
- **Alcance de resultados:** la tabla muestra únicamente los perfiles de la **última búsqueda** (o de la búsqueda activa), no los acumulados de búsquedas anteriores. Así, si buscas solo Medellín, ves solo los perfiles nuevos de Medellín. Todos los perfiles siguen guardados en PostgreSQL y la deduplicación usa el historial completo.
- **Búsqueda + IA en un paso:** al pulsar Buscar se ejecuta la búsqueda y, al terminar, la IA analiza automáticamente solo los perfiles nuevos/pendientes de esa búsqueda. El progreso muestra ambas fases en una tarjeta mínima que se oculta al terminar.
- **Detalle del perfil:** al hacer clic en una fila se abre un panel lateral con el análisis IA (probabilidad, contexto, explicación, factores y riesgos), descripción, experiencia, educación, habilidades y enlace “Ver perfil”. No se muestran IDs internos ni JSON técnico.
- **Historial:** botón discreto en la barra superior que abre un panel lateral con fecha, perfiles nuevos y estado de cada búsqueda; el costo aparece como un dato pequeño. Sin enlaces ni etiquetas técnicas.

## 10. Control de costos de Apify

- El backend calcula y registra la estimación y el costo real de cada búsqueda en `searches`; el frontend envía `confirm_estimate: true` automáticamente para no mostrar fricción de costos al cliente final. El costo solo aparece como dato pequeño en el Historial.
- **Consultar cuántos hay** ejecuta el modo `count` por Instant API (sin cargo por fila).
- Después de cada búsqueda se muestra: solicitados, devueltos, nuevos, omitidos, costo estimado y costo real informado por Apify. El estado superior muestra el plan/crédito si la API lo expone.
- Todas las ejecuciones (incluidas fallidas) se registran en `searches` y en `logs/app.log`.

Tarifa real del Actor: `$0.006` por persona nueva con perfil completo (`profileDetail: profile`) + `$0.0002` de inicio del Actor por ejecución. Repetidos y omitidos no se cobran.

## 11. Análisis IA (OpenRouter + DeepSeek 4.1)

La pestaña **Análisis IA** evalúa cada perfil guardado y devuelve un entero **0–100** con la probabilidad de que la persona acepte y pueda pagar un seguro de vida, más el contexto del perfil y la explicación para que no tengas que leer LinkedIn.

### Prompt externo editable

- **Criterios externos editables (cuestionario):** la app muestra el botón **Editar criterios de IA** con preguntas sencillas (qué valorar más, mejores cargos, empresas preferidas, qué resta probabilidad, factores prioritarios, nivel de exigencia y notas extra). Las respuestas se guardan en `prompts/criteria_answers.json` (`AI_CRITERIA_PATH`) y la app genera automáticamente `prompts/evaluation_criteria.md` (`AI_PROMPT_PATH`) en lenguaje natural; el usuario no escribe prompts ni ve JSON.
- **Prompt interno técnico:** archivo `app/internal_prompt.md` con el formato JSON, validaciones y reglas de salida; no se muestra ni se edita desde la app y se combina automáticamente con los criterios externos.
- Se relee en cada análisis: puedes editar rol, rúbrica, pesos, calibración o formato sin tocar código. El prompt actual evalúa capacidad económica (cargo, seniority, tamaño/industria de empresa, ingresos inferidos), estabilidad, etapa profesional, señales de apertura y riesgos, sin inferir datos sensibles.
- Se guarda el hash SHA-256 del prompt en cada análisis. Si cambias el prompt, los perfiles con el hash anterior quedan **pendientes** y se reanalizan al pulsar el botón (se indica “por cambio de prompt”).

### Salida validada

La IA debe responder solo JSON:

```json
{
  "analyses": [
    {
      "person_id": "P-001",
      "probability": 78,
      "profile_brief": "Contexto breve de quién es profesionalmente.",
      "reason": "Por qué tiene esa probabilidad de aceptar y pagar el seguro.",
      "factors": [{"label": "Cargo y seniority", "impact": "positive", "detail": "..."}],
      "risk_flags": ["Incertidumbre o riesgo"]
    }
  ]
}
```

El backend valida `person_id`, probabilidad 0–100, impactos (`positive`/`neutral`/`negative`), factores y riesgos antes de guardar. Bandas: **alta** ≥75, **media** 45–74, **baja** <45.

### Costo controlado y caché

- Solo se analizan perfiles pendientes (sin análisis, fallidos o con prompt anterior). Nunca se reenvía un perfil ya analizado con el mismo prompt salvo reanálisis manual.
- Los perfiles se envían en **lotes de 5** (`AI_BATCH_SIZE`) para amortizar el prompt de sistema; cada perfil incluye su contexto profesional acotado (`AI_MAX_PROFILE_CHARS`, por defecto 12.000): titular, about, cargo, empresa (industria, tamaño, descripción), ubicación, seniority, experiencia aplanada, educación, habilidades, certificaciones, conexiones, inicio profesional e ingresos inferidos. Se excluyen campos ruidosos o innecesarios (contactos, grupos, artículos, patentes, etc.).
- Antes de ejecutar se muestra el **costo estimado** y se pide confirmación; tope `AI_MAX_PROFILES_PER_RUN` (100) por job con aviso de los que quedan para el siguiente.
- Se guarda el costo real de OpenRouter (`usage.cost`) o se calcula con `OPENROUTER_INPUT_PRICE_PER_1M` / `OPENROUTER_OUTPUT_PRICE_PER_1M`, repartido entre los perfiles del lote; se muestra el costo acumulado de IA.
- Si la IA omite algún `person_id` o devuelve JSON inválido se reintenta **una sola vez** solo con los faltantes; si persiste, ese perfil queda como `failed` con su error y pendiente para reintento. Errores de API (401/402) abortan el job para no seguir gastando. Solo hay un job activo a la vez.
- Referencia: con el modelo `deepseek/deepseek-v4.1-flash`, 10 perfiles en 2 lotes cuestan aproximadamente **$0.004** (estimación, según contexto real de cada perfil).

### Interfaz

- Todo está integrado en la pantalla única de búsqueda: los resultados se ordenan por probabilidad descendente y muestran **Perfil**, **Cargo**, **Probabilidad** (% + banda) y **Por qué la IA eligió ese %**.
- Al buscar, la IA se ejecuta automáticamente sobre los perfiles nuevos/pendientes de esa búsqueda (lotes de 5, progreso mínimo sin costos ni tecnicismos).
- Si quedan perfiles pendientes en la búsqueda visible, aparece un enlace **Analizar N con IA** encima de la tabla que analiza solo esos perfiles.
- En el detalle de un perfil se ve el análisis completo (contexto, explicación, factores y riesgos) y, si no tiene análisis, el botón **Analizar con IA** para ese perfil.

## 12. Endpoints principales

| Método | Ruta | Uso |
|---|---|---|
| GET | `/api/status` | Estado de Apify/PostgreSQL, plan/crédito y configuración. |
| POST | `/api/estimate` | Estimación de costo, advertencias, errores y preview del input. |
| POST | `/api/apify/count` | Conteo previo vía modo `count` (Instant API). |
| POST | `/api/searches` | Crea y ejecuta una búsqueda (exige `confirm_estimate: true`). |
| GET | `/api/searches/{id}` | Estado/resultado de una búsqueda. |
| GET | `/api/profiles` | Listado paginado con filtros y orden. |
| GET | `/api/results` | Resultados unificados: perfiles + análisis IA, ordenados por probabilidad. |
| GET | `/api/profiles/{id}` | Detalle con `raw` y `ai_analysis`. |
| GET | `/api/export?format=csv\|xlsx` | Exportación con filtros. |
| GET | `/api/history` | Historial de búsquedas + estadísticas. |
| POST | `/api/history/sync-costs` | Relee el costo real de Apify de ejecuciones anteriores. |
| GET | `/api/stats` | Totales para la interfaz. |
| GET | `/api/ai/status` | Modelo, prompt, pendientes, estimado y costo IA acumulado. |
| GET | `/api/ai/criteria` | Devuelve las preguntas del cuestionario y las respuestas actuales. |
| PUT | `/api/ai/criteria` | Guarda las respuestas y regenera el prompt de evaluación. |
| GET | `/api/ai/prompt` | Devuelve el contenido actual del prompt de IA (uso interno/compatibilidad). |
| PUT | `/api/ai/prompt` | Guarda cambios del prompt (cambia el hash y deja pendientes los perfiles anteriores). |
| POST | `/api/ai/analyze` | Inicia análisis de pendientes o de `profile_ids` concretos (`force`, `limit`). |
| GET | `/api/ai/jobs/{id}` | Progreso y costo del job de IA. |
| GET | `/api/ai/analyses` | Perfiles analizados (`q`, `band`, paginación, orden por probabilidad). |

## 13. Consideraciones

- **Privacidad y condiciones de uso:** los datos provienen de la base de perfiles públicos del Actor. Úsalos conforme a las condiciones de Apify y las leyes de protección de datos aplicables. La deduplicación es SQL determinista; solo la capa de análisis IA usa OpenRouter/DeepSeek con el contexto profesional del perfil.
- **La probabilidad de IA es una estimación comercial** de propensión/capacidad de pago basada en el perfil público; no es una evaluación actuarial, médica ni una garantía de aceptación. Úsala como apoyo para priorizar contactos.
- **Plan gratuito de Apify:** el Actor limita las ejecuciones por API del plan gratuito (25 resultados por ejecución, 500 filas al mes). Para listas de 30 o más, usa un plan de pago o Instant API en tandas de máximo 25.
- **Costos:** la tarifa de `profileDetail: profile` puede variar según el plan de Apify. La estimación usa `APIFY_PROFILE_PRICE_PER_1000` como referencia; tras la búsqueda se guarda el costo real informado por Apify.

## 14. Despliegue con Docker / AWS EC2

El proyecto incluye `Dockerfile`, `docker-compose.yml`, `.env.docker.example`, `scripts/init_db.py` y scripts de despliegue en `deploy/`. Docker Compose crea automáticamente la app, PostgreSQL 17, la base `prospecta`, el esquema y los volúmenes persistentes (`pgdata`, `prompts`, `logs`).

Desde Windows, con una EC2 Ubuntu 24.04 creada (puertos 22 y 80 abiertos en el Security Group) y los tokens en tu `.env` local:

```powershell
.\deploy\deploy-to-ec2.ps1 -Ec2Host "IP_O_DNS_DE_LA_EC2" -KeyPath "C:\ruta\llave.pem" -User ubuntu
```

El script instala Docker, sube el proyecto a `/opt/prospecta`, genera la contraseña de PostgreSQL, construye la imagen y levanta todo. Guía completa (EC2 por consola o AWS CLI, despliegue manual, backups, actualizaciones y HTTPS): [`deploy/AWS_DEPLOY.md`](deploy/AWS_DEPLOY.md).
