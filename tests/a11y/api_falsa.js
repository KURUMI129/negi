// Puente falso para las pruebas de accesibilidad (tests/test_accesibilidad.py).
// Responde como api.py, con datos de ejemplo que incluyen casos extremos (título largo, árabe, emoji).
// Se inyecta antes de que cargue la página; window.__negiPrueba permite romperlo en la prueba de cordura.
"use strict";
(() => {
  const LARGO = "Miku y Teto cantan 🎤 " + "una canción larguísima ".repeat(12) + "— versión extendida";
  const ARABE = "أغنية ميكو وتيتو الجديدة";
  const MINI = "data:image/svg+xml;base64," + btoa(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="9"><rect width="16" height="9" fill="#39c5bb"/></svg>');
  const listo = (v) => Promise.resolve(v);

  const vistaVideo = {
    ok: true, tipo: "video", titulo: LARGO, canal: "Canal de prueba con un nombre bastante largo 🎶",
    duracion: 3725, alto_max: 2160, tamano: 734003200, es_lista: false, miniatura: MINI,
  };
  const vistaFotos = {
    ok: true, tipo: "carrusel", titulo: ARABE, canal: "fotos.prueba", fotos: 5, videos: 0, es_lista: false,
    miniatura: MINI,
  };

  const api = {
    info: () => listo({
      version: "1.5.1", tema: window.__negiTema || "miku-teto", carpeta: "C:\\Users\\prueba\\Videos\\Negi",
      modo: "max", calidad: "", subtitulos: "no", aviso_cerrada: "si", celebrar: "si",
    }),
    vista_previa: (url) => listo(/fotos/.test(url) ? vistaFotos : vistaVideo),
    cola: () => listo([]),
    historial: () => listo([
      { id: "h1", titulo: LARGO, fecha: "2026-12-10T10:30:00", modo: "mp4", calidad: "1080", existe: true,
        archivo: "C:\\v\\a.mp4", miniatura: MINI },
      { id: "h2", titulo: ARABE, fecha: "2026-12-09T08:00:00", modo: "imagen", calidad: "", existe: false,
        archivo: "C:\\v\\b.jpg", miniatura: "" },
    ]),
    portapapeles: () => listo(""),
    version_motor: () => listo("2026.12.06"),
    revisar_espacio: () => listo({ suficiente: true, necesario: 0, libre: 0 }),
    error_recorte: () => listo(""),
    descargar: () => listo("1"),
    agregar_a_cola: () => listo("2"),
    quitar_de_cola: () => listo(true),
    quitar_historial: () => listo(true),
    reproducir: () => listo(true),
    abrir_carpeta: () => listo(true),
    abrir_licencias: () => listo(true),
    elegir_carpeta: () => listo(""),
    buscar_actualizacion: () => listo("Ya tienes la versión más reciente."),
    actualizar_app: () => listo(""),
    cambiar_tema: () => listo(true),
    cambiar_celebracion: () => listo(true),
    cambiar_aviso_cerrada: () => listo(true),
    llamar_atencion: () => listo(true),
  };

  window.__negiDatos = { LARGO, ARABE, MINI };
  window.pywebview = { api };
  window.addEventListener("DOMContentLoaded", () => {
    if (window.__negiPrueba === "roto") return;  // la prueba de cordura simula un puente que nunca arranca
    // app.js se registra al final del <body>: se avisa después, como hace pywebview.
    setTimeout(() => window.dispatchEvent(new Event("pywebviewready")), 0);
  });
})();
