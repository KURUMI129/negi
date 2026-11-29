// Aplica el último tema elegido antes de pintar, para que "Clásico" no muestre un destello de Miku × Teto al abrir.
// Solo acepta los dos nombres conocidos; app.js lo confirma después con los ajustes guardados.
try {
  const tema = localStorage.getItem("negi.tema");
  if (tema === "clasico" || tema === "miku-teto") document.documentElement.dataset.tema = tema;
} catch (e) { /* sin almacenamiento: se usa el tema de fábrica */ }
