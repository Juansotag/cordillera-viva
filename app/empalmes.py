"""Empalmes de la red de vías.

El servidor traza cada vía sola, de un punto a otro, sin saber que llega a otra vía: por eso dos vías se unían en el
ángulo que saliera (dos rieles en V a 11°, un ramal que pega de frente contra la vía principal). Aquí se rehace el
último tramo de cada vía que llega a un nodo para que la unión sea natural:

- ramal: la vía que termina sobre el eje de otra entra tangente a ella con una curva de su radio (un desvío de tren o
  una oreja de autopista). En carreteras y caminos que llegan casi de frente (más de 50°) queda un cruce en T: solo se
  pega al eje de la otra vía, a su cota.
- esquina: dos vías que se continúan en un nodo se unen con un arco tangente a las dos (de su radio; si no cabe, del
  mayor que quepa). Si una de las dos ya estaba empalmada, solo se curva la otra.
- estación de retroceso: dos vías férreas que llegan casi de frente (se cruzan a menos de 70°) no pueden unirse con una
  curva: un tren no gira así. Las dos se enderezan hasta quedar paralelas, a 4,5 m entre ejes, en los últimos 70 m: una
  estación en culata donde el tren se detiene y sale en reversa por la otra vía.

Cada extremo empalmado queda marcado en la vía (v["empalme"] = [inicio, fin]) para no rehacerlo. La rasante del tramo
nuevo va en línea recta de la cota donde empieza la curva a la cota de la vía a la que llega; los tramos que quedan
muy por encima del terreno pasan a viaducto y los muy por debajo a túnel.
"""
import math

import numpy as np

SEP_VIAS_M = 4.5          # entre ejes de dos vías férreas paralelas
ANDEN_M = 70.0            # tramo recto y paralelo de una estación de retroceso
RADIO_TREN_M = 200.0      # radio mínimo de una curva de empalme de tren


def _optima(v):
    for ru in v.get("rutas") or []:
        if ru.get("metodo") != "optima" or ru.get("factible") is False:
            continue
        p, xy = ru.get("perfil") or {}, ru.get("xy_km") or []
        if len(xy) >= 3 and all(len(p.get(k) or []) == len(xy) for k in ("d_km", "z", "z_terreno")):
            return ru
    return None


def _unit(v):
    n = float(np.hypot(*v))
    return v / n if n > 1e-9 else None


def _angulo(a, b):
    return math.acos(float(np.clip(np.dot(a, b), -1.0, 1.0)))


class Eje:
    """Eje de una vía en metros: punto, cota de la rasante y rumbo a una distancia s del origen."""

    def __init__(self, ru):
        self.xy = np.asarray(ru["xy_km"], float) * 1000
        self.d = np.asarray(ru["perfil"]["d_km"], float) * 1000
        self.z = np.asarray(ru["perfil"]["z"], float)
        self.L = float(self.d[-1])

    def punto(self, s):
        s = min(max(float(s), 0.0), self.L)
        return (np.array([np.interp(s, self.d, self.xy[:, 0]), np.interp(s, self.d, self.xy[:, 1])]),
                float(np.interp(s, self.d, self.z)))

    def rumbo(self, s0, s1):
        return _unit(self.punto(s1)[0] - self.punto(s0)[0])

    def llegada(self):                       # rumbo con que la vía llega a su final
        w = min(50.0, 0.25 * self.L)
        return self.rumbo(self.L - w, self.L)

    def proyectar(self, p):
        A, B = self.xy[:-1], self.xy[1:]
        V = B - A
        l2 = np.maximum((V ** 2).sum(1), 1e-12)
        t = np.clip(((p - A) * V).sum(1) / l2, 0, 1)
        dd = np.hypot(*(A + V * t[:, None] - p).T)
        k = int(np.argmin(dd))
        return float(self.d[k] + (self.d[k + 1] - self.d[k]) * t[k]), float(dd[k])


