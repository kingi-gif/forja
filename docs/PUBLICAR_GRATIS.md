# Cómo funciona Forja sin servidores propios

Forja no necesita rentar ni mantener un servidor dedicado. Se apoya en tres ideas:

1. **Local-first**: la tienda y las apps funcionan en el equipo del usuario con SQLite/JSON; lo esencial no depende de internet.
2. **Sitio estático + CDN gratis**: el catálogo se exporta como JSON y la interfaz es una PWA que se sirve desde Cloudflare Pages, GitHub Pages o Netlify.
3. **Servicios gratuitos solo para lo dinámico**: subidas, análisis, reseñas y pagos usan funciones serverless (Cloudflare Workers), GitHub Actions y pasarelas externas (Mercado Pago/Clip/Ko-fi/Gumroad). Nada de VPS ni servidores que administrar.

## 1. Qué corre hoy en local (ya funciona)

`bin/forja start` levanta un servidor Python solo en `127.0.0.1:8796` para tu uso local:

- Catálogo de las 10 apps oficiales + apps de comunidad.
- **Mi sistema**: lee apps locales (`.desktop` en Linux, menú Inicio en Windows, `/Applications` en macOS) y Flatpak instaladas.
- **Flatpak / Flathub**: búsqueda sobre `flatpak remote-ls` con caché local de 24 h; sin API de pago.
- **Instalar / desinstalar**: Flatpak/Flathub (Linux), winget/Microsoft Store (Windows), Homebrew Cask (macOS). Solo desde peticiones locales, IDs validados, sin shell y con bloqueo anti-juegos.
- **Publicar app**: formulario local, paquete máximo 25 MB, análisis estático sin ejecutar el archivo (SHA-256, ZIP/TAR, patrones de riesgo, límites anti-bomba zip, ClamAV opcional).
- **Comisión** solo si el desarrollador decide lucrar: apps gratis 0 %; apps de pago inician en 5 % y bajan 1 % por cada app publicada hasta 0.5 % mínimo.
- **Modo desarrollador** con estadísticas, reseñas/estrellas y logros.
- **Exportar catálogo**: `bin/forja export` genera `apps.json`, `pack.json`, `meta.json` y `catalog.json` listos para subir a un CDN.

## 2. Cómo se publica en internet sin servidor propio

### Piezas

| Pieza | Dónde vive | Costo inicial |
| --- | --- | --- |
| Interfaz PWA (`forja/static`) | Cloudflare Pages / GitHub Pages / Netlify | $0 |
| Catálogo (`catalog.json`, `apps.json`, `pack.json`, `meta.json`) | Mismo hosting estático o Cloudflare R2 | $0 |
| Paquetes de apps (`.zip`, `.AppImage`, `.exe`, etc.) | GitHub Releases (repos públicos) o Cloudflare R2 (10 GB gratis) | $0 |
| Subidas y análisis de nuevas apps | Cloudflare Worker + GitHub Actions (contenedor aislado) | $0 en planes gratis |
| Reseñas y estadísticas globales | Cloudflare Worker + D1 (SQLite serverless) **o** GitHub Discussions | $0 |
| Pagos | Links de pago de Mercado Pago / Clip / Ko-fi / Gumroad | Comisión de la pasarela, sin mensualidad |
| Licencias | Archivo de licencia firmado que la app valida **offline** con clave pública | $0 |
| Dominio (opcional) | Registrador | ~$150–350 MXN/año; al inicio puedes usar `*.pages.dev` o `*.github.io` |

**No hay servidor que rentar, parchear ni vigilar.** Todo lo pesado son archivos estáticos y funciones pequeñas con límite gratuito.

### Flujo de catálogo y actualizaciones

1. En tu equipo publicas cambios con `bin/forja export` (o un script CI que haga lo mismo).
2. Un commit/push a GitHub (o subida a R2) actualiza `catalog.json`.
3. El CDN lo sirve con caché corta; la PWA lo vuelve a pedir cada pocos minutos y compara versiones.
4. Para apps oficiales, `_sync_official_apps` lee la versión real de cada proyecto y actualiza la ficha; en internet, el mismo script se ejecuta en GitHub Actions antes de publicar el catálogo.
5. Cuando cambia una versión, la PWA muestra “Actualización disponible” y descarga el paquete nuevo desde la URL de Releases/R2. El service worker nunca cachea `/api/` ni los paquetes.

