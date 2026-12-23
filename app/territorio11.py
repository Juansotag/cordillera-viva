"""Fase 11: una sola red de caminos.

- La red es un grafo de verdad: los caminos, las calles de los pueblos, el tren, los cruces en canoa, los muelles y las
  puertas son nodos y aristas, y dos caminos solo se unen donde de verdad se tocan o se cruzan (no por quedar cerca).
- La carga solo viaja por la red. El monte y el agua sin puerto siguen existiendo en el grafo (para que nada quede sin
  salida), pero cuestan muchísimo: un hueco entre dos caminos se siente, y la gente lo cierra.
- Cada casa llega a la red por su sendero (sin límite de distancia); las trochas nacen donde los senderos juntan carga.
- Una trocha nueva se corta en la intersección exacta con el primer camino que toca. Dentro de un pueblo, el camino
  termina en la primera calle que cruza (la calle sigue).
- Cada mes, lo que quede suelto de la red principal pide su empalme. Las mejoras borran el trazado viejo y reconectan
  lo que colgaba de él. Los caminos paralelos a otro mejor se quitan. Una trocha que lleva gente no se la come el monte.
- Una trocha que llega al agua ancha deja un embarcadero en cada orilla (cruce en canoa); con camino carreteable o
  carretera, o con mucha carga por el cruce, el municipio hace el puente.
"""
import math

import numpy as np

from territorio2 import FACTOR_CAMINO, UMBRAL_CAMINO, COSTO_KM, NIVELES_CAMINO, _miles
import territorio5 as T5

SEM = 52
MONTE_MULT = 15.0               # el monte (y el agua sin puerto) cuesta esto veces lo que costaba: casi imposible
FACTOR_CALLE = 0.20             # costo por km por una calle del pueblo (frente a 1 del monte de antes)
SENDERO_K = 0.8                 # costo por km de un sendero (como el monte de antes, sin multiplicar)
EPS_RED_M = 1.2                 # dos puntos de la red a menos de esto son el mismo punto
TOQUE_M = 8.0                   # el buscador traza en una malla de 10 m: pasa por un camino si queda a menos de esto
PARALELO_M = 200.0              # un camino nuevo a menos de esto de otro, en la misma dirección, corre en paralelo
PARALELO_MIN_M = 250.0          # ... si lo hace por más de esto, no se abre (y en la red se quita el peor de los dos)
CRUCE_MAX_M = 450.0             # un cruce en canoa entre dos orillas de hasta esto de agua
PUENTE_COSTO_M = {2: 3.0, 3: 8.0, 4: 20.0}   # $ por metro de puente según el nivel del camino
CARGA_PUENTE_T = 350.0          # con esta carga al año por un cruce en canoa, vale la pena el puente
DEMANDA_KMEQ = 0.4              # los senderos de un racimo tienen que medir al menos esto (km equivalentes, en promedio)


def _proy(px, py, A, B):
    """Proyección de puntos sobre segmentos: (t en [0,1], distancia). A, B: (n, 2)."""
    d = B - A
    L2 = np.maximum((d * d).sum(1), 1e-12)
    t = np.clip(((px - A[:, 0]) * d[:, 0] + (py - A[:, 1]) * d[:, 1]) / L2, 0, 1)
    Q = A + d * t[:, None]
    return t, np.hypot(Q[:, 0] - px, Q[:, 1] - py), Q


def _cruce_segs(a, b, c, d):
    """Punto donde se cruzan los segmentos ab y cd (sin contar las puntas), o None."""
    r = b - a
    s = d - c
    den = r[0] * s[1] - r[1] * s[0]
    if abs(den) < 1e-9:
        return None
    q = c - a
    t = (q[0] * s[1] - q[1] * s[0]) / den
    u = (q[0] * r[1] - q[1] * r[0]) / den
    if 1e-6 < t < 1 - 1e-6 and 1e-6 < u < 1 - 1e-6:
        return a + r * t, t, u
    return None


def _largo(Q):
    return float(np.hypot(*np.diff(np.asarray(Q, float), axis=0).T).sum()) if len(Q) >= 2 else 0.0