def _invertir(ru):
    """La vía al revés: el final queda en el origen (para tratar los dos extremos igual)."""
    p = ru["perfil"]
    L = p["d_km"][-1]
    ru["xy_km"] = ru["xy_km"][::-1]
    p["d_km"] = [round(L - x, 4) for x in reversed(p["d_km"])]
    p["z"], p["z_terreno"] = p["z"][::-1], p["z_terreno"][::-1]
    ru["estructuras"] = sorted(({**e, "d0_km": round(L - e["d1_km"], 4), "d1_km": round(L - e["d0_km"], 4)}
                                for e in ru.get("estructuras") or []), key=lambda e: e["d0_km"])
    ru["puentes_km"] = sorted([round(L - b, 4), round(L - a, 4)] for a, b in ru.get("puentes_km") or [])
    ru["alcantarillas_km"] = sorted([round(L - a[1], 4), round(L - a[0], 4)] + list(a[2:])
                                    for a in ru.get("alcantarillas_km") or [])


def _en_obra(ru, s_m, margen=15.0):
    return any(e["d0_km"] * 1000 - margen < s_m < e["d1_km"] * 1000 + margen for e in ru.get("estructuras") or [])


def _bezier(P0, P1, P2, P3, n=400):
    t = np.linspace(0, 1, n)[:, None]
    return ((1 - t) ** 3) * P0 + 3 * ((1 - t) ** 2) * t * P1 + 3 * (1 - t) * (t ** 2) * P2 + (t ** 3) * P3


def _asa(c, ang):
    """Largo de los brazos de una curva de Bézier que imita un arco que gira ang entre dos puntos a c metros."""
    if ang < math.radians(2):
        return c / 3
    R = c / (2 * math.sin(ang / 2))
    return min(4 / 3 * math.tan(ang / 4) * R, c)


def _tramos(mask, d):
    """Tramos (d0, d1] en metros de los puntos marcados (como og._tramos_de: el tramo empieza en el punto anterior)."""
    out, i, n = [], 0, len(mask)
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and mask[j + 1]:
            j += 1
        out.append((d[max(i - 1, 0)], d[j]))
        i = j + 1
    return out


def _curvar_final(ru, terreno, corte_m, dest, rumbo_dest, z_fin, recta_m=0.0):
    """Rehace los últimos corte_m metros de la vía: una curva tangente a la vía donde empieza y que llega a dest con el
    rumbo rumbo_dest (los últimos recta_m metros en línea recta). La rasante va recta hasta z_fin."""
    E = Eje(ru)
    d = E.d
    ds = float(np.median(np.diff(d))) if len(d) > 1 else 10.0
    k = int(np.clip(np.searchsorted(d, E.L - corte_m), 1, len(d) - 2))
    s_c, A, zA = float(d[k]), E.xy[k], float(E.z[k])
    hA = E.rumbo(max(0.0, s_c - 60), s_c)
    if hA is None:
        return False
    C = dest - rumbo_dest * recta_m
    c = float(np.hypot(*(C - A)))
    if c < 1.0:
        return False
    kk = _asa(c, _angulo(hA, rumbo_dest))
    pts = _bezier(A, A + hA * kk, C - rumbo_dest * kk, C)
    if recta_m > 0:
        pts = np.vstack([pts, C + np.linspace(0, 1, 40)[1:, None] * (dest - C)])
    sl = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
    Lc = float(sl[-1])
    n = max(2, int(round(Lc / ds)))
    sq = np.linspace(0, Lc, n + 1)[1:]
    nuevo = np.c_[np.interp(sq, sl, pts[:, 0]), np.interp(sq, sl, pts[:, 1])]
    ras = zA + (z_fin - zA) * sq / Lc
    ter = terreno(nuevo)
    dn = s_c + sq
    p = ru["perfil"]
    ru["xy_km"] = ru["xy_km"][:k + 1] + np.round(nuevo / 1000, 4).tolist()
    p["d_km"] = p["d_km"][:k + 1] + np.round(dn / 1000, 4).tolist()
    p["z"] = p["z"][:k + 1] + np.round(ras, 2).tolist()
    p["z_terreno"] = p["z_terreno"][:k + 1] + np.round(ter, 2).tolist()
    # obras: las de antes del corte se recortan ahí; en el tramo nuevo, viaducto donde la rasante va muy por encima del
    # terreno y túnel donde va muy por debajo (si es largo; si no, es un corte)
    sk = s_c / 1000
    est = [{**e, "d1_km": min(e["d1_km"], round(sk, 4))} for e in ru.get("estructuras") or [] if e["d0_km"] < sk - 1e-4]
    dd = np.r_[s_c, dn]
    for tipo, m in (("viaducto", np.r_[False, ras - ter > 5.0]), ("tunel", np.r_[False, ter - ras > 15.0])):
        for a, b in _tramos(m, dd):
            if tipo == "tunel" and b - a < 40:
                continue
            est.append({"tipo": tipo, "d0_km": round(float(a) / 1000, 4), "d1_km": round(float(b) / 1000, 4)})
    est.sort(key=lambda e: e["d0_km"])
    unidas = []
    for e in est:                            # una obra cortada que sigue en el tramo nuevo queda de una pieza
        if unidas and unidas[-1]["tipo"] == e["tipo"] and e["d0_km"] - unidas[-1]["d1_km"] < 1e-3:
            unidas[-1]["d1_km"] = max(unidas[-1]["d1_km"], e["d1_km"])
        else:
            unidas.append(dict(e))
    ru["estructuras"] = unidas
    ru["puentes_km"] = [[a, min(b, round(sk, 4))] for a, b in ru.get("puentes_km") or [] if a < sk]
    ru["alcantarillas_km"] = [a for a in ru.get("alcantarillas_km") or [] if a[1] < sk]
    tun = [e for e in unidas if e["tipo"] == "tunel"]
    ru.update(largo_km=round(float(dn[-1]) / 1000, 4), tuneles=len(tun), puentes=len(ru["puentes_km"]),
              alcantarillas=len(ru["alcantarillas_km"]),
              largo_tuneles_m=round(sum(e["d1_km"] - e["d0_km"] for e in tun) * 1000, 1))
    return True