### Flujo de subida segura de apps nuevas (mías o de terceros)

**En local (ya implementado):**

1. El desarrollador llena “Publicar app” y adjunta el paquete (≤ 25 MB).
2. Se valida el cuerpo JSON, el tamaño, el base64 y los campos (nombre, desarrollador, categoría, plataformas, precio).
3. `forja/scanner.py` analiza **sin ejecutar**:
   - SHA-256 del paquete.
   - Inspección ZIP/TAR sin extraer: rutas `../`, rutas absolutas, enlaces simbólicos, más de 2000 archivos o posible bomba (>300 MB declarados).
   - Patrones de riesgo alto/medio (mineros, `rm -rf /`, descarga+ejecución, persistencia, keyloggers, ofuscación, red/ejecución de comandos).
   - ClamAV (`clamscan`) si está instalado.
4. Resultado: **limpio** → se publica; **revisar** → queda en `en_revision` para revisión humana; **bloqueado** → `rechazada`.
5. El paquete limpio se guarda en `data/uploads/` con su hash; todo queda registrado en SQLite (`submissions`, `apps`).
6. Solo peticiones locales pueden escribir (`POST` desde fuera responde 403); las escrituras desde la red están deshabilitadas.

**En internet sin servidor propio:**

1. La PWA sube el paquete directo a un bucket (R2) mediante una URL firmada que genera un Worker (sesión temporal, ≤ 25 MB, extensión/Content-Type validados, rate limit por IP y token).
2. Al terminar la subida, el Worker dispara un `repository_dispatch` de GitHub Actions.
3. GitHub Actions baja el archivo a un **contenedor efímero aislado** (sin red salvo la descarga, sin privilegios), ejecuta `python -m forja.scanner` y firma el resultado.
4. Si el análisis es **limpio**: se abre/actualiza automáticamente el catálogo (`catalog.json`) y el paquete pasa a Releases/R2; si es **revisar**: queda en cola para revisión humana (tú o mantenedores); si es **bloqueado**: se borra del bucket y se rechaza.
5. El binario nunca se ejecuta en el equipo del comprador ni en el Worker; el comprador solo descarga desde el CDN y su sistema verifica el hash/firma.
6. Apps oficiales tuyas: se añaden a `OFFICIAL_APPS` en `forja/service.py`, el paquete se sube a Releases y el catálogo se regenera con `bin/forja export`. También puedes automatizar `edith-capabilities-sync` para que Edith → En desarrollo las muestre con logo.

### Flujo de compra y licencia sin servidor de licencias

- **Opción simple (empezar hoy)**: link de pago de Mercado Pago/Clip/Ko-fi/Gumroad; al pagar, la pasarela entrega el enlace de descarga o un código.
- **Licencia offline (recomendado a escala)**: un Worker (o incluso un script local) genera un archivo `licencia.json` con `{app, email_hash, fecha, plan}` firmado con **Ed25519** (clave privada solo en tu poder). La app lleva la clave pública y lo verifica sin internet.
- El Pack Esencial se vende como una licencia que desbloquea las 7 apps incluidas; el Modo Empresa de Finanzas Visuales es una licencia/DLC aparte ($79 sugerido).
- Reembolsos y soporte se manejan por correo/canales oficiales; no hace falta backend.

### Flujo de reseñas y modo desarrollador

- En local las reseñas, el rating y los logros viven en `data/forja.db`.
- En internet, las reseñas se envían a un Worker que escribe en **D1** (SQLite serverless gratuito) o, si prefieres cero cuentas extra, a **GitHub Discussions** mediante la API de GitHub. Límite por IP, validación de 1–5 estrellas y 500 caracteres, y moderación por reportes.
- El “Modo desarrollador” calcula comisión efectiva, estadísticas y logros a partir del catálogo y las reseñas; en internet el Worker devuelve el mismo JSON que ya usa `/api/developer`.

### Instalación en cada plataforma sin servidor

