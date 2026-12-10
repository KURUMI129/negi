# Política de privacidad de Negi

Vigente desde el 10 de diciembre de 2026.

Esta política cubre las dos versiones de Negi: la app para Windows y la app para Android. Negi es un proyecto gratuito, con su código a la vista, que publica KURUMI129 en GitHub (https://github.com/KURUMI129/negi). En este texto, "Negi" o "la app" se refiere a las dos versiones y "la desarrolladora" a quien la publica.

## Resumen

- Negi no tiene cuentas, ni anuncios, ni analíticas, ni rastreo de ningún tipo.
- La desarrolladora no recibe ningún dato tuyo: Negi no tiene servidor propio.
- Lo que Negi guarda se queda en tu computadora o en tu celular.

## Qué datos guarda Negi y dónde

**En Windows**, dentro de `%LOCALAPPDATA%\DescargadorDeVideos\`:

- **Historial de descargas** (`historial.json`): de las últimas 100 descargas guarda el título, la ruta del archivo en tu equipo, la dirección de la miniatura, el formato, la calidad y la fecha. Puedes quitar cualquier entrada desde la app; quitarla no borra el video.
- **Registro de errores** (`registro\negi.log`): anota qué falló y dónde, para poder arreglarlo. Puede incluir **rutas de carpetas y nombres de archivos** de tus descargas, que a veces llevan el título del video. Los enlaces no se guardan enteros: como mucho, un error puede traer el nombre del servidor de un sitio. El registro nunca pasa de unos 2 MB: lo más viejo se descarta solo.
- **Ajustes**: carpeta de descarga, tema y opciones parecidas.

**En Android**, en el almacenamiento privado de la app:

- **Ajustes**: formato, subtítulos, tema, si ya viste la guía y la última versión de la que se te avisó.
- **Descargas pendientes**: mientras una descarga espera o está en curso, Android guarda su enlace en la base interna de la app, para retomarla si se interrumpe.
- Los videos que descargas van a tu carpeta de Descargas, como cualquier otro archivo tuyo.
- Negi tiene desactivadas las copias de seguridad automáticas de Android, así que sus datos no se suben a Google Drive ni a otra nube.

Ninguno de estos datos sale de tu dispositivo. Si los quieres borrar, desinstala la app o borra la carpeta indicada.

## Con quién se conecta Negi

Negi solo se conecta a internet para lo que tú le pides o para mantenerse al día:

- **El sitio del video** (YouTube, TikTok, Instagram, etc.): cuando pegas un enlace, Negi le pide el video a ese sitio, igual que lo haría tu navegador. La miniatura puede venir del servidor de imágenes de ese mismo sitio (por ejemplo, el de Instagram). Ese sitio ve tu dirección IP y aplica su propia política de privacidad.
- **GitHub**: para revisar si hay una versión nueva de Negi y de yt-dlp, la herramienta que hace las descargas. GitHub ve tu dirección IP y aplica su propia política de privacidad.

Negi no envía a nadie tus enlaces, tu historial ni tu registro de errores.

## Permisos en Android

Negi pide solo los permisos que necesita para descargar: internet y saber si hay conexión, avisos de progreso en la barra de notificaciones, seguir descargando con la pantalla apagada, retomar las descargas pendientes después de reiniciar el celular, guardar archivos en versiones viejas de Android e instalar sus propias actualizaciones. No pide cámara, micrófono, contactos ni ubicación.

## Ubicación

Negi no obtiene tu ubicación.

## Niñas y niños

Negi no está dirigida a menores de 13 años (o la edad mayor que marque la ley de tu país). Como no recoge datos personales, usarla no expone datos de menores.

## Seguridad

Las actualizaciones se descargan por HTTPS. Antes de instalarlas, Negi comprueba su huella SHA-256 y, en Android, también su firma. Ningún sistema es seguro al cien por ciento. Si encuentras un problema de seguridad, avísalo como se explica en "Contacto".

## Cambios a esta política

Si la política cambia, la versión nueva se publica en este mismo archivo del repositorio con su fecha. Las versiones anteriores quedan en el historial de cambios de GitHub.

## Contacto

Para cualquier duda sobre privacidad, abre un *issue* en https://github.com/KURUMI129/negi/issues. No pongas ahí datos personales: los issues son públicos.

---

# Negi Privacy Policy

Effective as of December 10, 2026.

This policy covers both versions of Negi: the Windows app and the Android app. Negi is a free project, with its code publicly visible, published by KURUMI129 on GitHub (https://github.com/KURUMI129/negi). Here, "Negi" or "the app" means both versions, and "the developer" means the person who publishes it.

## Summary

- Negi has no accounts, ads, analytics or tracking of any kind.
- The developer receives none of your data: Negi has no server of its own.
- Whatever Negi stores stays on your computer or phone.

## What Negi stores and where

**On Windows**, inside `%LOCALAPPDATA%\DescargadorDeVideos\`:

- **Download history** (`historial.json`): for the last 100 downloads it keeps the title, the file path on your computer, the thumbnail address, the format, the quality and the date. You can remove any entry from the app; removing it does not delete the video.
- **Error log** (`registro\negi.log`): records what failed and where, so it can be fixed. It may include **folder paths and file names** of your downloads, which sometimes contain the video title. Links are never stored in full: at most, an error may include a site's server name. The log never grows past about 2 MB: the oldest entries are dropped on their own.
- **Settings**: download folder, theme and similar options.

**On Android**, in the app's private storage:

- **Settings**: format, subtitles, theme, whether you saw the guide, and the last version you were told about.
- **Pending downloads**: while a download is waiting or running, Android keeps its link in the app's internal database so it can resume if interrupted.
- Downloaded videos go to your Downloads folder, like any other file of yours.
- Negi turns off Android's automatic backups, so its data is not uploaded to Google Drive or any other cloud.

None of this data leaves your device. To delete it, uninstall the app or delete the folder above.

## What Negi connects to

Negi only goes online for what you ask it to do or to stay up to date:

- **The video's website** (YouTube, TikTok, Instagram, etc.): when you paste a link, Negi requests the video from that site, as your browser would. The thumbnail may come from that site's own image server (Instagram's, for example). That site sees your IP address and applies its own privacy policy.
- **GitHub**: to check for new versions of Negi and of yt-dlp, the tool that does the downloading. GitHub sees your IP address and applies its own privacy policy.

Negi does not send your links, history or error log to anyone.

## Android permissions

Negi asks only for what downloading needs: internet access and checking whether there is a connection, progress notifications, keeping a download running with the screen off, resuming pending downloads after the phone restarts, saving files on older Android versions, and installing its own updates. It does not ask for the camera, microphone, contacts or location.

## Location

Negi does not collect your location.

## Children

Negi is not aimed at children under 13 (or the higher age your country's law sets). Since it collects no personal data, using it does not expose children's data.

## Security

Updates are downloaded over HTTPS. Before installing them, Negi checks their SHA-256 fingerprint and, on Android, their signature too. No system is completely secure. If you find a security problem, report it as described under "Contact".

## Changes to this policy

If the policy changes, the new version is published in this same file in the repository, with its date. Earlier versions remain in the GitHub change history.

## Contact

For any privacy question, open an issue at https://github.com/KURUMI129/negi/issues. Do not post personal data there: issues are public.

---

*Base text generated with App Privacy Policy Generator (https://app-privacy-policy-generator.nisrulz.com), "No Tracking" template, and then adapted to what Negi actually does.*