def _en_final(v, i, fn):
    """Corre fn(ru) con la vía orientada para que el extremo i sea su final."""
    ru = _optima(v)
    if i == 0:
        _invertir(ru)
    try:
        return fn(ru)
    finally:
        if i == 0:
            _invertir(ru)


def _hecho(v, i):
    e = v.get("empalme")
    return bool(e and len(e) == 2 and e[i])


def _marcar(v, i):
    e = v.get("empalme")
    e = list(e) if e and len(e) == 2 else [False, False]
    e[i] = True
    v["empalme"] = e


def _actualizar_extremos(v):
    ru, j = _optima(v), v.get("j")
    if ru and isinstance(j, dict):
        j["origen_km"], j["destino_km"] = list(ru["xy_km"][0]), list(ru["xy_km"][-1])


def _params(v):
    via, j = v.get("via") or {}, v.get("j") or {}
    tren = via.get("ap") == "tren" or via.get("tipo") == "tren"
    try:
        radio = float(j.get("radio_min_m") or 0)
    except (TypeError, ValueError):
        radio = 0.0
    ancho = float(via.get("ancho") or 6)
    return tren, radio, ancho


def empalmar(red, terreno):
    """Empalma los extremos pendientes de la red (en el sitio). terreno(xy_m: (n, 2)) -> cotas. Devuelve cuántos
    extremos cambió."""
    vias = [v for v in red.get("vias") or [] if _optima(v) and len(v.get("nodos") or []) == 2]
    cambios = 0
    for n in red.get("nodos") or []:
        if n.get("tipo") == "cruce":
            continue
        ends = [(v, i) for v in vias for i in (0, 1) if v["nodos"][i] == n["id"]]
        if not ends or all(_hecho(v, i) for v, i in ends):
            continue
        N = np.array([n["x"], n["y"]], float) * 1000
        pasan = []
        for M in vias:
            if n["id"] in M["nodos"]:
                continue
            EM = Eje(_optima(M))
            s, dist = EM.proyectar(N)
            if dist < 25 and 30 < s < EM.L - 30:
                pasan.append((dist, M, s))
        try:
            if pasan and len(ends) == 1:
                cambios += _ramal(n, ends[0], min(pasan, key=lambda t: t[0]), terreno)
            elif not pasan and len(ends) == 2:
                cambios += _esquina(n, ends, terreno)
        except Exception as ex:  # noqa: BLE001  una unión rara no debe tumbar la red entera
            print("empalme del nodo", n.get("id"), "falló:", ex)
    return cambios