- **Linux/Windows/macOS**: Forja se instala como PWA desde el navegador; en escritorio, la versión local (o una app contenedora Tauri/WebView2) llama a Flatpak/winget/brew. En navegador puro solo se muestran enlaces de tienda.
- **Android/iOS**: la PWA funciona como catálogo; los botones abren Play Store/App Store o el enlace web de la app (los navegadores móviles no pueden listar ni instalar apps nativas por seguridad).
- **Tus apps**: se empaquetan como AppImage/tarball/PWA para Linux, instalador Windows, `.dmg` para macOS y PWA/nativo para móvil; se publican como GitHub Releases y se enlazan desde el catálogo.

## 3. Qué necesitas crear (todo gratis para arrancar)

1. Cuenta de GitHub (repos públicos: Releases y Actions gratis).
2. Cuenta de Cloudflare (Pages, R2 10 GB, Workers 100,000 peticiones/día, D1 básico gratis) **o** solo GitHub Pages si quieres lo mínimo.
3. Cuenta de Mercado Pago / Clip / Ko-fi cuando quieras cobrar.
4. Opcional: dominio propio.

Con eso, el costo mensual de infraestructura puede ser **$0 MXN** hasta que el volumen supere los planes gratuitos. No hay servidor dedicado, base de datos que administrar ni sistema operativo que actualizar.

## 4. Límites y buenas prácticas

- El análisis estático no garantiza ausencia total de malware: en producción conviene firma de paquetes, revisión humana de binarios y sandbox para ejecutarlos si hiciera falta.
- Los planes gratuitos tienen límites (ancho de banda de Pages, 10 GB en R2, minutos de Actions); si crece el tráfico se paga solo el excedente barato de CDN/R2, sin migrar de arquitectura.
- Nunca se piden tarjeta/CVV/contraseñas dentro de las apps; los pagos ocurren en la pasarela.
- En móvil el navegador no permite listar apps instaladas ni instalar apps nativas: Forja funciona como PWA/catálogo y abre enlaces de tienda.
- Mantén respaldos del `forja.db` local y del catálogo JSON; con `bin/forja export` puedes reconstruir el sitio estático cuando quieras.


## 5. Cuentas por correo (multi-dispositivo) sin servidor

La identidad del usuario es su **correo** (Gmail u otro). En local Forja lo maneja con registro/inicio de sesión por correo y contraseña propia (`/api/account/register`, `/api/account/login`, `/api/account/password`; contraseña cifrada con PBKDF2-SHA256) y devuelve un token; la biblioteca, lista de deseos, compras, licencias y comprobantes viven en SQLite.

Para internet, sin servidor propio:

1. **Cloudflare Worker + D1** (SQLite serverless gratis): tabla `accounts(email, token, created_at)`, `library`, `purchases`, `email_outbox`. El Worker expone las mismas rutas que Forja local (`/api/account`, `/api/account/me`, `/api/account/purchase`).
2. **Magic link**: al escribir el correo, el Worker genera un enlace de un solo uso (vence en 15 min) y lo envía con **Resend** (3,000 correos/mes gratis) o **Brevo** (300/día) usando tu Gmail como `reply_to` y remitente verificado. Al abrirlo, el token de dispositivo queda guardado en `localStorage`; al entrar en otra laptop/celular con el mismo correo, se recuperan compras, licencias, deseos y recomendaciones.
3. **Sin cuenta obligatoria para navegar**: solo se pide correo al comprar o guardar deseos.
4. Alternativa sin D1: **Firebase Auth** (plan Spark gratis) para el login por correo y una hoja de cálculo/JSON en R2 para entitlements; o **Supabase** free. D1 es lo más simple porque ya usas SQL.
5. En móvil/otro dispositivo: la PWA guarda el token y sincroniza al abrir.

## 6. Pagos: que las compras y comisiones lleguen a ti y el recibo al Gmail del comprador

Sin servidores propios, el dinero nunca pasa por un servidor tuyo: lo cobra una pasarela y te lo deposita a ti.

### Dos modelos para recibir compras y comisiones

