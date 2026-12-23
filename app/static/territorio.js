// ---------------------------------------------------------------- íconos del mapa (los comparten el mapa 2D y el minimapa 3D)
// Puertos, muelles y embarcaderos, entradas por tierra, minas, bancos y servicios públicos, en (X, Y) px con radio r px.
const COLOR_MINA_MAPA = { oro: "#e3b32c", carbon: "#1e1e1e", sal: "#f4f4f0", caliza: "#d9d6cc", arena: "#c7ad84" };
const SERV_MAPA = {               // letra, color
  tienda: ["T", "#c76b12"], iglesia: ["†", "#5b4a3a"], escuela: ["E", "#e0a526"], puesto_salud: ["+", "#d6453d"], hospital: ["H", "#b3261e"], alcaldia: ["A", "#6b4fa0"],
  estacion_policia: ["P", "#3e5a73"], inspeccion: ["I", "#58738c"], carcel: ["C", "#555"], banco: ["$", "#2e7d4f"] };
function iconoMapa(g, tipo, X, Y, r, chico) {
  g.save(); g.lineJoin = "round"; g.setLineDash([]);
  const borde = () => { g.lineWidth = Math.max(1.2, r / 4); g.strokeStyle = "#1e2b2f"; g.stroke(); };
  const caja = (col, rr) => { g.beginPath(); g.rect(X - rr, Y - rr, 2 * rr, 2 * rr); g.fillStyle = col; g.fill(); borde(); };
  const letra = (t, col) => { g.fillStyle = col; g.font = `700 ${Math.round(r * 1.45)}px system-ui, sans-serif`; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(t, X, Y + r * 0.08); };
  if (tipo === "puerto_mar" || tipo === "puerto_rio") {           // ancla blanca en un círculo azul
    g.beginPath(); g.arc(X, Y, r * 1.15, 0, 7); g.fillStyle = tipo === "puerto_mar" ? "#173f6b" : "#1f6b9b"; g.fill(); borde();
    g.strokeStyle = "#fff"; g.lineWidth = Math.max(1.2, r / 4.5); g.lineCap = "round";
    g.beginPath(); g.moveTo(X, Y - r * 0.65); g.lineTo(X, Y + r * 0.6); g.moveTo(X - r * 0.35, Y - r * 0.3); g.lineTo(X + r * 0.35, Y - r * 0.3); g.stroke();
    g.beginPath(); g.arc(X, Y + r * 0.05, r * 0.55, 0.15 * Math.PI, 0.85 * Math.PI); g.stroke();
  } else if (tipo === "muelle") {                                  // muelle (municipio) o embarcadero (vecinos): tabla sobre el agua
    const rr = chico ? r * 0.75 : r;
    caja(chico ? "#7fbfe0" : "#2f86c2", rr);
    g.fillStyle = "#fff"; g.fillRect(X - rr * 0.65, Y - rr * 0.18, rr * 1.3, rr * 0.36);
  } else if (tipo === "parada" || tipo === "terminal" || tipo === "estacion") {
    caja("#1e2b2f", r); g.fillStyle = "#fafbf9";
    if (tipo === "estacion") { g.fillRect(X - r * 0.6, Y - r * 0.35, r * 1.2, r * 0.2); g.fillRect(X - r * 0.6, Y + r * 0.15, r * 1.2, r * 0.2); }
    else if (tipo === "terminal") g.fillRect(X - r * 0.55, Y - r * 0.55, r * 1.1, r * 1.1);
    else g.fillRect(X - r * 0.45, Y - r * 0.45, r * 0.9, r * 0.9);
  } else if (tipo.startsWith("mina_")) {
    g.beginPath(); g.moveTo(X, Y - r); g.lineTo(X + r, Y); g.lineTo(X, Y + r); g.lineTo(X - r, Y); g.closePath();
    g.fillStyle = COLOR_MINA_MAPA[tipo.slice(5)] || "#888"; g.fill(); borde();
  } else if (SERV_MAPA[tipo]) {
    const [t, col] = SERV_MAPA[tipo];
    g.beginPath(); g.roundRect ? g.roundRect(X - r, Y - r, 2 * r, 2 * r, r * 0.3) : g.rect(X - r, Y - r, 2 * r, 2 * r);
    g.fillStyle = col; g.fill(); borde(); letra(t, "#fff");
  } else { g.beginPath(); g.arc(X, Y, r * 0.7, 0, 7); g.fillStyle = "#888"; g.fill(); borde(); }
  g.restore();
}
window.iconoMapa = iconoMapa;
window.SERV_MAPA = SERV_MAPA;

