"""
Fase 7 del simulador de territorio: geografía de las salidas.

- La colonización entra por la puerta: la familia que llega busca tierra a un costo de viaje razonable desde la entrada
  (un alcance que crece con los años y con los caminos), en vez de en cualquier lugar del mapa.
- Qué hay más allá del borde se deduce del mapa: el mar y los ríos navegables que salen del mapa son las mejores salidas
  (barco, vapor, champán); por tierra, mejor donde el borde es bajo y plano.
- Navegación en tres clases: canoa (cualquier agua ancha), champán o lancha (ríos de 30 m o más y lagos) y vapor (ríos
  de 80 m o más y el mar). El champán y el vapor solo van entre muelles o puertos.
- Salidas nuevas: el municipio abre caminos al borde (una nueva parada de mulas) y muelles que unen orillas; la Nación
  construye puertos exteriores (marítimos o fluviales) cuando la carga lo justifica.
- Tipos de puerta: parada de mulas, terminal terrestre, estación del tren, puerto marítimo y puerto fluvial.

Es un mixin de territorio.Partida.
"""
from __future__ import annotations

import math

import numpy as np

from territorio2 import FACTOR_CAMINO, COSTO_KM, SEM, _miles

DIST_EXT_KM = 60.0              # distancia típica de cada salida al mercado de afuera
F_MAR, F_VAPOR, F_CHAMPAN = 0.12, 0.18, 0.30     # costo por km del viaje de afuera según el medio
F_TIERRA = 0.55                 # por tierra (camino de herradura), × (1 + 2 · pendiente del borde) × (1 + 0,3 · altura relativa)
ANCHO_CHAMPAN, ANCHO_VAPOR = 30.0, 80.0          # ancho de río mínimo para champán y para vapor [m]
NAV_K = {1: 0.7, 2: 0.30, 3: 0.12}               # costo por km en el agua: canoa, champán, vapor (frente a 1 km de monte)
NAV_NOMBRE = {1: "canoa", 2: "champán", 3: "vapor"}
EMBARQUE_MUELLE = 0.5           # embarcar o desembarcar en un muelle equivale a medio km por el monte
ALCANCE0, ALCANCE_ANIO, ALCANCE_KMRED, ALCANCE_MAX = 6.0, 1.2, 0.5, 80.0    # km equivalentes
PAGO_MUNI_ANIOS, PAGO_NACION_ANIOS = 6.0, 10.0
COSTO_PUERTO = {"puerto_mar": 2500.0, "puerto_rio": 1500.0}
COSTO_MUELLE = 150.0            # cada muelle (y una lancha o champán por par)
COSTO_PARADA = 150.0
TIPOS_PUERTA = {"parada": "Parada de mulas", "terminal": "Terminal terrestre", "estacion": "Estación",
                "puerto_mar": "Puerto", "puerto_rio": "Puerto fluvial"}
AGUA_U, ROCA_U = 6, 7


def al_de(nombre, prep):
    """'a la Parada…', 'al Puerto…', 'de la Estación…', 'del Puerto…' o, sin preposición, 'la Parada…' / 'el Puerto…'."""
    masc = str(nombre).split(" ")[0] in ("Puerto", "Muelle", "Camino")
    if prep == "a":
        return f"al {nombre}" if masc else f"a la {nombre}"
    if prep == "de":
        return f"del {nombre}" if masc else f"de la {nombre}"
    return f"el {nombre}" if masc else f"la {nombre}"


def _max_grueso(a, f, nyc, nxc):
    ny, nx = a.shape
    b = np.pad(a, ((0, nyc * f - ny), (0, nxc * f - nx)), mode="constant").reshape(nyc, f, nxc, f)
    return b.max(axis=(1, 3))