def _ramal(n, end, paso, terreno):
    v, i = end
    if _hecho(v, i):
        return 0
    _, M, sm = paso
    ruM = _optima(M)
    EM = Eje(ruM)
    tren, radio, ancho = _params(v)
    Ev = _en_final(v, i, Eje)
    h = Ev.llegada()
    tM = EM.rumbo(sm - 20, sm + 20)
    if h is None or tM is None:
        return 0
    sg = 1.0 if np.dot(h, tM) >= 0 else -1.0
    delta = _angulo(h, sg * tM)
    if not tren and delta > math.radians(50):
        # cruce en T: la vía se pega al eje de la otra, a su cota, sin girar
        B, zB = EM.punto(sm)
        corte = min(30.0, 0.3 * Ev.L)
        u = _unit(B - Ev.punto(Ev.L - corte)[0])
        ok = _en_final(v, i, lambda ru: _curvar_final(ru, terreno, corte, B, u if u is not None else h, zB))
    else:
        R = max(radio, RADIO_TREN_M) if tren else max(radio, 3 * ancho, 20.0)
        T = min(max(R * math.tan(delta / 2), 25.0 if tren else 12.0), 0.45 * Ev.L)
        sB = None
        for extra in range(0, 320, 20):      # el empalme nunca cae sobre un puente o en un túnel de la otra vía
            s_ = sm + sg * (T + extra)
            if not (20 <= s_ <= EM.L - 20):
                break
            if not _en_obra(ruM, s_):
                sB = s_
                break
        if sB is None:
            _marcar(v, i)
            return 0
        B, zB = EM.punto(sB)
        uB = EM.rumbo(sB - 15, sB + 15)
        corte = min(T + 0.5 * abs(sB - sm - sg * T), 0.45 * Ev.L)
        ok = _en_final(v, i, lambda ru: _curvar_final(ru, terreno, corte, B, sg * uB, zB))
    if not ok:
        return 0
    ru = _optima(v)
    fin = ru["xy_km"][-1] if i == 1 else ru["xy_km"][0]
    n["x"], n["y"] = round(float(fin[0]), 4), round(float(fin[1]), 4)
    _marcar(v, i)
    _actualizar_extremos(v)
    return 1


