"""
Fase 5 del simulador de territorio: una sola red de caminos, la que se ve en el mapa (docs/territorio_diseno.md §11n).

Escalones: monte (la rejilla de 250 m, sin camino: siempre se puede, pero caro), sendero (de cada casa al camino más
cercano, por el camino de costo mínimo en la malla fina), trocha (la abren los vecinos con jornales) y camino de
herradura, carreteable y carretera (los mejora el municipio). Los caminos son los trazados de verdad: el grafo de
transporte junta la rejilla de monte con las aristas que recorre cada camino, con su largo y su pendiente reales.

Es un mixin de territorio.Partida que va antes de Fase2 y reemplaza su red de rejilla.
"""
from __future__ import annotations

import math

import numpy as np

from territorio7 import al_de
from territorio2 import NIVELES_CAMINO, VIA_DE_NIVEL, FACTOR_CAMINO, UMBRAL_CAMINO, COSTO_KM, SEM, _miles

SENDERO_MAX_M = 1500.0          # más lejos del camino, la casa sale por el monte
SENDERO_FACTOR = 0.8            # un sendero pisado cuesta algo menos que el monte puro
SENDERO_PASO_M = 20.0           # resolución del cálculo del sendero
SENDERO_CANOA = 8.0             # cruzar en canoa el agua que se ve: cada metro de agua cuesta como 8 m de sendero
PUEBLO_LEJOS_M = 300.0          # un pueblo más lejos de la red que esto pide su trocha
JORNALES_KM_TROCHA = 40.0       # jornales por km de trocha en plano (× (1 + 4·pendiente))
CONVITE_SEM = 1.5               # jornales por semana que pone cada familia en el convite
PEND_CAMINO = 6.0               # costo extra por pendiente a lo largo del camino (como pendiente_factor del monte)
MANT_KM = (0, 0, 10, 60, 250)   # $ por km y año de mantenimiento
REPARAR_KM = (20, 20, 60, 300, 1200)
MAX_PENDIENTES = 2              # caminos pedidos al trazador a la vez
EMPALME_M = 40.0                # una trocha nueva termina donde llega a menos de esto de otro camino (abierto o en obra)
TROCHA_MIN_KM = 0.08            # más corta que esto, no vale la pena abrirla
RIO_VADO_M = 8.0                # un cauce más angosto se cruza a pie (vado o palos); más ancho, en canoa o por puente
ANCHO_VIS = 3.0                 # un cauce más angosto es un hilo de agua: el camino lo pasa sin puente [m]
CRUCE_MAX_M = 60.0              # una trocha cruza agua ancha (puente o pasarela) hasta este largo; más, va en canoa
VADO_K = 3.0                    # costo extra por km de monte en celdas con quebradas que hay que vadear
CANOA_K = 0.25                  # costo por km en canoa frente a 1 km de monte plano (× el flete del agua)
CANOA_EMBARQUE_KM = 0.5         # embarcar o desembarcar la carga equivale a este trayecto por el monte

AGUA_U, ROCA_U = 6, 7            # códigos de agua y roca en la capa de uso (los de territorio.py)
# vía de acceso: el ferrocarril que llega a la estación desde afuera (la Nación lo tiende y lo mantiene)
VIA_TREN = dict(tipo_via="tren", apariencia="tren", pendiente_max_pct=3.5, ancho_m=7, tolerancia_m=15, radio_min_m=120,
                costo_tunel=12, costo_viaducto=8)
# si con eso no hay ruta: un tren de montaña (más pendiente, curvas más cerradas, túneles y viaductos más baratos)
VIA_TREN_FLEX = dict(VIA_TREN, pendiente_max_pct=6.0, radio_min_m=60, tolerancia_m=25, costo_tunel=6, costo_viaducto=4)
_CACHE = {}                     # geometría de la red por partida (no va al pickle)


def _sin_repetidos(xy):
    out = [xy[0]]
    for p in xy[1:]:
        if p != out[-1]:
            out.append(p)
    return out


def _con_moja(xy, moja):
    """El sendero sin vértices repetidos y, si cruza agua en canoa, la marca de cada vértice (1: en el agua)."""
    X, M = [xy[0]], [moja[0]]
    for p, m in zip(xy[1:], moja[1:]):
        if p != X[-1]:
            X.append(p)
            M.append(m)
        else:
            M[-1] = max(M[-1], m)
    return {"xy": X, "moja": M} if any(M) else {"xy": X}


