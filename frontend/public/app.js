const byId = (id) => document.getElementById(id);
const ui = {
  modelo: byId("modelo"), buscar: byId("buscar"), orden: byId("orden"), cards: byId("jugadores"),
  predefinida: byId("predefinida"), seleccion: byId("lista-seleccion"), vacia: byId("seleccion-vacia"),
  predecirLote: byId("predecir-lote"), limpiar: byId("limpiar"), estadoLote: byId("estado-lote"),
  resultados: byId("resultados"), tabla: byId("tabla-resultados"), ficha: byId("ficha"),
  predecirUno: byId("predecir-uno"), seleccionarFicha: byId("seleccionar-ficha"), estadoFicha: byId("estado-ficha"),
};

const euros = new Intl.NumberFormat("es-ES", {style: "currency", currency: "EUR", maximumFractionDigits: 0});
const compacto = new Intl.NumberFormat("es-ES", {notation: "compact", maximumFractionDigits: 1});
const porcentaje = new Intl.NumberFormat("es-ES", {style: "percent", maximumFractionDigits: 1});
const fecha = new Intl.DateTimeFormat("es-ES", {dateStyle: "medium", timeZone: "UTC"});
const nombreOrden = new Intl.Collator("es");
const consulta = (texto) => texto.toLocaleLowerCase("es").normalize("NFD").replace(/\p{Diacritic}/gu, "");
const idDe = (jugador) => jugador.ficha.PLAYER_ID;
const formato = (valor, formateador) => valor == null ? "—" : formateador.format(valor);

let jugadores = [];
let selecciones = [];
let porId = new Map();
let fichaActiva;
let enviandoLote = false;
const seleccion = new Set();
const enviandoFichas = new Set();
const tarjetas = new Map();

function elemento(tipo, texto, clase) {
  const nodo = document.createElement(tipo);
  if (texto != null) nodo.textContent = texto;
  if (clase) nodo.className = clase;
  return nodo;
}

async function json(url, opciones) {
  let respuesta;
  try {
    respuesta = await fetch(url, opciones);
  } catch {
    throw new Error("Se perdió la conexión con el servicio.");
  }
  if (!respuesta.ok) {
    const error = await respuesta.json().catch(() => ({}));
    if (respuesta.status === 422 && Array.isArray(error.detail)) {
      const campos = error.detail.map((detalle) => detalle.loc?.slice(1).join(".")).filter(Boolean);
      throw new Error(`La API rechazó la ficha. Revisa ${campos.join(", ") || "los datos de entrada"}.`);
    }
    if (typeof error.detail === "string") throw new Error(error.detail);
    throw new Error(`El servicio respondió con HTTP ${respuesta.status}.`);
  }
  return respuesta.json();
}

function predecir(jugadores) {
  const cuerpo = Array.isArray(jugadores) ? jugadores.map((j) => j.ficha) : jugadores.ficha;
  return json(Array.isArray(cuerpo) ? "/api/predecir/lote" : "/api/predecir", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(cuerpo),
  });
}

function mensaje(nodo, texto = "", error = false) {
  nodo.textContent = texto;
  nodo.dataset.error = error;
}

function metricas(pares) {
  const lista = elemento("dl", null, "metros");
  for (const [nombre, valor] of pares) {
    const celda = elemento("div");
    celda.append(elemento("dt", nombre), elemento("dd", valor));
    lista.append(celda);
  }
  return lista;
}

function decision(prediccion) {
  const priorizar = prediccion.revision_prioritaria;
  return elemento("span", priorizar ? "Priorizar revisión" : "Mantener seguimiento",
    priorizar ? "decision prioridad" : "decision");
}

function version(prediccion) {
  return prediccion.respaldo ? "Regla de respaldo" : `Modelo v${prediccion.version_modelo}`;
}

