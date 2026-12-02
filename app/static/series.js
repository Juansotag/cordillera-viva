// ---------------------------------------------------------------- explorador de series de una partida (pestaña Poblamiento)
// Una hoja grande encima de todo: todas las series del territorio o de un asentamiento, por año o por mes, en cuadrícula
// (una gráfica por serie) o superpuestas para compararlas, con descarga de lo marcado y del compendio completo.
(() => {
  const SX = { abierto: false, ambito: "territorio", paso: "anio", modo: "cuadricula", sel: new Set(), filtro: "",
               datos: {}, asent: null, valA: {}, soloConDatos: false };
  const q = id => document.getElementById(id);
  const nf = (v, d = 0) => (v == null || !isFinite(v)) ? "—" : Number(v).toLocaleString("es", { minimumFractionDigits: d, maximumFractionDigits: d });
  const dec = v => Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2;
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // colores de las líneas: los mismos tonos del mapa topográfico (agua, vía, curva de nivel, bosque, ocre, páramo...)
  const COLORES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#0ca30c", "#6250d6", "#e34948"];   // validada (daltonismo)
  const base = () => `/api/territorio/${window.TER.mid}/${window.TER.pid}`;
  const json = r => fetch(r).then(async x => { const j = await x.json(); if (!x.ok) throw new Error(j.error || x.statusText); return j; });

  window.abrirExplorador = async function (ids) {
    if (!window.TER || !window.TER.pid) return;
    if (ids && ids.length) ids.forEach(i => SX.sel.add(i));
    if (!SX.sel.size) ["poblacion", "hambre_pct", "ingreso_pc", "ha_cultivo"].forEach(i => SX.sel.add(i));
    SX.datos = {}; SX.asent = null; SX.valA = {};
    armar(); SX.abierto = true;
    await cargar(); pintar();
  };

  function armar() {
    let el = q("sx");
    if (el) { el.hidden = false; return; }
    el = document.createElement("div"); el.id = "sx"; el.className = "sx"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Series de la partida");
    el.innerHTML = `<div class="sx-hoja">
      <header class="sx-cab">
        <div class="sx-tit"><h2 id="sx-titulo">Series</h2><span class="sx-sub" id="sx-sub"></span></div>
        <div class="sx-ctl">
          <label>Ámbito <select id="sx-ambito"></select></label>
          <div class="segmentos" id="sx-paso" role="group" aria-label="Paso"><button type="button" data-v="anio">Por año</button><button type="button" data-v="mes">Por mes</button></div>
          <div class="segmentos" id="sx-modo" role="group" aria-label="Vista"><button type="button" data-v="cuadricula">Cuadrícula</button><button type="button" data-v="comparar">Superpuestas</button></div>
          <button class="boton claro peque" id="sx-csv" title="Las series marcadas, con el ámbito y el paso de ahora">CSV de lo marcado</button>
          <a class="boton peque" id="sx-zip" title="Todas las series, por semana y por año, con metadatos, asentamientos, eventos y noticias">Descargar todo (ZIP)</a>
          <button class="boton claro peque" id="sx-cerrar" aria-label="Cerrar">Cerrar</button>
        </div>
      </header>
      <div class="sx-cuerpo">
        <aside class="sx-cat">
          <input id="sx-buscar" type="search" placeholder="Buscar serie (p. ej. papa, hambre, oro)" aria-label="Buscar serie">
          <label class="sx-solo"><input type="checkbox" id="sx-solo"> Ocultar las que siempre dan cero</label>
          <div class="sx-acc"><button class="boton claro peque" id="sx-ninguna">Desmarcar todo</button><span id="sx-cuenta"></span></div>
          <div id="sx-lista"></div>
        </aside>
        <section class="sx-graficas" id="sx-graficas"></section>
      </div></div>`;
    document.body.appendChild(el);
    q("sx-cerrar").onclick = cerrar;
    el.addEventListener("click", e => { if (e.target === el) cerrar(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && SX.abierto) cerrar(); });
    q("sx-buscar").oninput = e => { SX.filtro = e.target.value.trim().toLowerCase(); pintarLista(); };
    q("sx-solo").onchange = e => { SX.soloConDatos = e.target.checked; pintarLista(); };
    q("sx-ninguna").onclick = () => { SX.sel.clear(); pintar(); };
    q("sx-paso").querySelectorAll("button").forEach(b => b.onclick = async () => { SX.paso = b.dataset.v; await cargar(); pintar(); });
    q("sx-modo").querySelectorAll("button").forEach(b => b.onclick = () => { SX.modo = b.dataset.v; pintar(); });
    q("sx-ambito").onchange = async e => {
      SX.ambito = e.target.value === "territorio" || e.target.value === "todos" ? e.target.value : +e.target.value;
      SX.sel.clear(); await cargar(); pintar();
    };
    q("sx-csv").onclick = descargarMarcado;
    new ResizeObserver(() => SX.abierto && pintarGraficas()).observe(q("sx-graficas"));
  }
  function cerrar() { SX.abierto = false; const el = q("sx"); if (el) el.hidden = true; }

  // ------------------------------------------------------------ datos
  async function cargar() {
    q("sx-titulo").textContent = "Series";
    q("sx-zip").href = `${base()}/compendio.zip`;
    if (!SX.asent) SX.asent = await json(`${base()}/asentamientos_series`).catch(() => ({ catalogo: [], asentamientos: [] }));
    const ops = [`<option value="territorio">Todo el territorio</option>`];
    const conDatos = (SX.asent.asentamientos || []).filter(a => a.meses > 0);
    if (conDatos.length) ops.push(`<option value="todos">Todos los asentamientos (uno contra otro)</option>`);
    for (const a of conDatos.sort((x, y) => (y.vivo - x.vivo) || ((y.poblacion || 0) - (x.poblacion || 0))))
      ops.push(`<option value="${a.id}">${esc(a.nombre)}${a.vivo ? "" : " (ya no existe)"}</option>`);
    q("sx-ambito").innerHTML = ops.join("");
    q("sx-ambito").value = String(SX.ambito);
    if (q("sx-ambito").value !== String(SX.ambito)) SX.ambito = "territorio";
    if (SX.ambito === "territorio") {
      if (!SX.datos[SX.paso]) SX.datos[SX.paso] = await json(`${base()}/series_todas?paso=${SX.paso}`);
      if (!SX.sel.size) ["poblacion", "hambre_pct", "ingreso_pc", "ha_cultivo"].forEach(i => SX.sel.add(i));
    } else {
      const aids = SX.ambito === "todos" ? conDatos.map(a => a.id) : [SX.ambito];
      await Promise.all(aids.filter(a => !SX.valA[a]).map(async a => { SX.valA[a] = (await json(`${base()}/asentamientos_series?aid=${a}`)).valores; }));
      if (!SX.sel.size) ["poblacion", "hogares", "hambre_pct", "ha_cultivo"].forEach(i => SX.sel.add(i));
    }
    q("sx-sub").textContent = SX.ambito === "territorio" ? `Todo el territorio · ${catalogo().length} series`
      : SX.asent.desde != null ? `Por asentamiento, cada mes, desde el año ${Math.floor(SX.asent.desde / 52)} (antes no se registraban)` : "";
  }
  // catálogo del ámbito: [{id, nombre, unidad, grupo, definicion}]
  function catalogo() {
    if (SX.ambito === "territorio") return (SX.datos[SX.paso] || {}).catalogo || [];
    return (SX.asent.catalogo || []).map(c => ({ ...c, grupo: "Asentamiento" }));
  }
  // series para graficar una variable: [{nombre, color, t[], v[]}]
  function lineas(id) {
    if (SX.ambito === "territorio") {
      const D = SX.datos[SX.paso]; return [{ nombre: null, t: D.t, v: D.valores[id] || [] }];
    }
    const aids = SX.ambito === "todos" ? Object.keys(SX.valA).map(Number) : [SX.ambito];
    const out = [];
    for (const a of aids) {
      const S = SX.valA[a]; if (!S) continue;
      let t = S.semana.map(s => s / 52), v = S[id] || [];
      if (SX.paso === "anio") {                       // por año: promedio de los meses (son existencias, no flujos)
        const acc = new Map(); t.forEach((x, k) => { const y = Math.floor(x); const e = acc.get(y) || [0, 0]; e[0] += v[k]; e[1]++; acc.set(y, e); });
        t = [...acc.keys()]; v = [...acc.values()].map(([s, n]) => s / n);
      }
      const info = (SX.asent.asentamientos || []).find(x => x.id === a);
      out.push({ nombre: info ? info.nombre : `#${a}`, t, v, ult: v.at(-1) || 0 });
    }
    out.sort((x, y) => y.ult - x.ult);
    return out;
  }
  const siempreCero = id => { try { return lineas(id).every(l => l.v.every(x => !x)); } catch (e) { return false; } };

  // ------------------------------------------------------------ catálogo
  function pintar() {
    q("sx-paso").querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === SX.paso));
    q("sx-modo").querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === SX.modo));
    q("sx-modo").hidden = SX.ambito === "todos";
    pintarLista(); pintarGraficas();
  }
  function pintarLista() {
    const cat = catalogo(), grupos = new Map();
    for (const s of cat) {
      const txt = `${s.nombre} ${s.id} ${s.definicion || ""} ${s.grupo}`.toLowerCase();
      if (SX.filtro && !txt.includes(SX.filtro)) continue;
      const cero = siempreCero(s.id);
      if (SX.soloConDatos && cero && !SX.sel.has(s.id)) continue;
      if (!grupos.has(s.grupo)) grupos.set(s.grupo, []);
      grupos.get(s.grupo).push({ ...s, cero });
    }
    q("sx-lista").innerHTML = [...grupos].map(([g, ss]) => {
      ss.sort((a, b) => a.cero - b.cero);
      const n = ss.filter(s => SX.sel.has(s.id)).length;
      return `<details ${n || SX.filtro || grupos.size === 1 ? "open" : ""}><summary><span>${esc(g)}</span><small>${n ? `${n} de ` : ""}${ss.length}</small>
        <button class="sx-grupo" data-g="${esc(g)}" title="Marcar todo el grupo">todo</button></summary>
        ${ss.map(s => `<label class="${s.cero ? "cero" : ""}" title="${esc(s.definicion || "")}"><input type="checkbox" data-s="${s.id}" ${SX.sel.has(s.id) ? "checked" : ""}>
          <span>${esc(s.nombre)} <small>${esc(s.unidad)}${s.cero ? " · siempre 0" : ""}</small></span></label>`).join("")}</details>`;
    }).join("") || `<p class="nota">Ninguna serie coincide.</p>`;
    q("sx-lista").querySelectorAll("[data-s]").forEach(b => b.onchange = () => { b.checked ? SX.sel.add(b.dataset.s) : SX.sel.delete(b.dataset.s); pintarGraficas(); cuenta(); });
    q("sx-lista").querySelectorAll(".sx-grupo").forEach(b => b.onclick = e => {
      e.preventDefault(); e.stopPropagation();
      cat.filter(s => s.grupo === b.dataset.g && !siempreCero(s.id)).forEach(s => SX.sel.add(s.id)); pintar();
    });
    cuenta();
  }
  function cuenta() { q("sx-cuenta").textContent = SX.sel.size ? `${SX.sel.size} marcadas` : ""; }

  // ------------------------------------------------------------ gráficas
  function pintarGraficas() {
    const g = q("sx-graficas"); if (!g) return;
    const cat = catalogo(), ids = [...SX.sel].filter(id => cat.some(s => s.id === id));
    if (!ids.length) { g.innerHTML = `<p class="sx-vacio">Marca series en la lista de la izquierda. «todo» marca un grupo entero.</p>`; return; }
    const meta = id => cat.find(s => s.id === id);
    if (SX.modo === "comparar" && SX.ambito !== "todos") {
      g.innerHTML = `<div class="sx-comp"><div class="sx-nota">Cada serie va en su propia escala (0 = su mínimo, 100 = su máximo) para ver cuándo sube y baja cada una. Pasa el cursor para leer los valores.</div>
        <canvas id="sx-cv-comp"></canvas><div class="sx-ley" id="sx-ley"></div></div>`;
      const ss = ids.map((id, k) => ({ ...lineas(id)[0], nombre: meta(id).nombre, unidad: meta(id).unidad, color: COLORES[k % COLORES.length] }));
      grafica(q("sx-cv-comp"), ss, { normalizar: true, ley: q("sx-ley") });
      return;
    }
    g.innerHTML = `<div class="sx-rejilla">${ids.map(id => {
      const m = meta(id), L = lineas(id);
      const ult = SX.ambito === "todos" ? "" : `${nf(L[0].v.at(-1), dec(L[0].v.at(-1) || 0))} ${esc(m.unidad)}`;
      return `<figure class="sx-fig"><figcaption><b title="${esc(m.definicion || "")}">${esc(m.nombre)}</b><span>${ult}</span>
        <button class="sx-quitar" data-q="${id}" aria-label="Quitar ${esc(m.nombre)}">×</button></figcaption>
        <canvas data-g="${id}"></canvas>${SX.ambito === "todos" ? `<div class="sx-ley"></div>` : ""}</figure>`;
    }).join("")}</div>`;
    g.querySelectorAll("canvas[data-g]").forEach(cv => {
      const id = cv.dataset.g, m = meta(id);
      let L = lineas(id);
      if (SX.ambito === "todos") L = L.slice(0, 8).map((l, k) => ({ ...l, color: COLORES[k % COLORES.length] }));
      else L = L.map(l => ({ ...l, nombre: m.nombre, color: "#8b5a2b" }));
      grafica(cv, L.map(l => ({ ...l, unidad: m.unidad })), { ley: cv.parentElement.querySelector(".sx-ley") });
    });
    g.querySelectorAll("[data-q]").forEach(b => b.onclick = () => { SX.sel.delete(b.dataset.q); pintar(); });
  }

  // varias líneas en un lienzo, con su eje de años y una lectura bajo el cursor
  function grafica(cv, ss, op = {}) {
    const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (!W || !H) return;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d");
    const todos = ss.flatMap(s => s.t);
    if (!todos.length) return;
    const x0 = Math.min(...todos), x1 = Math.max(...todos);
    const rango = s => { const v = s.v.filter(isFinite); let lo = Math.min(...v), hi = Math.max(...v); if (!(hi > lo)) { hi = lo + 1; } return [lo, hi]; };
    let lo, hi;
    if (op.normalizar) { lo = 0; hi = 100; }
    else { const r = ss.map(rango); lo = Math.min(...r.map(x => x[0])); hi = Math.max(...r.map(x => x[1])); if (lo > 0 && lo < hi * 0.35) lo = 0; }
    const pL = 46, pR = 10, pT = 8, pB = 20;
    const X = x => pL + (x - x0) / Math.max(x1 - x0, 1e-9) * (W - pL - pR), Y = y => pT + (1 - (y - lo) / (hi - lo)) * (H - pT - pB);
    const val = (s, y) => op.normalizar ? (() => { const [a, b] = rango(s); return (y - a) / (b - a) * 100; })() : y;
    const dibujar = hx => {
      g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
      g.font = "10.5px Archivo, sans-serif"; g.fillStyle = "#5d6a65"; g.strokeStyle = "#e1e6e1"; g.lineWidth = 1;
      for (let k = 0; k <= 4; k++) {
        const y = lo + (hi - lo) * k / 4, py = Y(y);
        g.beginPath(); g.moveTo(pL, py); g.lineTo(W - pR, py); g.stroke();
        g.textBaseline = "middle"; g.textAlign = "right"; g.fillText(op.normalizar ? `${k * 25}` : nf(y, dec(hi - lo)), pL - 5, py);
      }
      // años: una marca cada 5, 10 o 20 según el ancho
      const paso = [1, 2, 5, 10, 20, 50].find(p => (x1 - x0) / p * 34 < W - pL - pR) || 100;
      g.textAlign = "center"; g.textBaseline = "top";
      for (let a = Math.ceil(x0 / paso) * paso; a <= x1; a += paso) { g.fillText(`${a}`, X(a), H - pB + 5); g.beginPath(); g.moveTo(X(a), H - pB); g.lineTo(X(a), H - pB + 3); g.stroke(); }
      g.textAlign = "left";
      for (const s of ss) {
        g.beginPath(); s.t.forEach((x, k) => { const px = X(x), py = Y(val(s, s.v[k])); k ? g.lineTo(px, py) : g.moveTo(px, py); });
        g.strokeStyle = s.color || "#8b5a2b"; g.lineWidth = ss.length > 1 ? 1.5 : 1.7; g.stroke();
      }
      if (hx != null) {
        const tx = x0 + (hx - pL) / (W - pL - pR) * (x1 - x0);
        g.strokeStyle = "rgba(30,43,47,.35)"; g.beginPath(); g.moveTo(hx, pT); g.lineTo(hx, H - pB); g.stroke();
        const filas = ss.map(s => { let k = 0, d = Infinity; s.t.forEach((x, i) => { const e = Math.abs(x - tx); if (e < d) { d = e; k = i; } });
          g.fillStyle = s.color || "#8b5a2b"; g.beginPath(); g.arc(X(s.t[k]), Y(val(s, s.v[k])), 3, 0, 6.283); g.fill();
          return { s, t: s.t[k], v: s.v[k] }; });
        if (op.ley) op.ley.innerHTML = `<b>${SX.paso === "anio" ? "Año" : "Año"} ${nf(filas[0].t, SX.paso === "anio" ? 0 : 1)}</b>` + filas.map(f =>
          `<span><i style="background:${f.s.color || "#8b5a2b"}"></i>${esc(f.s.nombre || "")} <b>${nf(f.v, dec(f.v || 0))}</b> ${esc(f.s.unidad || "")}</span>`).join("");
        else cv.title = `${nf(filas[0].t, 1)}: ${nf(filas[0].v, dec(filas[0].v || 0))}`;
      } else if (op.ley) {
        op.ley.innerHTML = ss.map(s => `<span><i style="background:${s.color || "#8b5a2b"}"></i>${esc(s.nombre || "")}${op.normalizar ? "" : ` <b>${nf(s.v.at(-1), dec(s.v.at(-1) || 0))}</b>`}</span>`).join("");
      }
    };
    dibujar(null);
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(); const hx = e.clientX - r.left; if (hx >= pL && hx <= W - pR) dibujar(hx); };
    cv.onmouseleave = () => dibujar(null);
  }

  // ------------------------------------------------------------ CSV de lo marcado (lo que se ve: ámbito y paso)
  function descargarMarcado() {
    const cat = catalogo(), ids = [...SX.sel].filter(id => cat.some(s => s.id === id));
    if (!ids.length) return;
    let filas, cab;
    if (SX.ambito === "todos") {
      cab = ["asentamiento", "anio", ...ids];
      filas = [];
      const porA = new Map();
      for (const id of ids) for (const l of lineas(id)) { if (!porA.has(l.nombre)) porA.set(l.nombre, new Map()); l.t.forEach((t, k) => { const m = porA.get(l.nombre); if (!m.has(t)) m.set(t, {}); m.get(t)[id] = l.v[k]; }); }
      for (const [a, m] of porA) for (const [t, o] of m) filas.push([a, t, ...ids.map(i => o[i] ?? "")]);
    } else {
      const L = ids.map(id => lineas(id)[0]);
      cab = [SX.paso === "anio" ? "anio" : "anio_decimal", ...ids];
      filas = L[0].t.map((t, k) => [t, ...L.map(l => l.v[k] ?? "")]);
    }
    const txt = "﻿" + [cab, ...filas].map(f => f.map(v => typeof v === "string" && /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v).join(",")).join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([txt], { type: "text/csv" }));
    a.download = `series_${SX.ambito}_${SX.paso}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
})();
