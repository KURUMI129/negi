// Descargador de Videos — comportamiento de la interfaz (v1.1: cola, historial, calidad, avisos).
"use strict";

const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;

const estado = { vista: null, url: "", pidiendo: 0, ultimoArchivo: "", copiadoVisto: "", celebrar: true };
const TEMAS = ["miku-teto", "clasico"];
const PARTES = { video: "Descargando video", audio: "Descargando audio" };
const PASOS = {
  Merger: "Uniendo imagen y sonido…", ExtractAudio: "Convirtiendo a MP3…",
  FixupM3u8: "Arreglando el archivo…", MoveFiles: "Guardando…",
};
const NOMBRE_MODO = { max: "Máxima calidad", mp4: "MP4", mp3: "MP3", imagen: "Imagen" };
// Tanda 72: qué formatos tienen sentido según lo que trae la publicación.
const FORMATOS_POR_TIPO = {
  imagen: ["imagen"],
  fotos_musica: ["imagen", "mp3"],
  carrusel: ["max", "mp4", "mp3", "imagen"],
  video: ["max", "mp4", "mp3"],
};

// ---------- utilidades ----------
function duracion(s) {
  if (!s && s !== 0) return "";
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), seg = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${seg}` : `${m}:${seg}`;
}
function textoCalidad(alto) {
  if (!alto) return "";
  if (alto >= 4320) return "Hasta 8K";
  if (alto >= 2160) return "Hasta 4K";
  if (alto >= 1440) return "Hasta 1440p (2K)";
  return `Hasta ${alto}p`;
}
function tamanoBonito(bytes) {
  if (!bytes) return "";
  const gb = bytes / 1024 ** 3;
  if (gb >= 1) return `${gb.toFixed(gb >= 10 ? 0 : 1)} GB`;
  return `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`;
}
const textoCalidadElegida =(m, c) => (c ? (m === "mp3" ? `${c} kbps` : `${c}p`) : "");
const pareceEnlace =(t) => /^(https?:\/\/)?([\w-]+\.)+[a-z]{2,}\/\S+/i.test((t || "").trim());
const nombreArchivo = (ruta) => ruta.split(/[\\/]/).pop();
const limpio = (t) => (t && !/unknown|n\/a/i.test(t) ? t : "");
function contar(n, uno, varios) {
  n = Number(n) || 0;
  return `${new Intl.NumberFormat("es-MX").format(n)} ${n === 1 ? uno : varios}`;
}
function textoGuardados(fotos, videos) {
  const partes = [];
  if (fotos) partes.push(contar(fotos, "foto", "fotos"));
  if (videos) partes.push(contar(videos, "video", "videos"));
  const total = (Number(fotos) || 0) + (Number(videos) || 0);
  if (!Number(videos)) return `${partes.join(" y ")} ${total === 1 ? "guardada" : "guardadas"}`;  // solo fotos
  return `${partes.join(" y ")} ${total === 1 ? "guardado" : "guardados"}`;
}
function textoCarrusel(r) {
  const partes = [];
  if (r.fotos) partes.push(contar(r.fotos, "foto", "fotos"));
  if (r.videos) partes.push(contar(r.videos, "video", "videos"));
  return `Carrusel · ${partes.join(" y ")}`;
}
function textoInsignia(r) {
  // Tanda 72.1: varias fotos que solo gallery-dl entiende llegan como «imagen» (solo se ofrece ese formato).
  if (r.tipo === "imagen") return r.fotos > 1 ? contar(r.fotos, "foto", "fotos") : "Imagen";
  if (r.tipo === "fotos_musica") return "Fotos con música";
  if (r.tipo === "carrusel") return textoCarrusel(r);
  return r.es_lista ? "Lista de reproducción" : textoCalidad(r.alto_max);
}
function contarVideos(n) {
  n = Number(n) || 0; // si al backend le falta el dato, "0 videos" y no "NaN videos"
  return `${new Intl.NumberFormat("es-MX").format(n)} ${n === 1 ? "video" : "videos"}`;
}

function miniatura(caja, url) {
  caja.replaceChildren();
  if (!/^(https:|data:image\/)/.test(url || "")) return;
  const img = new Image();
  img.alt = "";
  img.referrerPolicy = "no-referrer";
  img.onload = () => caja.replaceChildren(img);
  img.src = url;
}

let temporizadorAviso;
function aviso(texto) {
  const el = $("aviso");
  el.textContent = texto;
  // Es un popover de la capa superior: reabrirlo lo deja encima de todo, también de la hoja de Ajustes.
  if (el.matches(":popover-open")) el.hidePopover();
  el.showPopover();
  clearTimeout(temporizadorAviso);
  temporizadorAviso = setTimeout(() => { if (el.matches(":popover-open")) el.hidePopover(); }, 4500);
}
function mostrarError(texto) {
  $("mensaje-texto").textContent = texto;
  $("mensaje").hidden = !texto;
}
const modo = () => document.querySelector("input[name=modo]:checked").value;
const calidadElegida = () => document.querySelector("input[name=calidad]:checked").value;

// Aviso cuando la ventana no está al frente: parpadeo en la barra de tareas + notificación si hay permiso.
function notificar(titulo, cuerpo) {
  if (document.hasFocus()) return;
  api().llamar_atencion();
  try {
    if ("Notification" in window && Notification.permission === "granted") {
      new Notification(titulo, { body: cuerpo, icon: "logo.png", silent: false });
    }
  } catch { /* sin notificaciones: queda el parpadeo */ }
}
function pedirPermisoNotificaciones() {
  try {
    if ("Notification" in window && Notification.permission === "default") Notification.requestPermission().catch(() => {});
  } catch { /* no disponible */ }
}

// ---------- calidad ----------
const subtitulosElegidos = () => document.querySelector("input[name=subtitulos]:checked").value;

// Muestra solo los formatos que sirven para esta publicación y deja marcado el que la usuaria prefiere.
function habilitarFormatos(tipo) {
  const permitidos = FORMATOS_POR_TIPO[tipo] || FORMATOS_POR_TIPO.video;
  const actual = modo();
  if (estado.modoPreferido === undefined) estado.modoPreferido = actual;
  for (const label of document.querySelectorAll(".formatos .formato")) {
    label.hidden = !permitidos.includes(label.querySelector("input").value);
  }
  document.querySelector(".formatos").dataset.visibles = String(permitidos.length);
  const elegido = permitidos.includes(estado.modoPreferido) ? estado.modoPreferido
    : permitidos.includes(actual) ? actual : permitidos[0];
  document.querySelector(`input[name=modo][value=${elegido}]`).checked = true;
}

function ajustarCalidades() {
  const esImagen = modo() === "imagen";
  const esAudio = modo() === "mp3";
  // Las fotos se guardan tal cual: ni calidad, ni subtítulos, ni recorte.
  $("calidades").hidden = esImagen;
  $("mas-opciones").hidden = esImagen;
  $("subtitulos").hidden = esAudio;  // los subtítulos no aplican a "Solo audio"
  const alto = estado.vista && !estado.vista.es_lista ? estado.vista.alto_max : null;
  for (const input of document.querySelectorAll("input[name=calidad]")) {
    const tipo = input.closest(".chip").dataset.tipo;  // video (píxeles) · audio (kbps) · ninguno = Máxima
    const v = Number(input.value);
    const visible = !tipo || (esAudio ? tipo === "audio" : tipo === "video" && (!alto || v <= alto));
    input.closest(".chip").hidden = !visible;
    if (!visible && input.checked) document.querySelector("input[name=calidad][value='']").checked = true;
  }
}

// ---------- vista previa ----------
function limpiarVista() {
  estado.vista = null;
  $("vista").hidden = true;
  $("btn-descargar").disabled = $("btn-agregar").disabled = true;
  $("enlace").removeAttribute("aria-invalid");
  habilitarFormatos("video");
  ajustarCalidades();
}

async function pedirVista(url) {
  url = (url || "").trim();
  if (!url || url === estado.url) return;
  estado.url = url;
  mostrarError("");
  ocultarListo();
  limpiarVista();
  if (!pareceEnlace(url)) {
    $("enlace").setAttribute("aria-invalid", "true");
    mostrarError("Eso no parece un enlace. Copia la dirección completa del video.");
    return;
  }
  const turno = ++estado.pidiendo;
  const vista = $("vista");
  vista.hidden = false; vista.classList.add("cargando");
  $("vista-titulo").textContent = "Buscando el video…";
  $("vista-canal").textContent = "…"; $("vista-canal").title = ""; $("vista-datos").textContent = "";
  $("miniatura").replaceChildren();
  let r;
  try { r = await api().vista_previa(url); } catch { r = { ok: false, error: "No se pudo revisar el enlace. Inténtalo de nuevo." }; }
  if (turno !== estado.pidiendo) return; // llegó otra búsqueda después
  vista.classList.remove("cargando");
  if (!r.ok) {
    vista.hidden = true;
    $("enlace").setAttribute("aria-invalid", "true");
    mostrarError(r.error);
    estado.url = ""; // permitir reintentar el mismo enlace
    return;
  }
  estado.vista = r;
  $("vista-titulo").textContent = r.titulo;
  $("vista-titulo").title = r.titulo;
  // El canal se recorta con "…"; la duración y el tamaño nunca (break-ui: un canal largo los escondía).
  $("vista-canal").textContent = r.canal || "";
  $("vista-canal").title = r.canal || "";
  const esPublicacion = ["imagen", "fotos_musica", "carrusel"].includes(r.tipo);
  $("vista-datos").textContent = [r.es_lista ? contarVideos(r.cantidad) : esPublicacion ? "" : duracion(r.duracion),
    r.tamano ? `≈ ${tamanoBonito(r.tamano)}` : ""].filter(Boolean).join(" · ");
  $("vista-insignia").textContent = textoInsignia(r);
  $("vista-insignia").hidden = !$("vista-insignia").textContent;
  miniatura($("miniatura"), r.miniatura);
  $("btn-descargar").disabled = $("btn-agregar").disabled = false;
  habilitarFormatos(r.tipo || "video");
  ajustarCalidades();
}

// ---------- cola ----------
async function encolar(ahora) {
  if (!estado.vista) return;
  pedirPermisoNotificaciones();
  let lista = false;
  if (estado.vista.es_lista) {
    lista = confirm(`Es una lista de reproducción con ${contarVideos(estado.vista.cantidad)}.\n¿Descargarlos todos?`);
    if (!lista) return;
  }
  mostrarError("");
  // Aviso de espacio: mientras descarga se necesita cerca del doble del tamaño final.
  if (estado.vista.tamano) {
    const e = await api().revisar_espacio(estado.vista.tamano);
    if (!e.suficiente && !confirm(
      `Este video pesa cerca de ${tamanoBonito(estado.vista.tamano)} y mientras se descarga necesita ` +
      `unos ${tamanoBonito(e.necesario)} libres.\nEn la carpeta elegida solo quedan ${tamanoBonito(e.libre)}.\n\n` +
      "Puedes liberar espacio, elegir una calidad menor u otra carpeta.\n¿Intentar de todas formas?")) return;
  }
  const desde = $("desde").value.trim(), hasta = $("hasta").value.trim();
  const errorRecorte = await api().error_recorte(desde, hasta, estado.vista.duracion || null);
  if (errorRecorte) { mostrarError(errorRecorte); $(desde && !hasta ? "desde" : "hasta").focus(); return; }
  const subs = modo() === "mp3" || modo() === "imagen" ? "no" : subtitulosElegidos();
  const id = ahora
    ? await api().descargar(estado.url, modo(), calidadElegida(), lista, estado.vista.titulo,
                            estado.vista.miniatura || "", subs, desde, hasta, estado.vista.duracion || null)
    : await api().agregar_a_cola(estado.url, modo(), calidadElegida(), lista, estado.vista.titulo,
                                 estado.vista.miniatura || "", false, subs, desde, hasta, estado.vista.duracion || null);
  if (id && (desde || hasta) && subs !== "no") aviso("Al recortar, el video se descarga sin subtítulos.");
  if (id) { $("desde").value = ""; $("hasta").value = ""; $("recortar").open = false; }
  if (!id) { mostrarError("No se pudo agregar. Revisa el enlace."); return; }
  if (!ahora) aviso(`Agregado a la cola: ${estado.vista.titulo}`);
  // Listo para pegar el siguiente enlace.
  $("enlace").value = ""; estado.url = ""; limpiarVista(); ocultarListo();
  $("enlace").focus();
}

function crearElemento(e) {
  const li = document.createElement("li");
  li.className = "elemento";
  li.dataset.id = e.id;
  const mini = document.createElement("div");
  mini.className = "elemento-mini";
  miniatura(mini, e.miniatura);
  const texto = document.createElement("div");
  texto.className = "elemento-texto";
  const titulo = document.createElement("p");
  titulo.className = "elemento-titulo";
  titulo.textContent = e.titulo;
  titulo.title = e.titulo;
  titulo.dir = "auto";
  const est = document.createElement("p");
  est.className = "elemento-estado num";
  const barra = document.createElement("div");
  barra.className = "barra-progreso";
  barra.setAttribute("role", "progressbar");
  barra.setAttribute("aria-valuemin", "0");
  barra.setAttribute("aria-valuemax", "100");
  barra.setAttribute("aria-label", `Progreso: ${e.titulo}`);
  barra.innerHTML = '<div class="barra-relleno"></div>';
  texto.append(titulo, est, barra);
  const boton = document.createElement("button");
  boton.className = "btn btn-texto";
  boton.addEventListener("click", () => {
    boton.disabled = true;
    api().quitar_de_cola(e.id);
  });
  li.append(mini, texto, boton);
  return li;
}

function actualizarElemento(li, e) {
  const est = li.querySelector(".elemento-estado");
  const barra = li.querySelector(".barra-progreso");
  const boton = li.querySelector("button");
  const detalle = [NOMBRE_MODO[e.modo], textoCalidadElegida(e.modo, e.calidad)].filter(Boolean).join(" · ");
  if (e.estado === "espera") {
    est.textContent = `En espera · ${detalle}`;
    barra.hidden = true;
    boton.textContent = "Quitar";
    boton.classList.remove("btn-peligro");
  } else {
    barra.hidden = false;
    if (!li.dataset.progreso) { est.textContent = e.estado === "cancelando" ? "Cancelando…" : "Preparando…"; barra.classList.add("indeterminada"); }
    boton.textContent = "Cancelar";
    boton.classList.add("btn-peligro");
    boton.disabled = e.estado === "cancelando";
  }
  boton.setAttribute("aria-label", `${boton.textContent}: ${e.titulo}`);
}

function pintarCola(elementos) {
  const lista = $("cola-lista");
  const vivos = [...lista.children].filter((li) => !li.classList.contains("sale"));
  const antes = new Map(vivos.map((li) => [li.dataset.id, li.getBoundingClientRect().top]));
  const ids = new Set(elementos.map((e) => e.id));
  // Los que salen dejan de ocupar espacio al instante; los demás suben a la vez (choreograph: "together").
  for (const li of vivos) {
    if (ids.has(li.dataset.id)) continue;
    li.style.top = `${li.offsetTop}px`;
    li.classList.add("sale");
    setTimeout(() => li.remove(), 160);
  }
  for (const e of elementos) {
    let li = vivos.find((x) => x.dataset.id === e.id);
    if (!li) { li = crearElemento(e); li.classList.add("entra"); }
    actualizarElemento(li, e);
    lista.appendChild(li);
  }
  for (const li of lista.children) {
    if (li.classList.contains("sale") || !antes.has(li.dataset.id)) continue;
    const d = antes.get(li.dataset.id) - li.getBoundingClientRect().top;
    if (!d) continue;
    li.style.transition = "none";
    li.style.transform = `translateY(${d}px)`;
    requestAnimationFrame(() => {
      li.style.transition = "transform 200ms cubic-bezier(.2,.8,.2,1)";
      li.style.transform = "";
    });
  }
  $("cola-cuenta").textContent = elementos.length > 1 ? `${elementos.length}` : "";
  if (elementos.length) $("panel-cola").hidden = false;
  else setTimeout(() => { if (!$("cola-lista").querySelector(".elemento:not(.sale)")) $("panel-cola").hidden = true; }, 170);
}

function ponerProgreso(e) {
  const li = $("cola-lista").querySelector(`[data-id="${e.id}"]`);
  if (!li) return;
  li.dataset.progreso = "1";
  const barra = li.querySelector(".barra-progreso");
  const est = li.querySelector(".elemento-estado");
  if (e.tipo === "procesando") {
    barra.classList.add("indeterminada");
    barra.removeAttribute("aria-valuenow");
    est.textContent = PASOS[e.paso] || "Procesando…";
    return;
  }
  const partes = [`${PARTES[e.parte] || "Descargando"}…`];
  if (e.pct == null) { barra.classList.add("indeterminada"); barra.removeAttribute("aria-valuenow"); }
  else {
    barra.classList.remove("indeterminada");
    barra.firstChild.style.width = `${Math.min(e.pct, 100)}%`;
    barra.setAttribute("aria-valuenow", Math.round(e.pct));
    partes.push(`${Math.floor(e.pct)} %`);
  }
  if (limpio(e.vel)) partes.push(e.vel.replace("iB", "B"));
  if (limpio(e.eta)) partes.push(`quedan ${e.eta}`);
  est.textContent = partes.join(" · ");
}

// ---------- tema y celebración de Miku y Teto ----------
function aplicarTema(nombre) {
  document.documentElement.dataset.tema = TEMAS.includes(nombre) ? nombre : TEMAS[0];
  try { localStorage.setItem("negi.tema", document.documentElement.dataset.tema); } catch (e) { /* sin almacenamiento */ }
  const radio = document.querySelector(`input[name=tema][value="${document.documentElement.dataset.tema}"]`);
  if (radio) radio.checked = true;
}

function ocultarListo() {
  $("panel-listo").hidden = true;
  $("fiesta").classList.remove("fiesta-activa");
}

function celebrar() {
  const fiesta = $("fiesta");
  fiesta.hidden = !estado.celebrar;
  fiesta.classList.remove("fiesta-activa");
  if (!estado.celebrar) return;
  void fiesta.offsetWidth;  // reinicia la animación aunque ya se estuviera reproduciendo
  fiesta.classList.add("fiesta-activa");
}

window.alEvento = (e) => {
  switch (e.tipo) {
    case "cola": pintarCola(e.elementos); break;
    case "progreso":
    case "procesando": ponerProgreso(e); break;
    case "listo":
      estado.ultimoArchivo = e.archivo;
      notificar("✓ Descarga lista", e.titulo);
      if (!e.quedan) {
        const hayFotos = Number(e.fotos) > 0;
        const soloFotos = hayFotos && !Number(e.videos);
        $("reproducir-texto").textContent = soloFotos ? "Ver" : "Reproducir";
        $("listo-archivo").textContent = hayFotos && e.cantidad >= 1
          ? textoGuardados(e.fotos, e.videos) + (e.incompleta ? " (algunas no se pudieron descargar)" : "")
          : e.cantidad > 1
            ? `${contarVideos(e.cantidad)} guardados` + (e.incompleta ? " (algunos no se pudieron descargar)" : "")
            : nombreArchivo(e.archivo);
        $("listo-archivo").title = $("listo-archivo").textContent;
        $("panel-listo").hidden = false;
        celebrar();
      } else {
        aviso(`✓ Listo: ${e.titulo}`);
      }
      if (e.sin_subtitulos) aviso(`«${e.titulo}» se descargó sin subtítulos (no estaban disponibles).`);
      if (!$("seccion-historial").hidden) cargarHistorial();
      break;
    case "cancelado": aviso(`Cancelado: ${e.titulo}`); break;
    case "error":
      mostrarError(`«${e.titulo}»: ${e.texto}`);
      notificar("No se pudo descargar", e.titulo);
      break;
    case "aviso": aviso(e.texto); break;
    case "version_nueva":
      $("texto-version").textContent = `Negi ${e.version} ya está disponible`;
      $("texto-version").title = e.notas || "";
      $("tira-version").hidden = false;
      break;
    case "actualizando":
      if (e.error) {
        $("btn-actualizar-app").disabled = false;
        $("texto-version").textContent = "No se pudo actualizar";
        mostrarError(e.error);
      } else {
        $("texto-version").textContent = `Descargando actualización… ${Math.floor(e.pct)} %`;
      }
      break;
  }
};

$("btn-actualizar-app").addEventListener("click", async () => {
  $("btn-actualizar-app").disabled = true;
  $("texto-version").textContent = "Preparando la actualización…";
  const error = await api().actualizar_app();
  if (error) { $("btn-actualizar-app").disabled = false; $("tira-version").hidden = true; aviso(error); }
});

// ---------- historial ----------
function fechaBonita(iso) {
  try {
    return new Date(iso).toLocaleString("es", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  } catch { return iso; }
}

async function cargarHistorial() {
  const lista = await api().historial();
  const ul = $("historial-lista");
  ul.replaceChildren();
  $("historial-vacio").hidden = lista.length > 0;
  for (const h of lista) {
    const li = document.createElement("li");
    li.className = "elemento" + (h.existe ? "" : " perdido");
    const mini = document.createElement("div");
    mini.className = "elemento-mini";
    miniatura(mini, h.miniatura);
    const texto = document.createElement("div");
    texto.className = "elemento-texto";
    const titulo = document.createElement("p");
    titulo.className = "elemento-titulo";
    titulo.textContent = h.titulo;
    titulo.title = h.titulo;
    titulo.dir = "auto";
    const meta = document.createElement("p");
    meta.className = "elemento-estado";
    meta.textContent = h.existe
      ? [fechaBonita(h.fecha), NOMBRE_MODO[h.modo], textoCalidadElegida(h.modo, h.calidad)].filter(Boolean).join(" · ")
      : "Archivo movido o borrado";
    const botones = document.createElement("div");
    botones.className = "historial-botones";
    const boton = (txt, clase, fn) => {
      const b = document.createElement("button");
      b.className = `btn ${clase}`;
      b.textContent = txt;
      b.setAttribute("aria-label", `${txt}: ${h.titulo}`);
      b.addEventListener("click", fn);
      botones.append(b);
      return b;
    };
    boton("Reproducir", "btn-secundario", async () => {
      if (!(await api().reproducir(h.archivo))) aviso("No se encontró el archivo. ¿Lo moviste o borraste?");
    }).disabled = !h.existe;
    boton("Abrir carpeta", "btn-texto", () => api().abrir_carpeta(h.archivo));
    boton("Quitar", "btn-texto", async () => { await api().quitar_historial(h.id); cargarHistorial(); });
    texto.append(titulo, meta, botones);
    li.append(mini, texto);
    ul.append(li);
  }
}

// ---------- pestañas ----------
function elegirPestana(cual) {
  const historial = cual === "historial";
  $("tab-descargar").setAttribute("aria-selected", String(!historial));
  $("tab-historial").setAttribute("aria-selected", String(historial));
  $("tab-descargar").tabIndex = historial ? -1 : 0;
  $("tab-historial").tabIndex = historial ? 0 : -1;
  $("seccion-descargar").hidden = historial;
  $("seccion-historial").hidden = !historial;
  if (historial) cargarHistorial();
}

// ---------- enlace copiado con la app abierta ----------
async function revisarPortapapeles() {
  const t = await api().portapapeles();
  const actual = $("enlace").value.trim();
  if (pareceEnlace(t) && t !== actual && t !== estado.copiadoVisto) {
    estado.copiadoVisto = t;
    if (!actual) { $("enlace").value = t; pedirVista(t); return; }
    $("tira-copiado").hidden = false;
  }
}

// ---------- ajustes ----------
// <dialog> modal: el navegador atrapa el foco, cierra con Esc o al tocar fuera (closedby="any")
// y devuelve el foco al engrane al cerrar.
function abrirAjustes(abrir) {
  const hoja = $("hoja");
  if (!abrir) { hoja.close(); return; }
  if (hoja.open) return;
  hoja.showModal();
  api().version_motor().then((v) => { $("v-motor").textContent = v; });
}

// ---------- arranque ----------
async function iniciar() {
  const info = await api().info();
  aplicarTema(info.tema);
  $("v-app").textContent = info.version;
  $("carpeta").textContent = info.carpeta;
  $("carpeta").title = info.carpeta;
  const radio = document.querySelector(`input[name=modo][value=${info.modo}]`);
  if (radio) radio.checked = true;
  estado.modoPreferido = modo();
  habilitarFormatos("video");  // "Imagen" solo aparece cuando el enlace trae fotos
  const chip = document.querySelector(`input[name=calidad][value='${info.calidad || ""}']`);
  if (chip) chip.checked = true;
  const sub = document.querySelector(`input[name=subtitulos][value='${info.subtitulos || "no"}']`);
  if (sub) sub.checked = true;
  $("aviso-cerrada").checked = info.aviso_cerrada !== "no";
  $("aviso-cerrada").addEventListener("change", (ev) => api().cambiar_aviso_cerrada(ev.target.checked));
  document.querySelectorAll("input[name=tema]").forEach((r) => r.addEventListener("change", async (ev) => {
    if (!ev.target.checked) return;
    const anterior = document.documentElement.dataset.tema;
    aplicarTema(ev.target.value);
    if (!(await api().cambiar_tema(ev.target.value))) aplicarTema(anterior);
  }));
  estado.celebrar = info.celebrar !== "no";
  $("celebrar").checked = estado.celebrar;
  $("fiesta").hidden = !estado.celebrar;
  $("celebrar").addEventListener("change", (ev) => {
    estado.celebrar = ev.target.checked;
    $("fiesta").hidden = !estado.celebrar;
    if (!estado.celebrar) $("fiesta").classList.remove("fiesta-activa");
    else if (!$("panel-listo").hidden) celebrar();
    api().cambiar_celebracion(ev.target.checked);
  });
  ajustarCalidades();
  pintarCola(await api().cola());
  await revisarPortapapeles();
  if (!$("enlace").value) $("enlace").focus();
}

$("btn-pegar").addEventListener("click", async () => {
  const t = await api().portapapeles();
  if (!t) { mostrarError("No hay ningún enlace copiado. Copia el enlace del video primero."); return; }
  $("tira-copiado").hidden = true;
  estado.copiadoVisto = t;
  $("enlace").value = t;
  pedirVista(t);
});
$("btn-usar-copiado").addEventListener("click", () => {
  $("tira-copiado").hidden = true;
  $("enlace").value = estado.copiadoVisto;
  pedirVista(estado.copiadoVisto);
});
$("btn-ignorar-copiado").addEventListener("click", () => { $("tira-copiado").hidden = true; });
window.addEventListener("focus", () => { if (window.pywebview) revisarPortapapeles(); });
$("enlace").addEventListener("paste", () => setTimeout(() => pedirVista($("enlace").value), 0));
// Soltar un enlace sobre la ventana no la hace navegar (una página ajena recibiría el puente): el enlace va al cuadro.
document.addEventListener("dragover", (ev) => ev.preventDefault());
document.addEventListener("drop", (ev) => { ev.preventDefault(); soltarEnlace(ev.dataTransfer); });
function soltarEnlace(datos) {
  const crudo = (datos && (datos.getData("text/uri-list") || datos.getData("text/plain"))) || "";
  const texto = crudo.trim().split("\n")[0].trim();  // si sueltan varios enlaces, solo el primero
  if (!pareceEnlace(texto)) return;
  $("enlace").value = texto;
  pedirVista(texto);
}
$("enlace").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") { ev.preventDefault(); if (estado.vista) encolar(true); else pedirVista($("enlace").value); }
});
let temporizadorEscritura;
$("enlace").addEventListener("input", () => {
  clearTimeout(temporizadorEscritura);
  if (!$("enlace").value.trim()) { estado.url = ""; limpiarVista(); mostrarError(""); return; }
  temporizadorEscritura = setTimeout(() => pedirVista($("enlace").value), 700);
});
for (const r of document.querySelectorAll("input[name=modo]")) {
  r.addEventListener("change", () => { estado.modoPreferido = modo(); ajustarCalidades(); });
}
$("btn-descargar").addEventListener("click", () => encolar(true));
$("btn-agregar").addEventListener("click", () => encolar(false));
$("btn-carpeta").addEventListener("click", async () => {
  const c = await api().elegir_carpeta();
  if (c) { $("carpeta").textContent = c; $("carpeta").title = c; }
});
$("btn-reproducir").addEventListener("click", async () => {
  if (!(await api().reproducir(estado.ultimoArchivo))) aviso("No se encontró el archivo. ¿Lo moviste o borraste?");
});
$("btn-abrir").addEventListener("click", () => api().abrir_carpeta(estado.ultimoArchivo));
$("btn-otro").addEventListener("click", () => {
  $("enlace").value = ""; estado.url = ""; limpiarVista(); ocultarListo(); $("enlace").focus();
});
$("tab-descargar").addEventListener("click", () => elegirPestana("descargar"));
$("tab-historial").addEventListener("click", () => elegirPestana("historial"));
document.querySelector(".pestanas").addEventListener("keydown", (ev) => {
  if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
  const historial = $("seccion-historial").hidden;
  elegirPestana(historial ? "historial" : "descargar");
  $(historial ? "tab-historial" : "tab-descargar").focus();
});
$("btn-ajustes").addEventListener("click", () => abrirAjustes(true));
$("btn-cerrar-ajustes").addEventListener("click", () => abrirAjustes(false));
$("btn-licencias").addEventListener("click", () => api().abrir_licencias());
$("btn-actualizar").addEventListener("click", async () => {
  const b = $("btn-actualizar");
  b.disabled = true;
  $("estado-actualizar").textContent = "Buscando…";
  try {
    $("estado-actualizar").textContent = await api().buscar_actualizacion();
    $("v-motor").textContent = await api().version_motor();
  } catch {
    $("estado-actualizar").textContent = "No se pudo buscar actualizaciones. Inténtalo más tarde.";
  } finally {
    b.disabled = false;
  }
});

// ---------- Más opciones (plegable): recordar si quedó abierto y resumir lo elegido ----------
function resumirOpciones() {
  const partes = [];
  const s = document.querySelector("input[name=subtitulos]:checked");
  if (s && s.value !== "no" && modo() !== "mp3") partes.push(s.value === "dentro" ? "Subtítulos dentro" : "Subtítulos aparte");
  const d = $("desde").value.trim(), h = $("hasta").value.trim();
  if (d || h) partes.push(`Recorte ${d || "0:00"}–${h || "final"}`);
  $("mas-resumen").textContent = partes.length ? `· ${partes.join(" · ")}` : "";
}
try { $("mas-opciones").open = localStorage.getItem("negi.masOpciones") === "1"; } catch { /* sin almacenamiento */ }
$("mas-opciones").addEventListener("toggle", () => {
  try { localStorage.setItem("negi.masOpciones", $("mas-opciones").open ? "1" : "0"); } catch { /* sin almacenamiento */ }
});
for (const el of document.querySelectorAll("input[name=subtitulos], input[name=modo], #desde, #hasta")) {
  el.addEventListener("input", resumirOpciones);
  el.addEventListener("change", resumirOpciones);
}
resumirOpciones();

window.addEventListener("pywebviewready", iniciar);