function pintarSelecciones() {
  const activas = seleccion.size;
  byId("nav-count").textContent = activas;
  byId("seleccion-count").textContent = activas;
  ui.vacia.hidden = activas > 0;
  ui.predecirLote.disabled = activas === 0 || enviandoLote;
  ui.limpiar.hidden = activas === 0;
  ui.seleccion.replaceChildren();
  for (const id of seleccion) {
    const jugador = porId.get(id);
    const item = elemento("li", jugador.nombre);
    const quitar = elemento("button", "×");
    quitar.type = "button";
    quitar.setAttribute("aria-label", `Quitar a ${jugador.nombre} de la selección`);
    quitar.addEventListener("click", () => alternar(jugador));
    item.append(quitar);
    ui.seleccion.append(item);
  }
  for (const jugador of jugadores) {
    const boton = tarjetas.get(idDe(jugador)).querySelector(".pick");
    const marcada = seleccion.has(idDe(jugador));
    boton.setAttribute("aria-pressed", marcada);
    boton.setAttribute("aria-label", marcada ? `Quitar a ${jugador.nombre}` : `Añadir a ${jugador.nombre}`);
    boton.firstElementChild.textContent = marcada ? "✓" : "+";
  }
  if (fichaActiva) {
    const marcada = seleccion.has(idDe(fichaActiva));
    ui.seleccionarFicha.textContent = marcada ? "Quitar de selección" : "Añadir a selección";
    ui.seleccionarFicha.setAttribute("aria-pressed", marcada);
  }
}

function alternar(jugador) {
  const id = idDe(jugador);
  if (seleccion.has(id)) seleccion.delete(id);
  else seleccion.add(id);
  ui.predefinida.value = "";
  pintarSelecciones();
}

function crearTarjeta(jugador) {
  const {nombre, ficha} = jugador;
  const tarjeta = byId("tarjeta").content.firstElementChild.cloneNode(true);
  tarjeta.querySelector(".monograma").textContent = nombre.split(" ").map((parte) => parte[0]).join("");
  tarjeta.querySelector("h3").textContent = nombre;
  tarjeta.querySelector(".valuation").textContent = `${compacto.format(ficha.MARKET_VALUE_IN_EUR)} €`;
  tarjeta.querySelector(".player-meta").textContent = `${Math.floor(ficha.EDAD)} años · ${fecha.format(new Date(ficha.VALUATION_DATE))}`;
  const abrir = tarjeta.querySelector(".open");
  abrir.setAttribute("aria-label", `Abrir ficha de ${nombre}`);
  abrir.addEventListener("click", () => abrirFicha(jugador));
  tarjeta.querySelector(".pick").addEventListener("click", () => alternar(jugador));
  return tarjeta;
}

function mostrarCatalogo() {
  const visibles = jugadores.filter((jugador) => consulta(jugador.nombre).includes(consulta(ui.buscar.value.trim())));
  if (ui.orden.value === "valor") visibles.sort((a, b) => b.ficha.MARKET_VALUE_IN_EUR - a.ficha.MARKET_VALUE_IN_EUR);
  if (ui.orden.value === "nombre") visibles.sort((a, b) => nombreOrden.compare(a.nombre, b.nombre));
  byId("catalog-count").textContent = `${visibles.length} de ${jugadores.length} jugadores`;
  ui.cards.replaceChildren(...visibles.map((j) => tarjetas.get(idDe(j))));
  if (!visibles.length) ui.cards.append(elemento("p", "No hay resultados para esta búsqueda."));
}

function abrirFicha(jugador) {
  fichaActiva = jugador;
  const {nombre, ficha} = jugador;
  byId("nombre-ficha").textContent = nombre;
  byId("datos-ficha").replaceChildren(metricas([
    ["Fecha de valoración", fecha.format(new Date(ficha.VALUATION_DATE))],
    ["Valor de mercado", euros.format(ficha.MARKET_VALUE_IN_EUR)],
    ["Edad", `${Math.floor(ficha.EDAD)} años`],
    ["Minutos registrados en 180 días", ficha.MINUTOS_180D?.toLocaleString("es-ES") ?? "—"],
  ]));
  byId("resultado-ficha").replaceChildren();
  ui.predecirUno.disabled = enviandoFichas.has(idDe(jugador));
  mensaje(ui.estadoFicha, ui.predecirUno.disabled ? "Esperando respuesta de la API…" : "");
  pintarSelecciones();
  ui.ficha.showModal();
}

async function evaluarFicha() {
  const jugador = fichaActiva;
  const id = idDe(jugador);
  enviandoFichas.add(id);
  ui.predecirUno.disabled = true;
  const salida = byId("resultado-ficha");
  salida.replaceChildren();
  mensaje(ui.estadoFicha, "Esperando respuesta de la API…");
  const mismaFicha = () => ui.ficha.open && fichaActiva === jugador;
  try {
    const resultado = await predecir(jugador);
    if (!mismaFicha()) return;
    mensaje(ui.estadoFicha);
    salida.append(decision(resultado), metricas([
      ["Probabilidad de depreciación", formato(resultado.probabilidad, porcentaje)],
      ["Puntaje económico", formato(resultado.score_economico, euros)],
    ]));
    salida.append(elemento("p", version(resultado)), elemento("p", `ID ${resultado.id_prediccion}`, "pred-id"));
  } catch (error) {
    if (mismaFicha()) mensaje(ui.estadoFicha, error.message, true);
  } finally {
    enviandoFichas.delete(id);
    if (mismaFicha()) ui.predecirUno.disabled = false;
  }
}