class Fase7:
    # ------------------------------------------------------------------ estado y migración
    def _init_fase7(self):
        self._preparar_navegacion()
        self._salidas_candidatas()
        self.muelles = getattr(self, "muelles", [])
        self.salidas_hist = getattr(self, "salidas_hist", [])
        self._pares_canoa = {}
        self._carga_puerta = {}
        self._series_fase7_alta()
        self.salidas_v = 1

    def _migrar_fase7(self):
        if getattr(self, "salidas_v", 0) >= 1:
            return
        self._init_fase7()
        for p in self.puertas:
            p.setdefault("E", self._E_de_punto(p["i"], p["j"], p.get("tipo", "parada")))
            if str(p.get("nombre", "")).startswith("Puerto"):
                p["tipo"] = "puerto_mar"
            if p.get("tipo") not in TIPOS_PUERTA:
                p["tipo"] = "parada"
        self._series_fase7_alta()
        self._recalcular_transporte()

    def _series_fase7_alta(self):
        n = len(self.series.get("semana", []))
        for e in self._series_fase7():
            if e["id"] not in self.series:
                self.catalogo.append(e)
                self.series[e["id"]] = [0.0] * n

    # ------------------------------------------------------------------ navegación
    def _preparar_navegacion(self):
        """Clase de navegación de cada celda (0 tierra, 1 canoa, 2 champán, 3 vapor) y el mar (agua salada conectada al
        borde que no es ni río ni lago)."""
        from scipy.ndimage import label
        agua = np.asarray(self.agua, bool)
        lago = np.asarray(self.lago, bool)
        rio = np.asarray(self.strahler) > 0
        cand = agua & ~lago & ~rio
        lab, n = label(cand)
        bord = set(np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]]).tolist()) - {0}
        self.mar = np.isin(lab, list(bord)) if bord else np.zeros(agua.shape, bool)
        ancho = np.asarray(getattr(self, "ancho_rio", np.zeros(agua.shape)), np.float32)
        clase = np.zeros(agua.shape, np.uint8)
        clase[self._agua_ancha()] = 1
        clase[lago | (rio & (ancho >= ANCHO_CHAMPAN))] = 2
        clase[self.mar | (rio & (ancho >= ANCHO_VAPOR))] = 3
        self.nav = clase
        self.nav_c = _max_grueso(clase, self.fc, self.nyc, self.nxc)

    def _dijkstra_agua(self, fuentes, clase_min=2):
        """Distancia en km por el agua (celdas gruesas de clase >= clase_min) desde las fuentes, pesada por el costo de
        cada clase (el tramo más lento manda). Devuelve (km equivalentes, km reales, clase mínima del camino)."""
        import heapq
        nyc, nxc = self.nyc, self.nxc
        nav = self.nav_c
        lado = self.fc * self.dx / 1000
        INF = np.inf
        D = np.full(nyc * nxc, INF)
        Lr = np.full(nyc * nxc, INF)
        cmin = np.zeros(nyc * nxc, np.uint8)
        h = []
        for c in fuentes:
            if nav.flat[c] >= clase_min:
                D[c] = 0.0
                Lr[c] = 0.0
                cmin[c] = nav.flat[c]
                heapq.heappush(h, (0.0, int(c)))
        while h:
            d, c = heapq.heappop(h)
            if d > D[c]:
                continue
            i, j = divmod(c, nxc)
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    if not (di or dj):
                        continue
                    a, b = i + di, j + dj
                    if not (0 <= a < nyc and 0 <= b < nxc) or nav[a, b] < clase_min:
                        continue
                    q = a * nxc + b
                    cl = min(cmin[c], nav[a, b])
                    km = lado * (1.4142 if di and dj else 1.0)
                    nd = d + km * NAV_K[int(nav[a, b])]
                    if nd < D[q]:
                        D[q], Lr[q], cmin[q] = nd, Lr[c] + km, cl
                        heapq.heappush(h, (nd, q))
        return D, Lr, cmin

    # ------------------------------------------------------------------ geografía de afuera
    def _salidas_candidatas(self):
        """Puntos del borde por donde se puede salir al mundo, con su costo E (km equivalentes hasta el mercado de
        afuera): el mar, los ríos navegables que salen del mapa (champán o vapor) y la tierra del borde (mejor si es baja
        y plana). Se deduce del mapa."""
        ny, nx = self.ny, self.nx
        b = max(1, self._borde_celdas())
        borde = np.zeros((ny, nx), bool)
        borde[:b + 1, :] = borde[-b - 1:, :] = True
        borde[:, :b + 1] = borde[:, -b - 1:] = True
        cand = []
        # agua navegable que sale del mapa
        paso = max(1, int(round(500.0 / self.dx)))
        ii, jj = np.nonzero(borde & (self.nav >= 2))
        vistos = set()
        for i, j in zip(ii, jj):
            k = (i // paso, j // paso)
            if k in vistos:
                continue
            vistos.add(k)
            cl = int(self.nav[i, j])
            mar = bool(self.mar[i, j])
            f = F_MAR if mar else (F_VAPOR if cl >= 3 else F_CHAMPAN)
            cand.append({"tipo": "puerto_mar" if mar else "puerto_rio", "bi": int(i), "bj": int(j), "E": DIST_EXT_KM * f,
                         "clase": cl})
        # tierra del borde, cada ~1 km
        tierra = (self.uso != AGUA_U) & (self.uso != ROCA_U)
        zb = self.z[borde & tierra] if (borde & tierra).any() else self.z.ravel()
        zmin, zmax = float(zb.min()), float(zb.max())
        paso = max(1, int(round(1000.0 / self.dx)))
        r = max(2, int(round(500.0 / self.dx)))
        ii, jj = np.nonzero(borde & tierra)
        vistos = set()
        for i, j in zip(ii, jj):
            k = (i // paso, j // paso)
            if k in vistos:
                continue
            vistos.add(k)
            w = self.pend[max(0, i - r):i + r + 1, max(0, j - r):j + r + 1]
            pf = float(np.minimum(w, 1.0).mean())
            zr = (float(self.z[i, j]) - zmin) / max(zmax - zmin, 1.0)
            cand.append({"tipo": "tierra", "bi": int(i), "bj": int(j), "E": DIST_EXT_KM * F_TIERRA * (1 + 2 * pf) * (1 + 0.3 * zr),
                         "clase": 0})
        self.salidas_cand = cand

    def _E_de_punto(self, i, j, tipo="parada"):
        """Costo de afuera de una puerta ya puesta: el de la salida candidata más cercana de su clase (por agua o tierra)."""
        cs = [c for c in getattr(self, "salidas_cand", []) if (c["tipo"] != "tierra") == str(tipo).startswith("puerto")]
        cs = cs or getattr(self, "salidas_cand", [])
        if not cs:
            return DIST_EXT_KM * F_TIERRA
        d = [math.hypot(c["bi"] - i, c["bj"] - j) * self.dx / 1000 for c in cs]
        q = int(np.argmin(d))
        return float(cs[q]["E"])

    def _dE(self, q):
        """Lo que cuesta de más (o de menos) salir por la puerta q que por la primera, en km equivalentes."""
        if not self.puertas or q >= len(self.puertas):
            return 0.0
        return float(self.puertas[q].get("E", 0.0) - self.puertas[0].get("E", 0.0))

    def _orilla_cerca(self, i, j, r_m=3000.0):
        """Celda de tierra firme junto al agua navegable más cercana a (i, j): donde va un puerto o un muelle."""
        r = int(math.ceil(r_m / self.dx))
        i0, i1, j0, j1 = max(0, i - r), min(self.ny, i + r + 1), max(0, j - r), min(self.nx, j + r + 1)
        nav = self.nav[i0:i1, j0:j1] >= 1
        from scipy.ndimage import binary_dilation
        orilla = binary_dilation(nav) & ~nav & (self.uso[i0:i1, j0:j1] != ROCA_U) & (self.pend[i0:i1, j0:j1] < 0.6)
        orilla &= self._interior(i0, i1, j0, j1)
        if not orilla.any():
            return None
        yy, xx = np.nonzero(orilla)
        q = int(np.argmin((yy + i0 - i) ** 2 + (xx + j0 - j) ** 2))
        return int(yy[q] + i0), int(xx[q] + j0)

    def _elegir_puerta_inicial(self):
        """La mejor salida del mapa (la de menor E): un puerto si hay mar o río navegable, o la tierra del borde más baja
        y plana. Devuelve (i, j, tipo, E)."""
        cs = sorted(self.salidas_cand, key=lambda c: c["E"])
        tipo_form = str(self.form.get("tipo_puerta", "auto"))
        for c in cs:
            if c["tipo"] == "tierra":
                if tipo_form == "auto" or tipo_form in ("parada", "terminal", "estacion"):
                    i, j = self._puerta_adentro(c["bi"], c["bj"])
                    t = tipo_form if tipo_form in ("parada", "terminal", "estacion") else "parada"
                    return i, j, t, c["E"]
            else:
                if tipo_form not in ("auto", "puerto"):
                    continue
                o = self._orilla_cerca(c["bi"], c["bj"])
                if o is not None:
                    return o[0], o[1], c["tipo"], c["E"]
        return None

    # ------------------------------------------------------------------ colonización desde la puerta
    def _alcance_colonizacion(self):
        anios = self.semana / SEM
        km_red = sum(t["largo_km"] for t in self._abiertos().values()) if hasattr(self, "_abiertos") else 0.0
        return float(min(ALCANCE_MAX, ALCANCE0 + ALCANCE_ANIO * anios + ALCANCE_KMRED * km_red))

    def _peso_entrada(self):
        """Peso de cada celda gruesa para la familia que llega: cae con el costo de viaje desde la puerta más cercana."""
        if not hasattr(self, "km_mercado") or not self.puertas:
            return 1.0
        npu = len(self.puertas)
        D = np.min(self.km_mercado[:npu], axis=0).reshape(self.nyc, self.nxc)
        D = np.where(np.isfinite(D), D, 1e6)
        return np.exp(-D / self._alcance_colonizacion())

    # ------------------------------------------------------------------ costos de las salidas
    def _aristas_extra(self):
        """Aristas del grafo de transporte que no son monte ni camino: los pares de muelles (champán o vapor)."""
        out = []
        for m in getattr(self, "muelles", []):
            out.append((int(m["a"]), int(m["b"]), float(m["costo"])))
        return out

    def _red_cercana(self, x_km, y_km):
        geo = self._geo_red()
        if geo["arbol"] is None:
            return None
        d, q = geo["arbol"].query([x_km * 1000, y_km * 1000])
        P = geo["P"][q]
        return float(P[0]) / 1000, float(P[1]) / 1000, float(d) / 1000

    def _celda_g(self, x_km, y_km):
        i = int(np.clip(y_km * 1000 / self.dx, 0, self.ny - 1)) // self.fc
        j = int(np.clip(x_km * 1000 / self.dx, 0, self.nx - 1)) // self.fc
        return i * self.nxc + j

    def _ahorro_salida(self, i, j, dE, con_camino=True):
        """Lo que se ahorraría la carga del territorio al año (en $) con una salida nueva en (i, j) y costo de afuera
        relativo dE: Dijkstra desde la salida (y, si hace falta, un camino de herradura hasta la red)."""
        from scipy.sparse.csgraph import dijkstra
        cg = getattr(self, "_cg", None)
        if cg is None or cg.sum() <= 0 or not hasattr(self, "_G"):
            return 0.0, 0.0
        c = (i // self.fc) * self.nxc + j // self.fc
        D = dijkstra(self._G, indices=[c])[0]
        L = 0.0
        if con_camino:
            x, y = (j + 0.5) * self.dx / 1000, (i + 0.5) * self.dx / 1000
            r = self._red_cercana(x, y)
            if r is not None:
                L = r[2] * 1.3
                cr = self._celda_g(r[0], r[1])
                Dr = dijkstra(self._G, indices=[cr])[0]
                D = np.minimum(D, L * FACTOR_CAMINO[2] * 1.6 + Dr)
        tar = self._tarifa()
        nuevo = np.maximum(0.0, D + dE) * tar
        viejo = self.c_puerta.ravel()
        return float(np.sum(cg * np.maximum(0.0, viejo - nuevo))), L

    # ------------------------------------------------------------------ cada año: salidas nuevas
    def _anio_fase7(self):
        if getattr(self, "salidas_v", 0) < 1:
            return
        self._salida_por_tierra()
        self._puerto_exterior()
        self._muelles_nuevos()

    def _pagar_obra_muni(self, costo):
        """El municipio paga una obra; si no le alcanza, se endeuda (fase 6/8). Devuelve False si no puede."""
        M = self.municipio
        if not M:
            return False
        falta = costo - max(0.0, M["tesoro"] - 100)
        if falta > 0:
            rec = float(sum(self.series.get("recaudo", [])[-52:]))
            if falta > max(0.0, rec - M.get("deuda", 0.0)):
                return False
            self._prestamo_muni(falta)
        M["tesoro"] -= costo
        M["gasto_anio"] = M.get("gasto_anio", 0.0) + costo
        self._sumar("gasto_municipal", costo)
        self.pool_materiales += 0.3 * costo
        return True

    def _nueva_puerta(self, i, j, tipo, E, quien):
        nom = self._nombre_lugar(i, j, puerta=True)
        p = {"id": len(self.puertas), "i": int(i), "j": int(j), "x": (j + 0.5) * self.dx / 1000, "y": (i + 0.5) * self.dx / 1000,
             "tipo": tipo, "nombre": f"{TIPOS_PUERTA.get(tipo, 'Salida')} de {nom}", "lugar": nom, "E": float(E),
             "semana": self.semana, "quien": quien}
        self.puertas.append(p)
        self.salidas_hist.append({"semana": self.semana, "nombre": p["nombre"], "tipo": tipo})
        return p

    def _salida_por_tierra(self):
        """El municipio abre un camino al borde con una parada de mulas cuando la carga que sale y entra se ahorraría
        con él lo que cuesta en 6 años."""
        if not self.municipio or self.semana - getattr(self, "salida_tierra_sem", -10 ** 6) < 2 * SEM:
            return
        cg = getattr(self, "_cg", None)
        if cg is None or cg.sum() < 20000:
            return
        cs = [c for c in self.salidas_cand if c["tipo"] == "tierra"
              and all(math.hypot(c["bi"] - p["i"], c["bj"] - p["j"]) * self.dx > 3000 for p in self.puertas)]
        if not cs:
            return
        # primero un filtro grueso (en línea recta), después la cuenta de verdad para los tres mejores
        yy, xx = np.divmod(np.arange(self.nyc * self.nxc), self.nxc)
        lado = self.fc * self.dx / 1000
        tar = self._tarifa()
        viejo = self.c_puerta.ravel()
        E0 = self.puertas[0].get("E", 0.0)
        def grueso(c):
            d = np.hypot(yy - c["bi"] / self.fc, xx - c["bj"] / self.fc) * lado * 2.5
            return float(np.sum(cg * np.maximum(0, viejo - np.maximum(0, d + c["E"] - E0) * tar)))
        cs = sorted(cs, key=grueso, reverse=True)[:3]
        mejor = None
        for c in cs:
            i, j = self._puerta_adentro(c["bi"], c["bj"])
            ah, L = self._ahorro_salida(i, j, c["E"] - E0)
            costo = L * (COSTO_KM[2] + 40 * self.salario) * 1.3 + COSTO_PARADA
            if ah * PAGO_MUNI_ANIOS >= costo and (mejor is None or ah / costo > mejor[0]):
                mejor = (ah / costo, i, j, c, costo, ah)
        if mejor is None:
            return
        _, i, j, c, costo, ah = mejor
        if not self._pagar_obra_muni(costo):
            return
        self.salida_tierra_sem = self.semana
        p = self._nueva_puerta(i, j, "parada", c["E"], "municipio")
        self._noticia("caminos", f"El municipio abre una nueva salida al mundo: {al_de(p['nombre'], '')}, con su camino hasta la "
                                 f"red (se ahorrarían ${_miles(ah)} al año en fletes).", p["x"], p["y"])
        self._pedir_camino_salida(p)
        self._recalcular_transporte()

    def _pedir_camino_salida(self, p):
        r = self._red_cercana(p["x"], p["y"])
        if r is None or r[2] < 0.1:
            return
        pend = getattr(self, "trazos_pendientes", [])
        pend.append({"clave": f"s{p['id']}_{self.semana}", "tipo": "salida", "origen": [round(p["x"], 4), round(p["y"], 4)],
                     "destino": [round(r[0], 4), round(r[1], 4)], "nivel": 2, "zona": [p["x"], p["y"]], "aporta": [],
                     "nombre": f"camino {al_de(p['nombre'], 'de')}"})
        self.trazos_pendientes = pend

    def _abrir_camino_salida(self, job, xy, r):
        """El camino de una salida nueva (lo pagó quien hizo la salida): queda abierto de una vez."""
        t = self._tramo_de(xy, int(job.get("nivel", 2)), job.get("nombre"), "salida", ruta=r)
        nid = self._nuevo_id()
        self.trazados[nid] = t
        self._soldar_puntas(nid)
        self._red_cambio(xy)
        self._recalcular_transporte()

    def _puerto_exterior(self):
        """La Nación construye un puerto marítimo o fluvial donde el agua navegable sale del mapa, si la carga se
        ahorraría con él su costo en 10 años."""
        if self.semana - getattr(self, "puerto_sem", -10 ** 6) < 5 * SEM:
            return
        cg = getattr(self, "_cg", None)
        if cg is None or cg.sum() < 100000:
            return
        aguas = [c for c in self.salidas_cand if c["tipo"] != "tierra"]
        if not aguas:
            return
        fuentes = [(c["bi"] // self.fc) * self.nxc + c["bj"] // self.fc for c in aguas]
        Dw, _, cmin = self._dijkstra_agua(fuentes, 2)
        Emar = min(c["E"] for c in aguas)
        E0 = self.puertas[0].get("E", 0.0)
        # orillas de agua navegable conectada a la salida, cerca de la carga
        lado = self.fc * self.dx / 1000
        nav_ok = (self.nav_c >= 2) & np.isfinite(Dw.reshape(self.nyc, self.nxc))
        if not nav_ok.any():
            return
        from scipy.ndimage import binary_dilation, distance_transform_edt
        orilla = binary_dilation(nav_ok) & ~nav_ok
        dist, (wi, wj) = distance_transform_edt(~nav_ok, return_indices=True)
        cand = np.nonzero(orilla.ravel())[0]
        if not len(cand):
            return
        yy, xx = np.divmod(np.arange(self.nyc * self.nxc), self.nxc)
        tar = self._tarifa()
        viejo = self.c_puerta.ravel()
        def E_de(c):
            ci, cj = divmod(int(c), self.nxc)
            return Emar + float(Dw[wi[ci, cj] * self.nxc + wj[ci, cj]])
        def grueso(c):
            ci, cj = divmod(int(c), self.nxc)
            d = np.hypot(yy - ci, xx - cj) * lado * 2.5
            return float(np.sum(cg * np.maximum(0, viejo - np.maximum(0, d + E_de(c) - E0) * tar)))
        cerca = [c for c in cand if all(math.hypot(c // self.nxc - p["i"] / self.fc, c % self.nxc - p["j"] / self.fc) * lado > 3
                                         for p in self.puertas)]
        if not cerca:
            return
        top = sorted(cerca, key=grueso, reverse=True)[:3]
        mejor = None
        for c in top:
            ci, cj = divmod(int(c), self.nxc)
            o = self._orilla_cerca(ci * self.fc + self.fc // 2, cj * self.fc + self.fc // 2, 600.0)
            if o is None:
                continue
            Ec = E_de(c)
            tipo = "puerto_mar" if self.mar[max(0, o[0] - 3):o[0] + 4, max(0, o[1] - 3):o[1] + 4].any() else "puerto_rio"
            ah, L = self._ahorro_salida(o[0], o[1], Ec - E0)
            costo = COSTO_PUERTO[tipo] + L * (COSTO_KM[2] + 40 * self.salario) * 1.3
            if ah * PAGO_NACION_ANIOS >= costo and (mejor is None or ah / costo > mejor[0]):
                mejor = (ah / costo, o, tipo, Ec, costo, ah)
        if mejor is None:
            return
        _, (i, j), tipo, Ec, costo, ah = mejor
        self.puerto_sem = self.semana
        p = self._nueva_puerta(i, j, tipo, Ec, "nacion")
        ci, cj = i // self.fc, j // self.fc
        cl = int(self.nav_c[max(0, ci - 1):ci + 2, max(0, cj - 1):cj + 2].max())
        medio = "barcos" if tipo == "puerto_mar" else ("vapores" if cl >= 3 else "champanes")
        self._noticia("caminos", f"La Nación construye el {p['nombre']}: los {medio} sacan la carga del territorio "
                                 f"(se ahorrarían ${_miles(ah)} al año en fletes).", p["x"], p["y"])
        self._pedir_camino_salida(p)
        self._recalcular_transporte()

    def _muelles_nuevos(self):
        """El municipio construye un par de muelles con champán o vapor donde mucha carga cruza el agua en canoa."""
        if not self.municipio:
            return
        pares = getattr(self, "_pares_canoa", {})
        if not pares:
            return
        from scipy.sparse.csgraph import dijkstra
        tar = self._tarifa()
        hechos = {(m["a"], m["b"]) for m in self.muelles}
        for (a, b), t in sorted(pares.items(), key=lambda kv: -kv[1])[:4]:
            if t < 30 or (a, b) in hechos or (b, a) in hechos:
                continue
            # agua navegable junto a cada orilla
            def agua_junto(c):
                ci, cj = divmod(int(c), self.nxc)
                best = None
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        x, y = ci + di, cj + dj
                        if 0 <= x < self.nyc and 0 <= y < self.nxc and self.nav_c[x, y] >= 2:
                            if best is None or self.nav_c[x, y] > self.nav_c.flat[best]:
                                best = x * self.nxc + y
                return best
            wa, wb = agua_junto(a), agua_junto(b)
            if wa is None or wb is None:
                continue
            Dw, Lr, cmin = self._dijkstra_agua([wa], 2)
            if not np.isfinite(Dw[wb]):
                continue
            costo_nav = float(Dw[wb]) + 2 * EMBARQUE_MUELLE + self.fc * self.dx / 1000 * 0.5
            D_old = float(dijkstra(self._G, indices=[a])[0][b])
            ah = t * 1000 * max(0.0, D_old - costo_nav) * tar
            costo = 2 * COSTO_MUELLE + 100
            if ah * PAGO_MUNI_ANIOS < costo or not self._pagar_obra_muni(costo):
                continue
            cl = int(cmin[wb])
            sitios = []
            for c in (a, b):
                ci, cj = divmod(int(c), self.nxc)
                o = self._orilla_cerca(ci * self.fc + self.fc // 2, cj * self.fc + self.fc // 2, 600.0)
                sitios.append(o)
            m = {"a": int(a), "b": int(b), "costo": costo_nav, "clase": cl, "km": float(Lr[wb]), "t": float(t),
                 "sitios": [list(s) if s else None for s in sitios], "semana": self.semana}
            self.muelles.append(m)
            o = sitios[0] or divmod(int(a), self.nxc)
            x, y = (o[1] + 0.5) * self.dx / 1000, (o[0] + 0.5) * self.dx / 1000
            self._noticia("caminos", f"El municipio construye dos muelles y pone a andar un {NAV_NOMBRE[cl]} que cruza "
                                     f"{_miles(Lr[wb], 1)} km de agua: la carga deja la canoa.", x, y)
            self._recalcular_transporte()
            return

    # ------------------------------------------------------------------ vista 3D: obras fuera de los cascos
    def _angulo_hacia(self, i, j, mask, r=40):
        i0, i1, j0, j1 = max(0, i - r), min(self.ny, i + r + 1), max(0, j - r), min(self.nx, j + r + 1)
        yy, xx = np.nonzero(mask[i0:i1, j0:j1])
        if not len(yy):
            return 0.0
        q = int(np.argmin((yy + i0 - i) ** 2 + (xx + j0 - j) ** 2))
        return math.atan2(float(yy[q] + i0 - i), float(xx[q] + j0 - j))

    def obras_vista(self):
        """Entradas (parada, terminal, estación, puertos), muelles y minas abiertas, con su posición (km) y su ángulo
        (radianes, en el plano x-y del mapa)."""
        out = []
        agua_nav = self.nav >= 1
        for p in self.puertas:
            i, j = p["i"], p["j"]
            if str(p.get("tipo", "")).startswith("puerto"):
                ang = self._angulo_hacia(i, j, agua_nav)
            else:
                ang = math.atan2(self.ny / 2 - i, self.nx / 2 - j)
            x, y = p["x"], p["y"]
            if not str(p.get("tipo", "")).startswith("puerto"):
                # el edificio va a un lado de la puerta (en la puerta misma empiezan las vías)
                x, y = x - math.sin(ang) * 0.018, y + math.cos(ang) * 0.018
            out.append({"tipo": p.get("tipo", "parada"), "x": x, "y": y, "ang": round(ang, 3), "nombre": p["nombre"]})
        if getattr(self, "muelle", None):
            mi = int(self.muelle["y"] * 1000 / self.dx)
            mj = int(self.muelle["x"] * 1000 / self.dx)
            out.append({"tipo": "muelle", "x": self.muelle["x"], "y": self.muelle["y"],
                        "ang": round(self._angulo_hacia(min(mi, self.ny - 1), min(mj, self.nx - 1), agua_nav), 3),
                        "clase": 3, "nombre": self.muelle.get("nombre")})
        for m in getattr(self, "muelles", []):
            for s in m.get("sitios", []):
                if not s:
                    continue
                i, j = s
                out.append({"tipo": "muelle", "x": (j + 0.5) * self.dx / 1000, "y": (i + 0.5) * self.dx / 1000,
                            "ang": round(self._angulo_hacia(i, j, agua_nav), 3), "clase": m.get("clase", 2)})
        for y in getattr(self, "yacimientos", []):
            if not y.get("abierto"):
                continue
            i, j = y["i"], y["j"]
            if y["tipo"] in ("oro", "arena"):
                ang = self._angulo_hacia(i, j, np.asarray(self.agua, bool))
            else:                                      # la bocamina o el horno miran ladera abajo
                i0, i1, j0, j1 = max(0, i - 2), min(self.ny, i + 3), max(0, j - 2), min(self.nx, j + 3)
                w = self.z[i0:i1, j0:j1]
                a, b = np.unravel_index(int(np.argmin(w)), w.shape)
                ang = math.atan2(a + i0 - i, b + j0 - j)
            out.append({"tipo": f"mina_{y['tipo']}", "x": (j + 0.5) * self.dx / 1000, "y": (i + 0.5) * self.dx / 1000,
                        "ang": round(ang, 3), "mineros": int(y.get("mineros", 0)), "id": int(y["id"])})
        return out

    # ------------------------------------------------------------------ series
    def _series_fase7(self):
        def s(id_, nombre, unidad, grupo, definicion):
            return {"id": id_, "nombre": nombre, "unidad": unidad, "grupo": grupo, "definicion": definicion,
                    "frecuencia": "semanal"}
        return [s("salidas", "Salidas al mundo", "número", "Infraestructura", "Puertas por donde entra y sale la carga: paradas, terminales, estaciones y puertos."),
                s("muelles", "Pares de muelles", "número", "Infraestructura", "Pares de muelles con champán o vapor que cruzan lagos y ríos."),
                s("carga_exterior_t", "Carga con el exterior", "t/año", "Infraestructura", "Toneladas al año que salen o entran por las puertas."),
                s("carga_agua_t", "Carga por el agua", "t/año", "Infraestructura", "Toneladas al año que cruzan el agua en canoa o entre muelles."),
                s("alcance_colonizacion", "Alcance de la colonización", "km equivalentes", "Población", "Hasta dónde se aleja de la puerta, en costo de viaje, una familia que llega (crece con los años y los caminos).")]

    def _registrar_fase7(self, put):
        if getattr(self, "salidas_v", 0) < 1 or "salidas" not in self.series:
            return
        put("salidas", len(self.puertas))
        put("muelles", len(getattr(self, "muelles", [])))
        put("carga_exterior_t", float(getattr(self, "_cg", np.zeros(1)).sum()) / 1000)
        put("carga_agua_t", float(getattr(self, "carga_canoa_t", 0.0)))
        put("alcance_colonizacion", self._alcance_colonizacion())