def _denso(Q, paso):
    """Puntos cada 'paso' a lo largo de la polilínea Q (m), con su distancia acumulada y el segmento de origen."""
    Q = np.asarray(Q, float)
    L = np.r_[0.0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
    s = np.arange(0.0, L[-1] + 1e-9, paso)
    if len(s) == 0 or s[-1] < L[-1] - 1e-6:
        s = np.r_[s, L[-1]]
    X = np.c_[np.interp(s, L, Q[:, 0]), np.interp(s, L, Q[:, 1])]
    k = np.clip(np.searchsorted(L, s, side="right") - 1, 0, len(Q) - 2)
    return X, s, k, L


def _cortar_en(Q, s_corte, L=None):
    """La polilínea Q (m) hasta la distancia s_corte (con el punto exacto al final)."""
    Q = np.asarray(Q, float)
    if L is None:
        L = np.r_[0.0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
    k = int(np.clip(np.searchsorted(L, s_corte, side="right") - 1, 0, len(Q) - 2))
    f = (s_corte - L[k]) / max(L[k + 1] - L[k], 1e-9)
    P = Q[k] + (Q[k + 1] - Q[k]) * f
    return np.vstack([Q[:k + 1], P[None, :]])


def _desde(Q, s_ini, L=None):
    """La polilínea Q (m) desde la distancia s_ini (con el punto exacto al principio)."""
    Q = np.asarray(Q, float)
    if L is None:
        L = np.r_[0.0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
    k = int(np.clip(np.searchsorted(L, s_ini, side="right") - 1, 0, len(Q) - 2))
    f = (s_ini - L[k]) / max(L[k + 1] - L[k], 1e-9)
    P = Q[k] + (Q[k + 1] - Q[k]) * f
    return np.vstack([P[None, :], Q[k + 1:]])


def _km(Q):
    return [[round(float(x) / 1000, 4), round(float(y) / 1000, 4)] for x, y in np.asarray(Q, float)]


class Fase11:
    # ------------------------------------------------------------------ las líneas de la red
    def _lineas_red(self, con_obra=False, excluir=()):
        """Las líneas de la red en metros: [(clave, tipo, Q (n,2), info)]. tipo: via | calle | tren. Con 'con_obra',
        también las trochas que se están abriendo (para cortar ahí una trocha nueva)."""
        out = []
        for k, t in getattr(self, "trazados", {}).items():
            if k in excluir or not t.get("xy") or len(t["xy"]) < 2:
                continue
            est = t.get("estado", "abierto")
            if est != "abierto" and not (con_obra and est == "construyendo"):
                continue
            if t.get("cortado", -1) > self.semana and not con_obra:
                continue
            out.append((k, "tren" if t.get("tren") else "via", np.asarray(t["xy"], float) * 1000, t))
        for aid, pl in getattr(self, "planes", {}).items():
            for q, c_ in enumerate(pl.get("calles", [])):
                out.append((f"calle:{aid}:{q}", "calle", np.array([c_[:2], c_[2:4]], float) * 1000, {"aid": aid}))
        return out

    # ------------------------------------------------------------------ el grafo topológico
    def _clave_top(self):
        return (id(self), getattr(self, "red_ver", 0), self._clave_calles(), len(getattr(self, "cruces", {})),
                tuple(sorted((k, c["estado"]) for k, c in getattr(self, "cruces", {}).items())),
                len(getattr(self, "nodos_agua", [])), len(self.puertas),
                tuple((a["id"], a["nivel"]) for a in self.asentamientos if a["vivo"]))

    def _topologia(self):
        """Nodos y aristas de la red (sin el monte): las líneas partidas en cada cruce o empalme de verdad."""
        clave = self._clave_top()
        g = T5._CACHE.get("top")
        if g is not None and g["clave"] == clave:
            return g
        lineas = [(k, tp, Q, info) for k, tp, Q, info in self._lineas_red()]
        # segmentos de todo lo que no es tren, en una rejilla de 60 m
        H = 60.0
        segs = []                                          # (línea, k, ax, ay, bx, by)
        for li, (k, tp, Q, info) in enumerate(lineas):
            if tp == "tren":
                continue
            for q in range(len(Q) - 1):
                segs.append((li, q, Q[q, 0], Q[q, 1], Q[q + 1, 0], Q[q + 1, 1]))
        S = np.asarray(segs, float).reshape(-1, 6)
        celdas = {}
        for n, (li, q, ax, ay, bx, by) in enumerate(S):
            for i in range(int((min(ax, bx) - EPS_RED_M) // H), int((max(ax, bx) + EPS_RED_M) // H) + 1):
                for j in range(int((min(ay, by) - EPS_RED_M) // H), int((max(ay, by) + EPS_RED_M) // H) + 1):
                    celdas.setdefault((i, j), []).append(n)
        cortes = {li: [] for li in range(len(lineas))}     # línea -> [(k, u, x, y)]
        alias = {}                                         # punta -> punto donde empalma
        # 1) puntas que caen sobre otra línea (un empalme en T): se parte la otra ahí
        for li, (k, tp, Q, info) in enumerate(lineas):
            if tp == "tren":
                continue
            for e in (0, len(Q) - 1):
                px, py = Q[e]
                cand = set(celdas.get((int(px // H), int(py // H)), []))
                cand = [n for n in cand if int(S[n, 0]) != li]
                if not cand:
                    continue
                C = S[cand]
                t, d, P = _proy(px, py, C[:, 2:4], C[:, 4:6])
                m = int(np.argmin(d))
                if d[m] <= EPS_RED_M:
                    n = cand[m]
                    lj, qj = int(S[n, 0]), int(S[n, 1])
                    cortes[lj].append((qj, float(t[m]), float(P[m, 0]), float(P[m, 1])))
                    alias[(li, e)] = (float(P[m, 0]), float(P[m, 1]))
        # 2) cruces en X: se parten las dos
        vistos = set()
        for cel, ns in celdas.items():
            if len(ns) < 2:
                continue
            for a_i in range(len(ns)):
                na = ns[a_i]
                for b_i in range(a_i + 1, len(ns)):
                    nb = ns[b_i]
                    if int(S[na, 0]) == int(S[nb, 0]) or (na, nb) in vistos:
                        continue
                    vistos.add((na, nb))
                    r = _cruce_segs(S[na, 2:4], S[na, 4:6], S[nb, 2:4], S[nb, 4:6])
                    if r is None:
                        continue
                    P, t, u = r
                    cortes[int(S[na, 0])].append((int(S[na, 1]), float(t), float(P[0]), float(P[1])))
                    cortes[int(S[nb, 0])].append((int(S[nb, 1]), float(u), float(P[0]), float(P[1])))
        # nodos: puntos redondeados a medio metro, con unión de los alias
        padre = {}

        def key(x, y):
            return (int(round(x * 2)), int(round(y * 2)))

        def raiz(a):
            while padre.setdefault(a, a) != a:
                padre[a] = padre[padre[a]]
                a = padre[a]
            return a
        for (li, e), (x, y) in alias.items():
            Q = lineas[li][2]
            padre[raiz(key(*Q[e]))] = raiz(key(x, y))
        aristas = []                                       # (ka, kb, m, línea)
        coords = {}
        for li, (k, tp, Q, info) in enumerate(lineas):
            pts = [(q, 0.0, float(Q[q, 0]), float(Q[q, 1])) for q in range(len(Q))] + cortes[li]
            pts.sort(key=lambda p: (p[0], p[1]))
            prev = None
            for q, u, x, y in pts:
                kk = key(x, y)
                coords.setdefault(kk, (x, y))
                if prev is not None and kk != prev[0]:
                    aristas.append((prev[0], kk, math.hypot(x - prev[1], y - prev[2]), li))
                prev = (kk, x, y)
        # dos puntos a menos de EPS_RED_M son el mismo (puntas que quedaron a unos centímetros por redondeo)
        from scipy.spatial import cKDTree as _KD
        ks = list(coords)
        if len(ks) > 1:
            C_ = np.asarray([coords[kk] for kk in ks], float)
            for a_, b_ in _KD(C_).query_pairs(EPS_RED_M):
                ra, rb = raiz(ks[a_]), raiz(ks[b_])
                if ra != rb:
                    padre[ra] = rb
        nodos = {}
        xy = []
        for kk in coords:
            r = raiz(kk)
            if r not in nodos:
                nodos[r] = len(xy)
                xy.append(coords.get(r, coords[kk]))
        idx = {kk: nodos[raiz(kk)] for kk in coords}
        A = [(idx[a], idx[b], m, li) for a, b, m, li in aristas if idx[a] != idx[b]]
        # las calles de un mismo pueblo son una sola red aunque el plano muestre pedazos sueltos (calles sin casas
        # todavía): cada pedazo se une al más cercano con una calle
        from scipy.spatial import cKDTree
        por_pueblo = {}
        for a, b, m, li in A:
            if lineas[li][1] == "calle":
                por_pueblo.setdefault(lineas[li][3]["aid"], set()).update((a, b))
        X_ = np.asarray(xy, float).reshape(-1, 2)
        for aid, ns in por_pueblo.items():
            ns = sorted(ns)
            pad = {v: v for v in ns}

            def r_(v):
                while pad[v] != v:
                    pad[v] = pad[pad[v]]
                    v = pad[v]
                return v
            for a, b, m, li in A:
                if lineas[li][1] == "calle" and lineas[li][3]["aid"] == aid:
                    pad[r_(a)] = r_(b)
            grupos = {}
            for v in ns:
                grupos.setdefault(r_(v), []).append(v)
            while len(grupos) > 1:
                gs = sorted(grupos.values(), key=len, reverse=True)
                g0, resto = gs[0], [v for gg in gs[1:] for v in gg]
                d, q = cKDTree(X_[g0]).query(X_[resto])
                k_ = int(np.argmin(d))
                va, vb = g0[int(q[k_])], resto[k_]
                lineas.append((f"calle:{aid}:enlace{len(lineas)}", "calle", X_[[va, vb]], {"aid": aid}))
                A.append((va, vb, float(d[k_]), len(lineas) - 1))
                pad[r_(vb)] = r_(va)
                grupos = {}
                for v in ns:
                    grupos.setdefault(r_(v), []).append(v)
        g = {"clave": clave, "lineas": lineas, "xy": np.asarray(xy, float).reshape(-1, 2), "aristas": A, "idx": idx,
             "key": key}
        # extremos de cada línea (en índice de nodo) y qué toca cada nodo
        ext, toca = {}, {}
        for li, (k, tp, Q, info) in enumerate(lineas):
            if key(*Q[0]) in idx and key(*Q[-1]) in idx:
                ext[k] = (idx[key(*Q[0])], idx[key(*Q[-1])])
        for a, b, m, li in A:
            k = lineas[li][0]
            toca.setdefault(a, set()).add(k)
            toca.setdefault(b, set()).add(k)
        g["ext"], g["toca"] = ext, toca
        T5._CACHE["top"] = g
        return g

    def _nodo_cercano(self, top, x, y, sin_tren=True):
        """El nodo de la red más cercano al punto (m) y su distancia."""
        from scipy.spatial import cKDTree
        if top.get("arbol") is None:
            ok = np.ones(len(top["xy"]), bool)
            if sin_tren:
                ok[:] = False
                for a, b, m, li in top["aristas"]:
                    if top["lineas"][li][1] != "tren":
                        ok[a] = ok[b] = True
            top["ok_nodo"] = np.nonzero(ok)[0]
            top["arbol"] = cKDTree(top["xy"][top["ok_nodo"]]) if ok.any() else None
        if top["arbol"] is None:
            return None, np.inf
        d, q = top["arbol"].query([x, y])
        return int(top["ok_nodo"][q]), float(d)

    # ------------------------------------------------------------------ el grafo de transporte
    def _recalcular_transporte(self):
        """Costo de llevar 1 kg de cada nodo (celdas del monte y nodos de la red) a cada mercado. La red es el grafo
        topológico; el monte, la rejilla gruesa, carísima. Cada celda puede entrar a la red por un sendero hasta sus
        dos nodos más cercanos (eso vale para el valor de la tierra); salir de la red al monte cuesta el monte."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        from scipy.spatial import cKDTree
        if not hasattr(self, "trazados"):
            self.trazados = {}
        M = self.E["mercado"]
        top = self._topologia()
        N = self.nyc * self.nxc
        R = len(top["xy"])
        lado = self.fc * self.dx / 1000
        pend_c = self._gruesa(np.minimum(self.pend, 2.0))
        bos_c = self._gruesa((self.uso == 0).astype(np.float32))
        ancha_c = self._gruesa(self._agua_ancha().astype(np.float32))
        vado_c = self._gruesa(np.asarray(self.agua, bool).astype(np.float32))
        roca_c = self._gruesa((self.uso == 7).astype(np.float32))
        k = 1 + M["pendiente_factor"] * pend_c + M["monte_factor"] * bos_c + T5.VADO_K * np.minimum(1.0, 8 * vado_c) + 4 * roca_c
        en_agua = ancha_c > 0.5
        k = np.where(en_agua, 3.0 * k.max(), k)            # el agua sin puerto: peor que el monte
        self._agua_c = np.r_[en_agua.ravel(), np.zeros(R + 64, bool)]
        ny, nx = k.shape
        idx = np.arange(N).reshape(ny, nx)
        A, B, W = [], [], []
        for di, dj in ((0, 1), (1, 0), (1, 1), (1, -1)):
            a = idx[max(0, -di):ny - max(0, di), max(0, -dj):nx - max(0, dj)].ravel()
            b = idx[max(0, di):ny - max(0, -di) or None, max(0, dj):nx - max(0, -dj) or None].ravel()
            w = 0.5 * (k.ravel()[a] + k.ravel()[b]) * lado * math.hypot(di, dj)
            A += [a, b]
            B += [b, a]
            W += [w, w]
        # el monte sin multiplicar, para la ruta de respaldo del trazador
        Am, Bm, Wm = np.concatenate(A), np.concatenate(B), np.concatenate(W)
        self._Gm = coo_matrix((Wm, (Am, Bm)), shape=(N, N)).tocsr()
        W = [w * MONTE_MULT for w in W]
        dueño = {}
        tarifa_pend = M["pendiente_factor"]
        # aristas de la red
        for a, b, m, li in top["aristas"]:
            clave, tp, Q, info = top["lineas"][li]
            if tp == "via":
                f = FACTOR_CAMINO[max(1, min(4, int(info["nivel"])))] * (1 + tarifa_pend * float(info.get("pend", 0.0)))
            elif tp == "tren":
                f = 0.05
            else:
                f = FACTOR_CALLE
            w = m / 1000 * f
            A.append(np.array([N + a, N + b]))
            B.append(np.array([N + b, N + a]))
            W.append(np.array([w, w]))
            if tp == "via":
                dueño[(N + a, N + b)] = (clave, m / 1000)
                dueño[(N + b, N + a)] = (clave, m / 1000)
        # nodos especiales: puertas, plazas, muelles, cruces
        extra_xy = []

        def nodo_extra(x, y):
            extra_xy.append((x, y))
            return N + R + len(extra_xy) - 1

        def unir(u, x, y, k_km, ida=True, vuelta=True, sin_tren=True):
            v, d = self._nodo_cercano(top, x, y, sin_tren)
            if v is None:
                return None
            w = max(d, 1.0) / 1000 * k_km
            if ida:
                A.append(np.array([u])); B.append(np.array([N + v])); W.append(np.array([w]))
            if vuelta:
                A.append(np.array([N + v])); B.append(np.array([u])); W.append(np.array([w]))
            return v
        fuentes, mercados = [], []
        for p in self.puertas:
            u = nodo_extra(p["x"] * 1000, p["y"] * 1000)
            unir(u, p["x"] * 1000, p["y"] * 1000, SENDERO_K)
            fuentes.append(u)
            mercados.append({"tipo": "puerta", "ref": p["id"], "i": p["i"], "j": p["j"], "nombre": p["nombre"], "nodo": u})
        nivel_m = [n for n, _ in self.E["asentamientos"]["niveles"]].index(self.E["asentamientos"]["mercado_desde"])
        for a_ in self.asentamientos:
            if a_["vivo"] and a_["nivel"] >= nivel_m:
                x, y = (a_["j"] + 0.5) * self.dx, (a_["i"] + 0.5) * self.dx
                u = nodo_extra(x, y)
                unir(u, x, y, FACTOR_CALLE if a_["id"] in getattr(self, "planes", {}) else SENDERO_K)
                fuentes.append(u)
                mercados.append({"tipo": "pueblo", "ref": a_["id"], "i": a_["i"], "j": a_["j"], "nombre": a_["nombre"], "nodo": u})
        # estaciones del tren: el pueblo con estación sube y baja carga en el punto de la línea más cercano
        trenes = [li for li, L in enumerate(top["lineas"]) if L[1] == "tren"]
        if trenes:
            ptsT = []
            for li in trenes:
                for q in range(len(top["lineas"][li][2])):
                    kk = top["key"](*top["lineas"][li][2][q])
                    if kk in top["idx"]:
                        ptsT.append(top["idx"][kk])
            ptsT = np.unique(ptsT)
            if len(ptsT):
                arbT = cKDTree(top["xy"][ptsT])
                for m_ in mercados:
                    x, y = (m_["j"] + 0.5) * self.dx, (m_["i"] + 0.5) * self.dx
                    a_ = next((a for a in self.asentamientos if a["id"] == m_["ref"]), None) if m_["tipo"] == "pueblo" else None
                    if m_["tipo"] == "pueblo" and not (a_ and a_.get("estacion")):
                        continue
                    d, q = arbT.query([x, y])
                    if d > 900:
                        continue
                    w = d / 1000 * FACTOR_CALLE + 0.3
                    v = N + int(ptsT[q])
                    A += [np.array([m_["nodo"], v])]; B += [np.array([v, m_["nodo"]])]; W += [np.array([w, w])]
        # muelles, embarcaderos y puertos: la red de agua (champán y vapor) entre sus sitios
        agua_set = set()
        f_agua = getattr(self, "f_agua", 1.0)
        nod_agua = []
        for n_ in (self._nodos_red() if hasattr(self, "_nodos_red") else []):
            if n_.get("tipo") == "puerto":
                u = mercados[n_["puerta"]]["nodo"]
            else:
                s_ = n_.get("sitio")
                if not s_:
                    continue
                x, y = (s_[1] + 0.5) * self.dx, (s_[0] + 0.5) * self.dx
                u = nodo_extra(x, y)
                unir(u, x, y, SENDERO_K)
            nod_agua.append((n_, u))
        for q_, (a_, ua) in enumerate(nod_agua[:-1]):
            Dw, _, _ = self._dijkstra_agua([a_["agua"]], 2)
            for b_, ub in nod_agua[q_ + 1:]:
                if b_["celda"] == a_["celda"] or not np.isfinite(Dw[b_["agua"]]):
                    continue
                w = float(Dw[b_["agua"]]) * f_agua + 2 * 0.3 + lado
                A += [np.array([ua, ub])]; B += [np.array([ub, ua])]; W += [np.array([w, w])]
                agua_set |= {(ua, ub), (ub, ua)}
        # cruces en canoa entre dos orillas
        for cid, c_ in getattr(self, "cruces", {}).items():
            if c_.get("estado") != "canoa":
                continue
            ua = nodo_extra(c_["a"][0] * 1000, c_["a"][1] * 1000)
            ub = nodo_extra(c_["b"][0] * 1000, c_["b"][1] * 1000)
            unir(ua, c_["a"][0] * 1000, c_["a"][1] * 1000, SENDERO_K)
            unir(ub, c_["b"][0] * 1000, c_["b"][1] * 1000, SENDERO_K)
            w = 2 * T5.CANOA_EMBARQUE_KM + c_.get("ancho_m", 100.0) / 1000 * T5.CANOA_K * 4
            A += [np.array([ua, ub])]; B += [np.array([ub, ua])]; W += [np.array([w, w])]
            dueño[(ua, ub)] = dueño[(ub, ua)] = ("cruce:" + cid, 0.0)
        NT = N + R + len(extra_xy)
        # entradas desde el monte (cada celda, por un sendero, a sus dos nodos más cercanos) y salidas al monte
        red_ok = top.get("ok_nodo")
        if red_ok is None:
            self._nodo_cercano(top, 0, 0)
            red_ok = top.get("ok_nodo")
        if red_ok is not None and len(red_ok):
            arb = top["arbol"]
            cx = (np.arange(N) % nx + 0.5) * lado * 1000
            cy = (np.arange(N) // nx + 0.5) * lado * 1000
            kk_ = min(2, len(red_ok))
            d, q = arb.query(np.c_[cx, cy], k=kk_)
            d, q = d.reshape(N, -1), q.reshape(N, -1)
            ks = SENDERO_K * (1 + M["pendiente_factor"] * pend_c.ravel())
            for c_ in range(q.shape[1]):
                A.append(np.arange(N)); B.append(N + red_ok[q[:, c_]]); W.append(np.maximum(d[:, c_], 1.0) / 1000 * ks)
            nodo_xy = top["xy"][red_ok]
            celda_n = (np.clip(nodo_xy[:, 1] // (lado * 1000), 0, ny - 1).astype(int) * nx
                       + np.clip(nodo_xy[:, 0] // (lado * 1000), 0, nx - 1).astype(int))
            A.append(N + red_ok); B.append(celda_n); W.append(MONTE_MULT * k.ravel()[celda_n] * lado / 2)
        for q_, (x, y) in enumerate(extra_xy):            # los nodos especiales también pueden salir al monte
            c_ = int(np.clip(y // (lado * 1000), 0, ny - 1)) * nx + int(np.clip(x // (lado * 1000), 0, nx - 1))
            A += [np.array([N + R + q_, c_])]; B += [np.array([c_, N + R + q_])]
            W += [np.array([MONTE_MULT * k.ravel()[c_] * lado / 2, SENDERO_K * lado / 2])]
        A, B, W = np.concatenate([np.asarray(a, np.int64).ravel() for a in A]), \
            np.concatenate([np.asarray(b, np.int64).ravel() for b in B]), np.concatenate([np.asarray(w, float).ravel() for w in W])
        # entre los mismos dos nodos, la más barata
        orden = np.lexsort((W, B, A))
        A, B, W = A[orden], B[orden], W[orden]
        prim = np.ones(len(A), bool)
        prim[1:] = (A[1:] != A[:-1]) | (B[1:] != B[:-1])
        A, B, W = A[prim], B[prim], W[prim]
        G = coo_matrix((W, (A, B)), shape=(NT, NT)).tocsr()
        GT = G.T.tocsr()                                  # en GT, Dijkstra desde un mercado da lo que cuesta llegar a él
        self._G = GT
        self._G_ida = G
        self._NT, self._N, self._R = NT, N, R
        self._arista_tramo = dueño
        self._aristas_agua_set = agua_set
        self._extra_xy = extra_xy
        D, self.pred = dijkstra(GT, indices=fuentes, return_predecessors=True)
        tarifa = self._tarifa()
        self.km_mercado = D
        npu = len(self.puertas)
        dE = [self._dE(q) if hasattr(self, "_dE") else 0.0 for q in range(npu)]
        Dp = np.maximum(0.0, np.minimum.reduce([D[q] + dE[q] for q in range(npu)]))
        self._Dp_nodo = Dp
        self._Dm_nodo = D.min(axis=0)
        self._mer_nodo = np.argmin(D, axis=0)
        self.c_puerta = Dp[:N].reshape(ny, nx) * tarifa
        self.mercado_de = self._mer_nodo[:N].reshape(ny, nx)
        self.c_mercado = self._Dm_nodo[:N].reshape(ny, nx) * tarifa
        previos = {(m["tipo"], m["ref"]): m for m in getattr(self, "mercados", [])}
        for q, m in enumerate(mercados):
            m["c_puerta"] = float(Dp[m["nodo"]] * tarifa)
            ant = previos.get((m["tipo"], m["ref"]))
            m["p"] = dict(ant["p"]) if ant else {g: self.p_ext[g] for g in self.bienes}
            m["S"] = {g: 0.0 for g in self.bienes}
            m["D"] = {g: 0.0 for g in self.bienes}
        self.mercados = mercados
        # la entrada de cada casa a la red: el nodo donde llega su sendero (de la red, o una puerta o una plaza)
        self._ent_nodo = {}
        cand_xy, cand_id = [], []
        if top.get("ok_nodo") is not None and len(top["ok_nodo"]):
            cand_xy.append(top["xy"][top["ok_nodo"]])
            cand_id.append(N + top["ok_nodo"])
        if extra_xy:
            cand_xy.append(np.asarray(extra_xy, float))
            cand_id.append(N + R + np.arange(len(extra_xy)))
        if cand_xy:
            arbE = cKDTree(np.concatenate(cand_xy))
            idsE = np.concatenate(cand_id)
            for flat, s in getattr(self, "_send_casa", {}).items():
                pt = s[2] if len(s) > 2 else None
                if pt is None:
                    continue
                d, q = arbE.query([pt[0] * 1000, pt[1] * 1000])
                self._ent_nodo[int(flat)] = (float(s[0]) + d / 1000 * SENDERO_K, int(idsE[q]))
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                h.mercado = int(self._mercado_celda(h.casa))

    # ------------------------------------------------------------------ costo de cada casa (por su sendero)
    def _entrada(self, flat):
        return getattr(self, "_ent_nodo", {}).get(int(flat))

    def _mercado_celda(self, flat):
        i, j = divmod(int(flat), self.nx)
        c = (i // self.fc) * self.nxc + j // self.fc
        s = self._entrada(flat)
        if s is not None and s[1] < len(self._Dm_nodo) and self._Dm_nodo[s[1]] + s[0] < self._Dm_nodo[c]:
            return int(self._mer_nodo[s[1]])
        return int(self._mer_nodo[c])

    def _cmerc(self, flat):
        i, j = divmod(int(flat), self.nx)
        c = (i // self.fc) * self.nxc + j // self.fc
        base = float(self._Dm_nodo[c])
        s = self._entrada(flat)
        if s is not None and s[1] < len(self._Dm_nodo):
            base = min(base, float(self._Dm_nodo[s[1]]) + s[0])
        return base * self._tarifa()

    def _cpuerta(self, flat):
        i, j = divmod(int(flat), self.nx)
        c = (i // self.fc) * self.nxc + j // self.fc
        base = float(self._Dp_nodo[c])
        s = self._entrada(flat)
        if s is not None and s[1] < len(self._Dp_nodo):
            base = min(base, float(self._Dp_nodo[s[1]]) + s[0])
        return base * self._tarifa()

    def _origen_carga(self, flat):
        i, j = divmod(int(flat), self.nx)
        c = (i // self.fc) * self.nxc + j // self.fc
        s = self._entrada(flat)
        if s is not None and s[1] < len(self._Dm_nodo) and self._Dm_nodo[s[1]] + s[0] <= self._Dm_nodo[c]:
            return int(s[1])
        return int(c)

    def _D_desde_celda(self, c):
        """(Fase 11) Lo que cuesta llegar desde cada celda hasta la celda c: se llega al nodo de la red más cercano a c
        (y de ahí, a c, por un sendero), no saliendo de la red al monte."""
        from scipy.sparse.csgraph import dijkstra
        N = self.nyc * self.nxc
        x, y = self._cxy(int(c))
        top = self._topologia()
        v, d = self._nodo_cercano(top, x * 1000, y * 1000)
        if v is None:
            return dijkstra(self._G, indices=[int(c)])[0][:N]
        return dijkstra(self._G, indices=[N + v])[0][:N] + d / 1000 * SENDERO_K

    def _cxy_nodo(self, c):
        """(x, y) km de un nodo del grafo (celda, nodo de la red o nodo especial)."""
        N, R = self._N, self._R
        if c < N:
            return self._cxy(c)
        if c < N + R:
            x, y = self._topologia()["xy"][c - N]
        else:
            x, y = self._extra_xy[c - N - R]
        return x / 1000, y / 1000

    # ------------------------------------------------------------------ el tráfico del mes
    def _trafico_mes(self):
        """Cada mes: senderos al día; la carga de cada casa entra a la red por su sendero y viaja a su mercado (y lo de
        exportar a la puerta); cada camino suma su tráfico. Donde los senderos de un racimo de casas juntan mucha carga
        se pide una trocha; lo que quede suelto de la red pide su empalme; las trochas en obra avanzan."""
        self._red_lista()
        if not hasattr(self, "pred"):
            return
        if self._cortar_vias_en_calles():
            self._recalcular_transporte()
        n_s = self._actualizar_senderos()
        reparados = False
        for t in self._abiertos().values():
            if t.get("cortado", -1) != -1 and t["cortado"] <= self.semana:
                t["cortado"] = -1
                reparados = True
        if reparados:
            self._red_cambio()
        if n_s or reparados or not hasattr(self, "_ent_nodo"):
            self._recalcular_transporte()
        NT = self._NT
        cm, cg = np.zeros(NT), np.zeros(NT)
        quien = {}
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                c = self._origen_carga(self._sitio_carga(h))
                cm[c] += getattr(h, "carga_m", 0.0) * SEM
                cg[c] += getattr(h, "carga_g", 0.0) * SEM
                quien.setdefault(c, []).append(h.id)
        flujo = {}
        n_p = len(self.puertas)

        def caminar(c, m, kg):
            pr = self.pred[m]
            guard = 0
            while guard < 5000:
                p = pr[c]
                if p < 0:
                    break
                flujo[(int(c), int(p))] = flujo.get((int(c), int(p)), 0.0) + kg
                c = p
                guard += 1
        for c in np.nonzero(cm > 1)[0]:
            caminar(int(c), int(self._mer_nodo[c]), cm[c])
        dE = [self._dE(k) if hasattr(self, "_dE") else 0.0 for k in range(n_p)]
        carga_p = {}
        for c in np.nonzero(cg > 1)[0]:
            q = int(np.argmin([self.km_mercado[k, c] + dE[k] for k in range(n_p)]))
            carga_p[q] = carga_p.get(q, 0.0) + cg[c] / 1000
            caminar(int(c), q, cg[c])
        N = self._N
        cg_c = np.zeros(N)                                 # carga con el exterior por celda (para las salidas)
        for c in np.nonzero(cg > 1)[0]:
            if c < N:
                cg_c[c] += cg[c]
            else:
                x, y = self._cxy_nodo(int(c))
                cg_c[self._celda_g(x, y)] += cg[c]
        self._cg = cg_c
        self._carga_puerta = carga_p
        self._pares_canoa = {}
        suma, cruce_t = {}, {}
        hueco = 0.0
        canoa = 0.0
        at = self._arista_tramo
        agua = self._aristas_agua_set
        kg_agua = kg_tot = 0.0
        for (u, v), kg in flujo.items():
            kg_tot += kg
            d = at.get((u, v))
            if (u, v) in agua:
                canoa += kg / 1000
                kg_agua += kg * 6
                kg_tot += kg * 5
            elif d:
                tid, km = d
                if tid.startswith("cruce:"):
                    cruce_t[tid[6:]] = cruce_t.get(tid[6:], 0.0) + kg / 1000
                    canoa += kg / 1000
                    kg_agua += kg
                    continue
                e = suma.setdefault(tid, [0.0, 0.0])
                e[0] += kg / 1000 * km
                e[1] += km
            elif u >= N and v < N:
                hueco += kg / 1000                         # la carga sale de la red al monte: un hueco
        self.carga_hueco_t = hueco
        self.carga_canoa_t = canoa
        self.frac_agua = 0.8 * getattr(self, "frac_agua", 0.0) + 0.2 * (kg_agua / kg_tot if kg_tot > 0 else 0.0)
        for cid, c_ in getattr(self, "cruces", {}).items():
            c_["carga"] = 0.8 * c_.get("carga", 0.0) + 0.2 * cruce_t.get(cid, 0.0)
        for tid, t in self._abiertos().items():
            e = suma.get(tid)
            nuevo = (e[0] / t["largo_km"]) if e and t["largo_km"] > 0 else 0.0
            t["trafico"] = 0.8 * t.get("trafico", 0.0) + 0.2 * nuevo
        self._obras_mes()
        self._conectar_red()
        self._pedir_trochas_senderos()
        self._pueblos_unidos()

    # ------------------------------------------------------------------ trochas que nacen de los senderos
    def _pedir_trochas_senderos(self):
        """Los senderos se juntan (cada uno llega a la red o al sendero de un vecino) y forman racimos que entran a la
        red por un mismo punto. Si un racimo mueve al menos 30 t al año y sus senderos son largos, sus familias piden
        una trocha desde donde están las casas hasta ese punto de la red."""
        pend = self.trazos_pendientes = getattr(self, "trazos_pendientes", [])
        if len(pend) >= T5.MAX_PENDIENTES:
            return
        S = getattr(self, "senderos_h", {})
        urb = getattr(self, "casa_urb", {})
        raiz_de = {}

        def raiz(k):
            n, c = 0, k
            while n < 80:
                s = S.get(c)
                if s is None or s.get("via") is None or s["via"] not in S:
                    return c
                c = s["via"]
                n += 1
            return c
        racimos = {}
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0 or h.id in urb:
                continue
            s = S.get(h.id)
            if not s or s.get("kmeq") is None or not s.get("xy"):
                continue
            r = raiz(h.id)
            kg = (getattr(h, "carga_m", 0.0) + getattr(h, "carga_g", 0.0)) * SEM
            e = racimos.setdefault(r, {"kg": 0.0, "kmeq": 0.0, "x": 0.0, "y": 0.0, "fam": []})
            x, y = self._xy(self._sitio_carga(h))
            e["kg"] += kg
            e["kmeq"] += kg * float(s["kmeq"])
            e["x"] += kg * x
            e["y"] += kg * y
            e["fam"].append(h.id)
        en_obra = [t for t in self.trazados.values() if t.get("estado") == "construyendo"]
        ocupado = [(j.get("zona") or [0, 0]) for j in pend] + [t["xy"][0] for t in en_obra]
        ocupado += [[b[0], b[1]] for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana]
        for r, e in sorted(racimos.items(), key=lambda kv: -kv[1]["kg"]):
            if len(pend) >= T5.MAX_PENDIENTES:
                return
            if e["kg"] / 1000 < UMBRAL_CAMINO[1] or e["kg"] <= 0:
                continue
            if e["kmeq"] / e["kg"] < DEMANDA_KMEQ:
                continue
            x, y = e["x"] / e["kg"], e["y"] / e["kg"]
            if any(math.hypot(x - a, y - b) < 0.5 for a, b in ocupado):
                continue
            dest = self._punto_de(S.get(r), S) if S.get(r) else None
            if dest is None or math.hypot(dest[0] - x, dest[1] - y) < T5.TROCHA_MIN_KM:
                continue
            a = self._asentamiento_cerca(int(y * 1000 // self.dx) * self.nx + int(x * 1000 // self.dx), 2.0)
            pend.append({"clave": f"d{r}_{self.semana}", "tipo": "deseo", "origen": [round(x, 4), round(y, 4)],
                         "destino": [round(dest[0], 4), round(dest[1], 4)], "nivel": 1, "zona": [x, y],
                         "aporta": sorted(e["fam"]), "nombre": f"trocha de {a['nombre']}" if a else "trocha de las fincas"})
            ocupado.append([x, y])

    def _pedir_trochas(self, monte, quien):
        """(Fase 11: las trochas nacen de los senderos; ver _pedir_trochas_senderos.)"""
        return

    # ------------------------------------------------------------------ una sola red
    def _componentes(self):
        """Componentes de la red (sin el monte): {nodo: comp} y la principal (la de la primera puerta)."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        top = self._topologia()
        R = len(top["xy"])
        if R == 0:
            return None, None, top
        A = [a for a, b, m, li in top["aristas"]]
        B = [b for a, b, m, li in top["aristas"]]
        # los cruces en canoa y los puentes unen las dos orillas; los muelles por el agua también
        extra_a, extra_b = [], []
        for c_ in getattr(self, "cruces", {}).values():
            va, da = self._nodo_cercano(top, c_["a"][0] * 1000, c_["a"][1] * 1000)
            vb, db = self._nodo_cercano(top, c_["b"][0] * 1000, c_["b"][1] * 1000)
            if va is not None and vb is not None and max(da, db) <= 30.0:
                extra_a.append(va)
                extra_b.append(vb)
        G = coo_matrix((np.ones(len(A) + len(extra_a)), (A + extra_a, B + extra_b)), shape=(R, R))
        n, lab = connected_components(G, directed=False)
        p0 = self.puertas[0] if self.puertas else None
        principal = None
        if p0 is not None:
            v, _ = self._nodo_cercano(top, p0["x"] * 1000, p0["y"] * 1000)
            principal = int(lab[v]) if v is not None else None
        if principal is None:
            principal = int(np.bincount(lab).argmax())
        return lab, principal, top

    def _conectar_red(self):
        """Cada mes: cada pedazo de red que no está unido a la red principal (la de la primera puerta) pide su empalme,
        desde su punto más cercano a la principal hasta el punto de la principal más cercano a él."""
        if self._empalmes_inmediatos(TOQUE_M * 4, rondas=10):
            pass                                           # huecos de redondeo: se cierran de una
        self._empalmar_puntas()
        lab, prin, top = self._componentes()
        if lab is None:
            return
        pend = self.trazos_pendientes = getattr(self, "trazos_pendientes", [])
        en_cola = {j.get("comp") for j in pend if j.get("tipo") == "empalme"}
        en_obra = {t.get("comp") for t in self.trazados.values() if t.get("estado") == "construyendo" and t.get("tipo") == "empalme"}
        bloq = [b for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana]
        from scipy.spatial import cKDTree
        X = top["xy"]
        en_prin = np.nonzero(lab == prin)[0]
        if not len(en_prin):
            return
        arb = cKDTree(X[en_prin])
        comps = {}
        for v in range(len(X)):
            if lab[v] != prin:
                comps.setdefault(int(lab[v]), []).append(v)
        hechos = 0
        lineas_de = {}
        for a, b, m, li in top["aristas"]:
            lineas_de.setdefault(int(lab[a]), set()).add(top["lineas"][li][0])
        Sh = getattr(self, "senderos_h", {})
        for c, vs in sorted(comps.items(), key=lambda kv: -len(kv[1])):
            if hechos >= 4 or len(pend) >= T5.MAX_PENDIENTES + 4:
                break
            d, q = arb.query(X[vs])
            k = int(np.argmin(d))
            o, dst = X[vs[k]], X[en_prin[int(q[k])]]
            ckey = f"{round(o[0] / 50)}_{round(o[1] / 50)}"
            if ckey in en_cola or ckey in en_obra or any(math.hypot(o[0] / 1000 - b[0], o[1] / 1000 - b[1]) < 0.1 for b in bloq):
                continue
            mias = lineas_de.get(c, set())
            fam = [h.id for h in self.hogares.values() if h.vivo and h.casa >= 0 and Sh.get(h.id, {}).get("tid") in mias]
            pend.append({"clave": f"e{ckey}_{self.semana}", "tipo": "empalme", "comp": ckey,
                         "origen": [round(o[0] / 1000, 4), round(o[1] / 1000, 4)],
                         "destino": [round(dst[0] / 1000, 4), round(dst[1] / 1000, 4)], "nivel": 1,
                         "zona": [o[0] / 1000, o[1] / 1000], "aporta": fam, "nombre": "empalme",
                         "ignorar": sorted(mias)})
            hechos += 1

    def _puntas_sueltas(self, top=None):
        """Puntas de camino que no tocan nada y debían empalmar: la llegada de cada camino (su último punto) y las dos
        de un empalme o un puente. No cuentan el arranque de una trocha (donde están las casas), las que llegan a una
        puerta, a un muelle, a una mina o a un cruce en canoa, ni las del borde del mapa. [(clave, extremo, x, y) m]."""
        top = top or self._topologia()
        deg = {}
        for a, b, m, li in top["aristas"]:
            deg[a] = deg.get(a, 0) + 1
            deg[b] = deg.get(b, 0) + 1
        fijos = [(q["x"] * 1000, q["y"] * 1000, 60.0) for q in self.puertas]
        for c_ in getattr(self, "cruces", {}).values():
            fijos += [(c_["a"][0] * 1000, c_["a"][1] * 1000, 15.0), (c_["b"][0] * 1000, c_["b"][1] * 1000, 15.0)]
        for k_, o in (self._sitios_obras().items() if hasattr(self, "_sitios_obras") else []):
            i, j = divmod(int(o), self.nx)
            fijos.append(((j + 0.5) * self.dx, (i + 0.5) * self.dx, 60.0))
        W, H = self.nx * self.dx, self.ny * self.dx
        out = []
        for k, (a, b) in top["ext"].items():
            t = self.trazados.get(k)
            if t is None or t.get("tren") or t.get("acceso") or t.get("estado", "abierto") != "abierto":
                continue
            ambos = t.get("tipo") in ("empalme", "puente")
            for e, v in ((0, a), (-1, b)):
                if e == 0 and not ambos:
                    continue
                if deg.get(v, 0) != 1:
                    continue
                x, y = top["xy"][v]
                if min(x, y, W - x, H - y) < 120:
                    continue
                if any(math.hypot(x - fx, y - fy) < r for fx, fy, r in fijos):
                    continue
                out.append((k, e, float(x), float(y)))
        return out

    def _empalmar_puntas(self, max_jobs=2):
        """Cada punta suelta se une a la red: si queda a unos metros, de una; si no, se pide su empalme al trazador."""
        from scipy.spatial import cKDTree
        top = self._topologia()
        sueltas = self._puntas_sueltas(top)
        if not sueltas:
            return 0
        pend = self.trazos_pendientes = getattr(self, "trazos_pendientes", [])
        bloq = [b for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana]
        en_cola = {j.get("comp") for j in pend}
        hechos = 0
        for k, e, x, y in sueltas:
            if hechos >= max_jobs or len(pend) >= T5.MAX_PENDIENTES + 3:
                break
            ckey = f"p{round(x / 50)}_{round(y / 50)}"
            if ckey in en_cola or any(math.hypot(x / 1000 - b[0], y / 1000 - b[1]) < 0.1 for b in bloq):
                continue
            # el punto de red más cercano que no sea del mismo camino
            otros = [li for li, L in enumerate(top["lineas"]) if L[0] != k and L[1] != "tren"]
            mejor = None
            for li in otros:
                Q = top["lineas"][li][2]
                if len(Q) < 2:
                    continue
                tt, d, X = _proy(x, y, Q[:-1], Q[1:])
                m = int(np.argmin(d))
                if mejor is None or d[m] < mejor[0]:
                    mejor = (float(d[m]), X[m])
            if mejor is None:
                continue
            d, q = mejor
            if d <= TOQUE_M * 4:
                xy = _km(np.array([[x, y], q]))
                if xy[0] != xy[1]:
                    self._insertar_punto(q)
                    t = self._tramo_de(xy, 1, "empalme", "empalme", ruta=self._ruta_de_eje(xy, None))
                    self.trazados[self._nuevo_id()] = t
                    self._red_cambio(xy)
                    hechos += 1
                continue
            pend.append({"clave": f"e{ckey}_{self.semana}", "tipo": "empalme", "comp": ckey,
                         "origen": [round(x / 1000, 4), round(y / 1000, 4)], "destino": [round(q[0] / 1000, 4), round(q[1] / 1000, 4)],
                         "nivel": 1, "zona": [x / 1000, y / 1000], "aporta": [], "nombre": "empalme", "ignorar": [k]})
            hechos += 1
        if hechos:
            self._recalcular_transporte()
        return hechos

    # ------------------------------------------------------------------ cortar en la intersección exacta
    def _recortar_trocha(self, xy, ignorar=(), corto_ok=False):
        """Corta el eje de una trocha nueva en el primer punto donde toca la red (un camino abierto o en obra, o una
        calle): ahí termina, exactamente sobre el otro camino, que gana ese punto. También se corta antes de agua ancha
        de más de 60 m (ese paso se hace en canoa). Devuelve (eje, motivo); con 'agua', el eje sigue en
        self._resto_agua (la otra orilla y lo que sigue)."""
        self._resto_agua = None
        Q = np.asarray(xy, float) * 1000.0
        if len(Q) < 2 or _largo(Q) < 1.0:
            return None, None
        X, s, kseg, L = _denso(Q, max(self.dx / 2, 5.0))
        corte, motivo, snap, snap_de = len(X) - 1, None, None, None
        ii = np.clip((X[:, 1] / self.dx).astype(int), 0, self.ny - 1)
        jj = np.clip((X[:, 0] / self.dx).astype(int), 0, self.nx - 1)
        dov, Wn = self._orilla_vis()
        moja = (dov[ii, jj] < 0.5) & (Wn[ii, jj] >= T5.RIO_VADO_M)
        q = 0
        while q < len(moja):
            if moja[q]:
                r = q
                while r + 1 < len(moja) and moja[r + 1]:
                    r += 1
                if s[r] - s[q] > T5.CRUCE_MAX_M:
                    corte, motivo = max(0, q - 1), "agua"
                    sale = r + 1 if r + 1 < len(X) else None
                    self._resto_agua = (s[max(0, q - 1)], s[sale] if sale is not None else None, s[r] - s[q])
                    break
                q = r + 1
            else:
                q += 1
        # el primer toque con la red (sin contar lo que se ignora, ni el punto de partida)
        lin = [(k, tp, Qk, info) for k, tp, Qk, info in self._lineas_red(con_obra=True) if tp != "tren" and k not in ignorar]
        segs = []
        for k, tp, Qk, info in lin:
            for a in range(len(Qk) - 1):
                segs.append((Qk[a, 0], Qk[a, 1], Qk[a + 1, 0], Qk[a + 1, 1]))
        toque = None
        if segs:
            SG = np.asarray(segs, float)
            from scipy.spatial import cKDTree
            mid = (SG[:, :2] + SG[:, 2:]) / 2
            semi = np.hypot(SG[:, 2] - SG[:, 0], SG[:, 3] - SG[:, 1]) / 2
            arb = cKDTree(mid)
            rmax = float(semi.max()) + TOQUE_M
            inicio = 0
            # si arranca sobre la red (un empalme o una salida), el primer tramo que ya está pegado no cuenta
            while inicio < len(X):
                cand = arb.query_ball_point(X[inicio], rmax)
                if not cand:
                    break
                C = SG[cand]
                _, d, _ = _proy(X[inicio, 0], X[inicio, 1], C[:, :2], C[:, 2:])
                if d.min() > TOQUE_M:
                    break
                inicio += 1
            for q in range(max(1, inicio), corte + 1):
                cand = arb.query_ball_point(X[q], rmax)
                if not cand:
                    continue
                C = SG[cand]
                t, d, P = _proy(X[q, 0], X[q, 1], C[:, :2], C[:, 2:])
                m = int(np.argmin(d))
                if d[m] <= TOQUE_M:
                    toque = (q, P[m])
                    break
        if toque is not None and (motivo != "agua" or toque[0] <= corte):
            corte, motivo, snap = toque[0], "empalme", toque[1]
            self._resto_agua = None
        if s[corte] < T5.TROCHA_MIN_KM * 1000 and motivo != "agua":
            if corto_ok and motivo == "empalme" and s[corte] >= 1.0:
                pass                                       # un empalme corto sí: une dos pedazos de red
            else:
                return None, motivo
        eje = np.vstack([_cortar_en(Q, s[corte], L)] + ([snap[None, :]] if snap is not None else []))
        out = _km(eje)
        limpio = [out[0]] + [p for a, p in zip(out[:-1], out[1:]) if p != a]
        if motivo == "empalme" and snap is not None:
            self._insertar_punto(snap)
        return (limpio if len(limpio) >= 2 else None), motivo

    def _insertar_punto(self, P):
        """El camino que pasa por el punto P (m) gana ese vértice (así el empalme queda en su eje, exacto)."""
        mejor = None
        for k, t in self.trazados.items():
            if not t.get("xy") or len(t["xy"]) < 2 or t.get("tren"):
                continue
            Q = np.asarray(t["xy"], float) * 1000
            tt, d, X = _proy(P[0], P[1], Q[:-1], Q[1:])
            m = int(np.argmin(d))
            if d[m] < 0.5 and (mejor is None or d[m] < mejor[0]):
                mejor = (d[m], k, m, tt[m])
        if mejor is None:
            return
        _, k, m, tt = mejor
        t = self.trazados[k]
        pk = [round(float(P[0]) / 1000, 4), round(float(P[1]) / 1000, 4)]
        if pk in t["xy"]:
            return
        if 0 < tt < 1:
            t["xy"].insert(m + 1, pk)
        elif tt <= 0:
            t["xy"][m] = pk
        else:
            t["xy"][m + 1] = pk

    def _soldar_puntas(self, tid):
        """(Fase 11) Las puntas ya llegan exactas al camino que tocan; solo se pegan las que quedaron a menos de un
        paso del trazador (8 m), por redondeo."""
        t = self.trazados.get(tid)
        if not t or not t.get("xy") or len(t["xy"]) < 2:
            return
        lin = [(k, tp, Q) for k, tp, Q, info in self._lineas_red(con_obra=True) if k != tid and tp != "tren"]
        if not lin:
            return
        cambiado = False
        for e in (0, -1):
            p = np.asarray(t["xy"][e], float) * 1000
            mejor = None
            for k, tp, Q in lin:
                tt, d, X = _proy(p[0], p[1], Q[:-1], Q[1:])
                m = int(np.argmin(d))
                if 0.05 < d[m] <= TOQUE_M and (mejor is None or d[m] < mejor[0]):
                    mejor = (d[m], X[m])
            if mejor:
                pk = [round(float(mejor[1][0]) / 1000, 4), round(float(mejor[1][1]) / 1000, 4)]
                if e == 0:
                    t["xy"].insert(0, pk)
                else:
                    t["xy"].append(pk)
                self._insertar_punto(mejor[1])
                cambiado = True
        if cambiado:
            t["aristas"], largo, subida = self._aristas_de(t["xy"])
            t["largo_km"] = round(largo, 3)
            t["pend"] = round(subida / max(largo * 1000, 1.0), 4)
            t["ruta"] = self._ruta_de_eje(t["xy"], t.get("ruta"))
            if t.get("estado", "abierto") == "abierto":
                self._red_cambio()
                self._recalcular_transporte()

    # ------------------------------------------------------------------ paralelos
    def _indice_paralelos(self):
        """Puntos cada 20 m de los caminos (sin tren ni calles), con su dirección y su camino."""
        from scipy.spatial import cKDTree
        lin = [(k, Qk, info) for k, tp, Qk, info in self._lineas_red() if tp == "via"]
        if not lin:
            return None
        pts, dirs, own, claves = [], [], [], []
        for n, (k, Qk, info) in enumerate(lin):
            X = _denso(Qk, 20.0)[0]
            D = np.gradient(X, axis=0) if len(X) > 1 else np.zeros_like(X)
            D /= np.maximum(np.hypot(D[:, 0], D[:, 1]), 1e-9)[:, None]
            pts.append(X); dirs.append(D); own.append(np.full(len(X), n)); claves.append(k)
        P = np.concatenate(pts)
        return {"P": P, "D": np.concatenate(dirs), "own": np.concatenate(own), "claves": claves, "arbol": cKDTree(P)}

    def _paralelo_con(self, Q, excluir=(), indice=None):
        """Metros del eje Q (m) que corren a menos de PARALELO_M de otro camino, en la misma dirección y sin agua
        ancha ni una loma de por medio. {clave del otro: metros}."""
        ind = indice or self._indice_paralelos()
        if ind is None or _largo(Q) < PARALELO_MIN_M:
            return {}
        fuera = np.array([k in excluir for k in ind["claves"]], bool)
        X = _denso(Q, 20.0)[0]
        DX = np.gradient(X, axis=0)
        DX /= np.maximum(np.hypot(DX[:, 0], DX[:, 1]), 1e-9)[:, None]
        dov, Wv = self._orilla_vis()
        out = {}
        for q, cand in enumerate(ind["arbol"].query_ball_point(X, PARALELO_M)):
            if not cand:
                continue
            cand = np.asarray(cand)
            cand = cand[~fuera[ind["own"][cand]]]
            if not len(cand):
                continue
            d = np.hypot(*(ind["P"][cand] - X[q]).T)
            dot = np.abs(ind["D"][cand] @ DX[q])
            ok = (dot >= 0.8) & (d >= TOQUE_M)
            if not ok.any():
                continue
            cand, d = cand[ok], d[ok]
            for n in np.unique(ind["own"][cand]):
                sel = ind["own"][cand] == n
                i = int(cand[sel][np.argmin(d[sel])])
                xs = np.linspace(X[q, 0], ind["P"][i, 0], 6)
                ys = np.linspace(X[q, 1], ind["P"][i, 1], 6)
                ii = np.clip((ys / self.dx).astype(int), 0, self.ny - 1)
                jj = np.clip((xs / self.dx).astype(int), 0, self.nx - 1)
                if ((dov[ii, jj] < 0) & (Wv[ii, jj] >= T5.RIO_VADO_M)).any():
                    continue
                z = self.z[ii, jj].astype(float)
                if z[1:-1].max() > max(z[0], z[-1]) + 25:
                    continue
                k = ind["claves"][int(n)]
                out[k] = out.get(k, 0.0) + 20.0
        return out

    def _exterminar_paralelos(self):
        """Entre dos caminos que corren en paralelo por más de PARALELO_MIN_M, se queda el mejor (más nivel, o más
        tráfico): del otro se quita el tramo paralelo (si es más de la mitad, el camino entero). Lo que quede suelto lo
        reconecta la red el mes siguiente."""
        ab = {k: t for k, t in self._abiertos().items() if not t.get("tren") and not t.get("acceso")}
        quitar, recortar = set(), {}
        orden = sorted(ab.items(), key=lambda kv: (kv[1]["nivel"], kv[1].get("trafico", 0.0)))
        ind = self._indice_paralelos()
        for k, t in orden:
            if k in quitar:
                continue
            Q = np.asarray(t["xy"], float) * 1000
            par = self._paralelo_con(Q, excluir={k} | quitar, indice=ind)
            mejores = {k2: m for k2, m in par.items() if m >= PARALELO_MIN_M and
                       (ab.get(k2, {}).get("nivel", 0), ab.get(k2, {}).get("trafico", 0.0)) >= (t["nivel"], t.get("trafico", 0.0))}
            if not mejores:
                continue
            L = _largo(Q)
            if sum(mejores.values()) >= 0.5 * L:
                quitar.add(k)
            else:
                recortar[k] = set(mejores)
        n = 0
        for k in quitar:
            del self.trazados[k]
            n += 1
        for k, otros in recortar.items():
            n += self._quitar_tramo_paralelo(k, otros)
        if n:
            self._red_cambio()
            self._recalcular_transporte()
        return n

    def _quitar_tramo_paralelo(self, k, otros):
        """Quita del camino k el tramo que corre junto a los caminos 'otros' (deja los pedazos de las puntas)."""
        from scipy.spatial import cKDTree
        t = self.trazados.get(k)
        if not t:
            return 0
        pts = [np.asarray(self.trazados[o]["xy"], float) * 1000 for o in otros if o in self.trazados]
        if not pts:
            return 0
        P = np.concatenate([_denso(p, 20.0)[0] for p in pts])
        Q = np.asarray(t["xy"], float) * 1000
        X, s, kseg, L = _denso(Q, 20.0)
        d = cKDTree(P).query(X)[0]
        cerca = d < PARALELO_M
        if not cerca.any():
            return 0
        q0, q1 = int(np.argmax(cerca)), len(cerca) - 1 - int(np.argmax(cerca[::-1]))
        piezas = []
        if s[q0] > T5.TROCHA_MIN_KM * 1000:
            piezas.append(_cortar_en(Q, s[q0], L))
        if L[-1] - s[q1] > T5.TROCHA_MIN_KM * 1000:
            piezas.append(_desde(Q, s[q1], L))
        del self.trazados[k]
        for pz in piezas:
            nt = dict(t)
            nt["xy"] = _km(pz)
            nt["aristas"], largo, subida = self._aristas_de(nt["xy"])
            nt["largo_km"] = round(largo, 3)
            nt["pend"] = round(subida / max(largo * 1000, 1.0), 4)
            nt["ruta"] = self._ruta_de_eje(nt["xy"], None)
            self.trazados[self._nuevo_id()] = nt
        return 1

    # ------------------------------------------------------------------ los caminos terminan en las calles
    def _cortar_vias_en_calles(self):
        """Un camino que entra a un pueblo termina en la primera calle que cruza (y uno que lo atraviesa queda en dos
        pedazos, uno a cada lado): adentro, la red son las calles. Antes solo se dejaba de dibujar."""
        if not any(pl.get("zona_urb") for pl in getattr(self, "planes", {}).values()):
            return 0
        calles = []
        for aid, pl in self.planes.items():
            for c_ in pl.get("calles", []):
                calles.append((c_[0] * 1000, c_[1] * 1000, c_[2] * 1000, c_[3] * 1000))
        if not calles:
            return 0
        C = np.asarray(calles, float)
        n_mod = 0
        for k in list(self.trazados):
            t = self.trazados[k]
            if t.get("tren") or not t.get("xy") or len(t["xy"]) < 2 or t.get("estado", "abierto") != "abierto":
                continue
            Q = np.asarray(t["xy"], float) * 1000
            X, s, kseg, L = _denso(Q, 5.0)
            dentro = self._en_casco(X[:, 0], X[:, 1])
            # un puente o un túnel siempre queda entero
            for e in (t.get("ruta") or {}).get("estructuras", []):
                dentro &= ~((s >= e["d0_km"] * 1000 - 12) & (s <= e["d1_km"] * 1000 + 12))
            if not dentro.any():
                continue
            # los cruces del camino con las calles, por su distancia a lo largo
            cruces = []
            for q in range(len(Q) - 1):
                a, b = Q[q], Q[q + 1]
                cerca = np.nonzero((np.minimum(C[:, 0], C[:, 2]) <= max(a[0], b[0]) + 1) & (np.maximum(C[:, 0], C[:, 2]) >= min(a[0], b[0]) - 1)
                                   & (np.minimum(C[:, 1], C[:, 3]) <= max(a[1], b[1]) + 1) & (np.maximum(C[:, 1], C[:, 3]) >= min(a[1], b[1]) - 1))[0]
                for n in cerca:
                    r = _cruce_segs(a, b, C[n, :2], C[n, 2:])
                    if r is not None:
                        cruces.append(L[q] + r[1] * (L[q + 1] - L[q]))
                    else:                                   # una punta de calle sobre el camino (o la del camino en la calle)
                        for P in (C[n, :2], C[n, 2:]):
                            tt, d, X_ = _proy(P[0], P[1], a[None, :], b[None, :])
                            if d[0] < EPS_RED_M:
                                cruces.append(L[q] + tt[0] * (L[q + 1] - L[q]))
            cruces = np.sort(np.asarray(cruces, float))
            # los tramos de afuera, cada uno hasta su primera (o última) calle
            piezas = []
            q = 0
            while q < len(X):
                if dentro[q]:
                    q += 1
                    continue
                r = q
                while r + 1 < len(X) and not dentro[r + 1]:
                    r += 1
                s0, s1 = s[q], s[r]
                if q > 0:                                   # viene de adentro: arranca en la última calle antes de salir
                    antes = cruces[(cruces <= s0 + 1) & (cruces >= s0 - 400)]
                    s0 = float(antes.max()) if len(antes) else s0
                pegar0 = pegar1 = None
                if r < len(X) - 1:                          # entra: termina en la primera calle
                    desp = cruces[(cruces >= s1 - 1) & (cruces <= s1 + 400)]
                    if len(desp):
                        s1 = float(desp.min())
                    else:                                   # sin cruce: la punta se lleva a la calle más cercana
                        pegar1 = self._calle_mas_cercana(C, X[r])
                if q > 0 and not len(cruces[(cruces <= s[q] + 1) & (cruces >= s[q] - 400)]):
                    pegar0 = self._calle_mas_cercana(C, X[q])
                if s1 - s0 >= 15.0:
                    piezas.append((s0, s1, pegar0, pegar1))
                q = r + 1
            if len(piezas) == 1 and piezas[0][0] <= 0.5 and piezas[0][1] >= L[-1] - 0.5:
                continue
            n_mod += 1
            base = dict(t)
            del self.trazados[k]
            for n_, (s0, s1, pg0, pg1) in enumerate(piezas):
                pz = _desde(_cortar_en(Q, s1, L), s0) if s0 > 0 else _cortar_en(Q, s1, L)
                if pg0 is not None:
                    pz = np.vstack([pg0[None, :], pz])
                if pg1 is not None:
                    pz = np.vstack([pz, pg1[None, :]])
                nt = dict(base)
                nt["xy"] = _km(pz)
                nt["aristas"], largo, subida = self._aristas_de(nt["xy"])
                nt["largo_km"] = round(largo, 3)
                nt["pend"] = round(subida / max(largo * 1000, 1.0), 4)
                nt["ruta"] = self._ruta_de_eje(nt["xy"], base.get("ruta"), s0 / 1000)
                self.trazados[k if n_ == 0 else self._nuevo_id()] = nt
        if n_mod:
            self._red_cambio()
            if hasattr(self, "_rehacer_mascaras_vias"):
                self._rehacer_mascaras_vias()
        return n_mod

    @staticmethod
    def _calle_mas_cercana(C, P, rmax=60.0):
        """El punto de las calles C (n, 4 m) más cercano a P, si está a menos de rmax; si no, None."""
        t, d, X = _proy(P[0], P[1], C[:, :2], C[:, 2:])
        m = int(np.argmin(d))
        return X[m] if d[m] <= rmax else None

    def _empalmes_inmediatos(self, max_m=300.0, rondas=60):
        """Une de una vez los pedazos de red que quedan a menos de max_m de otro (en línea recta, sin agua ancha de por
        medio): un empalme derecho que sigue el terreno. Para las partidas de antes (y los huecos de redondeo)."""
        from scipy.spatial import cKDTree
        n = 0
        dov, Wv = self._orilla_vis()
        malos = set()
        for _ in range(rondas):
            lab, prin, top = self._componentes()
            if lab is None or len(set(lab.tolist())) <= 1:
                break
            X = top["xy"]
            arb = cKDTree(X)
            mejor = None
            for c in set(lab.tolist()):
                vs = np.nonzero(lab == c)[0]
                otros = np.nonzero(lab != c)[0]
                if not len(otros):
                    continue
                d, q = cKDTree(X[otros]).query(X[vs])
                for k_ in np.argsort(d)[:6]:
                    a, b = int(vs[k_]), int(otros[int(q[k_])])
                    if (a, b) in malos or d[k_] > max_m:
                        continue
                    xs = np.linspace(X[a, 0], X[b, 0], 20)
                    ys = np.linspace(X[a, 1], X[b, 1], 20)
                    ii = np.clip((ys / self.dx).astype(int), 0, self.ny - 1)
                    jj = np.clip((xs / self.dx).astype(int), 0, self.nx - 1)
                    if d[k_] > 2.5 * self.dx and ((dov[ii, jj] < 0) & (Wv[ii, jj] >= T5.RIO_VADO_M)).any():
                        malos.add((a, b))                  # (un hueco de unos metros se cierra aunque sea en la orilla)
                        continue
                    if mejor is None or d[k_] < mejor[0]:
                        mejor = (float(d[k_]), a, b)
                    break
            if mejor is None:
                break
            d, a, b = mejor
            xy = _km(X[[a, b]])
            if xy[0] == xy[1]:
                malos.add((a, b))
                continue
            self._insertar_punto(X[a])
            self._insertar_punto(X[b])
            t = self._tramo_de(xy, 1, "empalme", "empalme", ruta=self._ruta_de_eje(xy, None))
            self.trazados[self._nuevo_id()] = t
            self._red_cambio(xy)
            n += 1
        if n:
            self._recalcular_transporte()
        return n

    # ------------------------------------------------------------------ cruces en canoa y puentes
    def _nuevo_cruce(self, a, b, ancho_m, tids=()):
        """Un cruce en canoa entre las orillas a y b (km): un embarcadero en cada una."""
        self.cruces = getattr(self, "cruces", {})
        for c_ in self.cruces.values():
            if math.hypot(c_["a"][0] - a[0], c_["a"][1] - a[1]) < 0.03 and math.hypot(c_["b"][0] - b[0], c_["b"][1] - b[1]) < 0.03:
                return None
        self.sig_cruce = getattr(self, "sig_cruce", 0) + 1
        cid = f"c{self.sig_cruce}"
        self.cruces[cid] = {"a": [round(a[0], 4), round(a[1], 4)], "b": [round(b[0], 4), round(b[1], 4)],
                            "ancho_m": round(float(ancho_m), 1), "estado": "canoa", "semana": self.semana, "carga": 0.0,
                            "tids": list(tids)}
        return cid

    def _puentes_de_cruces(self):
        """Cada año: un cruce en canoa se vuelve puente si uno de sus caminos ya es carreteable o carretera, o si pasan
        más de CARGA_PUENTE_T al año. Lo paga el municipio (si no le alcanza, se endeuda si el puente se paga en menos
        de 4 años con lo que se ahorra la carga)."""
        M = self.municipio
        if not M:
            return
        top = self._topologia()
        for cid, c_ in list(getattr(self, "cruces", {}).items()):
            if c_.get("estado") != "canoa":
                continue
            niv = 0
            for e in ("a", "b"):
                v, d = self._nodo_cercano(top, c_[e][0] * 1000, c_[e][1] * 1000)
                if v is None or d > 30:
                    continue
                for kk in top["toca"].get(v, ()):
                    t = self.trazados.get(kk)
                    if t:
                        niv = max(niv, t["nivel"])
            if niv < 3 and c_.get("carga", 0.0) < CARGA_PUENTE_T:
                continue
            nivel = max(2, niv)
            costo = PUENTE_COSTO_M.get(nivel, 8.0) * c_["ancho_m"] * 1.3
            ahorro = c_.get("carga", 0.0) * 1000 * (2 * T5.CANOA_EMBARQUE_KM) * self._tarifa()
            disp = M["tesoro"] - 200
            if costo > disp:
                if niv < 3 and ahorro * 4 < costo:
                    continue
                if hasattr(self, "_prestamo_muni"):
                    self._prestamo_muni(costo - max(0.0, disp))
            M["tesoro"] -= costo
            M["gasto_anio"] = M.get("gasto_anio", 0.0) + costo
            self._sumar("gasto_municipal", costo)
            self.pool_materiales += 0.3 * costo
            xy = [list(c_["a"]), list(c_["b"])]
            r = self._ruta_de_eje(xy, None, ancho_m=float(T5.VIA_DE_NIVEL[nivel]["ancho_m"]) if hasattr(T5, "VIA_DE_NIVEL") else 6.0)
            t = self._tramo_de(xy, nivel, f"puente {NIVELES_CAMINO[nivel]}", "puente", ruta=r)
            nid = self._nuevo_id()
            self.trazados[nid] = t
            c_["estado"] = "puente"
            c_["puente"] = nid
            self._red_cambio(xy)
            self._recalcular_transporte()
            x, y = (c_["a"][0] + c_["b"][0]) / 2, (c_["a"][1] + c_["b"][1]) / 2
            self._noticia("caminos", f"El municipio hace un puente de {c_['ancho_m']:.0f} m donde se cruzaba en canoa "
                                     f"(${_miles(costo)}): el camino sigue de orilla a orilla.", x, y)

    def cruces_vista(self):
        """Los cruces en canoa (para el mapa y el 3D): [[x0, y0], [x1, y1]] km."""
        return [[c_["a"], c_["b"]] for c_ in getattr(self, "cruces", {}).values() if c_.get("estado") == "canoa"]

    # ------------------------------------------------------------------ guardar un trazado (con la red nueva)
    def guardar_trazado(self, job, ruta):
        tipo = job.get("tipo", "pueblo")
        if tipo in ("tren", "acceso"):
            return super().guardar_trazado(job, ruta)
        self._red_lista()
        self.trazos_pendientes = [j for j in getattr(self, "trazos_pendientes", []) if j["clave"] != job["clave"]]
        xy = (ruta or {}).get("xy_km")
        if not xy:
            xy = self._suavizar_escalera(self._ruta_rejilla(job["origen"], job["destino"]))
            ruta = None
        if not xy or len(xy) < 2:
            return
        paso = max(1, len(xy) // 400)
        xy = xy[::paso] + ([xy[-1]] if (len(xy) - 1) % paso else [])
        if tipo != "salida":
            xy[-1] = list(job["destino"])                   # el destino es un punto de la red: se llega exacto
        r = {k: ruta[k] for k in ("xy_km", "perfil", "estructuras", "puentes_km", "alcantarillas_km", "largo_km") if k in ruta} if ruta else None
        if tipo == "mejora":
            return self._guardar_mejora(job, xy, r)
        xy0 = xy
        xy, motivo = self._recortar_trocha(xy, ignorar=set(job.get("ignorar", [])) | ({job["reemplaza"]} if job.get("reemplaza") else set()),
                                           corto_ok=(tipo == "empalme"))
        resto = self._resto_agua
        if xy is None and tipo == "salida" and motivo == "agua":
            xy = xy0
            resto = None
        if xy is None:
            x0, y0 = job["origen"]
            self._fallo(tipo, f"recorte:{motivo}")
            self.red_bloqueo = [b for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana] + [[x0, y0, self.semana + SEM]]
            return
        Q = np.asarray(xy, float)
        L = float(np.hypot(np.diff(Q[:, 0]), np.diff(Q[:, 1])).sum())
        recta = math.hypot(xy[-1][0] - xy[0][0], xy[-1][1] - xy[0][1])
        if tipo in ("deseo", "pueblo") and L > max(3.0 * recta, recta + 1.5):
            self._fallo(tipo, "vuelta")
            self.red_bloqueo = [b for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana] + [[xy[0][0], xy[0][1], self.semana + SEM]]
            return
        # un empalme que el buscador llevó al lado de otro camino: mejor derecho, de punta a punta
        if tipo == "empalme" and len(xy) > 2:
            par = self._paralelo_con(Q * 1000, excluir=set(job.get("ignorar", [])))
            if any(m >= PARALELO_MIN_M for m in par.values()):
                xy = [xy[0], list(job["destino"])]
                Q = np.asarray(xy, float)
                r = None
        # no se abre un camino que correría al lado de otro
        if tipo in ("deseo", "pueblo", "fomento"):
            par = self._paralelo_con(Q * 1000)
            if any(m >= PARALELO_MIN_M for m in par.values()):
                self._fallo(tipo, "paralelo")
                self.red_bloqueo = [b for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana] + [[xy[0][0], xy[0][1], self.semana + SEM]]
                return
        r = self._ruta_de_eje(xy, r)
        nid = self._abrir_segun_tipo(job, tipo, xy, r)
        # llegó al agua ancha: embarcadero aquí y en la otra orilla, y el resto del camino desde allá
        if motivo == "agua" and resto is not None and resto[1] is not None and resto[2] <= CRUCE_MAX_M:
            Q0 = np.asarray(xy0, float) * 1000
            L0 = np.r_[0.0, np.cumsum(np.hypot(*np.diff(Q0, axis=0).T))]
            B = _desde(Q0, resto[1], L0)
            a, b = xy[-1], _km(B[:1])[0]
            cid = self._nuevo_cruce(a, b, resto[2], tids=[nid] if nid else [])
            if cid and len(B) >= 2 and _largo(B) > 1.0:
                resto_xy = _km(B)
                y2, mot2 = self._recortar_trocha(resto_xy)
                if y2 is not None:
                    j2 = dict(job, clave=job["clave"] + "b", origen=resto_xy[0])
                    self._abrir_segun_tipo(j2, tipo, y2, self._ruta_de_eje(y2, None))
            x, y = a
            self._noticia("caminos", f"La {job.get('nombre') or 'trocha'} llega al agua: se cruza en canoa "
                                     f"({resto[2]:.0f} m), con un embarcadero en cada orilla.", x, y)
            self._red_cambio(xy)
            self._recalcular_transporte()

    def _fallo(self, tipo, motivo):
        """Cuenta por qué no se abrió un camino pedido (para revisar la red)."""
        f = self.red_fallos = getattr(self, "red_fallos", {})
        k = f"{tipo}:{motivo}"
        f[k] = f.get(k, 0) + 1

    def _abrir_segun_tipo(self, job, tipo, xy, r):
        if tipo == "salida":
            self._abrir_camino_salida(job, xy, r)
            return None
        if tipo == "fomento":
            self._abrir_fomento(job, xy, r)
            return None
        t = self._tramo_de(xy, int(job.get("nivel", 1)), job.get("nombre"), tipo, ruta=r, estado="construyendo")
        t["aporta"] = list(job.get("aporta", []))
        if job.get("comp"):
            t["comp"] = job["comp"]
        t["jornales_rest"] = t["largo_km"] * T5.JORNALES_KM_TROCHA * (1 + 4 * t["pend"])
        t["jornales_tot"] = t["jornales_rest"]
        if not t["aporta"]:                                # un empalme sin familias que lo usen: lo abren los vecinos de una
            t["estado"] = "abierto"
        nid = self._nuevo_id()
        self.trazados[nid] = t
        self._soldar_puntas(nid)
        if t["estado"] == "abierto":
            self._red_cambio(xy)
            self._recalcular_transporte()
        x, y = xy[0]
        if t["aporta"] and tipo != "empalme":
            self._noticia("caminos", f"Las familias de {job.get('nombre', 'la zona').replace('trocha de ', '')} empiezan a abrir una trocha "
                                     f"de {_miles(t['largo_km'], 1)} km: les tomará unos {_miles(t['jornales_tot'], 0)} jornales.", x, y)
        elif tipo == "empalme" and t["largo_km"] > 0.05:
            self._noticia("caminos", f"Se abre un empalme de {_miles(t['largo_km'] * 1000, 0)} m: un pedazo de red que estaba "
                                     f"suelto queda unido a la red principal.", x, y)
        return nid

    # ------------------------------------------------------------------ mejoras
    def _colgados_de(self, tid):
        """Los caminos que tienen una punta sobre el camino tid (empalmes en T): [(clave, extremo)]."""
        t = self.trazados.get(tid)
        if not t:
            return []
        Q = np.asarray(t["xy"], float) * 1000
        out = []
        for k, v in self.trazados.items():
            if k == tid or not v.get("xy") or len(v["xy"]) < 2 or v.get("tren"):
                continue
            for e in (0, -1):
                p = np.asarray(v["xy"][e], float) * 1000
                tt, d, X = _proy(p[0], p[1], Q[:-1], Q[1:])
                if d.min() <= EPS_RED_M * 2:
                    out.append((k, e))
        return out

    def _guardar_mejora(self, job, xy, r):
        """La mejora reemplaza al camino viejo (siempre: no queda de atajo) y los caminos que colgaban del viejo se
        reconectan al nuevo."""
        viejo = self.trazados.get(job.get("reemplaza"))
        if viejo is None:
            return                                         # el camino ya no está (otra mejora o el monte): no se hace
        if r is None or not (r.get("perfil") or {}).get("z_terreno"):
            r = self._ruta_de_eje(xy, r)
        colgados = self._colgados_de(job.get("reemplaza")) if viejo is not None else []
        nuevo = self._tramo_de(xy, job["nivel"], job.get("nombre"), viejo.get("tipo", "pueblo") if viejo else "pueblo", ruta=r)
        nuevo["trafico"] = viejo["trafico"] if viejo else 0.0
        nuevo["traf_hist"] = list(viejo.get("traf_hist", [])) if viejo else []
        nid = self._nuevo_id()
        self.trazados.pop(job["reemplaza"], None)
        self.trazados[nid] = nuevo
        self._soldar_puntas(nid)
        Qn = np.asarray(nuevo["xy"], float) * 1000
        for k, e in colgados:
            v = self.trazados.get(k)
            if v is None:
                continue
            p = np.asarray(v["xy"][e], float) * 1000
            tt, d, X = _proy(p[0], p[1], Qn[:-1], Qn[1:])
            m = int(np.argmin(d))
            if d[m] <= EPS_RED_M:
                continue
            q = X[m]
            linea = np.array([p, q])
            ii = np.clip((np.linspace(p[1], q[1], 12) / self.dx).astype(int), 0, self.ny - 1)
            jj = np.clip((np.linspace(p[0], q[0], 12) / self.dx).astype(int), 0, self.nx - 1)
            dov, Wv = self._orilla_vis()
            if d[m] <= 400 and not ((dov[ii, jj] < 0) & (Wv[ii, jj] >= T5.RIO_VADO_M)).any():
                pk = [round(float(q[0]) / 1000, 4), round(float(q[1]) / 1000, 4)]
                if e == 0:
                    v["xy"].insert(0, pk)
                else:
                    v["xy"].append(pk)
                self._insertar_punto(q)
                v["aristas"], largo, subida = self._aristas_de(v["xy"])
                v["largo_km"] = round(largo, 3)
                v["pend"] = round(subida / max(largo * 1000, 1.0), 4)
                v["ruta"] = self._ruta_de_eje(v["xy"], v.get("ruta"), d[m] / 1000 if e == 0 else 0.0)
            # (si queda lejos o con agua de por medio, lo reconecta la red el mes que viene)
        self._red_cambio(xy)
        self._recalcular_transporte()

    def _candidatos_mejora(self, rebaja=None):
        """Como antes, pero un tramo solo sube a carreteable o carretera si en alguna de sus puntas sigue un camino de
        ese nivel (o más), una calle de pueblo, una puerta o un puerto: no hay carreteras de ningún lugar a ningún
        lugar."""
        cand = super()._candidatos_mejora(rebaja)
        if not cand:
            return cand
        top = self._topologia()
        puertas_xy = [(p["x"] * 1000, p["y"] * 1000) for p in self.puertas]
        out = []
        for c in cand:
            _, tid, n, costo = c
            if n < 3:
                out.append(c)
                continue
            ok = False
            for v in top["ext"].get(tid, ()):
                for kk in top["toca"].get(v, ()):
                    if kk == tid:
                        continue
                    if str(kk).startswith("calle:"):
                        ok = True
                    else:
                        t2 = self.trazados.get(kk)
                        if t2 and (t2["nivel"] >= n or t2.get("acceso") or t2.get("tipo") in ("salida", "puente")):
                            ok = True
                x, y = top["xy"][v]
                if any(math.hypot(x - a, y - b) < 60 for a, b in puertas_xy):
                    ok = True
            if ok:
                out.append(c)
        return out

    # ------------------------------------------------------------------ el monte solo se come lo que no lleva gente
    def _lleva_gente(self, tid):
        """¿Algún sendero (de casa, mina o muelle) llega a este camino, o algún otro camino cuelga de él?"""
        for s in list(getattr(self, "senderos_h", {}).values()) + list(getattr(self, "senderos_o", {}).values()):
            if s.get("tid") == tid:
                return True
        return bool(self._colgados_de(tid))

    def _anio_caminos(self):
        """Como antes (bajan de nivel los caminos con poco tráfico), pero una trocha que lleva gente no se la come el
        monte: la mantienen sus vecinos. Además, se quitan los caminos paralelos y los cruces en canoa con camino bueno
        o mucha carga se vuelven puente."""
        borrar_antes = {k for k, t in self.trazados.items()}
        guardar = {k: t for k, t in self.trazados.items() if t.get("nivel") == 1 and t.get("estado") == "abierto"
                   and self._lleva_gente(k)}
        super()._anio_caminos()
        revive = [k for k in guardar if k not in self.trazados]
        for k in revive:
            t = guardar[k]
            t["bajo"] = 0
            self.trazados[k] = t
        if revive:
            self._red_cambio()
            self._recalcular_transporte()
        _ = borrar_antes
        self._exterminar_paralelos()
        self._puentes_de_cruces()

    # ------------------------------------------------------------------ partidas de antes
    def _migrar_fase11(self):
        """Una sola red: los caminos terminan en las calles; los paralelos se quitan; donde dos caminos llegan a orillas
        opuestas de agua ancha se pone el cruce en canoa; todos los senderos se rehacen (toda casa con el suyo)."""
        if getattr(self, "red11_v", 0) >= 1:
            return
        self.red11_v = 1
        self.cruces = getattr(self, "cruces", {})
        # atajos de mejoras viejas: fuera (la mejora ya hizo el camino nuevo)
        for k in [k for k, t in self.trazados.items() if t.get("tipo") == "atajo"]:
            del self.trazados[k]
        self._cortar_vias_en_calles()
        # cruces en canoa: puntas de camino en orillas opuestas
        dov, Wv = self._orilla_vis()
        puntas = []
        for k, t in self._abiertos().items():
            if t.get("tren") or len(t["xy"]) < 2:
                continue
            for e in (0, -1):
                x, y = t["xy"][e]
                i, j = int(min(self.ny - 1, y * 1000 // self.dx)), int(min(self.nx - 1, x * 1000 // self.dx))
                r = 4
                blk = (dov[max(0, i - r):i + r + 1, max(0, j - r):j + r + 1] < 0) & (Wv[max(0, i - r):i + r + 1, max(0, j - r):j + r + 1] >= T5.RIO_VADO_M)
                if blk.any():
                    puntas.append((k, e, x, y))
        usadas = set()
        for a_i, (ka, ea, xa, ya) in enumerate(puntas):
            if (ka, ea) in usadas:
                continue
            mejor = None
            for kb, eb, xb, yb in puntas[a_i + 1:]:
                if kb == ka or (kb, eb) in usadas:
                    continue
                d = math.hypot(xb - xa, yb - ya) * 1000
                if d > CRUCE_MAX_M + 60:
                    continue
                xs, ys = np.linspace(xa, xb, 30) * 1000, np.linspace(ya, yb, 30) * 1000
                ii = np.clip((ys / self.dx).astype(int), 0, self.ny - 1)
                jj = np.clip((xs / self.dx).astype(int), 0, self.nx - 1)
                w = (dov[ii, jj] < 0) & (Wv[ii, jj] >= T5.RIO_VADO_M)
                if not w.any():
                    continue
                if mejor is None or d < mejor[0]:
                    mejor = (d, kb, eb, xb, yb, float(w.mean()) * d)
            if mejor:
                d, kb, eb, xb, yb, ancho = mejor
                self._nuevo_cruce([xa, ya], [xb, yb], ancho, tids=[ka, kb])
                usadas |= {(ka, ea), (kb, eb)}
        self._exterminar_paralelos()
        self._empalmes_inmediatos(300.0)
        for s in getattr(self, "senderos_h", {}).values():
            s["sucio"] = True
        self._red_cambio()
        self._actualizar_senderos(limite=10 ** 6)
        self._recalcular_transporte()
