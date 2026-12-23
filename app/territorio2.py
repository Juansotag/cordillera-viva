"""
Fase 2 del simulador de territorio: caminos que se abren solos, estado local (municipio, recaudo, servicios),
amenazas (inundación, sequía, deslizamiento, incendio, helada, plaga, epidemia) con pérdidas y memoria del riesgo,
delito y minería. Es un mixin de territorio.Partida: usa sus rejillas, hogares, lotes, noticias y series.
"""
from __future__ import annotations

import math

import numpy as np

SEM = 52
# usos nuevos (siguen a los de territorio.py)
DERRUMBE, MINA, QUEMADO = 9, 10, 11
NIVELES_CAMINO = ("", "trocha", "camino de herradura", "camino carreteable", "carretera")
# con qué tipo de vía del trazador (pestaña Terreno) se dibuja cada nivel de camino
VIA_DE_NIVEL = {
    1: dict(tipo_via="sendero", apariencia="sendero", pendiente_max_pct=25, ancho_m=1.5, tolerancia_m=0.5, radio_min_m=2, costo_tunel=120, costo_viaducto=15),
    2: dict(tipo_via="herradura", apariencia="herradura", pendiente_max_pct=18, ancho_m=2.5, tolerancia_m=1, radio_min_m=4, costo_tunel=100, costo_viaducto=18),
    3: dict(tipo_via="rural", apariencia="rural", pendiente_max_pct=14, ancho_m=6, tolerancia_m=3, radio_min_m=15, costo_tunel=45, costo_viaducto=14),
    4: dict(tipo_via="secundaria", apariencia="secundaria", pendiente_max_pct=10, ancho_m=9, tolerancia_m=8, radio_min_m=40, costo_tunel=25, costo_viaducto=11),
}
FACTOR_CAMINO = (1.0, 0.55, 0.35, 0.18, 0.10)       # costo por km frente a ir por el monte
UMBRAL_CAMINO = (0, 30, 90, 350, 1500)            # t/año para abrir (trocha) o mejorar cada nivel
COSTO_KM = (0, 0, 120, 900, 5000)                  # $ por km que paga el municipio para llevar a ese nivel
SERVICIOS = {
    # tipo: (nombre, costo de construir, costo por año, nivel mínimo del asentamiento, solo en la cabecera)
    "alcaldia": ("alcaldía", 250, 30, 4, True),
    "estacion_policia": ("estación de policía", 200, 60, 4, True),
    "carcel": ("cárcel", 150, 20, 4, True),
    "escuela": ("escuela", 100, 50, 1, False),
    "puesto_salud": ("puesto de salud", 150, 100, 2, False),
    "inspeccion": ("inspección de policía", 80, 40, 2, False),
    "hospital": ("hospital", 900, 400, 4, True),
}
PLAGAS = {"cafe": "roya", "cacao": "monilia", "maiz": "gusano cogollero", "frijol": "antracnosis", "papa": "gota",
          "platano": "sigatoka", "yuca": "mosca blanca", "cana": "barrenador", "tabaco": "moho azul", "fique": "pudrición",
          "arracacha": "pudrición de la raíz", "hortalizas": "pulgón"}
HELADA_SENS = {"papa": 0.15, "arracacha": 0.3, "maiz": 0.5, "frijol": 0.6, "cafe": 0.7, "hortalizas": 0.6, "platano": 0.8,
               "yuca": 0.7, "cacao": 0.9, "cana": 0.6, "tabaco": 0.7, "fique": 0.2}
COMBUSTIBLE = {0: 0.10, 1: 0.42, 2: 0.48, 3: 0.22, 4: 0.42, 5: 0.25, 8: 0.6, 11: 0.0}   # por uso (bosque, abierto...)
MINERALES = {
    # tipo: (bien, unidad por jornal típica, nombre)
    "oro": ("oro", 0.45, "oro de aluvión"),
    "carbon": ("carbon_min", 120.0, "carbón"),
    "sal": ("sal", 30.0, "sal"),
    "caliza": ("cal", 70.0, "caliza"),
    "arena": ("arena", 1.5, "arena y piedra de río"),
}


# lo que cuesta montar el puesto de cada minero (batea, pailas de sal, horno de cal, madera del socavón) y abrir la mina
# la primera vez (el socavón o el horno)
INVERSION_MINA = {"oro": 3.0, "arena": 5.0, "sal": 25.0, "caliza": 40.0, "carbon": 50.0}
APERTURA_MINA = {"oro": 0.0, "arena": 0.0, "sal": 40.0, "caliza": 100.0, "carbon": 150.0}

ARTICULO = {"cafe": "el café", "cacao": "el cacao", "maiz": "el maíz", "frijol": "el fríjol", "papa": "la papa",
            "platano": "el plátano", "yuca": "la yuca", "cana": "la caña", "tabaco": "el tabaco", "fique": "el fique",
            "arracacha": "la arracacha", "hortalizas": "las hortalizas"}


def _n(n, sing, plur):
    return f"{n} {sing if n == 1 else plur}"


def _miles(v, d=0):
    t = f"{v:,.{d}f}"
    return t.replace(",", "X").replace(".", ",").replace("X", ".")


def _clave(a, b):
    return (a, b) if a < b else (b, a)