async function evaluarLote() {
  const solicitados = [...seleccion].map((id) => porId.get(id));
  enviandoLote = true;
  ui.predecirLote.disabled = true;
  ui.resultados.hidden = true;
  mensaje(ui.estadoLote, `Evaluando ${solicitados.length} ${solicitados.length === 1 ? "valoración" : "valoraciones"}…`);
  try {
    const resultados = await predecir(solicitados);
    resultados.sort((a, b) => (b.score_economico ?? -1) - (a.score_economico ?? -1));
    ui.tabla.replaceChildren();
    for (const dato of resultados) {
      const fila = elemento("tr");
      const decisionCelda = elemento("td");
      decisionCelda.append(decision(dato));
      fila.append(elemento("td", porId.get(dato.PLAYER_ID).nombre),
        elemento("td", formato(dato.probabilidad, porcentaje)),
        elemento("td", formato(dato.score_economico, euros)),
        decisionCelda, elemento("td", dato.id_prediccion, "pred-id"));
      ui.tabla.append(fila);
    }
    const prioridad = resultados.filter((r) => r.revision_prioritaria).length;
    const metodo = resultados.some((r) => r.respaldo) ? "Lote con respaldo" : version(resultados[0]);
    const total = resultados.length === 1 ? "1 valoración" : `${resultados.length} valoraciones`;
    byId("resumen-lote").textContent = `${total} · ${prioridad} para revisión · ${metodo}`;
    mensaje(ui.estadoLote, "Lote registrado.");
    ui.resultados.hidden = false;
    byId("titulo-resultados").focus({preventScroll: true});
    ui.resultados.scrollIntoView({block: "start", behavior: "instant"});
  } catch (error) {
    mensaje(ui.estadoLote, error.message, true);
  } finally {
    enviandoLote = false;
    ui.predecirLote.disabled = seleccion.size === 0;
  }
}

ui.buscar.addEventListener("input", mostrarCatalogo);
ui.orden.addEventListener("change", mostrarCatalogo);
ui.predefinida.addEventListener("change", () => {
  if (ui.predefinida.value === "") return;
  seleccion.clear();
  for (const id of selecciones[Number(ui.predefinida.value)].jugadores) seleccion.add(id);
  pintarSelecciones();
});
ui.limpiar.addEventListener("click", () => {
  seleccion.clear();
  ui.predefinida.value = "";
  pintarSelecciones();
});
ui.predecirLote.addEventListener("click", evaluarLote);
ui.predecirUno.addEventListener("click", evaluarFicha);
ui.seleccionarFicha.addEventListener("click", () => alternar(fichaActiva));
byId("guia-desde-ficha").addEventListener("click", () => ui.ficha.close());

json("/api/modelo").then((modelo) => {
  ui.modelo.textContent = modelo.respaldo ? "Respaldo activo" : `Champion v${modelo.version}`;
  ui.modelo.dataset.estado = modelo.respaldo ? "error" : "activo";
}).catch(() => {
  ui.modelo.textContent = "API desconectada";
  ui.modelo.dataset.estado = "error";
});

json("/catalogo.json").then((catalogo) => {
  jugadores = catalogo.jugadores;
  selecciones = catalogo.selecciones;
  porId = new Map(jugadores.map((j) => [idDe(j), j]));
  jugadores.forEach((j) => tarjetas.set(idDe(j), crearTarjeta(j)));
  selecciones.forEach((grupo, i) => {
    ui.predefinida.add(new Option(`${grupo.nombre} (${grupo.jugadores.length})`, i));
  });
  ui.predefinida.disabled = false;
  mostrarCatalogo();
  pintarSelecciones();
}).catch(() => {
  byId("catalog-count").textContent = "Catálogo no disponible";
  ui.cards.append(elemento("p", "No se pudo cargar el catálogo local. Recarga la página para volver a intentarlo."));
});