- **Modelo A — Merchant of Record (recomendado para empezar, funciona con Mercado Pago/Clip/Ko-fi/Gumroad):** tú eres el vendedor; el comprador paga con link/Checkout Pro a **tu cuenta**. Recibes el 100 % (menos la comisión de la pasarela, ~3–4 %). El backend anota `amount_cents`, `fee_cents` (comisión Forja según el desarrollador) y `payout_cents`; cada mes pagas a cada desarrollador su `payout` acumulado (SPEI/transferencia) o lo automatizas con una transferencia programada. Para apps propias, todo queda en tu cuenta.
- **Modelo B — Split payments (automático):** **Stripe Connect** (destination charges / application fee) o **Mercado Pago Marketplace** dividen el pago: la comisión de Forja (`application_fee`) cae directo a tu saldo y el resto al desarrollador conectado. Requiere cuenta de plataforma y onboarding de cada desarrollador, pero ya no haces pagos manuales.
- El trigger de compra puede ser un botón "Pagar" que abre el link de pago con `external_reference = compra_uuid`; el comprador paga en la pasarela; la pasarela llama a tu webhook.

### Recibo automático al Gmail del comprador

Dos opciones sin servidor (ambas gratuitas):

1. **Google Apps Script (cero infraestructura, sale directo de tu Gmail):**
   - Crea un Apps Script con una función `doPost(e)` publicada como Web App (acceso "cualquiera").
   - El webhook de la pasarela (Mercado Pago IPN o Stripe webhook) se configura para llamar a esa URL; el script verifica el pago consultando la API de la pasarela con tu token, arma el HTML del comprobante (app, importe, referencia, licencia) y llama `MailApp.sendEmail({to: comprador, subject: "Tu compra en Forja — …", htmlBody: ...})`.
   - Gmail gratuito permite ~100 correos/día (Workspace 1,500/día); si crece, se cambia a Resend sin tocar la app. `replyTo` y el remitente son tu Gmail.
2. **Cloudflare Worker + Resend/Brevo:** el Worker recibe el webhook (valida firma), registra la compra en D1, genera el HTML del comprobante y llama a la API de Resend/Brevo (3,000/mes gratis) con `from: "Forja <ventas@tudominio>"`, `reply_to: tu@gmail.com`. El comprador recibe el correo con su comprobante y licencia.

Además, en ambos casos la pasarela envía su propio recibo. La licencia puede ir firmada con **Ed25519** para que la app la valide offline. El webhook debe ser idempotente (guardar `reference`/`payment_id` para no duplicar correos).

### Estado actual local