class Fase2:
    # ------------------------------------------------------------------ preparación (y migración de partidas viejas)
    def _init_fase2(self, tr):
        res, c = tr["res"], tr["capas"]
        sh = self.z.shape
        self.hand = np.asarray(c["hand"], np.float32) if "hand" in c else np.full(sh, 50.0, np.float32)
        self.inund100 = np.asarray(c["inundacion_m"], np.float32) if "inundacion_m" in c else np.zeros(sh, np.float32)
        twi = np.asarray(c["twi"], np.float32) if "twi" in c else np.full(sh, 6.0, np.float32)
        self.lit = np.asarray(res.litologia, np.int8) if getattr(res, "litologia", None) is not None else np.zeros(sh, np.int8)
        self.z0 = self.z.copy()
        sus = np.clip((self.pend - 0.35) / 0.8, 0, 1) * (1 + 0.2 * (self.lit == 0)) * (0.7 + 0.3 * np.clip(twi / 12, 0, 1.5))
        sus[self.agua] = 0
        self.sus0 = sus.astype(np.float32)
        self.caminos = {}
        self.municipio = None
        self.servicios = []
        self.eventos = []
        self.perdidas_anuales = []
        self.perdida_anio = 0.0
        self.memoria = {k: np.zeros((self.nyc, self.nxc), np.float32) for k in ("inundacion", "deslizamiento", "incendio")}
        self.epidemias = {}
        self.tren = None
        self.sequia = None
        self.fiebre_oro_hasta = -1
        self.pool_materiales = 0.0
        self.sal_local = 0.0
        self.lluvia_rel = []                      # lluvia de la semana / la normal de esa semana
        self._quemas = []
        self.km_corte = 0.0
        n = len(self.p_nombre)
        self.p_herido = [0] * n
        self.p_preso = [-1] * n
        self.cont2 = {}
        self.lado_km = self.fc * self.dx / 1000
        self.inund_c = self._gruesa((self.inund100 > 0.2).astype(np.float32))
        self.sus_c = self._gruesa(self.sus0)
        self._yacimientos()

    def _migrar_fase2(self, tr):
        """Partidas de la fase 1: se les agregan las capas y estados de la fase 2 y sus series (en cero hacia atrás)."""
        if hasattr(self, "caminos"):
            return
        import territorio                              # la época de ahora trae los bienes de la fase 2 (oro, carbón...)
        self.E = territorio.cargar_epoca()
        self._init_fase2(tr)
        n = len(self.series.get("semana", []))
        for e in self._series_fase2():
            if e["id"] not in self.series:
                self.catalogo.append(e)
                self.series[e["id"]] = [0.0] * n
        for g in ("oro", "carbon_min", "cal", "arena"):
            self.p_ext.setdefault(g, float(self.E["bienes"][g]["precio"]))
            self.x_ext.setdefault(g, 0.0)
            if g not in self.bienes:
                self.bienes.append(g)
            k = f"prod_{g}"
            if k not in self.series:
                self.catalogo.append({"id": k, "nombre": f"Producción de {self.E['bienes'][g]['nombre'].lower()}",
                                      "unidad": f"{self.E['bienes'][g]['unidad']}/semana", "grupo": "Producción",
                                      "definicion": "Producción minera de la semana.", "frecuencia": "semanal"})
                self.series[k] = [0.0] * n
            k = f"precio_ext_{g}"
            if k not in self.series:
                self.catalogo.append({"id": k, "nombre": f"Precio externo: {self.E['bienes'][g]['nombre'].lower()}",
                                      "unidad": f"$/{self.E['bienes'][g]['unidad']}", "grupo": "Precios",
                                      "definicion": "Precio en el mundo exterior, puesto en la puerta.", "frecuencia": "semanal"})
                self.series[k] = [0.0] * n
        for m in self.mercados:
            for g in self.bienes:
                m["p"].setdefault(g, self.p_ext[g])
                m["S"].setdefault(g, 0.0)
                m["D"].setdefault(g, 0.0)
        self._recalcular_transporte()

    def _c(self, flat):
        i, j = divmod(int(flat), self.nx)
        return (i // self.fc) * self.nxc + j // self.fc

    def _cxy(self, c):
        ci, cj = divmod(int(c), self.nxc)
        return (cj + 0.5) * self.lado_km, (ci + 0.5) * self.lado_km

    def _sumar(self, k, v):
        self.cont2[k] = self.cont2.get(k, 0.0) + v

    # ------------------------------------------------------------------ caminos
    def _factores_aristas(self, a, b):
        """Factor de costo de cada arista de la rejilla gruesa según su camino, cortes y tren."""
        f = np.ones(len(a))
        if not self.caminos and not self.tren:
            return f
        idx = {k: v for k, v in self.caminos.items()}
        for q in range(len(a)):
            k = (int(a[q]), int(b[q])) if a[q] < b[q] else (int(b[q]), int(a[q]))
            e = idx.get(k)
            if e is None:
                continue
            fac = FACTOR_CAMINO[e["nivel"]]
            if e.get("tren"):
                fac = min(fac, 0.05)
            if e.get("cortado", -1) > self.semana:
                fac = max(fac, 1.0) * 4.0
            f[q] = fac
        return f

    def _trafico_mes(self):
        """Carga (t/año) que pasa por cada arista: cada celda gruesa manda lo suyo a su mercado y lo de exportar a la
        puerta por el camino más barato. Donde pasa bastante, la comunidad abre una trocha."""
        if not hasattr(self, "pred"):
            return
        N = self.nyc * self.nxc
        cm, cg = np.zeros(N), np.zeros(N)
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                c = self._c(h.casa)
                cm[c] += getattr(h, "carga_m", 0.0) * SEM
                cg[c] += getattr(h, "carga_g", 0.0) * SEM
        flujo = {}
        mer = self.mercado_de.ravel()
        n_puertas = len(self.puertas)

        def caminar(c, m, kg):
            pr = self.pred[m]
            guard = 0
            while guard < 400:
                p = pr[c]
                if p < 0:
                    break
                k = _clave(p, c)
                flujo[k] = flujo.get(k, 0.0) + kg
                c = p
                guard += 1
        for c in np.nonzero(cm > 1)[0]:
            caminar(int(c), int(mer[c]), cm[c])
        for c in np.nonzero(cg > 1)[0]:
            q = int(np.argmin([self.km_mercado[k, c] for k in range(n_puertas)]))
            caminar(int(c), q, cg[c])
        cambio = False
        for k, e in self.caminos.items():
            e["trafico"] = 0.8 * e["trafico"] + 0.2 * flujo.pop(k, 0.0) / 1000
        nuevas = 0
        for k, kg in flujo.items():
            t = kg / 1000
            if t >= UMBRAL_CAMINO[1]:
                self.caminos[k] = {"nivel": 1, "trafico": t, "abierto": self.semana, "bajo": 0}
                nuevas += 1
        if nuevas:
            cambio = True
            self._sumar("km_trocha_nueva", nuevas * self.lado_km)
            if "primera_trocha" not in self.hitos:
                self.hitos.add("primera_trocha")
                self._noticia("caminos", f"Los vecinos abren la primera trocha del territorio, rumbo a {self.puertas[0]['nombre']}.",
                              self.puertas[0]["x"], self.puertas[0]["y"])
        # cada asentamiento: ¿ya tiene camino continuo a su mercado?
        for a in self.asentamientos:
            if not a["vivo"]:
                continue
            c = self._c(a["i"] * self.nx + a["j"])
            q = int(np.argmin([self.km_mercado[k, c] for k in range(n_puertas)]))
            pr, nivel_min, cc, guard = self.pred[q], 9, c, 0
            while guard < 400:
                p = pr[cc]
                if p < 0:
                    break
                e = self.caminos.get(_clave(p, cc))
                nivel_min = min(nivel_min, e["nivel"] if e else 0)
                cc = p
                guard += 1
            if guard == 0:
                continue
            if nivel_min >= 1 and a.get("camino", 0) < nivel_min:
                txt = f"{a['nombre']} queda unido a {self.puertas[q]['nombre']} por {NIVELES_CAMINO[nivel_min]}."
                a.setdefault("historia", []).append((self.semana, txt))
                if nivel_min >= 2 or a.get("camino", 0) == 0:
                    self._noticia("caminos", txt, *self._xy(a["i"] * self.nx + a["j"]))
                a["camino"] = nivel_min
        if cambio:
            self._recalcular_transporte()
        self._pedir_trazados()
        return cambio

    def _pedir_trazados(self):
        """Cada asentamiento con camino a la puerta se dibuja con el trazador de vías: se une al asentamiento mayor más
        cercano que ya esté trazado y quede de camino a la puerta (la red crece como un árbol), o a la puerta. Se vuelve
        a trazar cuando el camino sube de nivel. El trazado es solo el dibujo: la economía usa la red de la rejilla."""
        if not hasattr(self, "trazados"):
            self.trazados, self.trazos_pendientes = {}, []
        if self.trazos_pendientes:                     # de a uno: así cada camino nuevo puede empatar con los ya trazados
            return
        pend = set()
        n_p = len(self.puertas)
        for a in sorted((a for a in self.asentamientos if a["vivo"] and a.get("camino", 0) >= 1), key=lambda a: -a["poblacion"]):
            clave = f"a{a['id']}"
            nivel = int(a["camino"])
            t = self.trazados.get(clave)
            if clave in pend or (t is not None and t["nivel"] >= nivel and not (t.get("fallo") and self.semana - t["semana"] > SEM)):
                continue
            c = self._c(a["i"] * self.nx + a["j"])
            q = int(np.argmin([self.km_mercado[k, c] for k in range(n_p)]))
            mi_costo = self.km_mercado[q, c]
            ax, ay = self._xy(a["i"] * self.nx + a["j"])
            px, py = self.puertas[q]["x"], self.puertas[q]["y"]
            destino, d_min, nombre = (px, py), math.hypot(px - ax, py - ay), self.puertas[q]["nombre"]
            for b in self.asentamientos:
                if b is a or not b["vivo"] or f"a{b['id']}" not in self.trazados or b["poblacion"] < a["poblacion"]:
                    continue
                cb = self._c(b["i"] * self.nx + b["j"])
                if self.km_mercado[q, cb] >= mi_costo:
                    continue
                bx, by = self._xy(b["i"] * self.nx + b["j"])
                d = math.hypot(bx - ax, by - ay)
                if d < d_min and d > 0.3:
                    destino, d_min, nombre = (bx, by), d, b["nombre"]
            self.trazos_pendientes.append({"clave": clave, "origen": [round(ax, 4), round(ay, 4)],
                                           "destino": [round(destino[0], 4), round(destino[1], 4)], "nivel": nivel,
                                           "nombre": f"{a['nombre']} – {nombre}"})
            return

    def guardar_trazado(self, job, ruta):
        """Lo devuelve el trabajador del servidor: el eje de la vía trazada (o None si no hubo ruta)."""
        self.trazos_pendientes = [j for j in self.trazos_pendientes if j["clave"] != job["clave"]]
        if not ruta or not ruta.get("xy_km"):
            xy = self._ruta_rejilla(job["origen"], job["destino"])
            if xy:
                L = sum(math.hypot(xy[k + 1][0] - xy[k][0], xy[k + 1][1] - xy[k][1]) for k in range(len(xy) - 1))
                self.trazados[job["clave"]] = {"nivel": job["nivel"], "semana": self.semana, "nombre": job["nombre"], "xy": xy,
                                               "largo_km": round(L, 3), "rejilla": True, "via": VIA_DE_NIVEL[job["nivel"]]}
            else:
                self.trazados[job["clave"]] = {"nivel": job["nivel"], "fallo": True, "semana": self.semana}
            self._pedir_trazados()
            return
        xy = ruta["xy_km"]
        paso = max(1, len(xy) // 400)
        self.trazados[job["clave"]] = {
            "nivel": job["nivel"], "semana": self.semana, "nombre": job["nombre"], "xy": xy[::paso] + ([xy[-1]] if (len(xy) - 1) % paso else []),
            "largo_km": ruta.get("largo_km"), "puentes": ruta.get("puentes"), "tuneles": ruta.get("tuneles"),
            "ruta": {k: ruta[k] for k in ("xy_km", "perfil", "estructuras", "puentes_km", "alcantarillas_km", "largo_km") if k in ruta},
            "via": VIA_DE_NIVEL[job["nivel"]]}
        if job["nivel"] >= 2 and f"traza_{job['clave']}_{job['nivel']}" not in self.hitos:
            self.hitos.add(f"traza_{job['clave']}_{job['nivel']}")
            extra = []
            if ruta.get("puentes"):
                extra.append(f"{ruta['puentes']} puente{'s' if ruta['puentes'] != 1 else ''}")
            if ruta.get("tuneles"):
                extra.append(f"{ruta['tuneles']} túnel{'es' if ruta['tuneles'] != 1 else ''}")
            self._noticia("caminos", f"Queda trazado el {NIVELES_CAMINO[job['nivel']]} {job['nombre']}: {_miles(ruta.get('largo_km') or 0, 1)} km"
                                     + (f", con {' y '.join(extra)}." if extra else "."), job["origen"][0], job["origen"][1])
        self._pedir_trazados()                         # el siguiente, sin esperar al mes

    def _ruta_rejilla(self, origen, destino):
        """Cuando el trazador de vías no encuentra ruta: el camino más barato por la rejilla de la economía (celdas de
        250 m, el costo sube con la pendiente y el monte), suavizado. Sigue el terreno; nunca es una línea recta por
        encima de todo."""
        from scipy.sparse.csgraph import dijkstra
        G = getattr(self, "_G", None)
        if G is None:
            return None
        lado = self.fc * self.dx / 1000

        def celda(p):
            ci = int(np.clip(p[1] / lado, 0, self.nyc - 1))
            cj = int(np.clip(p[0] / lado, 0, self.nxc - 1))
            return ci * self.nxc + cj
        a, b = celda(origen), celda(destino)
        if a == b:
            return [list(origen), list(destino)]
        D, pr = dijkstra(G, indices=a, return_predecessors=True)
        if not np.isfinite(D[b]):
            return None
        cad, c, guard = [], b, 0
        while c != a and c >= 0 and guard < 5000:
            cad.append(c)
            c = int(pr[c])
            guard += 1
        cad.append(a)
        cad.reverse()
        pts = [list(origen)] + [[(c % self.nxc + 0.5) * lado, (c // self.nxc + 0.5) * lado] for c in cad[1:-1]] + [list(destino)]
        for _ in range(3):                                   # Chaikin: esquinas redondeadas
            nuevo = [pts[0]]
            for k in range(len(pts) - 1):
                p, q = pts[k], pts[k + 1]
                nuevo += [[0.75 * p[0] + 0.25 * q[0], 0.75 * p[1] + 0.25 * q[1]], [0.25 * p[0] + 0.75 * q[0], 0.25 * p[1] + 0.75 * q[1]]]
            nuevo.append(pts[-1])
            pts = nuevo
        return [[round(x, 4), round(y, 4)] for x, y in pts]

    def _km_red(self):
        """Km de camino por nivel (lista de 5) y km cortados."""
        km = [0.0] * 5
        cort = 0.0
        for (a, b), e in self.caminos.items():
            L = self.lado_km * (math.sqrt(2) if (a // self.nxc != b // self.nxc and a % self.nxc != b % self.nxc) else 1)
            km[e["nivel"]] += L
            if e.get("cortado", -1) > self.semana:
                cort += L
        return km, cort

    def _vista_red(self):
        """Lo que se dibuja de la red: tramos de la rejilla y caminos trazados."""
        cam = []
        for (a, b), e in self.caminos.items():
            xa, ya = self._cxy(a)
            xb, yb = self._cxy(b)
            cam.append([round(xa, 3), round(ya, 3), round(xb, 3), round(yb, 3), e["nivel"], int(e.get("cortado", -1) > self.semana),
                        int(bool(e.get("tren")))])
        traz = [{"nivel": t["nivel"], "xy": t["xy"], "nombre": t.get("nombre")} for t in getattr(self, "trazados", {}).values()
                if t.get("xy")]
        return cam, traz

    def _mantenimiento_red(self):
        return sum((0, 0, 10, 60, 250)[e["nivel"]] * self.lado_km for e in self.caminos.values())

    def _camino_cerca(self, i, j):
        """Nivel (nombre) del mejor camino que pasa por la celda (i, j), o None."""
        c = self._c(i * self.nx + j)
        return max([NIVELES_CAMINO[e["nivel"]] for k_, e in self.caminos.items() if c in k_] or [""], key=len) or None

    def _mejorar_caminos(self, presupuesto, rebaja=1.0):
        """El municipio mejora los tramos con más tráfico; devuelve lo gastado."""
        cand = []
        for k, e in self.caminos.items():
            n = e["nivel"]
            if n < 4 and e["trafico"] >= UMBRAL_CAMINO[n + 1] * rebaja:
                a, b = k
                largo = self.lado_km * (math.sqrt(2) if (a // self.nxc != b // self.nxc and a % self.nxc != b % self.nxc) else 1)
                cand.append((e["trafico"] / (COSTO_KM[n + 1] * largo), k, n + 1, largo))
        cand.sort(reverse=True)
        gasto, km = 0.0, {}
        for _, k, n, largo in cand:
            costo = COSTO_KM[n] * largo
            if gasto + costo > presupuesto:
                break
            self.caminos[k]["nivel"] = n
            gasto += costo
            km[n] = km.get(n, 0) + largo
        if km:
            acum = getattr(self, "km_mejorados_anio", {})
            for n, v in km.items():
                acum[n] = acum.get(n, 0.0) + v
            self.km_mejorados_anio = acum
            self.pool_materiales += 0.3 * gasto
            self._recalcular_transporte()
        return gasto

    def _anio_caminos(self):
        acum = getattr(self, "km_mejorados_anio", {})
        if acum:
            partes = [f"{_miles(v, 1)} km a {NIVELES_CAMINO[n]}" for n, v in sorted(acum.items(), reverse=True)]
            self._noticia("estado", f"Este año el municipio mejoró sus caminos: {', '.join(partes)}.")
            self.km_mejorados_anio = {}
        quitar = []
        for k, e in self.caminos.items():
            if e.get("tren"):
                continue
            if e["trafico"] < 0.2 * UMBRAL_CAMINO[e["nivel"]]:
                e["bajo"] += 1
            else:
                e["bajo"] = 0
            if e["bajo"] >= 3:
                e["nivel"] -= 1
                e["bajo"] = 0
                if e["nivel"] <= 0:
                    quitar.append(k)
        for k in quitar:
            del self.caminos[k]
        if quitar:
            self._recalcular_transporte()

    def _puertas_y_tren(self):
        """Una segunda puerta para los pueblos lejanos y, con mucha carga de exportación, el tren entre dos puertas."""
        # (con la fase 7 las salidas nuevas las decide _salida_por_tierra y _puerto_exterior, con su cuenta de ahorro)
        if not hasattr(self, "salidas_v") and self.municipio and len(self.puertas) == 1 and self.municipio["tesoro"] > 600:
            lejos = [a for a in self.asentamientos if a["vivo"] and a["nivel"] >= 2]
            if lejos:
                cs = [self._c(a["i"] * self.nx + a["j"]) for a in lejos]
                costo = [self.km_mercado[0, c] for c in cs]
                med = float(np.median(self.km_mercado[0][np.isfinite(self.km_mercado[0])]))
                q = int(np.argmax(costo))
                if costo[q] > 1.8 * med:
                    a = lejos[q]
                    borde = np.zeros(self.z.shape, bool)
                    borde[[0, -1], :] = True
                    borde[:, [0, -1]] = True
                    ok = borde & np.isin(self.uso, (0, 1, 2, 3, 4)) & (self.pend < 0.6)
                    ii, jj = np.nonzero(ok)
                    if len(ii):
                        d = np.hypot(ii - a["i"], jj - a["j"])
                        k = int(np.argmin(d))
                        i, j = self._puerta_adentro(int(ii[k]), int(jj[k]))
                        nom = self._nombre_lugar(i, j, puerta=True)
                        self.puertas.append({"id": 1, "i": i, "j": j, "x": (j + 0.5) * self.dx / 1000, "y": (i + 0.5) * self.dx / 1000,
                                             "tipo": "parada", "nombre": f"Parada de mulas de {nom}", "lugar": nom})
                        self.municipio["tesoro"] -= 500
                        self._noticia("caminos", f"Se abre una segunda salida al mundo: la Parada de mulas de {nom}, pensada para {a['nombre']}.",
                                      self.puertas[-1]["x"], self.puertas[-1]["y"])
                        self._recalcular_transporte()
        exp_t = self.series["exportaciones"][-52:] if self.series.get("exportaciones") else []
        carga = getattr(self, "carga_anual", 0.0) * 0.02 * SEM / 1000
        if self.tren is None and len(self.puertas) >= 2 and carga > 2000:
            self.tren_espera = getattr(self, "tren_espera", 0) + 1
            if self.tren_espera >= 24:
                self._construir_tren()
        _ = exp_t

    def _construir_tren(self):
        from scipy.sparse.csgraph import dijkstra
        a, b = self.puertas[0], self.puertas[1]
        ca, cb = self._c(a["i"] * self.nx + a["j"]), self._c(b["i"] * self.nx + b["j"])
        _, pred = dijkstra(self._G, indices=[ca], return_predecessors=True)
        ruta, c = [cb], cb
        while c != ca and pred[0, c] >= 0:
            c = int(pred[0, c])
            ruta.append(c)
        for u, v in zip(ruta[:-1], ruta[1:]):
            k = _clave(u, v)
            e = self.caminos.setdefault(k, {"nivel": 1, "trafico": 0.0, "abierto": self.semana, "bajo": 0})
            e["tren"] = True
        estaciones = []
        for s in self.asentamientos:
            if s["vivo"]:
                cs = self._c(s["i"] * self.nx + s["j"])
                if any(math.hypot(cs // self.nxc - r // self.nxc, cs % self.nxc - r % self.nxc) * self.lado_km < 0.8 for r in ruta):
                    estaciones.append(s["nombre"])
                    s["estacion"] = True
        self.tren = {"ruta": ruta, "semana": self.semana, "estaciones": estaciones}
        txt = f"Llega el tren: la Nación tiende la línea entre {a['nombre']} y {b['nombre']}"
        txt += f", con estaciones en {', '.join(estaciones)}." if estaciones else "."
        self._noticia("caminos", txt)
        self._recalcular_transporte()

    # ------------------------------------------------------------------ estado local
    def _estado_mes(self):
        nv = self.E["asentamientos"]["niveles"]
        n_cab = len(nv) - 1
        if self.municipio is None:
            # el municipio nace cuando el territorio llega a "municipio_pob" habitantes (800 por defecto): su cabecera es
            # el asentamiento mayor, sea del tamaño que sea (en Colombia la mayoría de la gente de un municipio rural vive
            # fuera del casco, y la cabecera crece después, con la alcaldía, la escuela y el mercado)
            pob = self.series["poblacion"][-1] if self.series.get("poblacion") else 0
            umbral = self.E["asentamientos"].get("municipio_pob", 800)
            cab = [a for a in self.asentamientos if a["vivo"]] if pob >= umbral else []
            if cab:
                a = max(cab, key=lambda x: x["poblacion"])
                self.municipio = {"cabecera": a["id"], "nombre": a["nombre"], "tesoro": 0.0, "creado": self.semana,
                                  "recaudo_anio": 0.0, "gasto_anio": 0.0}
                txt = f"Nace el municipio de {a['nombre']}: tendrá alcalde, recaudará impuestos y abrirá escuelas y caminos."
                a.setdefault("historia", []).append((self.semana, txt))
                self._noticia("estado", txt, *self._xy(a["i"] * self.nx + a["j"]))
            return
        M = self.municipio
        # funcionamiento de lo que ya existe
        pob = self.series["poblacion"][-1] if self.series.get("poblacion") else 0
        if getattr(self, "sociedad_v", 0) >= 1:          # el personal se paga aparte (fase 10): aquí solo el edificio
            anual = 0.3 * sum(SERVICIOS[s["tipo"]][2] for s in self.servicios)
        else:
            anual = sum(SERVICIOS[s["tipo"]][2] for s in self.servicios) * (1 + pob / 1000)   # maestros, médicos, policías
        anual += self._mantenimiento_red()                             # mantenimiento por km y año
        M["costo_anual"] = anual
        libre = M["tesoro"]
        if getattr(self, "sociedad_v", 0) >= 1 and hasattr(self, "_reserva_nomina"):
            libre -= self._reserva_nomina() / 3            # primero los sueldos del mes; el mantenimiento con lo que quede
        pago = max(0.0, min(libre, anual / 12))
        M["mant_falta"] = M.get("mant_falta", 0.0) + anual / 12 - pago     # lo que no alcanzó: los caminos se gastan
        M["tesoro"] -= pago
        M["gasto_anio"] += pago
        self._sumar("gasto_municipal", pago)
        # obras nuevas por prioridad
        cab = next((a for a in self.asentamientos if a["id"] == M["cabecera"]), None)
        tiene = {(s["tipo"], s["asent"]) for s in self.servicios}
        vivos = sorted([a for a in self.asentamientos if a["vivo"]], key=lambda a: -a["poblacion"])
        pedidos = []
        for tipo in ("alcaldia", "estacion_policia", "carcel"):
            if cab and (tipo, cab["id"]) not in tiene:
                pedidos.append((tipo, cab))
        for a in vivos:
            if a["nivel"] >= SERVICIOS["escuela"][3] and ("escuela", a["id"]) not in tiene:
                pedidos.append(("escuela", a))
        for a in vivos:
            if a["nivel"] >= SERVICIOS["puesto_salud"][3] and ("puesto_salud", a["id"]) not in tiene:
                pedidos.append(("puesto_salud", a))
            if a["nivel"] >= SERVICIOS["inspeccion"][3] and a["id"] != M["cabecera"] and ("inspeccion", a["id"]) not in tiene:
                pedidos.append(("inspeccion", a))
        pob_t = self.series["poblacion"][-1] if self.series.get("poblacion") else 0
        if cab and pob_t >= 3000 and ("hospital", cab["id"]) not in tiene:
            pedidos.append(("hospital", cab))
        for tipo, a in pedidos:
            cerr = getattr(self, "cerrados", {}).get((tipo, a["id"]))
            if cerr is not None and (cerr > self.semana or M.get("presupuesto", {}).get("decisiones")):
                continue                                  # el concejo lo cerró: no se reabre mientras siga recortando
            costo = SERVICIOS[tipo][1]
            if M["tesoro"] - costo < 80:
                break
            M["tesoro"] -= costo
            M["gasto_anio"] += costo
            self._sumar("gasto_municipal", costo)
            self.pool_materiales += 0.3 * costo
            self.servicios.append({"tipo": tipo, "asent": a["id"], "semana": self.semana, "i": a["i"], "j": a["j"]})
            if hasattr(self, "_sid") and getattr(self, "sociedad_v", 0) >= 1:
                self._sid(self.servicios[-1])
            txt = f"Se inaugura {'la' if SERVICIOS[tipo][0][-1] in 'aón' and tipo != 'hospital' else 'el'} {SERVICIOS[tipo][0]} de {a['nombre']}."
            if tipo == "hospital":
                txt = f"Se inaugura el hospital de {a['nombre']}."
            elif tipo == "puesto_salud":
                txt = f"Se inaugura el puesto de salud de {a['nombre']}."
            a.setdefault("historia", []).append((self.semana, txt))
            self._noticia("estado", txt, *self._xy(a["i"] * self.nx + a["j"]))
        self._jarillon(M)
        self._reserva_forestal()
        res = 200 + (self._reserva_nomina() if getattr(self, "sociedad_v", 0) >= 1 else 0.0)   # la nómina va primero
        if M["tesoro"] > res + 100:
            g = self._mejorar_caminos(M["tesoro"] - res, rebaja=0.5 if M["tesoro"] > 5000 else 1.0)
            M["tesoro"] -= g
            M["gasto_anio"] += g
            self._sumar("gasto_municipal", g)
        # servicios cerca de cada hogar (para salud, escuela y policía)
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                h.serv = self._servicios_cerca(h.casa)

    def _jarillon(self, M):
        """Con plata en caja, el municipio levanta un jarillón donde las crecientes ya golpearon a muchas casas: la
        zona protegida (unos 750 m) no se inunda con crecientes de menos de ~50 años; con una mayor, el agua lo pasa."""
        if M["tesoro"] < 2500 or self.semana - getattr(self, "ult_jarillon", -999) < 2 * SEM:
            return
        if not hasattr(self, "jarillon"):
            self.jarillon = np.zeros((self.nyc, self.nxc), bool)
        casas = np.zeros((self.nyc, self.nxc), np.float32)
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                i, j = divmod(h.casa, self.nx)
                if self.inund100[i, j] > 0.2:
                    casas[i // self.fc, j // self.fc] += 1
        score = casas * self.memoria["inundacion"] * ~self.jarillon
        if score.max() < 2.0:
            return
        ci, cj = np.unravel_index(int(np.argmax(score)), score.shape)
        zona = np.zeros_like(self.jarillon)
        zona[max(0, ci - 1):ci + 2, max(0, cj - 1):cj + 2] = True     # unos 750 m de orilla
        self.ult_jarillon = self.semana
        costo = 1500.0
        M["tesoro"] -= costo
        M["gasto_anio"] += costo
        self._sumar("gasto_municipal", costo)
        self.pool_materiales += 0.5 * costo
        self.jarillon |= zona
        x, y = self._cxy(ci * self.nxc + cj)
        a = self._asentamiento_cerca(int((ci + 0.5) * self.fc) * self.nx + int((cj + 0.5) * self.fc), 2.5)
        donde = f" en {a['nombre']}" if a else ""
        self._noticia("estado", f"El municipio levanta un jarillón{donde} para proteger {int(score.max())} casas de las crecientes.", x, y)

    def _reserva_forestal(self):
        """Cuando queda menos de una cuarta parte de monte, el municipio declara reserva forestal las cabeceras y las
        laderas más empinadas que aún tienen monte: ahí ya no se puede tumbar y el rastrojo vuelve a ser bosque."""
        if getattr(self, "reserva_declarada", False):
            return
        util = (self.uso != 6) & (self.uso != 7)
        monte = (self.uso == 0)
        frac = float(monte.sum()) / max(1, int(util.sum()))
        if frac > 0.25:
            return
        mc = self._gruesa(monte.astype(np.float32))
        zc = self._gruesa(self.z)
        alto = zc >= np.percentile(zc, 65)
        score = (self.sus_c + 0.5 * alto) * (mc > 0.15)
        if score.max() <= 0:
            return
        n = max(4, int(0.15 * self.nyc * self.nxc))
        umbral = np.sort(score.ravel())[-n]
        elegidas = (score >= umbral) & (score > 0)
        fino = np.repeat(np.repeat(elegidas, self.fc, 0), self.fc, 1)[:self.ny, :self.nx]
        celdas = fino & np.isin(self.uso, (0, 1, 2)) & (self.lote_de == -1)
        self.lote_de[celdas] = -2
        self.reserva_declarada = True
        ha = float(celdas.sum()) * self.dx * self.dx / 10000
        self._noticia("estado", f"El municipio declara reserva forestal {_miles(ha)} ha de cabeceras y laderas empinadas: "
                                "ahí ya no se puede tumbar monte.")
        self.ver_mapa += 1

    def _servicios_cerca(self, flat):
        i, j = divmod(int(flat), self.nx)
        out = {}
        for s in self.servicios:
            d = math.hypot(s["i"] - i, s["j"] - j) * self.dx / 1000
            t = s["tipo"]
            if (t == "escuela" and d < 2.5 and self.semana - s["semana"] > 8 * SEM) or \
               (t in ("puesto_salud", "hospital") and d < 3.5) or (t in ("estacion_policia", "inspeccion") and d < 3.0):
                out[t] = True
        return out

    def _impuesto(self, h, ingreso):
        if self.municipio is None or ingreso <= 0:
            return 0.0
        M = self.municipio
        if getattr(self, "sociedad_v", 0) >= 1 and getattr(self, "gob", None):
            tasa = self._tasa_impuesto()                   # la del partido del alcalde, por la eficiencia del recaudo
        else:
            tasa = 0.03 if M["tesoro"] < 3 * max(M.get("costo_anual", 0.0), 300.0) else 0.01
        t = tasa * ingreso
        h.dinero -= t
        self.municipio["tesoro"] += t
        self.municipio["recaudo_anio"] += t
        self._sumar("recaudo", t)
        return t

    # ------------------------------------------------------------------ amenazas
    def _lluvia_rel_semana(self, mes):
        r = self.lluvia_f / max(1e-6, float(self._ESTACION[mes]))
        self.lluvia_rel.append(r)
        self.lluvia_rel = self.lluvia_rel[-60:]

    def _sequia_indice(self, n=12):
        lr = self.lluvia_rel[-n:]
        return float(np.mean(lr)) if lr else 1.0

    def _amenazas_semana(self, mes):
        self._lluvia_rel_semana(mes)
        # tormenta de la semana: periodo de retorno, más frecuentes con el calentamiento y en las lluvias
        u = max(1e-9, float(self.rng.random()))
        T = 1.0 / (SEM * u) * float(self._ESTACION[mes]) ** 1.5 * math.exp(-0.3 * self.clima_e) * (1 + 0.33 * self.dT)
        if T >= 2.0:
            T = min(T, 500.0)
            self._inundacion(T)
            self._deslizamientos(T)
        self._incendios(mes)
        if self._ESTACION[mes] < 0.8 and self.rng.random() < 0.2:
            self._helada()
        # sequía: el índice de 12 semanas
        s = self._sequia_indice()
        if self.sequia is None and s < 0.42 and len(self.lluvia_rel) >= 12:
            self.sequia = {"inicio": self.semana, "perdida": 0.0}
            self._noticia("amenaza", "Empieza la sequía: en tres meses ha llovido menos de la mitad de lo normal.")
        elif self.sequia is not None and s > 0.85:
            d = self.semana - self.sequia["inicio"]
            per = self.sequia["perdida"]
            self._registrar_evento("sequía", None, 0, 0, 0, per, extra={"semanas": d})
            self._noticia("amenaza", f"Termina la sequía después de {d} semanas; las cosechas y el ganado perdidos valen ${_miles(per)}.")
            self.sequia = None
        if self.sequia is not None and self.semana % 4 == 0:
            for h in self.hogares.values():
                if h.vivo and h.reses:
                    muere = int(self.rng.binomial(h.reses, 0.01))
                    if muere:
                        h.reses -= muere
                        v = muere * self.p_ext["ganado"]
                        self.sequia["perdida"] += v
                        self._sumar("perdida_sequía", v)

    def _registrar_evento(self, tipo, xy, muertos, heridos, familias, perdida, ha=0.0, extra=None):
        xy = (float(xy[0]), float(xy[1])) if xy else None
        e = {"id": len(self.eventos), "tipo": tipo, "semana": self.semana, "x": xy[0] if xy else None, "y": xy[1] if xy else None,
             "muertos": int(muertos), "heridos": int(heridos), "familias": int(familias), "perdida": round(float(perdida), 1),
             "ha": round(float(ha), 1)}
        if extra:
            e.update(extra)
        self.eventos.append(e)
        self.perdida_anio += perdida
        self._sumar("muertos_desastre", muertos)
        self._sumar("heridos", heridos)
        self._sumar("familias_afectadas", familias)
        return e

    def _valor_lote(self, lt):
        if lt.cultivo == "potrero" or lt.cultivo not in self.E["cultivos"]:
            return 0.0
        c = self.E["cultivos"][lt.cultivo]
        frac = 1.0 if not c["perenne"] else c["cosecha_cada_sem"] / 52
        return c["rend_kg_ha"] * frac * lt.ha * 0.5 * self.p_ext[c["producto"]]

    def _danios(self, mask, sev, tipo, k_muerte, k_herido, destruye=0.6):
        """Daño sobre celdas finas (mask bool, sev 0-1 en esas celdas). Devuelve (muertos, heridos, familias, $)."""
        perdida = 0.0
        # cultivos
        ids, cuenta = np.unique(self.lote_de[mask], return_counts=True)
        sev_m = sev[mask] if isinstance(sev, np.ndarray) else np.full(int(mask.sum()), sev)
        lot_m = self.lote_de[mask]
        for lid, n in zip(ids, cuenta):
            if lid < 0 or lid not in self.lotes:
                continue
            lt = self.lotes[lid]
            f = float(n) / max(1, len(lt.celdas)) * float(sev_m[lot_m == lid].mean())
            if lt.estado == "cultivo":
                lt.dano = min(1.0, getattr(lt, "dano", 0.0) + f)
                perdida += self._valor_lote(lt) * f
            elif lt.estado == "potrero":
                h = self.hogares.get(lt.hogar)
                if h and h.reses:
                    pierde = int(round(h.reses * f * 0.3))
                    h.reses -= pierde
                    perdida += pierde * self.p_ext["ganado"]
        # casas y personas
        muertos = heridos = familias = 0
        sev_full = sev if isinstance(sev, np.ndarray) else None
        for h in list(self.hogares.values()):
            if not h.vivo or h.casa < 0:
                continue
            i, j = divmod(h.casa, self.nx)
            if not mask[i, j]:
                continue
            s = float(sev_full[i, j]) if sev_full is not None else float(sev)
            familias += 1
            if s >= destruye:
                perdida += 40 + 0.5 * sum(h.despensa.values()) * 0.1
                h.despensa = {g: q * 0.3 for g, q in h.despensa.items()}
                h.historia.append((self.semana, f"La {tipo} le destruye la casa."))
                nueva = self._buscar_sitio(h.casa, radio_km=1.0, cerca_de=h.casa)
                if nueva is not None:
                    w = self.uso[max(0, i - 1):i + 2, max(0, j - 1):j + 2]
                    w[w == 5] = 2
                    self._poner_casa(h, nueva)
            else:
                perdida += 10
                h.despensa = {g: q * 0.75 for g, q in h.despensa.items()}
            for p in list(h.miembros):
                if not self.p_vivo[p]:
                    continue
                r = float(self.rng.random())
                if r < k_muerte * s:
                    self._muere(p, tipo)
                    muertos += 1
                elif r < (k_muerte + k_herido) * s:
                    self.p_herido[p] = int(self.rng.integers(4, 20))
                    self.p_salud[p] = max(0.1, self.p_salud[p] - 0.35)
                    heridos += 1
        self._sumar(f"perdida_{tipo}", perdida)
        return muertos, heridos, familias, perdida

    def _cortar_caminos(self, mask, semanas):
        frac = self._gruesa(mask.astype(np.float32))
        malas = set(np.nonzero(frac.ravel() > 0.15)[0].tolist())
        n, costo = 0, 0.0
        for k, e in self.caminos.items():
            if k[0] in malas or k[1] in malas:
                e["cortado"] = self.semana + int(semanas)
                n += 1
                costo += (20, 20, 60, 300, 1200)[e["nivel"]] * self.lado_km
        if n:
            self._recalcular_transporte()
            if self.municipio:
                pago = min(self.municipio["tesoro"], costo)
                self.municipio["tesoro"] -= pago
                self._sumar("gasto_municipal", pago)
        self._ultimo_costo_vias = costo
        return n

    def _memoria_suma(self, tipo, mask, s=1.0):
        f = self._gruesa(mask.astype(np.float32))
        m = self.memoria[tipo]
        m += (f > 0.05) * (0.5 + 0.5 * s)
        np.clip(m, 0, 1, out=m)

    def _lugar(self, mask):
        ii, jj = np.nonzero(mask)
        if not len(ii):
            return None, ""
        i, j = int(np.median(ii)), int(np.median(jj))
        a = self._asentamiento_cerca(i * self.nx + j, 2.5)
        return ((j + 0.5) * self.dx / 1000, (i + 0.5) * self.dx / 1000), (f" cerca de {a['nombre']}" if a else "")

    def _inundacion(self, T):
        if not (self.inund100 > 0.05).any():
            return
        d = self.inund100 * min(1.5, math.log(T) / math.log(100)) ** 0.8
        jar = getattr(self, "jarillon", None)
        rebosa = False
        if jar is not None and jar.any():
            fino = np.repeat(np.repeat(jar, self.fc, 0), self.fc, 1)[:self.ny, :self.nx]
            if T < 50:
                d = np.where(fino, 0.0, d)
            else:
                rebosa = bool((fino & (d > 0.15)).any())
        if hasattr(self, "efecto_canal"):              # canales: protegen el casco y empujan el agua aguas abajo
            d = self.efecto_canal(d, T)
        mask = (d > 0.15) & ~self.agua
        if not mask.any():
            return
        sev = np.clip(d / 1.5, 0, 1).astype(np.float32)
        muertos, heridos, familias, perdida = self._danios(mask, sev, "creciente", 0.015, 0.06, destruye=0.75)
        self.fert[mask] = np.minimum(1.0, self.fert[mask] + 0.03)
        ha = float(mask.sum()) * self.dx * self.dx / 10000
        cortes = self._cortar_caminos(mask & (d > 0.5), self.rng.integers(2, 7))
        perdida += self._ultimo_costo_vias
        self._sumar("perdida_creciente", self._ultimo_costo_vias)
        self._memoria_suma("inundacion", mask, min(1, T / 50))
        xy, donde = self._lugar(mask)
        if familias or perdida > 50 or T >= 10:
            self._registrar_evento("inundación", xy, muertos, heridos, familias, perdida, ha, {"periodo_retorno": round(T, 1)})
            partes = [_n(muertos, "muerto", "muertos") if muertos else "", _n(heridos, "herido", "heridos") if heridos else "",
                      _n(familias, "familia afectada", "familias afectadas") if familias else "",
                      f"pérdidas por ${_miles(perdida)}" if perdida > 1 else ""]
            partes = [p for p in partes if p]
            self._noticia("amenaza", f"Creciente de las que se ven una vez cada {T:.0f} años{donde}: el agua cubre {_miles(ha)} ha"
                                     + (f"; {', '.join(partes)}." if partes else ".")
                          + (" Hay caminos cortados." if cortes else "") + (" El agua pasó por encima del jarillón." if rebosa else ""),
                          *(xy or (None, None)))
        self.ver_mapa += 1

    def _deslizamientos(self, T):
        """Una tormenta fuerte suelta derrumbes donde la ladera es empinada, húmeda y sin raíces. Cada derrumbe baja
        por la línea de máxima pendiente: arranca suelo arriba y lo deja abajo (cambia el relieve)."""
        viv = (self.arb >= 2).sum(axis=2).astype(np.float32) / self.K
        sus = self.sus0 * (1.45 - 0.9 * viv) * np.where(np.isin(self.uso, (3, 4, 8)), 1.25, 1.0)
        cand = np.nonzero(sus.ravel() > 0.3)[0]
        if not len(cand):
            return
        area = len(cand) * self.dx * self.dx / 1e6
        n = int(self.rng.poisson(min(20.0, 0.12 * (T / 2) ** 0.8 * area)))
        if n == 0:
            return
        w = sus.ravel()[cand].astype(np.float64) ** 2
        fuentes = self.rng.choice(cand, size=n, p=w / w.sum())
        afect = np.zeros(self.z.shape, bool)
        zcam = 0.0
        for f in fuentes:
            i, j = divmod(int(f), self.nx)
            camino = [(i, j)]
            L = int(self.rng.integers(8, 45))
            for _ in range(L):
                a, b = camino[-1]
                mejor, dz_m = None, 0.0
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        u, v = a + di, b + dj
                        if (di or dj) and 0 <= u < self.ny and 0 <= v < self.nx:
                            dz = (self.z[a, b] - self.z[u, v]) / (self.dx * math.hypot(di, dj))
                            if dz > dz_m:
                                mejor, dz_m = (u, v), dz
                if mejor is None or dz_m < 0.12 or self.agua[mejor]:
                    break
                camino.append(mejor)
            if len(camino) < 4:
                continue
            r = int(self.rng.integers(1, 3))
            prof = float(self.rng.uniform(1.5, 5.0))
            pi, pj = np.array(camino).T
            for q, (a, b) in enumerate(camino):
                i0, i1, j0, j1 = max(0, a - r), min(self.ny, a + r + 1), max(0, b - r), min(self.nx, b + r + 1)
                afect[i0:i1, j0:j1] = True
            # relieve: arriba se arranca, en el último tercio se deposita
            n_c = len(camino)
            cab = np.zeros(self.z.shape, bool)
            pie = np.zeros(self.z.shape, bool)
            for q, (a, b) in enumerate(camino):
                w = cab if q < max(1, n_c // 3) else pie if q >= 2 * n_c // 3 else None
                if w is not None:
                    w[max(0, a - r):a + r + 1, max(0, b - r):b + r + 1] = True
            pie &= ~cab
            vol = prof * float(cab.sum())
            self.z[cab] -= prof
            if pie.any():
                self.z[pie] += vol / float(pie.sum())
            zcam += vol * self.dx * self.dx
            i0, i1 = max(0, pi.min() - 4), min(self.ny, pi.max() + 5)
            j0, j1 = max(0, pj.min() - 4), min(self.nx, pj.max() + 5)
            gy, gx = np.gradient(self.z[i0:i1, j0:j1].astype(np.float64), self.dx)
            self.pend[i0 + 1:i1 - 1, j0 + 1:j1 - 1] = np.hypot(gx, gy)[1:-1, 1:-1]
        if not afect.any():
            return
        afect &= ~self.agua
        muertos, heridos, familias, perdida = self._danios(afect, 1.0, "derrumbe", 0.25, 0.3, destruye=0.5)
        # tierra trabajada que queda bajo el derrumbe (vale lo que costó abrirla)
        tierra = afect & np.isin(self.uso, (3, 4, 2))
        v_tierra = float(tierra.sum()) * self.dx * self.dx / 10000 * 30.0
        perdida += v_tierra
        self._sumar("perdida_derrumbe", v_tierra)
        # lo que pasó por el derrumbe: sin árboles, sin suelo, fuera de los lotes
        self.arb[afect] = 0
        self.fert[afect] = 0.08
        ids = np.unique(self.lote_de[afect])
        for lid in ids:
            if lid >= 0 and lid in self.lotes:
                lt = self.lotes[lid]
                ii, jj = np.divmod(lt.celdas, self.nx)
                quedan = lt.celdas[~afect[ii, jj]]
                if len(quedan) < 3:
                    h = self.hogares.get(lt.hogar)
                    if h and lid in h.lotes:
                        h.lotes.remove(lid)
                    del self.lotes[lid]
                else:
                    lt.celdas = quedan
                    lt.ha = len(quedan) * self.dx * self.dx / 10000
        self.lote_de[afect] = -1
        self.uso[afect] = DERRUMBE
        self.cult[afect] = 0
        ha = float(afect.sum()) * self.dx * self.dx / 10000
        cortes = self._cortar_caminos(afect, self.rng.integers(6, 17))
        perdida += self._ultimo_costo_vias
        self._sumar("perdida_derrumbe", self._ultimo_costo_vias)
        self._memoria_suma("deslizamiento", afect)
        xy, donde = self._lugar(afect)
        self._registrar_evento("deslizamiento", xy, muertos, heridos, familias, perdida, ha,
                               {"derrumbes": int(len(fuentes)), "m3": round(zcam), "periodo_retorno": round(T, 1)})
        txt = f"{'Un derrumbe' if len(fuentes) == 1 else f'{len(fuentes)} derrumbes'} con el aguacero{donde}: {_miles(ha, 1)} ha de ladera"
        partes = [_n(muertos, "muerto", "muertos") if muertos else "", _n(heridos, "herido", "heridos") if heridos else "",
                  _n(familias, "casa alcanzada", "casas alcanzadas") if familias else ""]
        partes = [p for p in partes if p]
        txt += f" se vienen abajo; {', '.join(partes)}." if partes else " se vienen abajo."
        if cortes:
            txt += " El camino queda tapado."
        self._noticia("amenaza", txt, *(xy or (None, None)))
        self.ver_mapa += 1

    def _incendios(self, mes):
        seco = self._sequia_indice()
        if self._ESTACION[mes] >= 1.0 or seco > 0.8:
            self._quemas = []
            return
        focos = []
        for f in self._quemas:
            if self.rng.random() < 0.06 * (0.8 - seco) / 0.8 * 3 * (1 + 0.15 * self.dT):
                focos.append(f)
        self._quemas = []
        if self.rng.random() < 0.015 * (0.8 - seco) / 0.8 * 2:
            cand = np.nonzero(np.isin(self.uso.ravel(), (1, 2, 4)))[0]
            if len(cand):
                focos.append(int(self.rng.choice(cand)))
        for f in focos:
            self._quemar(int(f), seco)

    def _quemar(self, foco, seco):
        i, j = divmod(foco, self.nx)
        R = 90
        i0, i1, j0, j1 = max(0, i - R), min(self.ny, i + R + 1), max(0, j - R), min(self.nx, j + R + 1)
        uso = self.uso[i0:i1, j0:j1]
        comb = np.zeros(uso.shape, np.float32)
        for u, v in COMBUSTIBLE.items():
            comb[uso == u] = v
        if self.BIOMAS and "bosque seco" in self.BIOMAS:
            seco_b = self.bioma[i0:i1, j0:j1] == self.BIOMAS.index("bosque seco")
            comb[(uso == 0) & seco_b] = 0.3
        sec = float(np.clip((0.85 - seco) / 0.4, 0.3, 1.6))
        z = self.z[i0:i1, j0:j1]
        ard = np.zeros(uso.shape, bool)
        ard[i - i0, j - j0] = True
        frente = ard.copy()
        for _ in range(28):
            nuevo = np.zeros_like(ard)
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                vec = np.roll(np.roll(frente, di, 0), dj, 1)
                sube = np.clip((z - np.roll(np.roll(z, di, 0), dj, 1)) / self.dx, -0.5, 1.0)
                p = comb * sec * (1 + 0.8 * sube)
                nuevo |= vec & (self.rng.random(uso.shape, dtype=np.float32) < p)
            nuevo &= ~ard
            if not nuevo.any():
                break
            ard |= nuevo
            frente = nuevo
        n = int(ard.sum())
        if n < 100:
            return
        mask = np.zeros(self.z.shape, bool)
        mask[i0:i1, j0:j1] = ard
        a = self.arb[mask]
        muere = (a >= 2) & (self.rng.random(a.shape, dtype=np.float32) < 0.7)
        self.arb[mask] = np.where(muere, 1, a)
        muertos, heridos, familias, perdida = self._danios(mask, 1.0, "incendio", 0.02, 0.1, destruye=0.4)
        natural = mask & np.isin(self.uso, (0, 1, 2, 4))
        self.uso[natural & (self.lote_de < 0)] = QUEMADO
        ha = n * self.dx * self.dx / 10000
        self._memoria_suma("incendio", mask)
        xy, donde = self._lugar(mask)
        self._registrar_evento("incendio", xy, muertos, heridos, familias, perdida, ha)
        partes = [_n(muertos, "muerto", "muertos") if muertos else "", _n(familias, "casa quemada", "casas quemadas") if familias else "",
                  f"pérdidas por ${_miles(perdida)}" if perdida > 1 else ""]
        partes = [p for p in partes if p]
        self._noticia("amenaza", f"Incendio{donde}: una quema se sale de control con la sequía y arrasa {_miles(ha)} ha"
                      + (f"; {', '.join(partes)}." if partes else "."), *(xy or (None, None)))
        self.ver_mapa += 1

    def _helada(self):
        frio = (self.T0 + self.dT + float(self.rng.normal(0, 1.2))) < 10.0
        if not frio.any():
            return
        perdida, n, ha = 0.0, 0, 0.0
        for lt in self.lotes.values():
            if lt.estado != "cultivo":
                continue
            i, j = np.divmod(lt.celdas[:4], self.nx)
            if frio[i, j].any():
                s = HELADA_SENS.get(lt.cultivo, 0.5) * float(self.rng.uniform(0.4, 1.0))
                lt.dano = min(1.0, getattr(lt, "dano", 0.0) + s)
                perdida += self._valor_lote(lt) * s
                n += 1
                ha += lt.ha
        if n >= 3:
            self._sumar("perdida_helada", perdida)
            xy, donde = self._lugar(frio & (self.uso == 3))
            self._registrar_evento("helada", xy, 0, 0, n, perdida, ha)
            self._noticia("amenaza", f"Helada en la parte alta{donde}: se queman {_miles(ha, 1)} ha de cultivos de {_n(n, 'familia', 'familias')}.",
                          *(xy or (None, None)))

    def _plagas_mes(self):
        area = {}
        tot = {}
        for lt in self.lotes.values():
            if lt.estado == "cultivo" and lt.cultivo in PLAGAS:
                h = self.hogares.get(lt.hogar)
                m = h.mercado if h else 0
                area[(m, lt.cultivo)] = area.get((m, lt.cultivo), 0.0) + lt.ha
                tot[m] = tot.get(m, 0.0) + lt.ha
        humedo = 1.5 if self._sequia_indice() > 1.15 else 1.0
        for (m, k), ha in area.items():
            if ha < 3:
                continue
            share = ha / max(tot[m], 1e-6)
            p = (0.001 + 0.025 * share ** 2) * humedo * (1 + 0.2 * self.dT)
            if self.rng.random() >= p:
                continue
            perdida, nl = 0.0, 0
            golpe = float(self.rng.uniform(0.08, 0.35))
            for lt in self.lotes.values():
                if lt.estado == "cultivo" and lt.cultivo == k and self.rng.random() < 0.6:
                    h = self.hogares.get(lt.hogar)
                    if h and h.mercado == m:
                        lt.dano = min(1.0, getattr(lt, "dano", 0.0) + golpe)
                        perdida += self._valor_lote(lt) * golpe
                        nl += 1
            self._sumar("perdida_plaga", perdida)
            mer = self.mercados[m] if m < len(self.mercados) else self.mercados[0]
            xy = (mer["j"] + 0.5) * self.dx / 1000, (mer["i"] + 0.5) * self.dx / 1000
            self._registrar_evento("plaga", xy, 0, 0, nl, perdida, ha, {"plaga": PLAGAS[k], "cultivo": k})
            if mer["tipo"] == "puerta":                      # "de la parada de mulas de…", "del puerto fluvial de…"
                art = "del" if str(mer["nombre"]).split(" ")[0] in ("Puerto", "Muelle", "Camino") else "de la"
                zona = f"{art} {mer['nombre'][0].lower()}{mer['nombre'][1:]}"
            else:
                zona = f"de {mer['nombre']}"
            self._noticia("amenaza", f"Plaga de {PLAGAS[k]} en {ARTICULO.get(k, k)} de la zona {zona}: se pierde cerca del "
                                     f"{golpe * 100:.0f} % de la cosecha de {_n(nl, 'lote', 'lotes')}.", *xy)

    def _epidemias_mes(self):
        Dm = self.E["demografia"]
        llegadas = sum(self.series["llegadas"][-26:]) if self.series.get("llegadas") else 0
        pob = max(1, self.series["poblacion"][-1]) if self.series.get("poblacion") else 1
        for a in self.asentamientos:
            if not a["vivo"]:
                continue
            ep = self.epidemias.get(a["id"])
            if ep:
                if self.semana >= ep["fin"]:
                    del self.epidemias[a["id"]]
                    txt = f"Termina la epidemia de {ep['enfermedad']} en {a['nombre']}: {_n(ep['muertos'], 'muerto', 'muertos')}."
                    a.setdefault("historia", []).append((self.semana, txt))
                    self._registrar_evento("epidemia", self._xy(a["i"] * self.nx + a["j"]), 0, 0, 0, 0.0,
                                           extra={"enfermedad": ep["enfermedad"], "muertos_epidemia": ep["muertos"]})
                    self.eventos[-1]["muertos"] = ep["muertos"]
                    self._noticia("amenaza", txt, *self._xy(a["i"] * self.nx + a["j"]))
                continue
            T = float(self.T0[a["i"], a["j"]] + self.dT)
            P = float(self.Pmm[a["i"], a["j"]])
            calor = T >= Dm["fiebre_T"] and P >= Dm["fiebre_P"]
            p = 0.003 + (0.012 if calor else 0) + (0.006 if a["poblacion"] > 300 else 0) + 0.02 * min(1, llegadas / pob)
            if self.rng.random() < p:
                enf = "fiebres" if calor else str(self.rng.choice(["disentería", "sarampión", "tifo"]))
                self.epidemias[a["id"]] = {"enfermedad": enf, "fin": self.semana + int(self.rng.integers(6, 14)), "muertos": 0}
                txt = f"Epidemia de {enf} en {a['nombre']}."
                a.setdefault("historia", []).append((self.semana, txt))
                self._noticia("amenaza", txt, *self._xy(a["i"] * self.nx + a["j"]))

    def _factor_mortalidad(self, h):
        """Multiplicador de mortalidad de un hogar: epidemias cerca y servicios de salud."""
        f = 1.0
        if self.epidemias:
            i, j = divmod(h.casa, self.nx)
            for aid, ep in self.epidemias.items():
                a = next((x for x in self.asentamientos if x["id"] == aid), None)
                if a and math.hypot(a["i"] - i, a["j"] - j) * self.dx < 1800:
                    f *= 4.0
                    ep["_h"] = True
        if getattr(self, "sociedad_v", 0) >= 1:
            return f * self._efecto_salud(h)              # según el centro de salud y su personal (fase 10)
        serv = getattr(h, "serv", {})
        if serv.get("hospital"):
            f *= 0.55 if f > 1 else 0.6
        elif serv.get("puesto_salud"):
            f *= 0.7 if f > 1 else 0.75
        return f

    def _contar_muerte_epidemia(self, h):
        if not self.epidemias:
            return
        i, j = divmod(h.casa, self.nx)
        for aid, ep in self.epidemias.items():
            a = next((x for x in self.asentamientos if x["id"] == aid), None)
            if a and math.hypot(a["i"] - i, a["j"] - j) * self.dx < 1800:
                ep["muertos"] += 1
                return True
        return False

    def _anio_fase2(self):
        for m in self.memoria.values():
            m *= 0.88
        self.perdidas_anuales.append(round(float(self.perdida_anio), 1))
        self.perdida_anio = 0.0
        if self.municipio:
            # predial: por hectárea apropiada
            for h in self.hogares.values():
                if h.vivo:
                    ha = sum(self.lotes[l].ha for l in h.lotes)
                    t = min(h.dinero, 0.15 * ha)
                    h.dinero -= t
                    self.municipio["tesoro"] += t
                    self.municipio["recaudo_anio"] += t
                    self._sumar("recaudo", t)
            self.municipio["recaudo_anio"] = self.municipio["gasto_anio"] = 0.0
        # cicatrices: lo quemado rebrota y los derrumbes se cubren poco a poco
        q = self.uso == QUEMADO
        self.uso[q] = 2
        d = (self.uso == DERRUMBE) & (self.rng.random(self.uso.shape, dtype=np.float32) < 0.2)
        self.uso[d] = 1
        self._anio_caminos()

    # ------------------------------------------------------------------ delito
    def _delito_mes(self):
        vivos = [h for h in self.hogares.values() if h.vivo]
        if len(vivos) < 10:
            return
        por_m = {}
        for h in vivos:
            por_m.setdefault(h.mercado, []).append(h)
        gini = self.series["gini"][-1] if self.series.get("gini") else 0.5
        resumen = {}
        for h in vivos:
            deses = max(0.0, (0.4 - h.bienestar) / 0.4) + max(0.0, 0.75 - h.comida_ratio)
            if deses <= 0:
                continue
            serv = getattr(h, "serv", {})
            if getattr(self, "sociedad_v", 0) >= 1:
                p = 0.02 * deses * (0.5 + gini) * self._efecto_policia(h)
            else:
                p = 0.02 * deses * (0.5 + gini) * (0.6 if serv.get("estacion_policia") or serv.get("inspeccion") else 1.0)
            if self.rng.random() >= p:
                continue
            adultos = [q for q in h.miembros if self.p_vivo[q] and 16 <= self.edad(q) < 60 and self.p_preso[q] < self.semana]
            if not adultos:
                continue
            hombres = [q for q in adultos if self.p_sexo[q] == 0]
            autor = int(self.rng.choice(hombres if hombres and self.rng.random() < 0.85 else adultos))
            ricos = [o for o in por_m.get(h.mercado, []) if o.id != h.id and o.dinero > h.dinero + 15]
            if not ricos:
                continue
            victima = ricos[int(self.rng.integers(0, len(ricos)))]
            ganaderos = [o for o in ricos if o.reses >= 5]
            r = float(self.rng.random())
            if r < 0.06:
                tipo = "asesinato"
            elif ganaderos and r < 0.45:
                tipo = "abigeato"
                victima = ganaderos[int(self.rng.integers(0, len(ganaderos)))]
            else:
                tipo = "robo"
            if tipo == "robo":
                botin = min(victima.dinero * 0.3, 25.0)
                victima.dinero -= botin
                h.dinero += botin
                for g in ("maiz", "frijol", "panela"):
                    q = victima.despensa.get(g, 0) * 0.3
                    victima.despensa[g] = victima.despensa.get(g, 0) - q
                    h.despensa[g] = h.despensa.get(g, 0) + q
            elif tipo == "abigeato":
                n = min(victima.reses, int(self.rng.integers(1, 4)))
                victima.reses -= n
                h.dinero += n * self.p_ext["ganado"] * 0.5
            else:
                ad_v = [q for q in victima.miembros if self.p_vivo[q] and self.edad(q) >= 16]
                if ad_v:
                    self._muere(int(self.rng.choice(ad_v)), "asesinato")
            self._sumar(f"delito_{tipo}", 1)
            # desenlace
            serv_v = getattr(victima, "serv", {})
            policia = serv_v.get("estacion_policia") or serv_v.get("inspeccion")
            cab_carcel = any(s["tipo"] == "carcel" for s in self.servicios)
            r = float(self.rng.random())
            desenlace = "impune"
            if getattr(self, "sociedad_v", 0) >= 1:
                policia = self._policia_de(victima) is not None
                umbral = self._prob_captura(victima)
            else:
                umbral = 0.55
            if policia and r < umbral:
                if cab_carcel:
                    semanas = int(self.rng.integers(8, 40)) * (4 if tipo == "asesinato" else 1)
                    self.p_preso[autor] = self.semana + semanas
                    if hasattr(self, "p_antec"):
                        self.p_antec[autor] = True
                    desenlace = "cárcel"
                    h.historia.append((self.semana, f"{self.p_nombre[autor]} va a la cárcel por {tipo}."))
                else:
                    desenlace = "huida"
            elif not policia and r < (0.3 if tipo == "asesinato" else 0.04):
                self._muere(autor, "linchamiento")
                desenlace = "linchamiento"
            elif r < (0.7 if tipo == "asesinato" else 0.2):
                desenlace = "huida"
            if desenlace == "huida" and self.p_vivo[autor]:
                self.p_vivo[autor] = False
                self.p_causa[autor] = "huyó"
                self.p_muerte[autor] = self.semana
                self.contador["salidas"] = self.contador.get("salidas", 0) + 1
                h.historia.append((self.semana, f"{self.p_nombre[autor]} huye del territorio después de un {tipo}."))
            self._sumar(f"desenlace_{desenlace}", 1)
            a = self._asentamiento_cerca(victima.casa, 3.0)
            donde = a["nombre"] if a else "el monte"
            clave = (tipo, desenlace, donde)
            resumen[clave] = resumen.get(clave, 0) + 1
            if tipo == "asesinato" or desenlace == "linchamiento":
                txt = {"asesinato": f"Asesinan a un miembro de la familia {victima.apellido} en {donde} para robarle.",
                       "abigeato": f"Roban ganado a la familia {victima.apellido} en {donde}.",
                       "robo": f"Roban a la familia {victima.apellido} en {donde}."}[tipo]
                txt += {"linchamiento": f" Los vecinos atrapan a {self.p_nombre[autor]} y {'la' if self.p_sexo[autor] else 'lo'} linchan.",
                        "cárcel": f" La policía detiene a {self.p_nombre[autor]}.", "huida": f" {self.p_nombre[autor]} huye del territorio.",
                        "impune": " No se sabe quién fue."}[desenlace]
                self._noticia("delito", txt, *self._xy(victima.casa))
        robos = sum(n for (t, _, _), n in resumen.items() if t in ("robo", "abigeato"))
        if robos >= 4:
            self._noticia("delito", f"Este mes hubo {robos} robos y casos de abigeato en el territorio; la gente culpa al hambre.")

    # ------------------------------------------------------------------ minería
    def _yacimientos(self):
        rg = np.random.default_rng(self.semilla * 31 + 7)
        Y = []
        rios = (self.strahler >= 3) & self.agua
        orilla = ~self.agua & (self.dist_agua < 25)
        if rios.any():
            rc = self._gruesa(rios.astype(np.float32))
            celdas = np.nonzero(rc.ravel() > 0)[0]
            rg.shuffle(celdas)
            for c in celdas[:max(1, min(6, len(celdas) // 12))]:
                if True:
                    ci, cj = divmod(int(c), self.nxc)
                    w = orilla[ci * self.fc:(ci + 1) * self.fc, cj * self.fc:(cj + 1) * self.fc]
                    ii, jj = np.nonzero(w)
                    if len(ii):
                        k = int(rg.integers(0, len(ii)))
                        ley = float(np.exp(math.log(0.5) + 0.7 * rg.standard_normal()))
                        Y.append({"tipo": "oro", "i": ci * self.fc + int(ii[k]), "j": cj * self.fc + int(jj[k]), "ley": ley,
                                  "reserva": ley * 6000})
        def elige(mask, n, tipo, ley, reserva):
            ii, jj = np.nonzero(mask)
            if not len(ii):
                return
            for _ in range(n):
                k = int(rg.integers(0, len(ii)))
                Y.append({"tipo": tipo, "i": int(ii[k]), "j": int(jj[k]), "ley": ley * float(rg.uniform(0.6, 1.5)), "reserva": reserva})
        tierra = ~self.agua & (self.uso != 7)
        elige(tierra & (self.lit == 0) & (self.pend > 0.3) & (self.pend < 1.0), int(rg.integers(1, 4)), "carbon", 120.0, 4e6)
        elige(tierra & (self.lit == 1) & (self.pend > 0.3) & (self.pend < 1.0), int(rg.integers(1, 3)), "caliza", 70.0, 3e6)
        if rg.random() < 0.6:
            elige(tierra & (self.hand < 3) & (self.pend < 0.15), 1, "sal", 30.0, 1e6)
        elige(orilla & (self.strahler.max() >= 3) & (self.dist_agua < 15), 2, "arena", 1.5, 1e6)
        for k, y in enumerate(Y):
            y.update(id=k, descubierto=False, mineros=0, extraido=0.0, abierto=False)
        self.yacimientos = Y

    def _mineria_mes(self):
        for y in self.yacimientos:
            if y["descubierto"]:
                continue
            n = 0
            for h in self.hogares.values():
                if h.vivo and h.casa >= 0:
                    i, j = divmod(h.casa, self.nx)
                    if math.hypot(i - y["i"], j - y["j"]) * self.dx < (1500 if y["tipo"] == "oro" else 800):
                        n += 1
            if n and self.rng.random() < 0.05 * min(3, n) / 3 * (1.5 if y["tipo"] == "oro" else 1):
                y["descubierto"] = True
                a = self._asentamiento_cerca(y["i"] * self.nx + y["j"], 3.0)
                donde = f" cerca de {a['nombre']}" if a else ""
                nombre = MINERALES[y["tipo"]][2]
                primero = f"descubre_{y['tipo']}" not in self.hitos
                self.hitos.add(f"descubre_{y['tipo']}")
                if y["tipo"] == "oro":
                    rico = y["ley"] > 0.5
                    if rico or primero:
                        self._noticia("mineria", f"Encuentran {nombre} en la quebrada{donde}" + (": dicen que da buen oro y empieza a llegar gente."
                                      if rico else "."), *self._xy(y["i"] * self.nx + y["j"]))
                    if rico:
                        self.fiebre_oro_hasta = self.semana + 52
                elif primero:
                    self._noticia("mineria", f"Encuentran un yacimiento de {nombre}{donde}.", *self._xy(y["i"] * self.nx + y["j"]))

    def _valor_mineria(self, y, h):
        bien = MINERALES[y["tipo"]][0]
        f_res = max(0.2, 1 - y["extraido"] / max(y["reserva"], 1))
        B = self.E["bienes"][bien]
        if y["tipo"] == "sal":
            # la sal se vende primero dentro del territorio (al precio de traerla de afuera); lo que pase de un año de
            # consumo sale a venderse afuera, al precio de la puerta menos el flete
            consumo = max(1.0, sum(1 for v in self.p_vivo if v) * self.E["consumo"]["sal_persona_anio"])
            local = max(0.0, 1 - getattr(self, "sal_local", 0.0) / consumo)
            precio = local * self.p_ext["sal"] * (1 + self.E["mercado"]["margen_importacion"]) + \
                (1 - local) * max(0.0, self.p_ext["sal"] - self._cpuerta(h.casa))
        elif y["tipo"] == "arena":
            precio = B["precio"] if self.pool_materiales > 5 else 0.0
        else:
            precio = self.p_ext[bien] - self._cpuerta(h.casa) * B.get("kg_unidad", 1.0)
        return y["ley"] * f_res * max(0.0, precio)

    def _decidir_mineria(self, h, libre_anual):
        y_act = getattr(h, "minero", None)
        if y_act is not None:
            y = self.yacimientos[y_act]
            if self._valor_mineria(y, h) < 0.7 * self.salario:
                h.minero = None
                y["mineros"] = max(0, y["mineros"] - 1)
                h.historia.append((self.semana, f"Deja la mina de {MINERALES[y['tipo']][2]}: ya no paga."))
            return
        if libre_anual < 30 or getattr(h, "pescador", False):
            return
        i, j = divmod(h.casa, self.nx)
        # barequeo: el que no tiene tierra o pasa hambre se va a la quebrada aunque el oro pague menos que un jornal
        pobre = not h.lotes or h.comida_ratio < 0.85
        cand = []
        for y in self.yacimientos:
            if not y["descubierto"] or math.hypot(i - y["i"], j - y["j"]) * self.dx > 2500:
                continue
            if y["mineros"] >= (6 if y["tipo"] in ("oro", "sal") else 10):
                continue
            ref = (0.6 if (y["tipo"] == "oro" and pobre) else 1.0) * self.salario
            v = self._valor_mineria(y, h)
            if v > 1.25 * ref:
                cand.append((v, y, ref))
        mejor = None
        for v, y, ref in sorted(cand, key=lambda c: -c[0]):
            # montar el puesto cuesta (batea, pailas, horno, socavón) y abrir la mina la primera vez cuesta más: solo si
            # lo que gana por encima de un jornal lo paga en dos años; si no tiene la plata, pide prestado
            costo = INVERSION_MINA[y["tipo"]] + (0 if y["abierto"] else APERTURA_MINA[y["tipo"]])
            if (v - ref) * 0.8 * libre_anual * 2 < costo:
                continue
            if h.dinero < costo + 2:
                self._prestar(h, costo + 2 - h.dinero, f"para montar la mina de {MINERALES[y['tipo']][2]}")
            if h.dinero < costo:
                continue
            h.dinero -= costo
            self.contador["importaciones"] = self.contador.get("importaciones", 0) + costo
            mejor = y
            break
        if mejor is not None:
            h.minero = mejor["id"]
            mejor["mineros"] += 1
            h.historia.append((self.semana, f"Se pone a trabajar en la mina de {MINERALES[mejor['tipo']][2]}."))
            if not mejor["abierto"]:
                mejor["abierto"] = True
                r = 4 if mejor["tipo"] == "oro" else 3
                i0, i1 = max(0, mejor["i"] - r), min(self.ny, mejor["i"] + r + 1)
                j0, j1 = max(0, mejor["j"] - r), min(self.nx, mejor["j"] + r + 1)
                w = self.uso[i0:i1, j0:j1]
                libre = (w != 6) & (w != 5) & (self.lote_de[i0:i1, j0:j1] == -1)
                self.arb[i0:i1, j0:j1][libre] = 1
                w[libre] = MINA
                self.ver_mapa += 1

    def _minar_semana(self, h, jornales):
        y = self.yacimientos[h.minero]
        bien = MINERALES[y["tipo"]][0]
        f_res = max(0.2, 1 - y["extraido"] / max(y["reserva"], 1))
        q = jornales * y["ley"] * f_res
        if y["tipo"] == "oro":                          # el oro de aluvión es suerte: unas semanas sale más, otras nada
            q *= float(self.rng.lognormal(-0.18, 0.6))
        y["extraido"] += q
        self.contador[f"prod_{bien}"] = self.contador.get(f"prod_{bien}", 0) + q
        B = self.E["bienes"][bien]
        if y["tipo"] == "sal":
            self.sal_local += q                           # se le paga cuando se vende (fase 6)
            if hasattr(self, "sal_dueno"):
                self.sal_dueno[h.id] = self.sal_dueno.get(h.id, 0.0) + q
            ingreso = 0.0
        elif y["tipo"] == "arena":
            ingreso = min(self.pool_materiales, q * B["precio"])
            self.pool_materiales -= ingreso
        else:
            ingreso = q * max(0.0, self.p_ext[bien] - self._cpuerta(int(y["i"]) * self.nx + int(y["j"])) * B.get("kg_unidad", 1.0))   # sale de la bocamina
            self.contador["exportaciones"] = self.contador.get("exportaciones", 0) + q * self.p_ext[bien]
            if hasattr(self, "_exportado"):
                self._exportado(bien, q)
        h.dinero += ingreso
        h.ingreso_sem += ingreso
        self._impuesto(h, ingreso)
        if y["tipo"] in ("oro", "arena"):
            self._sumar("sedimento_minero", jornales)

    # ------------------------------------------------------------------ series y vistas
    def _series_fase2(self):
        out = []

        def s(id_, nombre, unidad, grupo, definicion):
            out.append({"id": id_, "nombre": nombre, "unidad": unidad, "grupo": grupo, "definicion": definicion, "frecuencia": "semanal"})
        s("perdidas_total", "Pérdidas por desastres", "$/semana", "Riesgo", "Valor de cosechas, ganado, casas y despensas perdidos por amenazas en la semana.")
        for t, n in (("creciente", "crecientes"), ("derrumbe", "derrumbes"), ("incendio", "incendios"), ("helada", "heladas"),
                     ("plaga", "plagas"), ("sequía", "sequía")):
            s(f"perdida_{t}", f"Pérdidas por {n}", "$/semana", "Riesgo", f"Valor perdido en la semana por {n}.")
        s("pae", "Pérdida anual esperada", "$/año", "Riesgo", "Promedio de las pérdidas anuales por desastres de los años completos.")
        s("muertos_desastre", "Muertos por desastres", "personas/semana", "Riesgo", "Muertes en crecientes, derrumbes e incendios.")
        s("heridos", "Heridos", "personas/semana", "Riesgo", "Heridos por crecientes, derrumbes e incendios.")
        s("familias_afectadas", "Familias afectadas", "hogares/semana", "Riesgo", "Hogares con la casa alcanzada por una amenaza o con cosecha perdida.")
        s("expuestos_inundacion", "Personas en zona inundable", "personas", "Riesgo", "Habitantes cuya casa está en la mancha de la creciente de diseño.")
        s("expuestos_deslizamiento", "Personas en ladera inestable", "personas", "Riesgo", "Habitantes con la casa en celdas de susceptibilidad alta a derrumbes.")
        s("memoria_riesgo", "Memoria del riesgo", "0-1", "Riesgo", "Recuerdo medio de crecientes y derrumbes en las zonas golpeadas (se borra con los años).")
        s("indice_sequia", "Índice de sequía", "lluvia/normal", "Clima", "Lluvia de las últimas 12 semanas frente a la normal (menos de 0,5 = sequía).")
        for t, n in (("robo", "robos"), ("abigeato", "casos de abigeato"), ("asesinato", "asesinatos")):
            s(f"delito_{t}", n.capitalize(), "casos/mes", "Sociedad", f"Número de {n} en el mes (por desesperación y hambre).")
        for t, n in (("linchamiento", "linchamientos"), ("cárcel", "encarcelados"), ("huida", "huidas"), ("impune", "delitos impunes")):
            s(f"desenlace_{t}", n.capitalize(), "casos/mes", "Sociedad", f"Delitos que terminaron en {n}.")
        s("presos", "Presos", "personas", "Sociedad", "Personas en la cárcel.")
        s("tesoro", "Tesoro municipal", "$", "Estado", "Dinero en caja del municipio.")
        s("recaudo", "Recaudo", "$/semana", "Estado", "Impuestos cobrados (5 % de las ventas y predial por hectárea).")
        s("gasto_municipal", "Gasto municipal", "$/semana", "Estado", "Funcionamiento de servicios, obras y caminos.")
        s("servicios", "Servicios públicos", "número", "Estado", "Escuelas, puestos de salud, policía y demás obras del municipio.")
        for n, nom in enumerate(NIVELES_CAMINO[1:], start=1):
            s(f"km_camino_{n}", f"Kilómetros de {nom}", "km", "Infraestructura", f"Largo de la red con nivel {nom}.")
        s("km_cortados", "Caminos cortados", "km", "Infraestructura", "Tramos tapados por derrumbes o crecientes.")
        s("costo_puerta_medio", "Costo de llevar 1 kg a la puerta", "$/kg", "Infraestructura", "Promedio sobre los hogares.")
        s("mineros", "Hogares mineros", "hogares", "Minería", "Hogares que trabajan una mina.")
        s("yacimientos_descubiertos", "Yacimientos descubiertos", "número", "Minería", "Minas conocidas (oro, carbón, sal, caliza, arena).")
        s("sedimento_minero", "Lavado minero", "jornales/semana", "Minería", "Trabajo en minas de río (oro, arena): ensucia el agua.")
        return out

    def _registrar_fase2(self, put):
        C2 = self.cont2
        tot = sum(v for k, v in C2.items() if k.startswith("perdida_"))
        put("perdidas_total", tot)
        for t in ("creciente", "derrumbe", "incendio", "helada", "plaga", "sequía"):
            put(f"perdida_{t}", C2.get(f"perdida_{t}", 0))
        put("pae", float(np.mean(self.perdidas_anuales)) if self.perdidas_anuales else 0)
        for k in ("muertos_desastre", "heridos", "familias_afectadas", "recaudo", "gasto_municipal", "sedimento_minero"):
            put(k, C2.get(k, 0))
        if self.semana % 4 == 0 or not hasattr(self, "_expu"):
            ei = ed = 0
            for h in self.hogares.values():
                if h.vivo and h.casa >= 0:
                    i, j = divmod(h.casa, self.nx)
                    n = sum(1 for p in h.miembros if self.p_vivo[p])
                    if self.inund100[i, j] > 0.2:
                        ei += n
                    if self.sus0[i, j] > 0.5:
                        ed += n
            self._expu = (ei, ed)
        put("expuestos_inundacion", self._expu[0])
        put("expuestos_deslizamiento", self._expu[1])
        mm = [m[m > 0.01].mean() if (m > 0.01).any() else 0 for m in (self.memoria["inundacion"], self.memoria["deslizamiento"])]
        put("memoria_riesgo", float(np.mean(mm)))
        put("indice_sequia", self._sequia_indice())
        for t in ("robo", "abigeato", "asesinato"):
            put(f"delito_{t}", C2.get(f"delito_{t}", 0))
        for t in ("linchamiento", "cárcel", "huida", "impune"):
            put(f"desenlace_{t}", C2.get(f"desenlace_{t}", 0))
        put("presos", sum(1 for p, s in enumerate(self.p_preso) if s > self.semana and self.p_vivo[p]))
        put("tesoro", self.municipio["tesoro"] if self.municipio else 0)
        put("servicios", len(self.servicios))
        km, cort = self._km_red()
        for n in range(1, 5):
            put(f"km_camino_{n}", km[n])
        put("km_cortados", cort)
        if self.semana % 4 == 0 or not hasattr(self, "_cpm"):
            cs = [self._cpuerta(h.casa) for h in self.hogares.values() if h.vivo and h.casa >= 0]
            self._cpm = float(np.mean(cs)) if cs else 0.0
        put("costo_puerta_medio", self._cpm)
        put("mineros", sum(1 for h in self.hogares.values() if h.vivo and getattr(h, "minero", None) is not None))
        put("yacimientos_descubiertos", sum(1 for y in self.yacimientos if y["descubierto"]))
        self.cont2 = {}

    def vista_fase2(self):
        """Lo que la página dibuja de la fase 2: caminos, tren, minas, eventos recientes, municipio y riesgo."""
        cam, traz = self._vista_red()
        minas = [{"x": (y["j"] + 0.5) * self.dx / 1000, "y": (y["i"] + 0.5) * self.dx / 1000, "tipo": y["tipo"],
                  "nombre": MINERALES[y["tipo"]][2], "mineros": y["mineros"]} for y in self.yacimientos if y["descubierto"]]
        recientes = [e for e in self.eventos if self.semana - e["semana"] < 26 and e.get("x") is not None]
        serv = [{"tipo": s["tipo"], "nombre": SERVICIOS[s["tipo"]][0], "x": (s["j"] + 0.5) * self.dx / 1000,
                 "y": (s["i"] + 0.5) * self.dx / 1000, "k": k} for k, s in enumerate(self.servicios)]
        return {"caminos": cam, "minas": minas, "eventos_recientes": recientes, "servicios": serv,
                "municipio": self.municipio, "tren": bool(self.tren), "trazados": traz,
                "senderos": self.senderos_xy() if hasattr(self, "senderos_xy") else [],
                "canoas": (self.senderos_canoa() if hasattr(self, "senderos_canoa") else [])
                          + (self.cruces_vista() if hasattr(self, "cruces_vista") else []),
                "obras": [{k: o[k] for k in ("tipo", "x", "y", "chico", "nombre", "ref") if k in o} for o in self.obras_vista()]
                if hasattr(self, "obras_vista") else [],
                "bancos": [{"x": b["x"], "y": b["y"], "nombre": b["nombre"], "id": b["id"]} for b in self.bancos_vista()] if hasattr(self, "bancos_vista") else [],
                "tiendas": self.tiendas_vista() if hasattr(self, "tiendas_vista") else [],
                "trazos_pendientes": len(getattr(self, "trazos_pendientes", []))}

    def riesgo(self):
        tipos = {}
        for e in self.eventos:
            t = tipos.setdefault(e["tipo"], {"eventos": 0, "muertos": 0, "perdida": 0.0, "familias": 0})
            t["eventos"] += 1
            t["muertos"] += e["muertos"]
            t["perdida"] += e["perdida"]
            t["familias"] += e["familias"]
        anios = max(1, len(self.perdidas_anuales))
        for t in tipos.values():
            t["pae"] = round(t["perdida"] / anios, 1)
            t["perdida"] = round(t["perdida"], 1)
        top = sorted(self.eventos, key=lambda e: -(e["perdida"] + 200 * e["muertos"]))[:15]
        return {"anuales": self.perdidas_anuales, "por_tipo": tipos, "top": top, "n_eventos": len(self.eventos),
                "pae": float(np.mean(self.perdidas_anuales)) if self.perdidas_anuales else 0.0,
                "anio_actual": round(self.perdida_anio, 1)}
