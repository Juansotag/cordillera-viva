// ---------------------------------------------------------------- modo vivo de una partida en 3D
// Un día de la partida dura un minuto: el reloj mueve el sol, cada persona cercana sale de su casa al amanecer hacia
// lo que el motor le asignó esa semana (tumbar, sembrar, desyerbar, cosechar, arrear, minar, arriar la recua al
// mercado, pescar, lavar, la escuela...) y vuelve al atardecer; el domingo van al mercado del pueblo. Al terminar la
// semana el motor avanza una semana y llega la agenda nueva. Las figuras se arman con barras (barra3 de index.html).
(() => {
  const V = { on: false, hora: 5.5, dia: 0, datos: null, centro: null, pidiendo: false, t: 0, ultimo: 0, cambiando: false };
  window.VIVO = V;
  const SEG_DIA = 60;                                   // segundos reales por día de la partida
  const CAMISAS = [[0.80, 0.78, 0.72], [0.56, 0.20, 0.17], [0.20, 0.32, 0.55], [0.85, 0.65, 0.25], [0.35, 0.48, 0.30],
                   [0.62, 0.55, 0.78], [0.92, 0.92, 0.88], [0.45, 0.30, 0.22]];
  const PIEL = [[0.78, 0.60, 0.45], [0.62, 0.45, 0.32], [0.48, 0.34, 0.24], [0.86, 0.70, 0.56]];
  const PANTALON = [[0.22, 0.20, 0.18], [0.25, 0.30, 0.42], [0.42, 0.34, 0.24]];
  const FALDAS = [[0.55, 0.15, 0.20], [0.20, 0.35, 0.45], [0.40, 0.25, 0.45], [0.70, 0.55, 0.30]];
  const TRABAJO = new Set(["tumbar", "sembrar", "desyerbar", "cosechar", "arrear", "minar", "jornalear", "cazar", "pescar", "lavar"]);
  const q = id => document.getElementById(id);
  const hash = (a, b) => { const x = Math.sin(a * 12.9898 + b * 78.233) * 43758.5453; return x - Math.floor(x); };

  // ---------------------------------------------------------- interfaz dentro de la vista 3D
  function ui() {
    const P3 = window.PARTIDA3D, en3d = typeof G3 !== "undefined" && G3.on && P3 && P3.mid === sim;
    let b = q("vivo-barra");
    if (!en3d) { if (b) b.hidden = true; if (V.on) parar(); return; }
    if (!b) {
      b = document.createElement("div"); b.id = "vivo-barra"; b.className = "vivo-barra";
      b.innerHTML = `<button class="boton" id="vivo-btn">Modo vivo</button><span id="vivo-reloj"></span><span id="vivo-resumen" class="vivo-resumen"></span>`;
      q("v3d").appendChild(b);
      q("vivo-btn").onclick = () => (V.on ? parar() : arrancar());
    }
    b.hidden = false;
    acomodar();
  }
  // la barra del modo vivo va encima del cuadro de primera persona (los dos van abajo al centro y se tapaban)
  function acomodar() {
    const b = q("vivo-barra"), h = q("hud3d"); if (!b) return;
    const visible = h && !h.hidden && h.offsetHeight > 0;
    b.style.bottom = visible ? `${14 + h.offsetHeight + 8}px` : "14px";
  }
  setInterval(ui, 1000);
  new MutationObserver(acomodar).observe(document.body, { subtree: true, attributes: true, attributeFilter: ["hidden"] });

  function arrancar() {
    V.on = true; V.hora = Math.max(5.0, Math.min(+q("s3d").value, 18)); V.ultimo = performance.now();
    q("vivo-btn").textContent = "Pausar el día";
    pedir(true);
    requestAnimationFrame(tick);
  }
  function parar() {
    V.on = false;
    const b = q("vivo-btn"); if (b) b.textContent = "Modo vivo";
    dibujar3D();
  }
  function centroCamara() {
    return G3.fp ? kmDeMundo(G3.fp.x, G3.fp.z) : kmDeMundo(G3.cam.obj[0], G3.cam.obj[2]);
  }
  async function pedir(forzar) {
    const P3 = window.PARTIDA3D; if (!P3 || V.pidiendo) return;
    const [x, y] = centroCamara();
    if (!forzar && V.centro && Math.hypot(x - V.centro[0], y - V.centro[1]) < 0.6) return;
    V.pidiendo = true;
    try {
      const r = await fetch(`/api/territorio/${P3.mid}/${P3.pid}/vivo?x=${x}&y=${y}&r=1.2`);
      if (r.ok) { V.datos = await r.json(); V.centro = [x, y]; }
    } finally { V.pidiendo = false; }
  }
  async function semanaNueva() {
    const P3 = window.PARTIDA3D; if (!P3) return;
    V.cambiando = true;
    try {
      await fetch(`/api/territorio/${P3.mid}/${P3.pid}/control`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ accion: "paso", semanas: 1 }) });
      P3.semana += 1;
      await pedir(true);
      try {                                             // casas, ganado y casco de la semana nueva
        const r = await fetch(`/api/territorio/${P3.mid}/${P3.pid}/vista3d`);
        if (r.ok) {
          const d = await r.json();
          Object.assign(P3, { casas: d.casas, servicios: d.servicios, pueblos: d.pueblos, edificios: d.edificios || [],
                              calles: d.calles || [], plazas: d.plazas || [], reses: d.reses || [], canales: d.canales || [], senderos: d.senderos || [], semana: d.semana });
          if (typeof aplicarVia === "function") aplicarVia();          // el terreno del casco, con las casas nuevas
        }
      } catch (_) { /* la vista sigue con lo de antes */ }
    } finally { V.cambiando = false; }
  }
  function tick(ahora) {
    if (!V.on || !G3.on) return;
    const dt = Math.min(0.25, (ahora - V.ultimo) / 1000); V.ultimo = ahora; V.t += dt;
    V.hora += dt * 24 / SEG_DIA;
    if (V.hora >= 24) { V.hora -= 24; V.dia += 1; if (V.dia >= 7) { V.dia = 0; if (!V.cambiando) semanaNueva(); } }
    const s = q("s3d"); s.value = V.hora; if (typeof textoHora === "function") textoHora();
    if (Math.floor(V.t) !== Math.floor(V.t - dt) && Math.floor(V.t) % 3 === 0) pedir(false);
    dibujar3D();
    reloj();
    requestAnimationFrame(tick);
  }
  function reloj() {
    const D = V.datos, hh = Math.floor(V.hora), mm = Math.floor((V.hora - hh) * 60);
    const dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"];
    q("vivo-reloj").textContent = `${dias[V.dia]} ${hh}:${String(mm).padStart(2, "0")}` + (D ? ` · año ${D.anio}, semana ${D.semana % 52 + 1}` : "");
    if (!D) return;
    const cuenta = {};
    for (const p of D.personas) { const e = estado(p); if (e && e.visible) cuenta[e.txt] = (cuenta[e.txt] || 0) + 1; }
    const top = Object.entries(cuenta).sort((a, b) => b[1] - a[1]).slice(0, 4).map(([t, n]) => `${n} ${t}`);
    q("vivo-resumen").textContent = top.length ? `Cerca: ${top.join(", ")}` : "Todos en sus casas";
  }

  // ---------------------------------------------------------- dónde está cada persona y qué hace a esta hora
  const lerp = (a, b, f) => [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
  function estado(p) {
    const d = p.dias[V.dia]; if (!d) return null;
    const [t, sx, sy] = d, sitio = [sx, sy], casa = p.casa, h = V.hora, tx = (V.datos.tareas || {})[t] || t;
    const afuera = (x, y, txt) => ({ visible: true, pos: [x, y], modo: "quieto", txt });
    if (t === "casa" || t === "jugar") {
      if (h < 6.5 || h > 18.5) return { visible: false };
      if (t === "jugar") { const a = V.t * 0.6 + p.id; return { visible: true, pos: [sx + Math.cos(a) * 0.006, sy + Math.sin(a * 1.3) * 0.006], modo: "camina", dir: a, txt: "jugando" }; }
      return afuera(casa[0] + (0.007 + 0.006 * hash(p.id, 1)) * (hash(p.id, 4) < 0.5 ? -1 : 1), casa[1] + (0.007 + 0.006 * hash(p.id, 2)) * (hash(p.id, 5) < 0.5 ? -1 : 1), "en la casa");
    }
    const ida = t === "arriar" ? [5, 9] : t === "mercado" ? [6.5, 8.5] : t === "escuela" ? [6.5, 7.5] : [5.5, 7];
    const vuelta = t === "arriar" ? [11, 15] : t === "mercado" ? [13, 15] : t === "escuela" ? [12, 13] : [16, 17.5];
    if (h < ida[0] || h > vuelta[1] + 1.5) return { visible: false };
    if (h < ida[1]) { const f = (h - ida[0]) / (ida[1] - ida[0]); return { visible: true, pos: lerp(casa, sitio, f), modo: "camina", dir: Math.atan2(sitio[1] - casa[1], sitio[0] - casa[0]), txt: "de camino", arria: t === "arriar", t }; }
    if (h < vuelta[0]) {
      if (t === "mercado" || t === "arriar") { const a = V.t * 0.3 + p.id; return { visible: true, pos: [sx + Math.cos(a) * 0.01, sy + Math.sin(a) * 0.01], modo: "camina", dir: a, txt: t === "arriar" ? "arriando la recua" : "en el mercado", arria: t === "arriar", t }; }
      if (t === "escuela") return { visible: false };
      const almuerzo = h > 11.5 && h < 12.5;
      return { visible: true, pos: sitio, modo: almuerzo ? "quieto" : (TRABAJO.has(t) ? "trabaja" : "quieto"), dir: hash(p.id, 3) * 6.28, txt: almuerzo ? "almorzando" : tx, t };
    }
    if (h < vuelta[1]) { const f = (h - vuelta[0]) / (vuelta[1] - vuelta[0]); return { visible: true, pos: lerp(sitio, casa, f), modo: "camina", dir: Math.atan2(casa[1] - sitio[1], casa[0] - sitio[0]), txt: "volviendo a la casa", arria: t === "arriar", t }; }
    return afuera(casa[0] + (0.007 + 0.006 * hash(p.id, 1)) * (hash(p.id, 4) < 0.5 ? -1 : 1), casa[1] + (0.007 + 0.006 * hash(p.id, 2)) * (hash(p.id, 5) < 0.5 ? -1 : 1), "en la casa");
  }

  // ---------------------------------------------------------- figuras
  // Cada persona tiene rasgos fijos (de su id): estatura, contextura, piel, pelo, ropa y sombrero. En tierra fría usan
  // ruana (los hombres) o pañolón (las mujeres); los mayores andan agachados y algunos con bastón; y según la tarea
  // llevan costal, batea, hacha, machete, caña, atado de ropa, canasto o morral de la escuela.
  const CAMISA2 = [[0.80, 0.78, 0.72], [0.56, 0.20, 0.17], [0.20, 0.32, 0.55], [0.85, 0.65, 0.25], [0.35, 0.48, 0.30],
                   [0.62, 0.55, 0.78], [0.92, 0.92, 0.88], [0.45, 0.30, 0.22], [0.75, 0.35, 0.45], [0.30, 0.55, 0.62],
                   [0.88, 0.82, 0.55], [0.40, 0.40, 0.45]];
  const BLUSA = [[0.95, 0.93, 0.88], [0.85, 0.45, 0.55], [0.55, 0.70, 0.85], [0.95, 0.80, 0.45], [0.70, 0.85, 0.65], [0.80, 0.60, 0.85]];
  const RUANA = [[0.45, 0.42, 0.38], [0.36, 0.27, 0.20], [0.85, 0.80, 0.70], [0.48, 0.20, 0.18], [0.25, 0.25, 0.28], [0.55, 0.45, 0.30]];
  const PELO = [[0.10, 0.08, 0.07], [0.20, 0.14, 0.10], [0.30, 0.20, 0.12], [0.45, 0.32, 0.18]];
  const CANA = [0.75, 0.74, 0.72];
  function figura(B, p, e) {
    const k = k3(), nm = nm3(), mw = metro3();
    const [x, y] = e.pos, X = wX(x), Z = wZ(y), Y = (alturaEn(x, y) - nm) * k;
    const r = q_ => hash(p.id, q_);
    const nino = p.edad < 14, viejo = p.edad >= 60, mujer = !!p.sexo;
    const talla = nino ? 0.5 + p.edad * 0.035 : (mujer ? 0.92 : 1.0) * (0.94 + 0.12 * r(11));
    const grueso = 0.85 + 0.35 * r(12);
    const frio = typeof tempEnF === "function" ? tempEnF(x, y) < 17 : false;
    const piel = PIEL[Math.floor(r(13) * PIEL.length)];
    const pelo = viejo ? [0.72, 0.72, 0.70] : PELO[Math.floor(r(14) * PELO.length)];
    const camisa = mujer ? BLUSA[Math.floor(r(15) * BLUSA.length)] : CAMISA2[Math.floor(r(15) * CAMISA2.length)];
    const abajo = mujer ? FALDAS[Math.floor(r(16) * FALDAS.length)] : PANTALON[Math.floor(r(16) * PANTALON.length)];
    const ux = Math.cos(e.dir || 0), uz = -Math.sin(e.dir || 0), vx = -uz, vz = ux;
    const t = V.t * (e.modo === "camina" ? 7 : 3) + p.id;
    const piern = 0.82 * talla, torso = 0.58 * talla, cab = 0.12 * talla, ancho = 0.16 * talla * grueso;
    const paso = e.modo === "camina" ? Math.sin(t) * 0.28 * talla : 0;
    let agacha = e.modo === "trabaja" ? 0.12 * talla * (1 + Math.sin(t)) : 0;
    if (viejo) agacha += 0.12;
    if (e.t === "lavar" && e.modo === "trabaja") agacha = 0.3;
    const add = (col, A, Bp, rr) => { const key = col.join(","); barra3((B[key] || (B[key] = { col, v: [] })).v, A, Bp, rr * mw, [vx, vz]); };
    const P = (a, b, h) => [X + (ux * a + vx * b) * mw, Y + h * k, Z + (uz * a + vz * b) * mw];
    // piernas, falda
    if (mujer && !nino) {
      const largo = r(17) < 0.6 ? 0.08 : 0.3;                    // falda larga o a media pierna
      add(abajo, P(0, 0, largo), P(0, 0, piern + 0.05), ancho * 1.05);
      for (const s of [-1, 1]) add(piel, P(paso * s, s * ancho * 0.4, 0), P(0, s * ancho * 0.4, largo + 0.05), 0.045 * talla);
    } else for (const s of [-1, 1]) add(abajo, P(paso * s, s * ancho * 0.45, 0), P(0, s * ancho * 0.45, piern), 0.065 * talla * grueso);
    // torso y brazos (con ruana o pañolón en tierra fría)
    const hombro = piern + torso - agacha * 0.6, adelante = agacha * 0.8;
    add(camisa, P(0, 0, piern), P(adelante, 0, hombro), ancho);
    const brazo = e.modo === "trabaja" ? 0.35 * Math.sin(t) : -paso;
    const mano = s => P(0.12 + brazo * (s > 0 ? 1 : 0.4) + adelante, s * (ancho + 0.07), hombro - 0.5 * talla);
    for (const s of [-1, 1]) add(camisa, P(adelante, s * (ancho + 0.05), hombro), mano(s), 0.05 * talla);
    if (frio && !nino && (!mujer || r(18) < 0.7)) {
      const capa = mujer ? RUANA[Math.floor(r(19) * 3) + 2] : RUANA[Math.floor(r(19) * RUANA.length)];
      add(capa, P(adelante * 0.9, 0, hombro - (mujer ? 0.35 : 0.55)), P(adelante, 0, hombro + 0.02), ancho + 0.14);   // ruana o pañolón
    }
    if (!mujer && !nino && r(20) < 0.4) add([0.42, 0.28, 0.16], P(0.02, -ancho - 0.04, piern - 0.05), P(0.02, -ancho - 0.04, piern + 0.18), 0.08);   // carriel
    if (!mujer && !nino && e.modo !== "trabaja" && r(21) < 0.5) add([0.25, 0.20, 0.16], P(-0.05, ancho + 0.05, piern + 0.05), P(-0.45, ancho + 0.05, piern - 0.4), 0.025);   // machete al cinto
    // cabeza, pelo y sombrero
    const cx = adelante + 0.02, cabeza0 = hombro + 0.03, cabeza1 = hombro + 2 * cab + 0.03;
    add(piel, P(adelante, 0, hombro), P(cx, 0, cabeza0 + 0.05), 0.05 * talla);
    add(piel, P(cx, 0, cabeza0 + 0.03), P(cx, 0, cabeza1), cab);
    if (mujer) {
      add(pelo, P(cx - 0.06, 0, cabeza0 + 0.12), P(cx - 0.05, 0, cabeza1 + 0.02), cab * 1.05);
      if (r(22) < 0.5) add(pelo, P(cx - cab - 0.05, 0, cabeza1 - 0.1), P(cx - cab - 0.02, 0, cabeza1 - 0.02), 0.06);   // moño
      if (r(23) < 0.35) add(BLUSA[Math.floor(r(24) * BLUSA.length)], P(cx, 0, cabeza1 - 0.02), P(cx, 0, cabeza1 + 0.05), cab * 1.12);   // pañoleta
    } else if (!nino || r(25) < 0.3) {
      const u = r(26);
      if (u < 0.55) {                                        // sombrero aguadeño
        add([0.93, 0.91, 0.84], P(cx, 0, cabeza1 - 0.01), P(cx, 0, cabeza1 + 0.03), 0.25 * talla);
        add([0.93, 0.91, 0.84], P(cx, 0, cabeza1 + 0.03), P(cx, 0, cabeza1 + 0.14), cab * 0.95);
        add([0.12, 0.10, 0.09], P(cx, 0, cabeza1 + 0.03), P(cx, 0, cabeza1 + 0.06), cab * 0.97);
      } else if (u < 0.72) {                                 // sombrero oscuro de fieltro
        add([0.25, 0.20, 0.16], P(cx, 0, cabeza1 - 0.01), P(cx, 0, cabeza1 + 0.02), 0.2 * talla);
        add([0.25, 0.20, 0.16], P(cx, 0, cabeza1 + 0.02), P(cx, 0, cabeza1 + 0.13), cab * 0.9);
      } else if (u < 0.87) {                                 // gorra
        const g = CAMISA2[Math.floor(r(27) * CAMISA2.length)];
        add(g, P(cx, 0, cabeza1 - 0.03), P(cx, 0, cabeza1 + 0.04), cab * 1.02);
        add(g, P(cx + cab, 0, cabeza1 - 0.02), P(cx + cab + 0.12, 0, cabeza1 - 0.01), 0.07);
      } else add(pelo, P(cx, 0, cabeza1 - 0.03), P(cx, 0, cabeza1 + 0.02), cab * 1.02);
    } else add(pelo, P(cx, 0, cabeza1 - 0.03), P(cx, 0, cabeza1 + 0.02), cab * 1.02);
    // lo que lleva en las manos o encima
    const m1 = mano(1);
    if (viejo && r(28) < 0.5 && e.modo !== "trabaja") add([0.40, 0.28, 0.16], m1, P(0.35, ancho + 0.1, 0), 0.02);          // bastón
    if (e.t === "pescar" && e.modo !== "camina") add([0.35, 0.28, 0.2], P(0.2, 0.15, hombro - 0.3), P(1.8, 0.15, hombro + 0.9), 0.015);
    if (e.t === "tumbar" && e.modo === "trabaja") { add([0.45, 0.30, 0.18], m1, P(0.75 + brazo, 0.25, hombro - 0.1), 0.02); add(CANA, P(0.7 + brazo, 0.25, hombro - 0.15), P(0.78 + brazo, 0.25, hombro + 0.02), 0.06); }
    if ((e.t === "desyerbar" || e.t === "jornalear") && e.modo === "trabaja") add(CANA, m1, P(0.75 + brazo, 0.3, 0.2), 0.02);     // machete
    if (e.t === "cosechar") add([0.78, 0.68, 0.48], P(-ancho - 0.05, 0, hombro - 0.45), P(-ancho - 0.1, 0, hombro - 0.02), 0.17);   // costal a la espalda
    if (e.t === "minar" && e.modo === "trabaja") add([0.40, 0.30, 0.20], P(0.35 + adelante, -0.1, 0.35), P(0.35 + adelante, -0.1, 0.42), 0.22);   // batea
    if (e.t === "lavar") add([0.92, 0.90, 0.85], P(cx, 0, cabeza1 + 0.03), P(cx, 0, cabeza1 + 0.22), 0.16);        // atado de ropa
    if (e.t === "mercado" && mujer) add([0.62, 0.48, 0.28], m1, P(0.2, ancho + 0.12, piern - 0.15), 0.14);          // canasto
    if (e.t === "escuela" && nino) add(CAMISA2[Math.floor(r(29) * CAMISA2.length)], P(-ancho - 0.04, 0, hombro - 0.3), P(-ancho - 0.06, 0, hombro - 0.05), 0.1);   // morral
    // recua: mulas detrás del arriero
    if (e.arria && p.mulas) {
      for (let m = 0; m < Math.min(4, p.mulas); m++) {
        const d = -3.2 * (m + 1), oz = 0.3 * Math.sin(m * 1.7);
        const M = (a, b, h) => [X + (ux * (a + d) + vx * (b + oz)) * mw, Y + h * k, Z + (uz * (a + d) + vz * (b + oz)) * mw];
        const pm = Math.sin(t + m) * 0.25, pelaje = [[0.36, 0.28, 0.22], [0.25, 0.20, 0.17], [0.50, 0.42, 0.34]][m % 3];
        add(pelaje, M(-0.7, 0, 1.15), M(0.7, 0, 1.2), 0.3);
        add(pelaje, M(0.7, 0, 1.25), M(1.2, 0, 1.6), 0.13);
        for (const [a, s] of [[-0.55, 1], [-0.55, -1], [0.55, 1], [0.55, -1]]) add([0.30, 0.24, 0.19], M(a + pm * s, s * 0.18, 0), M(a, s * 0.18, 0.9), 0.06);
        add([0.66, 0.56, 0.40], M(-0.3, 0.38, 1.25), M(0.3, 0.38, 1.6), 0.18);
        add([0.66, 0.56, 0.40], M(-0.3, -0.38, 1.25), M(0.3, -0.38, 1.6), 0.18);
      }
    }
  }
  function vaca(B, x, y, n) {
    const k = k3(), nm = nm3(), mw = metro3(), X = wX(x), Z = wZ(y), Y = (alturaEn(x, y) - nm) * k;
    const a = hash(n, 9) * 6.28 + 0.15 * Math.sin(V.t * 0.3 + n), ux = Math.cos(a), uz = Math.sin(a), vx = -uz, vz = ux;
    const P = (p, s, h) => [X + (ux * p + vx * s) * mw, Y + h * k, Z + (uz * p + vz * s) * mw];
    const col = n % 3 === 0 ? [0.88, 0.86, 0.80] : n % 3 === 1 ? [0.45, 0.30, 0.20] : [0.25, 0.22, 0.20];
    const add = (c, A, Bp, r) => { const key = c.join(","); barra3((B[key] || (B[key] = { col: c, v: [] })).v, A, Bp, r * mw, [ux, uz]); };
    add(col, P(-0.8, 0, 1.0), P(0.8, 0, 1.05), 0.38);
    const baja = 0.25 + 0.2 * Math.sin(V.t * 0.8 + n);
    add(col, P(0.8, 0, 1.0), P(1.25, 0, 0.6 + baja * 0.6), 0.16);
    for (const [p, s] of [[-0.6, 1], [-0.6, -1], [0.6, 1], [0.6, -1]]) add([0.3, 0.26, 0.22], P(p, s * 0.22, 0), P(p, s * 0.22, 0.8), 0.07);
  }

  // ---------------------------------------------------------- ganado: siempre a la vista en la partida
  // Cada res es de un hogar y está en uno de sus potreros (en hato). Pelajes: cebú blanco o gris (con giba y orejas
  // caídas), BON colorado, normando (blanco con manchas) y negro; algunos terneros. De día la mayoría pasta con la
  // cabeza abajo y unas pocas se echan; de noche casi todas están echadas. En el modo vivo mueven la cabeza.
  const PELAJES = [{ c: [0.90, 0.88, 0.84], cebu: true }, { c: [0.76, 0.75, 0.72], cebu: true }, { c: [0.90, 0.88, 0.84], cebu: true },
                   { c: [0.55, 0.30, 0.18] }, { c: [0.62, 0.36, 0.20] }, { c: [0.93, 0.91, 0.87], m: [0.40, 0.24, 0.14] },
                   { c: [0.92, 0.90, 0.86], m: [0.12, 0.11, 0.10] }, { c: [0.15, 0.13, 0.12] }];
  const GAN = { clave: null, parche: null, piezas: [] };
  function res(B, x, y, n, vivo) {
    const k = k3(), nm = nm3(), mw = metro3(), X = wX(x), Z = wZ(y), Y = (alturaEn(x, y) - nm) * k;
    const r = q_ => hash(n, q_), pel = PELAJES[Math.floor(r(1) * PELAJES.length)];
    const a = r(2) * 6.283 + (vivo ? 0.12 * Math.sin(V.t * 0.2 + n) : 0), ux = Math.cos(a), uz = Math.sin(a), vx = -uz, vz = ux;
    const noche = vivo && (V.hora < 6 || V.hora > 18.5);
    const echada = r(3) < (noche ? 0.8 : 0.15), cria = r(4) < 0.16, e = cria ? 0.6 : 0.95 + 0.1 * r(5);
    const P = (p, q, h) => [X + (ux * p + vx * q) * mw * e, Y + h * k * e, Z + (uz * p + vz * q) * mw * e];
    const add = (c, A, Bp, rr) => { const key = c.join(","); barra3((B[key] || (B[key] = { col: c, v: [] })).v, A, Bp, rr * mw * e, [vx, vz]); };
    const alto = echada ? 0.5 : 1.05, pata = [0.25, 0.20, 0.17], cuerno = [0.86, 0.82, 0.72];
    add(pel.c, P(-0.75, 0, alto), P(0.72, 0, alto + 0.05), 0.4);                                  // cuerpo
    if (pel.m) { add(pel.m, P(-0.55, 0.06, alto + 0.04), P(-0.1, 0.06, alto + 0.08), 0.37); add(pel.m, P(0.25, -0.08, alto), P(0.5, -0.08, alto + 0.03), 0.34); }
    if (pel.cebu && !cria) add(pel.c, P(0.42, 0, alto + 0.3), P(0.55, 0, alto + 0.55), 0.17);       // giba
    const pasta = !echada && r(6) < 0.65, mueve = vivo ? 0.12 * Math.sin(V.t * 1.3 + n) : 0;
    const hx = pasta ? 1.25 : 1.15, hh = pasta ? 0.32 + mueve : alto + 0.42 + mueve * 0.5;
    add(pel.c, P(0.7, 0, alto + 0.12), P(hx - 0.1, 0, hh + 0.08), 0.17);                          // cuello
    add(pel.c, P(hx - 0.15, 0, hh + 0.05), P(hx + 0.3, 0, hh - 0.05), 0.12);                      // cabeza
    add([0.20, 0.17, 0.15], P(hx + 0.28, 0, hh - 0.06), P(hx + 0.36, 0, hh - 0.08), 0.09);         // trompa
    if (!cria) for (const sd of [-1, 1]) add(cuerno, P(hx - 0.1, sd * 0.08, hh + 0.12), P(hx - 0.15, sd * 0.28, hh + (pel.cebu ? 0.22 : 0.3)), 0.025);
    for (const sd of [-1, 1]) add(pel.c, P(hx - 0.05, sd * 0.1, hh + 0.02), P(hx - 0.02, sd * (pel.cebu ? 0.24 : 0.28), hh - (pel.cebu ? 0.16 : 0.0)), 0.04);   // orejas
    if (!echada) for (const [p, sd] of [[-0.55, 1], [-0.55, -1], [0.5, 1], [0.5, -1]]) {
      const pm = vivo && pasta ? 0.04 * Math.sin(V.t * 0.7 + n + p) : 0;
      add(pel.m && r(7) < 0.5 ? pel.m : pel.c, P(p + pm, sd * 0.2, 0.35), P(p, sd * 0.2, alto - 0.15), 0.075);
      add(pata, P(p + pm, sd * 0.2, 0), P(p + pm, sd * 0.2, 0.38), 0.06);
    }
    add(pel.c, P(-0.78, 0, alto + 0.08), P(-0.88, 0.05 * Math.sin(vivo ? V.t * 2 + n : n), alto - 0.55), 0.035);   // cola
  }
  window.geometriaGanado = function () {
    const P3 = window.PARTIDA3D; if (!P3 || !P3.reses || P3.mid !== sim || !G3.on) return [];
    const ojo = centroCamara(), lejos = G3.fp ? 0.9 : Math.max(0.5, Math.min(2.5, G3.cam.dist * L3() * 2.2));
    const vivo = V.on;
    const clave = `${P3.pid}|${P3.semana}|${Math.round(ojo[0] * 10)}|${Math.round(ojo[1] * 10)}|${lejos.toFixed(1)}|${k3()}|${nm3()}`;
    if (!vivo && GAN.clave === clave && GAN.parche === G3.parche) return GAN.piezas;
    const ver = [];
    for (const [x, y, n] of P3.reses) { const d = Math.hypot(x - ojo[0], y - ojo[1]); if (d < lejos) ver.push([d, x, y, n]); }
    ver.sort((a, b) => a[0] - b[0]);
    const B = {};
    for (const [, x, y, n] of ver.slice(0, 1500)) res(B, x, y, n, vivo);
    const piezas = Object.values(B).filter(b => b.v.length).map(b => ({ v: new Float32Array(b.v), modo: "tri", color: b.col, luz: true }));
    if (!vivo) Object.assign(GAN, { clave, parche: G3.parche, piezas });
    return piezas;
  };

  window.geometriaVivo = function () {
    if (!V.on || !V.datos || !window.PARTIDA3D || window.PARTIDA3D.mid !== sim) return [];
    const ojo = centroCamara(), lejos = G3.fp ? 0.45 : Math.max(0.35, Math.min(1.2, G3.cam.dist * L3() * 1.5));
    const B = {};
    const ver = [];
    for (const p of V.datos.personas) {
      const e = estado(p);
      if (!e || !e.visible) continue;
      const d = Math.hypot(e.pos[0] - ojo[0], e.pos[1] - ojo[1]);
      if (d <= lejos) ver.push([d, p, e]);
    }
    ver.sort((a, b) => a[0] - b[0]);                     // los más cercanos primero: el tope deja fuera a los lejanos
    for (const [, p, e] of ver.slice(0, 160)) figura(B, p, e);
    return Object.values(B).filter(b => b.v.length).map(b => ({ v: new Float32Array(b.v), modo: "tri", color: b.col, luz: true }));
  };
})();
