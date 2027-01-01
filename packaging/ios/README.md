# Forja en iPhone / iPad

La vía verificada es la PWA instalable (no requiere Mac ni Xcode):

1. Abre Forja en Safari desde la dirección de tu Edith (web/PWA) o desde el enlace
   de tu servidor local en la red.
2. Toca **Compartir → Añadir a pantalla de inicio**.
3. Se instala con icono propio (`apple-touch-icon` 180×180), nombre "Forja",
   pantalla completa (`apple-mobile-web-app-capable`) y el service worker deja el
   shell disponible sin conexión (nunca cachea `/api/`).

Un `.ipa` nativo de App Store necesita macOS + Xcode para firmar y compilar, por lo
que no se genera en este equipo Linux. El paquete PWA y sus metadatos iOS sí se
verifican en cada `bin/forja package`.
