# Empaquetado de Forja para tiendas

Forja es una app Python (solo biblioteca estándar) con interfaz web local. El empaquetado cubre
los destinos reales y verificables para distribución:

| Destino | Archivos | Verificación |
| --- | --- | --- |
| PWA / tiendas web y Edith web/PWA (Chrome, Edge, Android, iPhone) | `forja/static/manifest.json`, `sw.js`, iconos 192/512/maskable/apple-touch | `bin/forja package --verify` valida manifiesto, metadatos iOS, iconos, service worker y rutas HTTP |
| AppImage (Linux universal) | `dist/Forja-<versión>-x86_64.AppImage` | Se ejecuta `--version` y se valida el AppDir |
| Tarball portable (Linux) | `dist/forja-<versión>-linux-x86_64.tar.gz` | Se extrae y se ejecuta `bin/forja --version` |
| Windows portable | `dist/forja-<versión>-windows-portable.zip` con `Forja.cmd` e icono `.ico` | Se valida el ZIP, el lanzador, el icono y que no incluya datos locales |
| Android (TWA / Play Store) | `packaging/android/twa-manifest.template.json`, `assetlinks.template.json`, `build-twa.sh` | Se validan plantillas, coherencia con la PWA y sintaxis del script |
| iPhone / iPad (PWA) | `packaging/ios/README.md`, `apple-touch-icon` 180 | Guía verificada; `.ipa` nativo requiere macOS/Xcode |
| Flatpak / Flathub | `packaging/flatpak/org.edith.Forja.yml`, metainfo AppStream y `.desktop` | `appstreamcli validate` y `desktop-file-validate` |

## Construir todo

```bash
cd ~/Proyectos/forja
bin/forja package --output dist
bin/forja package --verify dist
cat dist/SHA256SUMS
```

`bin/forja package` genera `dist/forja-package.json` con versión, artefactos, tamaños,
SHA-256 y objetivos. Si `appimagetool` no está instalado, genera tarball y ZIP de Windows y lo indica; nunca
deja artefactos a medias.

## PWA

El servidor local sirve `/manifest.json`, `/sw.js` (sin cachear `/api/`) y los iconos desde `/static/`.
El service worker cachea solo el shell estático y nunca cachea `/api/` para no guardar datos ni tokens.
Desde Edith web/PWA la app se sirve bajo `/apps/forja/`.

## Android

La PWA ya se instala desde Chrome en Android. Para publicar APK/AAB en Play Store:

```bash
FORJA_TWA_HOST=mi-equipo.tailnet.ts.net FORJA_ANDROID_SHA256=AA:BB:... packaging/android/build-twa.sh
```

Requiere JDK, Android SDK y `bubblewrap` (o `npx`). Publica `assetlinks.template.json` rellenado en
`https://<host>/.well-known/assetlinks.json`.

## Windows

El ZIP portable requiere Windows 10/11 con Python 3.10+ instalado. Incluye `Forja.cmd`
(start/stop/status), el icono `.ico` y la app completa. Los datos se guardan en `data/` junto al lanzador.

## iPhone

Abrir Forja en Safari (vía Edith web/PWA o servidor local en la red) →
Compartir → Añadir a pantalla de inicio. El icono, nombre, modo standalone y service worker ya están verificados.

## Flatpak

El manifiesto usa `org.freedesktop.Platform//26.08` y el lanzador `packaging/flatpak/forja-launcher.sh`.
Para construir localmente (requiere `flatpak-builder` y el SDK):

```bash
flatpak-builder --force-clean --user --install build-dir packaging/flatpak/org.edith.Forja.yml
```

Para Flathub se debe publicar el código en un repositorio y sustituir la fuente `type: dir` por el
archivo o git con `sha256`/commit fijados.
