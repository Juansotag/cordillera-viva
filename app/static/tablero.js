// ---------------------------------------------------------------- tablero de una partida (pestaña Poblamiento)
// Una hoja grande con indicadores, composición (donas y áreas apiladas), distribuciones de hoy (pirámide, histogramas,
// Lorenz), comparación entre asentamientos y desastres. Solo lee: /series_todas, /asentamientos_series y /tablero.
(() => {
  const TB = { abierto: false, aid: "territorio", desde: null, hasta: null, D: null, A: null, F: null, valA: {} };
  const q = id => document.getElementById(id);
  const nf = (v, d = 0) => (v == null || !isFinite(v)) ? "—" : Number(v).toLocaleString("es", { minimumFractionDigits: d, maximumFractionDigits: d });
  const dec = v => Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2;
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // paleta categórica validada (orden fijo; un noveno grupo va a «otros»)
  const CAT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#0ca30c", "#6250d6", "#e34948"];
  const UNO = "#8b5a2b";
  // de qué viven los hogares: las mismas categorías y colores hoy y en el tiempo
  const MEDIOS = [["medio_empleo", "Empleo con sueldo", "#2b3a8f"], ["medio_comercio", "Comercio", "#c76b12"], ["medio_finca", "Finca", "#1baf7a"], ["medio_finca_arrieria", "Finca y arriería", "#0ca30c"], ["medio_ganado", "Ganado", "#eda100"],
                  ["medio_jornal", "Jornal", "#e87ba4"], ["medio_arrieria", "Arriería", "#eb6834"], ["medio_mineria", "Minería", "#6250d6"],
                  ["medio_pesca", "Pesca", "#2a78d6"], ["medio_boga", "Boga (carga por el agua)", "#57b6e6"], ["medio_sin", "Sin tierra ni trabajo", "#8a8f8c"]];
  const CAUSAS = [["muertes_hambre", "Hambre"], ["muertes_infantil", "Infantil"], ["muertes_enfermedad", "Enfermedad"], ["muertes_fiebres", "Fiebres"],
                  ["muertes_vejez", "Vejez"], ["muertos_desastre", "Desastres"]];                     // una sola serie: el color de las curvas de nivel de la app
  const TINTA = "#1e2b2f", GRIS = "#5d6a65", REJ = "#e1e6e1";
  const base = () => `/api/territorio/${window.TER.mid}/${window.TER.pid}`;
  const json = r => fetch(r).then(async x => { const j = await x.json(); if (!x.ok || j.error) throw new Error(j.error || x.statusText); return j; });

  window.abrirTablero = async function () {
    if (!window.TER || !window.TER.pid) return;
    if (TB.pid !== window.TER.pid) { TB.pid = window.TER.pid; TB.desde = TB.hasta = null; TB.aid = "territorio"; }
    armar(); TB.abierto = true; TB.D = null; TB.A = null; TB.F = null; TB.W = null; TB.valA = {};
    q("tb-cuerpo").innerHTML = `<p class="tb-cargando">Armando el tablero…</p>`;
    try { await cargar(); pintar(); } catch (e) { q("tb-cuerpo").innerHTML = `<p class="tb-cargando">${esc(e.message)}</p>`; }
  };

  function armar() {
    let el = q("tb");
    if (el) { el.hidden = false; return; }
    el = document.createElement("div"); el.id = "tb"; el.className = "sx"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Tablero de la partida");
    el.innerHTML = `<div class="sx-hoja tb-hoja">
      <header class="sx-cab">
        <div class="sx-tit"><h2>Tablero</h2><span class="sx-sub" id="tb-sub"></span></div>
        <div class="sx-ctl">
          <label>Ámbito <select id="tb-ambito"></select></label>
          <label>Años <input id="tb-desde" type="number" min="0" step="1" style="width:64px"> a <input id="tb-hasta" type="number" min="0" step="1" style="width:64px"></label>
          <button class="boton claro peque" id="tb-series">Ver todas las series</button>
          <a class="boton peque" id="tb-zip" download>Descargar todo (ZIP)</a>
          <button class="boton claro peque" id="tb-cerrar">Cerrar</button>
        </div>
      </header>
      <div class="tb-cuerpo" id="tb-cuerpo"></div>
      <div class="tb-tip" id="tb-tip" hidden></div></div>`;
    document.body.appendChild(el);
    q("tb-cerrar").onclick = cerrar;
    el.addEventListener("click", e => { if (e.target === el) cerrar(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape" && TB.abierto) cerrar(); });
    q("tb-series").onclick = () => { cerrar(); window.abrirExplorador && window.abrirExplorador(); };
    q("tb-ambito").onchange = async e => { TB.aid = e.target.value; TB.F = null; await cargar(); pintar(); };
    const rango = () => { TB.desde = +q("tb-desde").value; TB.hasta = +q("tb-hasta").value; pintar(); };
    q("tb-desde").onchange = rango; q("tb-hasta").onchange = rango;
    new ResizeObserver(() => TB.abierto && TB.D && pintar()).observe(q("tb-cuerpo"));
  }
  function cerrar() { TB.abierto = false; const el = q("tb"); if (el) el.hidden = true; }

  async function cargar() {
    q("tb-zip").href = `${base()}/compendio.zip`;
    const aid = TB.aid === "territorio" ? "" : TB.aid;
    const [D, A, F] = await Promise.all([
      TB.D ? TB.D : json(`${base()}/series_todas?paso=anio`),
      TB.A ? TB.A : json(`${base()}/asentamientos_series`).catch(() => ({ asentamientos: [], catalogo: [] })),
      json(`${base()}/tablero${aid !== "" ? `?aid=${aid}` : ""}`)]);
    TB.D = D; TB.A = A; TB.F = F;
    if (!TB.W) TB.W = await json(`${base()}/series?ids=${CAUSAS.map(c => c[0]).join(",")}`);   // conteos semanales: se suman
    if (TB.aid !== "territorio" && !TB.valA[TB.aid]) TB.valA[TB.aid] = (await json(`${base()}/asentamientos_series?aid=${TB.aid}`)).valores;
    const ops = [`<option value="territorio">Todo el territorio</option>`];
    for (const a of (A.asentamientos || []).filter(a => a.vivo || a.meses > 0).sort((x, y) => (y.poblacion || 0) - (x.poblacion || 0)))
      ops.push(`<option value="${a.id}">${esc(a.nombre)}</option>`);
    q("tb-ambito").innerHTML = ops.join("");
    q("tb-ambito").value = String(TB.aid);
    const t = D.t || [];
    if (TB.desde == null || TB.hasta == null) { TB.desde = t[0] || 0; TB.hasta = t.at(-1) || 0; }
    q("tb-desde").value = TB.desde; q("tb-hasta").value = TB.hasta;
    q("tb-desde").max = q("tb-hasta").max = t.at(-1) || 0;
    const nombre = TB.aid === "territorio" ? "Todo el territorio" : (q("tb-ambito").selectedOptions[0] || {}).text;
    q("tb-sub").textContent = `${nombre} · ${nf(F.personas)} personas en ${nf(F.hogares)} hogares · años completos ${t[0] ?? "—"} a ${t.at(-1) ?? "—"}`;
  }

  // ------------------------------------------------------------ datos de series en el rango
  const serie = id => {
    const D = TB.D;
    const v = id === "km_caminos" ? D.t.map((_, k) => [1, 2, 3, 4].reduce((a, n) => a + ((D.valores[`km_camino_${n}`] || [])[k] || 0), 0)) : (D.valores[id] || []);
    const t = D.t.filter(x => x >= TB.desde && x <= TB.hasta);
    return { t, v: t.map(x => v[D.t.indexOf(x)]) };
  };
  const unidad = id => id === "km_caminos" ? "km" : ((TB.D.catalogo.find(c => c.id === id) || {}).unidad || "");
  function serieA(id) {                       // por asentamiento: meses -> promedio por año
    const S = TB.valA[TB.aid]; if (!S) return { t: [], v: [] };
    const acc = new Map();
    S.semana.forEach((s, k) => { const y = Math.floor(s / 52); if (y < TB.desde || y > TB.hasta) return; const e = acc.get(y) || [0, 0]; e[0] += S[id][k]; e[1]++; acc.set(y, e); });
    return { t: [...acc.keys()], v: [...acc.values()].map(([s, n]) => s / n) };
  }

  // ------------------------------------------------------------ armado
  function pintar() {
    const c = q("tb-cuerpo"); if (!c || !TB.D || !TB.F) return;
    const terr = TB.aid === "territorio";
    const kpis = terr
      ? [["poblacion", "Población", "personas"], ["hambre_pct", "Hogares con hambre", "%"], ["ingreso_pc", "Ingreso por persona", "$/año"],
         ["gini", "Desigualdad (Gini)", "0-1"], ["pae", "Pérdida anual esperada", "$"], ["km_caminos", "Km de caminos", "km"],
         ["depositos", "Depósitos en los bancos", "$"], ["tasa_prestamo", "Tasa de los préstamos", "% anual"],
         ["carga_agua_pct", "Carga por el agua", "%"], ["tasa_prestamistas", "Tasa de los prestamistas", "% anual"]]
      : [["poblacion", "Población", "personas"], ["hogares", "Hogares", ""], ["hambre_pct", "Hogares con hambre", "%"],
         ["ingreso_pc", "Ingreso por persona", "$/semana"], ["ha_cultivo", "Cultivos", "ha"], ["reses", "Reses", "cabezas"]];
    const paneles = [
      ["kpi", "", 12],
      ["poblacion", terr ? "Población, llegadas y salidas" : "Población del asentamiento", 6],
      ["usos", terr ? "Uso del suelo en el tiempo" : "Fincas del asentamiento en el tiempo", 6],
      ["cultivos", "Cultivos hoy (ha)" + (terr ? "" : " · todo el territorio"), 4], ["medios", "De qué viven los hogares hoy", 4], ["asent", "Población por asentamiento hoy", 4],
      ["piramide", "Pirámide de edades hoy", 4], ["riqueza", "Dinero por hogar hoy", 4], ["lorenz", "Desigualdad hoy (curva de Lorenz)", 4],
      ["muertes", "Muertes por causa, por década" + (terr ? "" : " · todo el territorio"), 6], ["fincas", "Tamaño de las fincas hoy", 3], ["costo", "Costo de llevar 1 kg a la puerta hoy", 3],
      ["dinero", "Dinero y crédito" + (terr ? "" : " · todo el territorio"), 6], ["tasas", "Tasas de interés" + (terr ? "" : " · todo el territorio"), 6],
      ["multiplicador", "Multiplicador del dinero" + (terr ? "" : " · todo el territorio"), 4], ["bancos", "Bancos hoy: depósitos y préstamos", 4],
      ["salidas", "Salidas al mundo hoy: carga (t/año)", 4],
      ["oficios", "De qué viven los hogares, en el tiempo" + (terr ? "" : " · todo el territorio"), 8],
      ["prestamistas", "Hogares que también prestan plata" + (terr ? "" : " · todo el territorio"), 4],
      ["educacion", "Escuela: cobertura y repitencia" + (terr ? "" : " · todo el territorio"), 6],
      ["empleo", "Empleo con sueldo y comercio" + (terr ? "" : " · todo el territorio"), 6],
      ["elecciones", "Elecciones: votos por partido" + (terr ? "" : " · todo el territorio"), 6],
      ["concejo", "Concejo y alcalde hoy" + (terr ? "" : " · todo el territorio"), 6],
      ["resultados", "Resultados de cada elección" + (terr ? "" : " · todo el territorio"), 6],
      ["puestos", "Puestos con sueldo hoy" + (terr ? "" : " · todo el territorio"), 6],
      ["fiscal", "Finanzas del municipio: quién pone la plata" + (terr ? "" : " · todo el territorio"), 6],
      ["ingresos_muni", "De dónde sale la plata del municipio" + (terr ? "" : " · todo el territorio"), 6],
      ["gastos_muni", "En qué se va: nómina propia, mantenimiento y atrasos" + (terr ? "" : " · todo el territorio"), 6],
      ["deuda_muni", "Deuda del municipio y acuerdo de reestructuración" + (terr ? "" : " · todo el territorio"), 6],
      ["recortes", "Recortes: hacinamiento, enfermeros y caminos" + (terr ? "" : " · todo el territorio"), 6],
      ["escolaridad", "Bachilleres y años de escuela" + (terr ? "" : " · todo el territorio"), 6],
      ["fletes", "Transporte: flete y carga" + (terr ? "" : " · todo el territorio"), 12],
      ["eventos", "Desastres: cuándo, qué y cuánto costaron" + (terr ? "" : " · todo el territorio"), 12]];
    c.innerHTML = `<div class="tb-rejilla">${paneles.map(([id, t, w]) => id === "kpi"
      ? `<div class="tb-kpis" style="grid-column: span ${w}">${kpis.map(([k, n]) => `<div class="tb-kpi" data-k="${k}"><span class="e">${esc(n)}</span><span class="v"></span><span class="d"></span><canvas></canvas></div>`).join("")}</div>`
      : `<figure class="tb-panel" style="grid-column: span ${w}" data-p="${id}"><figcaption>${esc(t)}</figcaption><canvas></canvas><div class="tb-ley"></div></figure>`).join("")}</div>`;
    // indicadores
    c.querySelectorAll(".tb-kpi").forEach(el => {
      const k = el.dataset.k, s = terr ? serie(k) : serieA(k), v = s.v;
      const u = terr ? unidad(k).replace("/semana", "/año") : (kpis.find(x => x[0] === k) || [])[2];
      el.querySelector(".v").innerHTML = `${nf(v.at(-1), dec(v.at(-1) || 0))} <small>${esc(u || "")}</small>`;
      if (v.length > 1) {
        const d = v.at(-1) - v.at(-2), pct = v.at(-2) ? 100 * d / Math.abs(v.at(-2)) : null;
        el.querySelector(".d").textContent = `${d >= 0 ? "▲" : "▼"} ${nf(Math.abs(d), dec(d))}${pct != null && isFinite(pct) ? ` (${nf(pct, 0)} %)` : ""} frente al año anterior`;
      }
      lineas(el.querySelector("canvas"), [{ t: s.t, v, color: UNO }], { mini: true });
    });
    const P = id => c.querySelector(`[data-p="${id}"]`);
    const cv = id => P(id).querySelector("canvas"), ley = id => P(id).querySelector(".tb-ley");
    // población
    if (terr) {
      lineas(cv("poblacion"), [{ nombre: "Población", ...serie("poblacion"), color: CAT[0], u: "personas" }], { ley: ley("poblacion") });
      const ll = serie("llegadas"), sa = serie("salidas");
      ley("poblacion").innerHTML += `<span class="tb-nota">En el rango llegaron ${nf(ll.v.reduce((a, b) => a + b, 0))} personas y se fueron ${nf(sa.v.reduce((a, b) => a + b, 0))}.</span>`;
    } else lineas(cv("poblacion"), [{ nombre: "Población", ...serieA("poblacion"), color: CAT[0], u: "personas" }], { ley: ley("poblacion") });
    // uso del suelo apilado
    if (terr) {
      const capas = [["ha_cultivo", "Cultivos", "#c09e44"], ["ha_potrero", "Potreros", "#ced676"], ["ha_rastrojo", "Rastrojo", "#9ca460"],
                     ["ha_bosque", "Monte", "#3f6b34"], ["ha_abierto", "Abierto", "#c8c2ae"]];
      apiladas(cv("usos"), capas.map(([k, n, col]) => ({ nombre: n, ...serie(k), color: col, u: "ha" })), ley("usos"));
    } else {
      apiladas(cv("usos"), [{ nombre: "Cultivos", ...serieA("ha_cultivo"), color: "#c09e44", u: "ha" }, { nombre: "Potreros", ...serieA("ha_potrero"), color: "#ced676", u: "ha" }], ley("usos"));
    }
    const F = TB.F;
    dona(cv("cultivos"), (F.cultivos || []).map(([n, col, ha]) => ({ nombre: n, valor: ha, color: col })), ley("cultivos"), "ha");
    const colMedio = Object.fromEntries(MEDIOS.map(([, n, c]) => [n, c]));
    const med = Object.entries(F.medios || {}).sort((a, b) => MEDIOS.findIndex(m => m[1] === a[0]) - MEDIOS.findIndex(m => m[1] === b[0]));
    dona(cv("medios"), med.map(([n, v], k) => ({ nombre: n, valor: v, color: colMedio[n] || CAT[k % CAT.length] })), ley("medios"), "hogares");
    barrasH(cv("asent"), (F.asentamientos || []).slice(0, 10).map(a => ({ nombre: a.nombre, valor: a.poblacion, marca: TB.aid !== "territorio" && String(a.id) === String(TB.aid) })), "personas");
    piramide(cv("piramide"), F.piramide, ley("piramide"));
    histograma(cv("riqueza"), F.dinero || [], { u: "$", color: CAT[0], log: true });
    lorenz(cv("lorenz"), F.dinero || [], ley("lorenz"));
    const W_ = TB.W || { semana: [], valores: {} };
    const semT = W_.semana.map(s_ => s_ / 52);
    barrasApiladas(cv("muertes"), CAUSAS.map(([k, n], i) => {
      const t = [], v = [];
      semT.forEach((x, j) => { if (x >= TB.desde && x < TB.hasta + 1) { t.push(Math.floor(x)); v.push((W_.valores[k] || [])[j] || 0); } });
      return { nombre: n, t, v, color: CAT[i] };
    }), ley("muertes"));
    histograma(cv("fincas"), (F.fincas_ha || []).filter(x => x > 0), { u: "ha", color: CAT[2] });
    histograma(cv("costo"), F.costo_puerta || [], { u: "$/kg", color: CAT[3] });
    eventos(cv("eventos"), (F.eventos || []).filter(e => e.semana / 52 >= TB.desde && e.semana / 52 <= TB.hasta + 1), ley("eventos"));
    // dinero, crédito y bancos (fase 8)
    const hay = id => (TB.D.valores[id] || []).some(v => v);
    if (hay("efectivo") || hay("depositos")) {
      lineas(cv("dinero"), [["efectivo", "Efectivo", CAT[0]], ["depositos", "Depósitos", CAT[2]], ["prestamos_bancos", "Préstamos de los bancos", CAT[1]],
                            ["prestamos_informales", "Préstamos de los prestamistas", CAT[3]], ["deuda_hogares", "Deuda total de los hogares", CAT[7]]]
        .map(([k, n, col]) => ({ nombre: n, ...serie(k), color: col, u: "$" })), { ley: ley("dinero") });
      lineas(cv("tasas"), [["tasa_referencia", "Referencia (banco central)", GRIS], ["tasa_afuera", "Colocación afuera", CAT[5]], ["tasa_prestamo", "Préstamos bancarios", CAT[1]],
                           ["tasa_deposito", "Depósitos", CAT[2]], ["tasa_prestamistas", "Prestamistas", CAT[3]]]
        .map(([k, n, col]) => ({ nombre: n, ...serie(k), color: col, u: "% anual" })), { ley: ley("tasas") });
      lineas(cv("multiplicador"), [{ nombre: "Del modelo", ...serie("multiplicador"), color: CAT[0], u: "×" },
                                   { nombre: "Teórico: (1 + c) / (c + encaje)", ...serie("multiplicador_teorico"), color: GRIS, u: "×" }], { ley: ley("multiplicador") });
    } else ["dinero", "tasas", "multiplicador"].forEach(id => vacio(cv(id), "Todavía no hay crédito ni bancos"));
    const bs = F.bancos || [];
    if (bs.length) barrasApiladasH(cv("bancos"), bs.map(b => ({ nombre: b.nombre, partes: [["Depósitos", b.depositos, CAT[2]], ["Préstamos", b.prestamos, CAT[1]], ["Capital", Math.max(0, b.capital), CAT[6]]],
      nota: `préstamo ${nf(b.tasa_prestamo, 1)} % · depósito ${nf(b.tasa_deposito, 1)} %` })), ley("bancos"), "$");
    else vacio(cv("bancos"), "No hay bancos abiertos");
    const sl = F.salidas || [];
    barrasH(cv("salidas"), sl.map(x => ({ nombre: x.nombre, valor: x.carga_t })), "t/año");
    if ((TB.D.valores.medio_finca || []).length) apiladas(cv("oficios"), MEDIOS.map(([k, n, col]) => ({ nombre: n, ...serie(k), color: col, u: "hogares" })), ley("oficios"));
    lineas(cv("prestamistas"), [{ nombre: "Hogares prestamistas", ...serie("prestamistas"), color: CAT[6], u: "hogares" }], { ley: ley("prestamistas") });
    if ((TB.D.valores.matricula || []).length) {
      lineas(cv("educacion"), [{ nombre: "Cobertura (%)", ...serie("cobertura_escolar"), color: CAT[0], u: "%" }, { nombre: "Repitencia (%)", ...serie("repitencia"), color: CAT[7], u: "%" },
                               { nombre: "Alumnos por profesor", ...serie("alumnos_por_profesor"), color: CAT[3], u: "alumnos" }], { ley: ley("educacion") });
      lineas(cv("empleo"), [["profesores", "Profesores y directores", CAT[0]], ["medicos", "Médicos", CAT[7]], ["enfermeros", "Enfermeros", CAT[4]], ["policias", "Policías", "#3e5a73"],
                            ["funcionarios", "Funcionarios", CAT[6]], ["cajeros", "Cajeros", CAT[2]], ["tenderos", "Tenderos y ayudantes", "#c76b12"]]
        .map(([k, n, col]) => ({ nombre: n, ...serie(k), color: col, u: "personas" })), { ley: ley("empleo") });
      const PART = [["conservador", "Conservador", "#2a5bd7"], ["liberal", "Liberal", "#d93a2b"], ["socialista", "Socialista", "#b0186d"], ["cristiano", "Cristiano", "#7b4fc4"], ["tecnocrata", "Tecnócrata", "#13866f"]];
      lineas(cv("elecciones"), PART.map(([k, n, col]) => ({ nombre: n, ...serie("votos_" + k), color: col, u: "%" })).concat([{ nombre: "Participación", ...serie("participacion"), color: "#8a8f8c", u: "%" }]), { ley: ley("elecciones") });
      const G = TB.F.gobierno;
      cv("concejo").style.height = "250px";
      if (G && G.concejo.length) hemiciclo(cv("concejo"), G, ley("concejo")); else vacio(cv("concejo"), "Todavía no hay concejo");
      if (G && G.elecciones.length) {
        const orden = Object.keys(G.partidos);
        cv("resultados").style.height = `${Math.max(210, 36 * G.elecciones.length + 12)}px`;
        barrasApiladasH(cv("resultados"), G.elecciones.slice().reverse().map(e => {
          const tot = Object.values(e.votos).reduce((a, b) => a + b, 0) || 1;
          return { nombre: `Año ${Math.floor(e.semana / 52)}${e.motivo !== "periodo" ? " (anticipada)" : ""}`,
                   partes: orden.map(k => [G.partidos[k].nombre, 100 * (e.votos[k] || 0) / tot, G.partidos[k].color]),
                   nota: `Gana ${e.alcalde} (${G.partidos[e.partido].nombre}) · votó el ${nf(100 * e.votantes / Math.max(1, e.adultos))} % · concejo: ${orden.filter(k => e.sillas[k]).map(k => `${G.partidos[k].nombre.replace(/^(Partido|Movimiento) /, "")} ${e.sillas[k]}`).join(", ")}` };
        }), ley("resultados"), "% de los votos");
      } else vacio(cv("resultados"), "Todavía no hay elecciones");
      const PU = TB.F.puestos;
      if (PU && Object.keys(PU.por_tipo).length) {
        cv("puestos").style.height = `${Math.max(210, 36 * Object.keys(PU.por_tipo).length + 12)}px`;
        barrasApiladasH(cv("puestos"), Object.entries(PU.por_tipo).map(([n, [loc, ext, vac]]) => ({ nombre: n,
          partes: [["Del territorio", loc, CAT[2]], ["Vino de afuera", ext, CAT[0]], ["Vacante", vac, "#c9cfc9"]],
          nota: `sueldo $${nf(PU.sueldos[n], 0)} al mes` })), ley("puestos"), "puestos");
        ley("puestos").innerHTML += `<span class="tb-nota">Sueldo de referencia: $${nf(PU.sueldo_ref, 1)} al mes. Jubilados con pensión: ${nf(PU.pensionados)} ($${nf(PU.pensiones_mes, 0)} al mes, los paga la Nación).</span>`;
      } else vacio(cv("puestos"), "Todavía no hay puestos con sueldo");
      if ((TB.D.valores.autonomia || []).some(x => x > 0))
        lineas(cv("fiscal"), [{ nombre: "Autonomía fiscal", ...serie("autonomia"), color: CAT[2], u: "%" },
                              { nombre: "La Nación pone de educación", ...serie("sgp_edu"), color: CAT[0], u: "%" },
                              { nombre: "La Nación pone de salud", ...serie("sgp_sal"), color: CAT[1], u: "%" },
                              { nombre: "Tope de alumnos por curso", ...serie("cupo_curso"), color: "#8a8f8a", u: "alumnos" }], { ley: ley("fiscal") });
      else vacio(cv("fiscal"), "Todavía no hay municipio, o la partida aún no ha corrido un febrero con las reglas nuevas");
      const hay = id => (TB.D.valores[id] || []).some(x => x > 0);
      if (hay("giro_educacion") || hay("recaudo_mes")) {
        lineas(cv("ingresos_muni"), [{ nombre: "Recaudo propio", ...serie("recaudo_mes"), color: CAT[2], u: "$/mes" },
                                     { nombre: "Giro para educación", ...serie("giro_educacion"), color: CAT[0], u: "$/mes" },
                                     { nombre: "Giro para salud", ...serie("giro_salud"), color: CAT[1], u: "$/mes" },
                                     { nombre: "Giro de propósito general", ...serie("giro_general"), color: CAT[3], u: "$/mes" }], { ley: ley("ingresos_muni") });
        lineas(cv("gastos_muni"), [{ nombre: "Nómina que paga el municipio", ...serie("nomina_propia"), color: CAT[0], u: "$/mes" },
                                   { nombre: "Mantenimiento", ...serie("mantenimiento_mes"), color: CAT[1], u: "$/mes" },
                                   { nombre: "Sueldos atrasados en el año", ...serie("atraso_sueldos"), color: CAT[4], u: "$" }], { ley: ley("gastos_muni") });
        lineas(cv("deuda_muni"), [{ nombre: "Deuda del municipio", ...serie("deuda_municipal"), color: CAT[4], u: "$" },
                                  { nombre: "Tesoro", ...serie("tesoro"), color: CAT[2], u: "$" }], { ley: ley("deuda_muni") });
        const ac = serie("acuerdo_reestructuracion"), anios = ac.t.filter((_, k) => ac.v[k] > 0.5);
        if (anios.length) ley("deuda_muni").innerHTML += `<span class="tb-nota">En acuerdo de reestructuración en los años: ${anios.join(", ")}.</span>`;
        lineas(cv("recortes"), [{ nombre: "Alumnos por curso (promedio)", ...serie("alumnos_por_curso"), color: CAT[0], u: "alumnos" },
                                { nombre: "Tope de alumnos por curso", ...serie("cupo_curso"), color: "#8a8f8a", u: "alumnos" },
                                { nombre: "Enfermeros frente a la norma", ...serie("enfermeros_norma"), color: CAT[1], u: "%" },
                                { nombre: "Caminos deteriorados (acumulado)", ...serie("km_deteriorados"), color: CAT[3], u: "km" }], { ley: ley("recortes") });
      } else ["ingresos_muni", "gastos_muni", "deuda_muni", "recortes"].forEach(k => vacio(cv(k), "Todavía no hay datos: la partida no ha corrido un mes con las series nuevas"));
      lineas(cv("escolaridad"), [{ nombre: "Bachilleres", ...serie("bachilleres"), color: CAT[0], u: "personas" }], { ley: ley("escolaridad") });
    }
    lineas(cv("fletes"), [{ nombre: "Factor del flete (× referencia)", ...serie("factor_flete"), color: CAT[1], u: "×" },
                          { nombre: "Factor del flete por el agua", ...serie("factor_flete_agua"), color: CAT[2], u: "×" },
                          { nombre: "Costo medio a la puerta ($/kg × 100)", t: serie("costo_puerta_medio").t, v: serie("costo_puerta_medio").v.map(v => 100 * v), color: CAT[0], u: "¢/kg" }], { ley: ley("fletes") });
  }
  // concejo en hemiciclo: una silla por concejal, de izquierda a derecha por partido; el color del alcalde en el centro
  function hemiciclo(cv, G, el) {
    const { g, W, H } = lienzo(cv);
    const ORD = ["socialista", "liberal", "tecnocrata", "cristiano", "conservador"];
    const sillas = G.concejo.slice().sort((a, b) => ORD.indexOf(a) - ORD.indexOf(b)), n = sillas.length;
    const filas = n <= 12 ? 1 : 2;
    // radio de cada fila y cuántas sillas le tocan (proporcional al largo del arco); abajo quedan dos líneas de texto
    const cx = W / 2, R = Math.max(40, Math.min(W / 2 - 20, H - 70)), cy = 18 + R;
    const radios = [...Array(filas)].map((_, k) => filas === 1 ? R * 0.8 : R * (0.55 + 0.45 * k / (filas - 1)));
    const sumR = radios.reduce((a, b) => a + b, 0);
    let cupos = radios.map(r => Math.max(2, Math.round(n * r / sumR)));
    while (cupos.reduce((a, b) => a + b, 0) > n) cupos[cupos.indexOf(Math.max(...cupos))]--;
    while (cupos.reduce((a, b) => a + b, 0) < n) cupos[cupos.length - 1]++;
    const pos = [];
    radios.forEach((r, k) => { const m = cupos[k]; for (let i = 0; i < m; i++) { const t = m === 1 ? Math.PI / 2 : Math.PI - Math.PI * i / (m - 1); pos.push({ x: cx + r * Math.cos(t), y: cy - r * Math.sin(t), t }); } });
    pos.sort((a, b) => b.t - a.t || a.y - b.y);
    const paso = Math.min(...radios.map((r, k) => cupos[k] > 1 ? Math.PI * r / (cupos[k] - 1) : 99)), entre = filas > 1 ? radios[1] - radios[0] : 99;
    const rad = Math.max(4, Math.min(16, 0.42 * Math.min(paso, entre)));
    pos.forEach((p, i) => { const k = sillas[i]; g.fillStyle = G.partidos[k].color; g.beginPath(); g.arc(p.x, p.y, rad, 0, 2 * Math.PI); g.fill(); });
    g.fillStyle = TINTA; g.textAlign = "center"; g.textBaseline = "alphabetic"; g.font = "600 15px Archivo, sans-serif";
    g.fillText(`${n}`, cx, cy - 18); g.font = "10.5px Archivo, sans-serif"; g.fillText("concejales", cx, cy - 4);
    g.fillStyle = GRIS;
    if (G.alcalde) { g.fillStyle = G.partidos[G.partido_alcalde].color; g.beginPath(); g.arc(cx - g.measureText(`Alcalde: ${G.alcalde} (${G.partidos[G.partido_alcalde].nombre})`).width / 2 - 9, cy + rad + 14, 4.5, 0, 2 * Math.PI); g.fill();
      g.fillStyle = TINTA; g.fillText(`Alcalde: ${G.alcalde} (${G.partidos[G.partido_alcalde].nombre})`, cx, cy + rad + 18); }
    g.fillStyle = GRIS;
    if (G.proxima != null) g.fillText(`Próximas elecciones: año ${Math.floor(G.proxima / 52)}`, cx, cy + rad + 32);
    const cuenta = {}; sillas.forEach(k => { cuenta[k] = (cuenta[k] || 0) + 1; });
    leyenda(el, ORD.filter(k => cuenta[k]).map(k => [`${G.partidos[k].nombre} · ${cuenta[k]}`, G.partidos[k].color, null]));
  }
  function vacio(cv, txt) { const { g, W, H } = lienzo(cv); g.fillStyle = GRIS; g.textAlign = "center"; g.fillText(txt, W / 2, H / 2); }
  // barras horizontales apiladas: una fila por ítem, con sus partes y una nota a la derecha
  function barrasApiladasH(cv, items, el, u) {
    const { g, W, H } = lienzo(cv);
    const tot = items.map(it => it.partes.reduce((a, p) => a + Math.max(0, p[1]), 0)), hi = Math.max(...tot, 1);
    const pad = { l: 120, r: 10, t: 6, b: 6 }, fila = Math.min(30, (H - pad.t - pad.b) / Math.max(items.length, 1));
    items.forEach((it, k) => {
      const y = pad.t + k * fila; let x = pad.l;
      g.fillStyle = TINTA; g.textAlign = "right"; g.textBaseline = "middle"; g.fillText(it.nombre.length > 20 ? it.nombre.slice(0, 19) + "…" : it.nombre, pad.l - 6, y + fila * 0.4);
      for (const [, v, col] of it.partes) { const w = Math.max(0, v) / hi * (W - pad.l - pad.r); g.fillStyle = col; g.fillRect(x, y + 2, w, fila * 0.55); x += w; }
      g.fillStyle = GRIS; g.textAlign = "left"; g.font = "9.5px Archivo, sans-serif"; g.fillText(it.nota || "", pad.l, y + fila * 0.85); g.font = "10.5px Archivo, sans-serif";
    });
    leyenda(el, (items[0] || { partes: [] }).partes.map(p => [p[0], p[2], null]));
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), k = Math.floor((e.clientY - r.top - pad.t) / fila), it = items[k];
      if (!it) { tip(null); return; } tip(e, `<b>${esc(it.nombre)}</b>` + it.partes.map(p => `<div><i style="background:${p[2]}"></i>${esc(p[0])} <b>${nf(p[1], 0)}</b> ${esc(u)}</div>`).join("") + `<div>${esc(it.nota || "")}</div>`); };
    cv.onmouseleave = () => tip(null);
  }

  // ------------------------------------------------------------ utilidades de dibujo
  function lienzo(cv) {
    const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    cv.width = Math.max(1, W * dpr); cv.height = Math.max(1, H * dpr);
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
    g.font = "10.5px Archivo, sans-serif"; g.lineJoin = "round"; g.lineCap = "round";
    return { g, W, H };
  }
  function tip(e, html) {
    const t = q("tb-tip"); if (!html) { t.hidden = true; return; }
    t.innerHTML = html; t.hidden = false;
    const r = q("tb").querySelector(".tb-hoja").getBoundingClientRect();
    t.style.left = `${Math.min(e.clientX - r.left + 14, r.width - 240)}px`; t.style.top = `${e.clientY - r.top + 12}px`;
  }
  const leyenda = (el, items) => { if (el) el.innerHTML = items.map(([n, col, v]) => `<span><i style="background:${col}"></i>${esc(n)}${v != null ? ` <b>${v}</b>` : ""}</span>`).join(""); };
  function ejes(g, W, H, x0, x1, lo, hi, pad, fmtY = v => nf(v, dec(hi - lo))) {
    const X = x => pad.l + (x - x0) / Math.max(x1 - x0, 1e-9) * (W - pad.l - pad.r), Y = y => pad.t + (1 - (y - lo) / Math.max(hi - lo, 1e-9)) * (H - pad.t - pad.b);
    g.strokeStyle = REJ; g.lineWidth = 1; g.fillStyle = GRIS;
    for (let k = 0; k <= 4; k++) { const y = lo + (hi - lo) * k / 4; g.beginPath(); g.moveTo(pad.l, Y(y)); g.lineTo(W - pad.r, Y(y)); g.stroke(); g.textAlign = "right"; g.textBaseline = "middle"; g.fillText(fmtY(y), pad.l - 5, Y(y)); }
    const paso = [1, 2, 5, 10, 20, 50].find(p => (x1 - x0) / p * 34 < W - pad.l - pad.r) || 100;
    g.textAlign = "center"; g.textBaseline = "top";
    for (let a = Math.ceil(x0 / paso) * paso; a <= x1; a += paso) g.fillText(`${a}`, X(a), H - pad.b + 5);
    return { X, Y };
  }

  // líneas (una o pocas series), con cursor
  function lineas(cv, ss, op = {}) {
    const { g, W, H } = lienzo(cv);
    const todos = ss.flatMap(s => s.t); if (!todos.length) return;
    const x0 = Math.min(...todos), x1 = Math.max(...todos);
    const vs = ss.flatMap(s => s.v).filter(isFinite); let lo = Math.min(...vs), hi = Math.max(...vs);
    if (lo > 0 && lo < hi * 0.4) lo = 0; if (!(hi > lo)) hi = lo + 1;
    if (op.mini) {
      const X = x => 2 + (x - x0) / Math.max(x1 - x0, 1e-9) * (W - 4), Y = y => 2 + (1 - (y - lo) / (hi - lo)) * (H - 4);
      for (const s of ss) { g.beginPath(); s.t.forEach((x, k) => k ? g.lineTo(X(x), Y(s.v[k])) : g.moveTo(X(x), Y(s.v[k]))); g.strokeStyle = s.color; g.lineWidth = 1.5; g.stroke(); }
      return;
    }
    const pad = { l: 46, r: 10, t: 8, b: 20 };
    const dib = hx => {
      g.clearRect(0, 0, W, H);
      const { X, Y } = ejes(g, W, H, x0, x1, lo, hi, pad);
      for (const s of ss) { g.beginPath(); s.t.forEach((x, k) => k ? g.lineTo(X(x), Y(s.v[k])) : g.moveTo(X(x), Y(s.v[k]))); g.strokeStyle = s.color; g.lineWidth = 2; g.stroke(); }
      if (hx != null) {
        const tx = x0 + (hx - pad.l) / (W - pad.l - pad.r) * (x1 - x0);
        g.strokeStyle = "rgba(30,43,47,.35)"; g.beginPath(); g.moveTo(hx, pad.t); g.lineTo(hx, H - pad.b); g.stroke();
        const filas = ss.map(s => { let k = 0, d = 1e9; s.t.forEach((x, i) => { if (Math.abs(x - tx) < d) { d = Math.abs(x - tx); k = i; } });
          g.fillStyle = s.color; g.beginPath(); g.arc(X(s.t[k]), Y(s.v[k]), 4, 0, 6.283); g.fill(); return [s, s.t[k], s.v[k]]; });
        return filas;
      }
    };
    dib(null);
    if (op.ley) leyenda(op.ley, ss.length > 1 ? ss.map(s => [s.nombre, s.color, null]) : []);
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), hx = e.clientX - r.left; if (hx < pad.l || hx > W - pad.r) return;
      const f = dib(hx); tip(e, `<b>Año ${f[0][1]}</b>` + f.map(([s, , v]) => `<div><i style="background:${s.color}"></i>${esc(s.nombre || "")} <b>${nf(v, dec(v))}</b> ${esc(s.u || "")}</div>`).join("")); };
    cv.onmouseleave = () => { dib(null); tip(null); };
  }

  // áreas apiladas (composición en el tiempo)
  function apiladas(cv, ss, el) {
    const { g, W, H } = lienzo(cv);
    const t = (ss[0] || {}).t || []; if (!t.length) return;
    const tot = t.map((_, k) => ss.reduce((a, s) => a + (s.v[k] || 0), 0));
    const hi = Math.max(...tot, 1), pad = { l: 52, r: 10, t: 8, b: 20 };
    const dib = hx => {
      g.clearRect(0, 0, W, H);
      const { X, Y } = ejes(g, W, H, t[0], t.at(-1), 0, hi, pad, v => nf(v, 0));
      let abajo = t.map(() => 0);
      for (const s of ss) {
        const arriba = abajo.map((a, k) => a + (s.v[k] || 0));
        g.beginPath(); t.forEach((x, k) => k ? g.lineTo(X(x), Y(arriba[k])) : g.moveTo(X(x), Y(arriba[k])));
        for (let k = t.length - 1; k >= 0; k--) g.lineTo(X(t[k]), Y(abajo[k]));
        g.closePath(); g.fillStyle = s.color; g.fill(); g.strokeStyle = "#fafbf9"; g.lineWidth = 1.5; g.stroke();
        abajo = arriba;
      }
      if (hx != null) { g.strokeStyle = "rgba(30,43,47,.45)"; g.beginPath(); g.moveTo(hx, pad.t); g.lineTo(hx, H - pad.b); g.stroke(); }
      return { X };
    };
    dib(null);
    leyenda(el, ss.map(s => [s.nombre, s.color, null]));
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), hx = e.clientX - r.left; if (hx < pad.l || hx > W - pad.r) return; dib(hx);
      const tx = t[0] + (hx - pad.l) / (W - pad.l - pad.r) * (t.at(-1) - t[0]); let k = 0, d = 1e9; t.forEach((x, i) => { if (Math.abs(x - tx) < d) { d = Math.abs(x - tx); k = i; } });
      tip(e, `<b>Año ${t[k]}</b>` + ss.slice().reverse().map(s => `<div><i style="background:${s.color}"></i>${esc(s.nombre)} <b>${nf(s.v[k], 0)}</b> ${esc(s.u || "ha")} (${nf(100 * s.v[k] / Math.max(tot[k], 1e-9), 0)} %)</div>`).join("")); };
    cv.onmouseleave = () => { dib(null); tip(null); };
  }

  // dona: pocas partes (hasta 6; el resto a «Otros»), con su nombre y su parte escritos
  function dona(cv, partes, el, u) {
    const { g, W, H } = lienzo(cv);
    partes = partes.filter(p => p.valor > 0).sort((a, b) => b.valor - a.valor);
    if (partes.length > 6) { const resto = partes.slice(5); partes = partes.slice(0, 5).concat([{ nombre: "Otros", valor: resto.reduce((a, p) => a + p.valor, 0), color: "#b9b6ab" }]); }
    const tot = partes.reduce((a, p) => a + p.valor, 0);
    if (!tot) { g.fillStyle = GRIS; g.textAlign = "center"; g.fillText("Nada todavía", W / 2, H / 2); if (el) el.innerHTML = ""; return; }
    const R = Math.min(W, H) / 2 - 6, r = R * 0.58, cx = W / 2, cy = H / 2;
    const arcos = []; let a0 = -Math.PI / 2;
    for (const p of partes) {
      const a1 = a0 + 2 * Math.PI * p.valor / tot;
      g.beginPath(); g.arc(cx, cy, R, a0, a1); g.arc(cx, cy, r, a1, a0, true); g.closePath();
      g.fillStyle = p.color; g.fill(); g.strokeStyle = "#fff"; g.lineWidth = 2; g.stroke();
      arcos.push([a0, a1, p]); a0 = a1;
    }
    g.fillStyle = TINTA; g.textAlign = "center"; g.textBaseline = "middle"; g.font = "600 15px Archivo, sans-serif";
    g.fillText(nf(tot, 0), cx, cy - 7); g.font = "11px Archivo, sans-serif"; g.fillStyle = GRIS; g.fillText(u, cx, cy + 10);
    leyenda(el, partes.map(p => [p.nombre, p.color, `${nf(100 * p.valor / tot, 0)} %`]));
    cv.onmousemove = e => { const rr = cv.getBoundingClientRect(), x = e.clientX - rr.left - cx, y = e.clientY - rr.top - cy, d = Math.hypot(x, y);
      if (d < r || d > R) { tip(null); return; } let a = Math.atan2(y, x); if (a < -Math.PI / 2) a += 2 * Math.PI;
      const f = arcos.find(([b0, b1]) => a >= b0 && a < b1); if (f) tip(e, `<b>${esc(f[2].nombre)}</b><div>${nf(f[2].valor, dec(f[2].valor))} ${esc(u)} · ${nf(100 * f[2].valor / tot, 1)} %</div>`); };
    cv.onmouseleave = () => tip(null);
  }

  // barras horizontales (comparación entre asentamientos)
  function barrasH(cv, items, u) {
    const { g, W, H } = lienzo(cv);
    if (!items.length) { g.fillStyle = GRIS; g.fillText("Todavía no hay asentamientos", 8, 16); return; }
    const hi = Math.max(...items.map(i => i.valor), 1), L = 118, alto = Math.min(22, (H - 8) / items.length);
    items.forEach((it, k) => {
      const y = 4 + k * alto, w = (W - L - 46) * it.valor / hi;
      g.fillStyle = TINTA; g.textAlign = "right"; g.textBaseline = "middle"; g.fillText(it.nombre.length > 18 ? it.nombre.slice(0, 17) + "…" : it.nombre, L - 6, y + alto / 2);
      g.fillStyle = it.marca ? CAT[1] : CAT[0]; g.beginPath(); g.roundRect(L, y + 3, Math.max(2, w), alto - 6, [0, 4, 4, 0]); g.fill();
      g.fillStyle = GRIS; g.textAlign = "left"; g.fillText(nf(it.valor), L + w + 5, y + alto / 2);
    });
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), k = Math.floor((e.clientY - r.top - 4) / alto); const it = items[k];
      tip(e, it ? `<b>${esc(it.nombre)}</b><div>${nf(it.valor)} ${esc(u)}</div>` : null); };
    cv.onmouseleave = () => tip(null);
  }

  // pirámide de edades (hombres a la izquierda, mujeres a la derecha)
  function piramide(cv, P, el) {
    const { g, W, H } = lienzo(cv);
    if (!P) return;
    const n = P.bins.length, hi = Math.max(...P.hombres, ...P.mujeres, 1), cx = W / 2, alto = (H - 18) / n;
    for (let k = 0; k < n; k++) {
      const y = H - 14 - (k + 1) * alto, wh = (cx - 34) * P.hombres[k] / hi, wm = (cx - 34) * P.mujeres[k] / hi;
      g.fillStyle = CAT[0]; g.beginPath(); g.roundRect(cx - 14 - wh, y + 1, wh, alto - 2, [4, 0, 0, 4]); g.fill();
      g.fillStyle = CAT[1]; g.beginPath(); g.roundRect(cx + 14, y + 1, wm, alto - 2, [0, 4, 4, 0]); g.fill();
      if (k % 2 === 0) { g.fillStyle = GRIS; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(`${P.bins[k]}`, cx, y + alto / 2); }
    }
    leyenda(el, [["Hombres", CAT[0], nf(P.hombres.reduce((a, b) => a + b, 0))], ["Mujeres", CAT[1], nf(P.mujeres.reduce((a, b) => a + b, 0))]]);
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), k = Math.floor((H - 14 - (e.clientY - r.top)) / alto);
      if (k < 0 || k >= n) { tip(null); return; } tip(e, `<b>${P.bins[k]} a ${P.bins[k] + 4} años</b><div>${nf(P.hombres[k])} hombres · ${nf(P.mujeres[k])} mujeres</div>`); };
    cv.onmouseleave = () => tip(null);
  }

  // histograma (escala logarítmica opcional para el dinero, que es muy sesgado)
  function histograma(cv, vals, op) {
    const { g, W, H } = lienzo(cv);
    vals = vals.filter(isFinite);
    if (vals.length < 2) { g.fillStyle = GRIS; g.fillText("Pocos datos", 8, 16); return; }
    const tr = op.log ? v => Math.log10(Math.max(v, 0) + 1) : v => v, inv = op.log ? v => 10 ** v - 1 : v => v;
    const T = vals.map(tr), lo = Math.min(...T), hi = Math.max(...T), nb = Math.min(24, Math.max(6, Math.round(Math.sqrt(vals.length))));
    const ancho = (hi - lo) / nb || 1, cuenta = new Array(nb).fill(0);
    T.forEach(v => cuenta[Math.min(nb - 1, Math.floor((v - lo) / ancho))]++);
    const top = Math.max(...cuenta), pad = { l: 34, r: 8, t: 8, b: 22 }, bw = (W - pad.l - pad.r) / nb;
    g.strokeStyle = REJ; g.fillStyle = GRIS; g.textAlign = "right"; g.textBaseline = "middle";
    for (let k = 0; k <= 2; k++) { const y = pad.t + (H - pad.t - pad.b) * k / 2; g.beginPath(); g.moveTo(pad.l, y); g.lineTo(W - pad.r, y); g.stroke(); g.fillText(nf(top * (1 - k / 2)), pad.l - 4, y); }
    cuenta.forEach((c_, k) => { const h = (H - pad.t - pad.b) * c_ / top; g.fillStyle = op.color; g.beginPath(); g.roundRect(pad.l + k * bw + 1, H - pad.b - h, bw - 2, h, [3, 3, 0, 0]); g.fill(); });
    g.fillStyle = GRIS; g.textAlign = "center"; g.textBaseline = "top";
    for (const f of [0, 0.5, 1]) g.fillText(nf(inv(lo + (hi - lo) * f), dec(inv(lo + (hi - lo) * f))), pad.l + (W - pad.l - pad.r) * f, H - pad.b + 5);
    const med = [...vals].sort((a, b) => a - b)[Math.floor(vals.length / 2)];
    const xm = pad.l + (tr(med) - lo) / Math.max(hi - lo, 1e-9) * (W - pad.l - pad.r);
    g.strokeStyle = TINTA; g.setLineDash([3, 3]); g.beginPath(); g.moveTo(xm, pad.t); g.lineTo(xm, H - pad.b); g.stroke(); g.setLineDash([]);
    g.fillStyle = TINTA; g.textAlign = xm > W * 0.7 ? "right" : "left"; g.textBaseline = "top"; g.fillText(` mediana ${nf(med, dec(med))} ${op.u}`, xm, pad.t);
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), k = Math.floor((e.clientX - r.left - pad.l) / bw);
      if (k < 0 || k >= nb) { tip(null); return; } tip(e, `<b>${nf(inv(lo + k * ancho), dec(inv(lo + k * ancho)))} a ${nf(inv(lo + (k + 1) * ancho), dec(inv(lo + (k + 1) * ancho)))} ${esc(op.u)}</b><div>${nf(cuenta[k])} hogares</div>`); };
    cv.onmouseleave = () => tip(null);
  }

  // curva de Lorenz (y su Gini)
  function lorenz(cv, vals, el) {
    const { g, W, H } = lienzo(cv);
    const v = vals.map(x => Math.max(0, x)).sort((a, b) => a - b), n = v.length, tot = v.reduce((a, b) => a + b, 0);
    if (n < 2 || !tot) return;
    const pad = { l: 34, r: 10, t: 8, b: 22 }, X = f => pad.l + f * (W - pad.l - pad.r), Y = f => H - pad.b - f * (H - pad.t - pad.b);
    g.strokeStyle = REJ; g.fillStyle = GRIS; g.textAlign = "right"; g.textBaseline = "middle";
    for (const f of [0, 0.5, 1]) { g.beginPath(); g.moveTo(pad.l, Y(f)); g.lineTo(W - pad.r, Y(f)); g.stroke(); g.fillText(`${f * 100} %`, pad.l - 4, Y(f)); }
    g.textAlign = "center"; g.textBaseline = "top"; for (const f of [0, 0.5, 1]) g.fillText(`${f * 100} %`, X(f), H - pad.b + 5);
    g.strokeStyle = "#b9b6ab"; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(X(0), Y(0)); g.lineTo(X(1), Y(1)); g.stroke(); g.setLineDash([]);
    let acc = 0, area = 0; const pts = [[0, 0]];
    v.forEach((x, i) => { const prev = acc / tot; acc += x; pts.push([(i + 1) / n, acc / tot]); area += (prev + acc / tot) / 2 / n; });
    g.beginPath(); pts.forEach(([a, b], k) => k ? g.lineTo(X(a), Y(b)) : g.moveTo(X(a), Y(b))); g.strokeStyle = CAT[6]; g.lineWidth = 2; g.stroke();
    const gini = 1 - 2 * area;
    const p50 = pts[Math.floor(n / 2)][1], top10 = 1 - pts[Math.floor(n * 0.9)][1];
    if (el) el.innerHTML = `<span class="tb-nota">Gini ${nf(gini, 2)}. La mitad más pobre tiene el ${nf(100 * p50, 0)} % del dinero; el 10 % más rico, el ${nf(100 * top10, 0)} %.</span>`;
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), f = (e.clientX - r.left - pad.l) / (W - pad.l - pad.r); if (f < 0 || f > 1) { tip(null); return; }
      const p = pts[Math.round(f * n)]; tip(e, `<div>El ${nf(100 * p[0], 0)} % más pobre de los hogares tiene el <b>${nf(100 * p[1], 1)} %</b> del dinero</div>`); };
    cv.onmouseleave = () => tip(null);
  }

  // barras apiladas por década (muertes por causa)
  function barrasApiladas(cv, ss, el) {
    const { g, W, H } = lienzo(cv);
    const t = (ss[0] || {}).t || []; if (!t.length) return;
    const dec_ = [...new Set(t.map(x => Math.floor(x / 10) * 10))];
    const M = ss.map(s => dec_.map(d => s.t.reduce((a, x, k) => a + (Math.floor(x / 10) * 10 === d ? (s.v[k] || 0) : 0), 0)));
    const tot = dec_.map((_, j) => M.reduce((a, r) => a + r[j], 0)), hi = Math.max(...tot, 1);
    const pad = { l: 40, r: 8, t: 8, b: 22 }, bw = (W - pad.l - pad.r) / dec_.length;
    const Y = v => H - pad.b - (H - pad.t - pad.b) * v / hi;
    g.strokeStyle = REJ; g.fillStyle = GRIS; g.textAlign = "right"; g.textBaseline = "middle";
    for (let k = 0; k <= 4; k++) { const v = hi * k / 4; g.beginPath(); g.moveTo(pad.l, Y(v)); g.lineTo(W - pad.r, Y(v)); g.stroke(); g.fillText(nf(v, 0), pad.l - 4, Y(v)); }
    dec_.forEach((d, j) => {
      let y0 = 0;
      ss.forEach((s, i) => { const v = M[i][j]; if (!v) return; g.fillStyle = s.color; g.fillRect(pad.l + j * bw + 3, Y(y0 + v) + 1, bw - 6, Y(y0) - Y(y0 + v) - 2); y0 += v; });
      g.fillStyle = GRIS; g.textAlign = "center"; g.textBaseline = "top"; g.fillText(`${d}s`, pad.l + j * bw + bw / 2, H - pad.b + 5);
    });
    leyenda(el, ss.map((s, i) => [s.nombre, s.color, nf(M[i].reduce((a, b) => a + b, 0))]));
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), j = Math.floor((e.clientX - r.left - pad.l) / bw); if (j < 0 || j >= dec_.length) { tip(null); return; }
      tip(e, `<b>Años ${dec_[j]} a ${dec_[j] + 9}</b>` + ss.map((s, i) => `<div><i style="background:${s.color}"></i>${esc(s.nombre)} <b>${nf(M[i][j])}</b></div>`).join("")); };
    cv.onmouseleave = () => tip(null);
  }

  // desastres en el tiempo: un punto por evento (fila = tipo, área = pérdida)
  function eventos(cv, evs, el) {
    const { g, W, H } = lienzo(cv);
    if (!evs.length) { g.fillStyle = GRIS; g.fillText("No hubo desastres en estos años", 8, 16); if (el) el.innerHTML = ""; return; }
    const tipos = [...new Set(evs.map(e => e.tipo))], pad = { l: 96, r: 12, t: 8, b: 22 };
    const x0 = TB.desde, x1 = TB.hasta + 1, X = s => pad.l + (s / 52 - x0) / Math.max(x1 - x0, 1e-9) * (W - pad.l - pad.r);
    const fila = (H - pad.t - pad.b) / tipos.length, hi = Math.max(...evs.map(e => e.perdida), 1);
    g.textAlign = "right"; g.textBaseline = "middle";
    tipos.forEach((t, k) => { const y = pad.t + fila * (k + 0.5); g.strokeStyle = REJ; g.beginPath(); g.moveTo(pad.l, y); g.lineTo(W - pad.r, y); g.stroke(); g.fillStyle = TINTA; g.fillText(t, pad.l - 6, y); });
    const pts = evs.map(e => { const k = tipos.indexOf(e.tipo), r = 2.5 + 11 * Math.sqrt(e.perdida / hi); return { e, x: X(e.semana), y: pad.t + fila * (k + 0.5), r, col: CAT[k % CAT.length] }; });
    for (const p of pts) { g.globalAlpha = 0.75; g.fillStyle = p.col; g.beginPath(); g.arc(p.x, p.y, p.r, 0, 6.283); g.fill(); g.globalAlpha = 1; g.strokeStyle = "#fff"; g.lineWidth = 1; g.stroke(); }
    g.fillStyle = GRIS; g.textAlign = "center"; g.textBaseline = "top";
    const paso = [1, 2, 5, 10, 20, 50].find(p => (x1 - x0) / p * 34 < W - pad.l - pad.r) || 100;
    for (let a = Math.ceil(x0 / paso) * paso; a <= x1; a += paso) g.fillText(`${a}`, pad.l + (a - x0) / (x1 - x0) * (W - pad.l - pad.r), H - pad.b + 5);
    const tot = evs.reduce((a, e) => a + e.perdida, 0), muertos = evs.reduce((a, e) => a + (e.muertos || 0), 0);
    if (el) el.innerHTML = `<span class="tb-nota">${nf(evs.length)} desastres en el rango: pérdidas por $${nf(tot)} y ${nf(muertos)} muertos. El tamaño de cada punto es su pérdida.</span>`;
    cv.onmousemove = e => { const r = cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      const p = pts.filter(p => Math.hypot(p.x - x, p.y - y) <= Math.max(p.r, 6)).sort((a, b) => b.r - a.r)[0];
      tip(e, p ? `<b>${esc(p.e.tipo)}</b><div>Año ${Math.floor(p.e.semana / 52)}, semana ${p.e.semana % 52 + 1}</div><div>Pérdida $${nf(p.e.perdida)}${p.e.muertos ? ` · ${nf(p.e.muertos)} muertos` : ""}</div>` : null); };
    cv.onmouseleave = () => tip(null);
  }
})();
