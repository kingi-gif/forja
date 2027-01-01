# Forja

## Descargar desde GitHub

- **Última versión (Releases):** https://github.com/kingi-gif/forja/releases/latest
  - Descarga directa Windows: https://github.com/kingi-gif/forja/releases/latest/download/Forja-0.9.1-windows-x64.exe
  - Linux: `Forja-<versión>-x86_64.AppImage` o `forja-<versión>-linux-x86_64.tar.gz`
  - **Windows (recomendado): `Forja-<versión>-windows-x64.exe`** (incluye Python embebido; doble clic y listo)
  - Windows portable: `forja-<versión>-windows-portable.zip` (requiere Python instalado)
  - Verificación: `SHA256SUMS` y `forja-package.json` en cada release.
- **Código fuente:** https://github.com/kingi-gif/forja

```bash
git clone https://github.com/kingi-gif/forja.git
cd forja && bin/forja start
```

Tienda **local-first** de apps de **LuisTheKing** y desarrolladores independientes. Base funcional para vender apps propias y dejar que otros publiquen las suyas con **comisión solo si decides lucrar** (5 % inicial que baja 1 % por cada app publicada hasta 0.5 % mínimo; apps gratis 0 %).

## Inicio

```bash
cd ~/Proyectos/forja
bin/forja start        # http://127.0.0.1:8796/
bin/forja status
bin/forja stop
bin/forja export       # genera catálogo estático en data/export/ para CDN
```

Datos en `data/forja.db` (SQLite). Acceso en Noctalia como **Forja** y tarjeta con logo en Edith → En desarrollo.

## Qué incluye esta base

- **Catálogo** de apps oficiales y de comunidad con búsqueda, filtros por categoría y plataforma, logos propios, precios y etiquetas.
- **Mi sistema**: detecta apps instaladas de este equipo (Linux `.desktop`, Windows menú Inicio, macOS `/Applications`) y Flatpak instaladas.
- **Flatpak / Flathub**: pestaña de búsqueda sobre el catálogo remoto de Flathub vía `flatpak remote-ls`, con caché local de 24 h y sin API de pago. En este equipo ya se leyeron ~3,480 apps Flatpak y ~64 apps locales.
- **Pack Esencial LuisTheKing**: **KINETA, Cota, Cronos, Encargos, Finanzas Visuales, KanBan ($39) y Gestor de Widgets (gratis)**; **$149 MXN** pago único frente a $285 MXN por separado (ahorras $136 / 47.7 %). Brawlhalla Coach, VozMedia y Escalador Local se venden aparte a propósito.
- **Publicar app**: formulario para desarrolladores; sube un paquete (máx. 25 MB) y la tienda lo analiza automáticamente sin ejecutarlo.
- **Comisión solo si decides lucrar**: apps gratis 0 %; apps de pago inician en **5 %**, cada app publicada baja 1 % (4 apps = 1 %, 5+ = 0.5 % mínimo). Se muestra el cálculo antes de publicar.
- **Modo desarrollador**: panel con apps, comisión efectiva, reseñas/estrellas, logros y siguiente meta.
- **Instalar/desinstalar**: Flatpak/Flathub (Linux), winget/Microsoft Store (Windows), Homebrew Cask (macOS); bloquea juegos/emuladores; comandos validados sin shell y auditoría local.
- **Reseñas con estrellas**: 1–5 estrellas y comentarios por app.
- **Inicio tipo Steam (sin saturar)**: hero con app destacada automática, «Mejor valoradas», «En oferta» y «Recomendadas para ti» (personalizadas con tu biblioteca y deseos).
- **Descarga gratis para el desarrollador**: si la app es tuya (mismo `developer_name` o cuenta dueña), el botón cambia a **Descargar** y la añade a tu biblioteca sin costo ni compra simulada.
- **Vista previa de desarrollador**: botón **Vista previa** en cada app del panel muestra la ficha tal como la ve un usuario (hero, estrellas, precio/descuento, etiquetas, capturas, video, módulo opcional y reseñas), con botones deshabilitados.
- **Módulos de pago (DLC)**: Brawlhalla Coach es **gratis** y su módulo **Análisis con IA** cuesta **$30 MXN** pago único; la compra entrega un código `BHIA-…` para activar la IA en la app. `POST /api/account/purchase-addon`.
- **Cuenta con correo y contraseña propia**: registro/inicio de sesión con contraseña hasheada PBKDF2-SHA256 (mínimo 6 caracteres), cambio de contraseña, biblioteca, lista de deseos, compras, licencias, comprobantes y bandeja de correos simulada; recuperas tus apps al entrar con el mismo correo y contraseña en otro dispositivo.
- **Verificación de correo y teléfono**: desde Mi cuenta se envía un código de 6 dígitos al correo y otro por SMS al teléfono vinculado; en local los códigos se muestran en pantalla y quedan en las bandejas simuladas (`email_outbox` / `sms_outbox`); en internet se envían por Gmail y SMS/Twilio.
- **Verificación en 2 pasos (2FA)**: dos métodos:
  - **App de autenticación (TOTP)**: Google Authenticator/Aegis/1Password + 8 códigos de recuperación de un solo uso.
  - **SMS al teléfono vinculado**: código de 6 dígitos en cada inicio de sesión.
  - Activar/desactivar desde Mi cuenta; el login pide correo+contraseña y luego el código.