def _esquina(n, ends, terreno):
    (v1, i1), (v2, i2) = ends
    h1, h2 = _hecho(v1, i1), _hecho(v2, i2)
    E1, E2 = _en_final(v1, i1, Eje), _en_final(v2, i2, Eje)
    a1, a2 = E1.llegada(), E2.llegada()
    if a1 is None or a2 is None:
        return 0
    delta = _angulo(a1, -a2)                 # cuánto gira quien llega por la 1 y sigue por la 2
    if delta < math.radians(4):
        for v, i in ends:
            _marcar(v, i)
        return 0
    t1, r1, w1 = _params(v1)
    t2, r2, w2 = _params(v2)
    tren, radio, ancho = t1 and t2, max(r1, r2), max(w1, w2)
    hechos = 0
    if tren:
        R = max(radio, RADIO_TREN_M)
    elif delta > math.radians(110):          # curva de herradura
        R = max(1.5 * ancho, 10.0)
    else:
        R = max(radio, 10.0)
    T0 = R * math.tan(delta / 2)             # con vías rectas; las reales se acercan o se abren
    Tmax = 0.45 * min(E.L for E, h in ((E1, h1), (E2, h2)) if not h)
    T = None
    if not h1 and not h2:
        # se retrocede por las dos vías hasta que estén tan separadas como la cuerda del arco de radio R
        cuerda = 0.85 * 2 * R * math.sin(delta / 2)
        for t in np.arange(max(10.0, 0.6 * T0), Tmax, 10.0):
            if np.hypot(*(E1.punto(E1.L - t)[0] - E2.punto(E2.L - t)[0])) >= cuerda:
                T = float(t)
                break
    elif T0 <= Tmax:
        T = T0
    if tren and delta > math.radians(110) and T is None:
        # estación de retroceso: las dos vías se enderezan hasta quedar paralelas al llegar
        b = _unit(a1 + a2)
        if b is None:
            b = a1
        nr = np.array([-b[1], b[0]])
        P1, z1 = E1.punto(E1.L)
        P2, z2 = E2.punto(E2.L)
        lado = lambda E: 1.0 if np.dot(E.punto(E.L - 150)[0] - (P1 + P2) / 2, nr) >= 0 else -1.0
        s1, s2 = lado(E1), lado(E2)
        if s1 == s2:
            s2 = -s1
        if not h1 and not h2:
            Nc, zc = (P1 + P2) / 2, (z1 + z2) / 2
            destinos = [(v1, i1, E1, Nc + s1 * SEP_VIAS_M / 2 * nr), (v2, i2, E2, Nc + s2 * SEP_VIAS_M / 2 * nr)]
        elif not h1:
            zc = z2
            destinos = [(v1, i1, E1, P2 + s1 * SEP_VIAS_M * nr)]
            b = a2
        else:
            zc = z1
            destinos = [(v2, i2, E2, P1 + s2 * SEP_VIAS_M * nr)]
            b = a1
        for v, i, E, D in destinos:
            corte = min(ANDEN_M + 150.0, 0.45 * E.L)
            if corte <= ANDEN_M + 20:
                continue
            if _en_final(v, i, lambda ru: _curvar_final(ru, terreno, corte, D, b, zc, recta_m=ANDEN_M)):
                hechos += 1
            _actualizar_extremos(v)
        for v, i in ends:
            _marcar(v, i)
        return hechos
    if T is None:                            # no cabe con su radio: el mayor que quepa
        T = min(T0, Tmax)
    if not h1 and not h2:
        A, zA = E1.punto(E1.L - T)
        B, zB = E2.punto(E2.L - T)
        hA, hB = E1.rumbo(E1.L - T - 60, E1.L - T), E2.rumbo(E2.L - T - 60, E2.L - T)
        if hA is None or hB is None:
            return 0
        hB = -hB
        kk = _asa(float(np.hypot(*(B - A))), _angulo(hA, hB))
        P0, P1, P2, P3 = A, A + hA * kk, B - hB * kk, B
        Mid = (P0 + 3 * P1 + 3 * P2 + P3) / 8
        tm = _unit((P3 + P2) - (P1 + P0))
        if tm is None:
            return 0
        zm = (zA + zB) / 2
        ok1 = _en_final(v1, i1, lambda ru: _curvar_final(ru, terreno, T, Mid, tm, zm))
        ok2 = _en_final(v2, i2, lambda ru: _curvar_final(ru, terreno, T, Mid, -tm, zm))
        if ok1 or ok2:
            n["x"], n["y"] = round(float(Mid[0]) / 1000, 4), round(float(Mid[1]) / 1000, 4)
            hechos = int(ok1) + int(ok2)
    else:
        # una ya estaba empalmada: solo se curva la otra, hasta llegar tangente al extremo de la primera
        (vp, ip, Ep), (Ed, ad) = ((v1, i1, E1), (E2, a2)) if not h1 else ((v2, i2, E2), (E1, a1))
        P, zP = Ed.punto(Ed.L)
        if _en_final(vp, ip, lambda ru: _curvar_final(ru, terreno, T, P, -ad, zP)):
            hechos = 1
    for v, i in ends:
        _marcar(v, i)
        _actualizar_extremos(v)
    return hechos


def terreno_de(z, dx):
    """Muestreador bilineal de la grilla de alturas (fila = y, columna = x; los centros de celda en (k + 0,5)·dx)."""
    ny, nx = z.shape

    def f(xy_m):
        fx = np.clip(xy_m[:, 0] / dx - 0.5, 0, nx - 1.000001)
        fy = np.clip(xy_m[:, 1] / dx - 0.5, 0, ny - 1.000001)
        j0, i0 = fx.astype(int), fy.astype(int)
        tx, ty = fx - j0, fy - i0
        return ((z[i0, j0] * (1 - tx) + z[i0, j0 + 1] * tx) * (1 - ty) + (z[i0 + 1, j0] * (1 - tx) + z[i0 + 1, j0 + 1] * tx) * ty)

    return f