// ---------------------------------------------------------------- simulador de uso del territorio (pestaña Poblamiento)
// Usa el mapa abierto en el simulador (variable global `sim`). Todo lo de aquí vive en TER.
(() => {
  const TER = { mid: null, pid: null, estado: null, noticias: [], nNot: 0, verMapa: -1, tUso: 0, base: null, uso: null,
                vista: null, sondeo: null, marcando: false, puerta: null, tab: "noticias", filtro: "todas",
                cat: null, sel: ["poblacion", "ha_bosque", "precio_ext_cafe", "lluvia_12m_mm"], tSeries: 0, ficha: null,
                capas: { senderos: true, transporte: true, minas: true, servicios: true, tiendas: true, votos: false }, votos: null };
  try { Object.assign(TER.capas, JSON.parse(localStorage.getItem("ter_capas") || "{}")); } catch (e) {}
  window.TER = TER;
  const q = id => document.getElementById(id);
  const nf = (v, d = 0) => (v == null || !isFinite(v)) ? "—" : Number(v).toLocaleString("es", { minimumFractionDigits: d, maximumFractionDigits: d });
  const escT = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fecha = s => `Año ${Math.floor(s / 52)}, semana ${s % 52 + 1}`;
  const api = (ruta, op) => fetch(`/api/territorio/${TER.mid}${ruta}`, op).then(async r => { const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || r.statusText); return j; });
  // caminos: [color, ancho, raya]
  const CAMINOS = [null, ["#f3ead2", 1.4, [4, 3]], ["#f1d79c", 2.0, []], ["#f2a33a", 2.8, []], ["#e8402a", 3.6, []]];
  const NOM_CAMINO = ["", "Trocha", "Camino de herradura", "Camino carreteable", "Carretera"];
  const COLOR_EVENTO = { "inundación": "#2f6e9e", "deslizamiento": "#8b5a2b", "incendio": "#d2451e", "plaga": "#7a4fa0",
                         "epidemia": "#3f8f5a", "helada": "#7fb3d8", "sequía": "#c9a227" };
  const COLOR_MINA = { oro: "#e3b32c", carbon: "#1e1e1e", sal: "#f4f4f0", caliza: "#d9d6cc", arena: "#c7ad84" };

  function armar() {
    const m = q("vista-territorio");
    m.innerHTML = `<div class="ter">
      <aside class="panel izq">
        <section class="ter-sec" id="ter-mapa-sec"><h2>Poblamiento</h2><p class="nota" id="ter-mapa-txt"></p></section>
        <section class="ter-sec" id="ter-juego" hidden>
          <div class="ter-reloj"><span class="anio" id="ter-anio">Año 0</span><span class="sem" id="ter-sem"></span></div>
          <div class="ter-controles">
            <button class="boton ter-play" id="ter-play">Avanzar</button>
            <div class="segmentos" id="ter-vel" role="group" aria-label="Velocidad">
              <button type="button" data-v="lenta" aria-pressed="false" title="Una semana por segundo">Lenta</button>
              <button type="button" data-v="normal" aria-pressed="true" title="Cuatro semanas por segundo">Normal</button>
              <button type="button" data-v="rapida" aria-pressed="false" title="Lo más rápido que dé el equipo">Rápida</button>
            </div>
            <button class="boton claro" id="ter-3d" title="Recorrer en 3D el territorio tal como está en esta semana">Ver en 3D</button>
          </div>
          <p class="nota" id="ter-ritmo"></p>
          <div class="ter-cifras" id="ter-cifras"></div>
        </section>
        <section class="ter-sec"><h2>Partidas de este mapa</h2><div id="ter-partidas"><p class="nota">Cargando…</p></div></section>
        <section class="ter-sec" id="ter-nueva">
          <h2>Partida nueva</h2>
          <p class="nota">El territorio empieza vacío. Por la puerta llegan las primeras familias; desde ahí todo pasa solo. Tú solo avanzas o paras el tiempo.</p>
          <label class="fila">Nombre <input id="ter-f-nombre" maxlength="80" placeholder="Partida"></label>
          <label class="fila">Familias que llegan primero <input id="ter-f-colonos" type="number" min="1" max="200" value="8"></label>
          <label class="fila">Puerta <select id="ter-f-tipo"><option value="auto">La mejor salida del mapa</option><option value="puerto">Puerto (marítimo o fluvial)</option><option value="parada">Parada de mulas</option><option value="terminal">Terminal terrestre</option><option value="estacion">Estación de tren</option></select></label>
          <p class="nota" id="ter-f-puerta-txt">La puerta va en la mejor salida del mapa: un puerto si hay mar o río navegable, o la tierra del borde más baja y plana.</p>
          <button class="boton claro peque" id="ter-f-puerta">Marcar la puerta en el mapa</button>
          <label class="fila">Precios de afuera <select id="ter-f-precios"><option value="volatil">Con altibajos fuertes</option><option value="estable">Más estables</option></select></label>
          <label class="fila">Cambio climático <select id="ter-f-clima"><option value="1">+3 °C en 100 años</option><option value="0.5">+1,5 °C en 100 años</option><option value="1.5">+4,5 °C en 100 años</option><option value="0">Sin cambio climático</option></select></label>
          <label class="fila">Semilla <input id="ter-f-semilla" type="number" min="1" placeholder="al azar"></label>
          <button class="boton ancho" id="ter-f-crear">Crear partida</button>
          <p class="nota" id="ter-f-msg"></p>
        </section>
      </aside>
      <section class="ter-hoja" id="ter-hoja">
        <canvas id="ter-canvas"></canvas>
        <div class="ter-vacio" id="ter-vacio" hidden></div>
        <div class="ter-zoom"><button id="ter-mas" title="Acercar">+</button><button id="ter-menos" title="Alejar">−</button><button id="ter-todo" title="Ver todo el mapa">⤢</button></div>
        <div class="ter-capas" id="ter-capas" hidden><b>Capas</b>
          <label title="De cada casa, mina o muelle al camino más cercano"><input type="checkbox" data-capa="senderos">Senderos</label>
          <label title="Puertos, muelles, embarcaderos y las entradas por tierra"><input type="checkbox" data-capa="transporte">Puertos y entradas</label>
          <label title="Minas abiertas y yacimientos descubiertos"><input type="checkbox" data-capa="minas">Minas</label>
          <label title="Escuelas, puestos de salud, alcaldía, policía, hospital y bancos"><input type="checkbox" data-capa="servicios">Servicios y bancos</label>
          <label title="Tiendas: compran afuera y venden en el pueblo"><input type="checkbox" data-capa="tiendas">Tiendas</label>
          <label title="Cada casa del color del partido por el que más votaron sus adultos (gris: nadie votó), y el resultado de cada pueblo"><input type="checkbox" data-capa="votos">Votos</label>
          <select id="ter-eleccion" hidden title="Elección que se muestra"></select>
        </div>
        <div class="ter-leyenda" id="ter-leyenda"></div>
        <div class="ter-votos-caja" id="ter-votos-caja" hidden></div>
        <div class="ter-aviso" id="ter-aviso" hidden></div>
      </section>
      <aside class="panel der">
        <div class="ter-tabs" role="tablist">
          <button role="tab" data-t="noticias" aria-selected="true">Noticias</button>
          <button role="tab" data-t="series" aria-selected="false">Series</button>
          <button role="tab" data-t="riesgo" aria-selected="false">Riesgo</button>
          <button role="tab" data-t="familias" aria-selected="false">Familias</button>
          <button role="tab" data-t="ficha" aria-selected="false">Ficha</button>
        </div>
        <div class="ter-cuerpo" id="ter-cuerpo"></div>
      </aside></div>`;
    q("ter-play").onclick = () => TER.pid && control(TER.estado && TER.estado.corriendo ? "pausa" : "play");
    q("ter-vel").querySelectorAll("button").forEach(b => b.onclick = () => {
      q("ter-vel").querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b));
      if (TER.pid) api(`/${TER.pid}/control`, post({ accion: "velocidad", velocidad: b.dataset.v }));
    });
    q("ter-f-crear").onclick = crear;
    q("ter-3d").onclick = verEn3D;
    q("ter-f-puerta").onclick = () => { TER.marcando = !TER.marcando; q("ter-canvas").classList.toggle("marcando", TER.marcando);
      aviso(TER.marcando ? "Haz clic en el mapa donde va la puerta (mejor cerca de un borde; queda en tierra firme a unos 100 m adentro)." : ""); };
    document.querySelectorAll(".ter-tabs button").forEach(b => b.onclick = () => pestana(b.dataset.t));
    q("ter-capas").querySelectorAll("[data-capa]").forEach(c => {
      c.checked = !!TER.capas[c.dataset.capa];
      c.onchange = () => { TER.capas[c.dataset.capa] = c.checked; try { localStorage.setItem("ter_capas", JSON.stringify(TER.capas)); } catch (e) {}
        if (c.dataset.capa === "votos") pedirVotos(); dibujar(); };
    });
    q("ter-mas").onclick = () => zoom(1.5); q("ter-menos").onclick = () => zoom(1 / 1.5); q("ter-todo").onclick = () => { TER.vista = null; dibujar(); };
    eventosMapa();
    new ResizeObserver(() => dibujar()).observe(q("ter-hoja"));
  }
  const post = d => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) });
  function aviso(t) { const a = q("ter-aviso"); a.textContent = t; a.hidden = !t; }

  // ------------------------------------------------------------ abrir la pestaña
  window.abrirTerritorio = async function () {
    if (!q("ter-canvas")) armar();
    if (window.PARTIDA3D) window.salirPartida3D();
    if (window.MAPA_ABRIENDO) {                                   // un mapa se está abriendo: no mostrar las partidas del anterior
      q("ter-mapa-txt").textContent = "Abriendo el mapa… en un momento aparecen sus partidas.";
      q("ter-partidas").innerHTML = ""; q("ter-nueva").hidden = true; q("ter-juego").hidden = true;
      const esperado = window.MAPA_ABRIENDO;
      const reintentar = () => { if (q("vista-territorio").hidden) return;
        if (window.MAPA_ABRIENDO === esperado) setTimeout(reintentar, 700); else window.abrirTerritorio(); };
      setTimeout(reintentar, 700);
      return;
    }
    const mid = typeof sim !== "undefined" ? sim : null;
    if (!mid) {
      q("ter-mapa-txt").textContent = "Abre un mapa en Terreno o en Mis mapas para poblarlo.";
      q("ter-vacio").hidden = false; q("ter-vacio").textContent = "No hay un mapa abierto.";
      q("ter-partidas").innerHTML = ""; q("ter-nueva").hidden = true; return;
    }
    q("ter-nueva").hidden = false; q("ter-vacio").hidden = true;
    const nombre = (typeof info !== "undefined" && info && info.nombre) || mid;
    q("ter-mapa-txt").textContent = `Mapa: ${nombre}`;
    if (TER.mid !== mid) {
      TER.mid = mid; TER.pid = null; TER.estado = null; TER.base = null; TER.uso = null; TER.vista = null; TER.puerta = null;
      q("ter-juego").hidden = true; pintarCuerpo();
      const im = new Image(); im.onload = () => { TER.base = im; dibujar(); }; im.src = `/api/capa/${mid}/satelite.png`;
    }
    await listar();
    pintarCuerpo(); dibujar();
  };

  async function listar() {
    try {
      const j = await api("/partidas");
      const ps = j.partidas || [];
      q("ter-partidas").innerHTML = ps.length ? ps.map(p => `<div class="ter-partida ${p.pid === TER.pid ? "activa" : ""}">
          <b>${escT(p.nombre)}</b><span class="acc"><button class="boton claro peque" data-abrir="${p.pid}">${p.pid === TER.pid ? "Abierta" : "Abrir"}</button>
          <button class="boton claro peque" data-borrar="${p.pid}" title="Borrar la partida">×</button></span>
          <span class="meta">${fecha(p.semana || 0)} · ${nf(p.poblacion || 0)} habitantes${p.corriendo ? " · corriendo" : ""}</span></div>`).join("")
        : `<p class="nota">Todavía no hay partidas en este mapa.</p>`;
      q("ter-partidas").querySelectorAll("[data-abrir]").forEach(b => b.onclick = () => abrir(b.dataset.abrir));
      q("ter-partidas").querySelectorAll("[data-borrar]").forEach(b => b.onclick = async () => {
        const p = ps.find(x => x.pid === b.dataset.borrar);
        if (!confirm(`¿Borrar la partida «${p ? p.nombre : ""}»? No se puede deshacer.`)) return;
        await fetch(`/api/territorio/${TER.mid}/${b.dataset.borrar}`, { method: "DELETE" });
        if (TER.pid === b.dataset.borrar) { TER.pid = null; q("ter-juego").hidden = true; TER.uso = null; dibujar(); }
        listar();
      });
    } catch (e) { q("ter-partidas").innerHTML = `<p class="nota">${escT(e.message)}</p>`; }
  }

  async function crear() {
    const d = { nombre: q("ter-f-nombre").value || "Partida", colonos_iniciales: +q("ter-f-colonos").value || 8,
                tipo_puerta: q("ter-f-tipo").value, precios: q("ter-f-precios").value, cambio_climatico: +q("ter-f-clima").value };
    if (q("ter-f-semilla").value) d.semilla = +q("ter-f-semilla").value;
    if (TER.puerta) { d.puerta_x = TER.puerta[0]; d.puerta_y = TER.puerta[1]; }
    q("ter-f-msg").textContent = "Preparando el territorio (árboles, suelos, rutas)…"; q("ter-f-crear").disabled = true;
    try {
      const j = await api("/partidas", post(d));
      q("ter-f-msg").textContent = ""; TER.puerta = null; q("ter-f-puerta-txt").textContent = "La puerta va en la mejor salida del mapa: un puerto si hay mar o río navegable, o la tierra del borde más baja y plana.";
      await abrir(j.pid);
    } catch (e) { q("ter-f-msg").textContent = e.message; }
    q("ter-f-crear").disabled = false;
  }

  async function abrir(pid) {
    TER.pid = pid; TER.noticias = []; TER.nNot = 0; TER.verMapa = -1; TER.uso = null; TER.cat = null; TER.ficha = null;
    TER.votos = null; TER.votosK = null; setTimeout(() => pedirVotos(), 1500);
    TER.estado = null; TER.errSondeo = null; TER.fam = null; TER.resalta = null;
    q("ter-juego").hidden = false;
    listar();
    // una partida grande tarda minutos en cargar la primera vez: se avisa, y si falla se dice por qué
    aviso("Abriendo la partida… Las partidas grandes pueden tardar unos minutos en cargar la primera vez.");
    q("ter-partidas").querySelectorAll("[data-abrir]").forEach(b => { if (b.dataset.abrir === pid) { b.textContent = "Abriendo…"; b.disabled = true; } });
    await sondear(true);
    if (TER.pid !== pid) return;
    if (TER.errSondeo) aviso(`No se pudo abrir la partida: ${TER.errSondeo}`);
    else aviso("");
    listar(); pintarCuerpo();
  }

  // ------------------------------------------------------------ vista 3D de la partida (en la pestaña Terreno)
  async function verEn3D() {
    if (!TER.pid) return;
    if (TER.estado && TER.estado.corriendo) await control("pausa");
    aviso("Preparando el territorio en 3D…");
    const d = await api(`/${TER.pid}/vista3d`);
    if (!window.PARTIDA3D) window.RED_MAPA = RED;                 // la red del mapa queda guardada aparte
    window.PARTIDA3D = { mid: TER.mid, pid: TER.pid, casas: d.casas, servicios: d.servicios, pueblos: d.pueblos, semana: d.semana, nombre: d.nombre, anio: d.anio,
                         animales: d.animales, especies: d.especies, edificios: d.edificios || [], calles: d.calles || [],
                         plazas: d.plazas || [], reses: d.reses || [], canales: d.canales || [], senderos: d.senderos || [], canoas: d.canoas || [],
                         obras: d.obras || [], bancos: d.bancos || [], tiendas: d.tiendas || [] };
    {                                                             // el uso del suelo, para el minimapa de primera persona
      const P3 = window.PARTIDA3D, im = new Image();
      im.onload = () => { if (window.PARTIDA3D === P3) P3.usoIm = im; };
      im.src = `/api/territorio/${TER.mid}/${TER.pid}/uso.png?n=2000&v=${d.semana}`;
    }
    if (typeof FA !== "undefined" && FA.grupos) FA.grupos.clear();          // la fauna del 3D pasa a ser la de la partida
    RED = { vias: d.vias, nodos: [], ver: (RED.ver || 0) + 1 };
    G3.grafo = null; G3.rejVia = null; G3.zonas = null;
    aviso("");
    irA("simulador");
    await abrir3D();
    $("estado").textContent = `${d.nombre} · año ${d.anio} · vista 3D de la partida (vuelve a Poblamiento para seguirla)`;
  }
  window.salirPartida3D = function () {
    if (!window.PARTIDA3D) return;
    const mismo = window.PARTIDA3D.mid === sim;
    window.PARTIDA3D = null;
    if (typeof FA !== "undefined" && FA.grupos) FA.grupos.clear();
    if (window.RED_MAPA && mismo) { RED = window.RED_MAPA; RED.ver = (RED.ver || 0) + 1; window.RED_MAPA = null; }
    G3.grafo = null; G3.rejVia = null; G3.zonas = null;
    if (G3.on) abrir3D();
  };

  async function control(accion) {
    const vel = q("ter-vel").querySelector('[aria-pressed="true"]').dataset.v;
    const r = await api(`/${TER.pid}/control`, post({ accion, velocidad: vel }));
    if (r && r.ok === false && r.error) aviso(r.error);
    else if (accion === "pausa") { aviso("Partida guardada."); setTimeout(() => aviso(""), 2500); }
    sondear(true);
  }

  // ------------------------------------------------------------ sondeo del estado
  async function sondear(forzar) {
    clearTimeout(TER.sondeo);
    if (!TER.pid || q("vista-territorio").hidden && !forzar) { TER.sondeo = setTimeout(sondear, 2000); return; }
    try {
      const e = await api(`/${TER.pid}/estado?noticias_desde=${TER.nNot}`);
      TER.estado = e; TER.errSondeo = null;
      if (e.noticias.length) { TER.noticias.push(...e.noticias); TER.nNot = e.n_noticias; if (TER.tab === "noticias") pintarCuerpo(); }
      pintarJuego(e);
      const meta = document.querySelector(".ter-partida.activa .meta");
      if (meta) meta.textContent = `${fecha(e.resumen.semana)} · ${nf(e.resumen.poblacion)} habitantes${e.corriendo ? " · corriendo" : ""}`;
      if (e.ver_mapa !== TER.verMapa && Date.now() - TER.tUso > (e.corriendo ? 1500 : 0)) cargarUso(e.ver_mapa);
      else dibujar();
      if (TER.tab === "series" && Date.now() - TER.tSeries > 3000) pintarSeries();
      if (TER.tab === "riesgo" && e.corriendo && Date.now() - (TER.tRiesgo || 0) > 4000) pintarRiesgo();
    } catch (err) { TER.errSondeo = err.message; aviso(err.message); }
    TER.sondeo = setTimeout(sondear, TER.estado && TER.estado.corriendo ? 1000 : 4000);
  }
  function cargarUso(ver) {
    TER.tUso = Date.now();
    const im = new Image();
    im.onload = () => { TER.uso = im; TER.verMapa = ver; dibujar(); };
    im.src = `/api/territorio/${TER.mid}/${TER.pid}/uso.png?v=${ver}`;
    if (TER.capas.votos) pedirVotos(TER.votosK);                 // (una elección nueva aparece en la lista)
    api(`/${TER.pid}/leyenda`).then(pintarLeyenda).catch(() => {});
  }
  // la leyenda muestra solo lo que hay en el mapa (cada cultivo con su color y su área), de más a menos
  function pintarLeyenda(L) {
    const el = q("ter-leyenda"); if (!el || !L) return;
    const usos = (L.usos || []).map(([t, c, ha]) => `<span title="${ha == null ? "" : nf(ha, ha < 10 ? 1 : 0) + " ha"}"><i style="background:${c}"></i>${escT(t)}${ha == null ? "" : ` <small>${nf(ha, ha < 10 ? 1 : 0)} ha</small>`}</span>`);
    const cam = (L.caminos || []).map(n => { const c = CAMINOS[n]; return `<span><i style="height:${Math.max(2, c[1])}px;width:16px;border-radius:0;background:${c[0]}"></i>${NOM_CAMINO[n]}</span>`; });
    if (cam.length) {
      cam.push(`<span title="Lo abren los vecinos con jornales; se ve punteado hasta que lo terminan"><i style="height:0;width:16px;border-radius:0;border-top:2px dotted rgba(30,43,47,.75);background:none"></i>Trocha en obra</span>`);
      cam.push(`<span title="De cada casa, mina o muelle al camino más cercano"><i style="height:0;width:16px;border-radius:0;border-top:2px dashed #7a5230;background:none"></i>Sendero</span>`);
      if (TER.estado && TER.estado.f2 && (TER.estado.f2.canoas || []).length)
        cam.push(`<span title="El sendero llega a la orilla y el agua (lago, mar o río de 8 m o más) se cruza en canoa"><i style="height:0;width:16px;border-radius:0;border-top:2px dotted #3d78b0;background:none"></i>Cruce en canoa</span>`);
    }
    const f2 = TER.estado && TER.estado.f2, ic = (tipo, txt, chico) => {
      const c = document.createElement("canvas"); c.width = c.height = 32; const g = c.getContext("2d"); iconoMapa(g, tipo, 16, 16, 11, chico);
      return `<span><img src="${c.toDataURL()}" width="14" height="14" alt="">${txt}</span>`; };
    if (f2) {
      const tiposO = new Set((f2.obras || []).map(o => o.tipo + (o.chico ? "*" : "")));
      const NOM_O = { puerto_mar: "Puerto marítimo", puerto_rio: "Puerto fluvial", "muelle": "Muelle (municipio)", "muelle*": "Embarcadero (vecinos)",
                      parada: "Parada de mulas", terminal: "Terminal terrestre", estacion: "Estación de tren" };
      for (const t of Object.keys(NOM_O)) if (tiposO.has(t)) cam.push(ic(t.replace("*", ""), NOM_O[t], t.endsWith("*")));
      const NOM_S = { escuela: "Escuela", puesto_salud: "Puesto de salud", hospital: "Hospital", alcaldia: "Alcaldía", estacion_policia: "Policía",
                      inspeccion: "Inspección", carcel: "Cárcel" };
      const tiposS = new Set((f2.servicios || []).map(s_ => s_.tipo));
      for (const t of Object.keys(NOM_S)) if (tiposS.has(t)) cam.push(ic(t, NOM_S[t]));
      if ((f2.bancos || []).length) cam.push(ic("banco", "Banco"));
      if ((f2.tiendas || []).length) cam.push(ic("tienda", "Tienda"));
      if ((f2.minas || []).length) cam.push(ic("mina_oro", "Mina (color según el mineral)"));
    }
    el.innerHTML = usos.join("") + cam.join("") || `<span class="nota">Todavía no hay nada sembrado.</span>`;
  }
  function pintarJuego(e) {
    const r = e.resumen;
    q("ter-anio").textContent = `Año ${r.anio}`;
    q("ter-sem").textContent = `semana ${r.semana_anio + 1} de 52`;
    q("ter-play").textContent = e.corriendo ? "Pausar" : "Avanzar";
    q("ter-vel").querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === e.velocidad));
    const guardada = e.guardada ? ` Guardada hace ${nf(Math.max(0, (Date.now() / 1000 - e.guardada) / 60))} min.` : "";
    q("ter-ritmo").textContent = e.error ? `Se detuvo por un error: ${e.error}`
      : e.error_guardado ? `No se pudo guardar (${e.error_guardado}); se reintenta cada 2 minutos.`
      : (e.corriendo && e.ms_paso ? `Cada semana tarda ${nf(e.ms_paso)} ms en calcularse.` : "") + guardada;
    const c = [["Habitantes", nf(r.poblacion)], ["Hogares", nf(r.hogares)], ["Asentamientos", nf(r.asentamientos)],
               ["Monte", `${nf(r.ha_monte)} ha`], ["Cultivos", `${nf(r.ha_cultivo)} ha`], ["Potreros", `${nf(r.ha_potrero)} ha`],
               ["Jornal", `$${nf(r.salario, 2)}`], ["Hogares con hambre", `${nf(r.hambre_pct)} %`],
               ["Lluvia del último año", `${nf(r.lluvia_12m)} mm`], ["Calentamiento", `+${nf(r.calentamiento, 2)} °C`],
               ["Desigualdad (Gini)", nf(r.gini, 2)], ["Árboles", nf(r.arboles)],
               ["Pérdida anual esperada", `$${nf(r.pae)}`], ["Caminos", `${nf(r.km_caminos, 1)} km`],
               ["Municipio", r.municipio ? escT(r.municipio) : "todavía no"], ["Tesoro municipal", r.municipio ? `$${nf(r.tesoro)}` : "—"]];
    q("ter-cifras").innerHTML = c.map(([t, v]) => `<div><span class="v">${v}</span><span class="e">${t}</span></div>`).join("");
  }

  // ------------------------------------------------------------ mapa
  function vistaInicial(W, H) {
    const e = TER.estado, Lx = e ? e.Lx : (typeof info !== "undefined" && info ? info.L_km : 10), Ly = e ? e.Ly : (typeof info !== "undefined" && info ? (info.L_km_y || info.L_km) : 10);
    const s = Math.min(W / Lx, H / Ly) * 0.96;
    return { s, ox: (W - Lx * s) / 2, oy: (H - Ly * s) / 2, Lx, Ly };
  }
  // capa de votos: los votos de una elección (la última, o la elegida) por casa y por pueblo
  async function pedirVotos(k) {
    const sel = q("ter-eleccion");
    if (!TER.capas.votos || !TER.pid) { if (sel) sel.hidden = true; TER.votos = null; return; }
    try {
      const d = await api(`/${TER.pid}/votos${k != null ? `?k=${k}` : ""}`);
      TER.votos = d && d.casas ? d : null;
      if (sel && d && d.elecciones) {
        sel.innerHTML = d.elecciones.length ? d.elecciones.map(e => `<option value="${e.k}"${e.k === d.k ? " selected" : ""}>Año ${e.anio}: gana el ${escT(e.gana)}${e.con_mapa ? "" : " (sin mapa)"}</option>`).join("")
          : `<option>Todavía no hay elecciones</option>`;
        sel.hidden = false;
        sel.onchange = () => { TER.votosK = +sel.value === d.elecciones.length - 1 ? null : +sel.value; pedirVotos(TER.votosK); };
      }
    } catch (e) { TER.votos = null; }
    dibujar();
  }
  function dibujarVotos(g, P) {
    const V = TER.votos; if (!V) return;
    const col = k => (V.partidos[k] || {}).color || "#8a8f8c";
    const r = Math.min(5, 1.6 + (TER.vista ? TER.vista.s : 100) / 700);
    for (const [x, y, k, n, abst] of V.casas) {
      const [X, Y] = P(x, y);
      g.beginPath(); g.arc(X, Y, r, 0, 6.283); g.fillStyle = k ? col(k) : "#b7bbb8"; g.globalAlpha = k ? 0.9 : 0.6; g.fill();
      g.globalAlpha = 1; g.lineWidth = 0.8; g.strokeStyle = "rgba(250,251,249,.9)"; g.stroke();
    }
    // el resultado de cada pueblo: un anillo con la parte de cada partido (y el gris de los que no votaron)
    for (const pu of V.pueblos) {
      if (pu.x == null) continue;
      const [X, Y] = P(pu.x, pu.y), tot = Object.values(pu.votos).reduce((a, b) => a + b, 0) + pu.abstencion;
      if (!tot) continue;
      let a0 = -Math.PI / 2;
      const R = 17, w = 7;
      for (const [k, v] of [...Object.entries(pu.votos).sort((a, b) => b[1] - a[1]), ["", pu.abstencion]]) {
        const a1 = a0 + 2 * Math.PI * v / tot;
        g.beginPath(); g.arc(X, Y - 26, R, a0, a1); g.lineWidth = w; g.strokeStyle = k ? col(k) : "#c9cdca"; g.stroke();
        a0 = a1;
      }
      const top = Object.entries(pu.votos).sort((a, b) => b[1] - a[1])[0];
      if (top) {
        const vot = tot - pu.abstencion;
        g.font = "600 10px Archivo, sans-serif"; g.textAlign = "center";
        g.fillStyle = "#1e2b2f"; g.fillText(`${Math.round(100 * top[1] / Math.max(1, vot))}%`, X, Y - 26); g.textAlign = "left";
      }
    }
  }
  function leyendaVotos() {
    const V = TER.votos; if (!V || !TER.capas.votos) return "";
    const tot = Math.max(1, V.votantes), filas = Object.entries(V.votos).sort((a, b) => b[1] - a[1])
      .map(([k, v]) => `<div><i style="background:${V.partidos[k].color}"></i>${escT(V.partidos[k].nombre)} <b>${Math.round(100 * v / tot)} %</b></div>`).join("");
    const pueblos = V.pueblos.slice().sort((a, b) => (b.x != null) - (a.x != null)).map(pu => {
      const vot = Object.values(pu.votos).reduce((a, b) => a + b, 0), top = Object.entries(pu.votos).sort((a, b) => b[1] - a[1])[0];
      return top ? `<div>${escT(pu.nombre)}: <span style="color:${V.partidos[top[0]].color}">${escT(V.partidos[top[0]].nombre)}</span> ${Math.round(100 * top[1] / Math.max(1, vot))} % · votó el ${Math.round(100 * vot / Math.max(1, vot + pu.abstencion))} %</div>` : ""; }).join("");
    return `<div class="ter-votos"><b>Elección del año ${V.anio}</b> · alcalde: ${escT(V.alcalde)}${filas}<div><i style="background:#b7bbb8"></i>Nadie votó en la casa</div>
      <small>Votó el ${Math.round(100 * V.votantes / Math.max(1, V.adultos))} % de ${V.adultos} adultos.</small>${pueblos}</div>`;
  }
  function dibujar() {
    const cv = q("ter-canvas"); if (!cv) return;
    const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (!W || !H) return;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.fillStyle = "#d9ded9"; g.fillRect(0, 0, W, H);
    if (!TER.vista) TER.vista = vistaInicial(W, H);
    const v = TER.vista, wx = v.Lx * v.s, wy = v.Ly * v.s;
    if (TER.base) { g.imageSmoothingEnabled = v.s * v.Lx / TER.base.width < 2; g.drawImage(TER.base, v.ox, v.oy, wx, wy); }
    if (TER.uso && TER.pid) { g.imageSmoothingEnabled = false; g.drawImage(TER.uso, v.ox, v.oy, wx, wy); }
    g.strokeStyle = "rgba(30,43,47,.35)"; g.lineWidth = 1; g.strokeRect(v.ox, v.oy, wx, wy);
    const P = (x, y) => [v.ox + x * v.s, v.oy + (v.Ly - y) * v.s];
    const f2 = TER.estado && TER.pid ? TER.estado.f2 : null;
    if (f2) {
      g.lineCap = "round"; g.lineJoin = "round";
      const hayTrazos = f2.trazados && f2.trazados.length;
      // senderos de las casas, a cualquier zoom: los mismos que cobra la economía. De lejos van como una línea fina
      // continua; de cerca, punteados con su borde claro
      if (f2.senderos && TER.capas.senderos) {
        const trazo = () => { g.beginPath(); for (const xy of f2.senderos) xy.forEach(([x, y], k) => { const [X, Y] = P(x, y); k ? g.lineTo(X, Y) : g.moveTo(X, Y); }); g.stroke(); };
        if (v.s > 450) {
          g.setLineDash([]); g.strokeStyle = "rgba(250, 246, 236, .8)"; g.lineWidth = 3.2; trazo();
          g.setLineDash([4, 3]); g.strokeStyle = "#7a5230"; g.lineWidth = 1.6; trazo(); g.setLineDash([]);
        } else {
          g.setLineDash([]); g.strokeStyle = "rgba(122, 82, 48, .85)"; g.lineWidth = Math.max(0.8, Math.min(1.4, v.s / 300)); trazo();
        }
        // cruces en canoa: el sendero llega a la orilla y sigue del otro lado; sobre el agua, una línea punteada
        // clara con una pinta en cada orilla (donde se embarca)
        if (f2.canoas && f2.canoas.length) {
          g.setLineDash([2, 3]); g.strokeStyle = "rgba(190, 228, 255, .95)"; g.lineWidth = v.s > 450 ? 1.6 : 1.0;
          g.beginPath(); for (const [[xa, ya], [xb, yb]] of f2.canoas) { const [X1, Y1] = P(xa, ya), [X2, Y2] = P(xb, yb); g.moveTo(X1, Y1); g.lineTo(X2, Y2); } g.stroke();
          g.setLineDash([]);
          if (v.s > 250) { g.fillStyle = "#7a5230"; for (const c of f2.canoas) for (const [x, y] of c) { const [X, Y] = P(x, y); g.beginPath(); g.arc(X, Y, v.s > 450 ? 2.4 : 1.6, 0, 7); g.fill(); } }
        }
      }
      if (hayTrazos) g.globalAlpha = 0.35;               // (partidas viejas) la rejilla queda tenue debajo de los caminos
      for (const nivel of [1, 2, 3, 4]) {
        const est = CAMINOS[nivel], segs = f2.caminos.filter(c => c[4] === nivel && !c[6]);
        if (!segs.length) continue;
        const trazo = () => { g.beginPath(); for (const c of segs) { const [x1, y1] = P(c[0], c[1]), [x2, y2] = P(c[2], c[3]); g.moveTo(x1, y1); g.lineTo(x2, y2); } g.stroke(); };
        g.setLineDash([]); g.strokeStyle = "rgba(30,43,47,.6)"; g.lineWidth = est[1] + 1.6; trazo();   // borde oscuro: se lee sobre cualquier cultivo
        g.setLineDash(est[2]); g.strokeStyle = est[0]; g.lineWidth = est[1]; trazo();
      }
      g.globalAlpha = 1;
      if (hayTrazos) {
        for (const nivel of [1, 2, 3, 4]) {
          const est = CAMINOS[nivel];
          for (const t of f2.trazados.filter(t => t.nivel === nivel)) {
            const linea = () => { g.beginPath(); t.xy.forEach(([x, y], k) => { const [X, Y] = P(x, y); k ? g.lineTo(X, Y) : g.moveTo(X, Y); }); g.stroke(); };
            if (t.estado === "construyendo") {            // trocha en obra: punteada y tenue
              g.setLineDash([2, 5]); g.strokeStyle = "rgba(30,43,47,.75)"; g.lineWidth = 2; linea(); continue;
            }
            if (t.tren) {
              g.setLineDash([]); g.strokeStyle = "#1e2b2f"; g.lineWidth = 4; linea();
              g.setLineDash([6, 6]); g.strokeStyle = "#fafbf9"; g.lineWidth = 2; linea(); continue;
            }
            g.setLineDash([]); g.strokeStyle = "rgba(30,43,47,.7)"; g.lineWidth = est[1] + 2; linea();
            g.setLineDash(est[2]); g.strokeStyle = est[0]; g.lineWidth = est[1] + 0.4; linea();
            if (t.cortado) { g.setLineDash([2, 3]); g.strokeStyle = "#e0261a"; g.lineWidth = 3; linea(); }
          }
        }
        g.setLineDash([]);
      }
      for (const c of f2.caminos) {                 // tren y tramos cortados
        const [x1, y1] = P(c[0], c[1]), [x2, y2] = P(c[2], c[3]);
        if (c[6]) { g.setLineDash([]); g.strokeStyle = "#1e2b2f"; g.lineWidth = 4; g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke();
                    g.setLineDash([6, 6]); g.strokeStyle = "#fafbf9"; g.lineWidth = 2; g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke(); }
        if (c[5]) { g.setLineDash([2, 3]); g.strokeStyle = "#e0261a"; g.lineWidth = 3; g.beginPath(); g.moveTo(x1, y1); g.lineTo(x2, y2); g.stroke(); }
      }
      g.setLineDash([]);
      const rI = Math.max(4.5, Math.min(8, 3 + v.s / 120));        // tamaño de los íconos según el zoom
      TER.iconos = [];                                  // dónde quedó cada ícono, para abrir su ficha con un clic
      // familias pintadas por la columna elegida en la tabla
      if (TER.tab === "familias" && TER.famPinta && TER.fam && TER.fam.filas.length) {
        const k = TER.famOrden.k, vals = TER.fam.filas.map(f => +f[k]).filter(Number.isFinite).sort((a, b) => a - b);
        const cuant = x => { let lo = 0, hi = vals.length; while (lo < hi) { const m = (lo + hi) >> 1; vals[m] < x ? lo = m + 1 : hi = m; } return vals.length > 1 ? lo / (vals.length - 1) : 0.5; };
        const rF = Math.max(2.5, Math.min(6, v.s / 160));
        for (const f of TER.fam.filas) {
          if (f.x == null || !Number.isFinite(+f[k])) continue;
          const [X, Y] = P(f.x, f.y), t = cuant(+f[k]);
          g.beginPath(); g.arc(X, Y, rF, 0, 7); g.fillStyle = colorEscala(t); g.fill(); g.lineWidth = 1; g.strokeStyle = "rgba(30,43,47,.8)"; g.stroke();
          TER.iconos.push({ X, Y, r: rF + 2, ft: "hogar", fi: f.id });
        }
      }
      // la familia elegida: sus lotes y su casa
      const R_ = TER.resalta;
      if (R_ && R_.celdas) {
        const lado = Math.max(2, R_.dx * v.s);
        g.fillStyle = "rgba(0, 170, 220, .45)";
        for (const [x, y] of R_.celdas) { const [X, Y] = P(x, y); g.fillRect(X - lado / 2, Y - lado / 2, lado, lado); }
        g.strokeStyle = "rgba(0, 110, 160, .95)"; g.lineWidth = 1;
        for (const [x, y] of R_.celdas) { const [X, Y] = P(x, y); if (lado > 5) g.strokeRect(X - lado / 2, Y - lado / 2, lado, lado); }
        if (R_.casa) { const [X, Y] = P(R_.casa[0], R_.casa[1]); g.beginPath(); g.arc(X, Y, 10, 0, 7); g.lineWidth = 4; g.strokeStyle = "#fafbf9"; g.stroke();
          g.lineWidth = 2.5; g.strokeStyle = "#0077b0"; g.stroke(); g.beginPath(); g.arc(X, Y, 3.5, 0, 7); g.fillStyle = "#0077b0"; g.fill(); }
      }
      if (TER.capas.minas) {
        for (const m of f2.minas) { const [X, Y] = P(m.x, m.y); iconoMapa(g, "mina_" + m.tipo, X, Y, rI); }
        for (const o of f2.obras || []) if (o.tipo.startsWith("mina_") && o.ref) { const [X, Y] = P(o.x, o.y); TER.iconos.push({ X, Y, r: rI + 2, ft: "obra", fi: o.ref }); }
      }
      if (TER.capas.transporte) for (const o of f2.obras || []) {
        if (o.tipo.startsWith("mina_")) continue;
        const [X, Y] = P(o.x, o.y); iconoMapa(g, o.tipo, X, Y, o.tipo.startsWith("puerto") ? rI * 1.1 : rI, o.chico);
        if (o.ref) TER.iconos.push({ X, Y, r: rI + 2, ft: "obra", fi: o.ref });
      }
      if (TER.capas.servicios) {
        const vistos = {};                                // varios servicios en la misma celda: se corren un poco
        for (const s_ of [...(f2.servicios || []), ...(f2.bancos || []).map(b => ({ ...b, tipo: "banco" }))]) {
          let [X, Y] = P(s_.x, s_.y); const k = Math.round(X / 6) + "," + Math.round(Y / 6), n = vistos[k] = (vistos[k] || 0) + 1;
          if (n > 1) X += (n - 1) * rI * 1.6;
          iconoMapa(g, s_.tipo, X, Y, rI * 0.95);
          if (s_.tipo === "banco" && s_.id != null) TER.iconos.push({ X, Y, r: rI + 2, ft: "banco", fi: s_.id });
          else if (s_.k != null) TER.iconos.push({ X, Y, r: rI + 2, ft: "servicio", fi: s_.k });
        }
      }
      if (TER.capas.tiendas) for (const t of f2.tiendas || []) {
        const [X, Y] = P(t.x, t.y); iconoMapa(g, "tienda", X + rI * 0.6, Y - rI * 0.6, rI * 0.8);
        TER.iconos.push({ X: X + rI * 0.6, Y: Y - rI * 0.6, r: rI + 1, ft: "tienda", fi: t.id });
      }
      if (TER.capas.votos) dibujarVotos(g, P);
      const sem = TER.estado.resumen.semana;
      for (const e of f2.eventos_recientes) {
        const [X, Y] = P(e.x, e.y), edad = (sem - e.semana) / 26, a = Math.max(0, 1 - edad);
        g.globalAlpha = 0.25 + 0.75 * a; g.beginPath(); g.arc(X, Y, 8 + 10 * a + Math.min(14, Math.sqrt(e.ha || 0) * 2), 0, 6.283);
        g.lineWidth = 3; g.strokeStyle = COLOR_EVENTO[e.tipo] || "#c0281c"; g.stroke(); g.globalAlpha = 1;
      }
    }
    // animales (de cerca): un punto por individuo, del color de su especie
    const f3 = TER.estado && TER.pid ? TER.estado.f3 : null;
    if (f3 && v.s > 260) {
      const r = Math.min(4, 1.4 + v.s / 900);
      for (const [x, y, sp] of f3.animales) {
        const [X, Y] = P(x, y);
        g.beginPath(); g.arc(X, Y, r, 0, 6.283); g.fillStyle = f3.colores[sp] || "#333"; g.fill();
        g.lineWidth = 1; g.strokeStyle = "rgba(250,251,249,.9)"; g.stroke();
      }
    }
    // pueblos y puerta
    const pueblos = TER.estado && TER.pid ? TER.estado.pueblos : [];
    g.textBaseline = "middle";
    for (const p of pueblos) {
      if (!p.vivo) continue;
      const [X, Y] = P(p.x, p.y);
      if (p.nivel < 0) {                           // puerta (con la capa de transporte la dibuja su ícono)
        if (TER.capas.transporte && f2 && (f2.obras || []).length) { /* su ícono ya está */ } else {
        g.fillStyle = "#1e2b2f"; g.fillRect(X - 6, Y - 6, 12, 12); g.fillStyle = "#fafbf9"; g.fillRect(X - 3, Y - 3, 6, 6); }
      } else {
        const r = 3 + 1.6 * p.nivel, cab = f2 && f2.municipio && f2.municipio.cabecera === p.id;
        g.beginPath(); g.arc(X, Y, r, 0, 6.283); g.fillStyle = cab ? "#1e2b2f" : "#fafbf9"; g.fill(); g.lineWidth = 2; g.strokeStyle = "#1e2b2f"; g.stroke();
        if (cab) { g.beginPath(); g.arc(X, Y, r + 3.5, 0, 6.283); g.lineWidth = 1.5; g.stroke(); }
      }
      const tam = p.nivel < 0 ? 12 : 11 + 1.5 * Math.max(0, p.nivel);
      g.font = `${p.nivel >= 2 ? 650 : 550} ${tam}px Archivo, sans-serif`;
      const t = p.nombre, ancho = g.measureText(t).width, tx = X + 9 + ancho > W - 8 ? X - 9 - ancho : X + 9;
      g.lineWidth = 3.5; g.strokeStyle = "rgba(250,251,249,.92)"; g.strokeText(t, tx, Y - 1);
      g.fillStyle = "#1e2b2f"; g.fillText(t, tx, Y - 1);
    }
    if (TER.puerta && !TER.pid) { const [X, Y] = P(...TER.puerta); g.fillStyle = "#1e2b2f"; g.fillRect(X - 6, Y - 6, 12, 12); }
    if (TER.marca) { const [X, Y] = P(...TER.marca); g.beginPath(); g.arc(X, Y, 9, 0, 6.283); g.lineWidth = 2.5; g.strokeStyle = "#c0281c"; g.stroke(); }
    q("ter-leyenda").hidden = q("ter-capas").hidden = !TER.pid;
    const cv_ = q("ter-votos-caja");
    if (cv_) { const h_ = TER.pid ? leyendaVotos() : ""; cv_.innerHTML = h_; cv_.hidden = !h_; }
  }
  function aKm(ev) {
    const cv = q("ter-canvas"), r = cv.getBoundingClientRect(), v = TER.vista;
    const X = ev.clientX - r.left, Y = ev.clientY - r.top;
    return [(X - v.ox) / v.s, v.Ly - (Y - v.oy) / v.s, X, Y];
  }
  function zoom(f, cx, cy) {
    const cv = q("ter-canvas"), v = TER.vista; if (!v) return;
    cx = cx ?? cv.clientWidth / 2; cy = cy ?? cv.clientHeight / 2;
    const s2 = Math.min(Math.max(v.s * f, 20), 20000);
    v.ox = cx - (cx - v.ox) * s2 / v.s; v.oy = cy - (cy - v.oy) * s2 / v.s; v.s = s2;
    dibujar();
  }
  function eventosMapa() {
    const cv = q("ter-canvas");
    let arr = null;
    cv.addEventListener("wheel", ev => { ev.preventDefault(); const [, , X, Y] = aKm(ev); zoom(ev.deltaY < 0 ? 1.2 : 1 / 1.2, X, Y); }, { passive: false });
    cv.addEventListener("pointerdown", ev => { arr = { x: ev.clientX, y: ev.clientY, ox: TER.vista.ox, oy: TER.vista.oy, mov: false }; cv.setPointerCapture(ev.pointerId); });
    cv.addEventListener("pointermove", ev => {
      if (!arr) return;
      const dx = ev.clientX - arr.x, dy = ev.clientY - arr.y;
      if (Math.hypot(dx, dy) > 4) { arr.mov = true; cv.classList.add("arrastrando"); }
      if (arr.mov) { TER.vista.ox = arr.ox + dx; TER.vista.oy = arr.oy + dy; dibujar(); }
    });
    cv.addEventListener("pointerup", ev => {
      cv.classList.remove("arrastrando");
      const mov = arr && arr.mov; arr = null;
      if (mov) return;
      const [x, y, X, Y] = aKm(ev), v = TER.vista;
      if (x < 0 || y < 0 || x > v.Lx || y > v.Ly) return;
      if (TER.marcando) {
        TER.puerta = [x, y]; TER.marcando = false; cv.classList.remove("marcando"); aviso("");
        q("ter-f-puerta-txt").textContent = `Puerta en ${nf(x, 2)} km al este, ${nf(y, 2)} km al norte.`; dibujar(); return;
      }
      if (!TER.pid) return;
      const ic = (TER.iconos || []).filter(o => Math.hypot(o.X - X, o.Y - Y) < o.r).sort((a, b) => Math.hypot(a.X - X, a.Y - Y) - Math.hypot(b.X - X, b.Y - Y))[0];
      if (ic) { verFicha(ic.ft, ic.fi); return; }
      const pueblos = TER.estado ? TER.estado.pueblos : [];
      for (const p of pueblos) {
        if (!p.vivo || p.nivel < 0) continue;
        const PX = v.ox + p.x * v.s, PY = v.oy + (v.Ly - p.y) * v.s;
        if (Math.hypot(PX - X, PY - Y) < 10) { verFicha("pueblo", p.id); return; }
      }
      verFicha("celda", null, x, y);
    });
  }

  // ------------------------------------------------------------ panel derecho
  function pestana(t) {
    TER.tab = t;
    document.querySelectorAll(".ter-tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.t === t));
    pintarCuerpo();
  }
  function pintarCuerpo() {
    const c = q("ter-cuerpo"); if (!c) return;
    if (!TER.pid) { c.innerHTML = `<div class="ter-ficha"><p class="nota">Abre o crea una partida para ver sus noticias, sus series de tiempo y las fichas de pueblos, familias y personas.</p></div>`; return; }
    if (TER.tab === "noticias") pintarNoticias();
    else if (TER.tab === "series") pintarSeries(true);
    else if (TER.tab === "riesgo") pintarRiesgo();
    else if (TER.tab === "familias") pintarFamilias();
    else pintarFicha();
  }
  const FILTROS = [["todas", "Todas"], ["amenaza", "Desastres"], ["asentamiento", "Pueblos"], ["politica", "Política"], ["estado", "Municipio"], ["caminos", "Caminos"],
                   ["delito", "Delito"], ["naturaleza", "Naturaleza"], ["poblacion", "Gente"], ["economia", "Economía"], ["mineria", "Minería"], ["precios", "Precios"],
                   ["territorio", "Territorio"], ["llegada", "Llegadas"]];
  function pintarNoticias() {
    const c = q("ter-cuerpo");
    const lista = TER.noticias.filter(n => TER.filtro === "todas" || n.tipo === TER.filtro).slice(-400).reverse();
    c.innerHTML = `<div class="ter-filtro">${FILTROS.map(([k, t]) => `<button data-f="${k}" aria-pressed="${TER.filtro === k}">${t}</button>`).join("")}</div>
      <ul class="ter-noticias">${lista.map(n => `<li class="n-${n.tipo}" ${n.x != null ? `data-x="${n.x}" data-y="${n.y}"` : ""}>
        <span class="fecha">${fecha(n.semana)}</span><span class="tit">${escT(n.texto)}</span></li>`).join("") || `<li><span class="tit">Todavía no pasa nada. Dale a Avanzar.</span></li>`}</ul>`;
    c.querySelectorAll(".ter-filtro button").forEach(b => b.onclick = () => { TER.filtro = b.dataset.f; pintarNoticias(); });
    c.querySelectorAll("li[data-x]").forEach(li => li.onclick = () => centrar(+li.dataset.x, +li.dataset.y));
  }
  function encuadrarResalta() {                         // la vista que muestra la casa y todos los lotes de la familia
    const R_ = TER.resalta, cv = q("ter-canvas"), v = TER.vista; if (!R_ || !v) return;
    const pts = R_.celdas.map(c => [c[0], c[1]]).concat(R_.casa ? [R_.casa] : []); if (!pts.length) return;
    const xs = pts.map(p_ => p_[0]), ys = pts.map(p_ => p_[1]), x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const W = cv.clientWidth, H = cv.clientHeight, m = 0.15;
    v.s = Math.min(1500, Math.max(150, Math.min(W * (1 - 2 * m) / Math.max(0.05, x1 - x0), H * (1 - 2 * m) / Math.max(0.05, y1 - y0))));
    v.ox = W / 2 - (x0 + x1) / 2 * v.s; v.oy = H / 2 - (v.Ly - (y0 + y1) / 2) * v.s; dibujar();
  }
  function centrar(x, y) {
    const cv = q("ter-canvas"), v = TER.vista; if (!v) return;
    v.s = Math.max(v.s, 900); v.ox = cv.clientWidth / 2 - x * v.s; v.oy = cv.clientHeight / 2 - (v.Ly - y) * v.s;
    TER.marca = [x, y]; dibujar(); setTimeout(() => { TER.marca = null; dibujar(); }, 2500);
  }

  async function pintarSeries(rehacer) {
    const c = q("ter-cuerpo");
    TER.tSeries = Date.now();
    try {
      const j = await api(`/${TER.pid}/series?ids=${TER.sel.join(",")}`);
      TER.cat = j.catalogo;
      if (TER.tab !== "series") return;
      if (rehacer || !q("ter-graficas")) {
        const grupos = {};
        for (const s of TER.cat) (grupos[s.grupo] = grupos[s.grupo] || []).push(s);
        c.innerHTML = `<div class="ter-series-acc"><button class="boton peque" id="ter-tb">Abrir tablero</button><button class="boton claro peque" id="ter-sx">Ver todas y comparar</button>
          <a class="boton claro peque" href="/api/territorio/${TER.mid}/${TER.pid}/compendio.zip" download>Descargar todo (ZIP)</a></div>
          <div class="ter-graficas" id="ter-graficas"></div>
          <div class="ter-catalogo"><p class="nota" style="padding:8px 18px 0">Marca hasta 6 series para graficarlas. Cada una se descarga en CSV con sus metadatos en JSON.</p>
          ${Object.entries(grupos).map(([gname, ss]) => `<details ${ss.some(s => TER.sel.includes(s.id)) ? "open" : ""}><summary>${escT(gname)} (${ss.length})</summary>
            ${ss.map(s => `<label><input type="checkbox" data-s="${s.id}" ${TER.sel.includes(s.id) ? "checked" : ""}><span>${escT(s.nombre)} <small>${escT(s.unidad)} · ${escT(s.definicion)}</small></span></label>`).join("")}</details>`).join("")}</div>`;
        q("ter-sx").onclick = () => window.abrirExplorador && window.abrirExplorador(TER.sel);
        q("ter-tb").onclick = () => window.abrirTablero && window.abrirTablero();
        c.querySelectorAll("[data-s]").forEach(b => b.onchange = () => {
          if (b.checked) { TER.sel.push(b.dataset.s); if (TER.sel.length > 6) TER.sel.shift(); }
          else TER.sel = TER.sel.filter(x => x !== b.dataset.s);
          pintarSeries(true);
        });
      }
      const sem = j.semana || [];
      q("ter-graficas").innerHTML = TER.sel.map(id => {
        const m = TER.cat.find(s => s.id === id) || { nombre: id, unidad: "" };
        const v = (j.valores || {})[id] || [];
        const base = `/api/territorio/${TER.mid}/${TER.pid}/serie/${id}`;
        return `<div class="ter-grafica"><div class="cab"><b>${escT(m.nombre)}</b><span>${nf(v.at(-1), Math.abs(v.at(-1)) < 10 ? 2 : 0)} ${escT(m.unidad)}
          <a href="${base}.csv" download>CSV</a><a href="${base}.json" download>metadatos</a></span></div><canvas data-g="${id}"></canvas></div>`;
      }).join("") || `<p class="nota">Marca alguna serie abajo.</p>`;
      q("ter-graficas").querySelectorAll("canvas[data-g]").forEach(cv => grafica(cv, sem, (j.valores || {})[cv.dataset.g] || []));
    } catch (e) { c.innerHTML = `<div class="ter-ficha"><p class="nota">${escT(e.message)}</p></div>`; }
  }
  function grafica(cv, sem, val) {
    const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (val.length < 2) return;
    // series semanales largas: promedio por bloques para que quepan
    const n = val.length, paso = Math.max(1, Math.floor(n / (W * 1.5)));
    const xs = [], ys = [];
    for (let i = 0; i < n; i += paso) { let s = 0, k = 0; for (let j = i; j < Math.min(n, i + paso); j++) { s += val[j]; k++; } xs.push(sem[i] / 52); ys.push(s / k); }
    let lo = Math.min(...ys), hi = Math.max(...ys); if (hi - lo < 1e-9) { hi += 1; lo -= lo > 0 ? Math.min(1, lo) : 1; }
    const x0 = xs[0], x1 = xs.at(-1) || 1, padL = 4, padB = 16;
    const X = x => padL + (x - x0) / Math.max(x1 - x0, 1e-9) * (W - padL - 4), Y = y => 4 + (1 - (y - lo) / (hi - lo)) * (H - padB - 8);
    g.strokeStyle = "#e1e6e1"; g.lineWidth = 1;
    for (let k = 0; k <= 2; k++) { const y = 4 + k * (H - padB - 8) / 2; g.beginPath(); g.moveTo(padL, y); g.lineTo(W - 4, y); g.stroke(); }
    g.fillStyle = "#5d6a65"; g.font = "10.5px Archivo, sans-serif"; g.textBaseline = "top";
    g.fillText(nf(hi, Math.abs(hi) < 10 ? 2 : 0), padL + 2, 5); g.textBaseline = "bottom"; g.fillText(nf(lo, Math.abs(lo) < 10 ? 2 : 0), padL + 2, H - padB - 4);
    g.textBaseline = "top"; g.fillText(`año ${Math.floor(x0)}`, padL, H - padB + 3); const t1 = `año ${Math.floor(x1)}`; g.fillText(t1, W - 4 - g.measureText(t1).width, H - padB + 3);
    g.beginPath(); xs.forEach((x, i) => i ? g.lineTo(X(x), Y(ys[i])) : g.moveTo(X(x), Y(ys[i])));
    g.strokeStyle = "#8b5a2b"; g.lineWidth = 1.6; g.stroke();
  }

  async function pintarRiesgo() {
    const c = q("ter-cuerpo");
    TER.tRiesgo = Date.now();
    let R;
    try { R = await api(`/${TER.pid}/riesgo`); } catch (e) { c.innerHTML = `<div class="ter-ficha"><p class="nota">${escT(e.message)}</p></div>`; return; }
    if (TER.tab !== "riesgo") return;
    const an = R.anuales || [], peor = an.length ? Math.max(...an) : 0;
    const tipos = Object.entries(R.por_tipo || {}).sort((a, b) => b[1].pae - a[1].pae);
    c.innerHTML = `<div class="ter-ficha">
      <h2>Riesgo del territorio</h2><div class="sub">${nf(R.n_eventos)} eventos en ${nf(an.length)} años completos</div>
      <div class="ter-cifras" style="margin:6px 0 12px">
        <div><span class="v">$${nf(R.pae)}</span><span class="e">Pérdida anual esperada</span></div>
        <div><span class="v">$${nf(peor)}</span><span class="e">Peor año</span></div>
        <div><span class="v">$${nf(R.anio_actual)}</span><span class="e">Pérdidas de este año</span></div>
        <div><span class="v">${nf(tipos.reduce((s, [, t]) => s + t.muertos, 0))}</span><span class="e">Muertos por desastres</span></div></div>
      <h3>Curva de excedencia (pérdida anual)</h3><canvas id="ter-excedencia" style="width:100%;height:170px;display:block"></canvas>
      <p class="nota">Cada punto es un año simulado: su pérdida y cada cuántos años se iguala o se supera (periodo de retorno empírico).</p>
      <h3>Por amenaza</h3>
      <table><tr><td><b>Amenaza</b></td><td><b>Eventos · muertos · PAE</b></td></tr>
        ${tipos.map(([k, t]) => `<tr><td><span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:${COLOR_EVENTO[k] || "#888"};margin-right:6px"></span>${escT(k)}</td>
          <td>${nf(t.eventos)} · ${nf(t.muertos)} · $${nf(t.pae)}</td></tr>`).join("") || `<tr><td colspan="2">Sin eventos todavía.</td></tr>`}</table>
      <h3>Los peores eventos</h3>
      <ul class="hist">${(R.top || []).map(e => `<li><span class="f">${fecha(e.semana)}</span><br>
        ${e.x != null ? `<a data-centrar="${e.x},${e.y}">${escT(e.tipo)}</a>` : escT(e.tipo)}${e.periodo_retorno ? ` (T ≈ ${nf(e.periodo_retorno)} años)` : ""}:
        $${nf(e.perdida)}${e.muertos ? `, ${nf(e.muertos)} muertos` : ""}${e.familias ? `, ${nf(e.familias)} familias` : ""}${e.ha ? `, ${nf(e.ha, 1)} ha` : ""}</li>`).join("")}</ul>
      <p class="nota">Las series de pérdidas, muertos, expuestos y memoria del riesgo están en la pestaña Series, grupo Riesgo.</p></div>`;
    c.querySelectorAll("[data-centrar]").forEach(a => a.onclick = () => { const [x, y] = a.dataset.centrar.split(",").map(Number); centrar(x, y); });
    excedencia(q("ter-excedencia"), an);
  }
  function excedencia(cv, an) {
    const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.font = "10.5px Archivo, sans-serif"; g.fillStyle = "#5d6a65";
    if (an.length < 2) { g.fillText("Hacen falta al menos dos años completos.", 6, 20); return; }
    const o = an.slice().sort((a, b) => b - a), n = o.length;
    const pts = o.map((v, i) => [(n + 1) / (i + 1), v]);
    const Tmax = Math.max(...pts.map(p => p[0])), Lmax = Math.max(1, ...o);
    const padL = 46, padB = 22, X = T => padL + Math.log(T) / Math.log(Tmax * 1.1) * (W - padL - 8), Y = v => 6 + (1 - v / Lmax) * (H - padB - 10);
    g.strokeStyle = "#e1e6e1"; g.lineWidth = 1;
    for (const T of [1, 2, 5, 10, 20, 50, 100]) { if (T > Tmax * 1.1) break; const x = X(T); g.beginPath(); g.moveTo(x, 6); g.lineTo(x, H - padB); g.stroke(); g.fillText(`${T}`, x - 3, H - padB + 13); }
    g.fillText("años", W - 30, H - 4);
    g.fillText(`$${nf(Lmax)}`, 2, 12); g.fillText("$0", 2, H - padB);
    g.beginPath(); pts.forEach(([T, v], i) => i ? g.lineTo(X(T), Y(v)) : g.moveTo(X(T), Y(v))); g.strokeStyle = "#8b5a2b"; g.lineWidth = 1.6; g.stroke();
    g.fillStyle = "#8b5a2b"; pts.forEach(([T, v]) => { g.beginPath(); g.arc(X(T), Y(v), 2.6, 0, 6.283); g.fill(); });
  }

  async function verFicha(tipo, id, x, y) {
    const qs = new URLSearchParams({ tipo }); if (id != null) qs.set("id", id); if (x != null) { qs.set("x", x); qs.set("y", y); }
    try { TER.ficha = await api(`/${TER.pid}/ficha?${qs}`); } catch (e) { TER.ficha = { error: e.message }; }
    const f = TER.ficha;
    TER.resalta = f && f.tipo === "hogar" ? { casa: f.x != null ? [f.x, f.y] : null, celdas: f.celdas_lotes || [], dx: f.dx_km || 0.01 } : null;
    pestana("ficha"); dibujar();
  }
  const tabla = filas => `<table>${filas.filter(f => f[1] != null && f[1] !== "").map(([a, b]) => `<tr><td>${a}</td><td>${b}</td></tr>`).join("")}</table>`;
  const enlace = (tipo, id, txt) => `<a data-ft="${tipo}" data-fi="${id}">${escT(txt)}</a>`;
  const hist = h => h && h.length ? `<h3>Historia</h3><ul class="hist">${h.slice().reverse().map(x => `<li><span class="f">${fecha(x.semana)}</span><br>${escT(x.texto)}</li>`).join("")}</ul>` : "";
  function pintarFicha() {
    const c = q("ter-cuerpo"), f = TER.ficha;
    if (!f) { c.innerHTML = `<div class="ter-ficha"><p class="nota">Haz clic en el mapa: en un pueblo para ver su ficha, en una casa o un lote para ver la familia, o en cualquier lugar para ver su suelo y sus árboles.</p></div>`; return; }
    if (f.error) { c.innerHTML = `<div class="ter-ficha"><p class="nota">${escT(f.error)}</p></div>`; return; }
    c.innerHTML = `<div class="ter-ficha">${htmlFicha(f)}</div>`;
    c.querySelectorAll("[data-ft]").forEach(a => a.onclick = () => verFicha(a.dataset.ft, a.dataset.fi));
    c.querySelectorAll("[data-centrar]").forEach(a => a.onclick = () => { if (f.tipo === "hogar" && TER.resalta) { encuadrarResalta(); return; } const [x, y] = a.dataset.centrar.split(",").map(Number); centrar(x, y); });
  }
  const plata = v => v == null ? null : `$${nf(v, Math.abs(v) < 100 ? 1 : 0)}`;
  const lista = (xs, f, max = 60) => xs.length ? `<ul>${xs.slice(0, max).map(f).join("")}</ul>${xs.length > max ? `<p class="nota">… y ${nf(xs.length - max)} más.</p>` : ""}` : `<p class="nota">Ninguno.</p>`;
  const staff = r => r.id != null ? `<li>${enlace("persona", r.id, r.nombre)}${r.familia ? ` · ${enlace("hogar", r.hogar, r.familia)}` : ""}${r.afuera ? " · vino de afuera" : ""}</li>` : `<li>${escT(r.nombre)}</li>`;
  function htmlGobierno(f) {
    if (!f.concejo) return "";
    const col = n => { const P = f.partidos && f.partidos[n]; return P ? `<i class="partido" style="background:${P.color}"></i>` : ""; };
    const pr = f.presupuesto;
    let h = `<h3>Alcalde</h3>${f.alcalde ? `<p>${enlace("persona", f.alcalde.id, f.alcalde.nombre)} · ${col(f.partido)}${escT(f.partido || "")}</p>` : `<p class="nota">Todavía no hay alcalde.</p>`}
      ${f.plataforma ? `<p class="nota">Su plataforma: impuesto del ${nf(100 * f.plataforma.tasa, 1)} % sobre los ingresos, nómina ${f.plataforma.nomina >= 1.2 ? "grande" : f.plataforma.nomina <= 0.9 ? "pequeña" : "normal"}, ${f.plataforma.subsidio ? `subsidio del ${nf(100 * f.plataforma.subsidio)} % de lo que sobre` : "sin subsidio"} y ${f.plataforma.deuda ? "acepta deuda" : "sin deuda"}. Se cobra el ${nf(f.tasa_efectiva, 2)} % (eficiencia del recaudo ${nf(100 * f.eficiencia)} %).</p>` : ""}
      ${f.proxima != null ? `<p class="nota">Próximas elecciones: ${fecha(f.proxima).toLowerCase()}.</p>` : ""}
      <h3>Concejo (${nf(f.concejo.length)})</h3><ul>${f.concejo.map(r => `<li>${col(r.partido)}${enlace("persona", r.id, r.nombre)} · ${escT(r.partido)}${r.puesto ? ` · ${escT(r.puesto)}` : ""}</li>`).join("")}</ul>
      <h3>Funcionarios</h3>${lista(f.funcionarios || [], staff)}
      ${pr ? `<h3>Presupuesto del año ${pr.anio}</h3>${tabla([["Recaudo del año anterior", plata(pr.recaudo)], ["Transferencias de la Nación", plata(pr.transferencias)],
        ["Autonomía fiscal", pr.autonomia != null ? `${nf(100 * pr.autonomia)} %` : null],
        ["La Nación pone", pr.sgp_edu != null ? `${nf(pr.sgp_edu)} % de educación, ${nf(pr.sgp_sal)} % de salud y ${plata(pr.sgp_gen)} de propósito general` : null],
        ["Nómina", plata(pr.nomina)], ["Mantenimiento", plata(pr.mantenimiento)], ["Cuotas de la deuda", pr.deuda_servicio ? plata(pr.deuda_servicio) : null],
        ["Funcionarios aprobados", nf(pr.funcionarios)], ["Tope de alumnos por curso", pr.cupo_curso && pr.cupo_curso > 30 ? `${nf(pr.cupo_curso)} (hacinamiento)` : null],
        ["Enfermeros", pr.enfermeros_mitad ? "la mitad, por recorte" : null], ["Nómina de este mes", plata(f.nomina_mes)]])}${pr.decisiones && pr.decisiones.length ? `<p class="nota">El concejo: ${pr.decisiones.map(escT).join("; ")}.</p>` : ""}` : ""}`;
    if (f.elecciones && f.elecciones.length) {
      h += `<h3>Elecciones</h3>` + f.elecciones.slice(0, 4).map(e => {
        const tot = Object.values(e.votos).reduce((a, b) => a + b, 0) || 1;
        return `<p><b>${fecha(e.semana)}</b>${e.motivo !== "periodo" ? ` (${e.motivo === "censura" ? "tras la censura" : "anticipadas"})` : ""}: gana ${escT(e.alcalde)} (${escT(e.partido)}). Votó el ${nf(100 * e.votantes / Math.max(1, e.adultos))} %.</p>
          ${tabla(Object.entries(e.votos).sort((a, b) => b[1] - a[1]).map(([k, v]) => [col(k) + escT(k), `${nf(100 * v / tot)} % · ${nf(e.sillas[k] || 0)} concejales`]))}`; }).join("");
    }
    return h;
  }
  const persona = r => `<li>${enlace("persona", r.id, r.nombre)}, ${nf(r.edad)} años${r.hogar != null ? ` · ${enlace("hogar", r.hogar, r.familia)}` : ""}`;
  // ------------------------------------------------------------ tabla de las familias
  const COLS_FAM = [["familia", "Familia", 0], ["pueblo", "Pueblo", 0], ["personas", "Personas", 0], ["medio", "Vive de", 0],
                    ["oficio", "Puesto u oficio", 0], ["escolaridad", "Escuela (años, adultos)", 1], ["estudian", "Estudian", 0],
                    ["riqueza", "Riqueza $", 0], ["dinero", "Efectivo $", 0], ["ahorro", "Ahorro $", 0], ["deuda", "Deuda $", 0],
                    ["ingreso", "Ingreso $/sem", 2], ["carga_t", "Carga t/año", 2], ["ha", "Tierra ha", 2], ["lotes", "Lotes", 0],
                    ["reses", "Reses", 0], ["mulas", "Mulas", 0]];
  function abrirFamiliasGrande() {
    let el = q("ter-fam-ov");
    if (!el) {
      el = document.createElement("div"); el.id = "ter-fam-ov"; el.className = "sx"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Familias");
      el.innerHTML = `<div class="sx-hoja tb-hoja"><header class="sx-cab"><div class="sx-tit"><h2>Familias</h2><span class="sx-sub">Clic en una fila para ver su ficha, su casa y sus lotes en el mapa</span></div>
        <div><button class="boton claro peque" id="ter-fam-ov-x">Cerrar</button></div></header><div class="tb-cuerpo" id="ter-fam-ov-c" style="background:var(--papel)"></div></div>`;
      document.body.appendChild(el);
      q("ter-fam-ov-x").onclick = () => { el.hidden = true; TER.famGrande = false; pintarCuerpo(); };
    }
    el.hidden = false; TER.famGrande = true;
    pintarFamilias(!TER.fam, q("ter-fam-ov-c"));
  }
  async function pintarFamilias(recargar = true, cont = null) {
    const grande = !!cont;
    const c = cont || q("ter-cuerpo");
    if (recargar || !TER.fam) {
      if (!TER.fam) c.innerHTML = `<div class="ter-ficha"><p class="nota">Cargando…</p></div>`;
      try { const j = await api(`/${TER.pid}/familias`); TER.fam = { filas: j.familias, semana: j.semana }; }
      catch (e) { c.innerHTML = `<div class="ter-ficha"><p class="nota">${escT(e.message)}</p></div>`; return; }
      if (TER.tab !== "familias" && !grande) return;
    }
    TER.famOrden = TER.famOrden || { k: "riqueza", d: -1 };
    const o = TER.famOrden, filtro = (TER.famFiltro || "").toLowerCase();
    const filas = TER.fam.filas.filter(f => !filtro || `${f.familia} ${f.pueblo} ${f.medio}`.toLowerCase().includes(filtro))
      .sort((a, b) => (typeof a[o.k] === "string" ? a[o.k].localeCompare(b[o.k]) : (a[o.k] - b[o.k])) * o.d);
    const num = COLS_FAM.filter(([, , d], i) => i >= 2 && COLS_FAM[i][0] !== "medio");
    const tot = k => TER.fam.filas.reduce((a, f) => a + (+f[k] || 0), 0);
    c.innerHTML = `<div class="ter-fam">
      <div class="ter-fam-barra"><input type="search" id="ter-fam-q" placeholder="Buscar familia, pueblo u oficio" value="${escT(TER.famFiltro || "")}">
        <label title="Pinta cada casa en el mapa según la columna por la que ordenas: de azul (poco) a rojo (mucho)"><input type="checkbox" id="ter-fam-pinta" ${TER.famPinta ? "checked" : ""}> Pintar en el mapa</label>
        <button class="boton claro peque" id="ter-fam-csv">CSV</button>${grande ? "" : `<button class="boton peque" id="ter-fam-grande">Pantalla grande</button>`}</div>
      <p class="nota">${nf(filas.length)} de ${nf(TER.fam.filas.length)} familias · ${fecha(TER.fam.semana)}. Total: riqueza ${plata(tot("riqueza"))}, deuda ${plata(tot("deuda"))}, ${nf(tot("ha"), 0)} ha. Clic en una columna para ordenar; en una fila para ver su ficha, su casa y sus lotes.</p>
      ${TER.famPinta ? `<div class="ter-fam-escala"><span>poco</span><i></i><span>mucho</span> <small>${escT(COLS_FAM.find(x => x[0] === o.k)[1])}</small></div>` : ""}
      <div class="ter-fam-tabla${grande ? " grande" : ""}"><table><thead><tr>${COLS_FAM.map(([k, n]) => `<th data-k="${k}" class="${o.k === k ? (o.d > 0 ? "asc" : "desc") : ""}">${escT(n)}</th>`).join("")}</tr></thead>
      <tbody>${filas.slice(0, grande ? 3000 : 400).map(f => `<tr data-id="${f.id}" class="${TER.resalta && TER.ficha && TER.ficha.id === f.id ? "sel" : ""}">${COLS_FAM.map(([k, , d]) =>
        `<td>${typeof f[k] === "number" ? nf(f[k], d) : escT(f[k])}${k === "familia" && f.presta ? ' <small title="Presta plata a sus vecinos">$</small>' : ""}${k === "deuda" && f.mora ? ` <small title="Meses en mora">(${f.mora})</small>` : ""}</td>`).join("")}</tr>`).join("")}</tbody></table>
      ${filas.length > (grande ? 3000 : 400) ? `<p class="nota">Se muestran las primeras ${grande ? 3000 : 400}; busca o reordena para ver otras.</p>` : ""}</div></div>`;
    const otra = () => pintarFamilias(false, cont);
    const sel = x => c.querySelector(x);
    c.querySelectorAll("th[data-k]").forEach(th => th.onclick = () => { const k = th.dataset.k; TER.famOrden = { k, d: o.k === k ? -o.d : (typeof TER.fam.filas[0]?.[k] === "string" ? 1 : -1) }; otra(); dibujar(); });
    c.querySelectorAll("tr[data-id]").forEach(tr => tr.onclick = async () => {
      const id = +tr.dataset.id;
      if (grande) { q("ter-fam-ov").hidden = true; TER.famGrande = false; }
      await verFicha("hogar", id); encuadrarResalta();
    });
    const qi = sel("#ter-fam-q"); qi.oninput = () => { TER.famFiltro = qi.value; const pos = qi.selectionStart; otra(); const n = sel("#ter-fam-q"); n.focus(); n.setSelectionRange(pos, pos); };
    sel("#ter-fam-pinta").onchange = ev => { TER.famPinta = ev.target.checked; otra(); dibujar(); };
    if (sel("#ter-fam-grande")) sel("#ter-fam-grande").onclick = abrirFamiliasGrande;
    sel("#ter-fam-csv").onclick = () => {
      const cab = COLS_FAM.map(x => x[0]).concat(["presta", "mora", "x_km", "y_km"]);
      const csv = [cab.join(",")].concat(filas.map(f => cab.map(k => { const v = k === "x_km" ? f.x : k === "y_km" ? f.y : f[k]; return typeof v === "string" ? `"${v.replace(/"/g, '""')}"` : v ?? ""; }).join(","))).join("\n");
      const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["\ufeff" + csv], { type: "text/csv" })); a.download = `familias_semana_${TER.fam.semana}.csv`; a.click();
    };
  }
  // azul (poco) → amarillo → rojo (mucho)
  function colorEscala(t) {
    const P_ = [[44, 123, 182], [171, 217, 233], [255, 255, 191], [253, 174, 97], [215, 25, 28]];
    const x = Math.max(0, Math.min(1, t)) * (P_.length - 1), i = Math.min(P_.length - 2, Math.floor(x)), u = x - i;
    return `rgb(${P_[i].map((a, k) => Math.round(a + (P_[i + 1][k] - a) * u)).join(",")})`;
  }
  // el HTML de una ficha (lo usan el panel del Poblamiento y la ficha de la vista 3D)
  function htmlFicha(f) {
    let h = "";
    if (f.tipo === "celda") {
      const cuenta = {};
      for (const a of f.arboles) { const k = `${a.especie}${a.estado === "tocón" ? " (tocón)" : ""}`; cuenta[k] = (cuenta[k] || 0) + 1; }
      h = `<h2>${escT(f.uso[0].toUpperCase() + f.uso.slice(1))}</h2><div class="sub">${f.cerca_de ? `cerca de ${escT(f.cerca_de)} · ` : ""}${nf(f.x, 2)} km E, ${nf(f.y, 2)} km N</div>
        ${tabla([["Altitud", `${nf(f.altitud_m)} m`], ["Temperatura", `${nf(f.temperatura_c, 1)} °C`], ["Lluvia", `${nf(f.lluvia_mm)} mm/año`],
                 ["Pendiente", `${nf(f.pendiente_pct)} %`], ["Fertilidad", nf(f.fertilidad, 2)],
                 ["Relieve", f.cambio_relieve_m ? `${f.cambio_relieve_m > 0 ? "subió" : "bajó"} ${nf(Math.abs(f.cambio_relieve_m), 1)} m por derrumbes` : null],
                 ["Se inunda", f.inundable ? "sí, con las crecientes grandes" : null],
                 ["Ladera inestable", f.susceptibilidad_derrumbe > 0.5 ? `sí (${nf(f.susceptibilidad_derrumbe * 100)} %)` : null],
                 ["Camino", f.camino],
                 ["Lote", f.lote ? `${escT(f.lote.cultivo || "")} · ${escT(f.lote.estado)} · ${nf(f.lote.ha, 2)} ha` : null],
                 ["Familia", f.hogar != null ? enlace("hogar", f.hogar, "ver familia") : null]])}
        ${Object.keys(f.fauna || {}).length ? `<h3>Animales a menos de 600 m</h3>${tabla(Object.entries(f.fauna).map(([k, n]) => [escT(k), nf(n)]))}` : ""}
        ${Object.keys(f.peces || {}).length ? `<h3>Peces en este tramo</h3>${tabla(Object.entries(f.peces).map(([k, n]) => [escT(k), `${nf(n)} kg`]))}` : ""}
        <h3>Árboles en esta celda (${f.arboles.length})</h3>${f.arboles.length ? `<ul>${Object.entries(cuenta).map(([k, n]) => `<li>${n} × ${escT(k)}</li>`).join("")}</ul>` : `<p class="nota">Ninguno.</p>`}
        ${Object.keys(f.aptitud).length ? `<h3>Qué se da aquí</h3>${tabla(Object.entries(f.aptitud).sort((a, b) => b[1] - a[1]).map(([k, v]) => [escT(k), `${nf(v * 100)} %`]))}` : ""}`;
    } else if (f.tipo === "hogar") {
      h = `<h2>${escT(f.nombre)}</h2><div class="sub">${f.vivo ? "vive en el territorio" : "ya no vive aquí"}${f.cerca_de ? ` · cerca de ${escT(f.cerca_de)}` : ""}</div>
        ${tabla([["Vive de", f.medio ? escT(f.medio) : null], ["Dinero en la casa", `$${nf(f.dinero, 1)}`],
                 ["Ahorro", f.ahorro > 0.5 ? `${plata(f.ahorro)}${f.banco ? ` en ${escT(f.banco)}` : ""}` : null],
                 ["Deuda", f.deuda > 0.5 ? `${plata(f.deuda)} con ${escT(f.acreedor || "")}${f.tasa_mes != null ? ` al ${nf(f.tasa_mes, 2)} % mensual` : ""}${f.mora ? ` · ${f.mora} meses en mora` : ""}` : null],
                 ["Presta plata", f.presta ? `sí, al ${nf(f.tasa_presta, 2)} % mensual` : null],
                 ["Ingreso", f.ingreso != null ? `$${nf(f.ingreso, 2)} por semana` : null], ["Carga que saca", f.carga_t ? `${nf(f.carga_t, 2)} t al año` : null],
                 ["Tierra", f.ha ? `${nf(f.ha, 2)} ha en ${f.lotes.length} lotes` : null], ["Gallinas y cerdos", f.gallinas || f.cerdos ? `${nf(f.gallinas)} y ${nf(f.cerdos)}` : null],
                 ["Bienestar", nf(f.bienestar, 2)], ["Llegó", fecha(f.llego_semana)], ["Reses", f.reses || null], ["Mulas", f.mulas || null],
                 ["Arriero", f.arriero ? "sí" : null], ["Minero", f.minero ? `en la mina de ${escT(f.minero)}` : null],
                 ["Semilla mejorada", f.semilla_mejorada ? "sí" : null], ["Fertilizante", f.fertilizante ? "sí" : null]])}
        <h3>Personas</h3><ul>${f.miembros.map(m => { const x = (f.miembros_extra || {})[m.id] || {};
          return `<li>${enlace("persona", m.id, m.nombre)}, ${m.sexo}, ${nf(m.edad)} años${m.vivo ? (m.preso ? " · en la cárcel" : m.herido ? " · herido" : "") : ` (${escT(m.causa === "se fue" ? "se fue" : m.causa === "huyó" ? "huyó" : "murió" + (m.causa ? ": " + m.causa : ""))})`}${x.puesto ? ` · ${escT(x.puesto)}` : ""}${x.estudia ? ` · cursa ${x.estudia}.°` : ""}${x.esc != null && m.vivo && m.edad >= 18 ? ` · ${x.esc >= 11 ? "bachiller" : nf(x.esc) + " años de escuela"}` : ""}${x.embarazada ? " · embarazada" : ""}${x.voto ? ` · votó: ${escT(x.voto)}` : ""}</li>`; }).join("")}</ul>${f.anio_voto != null ? `<p class="nota">El voto es el de la elección del año ${f.anio_voto}.</p>` : ""}
        ${f.casa_propia != null ? `<p class="nota">Casa ${f.casa_propia ? "propia" : "ajena"}${f.casa_en_su_tierra ? ", en su propia tierra" : ", fuera de sus lotes"}${f.casas_vacias ? `; además tiene ${f.casas_vacias} casa(s) vacía(s) para vender` : ""}.</p>` : ""}
        ${f.tiendas && f.tiendas.length ? `<h3>Tiendas</h3><ul>${f.tiendas.map(t => `<li>${enlace("tienda", t.id, "tienda de " + t.duenio)}: vende ${plata(t.ventas_mes)} al mes y gana ${plata(t.ganancia_mes)}</li>`).join("")}</ul>` : ""}
        ${f.acciones && f.acciones.length ? `<h3>Acciones</h3><ul>${f.acciones.map(a => `<li>${enlace("banco", a.id, a.banco)}: ${nf(a.pct, 1)} %</li>`).join("")}</ul>` : ""}
        <h3>Lotes</h3>${f.lotes.length ? `<ul>${f.lotes.map(l => `<li>${escT(l.cultivo || "")}: ${nf(l.ha, 2)} ha, ${escT(l.estado)}</li>`).join("")}</ul>` : `<p class="nota">Sin tierra.</p>`}
        ${Object.keys(f.despensa).length ? `<h3>Despensa</h3>${tabla(Object.entries(f.despensa).map(([k, v]) => [escT(k), nf(v, 1)]))}` : ""}
        ${f.deudores && f.deudores.length ? `<h3>Le deben</h3><ul>${f.deudores.map(r => `<li>${enlace("hogar", r.id, r.nombre)}: ${plata(r.deuda)}</li>`).join("")}</ul>` : ""}
        ${f.x != null ? `<p><a data-centrar="${f.x},${f.y}">Ver su casa y sus lotes en el mapa</a> <small>(en azul)</small></p>` : ""}${hist(f.historia)}`;
    } else if (f.tipo === "persona") {
      h = `<h2>${escT(f.nombre)}</h2><div class="sub">${f.sexo}, ${nf(f.edad)} años${f.vivo ? "" : f.causa === "se fue" ? " · se fue del territorio" : ` · murió (${escT(f.causa)})`}</div>
        ${tabla([["Nació", fecha(Math.max(0, f.nacio_semana))], ["Salud", f.vivo ? nf(f.salud, 2) : null], ["Hogar", enlace("hogar", f.hogar, "ver hogar")],
                 ["Escuela", f.escolaridad != null ? (f.bachiller ? "bachiller" : `${nf(f.escolaridad)} grados aprobados`) : null],
                 ["Estudia", f.estudia ? `${f.estudia}.° grado` : f.formacion ? `para ${escT(f.formacion)}` : null], ["Título", f.titulo ? escT(f.titulo) : null],
                 ["Trabajo", f.puesto ? escT(f.puesto) : null], ["Alcalde", f.alcalde ? `sí, por el ${escT(f.partido_alcalde || "")}` : null],
                 ["Concejal", f.concejal ? `por el ${escT(f.concejal)}` : null],
                 ["Votó", f.votos && f.votos.length ? f.votos.map(v => `año ${v.anio}: ${v.partido ? `<span style="color:${v.color}">${escT(v.partido)}</span>` : "no votó"}`).join(" · ") : null],
                 ["Embarazada", f.embarazada ? "sí" : null], ["Pensión", f.pension ? `${plata(f.pension)} al mes (la paga la Nación)` : null],
                 ["Religiosidad", f.religiosidad != null ? nf(f.religiosidad, 2) : null], ["Antecedentes judiciales", f.antecedentes ? "sí" : null],
                 ["Padre", f.padre ? enlace("persona", f.padre.id, f.padre.nombre) : null], ["Madre", f.madre ? enlace("persona", f.madre.id, f.madre.nombre) : null],
                 ["Pareja", f.pareja ? enlace("persona", f.pareja.id, f.pareja.nombre) : null]])}
        ${f.hijos.length ? `<h3>Hijos</h3><ul>${f.hijos.map(x => `<li>${enlace("persona", x.id, x.nombre)}${x.vivo ? "" : " (ya no está)"}</li>`).join("")}</ul>` : ""}`;
    } else if (f.tipo === "pueblo") {
      h = `<h2>${escT(f.nombre)}</h2><div class="sub">${escT(f.nivel)}${f.vivo ? "" : " (abandonado)"} · ${nf(f.poblacion)} habitantes en su zona</div>
        ${tabla([["Fundado", fecha(f.fundado_semana)], ["Altitud", `${nf(f.altitud_m)} m`], ["Temperatura", `${nf(f.temperatura_c, 1)} °C`],
                 ["Cabecera municipal", f.cabecera ? `sí · tesoro $${nf(f.tesoro)}` : null], ["Camino a la puerta", f.camino],
                 ["Estación del tren", f.estacion_tren ? "sí" : null], ["Epidemia", f.epidemia ? `${escT(f.epidemia)}, ahora` : null]])}
        ${f.servicios && f.servicios.length ? `<h3>Servicios</h3><p>${f.servicios.map(escT).join(", ")}</p>` : ""}
        ${Object.keys(f.usos_ha).length ? `<h3>Lo que se cultiva alrededor</h3>${tabla(Object.entries(f.usos_ha).map(([k, v]) => [escT(k), `${nf(v, 1)} ha`]))}` : ""}
        ${f.hogares_cerca.length ? `<h3>Familias cerca</h3><p>${f.hogares_cerca.map(x => enlace("hogar", x.id, x.nombre)).join(", ")}</p>` : ""}
        <p><a data-centrar="${f.x},${f.y}">Ver en el mapa</a> · ${enlace("iglesia", f.id, "su iglesia")}</p>${hist(f.historia)}`;
    } else if (f.tipo === "servicio") {
      const t = f.servicio;
      h = `<h2>${escT(f.nombre)}</h2><div class="sub">${f.abierto_semana != null ? `desde el ${fecha(f.abierto_semana).toLowerCase()}` : ""} · le cuesta al municipio $${nf(f.costo_anual)} al año</div>`;
      if (t === "escuela" && f.cursos) {
        const gr = g => g.length === 1 ? `${g[0]}.°` : `${g[0]}.° a ${g.at(-1)}.° (multigrado)`;
        h += `${tabla([["Sede", f.sede_n > 1 ? `sede ${f.sede_n}` : "principal"], ["Alumnos", nf(f.n_alumnos)], ["Aulas", `${nf(f.aulas)} (caben ${nf(f.capacidad)})`],
                       ["Cursos", nf(f.cursos.length)], ["Profesores con curso", f.cobertura_docente != null ? `${nf(100 * f.cobertura_docente)} % del año pasado` : null],
                       ["Repitencia (todo el territorio)", f.edu && f.edu.repitencia != null ? `${nf(f.edu.repitencia, 1)} %` : null],
                       ["Cobertura (todo el territorio)", f.edu && f.edu.cobertura != null ? `${nf(f.edu.cobertura)} % de los de 6 a 16 años` : null],
                       ["Bachilleres graduados el año pasado", f.edu ? nf(f.edu.graduados) : null],
                       ["Sueldo de un profesor", f.sueldos ? `$${nf(f.sueldos.profesor, 1)} al mes` : null]])}
          <h3>Director</h3>${lista(f.director, r => r.id != null ? persona(r) + `${r.afuera ? " · vino de afuera" : ""}</li>` : `<li>${escT(r.nombre)}</li>`)}
          <h3>Cursos</h3><table class="cursos">${f.cursos.map(c_ => `<tr><td>${gr(c_.grados)} · ${nf(c_.n)} alumnos</td><td>${c_.profesor.id != null ? enlace("persona", c_.profesor.id, c_.profesor.nombre) + (c_.profesor.afuera ? " <small>(de afuera)</small>" : "") : escT(c_.profesor.nombre)}</td></tr>`).join("")}</table>
          <p class="nota">${escT(f.nota)}</p><h3>Alumnos</h3>${lista(f.alumnos, r => persona(r) + ` · ${r.grado}.°</li>`, 80)}`;
      } else if (t === "escuela") h += `${tabla([["Alumnos", nf(f.n_alumnos)]])}<p class="nota">${escT(f.nota)}</p><h3>Alumnos</h3>${lista(f.alumnos, r => persona(r) + "</li>")}`;
      else if (t === "puesto_salud" || t === "hospital")
        h += `${tabla([["Familias que atiende", nf(f.hogares_cubiertos)], ["Enfermos ahora", nf(f.n_enfermos)], ["Epidemias", f.epidemias.length ? f.epidemias.map(escT).join(", ") : null]])}
          ${f.medicos ? `<h3>Médicos</h3>${lista(f.medicos, staff)}<h3>Enfermeros</h3>${lista(f.enfermeros, staff)}${f.reduccion != null ? `<p class="nota">Con este personal baja el riesgo de morir un ${nf(100 * f.reduccion)} % en las familias que atiende.</p>` : ""}` : ""}
          <p class="nota">${escT(f.nota)}</p><h3>Enfermos y heridos</h3>${lista(f.enfermos, r => persona(r) + ` · salud ${nf(r.salud, 2)}${r.herido ? " · herido" : ""}</li>`)}`;
      else if (t === "carcel") h += `${tabla([["Presos", nf(f.n_presos)]])}<p class="nota">${escT(f.nota)}</p>
          <h3>Presos</h3>${lista(f.presos, r => persona(r) + `${r.motivo ? ` · por ${escT(r.motivo)}` : ""} · sale en el ${fecha(r.sale_semana).toLowerCase()}</li>`)}`;
      else if (t === "estacion_policia" || t === "inspeccion")
        h += `${tabla([["Familias que cuida", nf(f.hogares_cubiertos)], ["Presos de su zona", nf(f.n_presos)],
                       ...Object.entries(f.delitos || {}).map(([k, n]) => [`${escT(k[0].toUpperCase() + k.slice(1))} (último mes, todo el territorio)`, nf(n)])])}
          ${f.capitan && f.capitan.length ? `<h3>Capitán</h3>${lista(f.capitan, r => r.id != null ? persona(r) + ` · hasta el ${fecha(r.hasta).toLowerCase()}</li>` : `<li>${escT(r.nombre)}</li>`)}` : ""}
          ${f.agentes ? `<h3>Agentes (${nf(f.agentes.length)})</h3>${lista(f.agentes, staff)}<p class="nota">Un agente por cada 6 delitos al año en su zona (${nf(f.delitos_anio || 0, 1)} el último año), al menos uno y como mucho uno por cada 400 habitantes. Se contrata gente del territorio: bachiller y sin antecedentes.</p>` : ""}
          <p class="nota">${escT(f.nota)}</p>${f.presos.length ? `<h3>Presos de su zona</h3>${lista(f.presos, r => persona(r) + "</li>")}` : ""}`;
      else if (t === "alcaldia")
        h += tabla([["Municipio", escT(f.municipio || "")], ["Tesoro", plata(f.tesoro)], ["Recaudo del año", plata(f.recaudo_anio)],
                    ["Costo anual de los servicios", plata(f.costo_anual_servicios)], ["Deuda", f.deuda > 0.5 ? `${plata(f.deuda)} con ${escT(f.acreedor || "")}` : null]])
          + `<h3>Servicios del municipio</h3><p>${f.servicios.map(escT).join(", ")}</p>` + htmlGobierno(f);
      h += `<p><a data-centrar="${f.x},${f.y}">Ver en el mapa</a></p>`;
    } else if (f.tipo === "iglesia") {
      h = `<h2>${escT(f.nombre)}</h2><div class="sub">${f.parroquia ? "parroquia" : "capilla"}</div>
        ${f.parroquia ? tabla([["En la caja", plata(f.caja)], ["Diezmo recogido este año", plata(f.diezmo_anio)], ["Pastoral social repartida este año", plata(f.pastoral_anio)]]) : ""}
        ${f.cura && f.cura.length ? `<h3>Cura párroco</h3>${lista(f.cura, staff)}` : ""}
        ${f.beneficiarios && f.beneficiarios.length ? `<h3>Familias que recibieron la pastoral el último mes</h3><ul>${f.beneficiarios.map(r => `<li>${enlace("hogar", r.hogar, r.familia)}</li>`).join("")}</ul>` : ""}
        <p class="nota">${escT(f.nota)}</p><p><a data-centrar="${f.x},${f.y}">Ver en el mapa</a></p>`;
    } else if (f.tipo === "tienda") {
      h = `<h2>${escT(f.nombre)}</h2><div class="sub">${enlace("hogar", f.hogar, f.familia || "")} · desde el ${fecha(f.desde).toLowerCase()}</div>
        ${tabla([["Ventas del mes", plata(f.ventas_mes)], ["Ganancia del mes", plata(f.ganancia_mes)], ["Margen en su zona", `${nf(f.margen, 1)} % sobre el precio de afuera`],
                 ["Otras tiendas en su zona", nf(f.competidores)]])}
        ${Object.keys(f.rubros || {}).length ? `<h3>Qué vende</h3>${tabla(Object.entries(f.rubros).map(([k, v]) => [escT(k), plata(v)]))}` : ""}
        ${f.ayudantes.length ? `<h3>Ayudantes</h3>${lista(f.ayudantes, r => persona(r) + "</li>")}` : ""}
        <p class="nota">${escT(f.nota)}</p><p><a data-centrar="${f.x},${f.y}">Ver en el mapa</a></p>`;
    } else if (f.tipo === "banco") {
      h = `<h2>${escT(f.nombre)}</h2><div class="sub">${escT(f.clase)}${f.pueblo ? ` en ${escT(f.pueblo)}` : ""}${f.abierto_semana != null ? ` · desde el ${fecha(f.abierto_semana).toLowerCase()}` : ""}</div>
        ${tabla([["Dueño", f.dueno ? enlace("hogar", f.dueno.id, f.dueno.nombre) : null], ["Depósitos", plata(f.depositos)], ["Préstamos", plata(f.prestamos_total)],
                 ["Reservas (encaje)", plata(f.reservas)], ["Colocado afuera", plata(f.afuera)], ["Capital", plata(f.capital)],
                 ["Tasa de los préstamos", `${nf(f.tasa_prestamo, 1)} % al año`], ["Tasa de los ahorros", `${nf(f.tasa_deposito, 1)} % al año`],
                 ["Rescates de la Nación", f.rescates ? `${nf(f.rescates)} (${plata(f.rescatado_total)} en total)` : null],
                 ["Intervenida hasta", f.intervenida_hasta != null ? fecha(f.intervenida_hasta).toLowerCase() : null]])}
        ${f.intervenida_hasta != null ? `<p class="nota">Intervenida tras un rescate: presta tres puntos más caro y a menos gente. Si vuelve a perder su capital, la Nación la liquida.</p>` : ""}
        ${f.accionistas ? `<h3>Accionistas</h3><ul>${f.accionistas.map(r => `<li>${r.id != null ? enlace("hogar", r.id, r.nombre) : escT(r.nombre)}: ${nf(r.pct, 1)} %</li>`).join("")}</ul>` : ""}
        ${f.cajeros ? `<h3>Cajeros (${nf(f.cajeros.length)})</h3>${lista(f.cajeros, staff)}<p class="nota">Un cajero por cada 150 clientes (${nf(f.clientes || 0)} ahora). Los accionistas son familias prestamistas que compran las acciones de afuera y reciben los dividendos.</p>` : ""}
        <h3>Préstamos (${nf(f.prestamos.length)})</h3>${lista(f.prestamos, r => `<li>${r.id != null ? enlace("hogar", r.id, r.nombre) : escT(r.nombre)}: ${plata(r.deuda)}${r.tasa_mes != null ? ` al ${nf(r.tasa_mes, 2)} % mensual` : ""}${r.mora ? ` · ${r.mora} meses en mora` : ""}</li>`)}
        <h3>Ahorradores (${nf(f.ahorradores.length)})</h3>${lista(f.ahorradores, r => `<li>${enlace("hogar", r.id, r.nombre)}: ${plata(r.ahorro)}</li>`, 40)}
        <p><a data-centrar="${f.x},${f.y}">Ver en el mapa</a></p>`;
    } else if (f.tipo === "obra") {
      if (f.obra === "mina")
        h = `<h2>${escT(f.nombre)}</h2><div class="sub">${f.abierta ? "abierta" : "cerrada"}</div>
          ${tabla([["Familias mineras", nf(f.mineros.length)], ["Ley", nf(f.ley, 3)], ["Extraído", nf(f.extraido, 0)], ["Reserva", nf(f.reserva, 0)],
                   ["Flete a la puerta", f.costo_puerta != null ? `$${nf(f.costo_puerta, 3)} por kg` : null], ["Sendero al camino", f.sendero_km != null ? `${nf(f.sendero_km, 2)} km` : null]])}
          <h3>Mineros</h3>${lista(f.mineros, r => `<li>${enlace("hogar", r.id, r.nombre)}</li>`)}`;
      else if (f.obra === "muelle" || f.obra === "embarcadero")
        h = `<h2>${escT(f.nombre)}</h2><div class="sub">${f.estado === "construyendo" ? "en obra" : "abierto"} · lo hizo ${escT(f.quien)}</div>
          ${tabla([["Navegación", escT(f.navegacion)], ["Desde", f.abierto_semana != null ? fecha(f.abierto_semana) : null], ["Familias que aportaron", f.familias_aportaron || null]])}`;
      else
        h = `<h2>${escT(f.nombre)}</h2><div class="sub">${escT(f.clase || "")}</div>${tabla([["Carga con el exterior", f.carga_t != null ? `${nf(f.carga_t, 1)} t al año` : null]])}<p class="nota">${escT(f.nota || "")}</p>`;
      if (f.x != null) h += `<p><a data-centrar="${f.x},${f.y}">Ver en el mapa</a></p>`;
    }
    return h;
  }
  window.htmlFicha = htmlFicha;
})();