- **Ventana nativa de escritorio**: `bin/forja start` abre Forja en una ventana propia (GTK + WebKit2 vía `edith-app-window`), sin abrir el navegador; `--no-browser` sirve para modo headless/servicio.
- **Modo desarrollador vinculado a la cuenta**: el botón solo aparece a cuentas con modo desarrollador activado; el dueño (`cavazosluis033@gmail.com`) queda vinculado como `LuisTheKing` con las 10 apps oficiales; cada desarrollador activa su alias único desde Mi cuenta, publica y edita con su sesión y solo ve sus propias ventas/ingresos; `/api/developer` sin token responde 400.
- **Fichas editables por el desarrollador**: banner, color de acento, etiquetas, capturas, video, precio y descuentos con fecha de fin; Forja sugiere descuentos automáticamente.
- **Compras locales**: precio con descuento, comisión/payout, licencia `FORJA-…`, comprobante y correo al comprador (simulado en local; Gmail/Resend en internet).
- **Pagos reales con Stripe y Mercado Pago** (`forja/payments.py`): checkout real por `POST /api/payments/checkout` (local) y webhooks firmados/idempotentes en `POST /api/payments/webhook/stripe|mercadopago`; al confirmar el pago se crea la compra con comisión Forja y payout del desarrollador, se emite la licencia y se envía el recibo automático por Gmail. Las claves se leen **solo de variables de entorno** (`STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `MERCADOPAGO_ACCESS_TOKEN`, `MERCADOPAGO_WEBHOOK_SECRET`, `GMAIL_USER`, `GMAIL_APP_PASSWORD`); nunca se guardan en disco, base de datos ni respuestas. Estado sin secretos en `GET /api/payments/status`; consulta de orden en `GET /api/payments/order?token=...&reference=...`. Si Gmail no está configurado, el recibo queda en la bandeja local (`email_outbox`).
- **Términos y condiciones** por app y visibles en Forja (`/api/terms`).
- **Análisis anti-malware automático** (`forja/scanner.py`):
  - SHA-256 del paquete.
  - Inspección de ZIP/TAR sin extraer: rutas `../`, enlaces simbólicos, archivos internos excesivos, límite de 2000 archivos y 300 MB declarados (anti-bomba zip/tar).
  - Patrones de riesgo alto/medio (mineros, borrado destructivo, descarga+ejecución, persistencia, keyloggers, ofuscación, red/ejecución de comandos).
  - ClamAV (`clamscan`) si está instalado, en local.
  - Resultado: **limpio** (se publica), **revisar** (queda pendiente de revisión humana) o **bloqueado** (rechazado).
- **API local**:
  - `GET /api/health`, `GET /api/meta`, `GET /api/apps`, `GET /api/apps/{slug}`, `GET /api/pack`, `GET /api/export/catalog`, `GET /api/terms`, `GET /api/environment`.
  - `GET /api/submissions`, `POST /api/submissions`, `GET /api/submissions/{id}`.
  - `GET /api/developer?token=` (solo cuenta vinculada), `GET/POST /api/apps/{slug}/reviews`, `POST /api/system/install|uninstall`, `GET /api/system/actions`.
  - `GET /api/home?token=`, `POST /api/account/register|/api/account/login|/api/account/password`, `POST /api/account/2fa/setup|enable|disable|verify|send-code`, `POST /api/account/email/send-code|verify`, `POST /api/account/phone/send-code|verify`, `POST /api/developer/activate|deactivate`, `GET /api/account/me?token=`, `POST /api/account/wishlist`, `POST /api/account/purchase`, `POST /api/developer/apps/{slug}`.
  - `GET /api/payments/status`, `POST /api/payments/checkout`, `GET /api/payments/order`, `POST /api/payments/webhook/stripe`, `POST /api/payments/webhook/mercadopago`.
  - Escrituras solo desde local (403 desde red); los paquetes nunca se ejecutan al analizarlos.
- PWA instalable con manifest y service worker (nunca cachea `/api/`).

## Cómo funciona sin servidores propios

Guía completa en `docs/PUBLICAR_GRATIS.md` (arquitectura, subida segura, pagos y licencias offline).

- **Local-first**: `forja/server.py` solo escucha en `127.0.0.1`; la tienda funciona sin internet.
- **Internet sin servidor**: la PWA (`forja/static`) y el catálogo exportado (`bin/forja export` → `apps.json`, `pack.json`, `meta.json`, `catalog.json`) se sirven desde Cloudflare Pages / GitHub Pages / Netlify ($0). Los paquetes viven en GitHub Releases o Cloudflare R2.
- **Apps nuevas**: la PWA sube el paquete a un bucket temporal con URL firmada (≤ 25 MB, validación de extensión y rate limit); GitHub Actions lo analiza en un contenedor aislado con `forja/scanner.py` sin ejecutarlo; limpio se publica, revisar va a cola humana y bloqueado se borra.
- **Pagos y licencias**: links de Mercado Pago / Clip / Ko-fi / Gumroad; licencias firmadas con Ed25519 que la app valida offline. Sin servidor de licencias.
- **Reseñas**: locales en SQLite; en internet, Cloudflare Worker + D1 (plan gratis) o GitHub Discussions.
- **Costo inicial**: $0 MXN/mes (GitHub + Cloudflare Pages/R2/Workers/D1 en planes gratuitos); dominio opcional aparte.
- El análisis automático no sustituye revisión humana de binarios; en producción se recomienda firma de paquetes y sandbox.

## Pruebas

```bash
python3 -m unittest discover -s tests -q   # 17 pruebas

## Empaquetado para tiendas

```bash
bin/forja package --output dist     # tarball Linux, ZIP Windows portable y AppImage
bin/forja package --verify dist     # valida artefactos, PWA, iconos y metadatos de tienda
```

Detalles en `packaging/README.md`.
```

Creado por **LuisTheKing**.