class Fase5:
    # ------------------------------------------------------------------ estado y migración
    def _red_lista(self):
        """La partida tiene la red nueva (y si viene de antes, la convierte una vez)."""
        if getattr(self, "red_v", 0) >= 1:
            return
        self.trazados = {k: t for k, t in getattr(self, "trazados", {}).items() if t.get("xy") and not t.get("fallo")}
        nuevos = {}
        for k, t in self.trazados.items():
            nuevos[self._nuevo_id()] = self._tramo_de(t["xy"], int(t.get("nivel", 1)), t.get("nombre"), "pueblo", ruta=t.get("ruta"),
                                                     semana=t.get("semana", self.semana))
        self.trazados = nuevos
        self.caminos = {}                               # la rejilla de carga vieja se descarta
        self.trazos_pendientes = []
        self.convite = {}
        self.red_cambios = []
        self.senderos_h = {}
        self.red_ver = 1
        self.red_v = 1
        self._recalcular_transporte()

    def _nuevo_id(self):
        self.sig_tramo = getattr(self, "sig_tramo", 0) + 1
        return f"t{self.sig_tramo}"

    def _tramo_de(self, xy, nivel, nombre, tipo, ruta=None, semana=None, estado="abierto"):
        """Un tramo de camino a partir de su eje [[x, y] km]: largo, pendiente media y las aristas de la rejilla."""
        aristas, largo, subida = self._aristas_de(xy)
        t = {"xy": [[round(float(x), 4), round(float(y), 4)] for x, y in xy], "nivel": int(nivel), "nombre": nombre, "tipo": tipo,
             "semana": self.semana if semana is None else semana, "largo_km": round(largo, 3),
             "pend": round(subida / max(largo * 1000, 1.0), 4), "aristas": aristas, "trafico": 0.0, "bajo": 0, "cortado": -1,
             "estado": estado, "via": dict(VIA_TREN) if tipo == "tren" else VIA_DE_NIVEL[max(1, min(4, int(nivel)))]}
        if ruta:
            t["ruta"] = ruta
            if ruta.get("perfil"):
                self._arreglar_agua(t)
        return t

    def _aristas_de(self, xy):
        """Recorre el eje cada ~1/4 de celda gruesa: las celdas gruesas por donde pasa, en orden, y entre cada par el
        largo [km] y la pendiente media del camino. Devuelve (aristas [[u, v, km, pend]], largo total km, subida m)."""
        P = np.asarray(xy, float) * 1000.0
        if len(P) < 2:
            return [], 0.0, 0.0
        paso = self.lado_km * 250.0
        pts = [P[0]]
        for a, b in zip(P[:-1], P[1:]):
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            n = max(1, int(math.ceil(L / paso)))
            for q in range(1, n + 1):
                pts.append(a + (b - a) * q / n)
        pts = np.array(pts)
        jj = np.clip((pts[:, 0] / self.dx).astype(int), 0, self.nx - 1)
        ii = np.clip((pts[:, 1] / self.dx).astype(int), 0, self.ny - 1)
        z = self.z[ii, jj].astype(float)
        cel = (ii // self.fc) * self.nxc + jj // self.fc
        seg = np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1]))
        dz = np.abs(np.diff(z))
        aristas, u, acum_l, acum_z = [], int(cel[0]), 0.0, 0.0
        for q in range(1, len(pts)):
            acum_l += seg[q - 1]
            acum_z += dz[q - 1]
            if cel[q] != u:
                aristas.append([u, int(cel[q]), round(acum_l / 1000, 4), round(acum_z / max(acum_l, 1.0), 4)])
                u, acum_l, acum_z = int(cel[q]), 0.0, 0.0
        if aristas and acum_l > 0:                       # lo que sobra al final se suma a la última arista
            a_ = aristas[-1]
            tot = a_[2] * 1000 + acum_l
            a_[3] = round((a_[3] * a_[2] * 1000 + acum_z) / max(tot, 1.0), 4)
            a_[2] = round(tot / 1000, 4)
        return aristas, float(seg.sum()) / 1000, float(dz.sum())

    def _abiertos(self):
        return {k: t for k, t in self.trazados.items() if t.get("estado", "abierto") == "abierto" and t.get("xy")}

    # ------------------------------------------------------------------ geometría de la red (en caché, fuera del pickle)
    def _geo_red(self):
        """Puntos de los caminos abiertos cada ~10 m (m), con su tramo; árbol para buscar el más cercano; máscara fina de
        celdas de camino; y las celdas gruesas que toca la red."""
        clave = (id(self), getattr(self, "red_ver", 0), self._clave_calles())
        g = _CACHE.get("geo")
        if g is not None and g["clave"] == clave:
            return g
        from scipy.spatial import cKDTree
        P, T = [], []
        for q_, pu in enumerate(getattr(self, "puertas", [])):  # la puerta misma es red: ahí llega el primer sendero
            P.append(np.array([pu["x"], pu["y"]], float) * 1000)
            T.append(f"puerta:{q_}")
        for aid, pl in getattr(self, "planes", {}).items():    # las calles de los pueblos también son red (fase 11)
            for c_ in pl.get("calles", []):
                a, b = np.array(c_[:2], float) * 1000, np.array(c_[2:4], float) * 1000
                n = max(1, int(math.ceil(math.hypot(*(b - a)) / max(self.dx, 10.0))))
                for q in range(n + 1):
                    P.append(a + (b - a) * q / n)
                    T.append(f"calle:{aid}")
        for k, t in self._abiertos().items():
            if t.get("cortado", -1) > self.semana or t.get("tren"):
                continue
            Q = np.asarray(t["xy"], float) * 1000.0
            for a, b in zip(Q[:-1], Q[1:]):
                n = max(1, int(math.ceil(math.hypot(*(b - a)) / max(self.dx, 10.0))))
                for q in range(n):
                    P.append(a + (b - a) * q / n)
                    T.append(k)
            P.append(Q[-1])
            T.append(k)
        P = np.array(P, float).reshape(-1, 2)
        mask = np.zeros((self.ny, self.nx), bool)
        nodos = set()
        if len(P):
            jj = np.clip((P[:, 0] / self.dx).astype(int), 0, self.nx - 1)
            ii = np.clip((P[:, 1] / self.dx).astype(int), 0, self.ny - 1)
            for di in (-1, 0, 1):                          # una celda de holgura: el sendero lo encuentra al bajar de resolución
                for dj in (-1, 0, 1):
                    mask[np.clip(ii + di, 0, self.ny - 1), np.clip(jj + dj, 0, self.nx - 1)] = True
            nodos = set(((ii // self.fc) * self.nxc + jj // self.fc).tolist())
        g = {"clave": clave, "P": P, "T": T, "arbol": cKDTree(P) if len(P) else None, "mask": mask, "nodos": nodos}
        _CACHE["geo"] = g
        return g

    def _clave_calles(self):
        """Una huella barata de las calles de todos los planos (cambia cuando aparecen o se rehacen calles)."""
        rapida = tuple((aid, id(pl.get("calles")), len(pl.get("calles", []))) for aid, pl in getattr(self, "planes", {}).items())
        c = _CACHE.get("clave_calles")
        if c is not None and c[0] == (id(self), rapida):
            return c[1]
        out = 0.0
        for aid, pl in getattr(self, "planes", {}).items():
            C = pl.get("calles", [])
            if C:
                out += len(C) * 1000.003 + float(sum(c_[0] + 2 * c_[1] + 3 * c_[2] + 5 * c_[3] for c_ in C))
        _CACHE["clave_calles"] = ((id(self), rapida), round(out, 3))
        return round(out, 3)

    def _agua_ancha(self):
        """Máscara fina del agua que no se cruza a pie: lagos, mar y cauces de RIO_VADO_M o más de ancho (en caché)."""
        clave = (id(self), self.ny, self.nx)
        g = _CACHE.get("agua")
        if g is not None and g[0] == clave:
            return g[1]
        agua = np.asarray(self.agua, bool)
        rio = np.asarray(self.strahler) > 0
        ancho = np.asarray(getattr(self, "ancho_rio", np.zeros(agua.shape)), np.float32)
        m = agua & (np.asarray(self.lago, bool) | ~rio | (ancho >= RIO_VADO_M))
        _CACHE["agua"] = (clave, m)
        return m

    def _puntos_red_y_obra(self):
        """Puntos (m) cada ~10 m de los caminos abiertos y de las trochas en obra, con su árbol de búsqueda (o None)."""
        from scipy.spatial import cKDTree
        P = [self._geo_red()["P"]]
        for t in self.trazados.values():
            if t.get("estado") == "construyendo" and t.get("xy"):
                Q = np.asarray(t["xy"], float) * 1000.0
                for a, b in zip(Q[:-1], Q[1:]):
                    n = max(1, int(math.ceil(math.hypot(*(b - a)) / max(self.dx, 10.0))))
                    P.append(a + (b - a) * (np.arange(n)[:, None] / n))
                P.append(Q[-1:])
        P = np.concatenate([p.reshape(-1, 2) for p in P]) if P else np.zeros((0, 2))
        return P, (cKDTree(P) if len(P) else None)

    def _recortar_trocha(self, xy):
        """Recorta el eje de una trocha nueva donde toca otro camino (abierto o en obra), para empalmar en vez de correr
        en paralelo, y antes de entrar a agua que no se vadea (ese paso se hace en canoa). Devuelve (eje, motivo)."""
        Q = np.asarray(xy, float) * 1000.0
        pts, idx = [Q[0]], [0]
        for q, (a, b) in enumerate(zip(Q[:-1], Q[1:])):
            n = max(1, int(math.ceil(math.hypot(*(b - a)) / max(self.dx / 2, 5.0))))
            for s in range(1, n + 1):
                pts.append(a + (b - a) * s / n)
                idx.append(q + 1 if s == n else -1)
        pts = np.array(pts)
        seg = np.r_[0.0, np.cumsum(np.hypot(np.diff(pts[:, 0]), np.diff(pts[:, 1])))]
        corte, motivo, snap = len(pts) - 1, None, None
        jj = np.clip((pts[:, 0] / self.dx).astype(int), 0, self.nx - 1)
        ii = np.clip((pts[:, 1] / self.dx).astype(int), 0, self.ny - 1)
        # un cruce corto de río es un puente o una pasarela; lo que va por agua ancha más de CRUCE_MAX_M (un lago, el mar,
        # o el cauce a lo largo) no es trocha: se corta antes y ese tramo se hace en canoa
        dov, Wn = self._orilla_vis()                     # con su ancho real (un río ancho guardado en una celda)
        moja = (dov[ii, jj] < 0.5) & (Wn[ii, jj] >= RIO_VADO_M)
        q = 0
        while q < len(moja):
            if moja[q]:
                r = q
                while r + 1 < len(moja) and moja[r + 1]:
                    r += 1
                if seg[r] - seg[q] > CRUCE_MAX_M:
                    corte, motivo = max(0, q - 1), "agua"
                    break
                q = r + 1
            else:
                q += 1
        P, arbol = self._puntos_red_y_obra()
        if arbol is not None:
            d, k = arbol.query(pts[:corte + 1])
            cerca = np.nonzero((d <= EMPALME_M) & (seg[:corte + 1] > 2 * EMPALME_M))[0]
            if len(cerca):
                corte, motivo, snap = int(cerca[0]), "empalme", P[int(k[cerca[0]])]
        if snap is None and arbol is not None:
            # sin empalme a mitad de camino: la punta se pega al camino al que llega (no queda a unos metros)
            d_fin, k_fin = arbol.query(pts[corte])
            if d_fin <= max(3 * self.dx, EMPALME_M):
                snap = P[int(k_fin)]
        if seg[corte] < TROCHA_MIN_KM * 1000:
            return None, motivo
        eje = [pts[q] for q in range(corte + 1) if idx[q] >= 0] + [pts[corte]]
        if snap is not None:
            eje.append(snap)
        out = [[round(float(x) / 1000, 4), round(float(y) / 1000, 4)] for x, y in eje]
        limpio = [out[0]] + [p for a, p in zip(out[:-1], out[1:]) if p != a]
        return (limpio if len(limpio) >= 2 else None), motivo

    def _red_cambio(self, xy=None):
        """La red cambió: nueva versión (y, si se da, la zona que cambió, para rehacer los senderos de cerca)."""
        self.red_ver = getattr(self, "red_ver", 0) + 1
        if xy is not None and len(xy):
            Q = np.asarray(xy, float)
            self.red_cambios = (getattr(self, "red_cambios", []) + [[self.red_ver, float(Q[:, 0].min()), float(Q[:, 1].min()),
                                                                     float(Q[:, 0].max()), float(Q[:, 1].max())]])[-60:]
        else:
            self.red_cambios = (getattr(self, "red_cambios", []) + [[self.red_ver, -1e9, -1e9, 1e9, 1e9]])[-60:]

    # ------------------------------------------------------------------ grafo de transporte
    def _recalcular_transporte(self):
        """Costo de llevar 1 kg desde cada celda gruesa a cada mercado: Dijkstra en un grafo que junta el monte (la
        rejilla, con costo por km que sube con la pendiente, el bosque, el agua y la roca) y los caminos abiertos (sus
        aristas reales, con su largo, su pendiente y el factor de su nivel). Donde hay camino y monte entre las mismas
        celdas, vale el más barato."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        if not hasattr(self, "trazados"):
            self.trazados = {}
        M = self.E["mercado"]
        pend_c = self._gruesa(np.minimum(self.pend, 2.0))
        bos_c = self._gruesa((self.uso == 0).astype(np.float32))
        ancha = self._agua_ancha()
        ancha_c = self._gruesa(ancha.astype(np.float32))
        vado_c = self._gruesa(np.asarray(self.agua, bool).astype(np.float32))     # quebradas y ríos que hay que cruzar
        roca_c = self._gruesa((self.uso == 7).astype(np.float32))
        k = 1 + M["pendiente_factor"] * pend_c + M["monte_factor"] * bos_c + VADO_K * np.minimum(1.0, 8 * vado_c) + 4 * roca_c
        # canoa: donde la celda gruesa es sobre todo agua ancha (lago, mar, río grande) la carga va en bote
        en_agua = ancha_c > 0.5
        k = np.where(en_agua, CANOA_K * getattr(self, "f_agua", 1.0), k)
        self._agua_c = en_agua.ravel()
        ny, nx = k.shape
        idx = np.arange(ny * nx).reshape(ny, nx)
        A, B, W = [], [], []
        lado = self.fc * self.dx / 1000
        for di, dj in ((0, 1), (1, 0), (1, 1), (1, -1)):
            a = idx[max(0, -di):ny - max(0, di), max(0, -dj):nx - max(0, dj)].ravel()
            b = idx[max(0, di):ny - max(0, -di) or None, max(0, dj):nx - max(0, -dj) or None].ravel()
            w = 0.5 * (k.ravel()[a] + k.ravel()[b]) * lado * math.hypot(di, dj)
            w = w + CANOA_EMBARQUE_KM * (self._agua_c[a] != self._agua_c[b])     # embarcar o desembarcar
            A += [a, b]
            B += [b, a]
            W += [w, w]
        n_monte = sum(len(x) for x in A)
        # aristas de los caminos (cortados: como el monte)
        dueño = []
        for tid, t in self._abiertos().items():
            if t.get("cortado", -1) > self.semana:
                continue
            fac = 0.05 if t.get("tren") else FACTOR_CAMINO[t["nivel"]]
            for u, v, km, pe in t.get("aristas", []):
                w = km * fac * (1 + M["pendiente_factor"] * pe)
                A += [np.array([u, v])]
                B += [np.array([v, u])]
                W += [np.array([w, w])]
                dueño += [(tid, u, v, km), (tid, v, u, km)]
        for u, v, w in (self._aristas_extra() if hasattr(self, "_aristas_extra") else []):    # muelles (fase 7)
            A += [np.array([u, v])]
            B += [np.array([v, u])]
            W += [np.array([w, w])]
            dueño += [(None, u, v, 0.0), (None, v, u, 0.0)]
        A, B, W = np.concatenate(A), np.concatenate(B), np.concatenate(W)
        # entre las mismas dos celdas, el más barato
        orden = np.lexsort((W, B, A))
        A, B, W = A[orden], B[orden], W[orden]
        prim = np.ones(len(A), bool)
        prim[1:] = (A[1:] != A[:-1]) | (B[1:] != B[:-1])
        # qué tramo de camino quedó como la arista más barata (para contar su tráfico)
        orig = orden[prim]
        self._arista_tramo = {}
        for q in np.nonzero(orig >= n_monte)[0]:
            tid, u, v, km = dueño[int(orig[q]) - n_monte]
            if tid is not None:
                self._arista_tramo[(u, v)] = (tid, km)
        A, B, W = A[prim], B[prim], W[prim]
        G = coo_matrix((W, (A, B)), shape=(ny * nx, ny * nx)).tocsr()
        self._G = G
        mercados = [{"tipo": "puerta", "ref": p["id"], "i": p["i"], "j": p["j"], "nombre": p["nombre"]} for p in self.puertas]
        nivel_m = [n for n, _ in self.E["asentamientos"]["niveles"]].index(self.E["asentamientos"]["mercado_desde"])
        for a in self.asentamientos:
            if a["vivo"] and a["nivel"] >= nivel_m:
                mercados.append({"tipo": "pueblo", "ref": a["id"], "i": a["i"], "j": a["j"], "nombre": a["nombre"]})
        fuentes = [int((m["i"] // self.fc) * nx + m["j"] // self.fc) for m in mercados]
        D, self.pred = dijkstra(G, indices=fuentes, return_predecessors=True)
        tarifa = self._tarifa()
        self.km_mercado = D
        npu = len(self.puertas)
        # cada salida suma lo que cuesta de más (o de menos) su viaje de afuera frente a la primera (fase 7)
        dE = [self._dE(q) if hasattr(self, "_dE") else 0.0 for q in range(npu)]
        self.c_puerta = np.maximum(0.0, np.minimum.reduce([D[q].reshape(ny, nx) + dE[q] for q in range(npu)])) * tarifa
        self.mercado_de = np.argmin(D, axis=0).reshape(ny, nx)
        self.c_mercado = D.min(axis=0).reshape(ny, nx) * tarifa
        previos = {(m["tipo"], m["ref"]): m for m in getattr(self, "mercados", [])}
        for q, m in enumerate(mercados):
            m["c_puerta"] = float(self.c_puerta[m["i"] // self.fc, m["j"] // self.fc])
            ant = previos.get((m["tipo"], m["ref"]))
            m["p"] = dict(ant["p"]) if ant else {g: self.p_ext[g] for g in self.bienes}
            m["S"] = {g: 0.0 for g in self.bienes}
            m["D"] = {g: 0.0 for g in self.bienes}
        self.mercados = mercados
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                h.mercado = int(self._mercado_celda(h.casa))

    # ------------------------------------------------------------------ costo de cada casa (con su sendero)
    def _entrada(self, flat):
        """(km equivalentes del sendero, celda gruesa donde llega al camino) de la casa en 'flat', o None."""
        s = getattr(self, "_send_casa", {}).get(int(flat))
        return s

    def _mercado_celda(self, flat):
        i, j = divmod(int(flat), self.nx)
        c = (i // self.fc) * self.nxc + j // self.fc
        s = self._entrada(flat)
        if s is not None and s[1] < self.c_mercado.size:
            tar = self._tarifa()
            if self.c_mercado.flat[s[1]] + s[0] * tar < self.c_mercado.flat[c]:
                return self.mercado_de.flat[s[1]]
        return self.mercado_de.flat[c]

    def _cmerc(self, flat):
        i, j = divmod(int(flat), self.nx)
        base = float(self.c_mercado[i // self.fc, j // self.fc])
        s = self._entrada(flat)
        if s is not None and s[1] < self.c_mercado.size:
            return min(base, float(self.c_mercado.flat[s[1]]) + s[0] * self._tarifa())
        return base

    def _cpuerta(self, flat):
        i, j = divmod(int(flat), self.nx)
        base = float(self.c_puerta[i // self.fc, j // self.fc])
        s = self._entrada(flat)
        if s is not None and s[1] < self.c_puerta.size:
            return min(base, float(self.c_puerta.flat[s[1]]) + s[0] * self._tarifa())
        return base

    def _sitio_carga(self, h):
        """Celda fina de donde sale la carga para vender del hogar: la mina si es minero (el mineral sale de la bocamina
        por su sendero), si no la casa."""
        m = getattr(h, "minero", None)
        Y = getattr(self, "yacimientos", [])
        if m is not None and 0 <= m < len(Y) and Y[m].get("abierto"):
            return int(Y[m]["i"]) * self.nx + int(Y[m]["j"])
        return h.casa

    def _origen_carga(self, flat):
        """Celda gruesa por donde la carga de la casa entra al grafo: su sendero si le conviene, si no su propia celda."""
        i, j = divmod(int(flat), self.nx)
        c = (i // self.fc) * self.nxc + j // self.fc
        s = self._entrada(flat)
        if s is not None:
            tar = self._tarifa()
            if self.c_mercado.flat[s[1]] + s[0] * tar < self.c_mercado.flat[c]:
                return int(s[1])
        return int(c)

    # ------------------------------------------------------------------ senderos
    def _calc_sendero(self, flat, geo, vecinos=None):
        """Camino de costo mínimo de la casa al camino más cercano, en la malla fina (de a ~20 m): evita las casas de
        otros, los cascos y el agua; sube y baja por lo menos empinado. Puede llegar al camino por el sendero de un
        vecino ('vecinos': puntos de los senderos ya hechos, con lo que cuesta de ahí al camino), como se van juntando los
        caminos de herradura. None si el camino queda a más de 1,5 km."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        if geo["arbol"] is None:
            return None
        i0, j0 = divmod(int(flat), self.nx)
        px, py = (j0 + 0.5) * self.dx, (i0 + 0.5) * self.dx
        d, q = geo["arbol"].query([px, py])               # (fase 11: toda casa tiene sendero, quede donde quede)
        if not np.isfinite(d):
            return None
        qx, qy = geo["P"][q]
        if d <= 1.5 * self.dx:
            c = int((int(qy // self.dx) // self.fc) * self.nxc + int(qx // self.dx) // self.fc)
            return {"xy": [[round(px / 1000, 4), round(py / 1000, 4)], [round(qx / 1000, 4), round(qy / 1000, 4)]],
                    "kmeq": d / 1000 * SENDERO_FACTOR, "nodo": c, "tid": geo["T"][q],
                    "punto": [round(qx / 1000, 4), round(qy / 1000, 4)]}
        s = max(1, int(round(SENDERO_PASO_M / self.dx)))
        pad = max(150.0, 0.4 * d)
        x0, x1 = min(px, qx) - pad, max(px, qx) + pad
        y0, y1 = min(py, qy) - pad, max(py, qy) + pad
        ja, jb = max(0, int(x0 // self.dx)), min(self.nx, int(x1 // self.dx) + 1)
        ia, ib = max(0, int(y0 // self.dx)), min(self.ny, int(y1 // self.dx) + 1)
        sl = (slice(ia, ib, s), slice(ja, jb, s))
        pend = np.minimum(self.pend[sl], 2.0)
        uso = self.uso[sl]
        C = 1 + 6.0 * pend + 1.6 * (uso == 0) + 25 * self.agua[sl] + 4 * (uso == 7)
        # el agua que no se vadea (lagos, mar, ríos de 8 m o más) se cruza en canoa, de orilla a orilla
        dov_, W_ = self._orilla_vis()
        vis = np.zeros(C.shape, bool)                     # (cualquier agua así dentro de la celda de 20 m: un río no
        for di in range(s):                               # se cuela entre dos muestras)
            for dj in range(s):
                blk = (dov_[ia + di:ib:s, ja + dj:jb:s] < 0.5) & (W_[ia + di:ib:s, ja + dj:jb:s] >= RIO_VADO_M)
                vis[:blk.shape[0], :blk.shape[1]] |= blk
        C = np.where(vis, SENDERO_CANOA, C)
        otros = (uso == 5)                                # casas de otros: no se pasa por el patio ajeno
        if hasattr(self, "calle_mask"):
            casco = (self.lote_de[sl] == -3) & ~self.calle_mask[sl] & ~self.plaza_mask[sl]
            C = np.where(self.calle_mask[sl] | self.plaza_mask[sl], 1.0, C)
            otros |= casco
        C = np.where(otros, 60.0, C)
        h, w = C.shape
        ci, cj = min(h - 1, (i0 - ia) // s), min(w - 1, (j0 - ja) // s)
        C[ci, cj] = 1.0                                   # la casa misma
        meta = geo["mask"][sl]
        if not meta.any():
            return None
        # puntas posibles en senderos de vecinos: costo extra = lo que cuesta de ese punto al camino
        extra = None
        if vecinos is not None and len(vecinos["P"]):
            dentro = np.nonzero((vecinos["P"][:, 0] >= ja * self.dx) & (vecinos["P"][:, 0] < jb * self.dx)
                                & (vecinos["P"][:, 1] >= ia * self.dx) & (vecinos["P"][:, 1] < ib * self.dx))[0]
            if len(dentro):
                hh, ww = meta.shape
                ei = np.clip(((vecinos["P"][dentro, 1] // self.dx).astype(int) - ia) // s, 0, hh - 1)
                ej = np.clip(((vecinos["P"][dentro, 0] // self.dx).astype(int) - ja) // s, 0, ww - 1)
                extra = np.full(meta.shape, np.inf)
                quien = np.full(meta.shape, -1, np.int64)
                for q_, a_, b_ in zip(dentro, ei, ej):
                    v = vecinos["resta"][q_] * 1000 / SENDERO_FACTOR
                    if v < extra[a_, b_]:
                        extra[a_, b_], quien[a_, b_] = v, q_
        idx = np.arange(h * w).reshape(h, w)
        A, B, W = [], [], []
        paso = self.dx * s
        for di, dj in ((0, 1), (1, 0), (1, 1), (1, -1)):
            a = idx[max(0, -di):h - max(0, di), max(0, -dj):w - max(0, dj)].ravel()
            b = idx[max(0, di):h - max(0, -di) or None, max(0, dj):w - max(0, -dj) or None].ravel()
            wt = 0.5 * (C.ravel()[a] + C.ravel()[b]) * paso * math.hypot(di, dj)
            A += [a, b]
            B += [b, a]
            W += [wt, wt]
        G = coo_matrix((np.concatenate(W), (np.concatenate(A), np.concatenate(B))), shape=(h * w, h * w)).tocsr()
        dist, pr = dijkstra(G, indices=int(idx[ci, cj]), return_predecessors=True)
        dm = np.where(meta.ravel(), dist, np.inf)
        if extra is not None:
            dv = dist + extra.ravel()
            dv[int(idx[ci, cj])] = np.inf
            dm = np.minimum(dm, dv)
        t = int(np.argmin(dm))
        if not np.isfinite(dm[t]):
            return None
        via = None
        if extra is not None and not meta.ravel()[t] and np.isfinite(extra.ravel()[t]):
            via = int(quien.ravel()[t])                   # llega por el sendero de un vecino
        cad, c, guard = [], t, 0
        while c >= 0 and guard < 10000:
            cad.append(c)
            if c == idx[ci, cj]:
                break
            c = int(pr[c])
            guard += 1
        cad.reverse()
        xy = [[round(px / 1000, 4), round(py / 1000, 4)]]
        moja = [0]
        wv = vis.ravel()
        if hasattr(self, "calle_mask"):
            wv = wv & ~(self.calle_mask[sl] | self.plaza_mask[sl]).ravel()   # (una calle con su puente no es canoa)
        # un vértice cada dos celdas, y además los de cada orilla (donde empieza y donde termina el agua)
        guarda = set(range(1, len(cad), 2)) | ({len(cad) - 1} if len(cad) % 2 == 0 else set())
        guarda |= {q for q in range(1, len(cad)) if wv[cad[q]] != wv[cad[q - 1]] or (q + 1 < len(cad) and wv[cad[q]] != wv[cad[q + 1]])}
        for q in sorted(guarda):
            a_, b_ = divmod(cad[q], w)
            xy.append([round((ja + b_ * s + 0.5) * self.dx / 1000, 4), round((ia + a_ * s + 0.5) * self.dx / 1000, 4)])
            moja.append(int(wv[cad[q]]))
        ti, tj = divmod(t, w)
        fi, fj = ia + ti * s, ja + tj * s
        if via is not None:
            # se pega al punto exacto del sendero del vecino y hereda su llegada a la red
            qx_, qy_ = vecinos["P"][via]
            xy.append([round(float(qx_) / 1000, 4), round(float(qy_) / 1000, 4)])
            moja.append(0)
            o_ = vecinos["info"][via]
            return {**_con_moja(xy, moja), "kmeq": float(dm[t]) / 1000 * SENDERO_FACTOR, "nodo": o_["nodo"],
                    "tid": o_["tid"], "via": o_["hid"], "punto": o_.get("punto")}
        dq, qq = geo["arbol"].query([(fj + 0.5) * self.dx, (fi + 0.5) * self.dx])
        qx_, qy_ = geo["P"][qq]                           # la punta se pega al camino, no al centro de la celda
        xy.append([round(float(qx_) / 1000, 4), round(float(qy_) / 1000, 4)])
        moja.append(0)
        return {**_con_moja(xy, moja), "kmeq": float(dm[t]) / 1000 * SENDERO_FACTOR,
                "nodo": int((fi // self.fc) * self.nxc + fj // self.fc), "tid": geo["T"][qq],
                "punto": [round(float(qx_) / 1000, 4), round(float(qy_) / 1000, 4)]}

    def _actualizar_senderos(self, limite=150):
        """Rehace los senderos que cambiaron: casa nueva o corrida, su camino cerrado o cortado, o un camino nuevo a
        menos de 1,6 km. Hasta 'limite' por mes (el resto, el mes siguiente)."""
        geo = self._geo_red()
        S = self.senderos_h = getattr(self, "senderos_h", {})
        abiertos = set(self._abiertos())
        cambios = getattr(self, "red_cambios", [])
        hechos = 0
        vivos = {h.id for h in self.hogares.values() if h.vivo and h.casa >= 0}
        otros = self._indice_senderos(S, vivos)
        for h in sorted(self.hogares.values(), key=lambda h_: h_.id):
            if not h.vivo or h.casa < 0:
                continue
            s = S.get(h.id)
            x, y = self._xy(h.casa)
            sucio = (s is None or s.get("casa") != h.casa
                     or (s.get("tid") and s["tid"] not in abiertos and not str(s["tid"]).startswith(("calle:", "puerta:")))
                     or s.get("sucio") or (s.get("via") is not None and s["via"] not in S))
            if not sucio and s is not None:
                for v, a0, b0, a1, b1 in cambios:
                    if v > s.get("ver", 0) and a0 - 1.6 <= x <= a1 + 1.6 and b0 - 1.6 <= y <= b1 + 1.6:
                        sucio = True
                        break
            if not sucio:
                continue
            if hechos >= limite:
                break
            r = self._calc_sendero(h.casa, geo, self._sin_ciclo(otros, S, h.id))
            S[h.id] = {**(r or {"xy": None, "kmeq": None, "nodo": None, "tid": None}), "casa": h.casa, "ver": getattr(self, "red_ver", 0)}
            for k_, s_ in S.items():                      # los que llegaban por este sendero se rehacen el mes que viene
                if s_.get("via") == h.id and k_ != h.id:
                    s_["sucio"] = True
            hechos += 1
        for k in list(S):
            if k not in vivos:
                del S[k]
        self._send_casa = {s["casa"]: (s["kmeq"], s["nodo"], self._punto_de(s, S)) for s in S.values() if s.get("nodo") is not None}
        n_o = self._actualizar_senderos_obras(hechos)
        for s in getattr(self, "senderos_o", {}).values():   # la mina y el muelle también salen por su sendero
            if s.get("nodo") is not None:
                self._send_casa[s["flat"]] = (s["kmeq"], s["nodo"], self._punto_de(s, S))
        return hechos + n_o

    @staticmethod
    def _punto_de(s, S):
        """Dónde llega a la red el sendero s (siguiendo, si llega por el de un vecino, hasta el que toca la red)."""
        n = 0
        while s is not None and n < 80:
            if s.get("via") is None:
                return s.get("punto") or (s["xy"][-1] if s.get("xy") else None)
            if s.get("punto"):
                return s["punto"]
            s = S.get(s["via"])
            n += 1
        return None

    def _sitios_obras(self):
        """Obras que necesitan su sendero al camino: minas abiertas y muelles o embarcaderos (abiertos o en obra).
        {clave: celda fina}."""
        out = {}
        for y in getattr(self, "yacimientos", []):
            if y.get("abierto"):
                out[f"mina{y['id']}"] = int(y["i"]) * self.nx + int(y["j"])
        for k, n in enumerate(getattr(self, "nodos_agua", [])):
            s_ = n.get("sitio")
            if s_ and n.get("estado") in ("abierto", "construyendo"):
                out[f"agua{k}"] = int(s_[0]) * self.nx + int(s_[1])
        return out

    def _actualizar_senderos_obras(self, cambio_casas=0):
        """Senderos de las minas y de los muelles o embarcaderos al camino (pueden juntarse con los de las casas). Se
        rehacen si la obra es nueva, si cambió la red o si cambiaron los senderos de las casas. Devuelve cuántos rehízo."""
        sitios = self._sitios_obras()
        O = self.senderos_o = getattr(self, "senderos_o", {})
        for k in list(O):
            if k not in sitios or O[k].get("flat") != sitios[k]:
                del O[k]
        rv = getattr(self, "red_ver", 0)
        pend = [k for k in sitios if k not in O or (O[k].get("ver") != rv) or cambio_casas]
        if not pend:
            return 0
        geo = self._geo_red()
        S = getattr(self, "senderos_h", {})
        vivos = {h.id for h in self.hogares.values() if h.vivo and h.casa >= 0}
        otros = self._indice_senderos(S, vivos)
        for k in pend:
            r = self._calc_sendero(sitios[k], geo, otros)
            O[k] = {**(r or {"xy": None, "kmeq": None, "nodo": None, "tid": None}), "flat": sitios[k], "ver": rv}
        return len(pend)

    def _indice_senderos(self, S, vivos):
        """Puntos (m) de los senderos hechos, con lo que cuesta de cada uno al camino (km equivalentes) y su llegada."""
        P, resta, info = [], [], []
        for k, s in S.items():
            xy = s.get("xy")
            if k not in vivos or not xy or len(xy) < 2 or s.get("kmeq") is None or s.get("nodo") is None:
                continue
            Q = np.asarray(xy, float) * 1000
            L = np.r_[0.0, np.cumsum(np.hypot(np.diff(Q[:, 0]), np.diff(Q[:, 1])))]
            tot = max(L[-1], 1e-6)
            o = {"hid": k, "nodo": s["nodo"], "tid": s.get("tid"), "punto": s.get("punto") or xy[-1]}
            mj = s.get("moja") or [0] * len(Q)
            for q in range(1, len(Q)):                    # la casa misma no es punta para otros (ni el agua)
                if q < len(mj) and mj[q]:
                    continue
                P.append(Q[q])
                resta.append(float(s["kmeq"]) * (1 - L[q] / tot))
                info.append(o)
        return {"P": np.asarray(P, float).reshape(-1, 2), "resta": np.asarray(resta, float), "info": info}

    def _sin_ciclo(self, otros, S, hid):
        """El índice sin los senderos que, siguiendo de vecino en vecino, llegan al camino pasando por 'hid'."""
        if not len(otros["P"]):
            return otros
        malos = set()
        for k in {o["hid"] for o in otros["info"]}:
            c, n = k, 0
            while c is not None and n < 60:
                if c == hid:
                    malos.add(k)
                    break
                c = S.get(c, {}).get("via")
                n += 1
        if not malos:
            return otros
        ok = np.array([o["hid"] not in malos for o in otros["info"]], bool)
        return {"P": otros["P"][ok], "resta": otros["resta"][ok], "info": [o for o, b in zip(otros["info"], ok) if b]}

    def _moja_sendero(self, s):
        """La marca de agua de cada vértice del sendero (los de antes no la traen: se mira en el mapa)."""
        xy = s.get("xy") or []
        if "moja" in s and len(s["moja"]) == len(xy):
            return s["moja"]
        if not xy:
            return []
        Q = np.asarray(xy, float) * 1000
        m = self._agua_canoa(Q[:, 0], Q[:, 1]).astype(int).tolist()
        m[0] = m[-1] = 0
        return m

    def _agua_canoa(self, xs, ys):
        """¿Los puntos [m] caen en agua que no se vadea (lago, mar o río de RIO_VADO_M o más)?"""
        dov, W = self._orilla_vis()
        ii = np.clip((np.asarray(ys, float) // self.dx).astype(int), 0, self.ny - 1)
        jj = np.clip((np.asarray(xs, float) // self.dx).astype(int), 0, self.nx - 1)
        return (dov[ii, jj] < 0.5) & (W[ii, jj] >= RIO_VADO_M)

    def _senderos_todos(self):
        urb = getattr(self, "casa_urb", {})              # en el casco se camina por las calles
        out = [s for k, s in getattr(self, "senderos_h", {}).items() if s.get("xy") and len(s["xy"]) >= 2 and k not in urb]
        return out + [s for s in getattr(self, "senderos_o", {}).values() if s.get("xy") and len(s["xy"]) >= 2]

    def _partes_sendero(self, s):
        """(pedazos en tierra, cruces en canoa): el sendero llega a la orilla, el agua se cruza en canoa (de la última
        tierra a la primera tierra del otro lado) y sigue."""
        xy, m = s["xy"], self._moja_sendero(s)
        if not any(m):
            return [xy], []
        piezas, cruces, cur, q = [], [], [xy[0]], 1
        while q < len(xy):
            if not m[q]:
                cur.append(xy[q])
                q += 1
                continue
            if len(cur) >= 2:
                piezas.append(cur)
            a = cur[-1]
            while q < len(xy) and m[q]:
                q += 1
            if q < len(xy):
                cruces.append([a, xy[q]])
                cur = [xy[q]]
                q += 1
            else:
                cur = []
        if len(cur) >= 2:
            piezas.append(cur)
        return piezas, cruces

    def senderos_xy(self):
        """Los senderos como polilíneas [[x, y] km] (para el mapa 2D), cortados en el agua."""
        out = []
        for s in self._senderos_todos():
            out += self._partes_sendero(s)[0]
        return out

    def senderos_canoa(self):
        """Los cruces en canoa de los senderos: [[x0, y0], [x1, y1]] km, de orilla a orilla (sin repetir)."""
        vistos, out = set(), []
        for s in self._senderos_todos():
            for a, b in self._partes_sendero(s)[1]:
                k = (round(a[0], 3), round(a[1], 3), round(b[0], 3), round(b[1], 3))
                if k in vistos or (k[2], k[3], k[0], k[1]) in vistos:
                    continue
                vistos.add(k)
                out.append([a, b])
        return out

    def senderos_vista(self):
        """Los senderos de las casas, como tramos [x0, y0, x1, y1] km (los mismos que cobra la economía), sin los
        tramos que van por el agua (en canoa)."""
        out = []
        for s in self._senderos_todos():
            for pz in self._partes_sendero(s)[0]:
                for a, b in zip(pz[:-1], pz[1:]):
                    out.append([a[0], a[1], b[0], b[1]])
        return out

    def _migrar_senderos_canoa(self):
        """Partidas de antes: los senderos que atravesaban agua que se ve se rehacen con el cruce en canoa."""
        if getattr(self, "sendero_canoa_v", 0) >= 1:
            return
        self.sendero_canoa_v = 1
        n = 0
        for s in list(getattr(self, "senderos_h", {}).values()) + list(getattr(self, "senderos_o", {}).values()):
            if not s.get("xy") or len(s["xy"]) < 2 or "moja" in s:
                continue
            Q = np.asarray(s["xy"], float) * 1000
            L = np.hypot(*np.diff(Q, axis=0).T)
            m = max(2, int(L.sum() // 4))                 # cada 4 m a lo largo del sendero
            d = np.r_[0, np.cumsum(L)]
            t = np.linspace(0, d[-1], m)
            if self._agua_canoa(np.interp(t, d, Q[:, 0]), np.interp(t, d, Q[:, 1])).any():
                s["sucio"] = True
                s["ver"] = -1
                n += 1
        if n and hasattr(self, "_geo_red"):
            self._actualizar_senderos(limite=10 ** 6)

    # ------------------------------------------------------------------ trabajo del convite
    def _capacidad(self, h):
        base = self._capacidad_base(h)
        return max(0.0, base - getattr(self, "convite", {}).get(h.id, 0.0))

    # ------------------------------------------------------------------ tráfico, trochas nuevas y obras
    def _trafico_mes(self):
        """Cada mes: senderos al día; la carga de cada casa viaja por el grafo (sendero + caminos + monte) a su mercado
        y lo de exportar a la puerta; cada camino suma su tráfico; donde mucha carga cruza el monte, o un pueblo queda
        lejos de la red, se pide una trocha; las trochas en obra avanzan con el convite."""
        self._red_lista()
        if not hasattr(self, "pred"):
            return
        n_s = self._actualizar_senderos()
        reparados = False
        for t in self._abiertos().values():               # cortes que ya se repararon
            if t.get("cortado", -1) != -1 and t["cortado"] <= self.semana:
                t["cortado"] = -1
                reparados = True
        if reparados:
            self._red_cambio()
        if n_s or reparados:
            self._recalcular_transporte()
        N = self.nyc * self.nxc
        cm, cg = np.zeros(N), np.zeros(N)
        quien = {}
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                c = self._origen_carga(self._sitio_carga(h))
                cm[c] += getattr(h, "carga_m", 0.0) * SEM
                cg[c] += getattr(h, "carga_g", 0.0) * SEM
                quien.setdefault(c, []).append(h.id)
        flujo = {}
        mer = self.mercado_de.ravel()
        n_p = len(self.puertas)

        agua_c0 = getattr(self, "_agua_c", None)
        pares = {}

        def caminar(c, m, kg):
            pr = self.pred[m]
            guard = 0
            entra = None
            while guard < 2000:
                p = pr[c]
                if p < 0:
                    break
                flujo[(int(c), int(p))] = flujo.get((int(c), int(p)), 0.0) + kg
                if agua_c0 is not None:                   # dónde la carga se embarca y se desembarca (para los muelles)
                    if not agua_c0[c] and agua_c0[p]:
                        entra = int(c)
                    elif agua_c0[c] and not agua_c0[p] and entra is not None:
                        k_ = (min(entra, int(p)), max(entra, int(p)))
                        pares[k_] = pares.get(k_, 0.0) + kg / 1000
                        entra = None
                c = p
                guard += 1
        for c in np.nonzero(cm > 1)[0]:
            caminar(int(c), int(mer[c]), cm[c])
        dE = [self._dE(k) if hasattr(self, "_dE") else 0.0 for k in range(n_p)]
        carga_p = {}
        for c in np.nonzero(cg > 1)[0]:
            q = int(np.argmin([self.km_mercado[k, c] + dE[k] for k in range(n_p)]))
            carga_p[q] = carga_p.get(q, 0.0) + cg[c] / 1000
            caminar(int(c), q, cg[c])
        self._cg = cg                                     # carga con el exterior por celda (kg/año), para las salidas
        self._carga_puerta = carga_p
        viejos = getattr(self, "_pares_canoa", {})
        self._pares_canoa = {k: 0.7 * viejos.get(k, 0.0) + 0.3 * pares.get(k, 0.0) for k in set(viejos) | set(pares)
                             if 0.7 * viejos.get(k, 0.0) + 0.3 * pares.get(k, 0.0) > 0.5}
        # tráfico de cada camino (t/año, promedio de sus aristas pesado por su largo) y carga por el monte
        suma = {}
        monte = {}
        canoa = 0.0
        agua_c = getattr(self, "_agua_c", None)
        at = getattr(self, "_arista_tramo", {})
        red_agua = getattr(self, "_aristas_agua_set", set())
        kg_agua = kg_tot = 0.0
        for (u, v), kg in flujo.items():
            d = at.get((u, v)) or at.get((v, u))
            kg_tot += kg
            if (u, v) in red_agua:                        # entre muelles o puertos: champán o vapor (fase 7)
                canoa += kg / 1000
                kg_agua += kg * 6                         # una arista de la red de agua es un tramo largo
                kg_tot += kg * 5
            elif d:
                tid, km = d
                e = suma.setdefault(tid, [0.0, 0.0])
                e[0] += kg / 1000 * km
                e[1] += km
            elif agua_c is not None and (agua_c[u] or agua_c[v]):
                canoa += kg / 1000                        # va en canoa: no pide trocha
                kg_agua += kg
            else:
                monte[(u, v)] = kg / 1000
        if canoa > 1 and "primera_canoa" not in self.hitos:
            self.hitos.add("primera_canoa")
            c0 = next(((u, v) for (u, v) in flujo if agua_c[u] or agua_c[v]), None)
            xy = self._cxy(c0[0]) if c0 else (None, None)
            self._noticia("caminos", "Los vecinos empiezan a pasar la carga en canoa: por el agua sale más barato que "
                                     "rodear por el monte.", *xy)
        self.carga_canoa_t = canoa
        self.frac_agua = 0.8 * getattr(self, "frac_agua", 0.0) + 0.2 * (kg_agua / kg_tot if kg_tot > 0 else 0.0)
        for tid, t in self._abiertos().items():
            e = suma.get(tid)
            nuevo = (e[0] / t["largo_km"]) if e and t["largo_km"] > 0 else 0.0
            t["trafico"] = 0.8 * t.get("trafico", 0.0) + 0.2 * nuevo
        self._obras_mes()
        self._pedir_trochas(monte, quien)
        self._pueblos_unidos()

    def _pueblos_unidos(self):
        """Nivel del camino que llega a cada pueblo (el mejor a menos de 300 m de su centro), con su noticia."""
        geo = self._geo_red()
        for a in self.asentamientos:
            if not a["vivo"]:
                continue
            x, y = (a["j"] + 0.5) * self.dx, (a["i"] + 0.5) * self.dx
            nivel = 0
            if geo["arbol"] is not None:
                for q in geo["arbol"].query_ball_point([x, y], PUEBLO_LEJOS_M):
                    t = self.trazados.get(geo["T"][q])
                    if t:
                        nivel = max(nivel, t["nivel"])
            if nivel >= 1 and a.get("camino", 0) < nivel:
                txt = f"{a['nombre']} queda unido a la red por {NIVELES_CAMINO[nivel]}."
                a.setdefault("historia", []).append((self.semana, txt))
                if nivel >= 2 or a.get("camino", 0) == 0:
                    self._noticia("caminos", txt, x / 1000, y / 1000)
            a["camino"] = nivel

    def _obras_mes(self):
        """Las trochas en obra avanzan con los jornales de sus familias (el convite del mes)."""
        self.convite = {}
        vivos = {h.id: h for h in self.hogares.values() if h.vivo}
        for tid in list(self.trazados):
            t = self.trazados[tid]
            if t.get("estado") != "construyendo":
                continue
            fam = [vivos[k] for k in t.get("aporta", []) if k in vivos]
            if not fam:
                t["sin_gente"] = t.get("sin_gente", 0) + 1
                if t["sin_gente"] > 24:
                    del self.trazados[tid]                  # nadie la terminó
                continue
            for h in fam:
                self.convite[h.id] = self.convite.get(h.id, 0.0) + CONVITE_SEM
            t["jornales_rest"] -= len(fam) * CONVITE_SEM * SEM / 12
            if t["jornales_rest"] <= 0:
                t["estado"] = "abierto"
                t["semana"] = self.semana
                self._red_cambio(t["xy"])
                self._recalcular_transporte()
                x, y = t["xy"][0]
                if "primera_trocha" not in self.hitos:
                    self.hitos.add("primera_trocha")
                    self._noticia("caminos", f"Los vecinos terminan la primera trocha del territorio: {t.get('nombre') or ''} "
                                             f"({_miles(t['largo_km'], 1)} km, a punta de convite).", x, y)
                elif t.get("tipo") == "empalme":
                    self._noticia("caminos", f"Queda abierto un empalme de {_miles(t['largo_km'], 1)} km: un pedazo de red "
                                             f"que estaba suelto queda unido a la red principal.", x, y)
                else:
                    self._noticia("caminos", f"Queda abierta la {t.get('nombre') or 'trocha'} ({_miles(t['largo_km'], 1)} km).", x, y)

    def _punto_red(self, x, y, c_ref=None):
        """El punto de la red (km) al que conviene llegar desde (x, y) km: el más cercano de los que quedan más cerca
        del mercado que c_ref (celda gruesa). Sin red: None."""
        geo = self._geo_red()
        if geo["arbol"] is None:
            return None
        P = geo["P"]
        d = np.hypot(P[:, 0] - x * 1000, P[:, 1] - y * 1000)
        if c_ref is not None:
            jj = np.clip((P[:, 0] / self.dx).astype(int), 0, self.nx - 1) // self.fc
            ii = np.clip((P[:, 1] / self.dx).astype(int), 0, self.ny - 1) // self.fc
            dm = self.km_mercado.min(axis=0)[ii * self.nxc + jj]
            d = np.where(dm < self.km_mercado.min(axis=0)[c_ref], d, d + 5000)
        q = int(np.argmin(d))
        return float(P[q, 0]) / 1000, float(P[q, 1]) / 1000

    def _pedir_trochas(self, monte, quien):
        """Pide al trazador las trochas que hacen falta: primero los pueblos lejos de la red (de mayor a menor), después
        las líneas de deseo (donde 30 t/año o más cruzan el monte por la misma franja)."""
        pend = self.trazos_pendientes = getattr(self, "trazos_pendientes", [])
        if len(pend) >= MAX_PENDIENTES:
            return
        en_obra = [t for t in self.trazados.values() if t.get("estado") == "construyendo"]
        ocupado = [(j.get("zona") or [0, 0]) for j in pend] + [t["xy"][0] for t in en_obra]

        ocupado += [[b[0], b[1]] for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana]

        _, arbol_ro = self._puntos_red_y_obra()           # caminos abiertos y trochas que se están abriendo

        def libre(x, y, r=1.0):
            if arbol_ro is not None and np.isfinite(arbol_ro.query([x * 1000, y * 1000], distance_upper_bound=PUEBLO_LEJOS_M)[0]):
                return False                              # ya pasa (o va a pasar) un camino cerca
            return all(math.hypot(x - a, y - b) > r for a, b in ocupado)
        # 1) pueblos
        for a in sorted((a for a in self.asentamientos if a["vivo"]), key=lambda a: -a["poblacion"]):
            if len(pend) >= MAX_PENDIENTES:
                return
            x, y = (a["j"] + 0.5) * self.dx / 1000, (a["i"] + 0.5) * self.dx / 1000
            if not libre(x, y):
                continue
            c = (a["i"] // self.fc) * self.nxc + a["j"] // self.fc
            dest = self._punto_red(x, y, c)
            nombre_d = None
            if dest is None:
                q = int(np.argmin([self.km_mercado[k, c] for k in range(len(self.puertas))]))
                dest, nombre_d = (self.puertas[q]["x"], self.puertas[q]["y"]), self.puertas[q]["nombre"]
            if math.hypot(dest[0] - x, dest[1] - y) < 0.05:
                continue
            fam = [h.id for h in self.hogares.values() if h.vivo and h.casa >= 0
                   and math.hypot(self._xy(h.casa)[0] - x, self._xy(h.casa)[1] - y) < 1.5]
            pend.append({"clave": f"p{a['id']}_{self.semana}", "tipo": "pueblo", "origen": [round(x, 4), round(y, 4)],
                         "destino": [round(dest[0], 4), round(dest[1], 4)], "nivel": 1, "zona": [x, y], "aporta": fam,
                         "nombre": f"{a['nombre']} – {nombre_d or 'la red'}"})
            ocupado.append([x, y])
        # 2) líneas de deseo
        fuertes = {k: t for k, t in monte.items() if t >= UMBRAL_CAMINO[1]}
        if not fuertes:
            return
        padre = {}

        def raiz(a):
            while padre.setdefault(a, a) != a:
                padre[a] = padre[padre[a]]
                a = padre[a]
            return a
        for u, v in fuertes:
            padre[raiz(u)] = raiz(v)
        comps = {}
        for u, v in fuertes:
            comps.setdefault(raiz(u), set()).update((u, v))
        dmin = self.km_mercado.min(axis=0)
        orden = sorted(comps.values(), key=lambda s: -sum(t for (u, v), t in fuertes.items() if u in s))
        for nodos in orden:
            if len(pend) >= MAX_PENDIENTES:
                return
            lejos = max(nodos, key=lambda c: dmin[c])
            # arranca donde están las casas de esa celda (o su centro)
            casas = [self.hogares[k] for k in quien.get(lejos, []) if k in self.hogares]
            if casas:
                xs = [self._xy(h.casa) for h in casas]
                x, y = float(np.mean([p[0] for p in xs])), float(np.mean([p[1] for p in xs]))
            else:
                x, y = self._cxy(lejos)
            if not libre(x, y):
                continue
            dest = self._punto_red(x, y, lejos)
            if dest is None:
                q = int(np.argmin([self.km_mercado[k, lejos] for k in range(len(self.puertas))]))
                dest = (self.puertas[q]["x"], self.puertas[q]["y"])
            if math.hypot(dest[0] - x, dest[1] - y) < 0.3:
                continue
            fam = sorted({k for c in nodos for k in quien.get(c, [])})
            a = self._asentamiento_cerca(int(y * 1000 // self.dx) * self.nx + int(x * 1000 // self.dx), 2.0)
            pend.append({"clave": f"d{lejos}_{self.semana}", "tipo": "deseo", "origen": [round(x, 4), round(y, 4)],
                         "destino": [round(dest[0], 4), round(dest[1], 4)], "nivel": 1, "zona": [x, y], "aporta": fam,
                         "nombre": f"trocha de {a['nombre']}" if a else "trocha de las fincas"})
            ocupado.append([x, y])

    def _pedir_trazados(self):
        """(La red nueva pide sus trazados en _trafico_mes.)"""
        return

    def guardar_trazado(self, job, ruta):
        """Lo devuelve el trabajador del servidor: el eje trazado (o None). Trocha nueva: queda en obra (convite). Mejora:
        el camino nuevo reemplaza al viejo (el viejo, si va por otro lado, queda de trocha)."""
        self._red_lista()
        self.trazos_pendientes = [j for j in getattr(self, "trazos_pendientes", []) if j["clave"] != job["clave"]]
        if job.get("tipo") == "tren":
            self._guardar_tren(job, ruta)
            return
        xy = (ruta or {}).get("xy_km")
        if not xy:
            xy = self._suavizar_escalera(self._ruta_rejilla(job["origen"], job["destino"]))
            ruta = None
        if (not xy or len(xy) < 2) and job.get("tipo") == "acceso":
            xy = [list(job["origen"]), list(job["destino"])]      # el acceso existe aunque no haya trazado posible
        if not xy or len(xy) < 2:
            return
        paso = max(1, len(xy) // 400)
        xy = xy[::paso] + ([xy[-1]] if (len(xy) - 1) % paso else [])
        r = {k: ruta[k] for k in ("xy_km", "perfil", "estructuras", "puentes_km", "alcantarillas_km", "largo_km") if k in ruta} if ruta else None
        tipo = job.get("tipo", "pueblo")
        if tipo == "acceso":
            if r is None or not (r.get("perfil") or {}).get("z_terreno"):
                r = self._ruta_de_eje(xy, r)
            self._guardar_acceso(job, xy, r)
            return
        if tipo != "mejora":
            # empalma con el primer camino que toca (no corre en paralelo) y no se mete al agua que no se vadea
            Q0 = np.asarray(xy, float)
            L0 = float(np.hypot(np.diff(Q0[:, 0]), np.diff(Q0[:, 1])).sum())
            xy0 = xy
            xy, motivo = self._recortar_trocha(xy)
            if xy is None and tipo == "salida" and motivo == "agua":
                xy = xy0                                  # el camino de un puerto arranca en la orilla: se hace entero
            if xy is None:
                # el origen ya está junto a un camino o solo se llega por agua: esa zona no vuelve a pedir en un año
                x0, y0 = job["origen"]
                self.red_bloqueo = [b for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana] + [[x0, y0, self.semana + SEM]]
                return
            # el perfil del trazador se recorta al eje nuevo (o se hace con el terreno si no hubo trazador): así la vista
            # 3D y el minimapa dibujan también las trochas recortadas o de la rejilla
            r = self._ruta_de_eje(xy, r)
            # una trocha que da una vuelta enorme no la abre nadie: esa zona espera un año antes de volver a pedir
            Q = np.asarray(xy, float)
            L = float(np.hypot(np.diff(Q[:, 0]), np.diff(Q[:, 1])).sum())
            recta = math.hypot(xy[-1][0] - xy[0][0], xy[-1][1] - xy[0][1])
            if L > max(3.0 * recta, recta + 1.5):
                self.red_bloqueo = [b for b in getattr(self, "red_bloqueo", []) if b[2] > self.semana] + [[xy[0][0], xy[0][1], self.semana + SEM]]
                return
        if r is None or not (r.get("perfil") or {}).get("z_terreno"):
            r = self._ruta_de_eje(xy, r)                 # sin trazador: perfil del terreno (para el 3D y el minimapa)
        if tipo == "mejora":
            viejo = self.trazados.get(job.get("reemplaza"))
            nuevo = self._tramo_de(xy, job["nivel"], job.get("nombre"), viejo.get("tipo", "pueblo") if viejo else "pueblo", ruta=r)
            nuevo["trafico"] = viejo["trafico"] if viejo else 0.0
            nid = self._nuevo_id()
            self.trazados[nid] = nuevo
            if viejo is not None:
                viejo.pop("mejorando", None)
                if self._parecidos(viejo["xy"], xy, tol_m=150.0):   # si va casi por el mismo sitio, el viejo se borra (no queda en paralelo)
                    del self.trazados[job["reemplaza"]]
                else:
                    viejo["nivel"] = 1                        # el trazado viejo queda de atajo
                    viejo["tipo"] = "atajo"
            self._soldar_puntas(nid)
            self._red_cambio(xy)
            self._recalcular_transporte()
            return
        if tipo == "salida":                            # camino de una salida nueva (fase 7)
            self._abrir_camino_salida(job, xy, r)
            return
        if tipo == "fomento":                           # camino del municipio: queda abierto de una vez (fase 6)
            self._abrir_fomento(job, xy, r)
            return
        t = self._tramo_de(xy, 1, job.get("nombre"), tipo, ruta=r, estado="construyendo")
        t["aporta"] = list(job.get("aporta", []))
        t["jornales_rest"] = t["largo_km"] * JORNALES_KM_TROCHA * (1 + 4 * t["pend"])
        t["jornales_tot"] = t["jornales_rest"]
        nid = self._nuevo_id()
        self.trazados[nid] = t
        self._soldar_puntas(nid)
        x, y = xy[0]
        if t["aporta"]:
            self._noticia("caminos", f"Las familias de {job.get('nombre', 'la zona').replace('trocha de ', '')} empiezan a abrir una trocha "
                                     f"de {_miles(t['largo_km'], 1)} km: les tomará unos {_miles(t['jornales_tot'], 0)} jornales.", x, y)

    def _pedir_acceso(self):
        """La puerta no es un teletransporte: una vía la une con el mundo de afuera. Un camino de herradura (parada de
        mulas o puerto) o un ferrocarril (estación) que va de la puerta al borde del mapa por donde se llega más fácil;
        en una isla, a la costa más cercana, con un muelle en la punta. La traza el trazador como cualquier camino."""
        self._red_lista()                                 # (la conversión de la red vacía la cola: va antes)
        if not self.puertas or any(t.get("acceso") for t in getattr(self, "trazados", {}).values()):
            return
        if any(j.get("tipo") == "acceso" for j in getattr(self, "trazos_pendientes", [])):
            return
        pu = self.puertas[0]
        if str(pu.get("tipo", "")).startswith("puerto"):
            return                                        # al puerto se llega por el agua
        i0, j0 = int(pu["i"]), int(pu["j"])
        tierra = (self.uso != AGUA_U) & (self.uso != ROCA_U)
        b = max(1, self._borde_celdas())
        borde = np.zeros(tierra.shape, bool)
        borde[:b + 1, :] = borde[-b - 1:, :] = True
        borde[:, :b + 1] = borde[:, -b - 1:] = True
        isla = not (borde & tierra).any()
        if isla:
            # costa: tierra junto al mar o a un lago grande
            from scipy.ndimage import binary_dilation
            mar = ((self.uso == AGUA_U) | np.asarray(self.agua, bool)) & (np.asarray(self.strahler) <= 0)
            meta = tierra & binary_dilation(mar)
            if not meta.any():                            # costa toda de roca: el muelle va donde se pueda
                meta = (self.uso != AGUA_U) & binary_dilation(mar)
        else:
            meta = borde & tierra & (np.minimum(self.pend, 9) < 0.8)
            if not meta.any():
                meta = borde & tierra
        ii, jj = np.nonzero(meta)
        if not len(ii):
            return
        d = np.hypot(ii - i0, jj - j0)
        q = int(np.argmin(d))
        if d[q] < 2:                                      # la puerta ya está en el borde, o es el puerto en la costa
            return
        tren = pu.get("tipo") == "estacion" and not isla
        terminal = pu.get("tipo") == "terminal" and not isla
        dest = [round(float(jj[q] + 0.5) * self.dx / 1000, 4), round(float(ii[q] + 0.5) * self.dx / 1000, 4)]
        job = {"clave": "acceso", "tipo": "acceso", "origen": [round(pu["x"], 4), round(pu["y"], 4)], "destino": dest,
               "nivel": 4 if tren else 3 if terminal else 2,
               "nombre": ("ferrocarril de " if tren else "carretera de " if terminal else "camino real de ") + pu.get("lugar", ""),
               "zona": [pu["x"], pu["y"]], "aporta": [], "tren": tren, "puerto": isla}
        if tren:
            job["via"] = VIA_TREN
        self.trazos_pendientes = [job] + list(getattr(self, "trazos_pendientes", []))

    def _guardar_acceso(self, job, xy, r):
        """La vía de acceso queda abierta de una vez: la hicieron afuera, antes de que llegara nadie."""
        tren = bool(job.get("tren"))
        t = self._tramo_de(xy, job["nivel"], job.get("nombre"), "acceso", ruta=r)
        t["acceso"] = True
        if tren:
            t["tren"] = True
            t["via"] = dict(VIA_TREN)
        nid = self._nuevo_id()
        self.trazados[nid] = t
        x, y = xy[-1]
        if job.get("puerto"):
            self.muelle = {"x": x, "y": y, "nombre": f"Muelle de {self.puertas[0].get('lugar', '')}".strip()}
            self._noticia("caminos", f"Un {('ferrocarril' if tren else 'camino de herradura')} de {_miles(t['largo_km'], 1)} km une "
                                     f"{al_de(self.puertas[0]['nombre'], '')} con el muelle, donde atracan los barcos que traen y llevan todo.", x, y)
        else:
            self._noticia("caminos", (f"El ferrocarril llega {al_de(self.puertas[0]['nombre'], 'a')} desde afuera: {_miles(t['largo_km'], 1)} km de "
                                      "línea hasta el borde del territorio." if tren else
                                      f"La carretera por donde llegan los buses y camiones {al_de(self.puertas[0]['nombre'], 'a')}: "
                                      f"{_miles(t['largo_km'], 1)} km carreteables hasta el borde del territorio."
                                      if self.puertas[0].get("tipo") == "terminal" else
                                      f"El camino real que trae a los colonos llega {al_de(self.puertas[0]['nombre'], 'a')}: "
                                      f"{_miles(t['largo_km'], 1)} km de camino de herradura hasta el borde del territorio."), x, y)
        self._soldar_puntas(nid)
        self._red_cambio(xy)
        self._recalcular_transporte()

    def _ruta_de_eje(self, xy, vieja=None, desplazar_km=0.0, ancho_m=None):
        """Ruta con perfil para un eje recortado, soldado o sin trazador (la que dibuja la vista 3D y el minimapa): la
        rasante sigue el terreno, salvo donde sirve la de la ruta del trazador ('vieja', medida desde el mismo origen
        corrido 'desplazar_km'), y conserva sus puentes y obras dentro del largo nuevo."""
        Q = np.asarray(xy, float) * 1000.0
        pts, d = [Q[0]], [0.0]
        for a, b in zip(Q[:-1], Q[1:]):
            L = float(math.hypot(*(b - a)))
            n = max(1, int(math.ceil(L / max(self.dx, 5.0))))
            for k in range(1, n + 1):
                pts.append(a + (b - a) * k / n)
                d.append(d[-1] + L / n)
        pts, d = np.array(pts), np.array(d) / 1000.0
        jj = np.clip((pts[:, 0] / self.dx).astype(int), 0, self.nx - 1)
        ii = np.clip((pts[:, 1] / self.dx).astype(int), 0, self.ny - 1)
        zt = np.asarray(self.z, float)[ii, jj]
        z = zt.copy()
        r = {}
        if vieja and vieja.get("perfil") and vieja["perfil"].get("d_km"):
            pv = vieja["perfil"]
            dv = np.asarray(pv["d_km"], float) + desplazar_km
            zv = np.asarray(pv.get("z") or pv.get("z_terreno"), float)
            dentro = (d >= dv[0]) & (d <= dv[-1])
            z[dentro] = np.interp(d[dentro], dv, zv)
            r = {k: v for k, v in vieja.items() if k not in ("xy_km", "perfil", "estructuras", "puentes_km", "alcantarillas_km")}
            fin = float(d[-1])
            r["estructuras"] = [dict(e, d0_km=round(e["d0_km"] + desplazar_km, 4), d1_km=round(e["d1_km"] + desplazar_km, 4))
                                for e in vieja.get("estructuras", []) if e["d1_km"] + desplazar_km <= fin and e["d0_km"] + desplazar_km >= -1e-6]
            r["puentes_km"] = [[round(a + desplazar_km, 4), round(b + desplazar_km, 4)] for a, b in vieja.get("puentes_km", [])
                               if b + desplazar_km <= fin and a + desplazar_km >= -1e-6]
            r["alcantarillas_km"] = [[round(q[0] + desplazar_km, 4), round(q[1] + desplazar_km, 4)] + list(q[2:])
                                     for q in vieja.get("alcantarillas_km", []) if q[1] + desplazar_km <= fin and q[0] + desplazar_km >= -1e-6]
            r["puentes"] = len(r["puentes_km"])
        else:
            r = {"metodo": "optima", "factible": True, "estructuras": [], "puentes_km": [], "alcantarillas_km": [], "puentes": 0,
                 "tuneles": 0, "alcantarillas": 0, "puentes_v": vieja.get("puentes_v") if vieja else None}
        dz = np.diff(z)
        r.update({"xy_km": np.round(pts / 1000.0, 4).tolist(),
                  "perfil": {"d_km": np.round(d, 4).tolist(), "z": np.round(z, 2).tolist(), "z_terreno": np.round(zt, 2).tolist()},
                  "largo_km": round(float(d[-1]), 4), "subida_m": round(float(dz[dz > 0].sum()), 2),
                  "bajada_m": round(float(-dz[dz < 0].sum()), 2)})
        if r.get("puentes_v") is None:
            r.pop("puentes_v", None)
        if ancho_m is not None:
            self._puentes_en_agua(r, ancho_m)
        return r

    def _rasante_razonable(self, r, ancho_m=6.0, solo_viaductos=False):
        """Un sendero o camino de herradura (menos de 3 m) sigue el terreno: sin viaductos, túneles ni terraplenes (sus
        puentes sobre el agua los vuelve a poner _puentes_en_agua). En una vía mayor, un relleno de más de 12 m sin obra
        (que en 3D se veía como un dique de tierra atravesando el valle) pasa a ser viaducto. Cambia r en su lugar."""
        pf = r.get("perfil") or {}
        d, z = pf.get("d_km"), pf.get("z")
        if not d or not z:
            return r
        d = np.asarray(d, float)
        z = np.asarray(z, float)
        zt = np.asarray(pf.get("z_terreno") or z, float)
        if ancho_m < 3.0 and not solo_viaductos:
            r["estructuras"] = []
            r["puentes_km"], r["puentes"] = [], 0
            r["tuneles"] = 0
            pf["z"] = np.round(zt, 2).tolist()
            r["perfil"] = pf
            return r
        obra = np.zeros(len(d), bool)
        for e in r.get("estructuras", []):
            obra |= (d >= e["d0_km"] - 1e-6) & (d <= e["d1_km"] + 1e-6)
        alto = ((z - zt) > 12.0) & ~obra
        nuevos = []
        q = 0
        while q < len(d):
            if not alto[q]:
                q += 1
                continue
            q1 = q
            while q1 + 1 < len(d) and alto[q1 + 1]:
                q1 += 1
            a, b = max(0, q - 1), min(len(d) - 1, q1 + 1)
            if d[b] > d[a]:
                nuevos.append({"tipo": "viaducto", "d0_km": round(float(d[a]), 4), "d1_km": round(float(d[b]), 4), "auto": True})
            q = q1 + 1
        if nuevos:
            r["estructuras"] = sorted(r.get("estructuras", []) + nuevos, key=lambda e: e["d0_km"])
        return r

    def _limpiar_puentes_secos(self, r, ancho_m=6.0):
        """Puentes sin agua que se vea debajo (sobre un hilo de agua, o de reglas anteriores): en un sendero o camino de
        herradura (menos de 3 m) se quitan y la rasante vuelve al terreno en todo el camino (un camino de mula no lleva
        viaductos); en una vía mayor, si salva un valle (tablero a más de 12 m del suelo) queda como viaducto, y si no
        se quita y la rasante vuelve al terreno en el vano y sus accesos. Cambia r en su lugar; devuelve si cambió."""
        pf = r.get("perfil") or {}
        xy, d, z = r.get("xy_km"), pf.get("d_km"), pf.get("z")
        if not xy or not d or not z or len(xy) != len(d):
            return False
        dov, _ = self._orilla_vis()
        P = np.asarray(xy, float) * 1000.0
        d = np.asarray(d, float)
        z = np.asarray(z, float)
        zt = np.asarray(pf.get("z_terreno") or z, float)
        ii = np.clip((P[:, 1] / self.dx).astype(int), 0, self.ny - 1)
        jj = np.clip((P[:, 0] / self.dx).astype(int), 0, self.nx - 1)
        dv = dov[ii, jj]
        cambio = False
        nuevas = []
        trocha = ancho_m < 3.0
        for e in r.get("estructuras", []):
            if e.get("tipo") != "puente":
                nuevas.append(e)
                continue
            s_ = (d >= e["d0_km"] - 1e-6) & (d <= e["d1_km"] + 1e-6)
            mojado = bool(s_.any() and (dv[s_] < 1.0).any())
            if mojado:
                nuevas.append(e)
                continue
            cambio = True
            alto = float((z[s_] - zt[s_]).max()) if s_.any() else 0.0
            if not trocha and alto > 12.0:
                nuevas.append(dict(e, tipo="viaducto"))
                continue
            if not trocha:                                       # el vano y sus accesos vuelven al terreno
                k0, k1 = int(np.argmax(s_)), len(s_) - 1 - int(np.argmax(s_[::-1]))
                lo = max(0, int(np.searchsorted(d, d[k0] - 0.08)))
                hi = min(len(d) - 1, int(np.searchsorted(d, d[k1] + 0.08)))
                z[lo:hi + 1] = np.minimum(z[lo:hi + 1], np.maximum(zt[lo:hi + 1], z[lo:hi + 1] - np.maximum(0, z[lo:hi + 1] - zt[lo:hi + 1])))
        if not cambio:
            return False
        r["estructuras"] = nuevas
        if trocha:
            z = zt.copy()
            r["estructuras"] = [e for e in nuevas if e.get("tipo") == "puente"]
        r["puentes_km"] = [[e["d0_km"], e["d1_km"]] for e in r["estructuras"] if e.get("tipo") == "puente"]
        r["puentes"] = len(r["puentes_km"])
        pf["z"] = np.round(z, 2).tolist()
        r["perfil"] = pf
        return True

    def _sacar_del_cauce(self, r, ancho_m=6.0):
        """Un camino que corre a lo largo del río por dentro del agua que se ve (un río ancho se guarda en una celda,
        pero se dibuja con su ancho real) se corre a la orilla: el tramo mojado pasa a la orilla por donde entra el
        camino; si sale por la otra orilla, cruza por lo más angosto (después el puente lo pone _puentes_en_agua). Un
        cruce normal (no más largo que 1,6 veces el ancho del agua más 30 m) no se toca. La rasante del tramo nuevo
        sigue el terreno; las obras de antes y de después se conservan. Cambia r en su lugar; devuelve si cambió."""
        from scipy.ndimage import distance_transform_edt, label
        pf = r.get("perfil") or {}
        xy, d, z = r.get("xy_km"), pf.get("d_km"), pf.get("z")
        if not xy or not d or not z or len(xy) != len(d) or len(d) < 4:
            return False
        dov, Wn = self._orilla_vis()
        P = np.asarray(xy, float) * 1000.0
        d = np.asarray(d, float)
        z = np.asarray(z, float)
        zt = np.asarray(pf.get("z_terreno") or z, float)
        n = len(P)
        ii = np.clip((P[:, 1] / self.dx).astype(int), 0, self.ny - 1)
        jj = np.clip((P[:, 0] / self.dx).astype(int), 0, self.nx - 1)
        w = dov[ii, jj] < 0.5
        tramos = []
        q = 0
        while q < n:
            if not w[q]:
                q += 1
                continue
            q1 = q
            while q1 + 1 < n and w[q1 + 1]:
                q1 += 1
            a, b = q - 1, q1 + 1
            q = q1 + 1
            if a < 0:
                continue                                  # empieza en el agua: no hay orilla de entrada
            fin = b >= n                                  # termina en el agua (empalma allí con otro camino)
            b = min(b, n - 1)
            Lr = (d[b] - d[a]) * 1000.0
            Wm = float(min(Wn[ii[a + 1:b + 1], jj[a + 1:b + 1]].max(), 125.0))
            if Lr > 1.6 * Wm + 30.0 and Lr > 45.0:
                tramos.append((a, b, fin))
        if not tramos:
            return False
        thr = ancho_m / 2 + 10.0                          # el camino de la orilla, con 10 m de tierra hasta el agua

        def suave(Q):
            if len(Q) < 5:
                return Q
            for _ in range(6):
                Q = np.vstack([Q[0], (Q[:-2] + 2 * Q[1:-1] + Q[2:]) / 4, Q[-1]])
            return Q
        piezas = []                                       # (xy [m], d [km] nuevas, z, zt)
        deltas = []                                       # corrimiento de cada tramo [km]
        ini, corr = 0, 0.0
        for a, b, fin in tramos:
            piezas.append((P[ini:a + 1], d[ini:a + 1] + corr, z[ini:a + 1], zt[ini:a + 1]))
            R = P[a:b + 1] if not fin else np.vstack([P[a:b + 1], P[b:b + 1]])
            pad = 250.0
            i0 = max(0, int((R[:, 1].min() - pad) // self.dx)); i1 = min(self.ny, int((R[:, 1].max() + pad) // self.dx) + 1)
            j0 = max(0, int((R[:, 0].min() - pad) // self.dx)); j1 = min(self.nx, int((R[:, 0].max() + pad) // self.dx) + 1)
            lab, nl = label(dov[i0:i1, j0:j1] >= thr)
            if nl:                                        # las islas chicas del río no son orilla
                tam = np.bincount(lab.ravel())
                chicas = np.nonzero(tam < 40)[0]
                chicas = chicas[chicas > 0]
                if len(chicas):
                    lab[np.isin(lab, chicas)] = 0
                nl = int((np.bincount(lab.ravel())[1:] > 0).sum())
            nuevo = R[1:-1]
            if nl:
                cerca = None

                def celda(pt):
                    return (min(max(int(pt[1] // self.dx) - i0, 0), lab.shape[0] - 1),
                            min(max(int(pt[0] // self.dx) - j0, 0), lab.shape[1] - 1))

                def comp_de(pt):
                    nonlocal cerca
                    ci, cj = celda(pt)
                    if lab[ci, cj]:
                        return lab[ci, cj]
                    if cerca is None:
                        cerca = distance_transform_edt(lab == 0, return_indices=True)[1]
                    return lab[cerca[0][ci, cj], cerca[1][ci, cj]]

                def proyectar(L):
                    pi_, pj_ = distance_transform_edt(lab != L, return_indices=True)[1]
                    ci = np.clip((R[1:-1, 1] // self.dx).astype(int) - i0, 0, lab.shape[0] - 1)
                    cj = np.clip((R[1:-1, 0] // self.dx).astype(int) - j0, 0, lab.shape[1] - 1)
                    return np.column_stack([(pj_[ci, cj] + j0 + 0.5) * self.dx, (pi_[ci, cj] + i0 + 0.5) * self.dx])
                la, lb = comp_de(P[a]), (comp_de(P[a]) if fin else comp_de(P[b]))
                A_ = proyectar(la)
                if fin:                                   # la punta va a la orilla de entrada (luego se reempalma)
                    nuevo = suave(np.vstack([P[a], A_]))[1:]
                elif la == lb:
                    nuevo = suave(np.vstack([P[a], A_, P[b]]))[1:-1]
                else:
                    B_ = proyectar(lb)
                    k = int(np.argmin(np.hypot(*(A_ - B_).T)))
                    nuevo = np.vstack([suave(np.vstack([P[a], A_[:k + 1]]))[1:], suave(np.vstack([B_[k:], P[b]]))[:-1]])
            Q = np.vstack([P[a], nuevo] + ([] if fin else [P[b]]))
            keep = [0]                                    # cada 8 m o más (sin puntos repetidos)
            for k in range(1, len(Q)):
                if math.hypot(*(Q[k] - Q[keep[-1]])) >= 8.0 or k == len(Q) - 1:
                    keep.append(k)
            Q = Q[keep]
            dens = [Q[0]]                                 # y ningún tramo de más de 10 m (el cruce lleva puntos)
            for k in range(1, len(Q)):
                L_ = math.hypot(*(Q[k] - Q[k - 1]))
                m_ = int(L_ // 10.0)
                for s_ in range(1, m_ + 1):
                    if s_ / (m_ + 1) < 1:
                        dens.append(Q[k - 1] + (Q[k] - Q[k - 1]) * s_ / (m_ + 1))
                dens.append(Q[k])
            Q = np.asarray(dens)
            dd = np.r_[0.0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))] / 1000.0
            zq = np.asarray(self.z, float)[np.clip((Q[:, 1] / self.dx).astype(int), 0, self.ny - 1),
                                           np.clip((Q[:, 0] / self.dx).astype(int), 0, self.nx - 1)]
            if fin:
                piezas.append((Q[1:], d[a] + corr + dd[1:], zq[1:], zq[1:]))
                ini = n
                deltas.append(0.0)
                break
            piezas.append((Q[1:-1], d[a] + corr + dd[1:-1], zq[1:-1], zq[1:-1]))
            delta = float(dd[-1]) - float(d[b] - d[a])
            deltas.append(delta)
            corr += delta
            ini = b
        if ini < n:
            piezas.append((P[ini:], d[ini:] + corr, z[ini:], zt[ini:]))

        def ajustar(x0, x1):
            c = 0.0
            for (a, b, fin), dl in zip(tramos, deltas):
                if fin and x1 > d[a] + 1e-6:
                    return None
                if x1 > d[a] + 1e-6 and x0 < d[b] - 1e-6:
                    return None                           # la obra caía en el tramo movido
                if x0 >= d[b] - 1e-6:
                    c += dl
            return round(x0 + c, 4), round(x1 + c, 4)
        estr = []
        for e in r.get("estructuras", []):
            m = ajustar(e["d0_km"], e["d1_km"])
            if m:
                estr.append(dict(e, d0_km=m[0], d1_km=m[1]))
        r["estructuras"] = estr
        r["puentes_km"] = [list(m) for m in (ajustar(x[0], x[1]) for x in r.get("puentes_km", [])) if m]
        r["alcantarillas_km"] = [list(m) + list(x[2:]) for x in r.get("alcantarillas_km", []) for m in [ajustar(x[0], x[1])] if m]
        r["puentes"] = len(r["puentes_km"])
        nP = np.concatenate([p_[0] for p_ in piezas])
        nd = np.concatenate([p_[1] for p_ in piezas])
        z_ = np.concatenate([p_[2] for p_ in piezas])
        zt_ = np.concatenate([p_[3] for p_ in piezas])
        r["xy_km"] = np.round(nP / 1000.0, 4).tolist()
        pf["d_km"] = np.round(nd, 4).tolist()
        pf["z"] = np.round(z_, 2).tolist()
        pf["z_terreno"] = np.round(zt_, 2).tolist()
        r["perfil"] = pf
        r["largo_km"] = round(float(nd[-1]), 4)
        dz = np.diff(z_)
        r["subida_m"] = round(float(dz[dz > 0].sum()), 2)
        r["bajada_m"] = round(float(-dz[dz < 0].sum()), 2)
        return True

    @staticmethod
    def _es_escalera(xy):
        """¿El eje [[x, y] km] es una escalera de la rejilla gruesa (tramos rectos en cruz de 100 m o más con esquinas de
        90°)? Así sale el trazado de respaldo cuando el trazador no encuentra ruta."""
        if not xy or len(xy) < 4:
            return False
        P = np.asarray(xy, float) * 1000
        S = np.diff(P, axis=0)
        L = np.hypot(S[:, 0], S[:, 1])
        if L.sum() < 300:
            return False
        recto = (np.minimum(np.abs(S[:, 0]), np.abs(S[:, 1])) < 0.05 * np.maximum(L, 1e-6)) & (L >= 100)
        u = S / np.maximum(L, 1e-6)[:, None]
        esquinas = int((np.abs((u[:-1] * u[1:]).sum(axis=1)) < 0.2).sum())
        return L[recto].sum() >= 0.6 * L.sum() and esquinas >= 2

    def _suavizar_escalera(self, xy):
        """Un eje en escalera (ver _es_escalera) se vuelve un camino que va derecho a donde va: por los puntos medios
        de sus escalones, redondeado (Chaikin) y cada 10 m. Las puntas no se mueven. Otro eje se devuelve igual."""
        if not self._es_escalera(xy):
            return xy
        P = np.asarray(xy, float)
        Q = np.vstack([P[0], (P[:-1] + P[1:]) / 2, P[-1]])
        for _ in range(4):
            R = [Q[0]]
            for a, b in zip(Q[:-1], Q[1:]):
                R += [0.75 * a + 0.25 * b, 0.25 * a + 0.75 * b]
            R.append(Q[-1])
            Q = np.asarray(R)
        d = np.r_[0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
        s = np.linspace(0, d[-1], max(2, int(d[-1] / 0.01) + 1))
        out = np.column_stack([np.interp(s, d, Q[:, 0]), np.interp(s, d, Q[:, 1])])
        return [[round(float(x), 4), round(float(y), 4)] for x, y in out]

    def _arreglar_agua(self, t, k=None):
        """Todo lo del agua para el camino t (dict de trazados): puentes secos fuera, fuera del cauce, puentes donde
        cruza. Si su eje cambió, se rehacen su eje, sus aristas y su largo. Devuelve si el eje cambió."""
        r = t.get("ruta")
        if not r or not (r.get("perfil") or {}).get("z"):
            return False
        ancho = float((t.get("via") or {}).get("ancho_m", 6.0))
        self._rasante_razonable(r, ancho)
        self._limpiar_puentes_secos(r, ancho)
        movio = self._sacar_del_cauce(r, ancho)
        if movio:
            self._limpiar_puentes_secos(r, ancho)
        self._puentes_en_agua(r, ancho, self._puntas_unidas(t["xy"], k) if t.get("xy") else (False, False))
        self._rasante_razonable(r, ancho, solo_viaductos=True)
        if movio:
            xy = r["xy_km"]
            paso_ = max(1, len(xy) // 400)
            t["xy"] = [list(p_) for p_ in xy[::paso_]] + ([list(xy[-1])] if (len(xy) - 1) % paso_ else [])
            t["aristas"], largo, subida = self._aristas_de(t["xy"])
            t["largo_km"] = round(largo, 3)
            t["pend"] = round(subida / max(largo * 1000, 1.0), 4)
        return movio

    def _quitar_puentes_auto(self, r):
        """Quita los puentes que puso _puentes_en_agua (no los del trazador); el perfil queda como estaba."""
        auto = [(e["d0_km"], e["d1_km"]) for e in r.get("estructuras", []) if e.get("auto")]
        if not auto:
            return r
        r["estructuras"] = [e for e in r["estructuras"] if not e.get("auto")]
        r["puentes_km"] = [pk for pk in r.get("puentes_km", []) if (pk[0], pk[1]) not in auto]
        r["puentes"] = len(r["puentes_km"])
        return r

    def _recortar_puntas_mojadas(self):
        """Las trochas que terminan dentro del agua que se ve, sin llegar a un muelle o puerto (a 80 m), se recortan hasta
        la orilla, salvo que empalmen allí con otro camino tras un tramo mojado corto (30 m o menos: dos trochas que se
        juntan en un río angosto). Las vías de acceso, salidas y el tren no se tocan."""
        dov, _ = self._orilla_vis()
        try:
            muelles = [(o["x"], o["y"]) for o in self.obras_vista() if o.get("tipo") in ("muelle", "puerto_rio", "puerto_mar")]
        except Exception:
            muelles = []
        cambio = False
        for k, t in list(self.trazados.items()):
            r = t.get("ruta") or {}
            xy = r.get("xy_km")
            if (not xy or len(xy) < 3 or t.get("acceso") or t.get("tipo") in ("acceso", "salida")
                    or (t.get("via") or {}).get("tipo_via") == "ferrocarril" or t.get("tren")):
                continue
            P = np.asarray(xy, float)
            ii = np.clip((P[:, 1] * 1000 // self.dx).astype(int), 0, self.ny - 1)
            jj = np.clip((P[:, 0] * 1000 // self.dx).astype(int), 0, self.nx - 1)
            seco = dov[ii, jj] >= 3.0
            if seco[0] and seco[-1]:
                continue
            unidas = self._puntas_unidas(t["xy"], k)
            a, b = 0, len(P) - 1
            for lado in (0, 1):
                q = 0 if lado == 0 else len(P) - 1
                if seco[q]:
                    continue
                if unidas[lado]:                          # empalma en el agua: se queda solo si el tramo mojado es corto
                    q2 = q
                    while 0 <= q2 < len(P) and not seco[q2]:
                        q2 += 1 if lado == 0 else -1
                    q2 = min(max(q2, 0), len(P) - 1)
                    dd2 = r["perfil"]["d_km"] if r.get("perfil") else None
                    if dd2 is None or abs(dd2[q2] - dd2[q]) <= 0.03:
                        continue
                if any(math.hypot(P[q, 0] - mx, P[q, 1] - my) < 0.08 for mx, my in muelles):
                    continue
                paso = 1 if lado == 0 else -1
                while 0 <= q < len(P) and not seco[q]:
                    q += paso
                if lado == 0:
                    a = q
                else:
                    b = q
            if (a, b) == (0, len(P) - 1) or b - a < 3:
                continue
            nuevo = P[a:b + 1].tolist()
            d0 = float(r["perfil"]["d_km"][a]) if r.get("perfil") else 0.0
            ru = self._ruta_de_eje(nuevo, r, -d0)
            self._puentes_en_agua(ru, float((t.get("via") or {}).get("ancho_m", 6.0)), self._puntas_unidas(nuevo, k))
            paso_ = max(1, len(nuevo) // 400)
            t["xy"] = [[round(x, 4), round(y, 4)] for x, y in nuevo[::paso_]] + ([[round(nuevo[-1][0], 4), round(nuevo[-1][1], 4)]] if (len(nuevo) - 1) % paso_ else [])
            t["ruta"] = ru
            t["aristas"], largo, subida = self._aristas_de(t["xy"])
            t["largo_km"] = round(largo, 3)
            t["pend"] = round(subida / max(largo * 1000, 1.0), 4)
            cambio = True
        if cambio:
            self._red_cambio()
            if hasattr(self, "_recalcular_transporte"):
                try:
                    self._recalcular_transporte()
                except Exception:
                    pass
        return cambio

    def _puntas_unidas(self, xy, excluir=None):
        """¿Cada punta del eje [[x, y] km] empalma con otro camino (a 15 m o menos)? (inicio, fin)."""
        out = []
        for pt in (xy[0], xy[-1]):
            ok = False
            for k, t in getattr(self, "trazados", {}).items():
                if k == excluir or not t.get("xy") or len(t["xy"]) < 2 or t.get("xy") is xy:
                    continue
                Q = np.asarray(t["xy"], float)
                if np.hypot(Q[:, 0] - pt[0], Q[:, 1] - pt[1]).min() * 1000 <= 15.0:
                    ok = True
                    break
            out.append(ok)
        return tuple(out)

    def _puentes_en_agua(self, r, ancho_m=6.0, puntas=(False, False)):
        """Donde el eje pasa sobre agua que se ve (lago, mar o un cauce de 3 m o más, con su ancho real; un hilo de agua
        se pasa por encima sin obra) sin puente, viaducto ni túnel del trazador, le pone un puente:
        de la última celda seca antes del agua a la primera después, con el tablero recto entre las dos orillas y al
        menos el gálibo sobre el lecho, según la vía: un sendero o un camino de herradura (menos de 3 m de ancho) pasa
        bajito, a 1,8 m o más (y 2 cm por metro de ancho del agua); un camino rural, a 2,5 m o más (y 3 cm por metro);
        una carretera, a 3,5 m o más (y 5 cm por metro). Un lago cuenta como agua de 40 m de ancho. Si el
        tablero queda más alto que la orilla, los accesos suben en terraplén con a lo sumo 10 % de pendiente. Un tramo
        mojado en la punta misma del eje (un muelle, la puerta en el agua) no lleva puente. Cambia r en su lugar."""
        xy, pf = r.get("xy_km"), r.get("perfil") or {}
        d, z = pf.get("d_km"), pf.get("z")
        if not xy or not d or not z or len(xy) != len(d) or len(d) < 3:
            return r
        P = np.asarray(xy, float) * 1000.0
        d = np.asarray(d, float)
        z = np.asarray(z, float)
        zt = np.asarray(pf.get("z_terreno") or z, float)
        n = len(P)
        # el agua que se ve (con su ancho real; los hilos de agua se pasan sin obra), en cada punto y en el punto medio
        # del tramo que sigue
        dov, Wn = self._orilla_vis()
        M = (P[:-1] + P[1:]) / 2

        def moja(Q):
            jj = np.clip((Q[:, 0] / self.dx).astype(int), 0, self.nx - 1)
            ii = np.clip((Q[:, 1] / self.dx).astype(int), 0, self.ny - 1)
            return dov[ii, jj] < 0.5, ii, jj
        wp, ip, jp = moja(P)
        wm, im, jm = moja(M)
        w = wp.copy()
        w[:-1] |= wm
        w[1:] |= wm
        if not w.any():
            return r
        obras3 = [(e["d0_km"], e["d1_km"], e["tipo"]) for e in r.get("estructuras", []) if e.get("tipo") in ("puente", "viaducto", "tunel")]
        r.setdefault("estructuras", [])
        nuevos = []
        q = 0
        while q < n:
            if not w[q]:
                q += 1
                continue
            q1 = q
            while q1 + 1 < n and w[q1 + 1]:
                q1 += 1
            a, b = q - 1, q1 + 1                                  # las orillas secas
            q = q1 + 1
            if (a < 0 and not puntas[0]) or (b >= n and not puntas[1]) or (a < 0 and b >= n):
                continue                                          # la punta del eje está en el agua (muelle, puerta)
            if (a < 0 or b >= n) and (d[min(b, n - 1)] - d[max(a, 0)]) > 0.03:
                continue                                          # una punta que empalma lejos dentro del agua: se recorta
            a, b = max(a, 0), min(b, n - 1)
            d0, d1 = float(d[a]), float(d[b])
            if any(d0 < ob1 and d1 > ob0 and tipo_ == "tunel" for ob0, ob1, tipo_ in obras3):
                continue
            # un puente del trazador que se queda corto: se alarga hasta las orillas (el tablero sigue a su altura)
            pisa = [e for e in r.get("estructuras", []) if e.get("tipo") in ("puente", "viaducto")
                    and d0 < e["d1_km"] and d1 > e["d0_km"]]
            if pisa:
                if any(e["d0_km"] <= d0 + 1e-4 and e["d1_km"] >= d1 - 1e-4 for e in pisa):
                    continue                                      # uno solo ya lo cubre
                # varios puentes con huecos sobre el agua, o uno corto: uno solo de orilla a orilla
                lo = min([d0] + [e["d0_km"] for e in pisa])
                hi = max([d1] + [e["d1_km"] for e in pisa])
                a = int(np.searchsorted(d, lo - 1e-6))
                b = min(n - 1, int(np.searchsorted(d, hi - 1e-6)))
                d0, d1 = float(d[a]), float(d[b])
                for e in pisa:
                    r["estructuras"].remove(e)
                    r["puentes_km"] = [pk for pk in r.get("puentes_km", []) if abs(pk[0] - e["d0_km"]) > 1e-4 or abs(pk[1] - e["d1_km"]) > 1e-4]
                obras3 = [o_ for o_ in obras3 if not any(abs(o_[0] - e["d0_km"]) < 1e-4 for e in pisa)]
            sel = slice(a + 1, b) if b > a + 1 else slice(a, b + 1)
            W = float(max(Wn[ip[sel], jp[sel]].max(), Wn[im[a:max(b, a + 1)], jm[a:max(b, a + 1)]].max(), ANCHO_VIS))
            Wc = min(W, 125.0)
            gal = (max(1.8, 1.2 + 0.02 * Wc) if ancho_m < 3.0 else max(2.5, 1.5 + 0.03 * Wc) if ancho_m < 7.0
                   else max(3.5, 2.5 + 0.05 * Wc))
            tope = float(zt[sel].min()) + gal
            L = max(d1 - d0, 1e-6)
            lin = z[a] + (z[b] - z[a]) * (d[a:b + 1] - d0) / L
            tab = np.maximum(np.maximum(lin, tope), z[a:b + 1])    # (sobre el puente alargado, su tablero se queda)
            z[a:b + 1] = tab
            for k, dirn in ((a, -1), (b, 1)):                     # accesos en terraplén: a lo sumo 12 %
                k2 = k + dirn
                while 0 <= k2 < n:
                    sube = z[k] - 0.12 * abs(d[k2] - d[k]) * 1000.0
                    if z[k2] >= sube:
                        break
                    z[k2] = sube
                    k2 += dirn
            nuevos.append((round(d0, 4), round(d1, 4)))
        if not nuevos:
            return r
        r.setdefault("estructuras", [])
        r["estructuras"] = sorted(r["estructuras"] + [{"tipo": "puente", "d0_km": a_, "d1_km": b_, "auto": True} for a_, b_ in nuevos],
                                  key=lambda e: e["d0_km"])
        r["puentes_km"] = sorted((r.get("puentes_km") or []) + [[a_, b_] for a_, b_ in nuevos])
        r["puentes"] = len(r["puentes_km"])
        pf["z"] = np.round(z, 2).tolist()
        r["perfil"] = pf
        dz = np.diff(z)
        r["subida_m"] = round(float(dz[dz > 0].sum()), 2)
        r["bajada_m"] = round(float(-dz[dz < 0].sum()), 2)
        return r

    def _soldar_puntas(self, tid):
        """Pega las puntas sueltas: las del camino 'tid' al camino más cercano, y las de los demás a 'tid', si quedan a
        menos de max(3 celdas, EMPALME_M). Así un camino nuevo o retrazado (una mejora) no deja huecos de unos metros."""
        t = self.trazados.get(tid)
        if not t or not t.get("xy") or len(t["xy"]) < 2:
            return
        R = max(3 * self.dx, EMPALME_M) / 1000.0
        vivos = {k: v for k, v in self.trazados.items() if v.get("xy") and len(v["xy"]) >= 2
                 and v.get("estado", "abierto") in ("abierto", "construyendo") and k != tid}

        def cerca(p, xy):
            Q = np.asarray(xy, float)
            a, b = Q[:-1], Q[1:]
            ab = b - a
            L2 = np.maximum((ab ** 2).sum(1), 1e-12)
            u = np.clip(((np.asarray(p) - a) * ab).sum(1) / L2, 0, 1)
            X = a + ab * u[:, None]
            d = np.hypot(X[:, 0] - p[0], X[:, 1] - p[1])
            q = int(np.argmin(d))
            return float(d[q]), [round(float(X[q, 0]), 4), round(float(X[q, 1]), 4)]

        corrido = {}

        def pegar(xy, extremo, punto, k_):
            if extremo == 0:
                if xy[0] != punto:
                    corrido[k_] = corrido.get(k_, 0.0) + math.hypot(xy[0][0] - punto[0], xy[0][1] - punto[1])
                    xy.insert(0, punto)
            elif xy[-1] != punto:
                xy.append(punto)

        cambiados = set()
        for extremo in (0, -1):                           # las puntas del camino nuevo
            mejor = None
            for k, v in vivos.items():
                d, X = cerca(t["xy"][extremo], v["xy"])
                if 1e-4 < d <= R and (mejor is None or d < mejor[0]):
                    mejor = (d, X)
            if mejor:
                pegar(t["xy"], extremo, mejor[1], tid)
                cambiados.add(tid)
        for k, v in vivos.items():                        # las puntas de los demás que quedaron cerca de este
            for extremo in (0, -1):
                d, X = cerca(v["xy"][extremo], t["xy"])
                if 1e-4 < d <= R:
                    pegar(v["xy"], extremo, X, k)
                    cambiados.add(k)
        abierto = False
        for k in cambiados:                               # largo, pendiente y aristas con el eje soldado
            v = self.trazados[k]
            v["aristas"], largo, subida = self._aristas_de(v["xy"])
            v["largo_km"] = round(largo, 3)
            v["pend"] = round(subida / max(largo * 1000, 1.0), 4)
            v["ruta"] = self._ruta_de_eje(v["xy"], v.get("ruta"), corrido.get(k, 0.0))
            self._puentes_en_agua(v["ruta"], float((v.get("via") or {}).get("ancho_m", 6.0)), self._puntas_unidas(v["xy"], k))
            abierto |= v.get("estado", "abierto") == "abierto"
        if abierto:
            self._red_cambio()
            self._recalcular_transporte()

    def _parecidos(self, a, b, tol_m=60.0):
        """¿Dos ejes van casi por el mismo sitio? (distancia media de los puntos de uno al otro)."""
        A = np.asarray(a, float) * 1000
        B = np.asarray(b, float) * 1000
        from scipy.spatial import cKDTree
        d = cKDTree(B).query(A)[0]
        return float(np.mean(d)) < tol_m

    def _ruta_rejilla(self, origen, destino):
        """Si el trazador no encuentra ruta: el camino más barato por el monte (rejilla), suavizado."""
        from scipy.sparse.csgraph import dijkstra
        G = getattr(self, "_Gm", None)                   # (fase 11: el monte solo, sin la red ni el sobrecosto)
        if G is None:
            G = getattr(self, "_G", None)
        if G is None:
            return None
        lado = self.lado_km

        def celda(p):
            return int(np.clip(p[1] / lado, 0, self.nyc - 1)) * self.nxc + int(np.clip(p[0] / lado, 0, self.nxc - 1))
        a, b = celda(origen), celda(destino)
        if a == b:
            return [list(origen), list(destino)]
        D, pr = dijkstra(G, indices=a, return_predecessors=True)
        if not np.isfinite(D[b]):
            return None
        cad, c = [], b
        while c != a and c >= 0:
            cad.append(c)
            c = int(pr[c])
        cad.append(a)
        cad.reverse()
        pts = [list(origen)] + [[(c % self.nxc + 0.5) * lado, (c // self.nxc + 0.5) * lado] for c in cad[1:-1]] + [list(destino)]
        for _ in range(3):
            nuevo = [pts[0]]
            for k in range(len(pts) - 1):
                p, q = pts[k], pts[k + 1]
                nuevo += [[0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]], [0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1]]]
            nuevo.append(pts[-1])
            pts = nuevo
        return [[round(x, 4), round(y, 4)] for x, y in pts]

    # ------------------------------------------------------------------ municipio: mejoras, deterioro, cortes, tren
    def _candidatos_mejora(self, rebaja=None):
        """Caminos que vale la pena subir de nivel, del mejor al peor: (ahorro por peso, id, nivel nuevo, costo). El
        municipio mira hacia adelante: compara con el umbral el tráfico proyectado a 5 años (si viene creciendo), pero
        exige que hoy ya tenga al menos la mitad; y ordena por lo que ahorran los usuarios en fletes por cada peso."""
        self._red_lista()
        if rebaja is None:
            rebaja = 0.5 if self.municipio and self.municipio["tesoro"] > 5000 else 1.0
        en_cola = {j.get("reemplaza") for j in getattr(self, "trazos_pendientes", [])}
        cand = []
        for tid, t in self._abiertos().items():
            n = t["nivel"]
            if n >= 4 or t.get("tren") or t.get("mejorando") or tid in en_cola:
                continue
            umbral = UMBRAL_CAMINO[n + 1] * rebaja
            proy = self._trafico_proyectado(t)
            if proy < umbral or t["trafico"] < 0.5 * umbral:
                continue
            costo = COSTO_KM[n + 1] * t["largo_km"] * (1 + 2 * t["pend"])
            cand.append((self._ahorro_mejora(t, n + 1, proy) / max(costo, 1.0), tid, n + 1, costo))
        cand.sort(reverse=True)
        return cand

    def _mejorar_caminos(self, presupuesto, rebaja=1.0):
        """El municipio mejora los caminos que más ahorran por peso gastado: paga y pide el trazado del nivel nuevo
        (con su pendiente máxima). Devuelve lo gastado."""
        self._red_lista()
        pend = self.trazos_pendientes
        cand = self._candidatos_mejora(rebaja)
        gasto, km = 0.0, {}
        for _, tid, n, costo in cand:
            if gasto + costo > presupuesto or len(pend) >= MAX_PENDIENTES + 1:
                break
            t = self.trazados[tid]
            t["mejorando"] = True
            pend.append({"clave": f"m{tid}_{self.semana}", "tipo": "mejora", "reemplaza": tid, "nivel": n,
                         "origen": t["xy"][0], "destino": t["xy"][-1], "zona": t["xy"][0],
                         "nombre": t.get("nombre") or NIVELES_CAMINO[n]})
            gasto += costo
            km[n] = km.get(n, 0) + t["largo_km"]
        if km:
            acum = getattr(self, "km_mejorados_anio", {})
            for n, v in km.items():
                acum[n] = acum.get(n, 0.0) + v
            self.km_mejorados_anio = acum
            self.pool_materiales += 0.3 * gasto
        return gasto

    def _anio_caminos(self):
        self._red_lista()
        acum = getattr(self, "km_mejorados_anio", {})
        if acum:
            partes = [f"{_miles(v, 1)} km a {NIVELES_CAMINO[n]}" for n, v in sorted(acum.items(), reverse=True)]
            self._noticia("estado", f"Este año el municipio mejoró sus caminos: {', '.join(partes)}.")
            self.km_mejorados_anio = {}
        cambio = False
        vivos_a = {a["id"] for a in self.asentamientos if a["vivo"]}
        for tid in list(self.trazados):
            t = self.trazados[tid]
            if t.get("estado") != "abierto" or t.get("tren") or t.get("acceso"):
                continue
            t["traf_hist"] = (t.get("traf_hist", []) + [round(float(t["trafico"]), 2)])[-6:]   # para proyectar
            if t.get("tipo") == "fomento" and self.semana - t.get("semana", 0) < 5 * SEM:
                continue                                    # al camino de fomento se le da tiempo para que llegue gente
            if t["trafico"] < 0.2 * UMBRAL_CAMINO[max(1, t["nivel"])]:
                t["bajo"] = t.get("bajo", 0) + 1
            else:
                t["bajo"] = 0
            if t["bajo"] >= 3:
                t["bajo"] = 0
                if t["nivel"] > 1:
                    t["nivel"] -= 1
                    cambio = True
                elif t.get("tipo") != "pueblo" or not vivos_a:
                    del self.trazados[tid]                      # se la come el monte
                    cambio = True
        if cambio:
            self._red_cambio()
            self._recalcular_transporte()

    def _cortar_caminos(self, mask, semanas):
        """Los derrumbes y crecientes cortan los caminos que pisan; repararlos le cuesta al municipio."""
        self._red_lista()
        n, costo = 0, 0.0
        for t in self._abiertos().values():
            Q = np.asarray(t["xy"], float) * 1000 / self.dx
            ii = np.clip(Q[:, 1].astype(int), 0, self.ny - 1)
            jj = np.clip(Q[:, 0].astype(int), 0, self.nx - 1)
            if mask[ii, jj].any():
                t["cortado"] = self.semana + int(semanas)
                n += 1
                costo += REPARAR_KM[t["nivel"]] * t["largo_km"]
        if n:
            self._red_cambio()
            self._recalcular_transporte()
            if self.municipio:
                pago = min(self.municipio["tesoro"], costo)
                self.municipio["tesoro"] -= pago
                self._sumar("gasto_municipal", pago)
        self._ultimo_costo_vias = costo                   # lo suman las crecientes y los derrumbes a su pérdida
        return n

    def _construir_tren(self, reemplaza=None):
        """La Nación tiende la línea del tren entre las dos primeras puertas: la traza el mismo buscador de rutas que los
        demás caminos (con la pendiente y las curvas de un ferrocarril); la línea aparece cuando queda trazada."""
        a, b = self.puertas[0], self.puertas[1]
        if self.tren is None:
            self.tren = {"ruta": [], "semana": self.semana, "estaciones": [], "pendiente": True}
        job = {"clave": "tren", "tipo": "tren", "origen": [round(a["x"], 4), round(a["y"], 4)],
               "destino": [round(b["x"], 4), round(b["y"], 4)], "nivel": 4, "via": dict(VIA_TREN),
               "nombre": f"línea del tren {a['nombre']} – {b['nombre']}", "zona": [a["x"], a["y"]], "aporta": [],
               "reemplaza": reemplaza}
        self.trazos_pendientes = [j for j in getattr(self, "trazos_pendientes", []) if j.get("clave") != "tren"] + [job]

    def _guardar_tren(self, job, ruta):
        """La línea trazada (o, si el buscador no encontró ruta ni con las condiciones de un tren de montaña, la ruta
        más barata de la red gruesa, suavizada): queda abierta, como ferrocarril, con estación en los pueblos a menos de
        800 m. Si reemplaza a una línea vieja, esta se quita."""
        xy = (ruta or {}).get("xy_km")
        if not xy and not job.get("flex"):
            self.trazos_pendientes = list(getattr(self, "trazos_pendientes", [])) + [dict(job, flex=True, via=dict(VIA_TREN_FLEX))]
            return
        r = None
        if xy:
            paso = max(1, len(xy) // 400)
            xy = xy[::paso] + ([xy[-1]] if (len(xy) - 1) % paso else [])
            r = {k: ruta[k] for k in ("xy_km", "perfil", "estructuras", "puentes_km", "alcantarillas_km", "largo_km") if k in ruta}
        else:
            from scipy.sparse.csgraph import dijkstra
            a, b = self.puertas[0], self.puertas[1]
            ca, cb = self._c(a["i"] * self.nx + a["j"]), self._c(b["i"] * self.nx + b["j"])
            _, pred = dijkstra(self._G, indices=[ca], return_predecessors=True)
            celdas, c = [cb], cb
            while c != ca and pred[0, c] >= 0:
                c = int(pred[0, c])
                celdas.append(c)
            xy = self._suavizar_escalera([list(self._cxy(c)) for c in celdas])
        if r is None or not (r.get("perfil") or {}).get("z_terreno"):
            r = self._ruta_de_eje(xy, r)
        viejo = job.get("reemplaza")
        if viejo in self.trazados:
            del self.trazados[viejo]
        t = self._tramo_de(xy, 4, job.get("nombre"), "tren", ruta=r)
        t["tren"] = True
        t["ruteado"] = bool((ruta or {}).get("xy_km"))
        self.trazados[self._nuevo_id()] = t
        Q = np.asarray(t["xy"], float)
        estaciones = []
        for s_ in self.asentamientos:
            if s_["vivo"]:
                x_, y_ = (s_["j"] + 0.5) * self.dx / 1000, (s_["i"] + 0.5) * self.dx / 1000
                if np.hypot(Q[:, 0] - x_, Q[:, 1] - y_).min() < 0.8:
                    estaciones.append(s_["nombre"])
                    s_["estacion"] = True
        primera = not self.tren or self.tren.get("pendiente")
        self.tren = {"ruta": [], "semana": self.semana if primera else self.tren.get("semana", self.semana), "estaciones": estaciones}
        if primera and not viejo:
            a, b = self.puertas[0], self.puertas[1]
            txt = f"Llega el tren: la Nación tiende la línea entre {a['nombre']} y {b['nombre']}"
            txt += f", con estaciones en {', '.join(estaciones)}." if estaciones else "."
            self._noticia("caminos", txt)
        self._red_cambio(xy)
        self._recalcular_transporte()

    # ------------------------------------------------------------------ series, vista y ficha
    def _km_red(self):
        km = [0.0] * 5
        cort = 0.0
        for t in self._abiertos().values():
            km[t["nivel"]] += t["largo_km"]
            if t.get("cortado", -1) > self.semana:
                cort += t["largo_km"]
        return km, cort

    def _mantenimiento_red(self):
        # el tren y los accesos de afuera los mantiene la Nación, no el municipio
        return sum(MANT_KM[t["nivel"]] * t["largo_km"] for t in self._abiertos().values() if not t.get("acceso") and not t.get("tren"))

    def _vista_red(self):
        """Para la página: sin rejilla; los caminos con su nivel, si están cortados, en obra (con su avance) o son el tren."""
        traz = []
        for tid, t in getattr(self, "trazados", {}).items():
            if not t.get("xy"):
                continue
            e = {"id": tid, "nivel": t["nivel"], "xy": t["xy"], "nombre": t.get("nombre"), "largo_km": t.get("largo_km"),
                 "trafico": round(t.get("trafico", 0.0), 1), "cortado": int(t.get("cortado", -1) > self.semana),
                 "tren": int(bool(t.get("tren"))), "estado": t.get("estado", "abierto")}
            if t.get("estado") == "construyendo" and t.get("jornales_tot"):
                e["avance"] = round(1 - max(0.0, t["jornales_rest"]) / t["jornales_tot"], 2)
            traz.append(e)
        return [], traz

    def _camino_cerca(self, i, j):
        geo = self._geo_red()
        if geo["arbol"] is None:
            return None
        d, q = geo["arbol"].query([(j + 0.5) * self.dx, (i + 0.5) * self.dx], distance_upper_bound=max(30.0, 2 * self.dx))
        if not np.isfinite(d):
            return None
        t = self.trazados.get(geo["T"][q])
        return NIVELES_CAMINO[t["nivel"]] if t else None