- `/api/account/purchase` simula la compra: calcula importe final (con descuento activo), comisión y payout; crea la licencia `FORJA-…`; guarda la compra y el recibo; encola el correo en `email_outbox` (bandeja simulada visible en «Mi cuenta»).
- **Pagos reales implementados** en `forja/payments.py`: adaptadores `StripeAdapter` y `MercadoPagoAdapter` que leen las claves solo de variables de entorno (`STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `MERCADOPAGO_ACCESS_TOKEN`, `MERCADOPAGO_WEBHOOK_SECRET`); nunca se escriben en disco, ni en la base de datos, ni se devuelven por la API. `POST /api/payments/checkout` crea la orden con comisión Forja (`fee_cents`/`payout_cents`) y la sesión/preferencia real; los webhooks `POST /api/payments/webhook/stripe|mercadopago` validan firma (y en Mercado Pago consultan el pago autenticado), son idempotentes por `event_id`, verifican monto/moneda, generan licencia/biblioteca y envían el recibo automático por Gmail (`GmailAdapter`, `GMAIL_USER` + `GMAIL_APP_PASSWORD`). Si Gmail no está configurado, el recibo queda encolado en `email_outbox` (`local-demo`). `GET /api/payments/status` muestra solo si cada proveedor está configurado, sin exponer claves; `GET /api/payments/order?token=…&reference=…` consulta el estado de una orden.
- `/api/account` y `/api/account/me` gestionan la sesión por correo; `/api/account/wishlist` la lista de deseos.

## 7. Funciones tipo Steam sin servidor dedicado

- **Inicio automático**: hero con la app destacada (calculada por estrellas, reseñas, ventas, ofertas y bonus oficial), rieles de «Mejor valoradas», «En oferta» y «Recomendadas para ti» (personalizadas con tu biblioteca/deseos). Máximo 3 destacadas, 6 mejor valoradas, 4 ofertas y 4 recomendaciones para no llenar la pantalla.
- **Fichas personalizables por el desarrollador**: banner, color de acento, etiquetas, capturas, video, descripción, precio y descuento con fecha de fin. El panel sugiere descuentos (30 % si no tiene ventas ni reseñas, 20 % si tiene reseñas sin ventas, 15 % si está bien valorada, 25 % si necesita conversión) y se aplican con un clic.
- **Compras, biblioteca, deseos, comprobantes y licencias** ligados al correo; estadísticas de ventas, ingresos, comisión y payout en el modo desarrollador; logros y reseñas con estrellas.
- **Instalación/actualización**: Forja detecta e instala apps del sistema vía Flatpak/Flathub, winget/Microsoft Store o Homebrew Cask; las apps oficiales sincronizan su versión desde su proyecto; la PWA se actualiza sola con service worker versionado.
- **Otras ideas de Steam que se pueden añadir sin servidor**: noticias/novedades por app como JSON estático; cloud saves usando el almacenamiento del propio usuario (Google Drive/iCloud) o R2 gratis con login por correo; logros de usuario en D1; capturas y guías en GitHub Discussions; reembolsos desde la pasarela; códigos de regalo firmados offline; "familia" con licencias de varios asientos; perfiles públicos y amigos vía Worker+D1 o GitHub; descuentos por temporada programados con `discount_ends_at`.


## 8. Verificación en 2 pasos y modo desarrollador vinculado a la cuenta

- **2FA local (TOTP)**: `account_2fa_setup` genera una clave Base32 y URL `otpauth://`; `account_2fa_enable` verifica un código de 6 dígitos y entrega 8 códigos de recuperación de un solo uso (guardados como hash SHA-256); el login devuelve un desafío temporal de 10 minutos que se canjea con `account_2fa_verify`; desactivar exige contraseña + código.
- **Sin filtrar ventas ajenas**: `GET /api/developer` exige `token` de una cuenta con `developer_mode=1` y devuelve solo las apps de su `developer_name`; sin token responde 400. El panel ya no tiene buscador por nombre.
- **Dueño**: la cuenta `cavazosluis033@gmail.com` se marca `role=owner`, `developer_mode=1`, `developer_name=LuisTheKing` y ve las 10 apps oficiales.
- **Desarrolladores nuevos**: activan el modo desarrollador en Mi cuenta con un alias único (el nombre `LuisTheKing` está reservado); al publicar, el servidor toma el nombre desde la sesión, no del formulario; al editar también se valida por token.
- **Botón**: el enlace “Modo desarrollador” está oculto en la navegación hasta que la cuenta tenga el modo activado. En internet, el mismo flujo se protege con sesión en Cloudflare Worker/D1 + 2FA TOTP (o passkeys) y nunca se exponen ingresos por nombre.


## 9. Verificación de correo, teléfono y 2FA por SMS

- **Correo**: `POST /api/account/email/send-code` genera un código de 6 dígitos (10 min), guarda su hash y encola el correo en `email_outbox`; `POST /api/account/email/verify` marca `email_verified=1`. En internet el envío real se hace con Gmail/Apps Script o Resend/Brevo.
- **Teléfono**: `POST /api/account/phone/send-code` normaliza el número (`+52…`), guarda `phone` y encola un SMS en `sms_outbox`; `POST /api/account/phone/verify` marca `phone_verified=1`. En internet, el envío real usa Twilio/WhatsApp Cloud API/Vonage (o un Worker que llame a la API del proveedor).
- **2FA**:
  - `totp`: app de autenticación (Google Authenticator/Aegis/1Password) + 8 códigos de recuperación.
  - `sms`: requiere teléfono verificado; `POST /api/account/2fa/send-code {purpose:"enable"|"disable"}` envía un código SMS; `POST /api/account/2fa/enable {method:"sms", code}` activa; el login envía automáticamente un código SMS (`login_sms`) y `POST /api/account/2fa/verify` lo valida.
- En local los códigos se muestran en la UI (modo demo) y quedan en bandejas simuladas; en producción nunca se muestran al cliente: se envían al correo/teléfono real.
- **Multiplataforma**: Forja sigue siendo PWA + escritorio Linux/Windows (`Forja-AppImage`, `.tar.gz`, ZIP portable) y la API es la misma para móvil; la verificación por correo/SMS funciona igual en todos.
