"""Fase 4 del territorio: el casco de los pueblos en damero, los árboles que trae la gente (frutales, cercas vivas,
plantaciones) y los que se vuelven invasores, y lo que la vista 3D necesita para pintar las fincas.

Plano urbano. Cada asentamiento tiene un plano fijo desde que aparece: una cuadrícula de manzanas de 56 m con calles
de 9 m, alineada con la vía principal que llega al centro (la vía es la calle real) o, si aún no llega ninguna, con
las curvas de nivel. La plaza es la manzana junto a la calle real, frente al centro. Cada manzana tiene lotes de 11 m
de frente que miran a la calle; las casas del casco se asignan al lote libre más cercano a la plaza (los más viejos
primero), y los edificios públicos tienen su lote reservado alrededor de la plaza (el templo enfrente, la alcaldía y
la policía a los lados, la escuela al otro lado de la calle real). Las calles y la plaza quedan reservadas
(lote_de = -3): no se abren fincas ni crece monte en ellas. Si el plano se hizo sin vía y luego llega una, se rehace
una vez y las casas se reubican.

Las casas del campo nunca quedan sobre una vía: la franja de cada vía trazada (medio ancho + 3 m) no se usa para
casas, y las que ya estaban se corren al lado.

Árboles introducidos. Las familias siembran frutales en el solar (mango, naranjo, guayabo y aguacate en tierra
templada y caliente; aguacate, urapán y eucalipto en la fría), cercas vivas en los linderos de los potreros
(matarratón en tierra caliente; urapán o eucalipto en la fría) y algunas plantaciones de pino y eucalipto en los
rastrojos de tierra fría. Desde ahí se riegan: eucalipto y pino por el viento en la tierra fría abierta, el guayabo
por el ganado en los potreros y rastrojos calientes, el mango y el urapán más despacio. Son árboles reales del motor
(se tumban, dan madera y cuentan en las series)."""
from __future__ import annotations

import math

import numpy as np

# usos (los mismos de territorio.py)
BOSQUE, ABIERTO, RASTROJO, CULTIVO, POTRERO, SOLAR, AGUA, ROCA, ROZA, DERRUMBE, MINA, QUEMADO = range(12)
URBANO = -3                                   # lote_de de calles, plaza y lotes del casco

MANZANA, CALLE, FRENTE, FONDO, ESQUINA = 56.0, 9.0, 8.0, 6.5, 9.0       # m (lotes de 8 m de frente: casco apretado)
PASO = MANZANA + CALLE
R_CASCO = 420.0                               # m: hasta dónde llega el casco de un pueblo
PLAN_V = 17                                    # versión del trazado de los planos (al cambiar, se rehacen)
NB = 4                                        # manzanas a cada lado de la plaza

# nombre: (T mínima, T máxima, invasividad por año, alcance de la semilla en m)
INTRO = {
    "mango": (20.0, 34.0, 0.010, 25.0),
    "naranjo": (16.0, 30.0, 0.0, 0.0),
    "aguacate": (13.0, 28.0, 0.0, 0.0),
    "guayabo": (17.0, 32.0, 0.030, 60.0),
    "matarratón": (19.0, 34.0, 0.004, 20.0),
    "eucalipto": (8.0, 21.0, 0.060, 50.0),
    "pino pátula": (8.0, 19.0, 0.035, 60.0),
    "urapán": (11.0, 23.0, 0.012, 30.0),
}
COLECTIVO = {"mango": "Mangal", "naranjo": "Naranjal", "aguacate": "Aguacatal", "guayabo": "Guayabal",
             "eucalipto": "Eucaliptal", "pino pátula": "Pinar", "urapán": "Urapanal"}
# edificios públicos: grupo -> (manzana, lado, cuántos lotes del centro de ese lado ocupa); lado 0 = mira al sur (-v),
# 1 al norte, 2 al oeste, 3 al este
EDIFICIOS = {"templo": ((0, 1), 0, 3), "alcaldia": ((1, 0), 2, 2), "policia": ((-1, 0), 3, 2),
             "escuela": ((0, -1), 1, 3), "salud": ((1, 1), 0, 3), "carcel": ((-2, 0), 3, 2)}
NUCLEO = 2                                    # anillos de manzanas del damero fundacional (siempre)
ENSANCHE = 4                                  # anillos del damero en terreno plano (pendiente < 12 %)
CALLE_LADERA, CALLEJON = 7.0, 4.0             # anchos [m] de las calles de ladera y de los callejones que las unen
CALLE_ORILLA, D_ORILLA = 8.0, 9.0              # la calle de la orilla: ancho [m] y distancia de su eje a la orilla [m]
PEND_BARRANCO = 1.0                            # una pendiente de más de esto (45°) es barranco: el damero no la cruza
PUENTE_CALLE_MAX = 30.0                        # una calle del damero cruza agua de hasta este largo con un puentecito [m]
ANCHO_VISIBLE = 3.0                            # un cauce más angosto es un hilo de agua: se pasa por encima sin obra [m]
_CACHE4 = {}
TIPO_LOTE = {"damero": 0, "real": 1, "ladera": 2}
# otros sitios para un edificio si el suyo queda en el agua o en una ladera: los lados que miran a la plaza y luego las
# manzanas vecinas (manzana, lado, lotes); y el fondo [m] que ocupa cada uno desde la calle
SITIOS_EDIF = [((0, 1), 0, 3), ((1, 0), 2, 2), ((-1, 0), 3, 2), ((0, -1), 1, 3),
               ((1, 1), 0, 3), ((-1, 1), 0, 3), ((1, -1), 1, 3), ((-1, -1), 1, 3),
               ((1, 1), 2, 2), ((-1, 1), 3, 2), ((2, 0), 2, 2), ((-2, 0), 3, 2),
               ((0, 1), 1, 3), ((0, -2), 1, 3)]
FONDO_EDIF = {"templo": 28.0, "alcaldia": 13.0, "policia": 9.0, "escuela": 9.0, "salud": 12.0, "carcel": 14.0}
GRUPO_SERVICIO = {"iglesia": "templo", "capilla": "templo", "alcaldia": "alcaldia", "estacion_policia": "policia",
                  "inspeccion": "policia", "escuela": "escuela", "puesto_salud": "salud", "hospital": "salud",
                  "carcel": "carcel"}
# códigos de la vista 3D (index.html los siembra con sus plantas)
V_POT_CAL, V_POT_FRI, V_EUCA, V_PINO, V_SOL_CAL, V_SOL_FRI, V_FRUTAL, V_CERCA_CAL, V_CERCA_FRI, V_PLAZA = range(48, 58)
# cultivos con sus plantas en 3D (el maíz tiernito tiene su código); recién sembrado: tierra sola (255)
V_CULTIVO = {"maiz": 58, "frijol": 59, "yuca": 60, "papa": 61, "arracacha": 62, "hortalizas": 63, "tabaco": 64, "fique": 65,
             "cana": 67, "cacao": 68, "cafe": 40, "platano": 41}
V_MAIZ_TIERNO = 66
V_PATIO = 69
SUB_FINCAS = 4                                # el dibujo de los lotes va a 1/4 de celda (linderos suaves)


_ARBOL_CASAS = {}


def T5_VIA_TREN():
    from territorio5 import VIA_TREN
    return VIA_TREN


def _dist_segs(px, py, segs):
    """Distancia de cada punto (px, py) a la polilínea más cercana menos su medio ancho. segs: (n, 5) x0 y0 x1 y1 semi."""
    if not len(segs):
        return np.full(np.shape(px), np.inf)
    px, py = np.asarray(px, float)[:, None], np.asarray(py, float)[:, None]
    x0, y0, x1, y1, semi = (segs[:, k][None, :] for k in range(5))
    dx_, dy_ = x1 - x0, y1 - y0
    t = np.clip(((px - x0) * dx_ + (py - y0) * dy_) / np.maximum(dx_ * dx_ + dy_ * dy_, 1e-9), 0, 1)
    d = np.hypot(px - (x0 + t * dx_), py - (y0 + t * dy_)) - semi
    return d.min(axis=1)


# de qué vive cada hogar (la misma clasificación para la foto de hoy y para la serie en el tiempo)
MEDIOS = [("medio_empleo", "Empleo con sueldo"), ("medio_comercio", "Comercio"), ("medio_mineria", "Minería"), ("medio_pesca", "Pesca"), ("medio_boga", "Boga (carga por el agua)"),
          ("medio_ganado", "Ganado"), ("medio_finca_arrieria", "Finca y arriería"), ("medio_finca", "Finca"),
          ("medio_arrieria", "Arriería"), ("medio_jornal", "Jornal"), ("medio_sin", "Sin tierra ni trabajo")]


NOMBRE_MEDIO = dict(MEDIOS)


def medio_de(h, ha, P=None):
    """Clave del medio principal de vida del hogar 'h' que tiene 'ha' hectáreas ('P': la partida, para saber si alguien
    de la casa tiene un puesto con sueldo o una tienda)."""
    if P is not None and getattr(P, "sociedad_v", 0) >= 1:
        vivos = [p for p in h.miembros if P.p_vivo[p]]
        if any(P.p_cargo[p] >= 0 for p in vivos):
            return "medio_empleo"
        if any(P.p_oficio[p] == "tendero" for p in vivos):
            return "medio_comercio"
    if getattr(h, "minero", None) is not None:
        return "medio_mineria"
    if getattr(h, "pescador", False):
        return "medio_pesca"
    if getattr(h, "boga", False):
        return "medio_boga"
    if h.reses >= 5:
        return "medio_ganado"
    if ha > 0:
        return "medio_finca_arrieria" if h.arriero else "medio_finca"
    if h.arriero:
        return "medio_arrieria"
    if getattr(h, "contratado", 0) > 0:
        return "medio_jornal"
    return "medio_sin"


class Fase4:
    # ------------------------------------------------------------------ inicio y migración
    def _init_fase4(self):
        for nombre in INTRO:
            if nombre not in self.especies:
                self.especies.append(nombre)
        self.intro_idx = np.array([self.especies.index(n) for n in INTRO], np.uint8)
        col = self.E["arboles"].setdefault("colectivo", {})
        for k, v in COLECTIVO.items():
            col.setdefault(k, v)
        self.planes = {}                      # id de asentamiento -> plano
        self.casa_urb = {}                    # id de hogar -> (asentamiento, lote)
        self.calle_mask = np.zeros((self.ny, self.nx), bool)
        self.plaza_mask = np.zeros((self.ny, self.nx), bool)
        self.via_mask = np.zeros((self.ny, self.nx), bool)
        self.ver_vias = -1
        self.intro_sembrados_anio = 0
        self.intro_invasores_anio = 0
        self.intro_n = 0

    def _migrar_fase4(self):
        if hasattr(self, "planes"):
            self._completar_fase4()
            return False
        self._init_fase4()
        n = len(self.series.get("semana", []))
        for e in self._series_fase4():
            if e["id"] not in self.series:
                self.catalogo.append(e)
                self.series[e["id"]] = [0.0] * n
        self._actualizar_vias()
        for h in sorted(self.hogares.values(), key=lambda h: h.id):     # casas del campo sobre una vía: al lado
            if h.vivo and h.casa >= 0 and getattr(self, "via_mask_casa", self.via_mask).flat[h.casa]:
                nueva = self._fuera_de_via(h.casa)
                if nueva != h.casa:
                    self._quitar_solar(h.casa)
                    self._poner_casa(h, nueva)
        self._urbano_mes()
        self._sembrar_inicial()
        self._completar_fase4()
        return True

    def _preparar_orillas(self, tr):
        """Distancia [m] de cada celda a la orilla real del agua: la distancia al centro de la celda de río más cercana
        menos el medio ancho de ese río (un río de 20 m ocupa 10 m a cada lado de su eje, no solo su celda)."""
        from scipy.ndimage import distance_transform_edt
        c = tr["capas"]
        semi = np.full(self.agua.shape, self.dx / 2, np.float32)
        if "ancho_cauce" in c:
            semi = np.maximum(semi, np.asarray(c["ancho_cauce"], np.float32) / 2)
        if not self.agua.any():
            self.dist_orilla = np.full(self.agua.shape, 1e4, np.float32)
            return
        d, (ii, jj) = distance_transform_edt(~self.agua, return_indices=True)
        self.dist_orilla = np.maximum(d * self.dx - semi[ii, jj], -1.0).astype(np.float32)
        # y nunca más que la distancia al agua que se ve (un río ancho junto a un hilo de agua: el hilo, más cerca,
        # ocultaba que la orilla del río ancho estaba encima)
        self.dist_orilla = np.minimum(self.dist_orilla, np.maximum(self._orilla_vis()[0], -1.0)).astype(np.float32)
        self.orilla_vis_v = 2

    def _migrar_borde(self):
        """Partidas de antes: la puerta que quedó en el borde mismo se corre adentro, a tierra firme (con su nombre); los
        caminos que se trazaron hasta ella o que salieron como una recta se vuelven a trazar; y las casas de la franja
        del borde se corren adentro con el orden mensual de las casas del campo."""
        self._aptitudes()
        self._atr_sem = -99
        viejas = []
        b = self._borde_celdas() + 2
        for pu in self.puertas:
            if b <= pu["i"] < self.ny - b and b <= pu["j"] < self.nx - b:
                continue
            viejas.append((pu["x"], pu["y"]))
            i, j = self._puerta_adentro(pu["i"], pu["j"])
            pu.update(i=int(i), j=int(j), x=(j + 0.5) * self.dx / 1000, y=(i + 0.5) * self.dx / 1000)
        if viejas:
            self._recalcular_transporte()
        for k in list(getattr(self, "trazados", {})):
            t = self.trazados[k]
            xy = t.get("xy") or []
            if len(xy) < 2:
                continue
            L = sum(math.hypot(xy[q + 1][0] - xy[q][0], xy[q + 1][1] - xy[q][1]) for q in range(len(xy) - 1))
            recta = math.hypot(xy[-1][0] - xy[0][0], xy[-1][1] - xy[0][1])
            a_vieja = any(math.hypot(xy[-1][0] - vx, xy[-1][1] - vy) < 0.2 for vx, vy in viejas)
            if a_vieja or (L > 1.0 and L / max(recta, 1e-6) < 1.03):
                del self.trazados[k]
        self.trazos_pendientes = []
        self.ver_mapa = getattr(self, "ver_mapa", 0) + 1

    def _reformar_lotes(self):
        """Rehace la forma de todas las fincas a la vez (los rombos del crecimiento viejo): cada una crece desde su centro
        con una distancia elíptica a lo largo de las curvas de nivel (1-1,8 veces más larga que ancha) y un ruido fijo
        por celda, en competencia con las vecinas, hasta su mismo número de celdas (como un Voronoi con capacidad). El
        terreno disponible es el de las fincas más la tierra libre. Lo que ninguna toma queda en rastrojo; lo que una
        toma recibe su uso y su cultivo (y sus árboles quedan en tocón)."""
        import heapq
        libres = (BOSQUE, ABIERTO, RASTROJO, QUEMADO)
        nx, ny = self.nx, self.ny
        rng = np.random.default_rng(self.semilla * 31 + 5)
        antes = self.lote_de.copy()
        dominio = (antes >= 0) | ((antes == -1) & np.isin(self.uso, libres) & ~self.agua)
        vm = getattr(self, "via_mask", None)
        if vm is not None:
            dominio &= ~vm                                 # los caminos son lindero: ninguna finca queda atravesada
        nuevo = np.full(antes.shape, -1, np.int32)
        info, heap = {}, []
        for lid in sorted(self.lotes):
            lt = self.lotes[lid]
            C = np.asarray(lt.celdas, np.int64)
            if not len(C):
                continue
            ii, jj = np.divmod(C, nx)
            ci, cj = float(ii.mean()), float(jj.mean())
            dd = (ii - ci) ** 2 + (jj - cj) ** 2 + np.where(dominio[ii, jj], 0, 1e9)
            k = int(np.argmin(dd))
            si, sj = int(ii[k]), int(jj[k])
            a0, a1 = max(0, si - 2), min(ny - 1, si + 2)
            b0, b1 = max(0, sj - 2), min(nx - 1, sj + 2)
            gi, gj = float(self.z[a1, sj] - self.z[a0, sj]), float(self.z[si, b1] - self.z[si, b0])
            ang = math.atan2(gi, gj) + math.pi / 2 if abs(gi) + abs(gj) > 0.3 else float(rng.random()) * math.pi
            info[lid] = dict(si=si, sj=sj, ca=math.cos(ang), sa=math.sin(ang), al=1.0 + 0.8 * float(rng.random()),
                             cap=len(C), n=0, uso=int(np.bincount(self.uso[ii, jj], minlength=12).argmax()),
                             cult=int(np.bincount(self.cult[ii, jj]).argmax()))
            heapq.heappush(heap, (0.0, lid, si, sj))
        while heap:
            p_, lid, u, v = heapq.heappop(heap)
            if nuevo[u, v] >= 0:
                continue
            I = info[lid]
            if I["n"] >= I["cap"]:
                continue
            nuevo[u, v] = lid
            I["n"] += 1
            for du, dv in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                a, b = u + du, v + dv
                if 0 <= a < ny and 0 <= b < nx and nuevo[a, b] < 0 and dominio[a, b]:
                    x, y = b - I["sj"], a - I["si"]
                    e1 = x * I["ca"] + y * I["sa"]
                    e2 = -x * I["sa"] + y * I["ca"]
                    ruido = ((a * 73856093) ^ (b * 19349663)) % 1000 / 1000.0
                    heapq.heappush(heap, (math.hypot(e1 / I["al"], e2) + 0.9 * ruido, lid, a, b))
        # aplicar: las celdas que dejaron de ser finca quedan en rastrojo; las nuevas toman el uso de su finca
        sueltas = (antes >= 0) & (nuevo < 0)
        self.lote_de[sueltas] = -1
        self.uso[sueltas & np.isin(self.uso, (CULTIVO, POTRERO, ROZA))] = RASTROJO
        self.cult[sueltas] = 0
        cambian = (nuevo >= 0) & (nuevo != antes)
        ci_, cj_ = np.nonzero(cambian)
        lids = nuevo[ci_, cj_]
        uso_de = np.zeros(int(nuevo.max()) + 2, np.uint8)
        cult_de = np.zeros(int(nuevo.max()) + 2, self.cult.dtype)
        for lid, I in info.items():
            uso_de[lid] = I["uso"]
            cult_de[lid] = I["cult"] if I["uso"] == CULTIVO else 0
        self.lote_de[ci_, cj_] = lids
        self.uso[ci_, cj_] = uso_de[lids]
        self.cult[ci_, cj_] = cult_de[lids]
        nuevas = cambian & (antes < 0)                     # tierra libre que se abre: los árboles quedan en tocón
        a = self.arb[nuevas]
        a[a >= 2] = 1
        self.arb[nuevas] = a
        orden = np.argsort(nuevo.ravel(), kind="stable")
        plano = nuevo.ravel()[orden]
        for lid in info:
            lo, hi = np.searchsorted(plano, lid), np.searchsorted(plano, lid, side="right")
            celdas = np.sort(orden[lo:hi]).astype(np.int64)
            self.lotes[lid].celdas = celdas
            self.lotes[lid].ha = len(celdas) * self.dx * self.dx / 10000
        self.ver_mapa = getattr(self, "ver_mapa", 0) + 1

    def _orilla(self, i, j):
        o = getattr(self, "dist_orilla", None)
        return float(o[i, j]) if o is not None else float(self.dist_agua[i, j]) - 10.0

    def _completar_fase4(self):
        """Lo que se agregó después a la fase 4: gallinas y cerdos de los patios, canalización del río y sus series."""
        n = len(self.series.get("semana", []))
        for e in self._series_fase4():
            if e["id"] not in self.series:
                self.catalogo.append(e)
                self.series[e["id"]] = [0.0] * n
        if not hasattr(self, "canales"):
            self.canales = []
            self.canal_mask = np.zeros((self.ny, self.nx), bool)
            self.canal_prot = np.zeros((self.ny, self.nx), bool)
            self.canal_abajo = np.zeros((self.ny, self.nx), bool)
        if getattr(self, "dist_orilla", None) is not None and getattr(self, "orilla_vis_v", 0) < 2:
            # la orilla del agua que se ve (con su ancho real) también cuenta: las casas y lotes que quedaban dentro de un
            # río ancho se corren con el orden mensual de las casas y el plano del pueblo
            self.dist_orilla = np.minimum(self.dist_orilla, np.maximum(self._orilla_vis()[0], -1.0)).astype(np.float32)
            self.orilla_vis_v = 2
        if getattr(self, "borde_v", 0) < 1:              # la franja del borde (despeñadero) deja de ser habitable
            self._migrar_borde()
            self.borde_v = 1
        if hasattr(self, "_red_lista"):                  # la red única de caminos (fase 5)
            self._red_lista()
            if getattr(self, "soldado_v", 0) < 1:        # caminos con puntas sueltas a unos metros: se sueldan, y los
                for tid in list(getattr(self, "trazados", {})):     # senderos se rehacen (ahora se juntan entre vecinos)
                    self._soldar_puntas(tid)
                for s_ in getattr(self, "senderos_h", {}).values():
                    s_["sucio"] = True
                self.soldado_v = 1
            if getattr(self, "perfil_v", 0) < 1:         # caminos sin perfil (recortados o de la rejilla): se les hace
                for t_ in getattr(self, "trazados", {}).values():   # con el terreno, para que el 3D y el minimapa los dibujen
                    ru_ = t_.get("ruta") or {}
                    if t_.get("xy") and len(t_["xy"]) >= 2 and not (ru_.get("perfil") or {}).get("z_terreno"):
                        t_["ruta"] = self._ruta_de_eje(t_["xy"], ru_ or None)
                self.perfil_v = 1
            if getattr(self, "puentes_agua_v", 0) < 10:   # los caminos y el agua: puentes secos fuera, caminos fuera del
                movidos = []                                 # cauce, y su puente donde cruzan el agua que se ve
                for k_, t_ in list(getattr(self, "trazados", {}).items()):
                    if t_.get("xy") and self._es_escalera(t_["xy"]):    # trazado de respaldo en escalera: derecho
                        nuevo = self._suavizar_escalera(t_["xy"])
                        t_["ruta"] = self._ruta_de_eje(nuevo, None)
                        t_["xy"] = nuevo
                        t_["aristas"], largo_, subida_ = self._aristas_de(nuevo)
                        t_["largo_km"] = round(largo_, 3)
                        t_["pend"] = round(subida_ / max(largo_ * 1000, 1.0), 4)
                        movidos.append(k_)
                    ru_ = t_.get("ruta")
                    if ru_ and (ru_.get("perfil") or {}).get("z"):
                        self._quitar_puentes_auto(ru_)
                        if self._arreglar_agua(t_, k_):
                            movidos.append(k_)
                for k_ in movidos:
                    self._soldar_puntas(k_)
                self.puentes_agua_v = 10
                self._recortar_puntas_mojadas()
                if hasattr(self, "_red_cambio"):
                    self._red_cambio()
            if getattr(self, "tren_v", 0) < 1:           # la línea del tren de antes (por la red gruesa, como carretera):
                for k_, t_ in list(getattr(self, "trazados", {}).items()):   # se ve como vía férrea y se vuelve a trazar
                    if t_.get("tipo") == "tren" and t_.get("tren"):
                        t_["via"] = dict(T5_VIA_TREN())
                        if not t_.get("ruteado") and len(getattr(self, "puertas", [])) >= 2 and hasattr(self, "_construir_tren"):
                            self._construir_tren(reemplaza=k_)
                self.tren_v = 1
            if getattr(self, "acceso_v", 0) < 1:         # la puerta sin vía hacia afuera: se pide su camino de acceso
                self._pedir_acceso()
                self.acceso_v = 1
        if getattr(self, "lotes_v", 1) < 3:              # las fincas viejas (rombos) se rehacen con la forma nueva
            self._reformar_lotes()
            self.lotes_v = 3
        rng = np.random.default_rng(self.semilla * 7 + 11)
        for h in self.hogares.values():                 # los hogares que ya estaban: unas gallinas y quizá un cerdo
            if getattr(h, "gallinas", None) is None:
                h.gallinas = int(rng.integers(3, 13))
                h.cerdos = int(rng.random() < 0.45) * int(rng.integers(1, 3))
                h.cerdo_sem = float(rng.integers(0, 20))

    def _sembrar_inicial(self):
        """Al migrar una partida ya avanzada: los árboles que la gente habría sembrado en los años que lleva."""
        for _ in range(min(12, self.semana // 52)):
            self._sembrar_anio()
        self._contar_intro()

    # ------------------------------------------------------------------ series
    def _series_fase4(self):
        def s(id_, nombre, unidad, definicion):
            return {"id": id_, "nombre": nombre, "unidad": unidad, "grupo": "Naturaleza", "definicion": definicion,
                    "frecuencia": "semanal"}
        g = lambda id_, nombre, unidad, grupo, definicion: {"id": id_, "nombre": nombre, "unidad": unidad, "grupo": grupo,
                                                            "definicion": definicion, "frecuencia": "semanal"}
        return [g("gallinas", "Gallinas", "aves", "Patio", "Gallinas en los patios de las casas (del pueblo y del campo)."),
                g("cerdos", "Cerdos de engorde", "cabezas", "Patio", "Cerdos que se engordan en los patios con maíz, yuca y plátano."),
                g("prod_cerdo", "Carne de cerdo", "kg/semana", "Patio", "Carne de los cerdos que se matan en la semana (para la casa y el mercado)."),
                g("aves_peste", "Gallinas muertas por peste", "aves/mes", "Patio", "Gallinas que mata una peste (como el newcastle) en el mes."),
                g("canal_m", "Río canalizado", "m", "Riesgo", "Metros de río con muros de piedra en los cascos de los pueblos."),
                s("arboles_introducidos", "Árboles introducidos", "árboles",
                  "Mangos, naranjos, aguacates, guayabos, matarratones, eucaliptos, pinos y urapanes vivos (sembrados o regados)."),
                s("introducidos_sembrados", "Árboles sembrados por la gente", "árboles/año",
                  "Frutales, cercas vivas y plantaciones sembrados en el último año."),
                s("introducidos_invasores", "Árboles introducidos que se riegan solos", "árboles/año",
                  "Árboles introducidos que nacieron por semilla fuera de donde los sembraron, en el último año.")]

    def _registrar_fase4(self, put):
        if "gallinas" in self.series:
            vivos = [h for h in self.hogares.values() if h.vivo]
            put("gallinas", sum(getattr(h, "gallinas", 0) or 0 for h in vivos))
            put("cerdos", sum(getattr(h, "cerdos", 0) or 0 for h in vivos))
            put("prod_cerdo", self.contador.get("prod_cerdo", 0))
            put("aves_peste", getattr(self, "aves_peste_mes", 0))
            put("canal_m", sum(c["largo_m"] for c in getattr(self, "canales", [])))
        put("arboles_introducidos", getattr(self, "intro_n", 0))
        put("introducidos_sembrados", getattr(self, "intro_sembrados_anio", 0))
        put("introducidos_invasores", getattr(self, "intro_invasores_anio", 0))
        if self.semana % 4 == 0:
            self._registrar_asentamientos()

    # ------------------------------------------------------------------ series por asentamiento (cada mes)
    SERIES_ASENT = [
        ("poblacion", "Población", "personas", "Personas de los hogares del pueblo y de su zona rural."),
        ("hogares", "Hogares", "hogares", "Hogares del pueblo (casco) y de su zona rural."),
        ("en_casco", "Hogares en el casco", "hogares", "Hogares con casa en el casco urbano (el plano del pueblo)."),
        ("ingreso_pc", "Ingreso por persona", "$/semana", "Ingreso de la semana de sus hogares dividido por sus personas."),
        ("dinero_mediano", "Dinero mediano por hogar", "$", "Ahorro del hogar del medio."),
        ("hambre_pct", "Hogares con hambre", "%", "Hogares que esta semana comieron menos del 90 % de lo que necesitan."),
        ("ha_cultivo", "Cultivos", "ha", "Fincas en cultivo (o tumbando para sembrar) de sus hogares."),
        ("ha_potrero", "Potreros", "ha", "Fincas en potrero de sus hogares."),
        ("reses", "Reses", "cabezas", "Ganado de sus hogares."),
        ("gallinas", "Gallinas", "aves", "Gallinas de los patios de sus hogares."),
        ("cerdos", "Cerdos", "cabezas", "Cerdos de los patios de sus hogares."),
        ("arrieros", "Arrieros", "hogares", "Hogares que viven de llevar carga."),
        ("mineros", "Mineros", "hogares", "Hogares que trabajan en una mina."),
        ("nivel", "Categoría", "0-4", "0 caserío, 1 vereda, 2 corregimiento, 3 cabecera... (según la población de su zona)."),
    ]

    def _registrar_asentamientos(self):
        """Cada mes, las cifras de cada asentamiento vivo y del resto del territorio (población dispersa). Un hogar es
        del asentamiento de su casco, o si no del más cercano a menos de 1,5 km (su zona rural)."""
        R = getattr(self, "series_asent", None)
        if R is None:
            R = self.series_asent = {"desde": self.semana, "asent": {}}
        vivos = [a for a in self.asentamientos if a["vivo"]]
        urb = getattr(self, "casa_urb", {})
        de = {}
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0:
                continue
            if h.id in urb:
                de[h.id] = urb[h.id][0]
                continue
            a = self._asentamiento_cerca(h.casa, 1.5)
            de[h.id] = a["id"] if a else -1
        grupos = {a["id"]: [] for a in vivos}
        grupos[-1] = []
        for h in self.hogares.values():
            if h.id in de:
                grupos.setdefault(de[h.id], []).append(h)
        nivel = {a["id"]: a["nivel"] for a in vivos}
        for aid, hs in grupos.items():
            pers = sum(1 for h in hs for p in h.miembros if self.p_vivo[p])
            ha_c = ha_p = 0.0
            for h in hs:
                for lid in h.lotes:
                    lt = self.lotes.get(lid)
                    if lt is None:
                        continue
                    if lt.estado == "potrero":
                        ha_p += lt.ha
                    elif lt.estado in ("cultivo", "tumbando", "esperando"):
                        ha_c += lt.ha
            din = sorted(h.dinero for h in hs)
            v = {"poblacion": pers, "hogares": len(hs), "en_casco": sum(1 for h in hs if h.id in urb),
                 "ingreso_pc": sum(h.ingreso_sem for h in hs) / max(1, pers),
                 "dinero_mediano": din[len(din) // 2] if din else 0.0,
                 "hambre_pct": 100.0 * sum(1 for h in hs if h.comida_ratio < 0.9) / max(1, len(hs)),
                 "ha_cultivo": ha_c, "ha_potrero": ha_p, "reses": sum(h.reses for h in hs),
                 "gallinas": sum(getattr(h, "gallinas", 0) or 0 for h in hs), "cerdos": sum(getattr(h, "cerdos", 0) or 0 for h in hs),
                 "arrieros": sum(1 for h in hs if h.arriero), "mineros": sum(1 for h in hs if getattr(h, "minero", None) is not None),
                 "nivel": nivel.get(aid, -1)}
            S = R["asent"].setdefault(str(aid), {"semana": [], **{k: [] for k, *_ in self.SERIES_ASENT}})
            S["semana"].append(self.semana)
            for k, *_ in self.SERIES_ASENT:
                S[k].append(round(float(v[k]), 3))

    def _pertenencia(self):
        """Hogar vivo -> asentamiento (el de su casco, o el más cercano a menos de 1,5 km; -1 = disperso)."""
        urb = getattr(self, "casa_urb", {})
        de = {}
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0:
                continue
            if h.id in urb:
                de[h.id] = urb[h.id][0]
                continue
            a = self._asentamiento_cerca(h.casa, 1.5)
            de[h.id] = a["id"] if a else -1
        return de

    def tablero_foto(self, aid=None):
        """Lo de hoy para el tablero (solo lee): pirámide de edades, riqueza e ingreso por hogar, tamaño de las fincas,
        costo de llevar carga a la puerta, medio de vida, cultivos, población por asentamiento y desastres. Con aid,
        solo los hogares de ese asentamiento (-1 = disperso)."""
        de = self._pertenencia()
        hs = [h for h in self.hogares.values() if h.id in de and (aid is None or de[h.id] == aid)]
        bins = list(range(0, 90, 5))
        piramide = {"bins": bins, "hombres": [0] * len(bins), "mujeres": [0] * len(bins)}
        for h in hs:
            for p in h.miembros:
                if self.p_vivo[p]:
                    k = min(len(bins) - 1, int(self.edad(p) // 5))
                    piramide["mujeres" if self.p_sexo[p] == 1 else "hombres"][k] += 1
        medios = {}
        fincas = []
        for h in hs:
            ha = sum(self.lotes[l].ha for l in h.lotes if l in self.lotes)
            fincas.append(round(ha, 2))
            m = NOMBRE_MEDIO[medio_de(h, ha, self)]
            medios[m] = medios.get(m, 0) + 1
        pobs = []
        for a in self.asentamientos:
            if a["vivo"]:
                pobs.append({"id": a["id"], "nombre": a["nombre"], "poblacion": a["poblacion"], "nivel": a["nivel"]})
        ley = self.leyenda_uso() if hasattr(self, "leyenda_uso") else {"usos": []}
        nombres_cult = {self.E["cultivos"][k]["nombre"] for k in self.E["cultivos"]}
        return {"hogares": len(hs), "personas": sum(piramide["hombres"]) + sum(piramide["mujeres"]),
                "piramide": piramide,
                "dinero": [round(float(h.dinero), 1) for h in hs],
                "ingreso": [round(float(h.ingreso_sem), 2) for h in hs],
                "fincas_ha": fincas,
                "costo_puerta": [round(float(self._cpuerta(h.casa)), 4) for h in hs],
                "medios": medios,
                "cultivos": [u for u in ley.get("usos", []) if u[0] in nombres_cult],
                "usos": [u for u in ley.get("usos", []) if u[0] not in nombres_cult and u[2] is not None],
                "asentamientos": sorted(pobs, key=lambda a: -a["poblacion"]),
                "bancos": self.bancos_foto() if hasattr(self, "bancos_foto") else [],
                "salidas": [{"nombre": p_["nombre"], "tipo": p_.get("tipo", "parada"),
                             "carga_t": round(float(getattr(self, "_carga_puerta", {}).get(q_, 0.0)), 1)}
                            for q_, p_ in enumerate(self.puertas)],
                "credito": {"bancos": round(sum(getattr(h, "deuda", 0.0) for h in hs if str(getattr(h, "acreedor", "") or "").startswith("b")), 1),
                            "prestamistas": round(sum(getattr(h, "deuda", 0.0) for h in hs if str(getattr(h, "acreedor", "") or "").startswith("h")), 1),
                            "afuera": round(sum(getattr(h, "deuda", 0.0) for h in hs if str(getattr(h, "acreedor", "") or "x").startswith("x")), 1),
                            "ahorro": round(sum(getattr(h, "ahorro", 0.0) for h in hs), 1)},
                "eventos": [{"semana": e["semana"], "tipo": e["tipo"], "perdida": e.get("perdida", 0), "muertos": e.get("muertos", 0)}
                            for e in getattr(self, "eventos", [])][-400:]}

    def asentamientos_series(self, aid=None):
        """Para la página: el catálogo de variables, la lista de asentamientos (con sus fechas) y, si se pide uno, sus
        valores. aid = -1 es el resto del territorio (la población dispersa)."""
        R = getattr(self, "series_asent", {"desde": None, "asent": {}})
        lista = []
        for a in self.asentamientos:
            S = R["asent"].get(str(a["id"]))
            lista.append({"id": a["id"], "nombre": a["nombre"], "vivo": a["vivo"], "fundado": a["fundado"],
                          "poblacion": a["poblacion"], "meses": len(S["semana"]) if S else 0})
        if "-1" in R["asent"]:
            lista.append({"id": -1, "nombre": "Resto del territorio (disperso)", "vivo": True, "fundado": 0, "poblacion": None,
                          "meses": len(R["asent"]["-1"]["semana"])})
        out = {"catalogo": [{"id": k, "nombre": n, "unidad": u, "definicion": d} for k, n, u, d in self.SERIES_ASENT],
               "desde": R.get("desde"), "asentamientos": lista}
        if aid is not None:
            out["valores"] = R["asent"].get(str(aid))
        return out

    # ------------------------------------------------------------------ vías: franja sin casas
    def _segmentos_vias(self):
        """Ejes de las vías trazadas como segmentos en metros: (n, 5) x0 y0 x1 y1 medio_ancho. Dentro del casco de un
        pueblo (sus manzanas a la vista) el camino es una calle más: ese tramo no cuenta."""
        out = []
        for t in getattr(self, "trazados", {}).values():
            xy = t.get("xy")
            if not xy or t.get("fallo") or len(xy) < 2:
                continue
            semi = float((t.get("via") or {}).get("ancho_m", 5.0)) / 2
            P = np.asarray(xy, float) * 1000
            S = np.column_stack([P[:-1, 0], P[:-1, 1], P[1:, 0], P[1:, 1], np.full(len(P) - 1, semi)])
            # (los segmentos largos se parten cada 10 m, para que el borde del casco corte bien)
            Q = []
            for x0, y0, x1, y1, sm in S:
                m_ = max(1, int(math.hypot(x1 - x0, y1 - y0) // 10.0))
                for q in range(m_):
                    Q.append([x0 + (x1 - x0) * q / m_, y0 + (y1 - y0) * q / m_, x0 + (x1 - x0) * (q + 1) / m_,
                              y0 + (y1 - y0) * (q + 1) / m_, sm])
            Q = np.asarray(Q, float).reshape(-1, 5)
            if len(Q) and not self._es_tren(t):           # (el tren no es una calle: atraviesa el casco)
                Q = Q[~self._en_casco((Q[:, 0] + Q[:, 2]) / 2, (Q[:, 1] + Q[:, 3]) / 2)]
            out.append(Q)
        return np.concatenate(out) if out else np.zeros((0, 5))

    @staticmethod
    def _es_tren(t):
        return bool(t.get("tren") or t.get("tipo") == "tren" or (t.get("via") or {}).get("tipo_via") == "ferrocarril")

    def _en_casco(self, xs, ys):
        """¿Los puntos (xs, ys) [m] caen dentro del casco de algún pueblo (sus manzanas a la vista y media calle más)?"""
        xs, ys = np.asarray(xs, float), np.asarray(ys, float)
        dentro = np.zeros(xs.shape, bool)
        for pl in getattr(self, "planes", {}).values():
            Z = pl.get("zona_urb")
            if not Z:
                continue
            ux, uy = math.cos(pl["ang"]), math.sin(pl["ang"])
            u = (xs - pl["ox"]) * ux + (ys - pl["oy"]) * uy
            v = (xs - pl["ox"]) * -uy + (ys - pl["oy"]) * ux
            R = np.asarray(Z, float)
            dentro |= ((u[..., None] >= R[:, 0]) & (u[..., None] <= R[:, 1]) & (v[..., None] >= R[:, 2])
                       & (v[..., None] <= R[:, 3])).any(axis=-1)
        return dentro

    def _zonas_urbanas(self):
        """La zona urbana de cada plano: las manzanas del damero a la vista (con casas, la plaza o un edificio público),
        con media calle y 1 m alrededor. Si cambió, se rehacen los segmentos de las vías y qué lotes quedan sobre ellas."""
        cambio = False
        m = CALLE / 2 + 1.0
        for aid, pl in getattr(self, "planes", {}).items():
            occ = self._ocupados(aid)
            bloques = {(0, 0)} | {(int(pl["bk"][k]), int(pl["bm"][k])) for k in occ if pl["tipo"][k] == 0}
            for g, (x_, y_, fx_, fy_) in pl["edif"].items():
                k = int(np.argmin(np.hypot(pl["x"] - x_, pl["y"] - y_)))
                bloques.add((int(pl["bk"][k]), int(pl["bm"][k])))
            Z = sorted([round(u0 - m, 1), round(u1 + m, 1), round(v0 - m, 1), round(v1 + m, 1)]
                       for b, (u0, u1, v0, v1) in pl.get("manzanas", {}).items() if b in bloques)
            if Z != pl.get("zona_urb"):
                pl["zona_urb"] = Z
                cambio = True
        if cambio:
            self._rehacer_mascaras_vias()
            for pl in self.planes.values():
                self._lotes_vs_vias(pl)
        return cambio

    def _actualizar_vias(self):
        n = hash(tuple(sorted((str(k), t.get("nivel"), len(t["xy"])) for k, t in getattr(self, "trazados", {}).items()
                              if t.get("xy") and not t.get("fallo"))))
        if n == self.ver_vias:
            return False
        self.ver_vias = n
        self._rehacer_mascaras_vias()
        return True

    def _rehacer_mascaras_vias(self):
        self._segs_via = self._segmentos_vias()
        self.via_mask_casa = self._franja_vias(10.0)            # una casa del campo (con su ramada y corral) a 10 m del borde
        self.via_mask = self._franja_vias(3.0)

    def _franja_vias(self, margen):
        """Celdas a menos de 'margen' m del borde de alguna vía trazada (todas las celdas candidatas de todos los
        segmentos a la vez: los segmentos miden 10 m o menos)."""
        m = np.zeros((self.ny, self.nx), bool)
        S = getattr(self, "_segs_via", np.zeros((0, 5)))
        if not len(S):
            return m
        r = S[:, 4] + margen
        alc = int(math.ceil((float(r.max()) + 10.0) / self.dx)) + 1
        oi, oj = np.mgrid[-alc:alc + 1, -alc:alc + 1]
        oi, oj = oi.ravel(), oj.ravel()
        for a in range(0, len(S), 4000):
            B = S[a:a + 4000]
            ci = ((B[:, 1] + B[:, 3]) / 2 // self.dx).astype(int)
            cj = ((B[:, 0] + B[:, 2]) / 2 // self.dx).astype(int)
            ii = ci[:, None] + oi[None, :]
            jj = cj[:, None] + oj[None, :]
            px, py = (jj + 0.5) * self.dx, (ii + 0.5) * self.dx
            x0, y0, x1, y1 = (B[:, c][:, None] for c in range(4))
            dx_, dy_ = x1 - x0, y1 - y0
            t = np.clip(((px - x0) * dx_ + (py - y0) * dy_) / np.maximum(dx_ * dx_ + dy_ * dy_, 1e-9), 0, 1)
            d = np.hypot(px - (x0 + t * dx_), py - (y0 + t * dy_))
            ok = (d <= r[a:a + 4000][:, None]) & (ii >= 0) & (ii < self.ny) & (jj >= 0) & (jj < self.nx)
            m[ii[ok], jj[ok]] = True
        return m

    def _dvia(self, xs, ys):
        """Distancia [m] de cada punto al borde de la calzada de la vía trazada más cercana (los segmentos miden 10 m
        o menos: basta mirar los 12 de centro más cercano, con un árbol)."""
        sv = getattr(self, "_segs_via", None)
        if sv is None or not len(sv):
            return np.full(np.shape(xs), 1e9)
        xs, ys = np.asarray(xs, float), np.asarray(ys, float)
        if len(sv) <= 64 or xs.size <= 4:
            return _dist_segs(xs.ravel(), ys.ravel(), sv).reshape(xs.shape)
        from scipy.spatial import cKDTree
        cache = getattr(self, "_arbol_segs", None)
        if cache is None or cache[0] is not sv:
            cache = (sv, cKDTree((sv[:, :2] + sv[:, 2:4]) / 2))
            self._arbol_segs = cache
        k = min(12, len(sv))
        _, q = cache[1].query(np.c_[xs.ravel(), ys.ravel()], k=k)
        S = sv[q]                                          # (n, k, 5)
        px, py = xs.ravel()[:, None], ys.ravel()[:, None]
        x0, y0, x1, y1, semi = (S[..., c] for c in range(5))
        dx_, dy_ = x1 - x0, y1 - y0
        t = np.clip(((px - x0) * dx_ + (py - y0) * dy_) / np.maximum(dx_ * dx_ + dy_ * dy_, 1e-9), 0, 1)
        d = np.hypot(px - (x0 + t * dx_), py - (y0 + t * dy_)) - semi
        return d.min(axis=1).reshape(xs.shape)

    def _fuera_de_via(self, flat):
        """La celda libre más cercana fuera de la franja de las vías (la misma si ya está fuera): una casa del campo
        nunca queda sobre una vía ni con su ramada o su corral encima de ella."""
        flat = int(flat)
        franja = getattr(self, "via_mask_casa", None)
        if franja is None:
            franja = getattr(self, "via_mask", None)
        i_, j_ = divmod(flat, self.nx)
        malo = (franja is not None and (franja.flat[flat] or self.calle_mask.flat[flat] or self.plaza_mask.flat[flat]))             or self._orilla(i_, j_) < 10.0                       # ni a menos de 10 m de la orilla de un río o lago
        if not malo:
            return flat
        i, j = divmod(flat, self.nx)
        r = max(4, int(math.ceil(45 / self.dx)))
        i0, i1, j0, j1 = max(0, i - r), min(self.ny, i + r + 1), max(0, j - r), min(self.nx, j + r + 1)
        uso = self.uso[i0:i1, j0:j1]
        malo = franja[i0:i1, j0:j1].copy()
        if hasattr(self, "calle_mask"):
            malo |= self.calle_mask[i0:i1, j0:j1] | self.plaza_mask[i0:i1, j0:j1]
        ok = (~malo & np.isin(uso, (BOSQUE, ABIERTO, RASTROJO, SOLAR))
              & np.isin(self.lote_de[i0:i1, j0:j1], (-1,)) & (self.pend[i0:i1, j0:j1] < 0.5))
        if getattr(self, "dist_orilla", None) is not None:
            ok &= self.dist_orilla[i0:i1, j0:j1] >= 10.0
        if not ok.any():
            return flat
        yy, xx = np.mgrid[i0:i1, j0:j1]
        d = np.where(ok, (yy - i) ** 2 + (xx - j) ** 2, 1e9)
        q = int(np.argmin(d))
        return int((i0 + q // (j1 - j0)) * self.nx + j0 + q % (j1 - j0))

    def _ordenar_casas_campo(self):
        """Ninguna casa del campo sobre una vía (con su ramada y corral), a menos de 10 m de la orilla de un río o lago, ni
        a menos de 16 m de otra casa: la que esté mal se corre al sitio bueno más cercano (hasta 200 m), que puede ser
        tierra libre o una de sus propias fincas."""
        from scipy.spatial import cKDTree
        franja = getattr(self, "via_mask_casa", self.via_mask)
        rur = [h for h in self.hogares.values() if h.vivo and h.casa >= 0 and h.id not in getattr(self, "casa_urb", {})]
        if not rur:
            return
        todas = {h.id: np.array([c * 1000 for c in self._xy(h.casa)]) for h in self.hogares.values() if h.vivo and h.casa >= 0}

        def vecino_cerca(hid, x, y):
            for k, p in todas.items():
                if k != hid and abs(p[0] - x) < 16 and abs(p[1] - y) < 16 and math.hypot(p[0] - x, p[1] - y) < 16:
                    return True
            return False
        for h in sorted(rur, key=lambda h_: h_.id):
            i, j = divmod(h.casa, self.nx)
            x, y = todas[h.id]
            if not (franja[i, j] or self._orilla(i, j) < 10.0 or self.calle_mask[i, j] or self.plaza_mask[i, j]
                    or vecino_cerca(h.id, x, y) or not self._en_interior(i, j)):
                continue
            propios = set(h.lotes)
            hecho = False
            for R in ((60, 120, 200, 350) if self._en_interior(i, j) else (60, 120, 200, 350, 500)):
                r = int(R // self.dx)
                i0, i1, j0, j1 = max(0, i - r), min(self.ny, i + r + 1), max(0, j - r), min(self.nx, j + r + 1)
                L = self.lote_de[i0:i1, j0:j1]
                ok = (np.isin(self.uso[i0:i1, j0:j1], (BOSQUE, ABIERTO, RASTROJO, POTRERO, CULTIVO, SOLAR))
                      & ((L == -1) | np.isin(L, list(propios) if propios else [-9]))
                      & (self.pend[i0:i1, j0:j1] < 0.5) & ~franja[i0:i1, j0:j1] & ~self.agua[i0:i1, j0:j1]
                      & self._interior(i0, i1, j0, j1))
                if getattr(self, "dist_orilla", None) is not None:
                    ok &= self.dist_orilla[i0:i1, j0:j1] >= 10.0
                if hasattr(self, "calle_mask"):
                    ok &= ~self.calle_mask[i0:i1, j0:j1] & ~self.plaza_mask[i0:i1, j0:j1]
                if not ok.any():
                    continue
                yy, xx = np.nonzero(ok)
                orden = np.argsort((yy + i0 - i) ** 2 + (xx + j0 - j) ** 2)
                for q in orden[:400]:
                    cx, cy = (xx[q] + j0 + 0.5) * self.dx, (yy[q] + i0 + 0.5) * self.dx
                    if vecino_cerca(h.id, cx, cy):
                        continue
                    nueva = int((yy[q] + i0) * self.nx + xx[q] + j0)
                    self._quitar_solar(h.casa)
                    h.casa = nueva                                   # (sin _poner_casa: no queremos que la mande al pueblo)
                    i2, j2 = divmod(nueva, self.nx)
                    w = self.uso[max(0, i2 - 1):i2 + 2, max(0, j2 - 1):j2 + 2]
                    lw = self.lote_de[max(0, i2 - 1):i2 + 2, max(0, j2 - 1):j2 + 2]
                    w[np.isin(w, (BOSQUE, ABIERTO, RASTROJO)) & (lw == -1)] = SOLAR
                    h.mercado = int(self._mercado_celda(nueva))
                    todas[h.id] = np.array([cx, cy])
                    hecho = True
                    break
                if hecho:
                    break

    def _separar_casas_campo(self):
        """Dos casas del campo a menos de 16 m (con sus ramadas y corrales se montarían): la más nueva se corre a la
        celda libre más cercana que quede a 16 m o más de toda otra casa y fuera de la franja de las vías."""
        from scipy.spatial import cKDTree
        rur = [h for h in self.hogares.values() if h.vivo and h.casa >= 0 and h.id not in getattr(self, "casa_urb", {})]
        if len(rur) < 2:
            return
        P = np.array([[c * 1000 for c in self._xy(h.casa)] for h in rur])
        todas = np.array([[c * 1000 for c in self._xy(h.casa)] for h in self.hogares.values() if h.vivo and h.casa >= 0])
        for i, j in sorted(cKDTree(P).query_pairs(16.0)):
            h = max(rur[i], rur[j], key=lambda h_: h_.id)
            ci, cj = divmod(h.casa, self.nx)
            r = max(3, int(60 // self.dx))
            i0, i1, j0, j1 = max(0, ci - r), min(self.ny, ci + r + 1), max(0, cj - r), min(self.nx, cj + r + 1)
            yy, xx = np.mgrid[i0:i1, j0:j1]
            ok = np.isin(self.uso[i0:i1, j0:j1], (BOSQUE, ABIERTO, RASTROJO)) & (self.lote_de[i0:i1, j0:j1] == -1)                 & (self.pend[i0:i1, j0:j1] < 0.5) & ~getattr(self, "via_mask_casa", self.via_mask)[i0:i1, j0:j1]
            if getattr(self, "dist_orilla", None) is not None:
                ok &= self.dist_orilla[i0:i1, j0:j1] >= 10.0
            if not ok.any():
                continue
            cx, cy = (xx + 0.5) * self.dx, (yy + 0.5) * self.dx
            dmin = cKDTree(todas).query(np.column_stack([cx.ravel(), cy.ravel()]))[0].reshape(cx.shape)
            ok &= dmin >= 16.0
            if not ok.any():
                continue
            d = np.where(ok, (yy - ci) ** 2 + (xx - cj) ** 2, 1e9)
            q = int(np.argmin(d))
            nueva = int((i0 + q // (j1 - j0)) * self.nx + j0 + q % (j1 - j0))
            self._quitar_solar(h.casa)
            self._poner_casa(h, nueva)
            todas = np.array([[c * 1000 for c in self._xy(h_.casa)] for h_ in self.hogares.values() if h_.vivo and h_.casa >= 0])

    def _quitar_solar(self, flat):
        i, j = divmod(int(flat), self.nx)
        w = self.uso[max(0, i - 1):i + 2, max(0, j - 1):j + 2]
        w[w == SOLAR] = RASTROJO

    # ------------------------------------------------------------------ plano urbano
    def _eje_urbano(self, a):
        """Origen [m] y dirección de la calle real: la vía de más nivel que pasa a menos de 80 m del centro; sin vía,
        las curvas de nivel."""
        cx, cy = (a["j"] + 0.5) * self.dx, (a["i"] + 0.5) * self.dx
        mejor = None
        for t in getattr(self, "trazados", {}).values():
            xy = t.get("xy")
            if not xy or t.get("fallo") or len(xy) < 2:
                continue
            P = np.asarray(xy, float) * 1000
            d = np.hypot(P[:, 0] - cx, P[:, 1] - cy)
            k = int(np.argmin(d))
            if d[k] > 80:
                continue
            # dirección: la cuerda del tramo que pasa a menos de 150 m del centro (sin las curvas de cada punto)
            cerca = np.nonzero(d < 150)[0]
            k0, k1 = (int(cerca.min()), int(cerca.max())) if len(cerca) >= 2 else (max(0, k - 3), min(len(P) - 1, k + 3))
            tg = P[k1] - P[k0]
            if np.hypot(*tg) < 1:
                continue
            clave = (t.get("nivel", 1), -d[k])
            if mejor is None or clave > mejor[0]:
                mejor = (clave, P[k], tg)
        if mejor:
            o, tg = mejor[1], mejor[2]
            return float(o[0]), float(o[1]), math.atan2(tg[1], tg[0]), True
        i, j, r = a["i"], a["j"], max(2, int(60 / self.dx))
        gi = float(self.z[min(self.ny - 1, i + r), j] - self.z[max(0, i - r), j])
        gj = float(self.z[i, min(self.nx - 1, j + r)] - self.z[i, max(0, j - r)])
        ang = math.atan2(gi, gj) + math.pi / 2 if abs(gi) + abs(gj) > 0.5 else 0.0
        return cx, cy, ang, False

    def _hacer_plan(self, a):
        """Plano híbrido del pueblo (lotes de 8 m que miran a su calle, cada uno con su patio hacia adentro):
        1. damero fundacional alrededor de la plaza (dos anillos de manzanas) y, en terreno plano, su ensanche (hasta
           cuatro anillos). Las manzanas son flexibles: cada columna y cada fila mide entre 44 y 72 m;
        2. calle real: hileras de casas a lado y lado de las vías que salen del pueblo;
        3. barrios de ladera: donde el terreno se empina, calles que siguen las curvas de nivel (con callejones que bajan
           de una a otra) y sus manzanas alargadas.
        El orden de ocupación: el damero manzana por manzana desde la plaza, luego la calle real y por último la ladera
        (cada uno a su distancia de la plaza)."""
        ox, oy, ang, con_via = self._eje_urbano(a)
        ox, oy, ang = self._sitio_plaza(ox, oy, ang)
        ux, uy = math.cos(ang), math.sin(ang)
        vx, vy = -uy, ux
        h01 = lambda k: (math.sin(k * 12.9898 + a["id"] * 78.233) * 43758.5453) % 1
        # columnas (u) y filas (v) del damero, de tamaño flexible; la columna 0 y la fila 0 enmarcan la plaza
        Wc = {bk: (MANZANA if bk == 0 else 44.0 + 28.0 * h01(bk + 0.3)) for bk in range(-ENSANCHE, ENSANCHE + 1)}
        Hf = {bm: (MANZANA if bm == 0 else 44.0 + 28.0 * h01(bm + 7.7)) for bm in range(-ENSANCHE, ENSANCHE)}
        uc = {0: 0.0}
        for bk in range(1, ENSANCHE + 1):
            uc[bk] = uc[bk - 1] + Wc[bk - 1] / 2 + CALLE + Wc[bk] / 2
            uc[-bk] = uc[-bk + 1] - Wc[-bk + 1] / 2 - CALLE - Wc[-bk] / 2
        vlo, vhi = {0: CALLE / 2}, {0: CALLE / 2 + Hf[0]}
        for bm in range(1, ENSANCHE):
            vlo[bm] = vhi[bm - 1] + CALLE
            vhi[bm] = vlo[bm] + Hf[bm]
        for bm in range(-1, -ENSANCHE - 1, -1):
            vhi[bm] = (vlo[bm + 1] - CALLE) if bm < -1 else -CALLE / 2
            vlo[bm] = vhi[bm] - Hf[bm]
        P_ = lambda u, v: (ox + u * ux + v * vx, oy + u * uy + v * vy)
        L = []           # (x, y, fx, fy, bk, bm, lado, q, tipo, prof, calle, costo)
        calles = []      # {"pts": [(x, y), ...] m, "ancho", "tipo", "bloques": {...}}
        enplano = lambda u, v: self._pend_en(*P_(u, v)) < 0.12
        manzanas = {}
        for bk in range(-ENSANCHE, ENSANCHE + 1):
            for bm in range(-ENSANCHE, ENSANCHE):
                u0, u1 = uc[bk] - Wc[bk] / 2, uc[bk] + Wc[bk] / 2
                v0, v1 = vlo[bm], vhi[bm]
                anillo = max(abs(bk), abs(bm + 0.5) - 0.5)
                if anillo > NUCLEO and not enplano((u0 + u1) / 2, (v0 + v1) / 2):
                    continue                                       # en la ladera el damero no sigue
                manzanas[(bk, bm)] = (u0, u1, v0, v1)
        # el damero no salta el agua ancha ni los barrancos: solo quedan las manzanas del lado de la plaza
        FB = self._campo_borde(ox, oy)
        Fen = lambda xs, ys: self._borde_en(FB, xs, ys, "F")
        manzanas = self._manzanas_de_este_lado(FB, manzanas, P_, *P_(0.0, PASO / 2))
        for (bk, bm), (u0, u1, v0, v1) in manzanas.items():
            if (bk, bm) == (0, 0):
                continue
            W, H = u1 - u0, v1 - v0
            dman = math.hypot((u0 + u1) / 2, (v0 + v1) / 2 - PASO / 2)
            nu, nv = int(W // FRENTE), max(1, int((H - 2 * ESQUINA) // FRENTE))
            for q in range(nu):
                du = u0 + (q + 0.5) * W / nu
                for lado, vv, fv in ((0, v0 + FONDO, -1), (1, v1 - FONDO, 1)):
                    L.append((du, vv, 0, fv, bk, bm, lado, q, 0, min(24.0, H / 2 - 0.5), -1, dman))
            for q in range(nv):
                dv = v0 + ESQUINA + (q + 0.5) * (H - 2 * ESQUINA) / nv
                for lado, uu, fu in ((2, u0 + FONDO, -1), (3, u1 - FONDO, 1)):
                    L.append((uu, dv, fu, 0, bk, bm, lado, q, 0, min(24.0, W / 2 - 0.5), -1, dman))
        # calles del damero: los cuatro lados de cada manzana, por el eje de la calle (sin repetir)
        vistas = {}
        for (bk, bm), (u0, u1, v0, v1) in manzanas.items():
            h_ = CALLE / 2
            for key, (a0, b0, a1, b1) in ((("h", round(v0 - h_, 1), round(u0, 1)), (u0 - h_, v0 - h_, u1 + h_, v0 - h_)),
                                         (("h", round(v1 + h_, 1), round(u0, 1)), (u0 - h_, v1 + h_, u1 + h_, v1 + h_)),
                                         (("v", round(u0 - h_, 1), round(v0, 1)), (u0 - h_, v0 - h_, u0 - h_, v1 + h_)),
                                         (("v", round(u1 + h_, 1), round(v0, 1)), (u1 + h_, v0 - h_, u1 + h_, v1 + h_))):
                if key not in vistas:
                    vistas[key] = len(calles)
                    eje = ("h", b0, a0, a1) if key[0] == "h" else ("v", a0, b0, b1)
                    calles.append({"pts": [P_(a0, b0), P_(a1, b1)], "ancho": CALLE, "tipo": "damero", "bloques": set(),
                                   "eje": eje})
                calles[vistas[key]]["bloques"].add((bk, bm))
        # cada calle del damero llega hasta la calle de la orilla (no entra al agua ni baja el barranco); solo cruza una
        # quebrada angosta, con su puentecito
        calles = self._recortar_damero(FB, calles, P_)
        nucleo_uv = (min(m[0] for m in manzanas.values()) - CALLE, max(m[1] for m in manzanas.values()) + CALLE,
                     min(m[2] for m in manzanas.values()) - CALLE, max(m[3] for m in manzanas.values()) + CALLE)
        def en_damero(x, y, solo_nucleo=False):
            u = (x - ox) * ux + (y - oy) * uy
            v = (x - ox) * vx + (y - oy) * vy
            for (bk, bm), (u0, u1, v0, v1) in manzanas.items():
                if solo_nucleo and max(abs(bk), abs(bm + 0.5) - 0.5) > NUCLEO:
                    continue
                if u0 - CALLE - 4 <= u <= u1 + CALLE + 4 and v0 - CALLE - 4 <= v <= v1 + CALLE + 4:
                    return True
            return False
        # 2. calle real: lotes a lado y lado de las vías que salen del pueblo
        for t in getattr(self, "trazados", {}).values():
            xy = t.get("xy")
            if not xy or t.get("fallo") or len(xy) < 2:
                continue
            semi = float((t.get("via") or {}).get("ancho_m", 5.0)) / 2
            P = np.asarray(xy, float) * 1000
            if np.hypot(P[:, 0] - ox, P[:, 1] - oy).min() > R_CASCO:
                continue
            for x, y, tx, ty in self._remuestrear(P, FRENTE):
                d0 = math.hypot(x - ox, y - oy)
                if d0 > R_CASCO or en_damero(x, y, solo_nucleo=True):
                    continue
                nx_, ny_ = -ty, tx
                for sd in (-1, 1):
                    off = semi + 1.0 + FONDO
                    L.append((x + nx_ * sd * off, y + ny_ * sd * off, -nx_ * sd, -ny_ * sd, 99, 99, 9, 0, 1, 18.0, -2, d0 + 10))
        # 3. barrios de ladera
        lad = self._calles_de_ladera(a, ox, oy, en_damero)
        for pts in lad:
            ci = len(calles)
            calles.append({"pts": pts, "ancho": CALLE_LADERA, "tipo": "ladera", "bloques": set()})
            P = np.asarray(pts, float)
            for x, y, tx, ty in self._remuestrear(P, FRENTE):
                nx_, ny_ = -ty, tx
                d0 = math.hypot(x - ox, y - oy)
                for sd in (-1, 1):
                    off = CALLE_LADERA / 2 + FONDO
                    L.append((x + nx_ * sd * off, y + ny_ * sd * off, -nx_ * sd, -ny_ * sd, 99, 99, 9, 0, 2, 16.0, ci, d0 - 10))
        for pts, origen in self._callejones(lad, calles):
            calles.append({"pts": pts, "ancho": CALLEJON, "tipo": "callejon", "bloques": set(), "de": origen})
        # 4. la calle de la orilla: sigue el río (o el borde del barranco) donde este corta el damero, con casas del
        #    lado de tierra mirando al agua
        for pts in self._calles_de_orilla(FB, ox, oy, manzanas, P_, ux, uy, vx, vy, calles):
            ci = len(calles)
            calles.append({"pts": pts, "ancho": CALLE_ORILLA, "tipo": "orilla", "bloques": set()})
            for x, y, tx, ty in self._remuestrear(np.asarray(pts, float), FRENTE):
                nx_, ny_ = -ty, tx
                sd = 1.0 if Fen([x + nx_ * 10], [y + ny_ * 10])[0] >= Fen([x - nx_ * 10], [y - ny_ * 10])[0] else -1.0
                off = CALLE_ORILLA / 2 + FONDO
                L.append((x + nx_ * sd * off, y + ny_ * sd * off, -nx_ * sd, -ny_ * sd, 99, 99, 9, 0, 2, 16.0, ci,
                          math.hypot(x - ox, y - oy) + 40))             # después del damero de su misma distancia
        # cada calle del damero que llega a la calle de la orilla empalma con ella en un cruce de verdad
        self._empalmar_orilla(calles)
        A = np.array(L, float)
        # (u, v) locales de los lotes del damero -> mapa; los demás ya vienen en metros del mapa
        dam = A[:, 8] == 0
        x = np.where(dam, ox + A[:, 0] * ux + A[:, 1] * vx, A[:, 0])
        y = np.where(dam, oy + A[:, 0] * uy + A[:, 1] * vy, A[:, 1])
        fx = np.where(dam, A[:, 2] * ux + A[:, 3] * vx, A[:, 2])
        fy = np.where(dam, A[:, 2] * uy + A[:, 3] * vy, A[:, 3])
        # se descartan los lotes que caen sobre otra calle o encima de un lote mejor, y los del damero cuya calle quedó
        # entre la calle de la orilla y el agua (esa calle no existe)
        keep = self._depurar_lotes(x, y, fx, fy, A[:, 10].astype(int), A[:, 11], calles)
        keep &= ~(dam & (Fen(x + fx * (FONDO + CALLE / 2), y + fy * (FONDO + CALLE / 2)) < D_ORILLA - 0.5))
        A, x, y, fx, fy = A[keep], x[keep], y[keep], fx[keep], fy[keep]
        dentro = (x >= 0) & (y >= 0) & (x < self.nx * self.dx) & (y < self.ny * self.dx)
        celda = np.where(dentro, (np.clip(y // self.dx, 0, self.ny - 1) * self.nx + np.clip(x // self.dx, 0, self.nx - 1)), -1).astype(np.int64)
        # orden: el damero manzana por manzana desde la plaza (las del primer anillo llenas), luego el resto por costo
        jit = np.array([h01(b * 3.1 + m * 1.7) for b, m in zip(A[:, 4], A[:, 5])])
        # (el segundo anillo del damero compite con la calle real; el ensanche llega después)
        anillo = np.maximum(np.abs(A[:, 4]), np.abs(A[:, 5] + 0.5) - 0.5)
        extra = np.where(anillo <= 1, 0.0, np.where(anillo <= NUCLEO, 60.0, 150.0))
        costo = np.where(A[:, 8] == 0, np.round(A[:, 11] / PASO + 0.35 * jit, 1) * PASO + 0.05 * np.hypot(x - ox, y - oy) + extra, A[:, 11])
        orden = np.argsort(costo, kind="stable")
        orden = orden[np.hypot(x - ox, y - oy)[orden] <= R_CASCO]
        pl = {"aid": a["id"], "ox": ox, "oy": oy, "ang": ang, "con_via": con_via, "x": x, "y": y, "fx": fx, "fy": fy,
              "bk": A[:, 4].astype(int), "bm": A[:, 5].astype(int), "lado": A[:, 6].astype(int), "q": A[:, 7].astype(int),
              "tipo": A[:, 8].astype(int), "prof": A[:, 9].astype(np.float32), "calle": A[:, 10].astype(int),
              "celda": celda, "orden": orden, "res": np.zeros(len(A), bool), "edif": {}, "calles": [],
              "calles_def": calles, "ver_vias": -2, "v": PLAN_V, "manzanas": manzanas}
        self._recortar_patios(pl)
        usados = set()
        for g, sitio0 in EDIFICIOS.items():
            # su sitio, o el primero de los alternos donde todo el edificio queda en tierra firme y sin mucha pendiente
            # (si ninguno sirve: sin mirar la pendiente; y si tampoco, su sitio de siempre)
            for pend_max in (0.5, 9.0, None):
                for (bk, bm), lado, nlot in ([sitio0] + SITIOS_EDIF if pend_max is not None else [sitio0]):
                    if ((bk, bm), lado) in usados:
                        continue
                    lados = np.nonzero((pl["bk"] == bk) & (pl["bm"] == bm) & (pl["lado"] == lado) & (pl["tipo"] == 0))[0]
                    if not len(lados):
                        continue
                    lados = lados[np.argsort(pl["q"][lados])]
                    m0 = max(0, len(lados) // 2 - nlot // 2)
                    sel = lados[m0:m0 + nlot]
                    if pend_max is None or self._huella_vale(x[sel], y[sel], fx[sel[0]], fy[sel[0]], FONDO_EDIF.get(g, 12.0), pend_max):
                        usados.add(((bk, bm), lado))
                        pl["res"][sel] = True
                        pl["edif"][g] = (float(x[sel].mean()), float(y[sel].mean()), float(fx[sel[0]]), float(fy[sel[0]]))
                        break
                if g in pl["edif"]:
                    break
        self._lotes_vs_vias(pl)
        return pl

    def _orilla_vis(self):
        """Distancia [m] de cada celda a la orilla del agua que se ve (lagos, mar y cauces de ANCHO_VISIBLE o más, con
        su ancho real: un río de 100 m guardado en una celda ocupa 50 m a cada lado de su eje), negativa adentro, y el
        ancho de esa agua [m] (un lago o el mar cuentan como 40 m). Los hilos de agua no cuentan. En caché."""
        clave = (id(self), self.ny, self.nx, int(np.asarray(self.agua).sum()))
        g = _CACHE4.get("ov")
        if g is not None and g[0] == clave:
            return g[1], g[2]
        from scipy.ndimage import distance_transform_edt
        agua = np.asarray(self.agua, bool)
        lago = np.asarray(getattr(self, "lago", np.zeros(agua.shape, bool)), bool)
        rio = (np.asarray(self.strahler) > 0) & ~lago
        ancho = np.asarray(getattr(self, "ancho_rio", np.zeros(agua.shape)), np.float32)
        vis = agua & (~rio | (ancho >= ANCHO_VISIBLE))
        dov, W = np.full(agua.shape, 1e4, np.float32), np.zeros(agua.shape, np.float32)
        if vis.any():
            # por clases de ancho: la orilla de un río ancho no la tapa un cauce angosto que pasa más cerca de su eje
            semi = np.where(rio, np.maximum(ancho / 2, 1.5), self.dx / 2)
            Wc = np.where(rio, ancho, 40.0)
            clases = [vis & ~rio] + [vis & rio & (ancho >= lo) & (ancho < hi) for lo, hi in
                                     ((0, 10), (10, 30), (30, 60), (60, 1e9))]
            for m in clases:
                if not m.any():
                    continue
                d, (ii, jj) = distance_transform_edt(~m, return_indices=True)
                dc = (d * self.dx - semi[ii, jj]).astype(np.float32)
                mejor = dc < dov
                dov = np.where(mejor, dc, dov)
                W = np.where(mejor, Wc[ii, jj], W).astype(np.float32)
        _CACHE4["ov"] = (clave, dov, W)
        return dov, W

    def _moja(self, xs, ys, margen=0.5):
        """¿Los puntos (xs, ys) [m] caen sobre agua que se ve (a menos de 'margen' m adentro de su orilla)?"""
        dov, _ = self._orilla_vis()
        xs, ys = np.asarray(xs, float), np.asarray(ys, float)
        ii = np.clip((ys // self.dx).astype(int), 0, self.ny - 1)
        jj = np.clip((xs // self.dx).astype(int), 0, self.nx - 1)
        return dov[ii, jj] < margen

    def _campo_borde(self, ox, oy):
        """Alrededor del pueblo: F, la distancia [m] a la orilla del agua que se ve o al borde de un barranco
        (pendiente de más de PEND_BARRANCO), suavizada; y G, lo mismo pero solo con el agua que no se vadea (lagos, mar
        y ríos anchos) y los barrancos: lo que el damero no salta."""
        from scipy.ndimage import distance_transform_edt, gaussian_filter
        r = int((R_CASCO + 150) // self.dx)
        ci, cj = int(oy // self.dx), int(ox // self.dx)
        i0, i1, j0, j1 = max(0, ci - r), min(self.ny, ci + r + 1), max(0, cj - r), min(self.nx, cj + r + 1)
        win = (slice(i0, i1), slice(j0, j1))
        do = self._orilla_vis()[0][win].astype(np.float64)
        barr = np.asarray(self.pend, np.float32)[win] > PEND_BARRANCO
        db = distance_transform_edt(~barr) * self.dx - self.dx / 2 if barr.any() else np.full(barr.shape, 1e4)
        ancha = self._agua_ancha()[win] if hasattr(self, "_agua_ancha") else np.asarray(self.agua, bool)[win]
        if ancha.any():
            semi = np.maximum(self.dx / 2, np.asarray(getattr(self, "ancho_rio", np.zeros(self.agua.shape)), np.float32)[win] / 2)
            d_, (ii, jj) = distance_transform_edt(~ancha, return_indices=True)
            dg = d_ * self.dx - semi[ii, jj]
        else:
            dg = np.full(ancha.shape, 1e4)
        F = gaussian_filter(np.minimum(do, db), 1.0)
        G = np.minimum(dg, db)
        return {"F": F, "G": G, "i0": i0, "j0": j0}

    def _borde_en(self, FB, xs, ys, cual="F"):
        """F o G del campo del borde en los puntos (xs, ys) [m] (interpolado; fuera de la ventana, el valor del borde)."""
        from scipy.ndimage import map_coordinates
        xs, ys = np.atleast_1d(np.asarray(xs, float)), np.atleast_1d(np.asarray(ys, float))
        fi = ys / self.dx - 0.5 - FB["i0"]
        fj = xs / self.dx - 0.5 - FB["j0"]
        v = map_coordinates(FB[cual], np.vstack([fi, fj]), order=1, mode="nearest")
        fuera = (xs < 0) | (ys < 0) | (xs >= self.nx * self.dx) | (ys >= self.ny * self.dx)
        return np.where(fuera, -1.0, v)

    def _manzanas_de_este_lado(self, FB, manzanas, P_, px, py):
        """Las manzanas que quedan del mismo lado que la plaza (px, py): la tierra a D_ORILLA o más del agua ancha y de
        los barrancos, unida a la plaza. Una manzana se queda si al menos un cuarto de ella cae en esa tierra."""
        from scipy.ndimage import label
        firme = FB["G"] >= D_ORILLA
        lab, n = label(firme)
        if n == 0:
            return manzanas
        i = int(np.clip(py // self.dx - FB["i0"], 0, lab.shape[0] - 1))
        j = int(np.clip(px // self.dx - FB["j0"], 0, lab.shape[1] - 1))
        k = lab[i, j]
        if k == 0:                                         # la plaza misma en la franja: la tierra firme más cercana
            from scipy.ndimage import distance_transform_edt
            _, (ii, jj) = distance_transform_edt(lab == 0, return_indices=True)
            k = lab[ii[i, j], jj[i, j]]
        mio = lab == k
        out = {}
        for key, (u0, u1, v0, v1) in manzanas.items():
            if key == (0, 0):
                out[key] = (u0, u1, v0, v1)
                continue
            U, V = np.meshgrid(np.linspace(u0, u1, 7), np.linspace(v0, v1, 7))
            xs, ys = P_(U.ravel(), V.ravel())
            ii = ((ys // self.dx) - FB["i0"]).astype(int)
            jj = ((xs // self.dx) - FB["j0"]).astype(int)
            ok = (ii >= 0) & (jj >= 0) & (ii < mio.shape[0]) & (jj < mio.shape[1])
            dentro = np.zeros(len(xs), bool)
            dentro[ok] = mio[ii[ok], jj[ok]]
            if dentro.mean() >= 0.25:
                out[key] = (u0, u1, v0, v1)
        return out

    def _recortar_damero(self, FB, calles, P_):
        """Corta cada línea del damero donde entra en la franja de la orilla (a menos de D_ORILLA del agua o del borde
        de un barranco): la calle termina en la calle de la orilla. Si el tramo mojado es una quebrada que se cruza
        (tierra a los dos lados, agua de PUENTE_CALLE_MAX o menos, sin barranco), la calle sigue con su puentecito."""
        lineas = {}
        for ci, c in enumerate(calles):
            o, cc, a, b = c["eje"]
            lineas.setdefault((o, round(cc, 1)), []).append(ci)
        cortes = {}
        for (o, cc), cis in lineas.items():
            lo = min(min(calles[ci]["eje"][2:]) for ci in cis)
            hi = max(max(calles[ci]["eje"][2:]) for ci in cis)
            ss = np.arange(lo, hi + 0.01, 2.0)
            if len(ss) < 2:
                continue
            uu, vv = (ss, np.full(len(ss), cc)) if o == "h" else (np.full(len(ss), cc), ss)
            xs, ys = P_(uu, vv)
            f = self._borde_en(FB, xs, ys, "F")
            dentro = (xs >= 0) & (ys >= 0) & (xs < self.nx * self.dx) & (ys < self.ny * self.dx)
            ii = np.clip((ys // self.dx).astype(int), 0, self.ny - 1)
            jj = np.clip((xs // self.dx).astype(int), 0, self.nx - 1)
            moj = self._moja(xs, ys) & dentro
            barr = (np.asarray(self.pend)[ii, jj] > PEND_BARRANCO) & dentro
            malo = (f < D_ORILLA) | ~dentro | self._moja(xs, ys, 2.0)
            cl = []
            q = 0
            while q < len(ss):
                if not malo[q]:
                    q += 1
                    continue
                q1 = q
                while q1 + 1 < len(ss) and malo[q1 + 1]:
                    q1 += 1
                tramo = slice(q, q1 + 1)
                cruce = (q > 0 and q1 < len(ss) - 1 and moj[tramo].any() and not barr[tramo].any() and dentro[tramo].all()
                         and moj[tramo].sum() * 2.0 <= PUENTE_CALLE_MAX
                         and (q1 - q + 1) * 2.0 <= PUENTE_CALLE_MAX + 2 * D_ORILLA + 12)
                if not cruce:
                    cl.append((ss[q] - 1.0, ss[q1] + 1.0))
                q = q1 + 1
            cortes[(o, cc)] = cl
        out = []
        for c in calles:
            o, cc, a, b = c["eje"]
            a, b = min(a, b), max(a, b)
            piezas = [(a, b)]
            for x0c, x1c in cortes.get((o, round(cc, 1)), []):
                piezas = [p for (x0, x1) in piezas for p in ((x0, min(x1, x0c)), (max(x0, x1c), x1)) if p[1] - p[0] >= 6.0]
            for x0, x1 in piezas:
                pts = [P_(x0, cc), P_(x1, cc)] if o == "h" else [P_(cc, x0), P_(cc, x1)]
                out.append({"pts": [(float(p[0]), float(p[1])) for p in pts], "ancho": CALLE, "tipo": "damero",
                            "bloques": set(c["bloques"]), "eje": (o, cc, x0, x1)})
        return out

    def _calles_de_orilla(self, FB, ox, oy, manzanas, P_, ux, uy, vx, vy, calles=()):
        """La calle de la orilla: la curva a D_ORILLA del agua (o del borde del barranco), solo donde corta el damero
        (a menos de 25 m de una manzana) y dentro del casco, en tramos de 40 m o más, suavizada y cada 6 m. Donde ya
        corre una calle del damero o una vía paralela a menos de 22 m (ella misma hace de calle de la orilla), no va:
        entre las dos no cabría una manzana."""
        import contourpy
        F = FB["F"]
        if F.min() >= D_ORILLA or not manzanas:
            return []
        gen = contourpy.contour_generator(z=F, line_type="Separate")
        rect = np.array(list(manzanas.values()), float)        # u0 u1 v0 v1
        par = [[c["pts"][0][0], c["pts"][0][1], c["pts"][-1][0], c["pts"][-1][1]] for c in calles if c["tipo"] == "damero"]
        sv = getattr(self, "_segs_via", np.zeros((0, 5)))
        if len(sv):
            par += [list(q[:4]) for q in np.asarray(sv) if math.hypot((q[0] + q[2]) / 2 - ox, (q[1] + q[3]) / 2 - oy) < R_CASCO + 60]
        paral = np.asarray(par, float).reshape(-1, 4)

        def cerca_damero(Q):
            u = (Q[:, 0] - ox) * ux + (Q[:, 1] - oy) * uy
            v = (Q[:, 0] - ox) * vx + (Q[:, 1] - oy) * vy
            m = 25.0
            return ((u[:, None] >= rect[None, :, 0] - m) & (u[:, None] <= rect[None, :, 1] + m)
                    & (v[:, None] >= rect[None, :, 2] - m) & (v[:, None] <= rect[None, :, 3] + m)).any(axis=1)
        out = []
        for ln in gen.lines(D_ORILLA):
            P = np.column_stack([(ln[:, 0] + FB["j0"] + 0.5) * self.dx, (ln[:, 1] + FB["i0"] + 0.5) * self.dx])
            if len(P) < 3:
                continue
            pts = self._remuestrear(P, 3.0)
            if len(pts) < 3:
                continue
            Q = np.array([(p[0], p[1]) for p in pts])
            ok = (np.hypot(Q[:, 0] - ox, Q[:, 1] - oy) < R_CASCO) & cerca_damero(Q)
            ok &= (Q[:, 0] > 2) & (Q[:, 1] > 2) & (Q[:, 0] < self.nx * self.dx - 2) & (Q[:, 1] < self.ny * self.dx - 2)
            # nunca sobre el agua, y solo donde del lado de tierra caben casas (no en la franja angosta entre dos ríos)
            ii = np.clip((Q[:, 1] // self.dx).astype(int), 0, self.ny - 1)
            jj = np.clip((Q[:, 0] // self.dx).astype(int), 0, self.nx - 1)
            ok &= ~self._moja(Q[:, 0], Q[:, 1], 1.0)
            T = np.gradient(Q, axis=0)
            T /= np.maximum(np.hypot(T[:, 0], T[:, 1]), 1e-9)[:, None]
            Nn = np.column_stack([-T[:, 1], T[:, 0]])
            fa = self._borde_en(FB, Q[:, 0] + Nn[:, 0] * 16, Q[:, 1] + Nn[:, 1] * 16, "F")
            fb = self._borde_en(FB, Q[:, 0] - Nn[:, 0] * 16, Q[:, 1] - Nn[:, 1] * 16, "F")
            ok &= np.maximum(fa, fb) >= D_ORILLA + 12
            if len(paral):
                x0, y0, x1, y1 = paral[:, 0][None], paral[:, 1][None], paral[:, 2][None], paral[:, 3][None]
                dx_, dy_ = x1 - x0, y1 - y0
                L2 = np.maximum(dx_ * dx_ + dy_ * dy_, 1e-9)
                t_ = np.clip(((Q[:, 0:1] - x0) * dx_ + (Q[:, 1:2] - y0) * dy_) / L2, 0, 1)
                dd = np.hypot(Q[:, 0:1] - x0 - t_ * dx_, Q[:, 1:2] - y0 - t_ * dy_)
                cos = np.abs(T[:, 0:1] * dx_ + T[:, 1:2] * dy_) / np.sqrt(L2)
                ok &= ~((dd < 22.0) & (cos > 0.85)).any(axis=1)
            # la calle sigue de corrido: un hueco en seco de menos de 45 m entre dos tramos se rellena
            seco_ok = ~self._moja(Q[:, 0], Q[:, 1], 1.0) & (np.hypot(Q[:, 0] - ox, Q[:, 1] - oy) < R_CASCO)
            k = 0
            while k < len(ok):
                if ok[k]:
                    k += 1
                    continue
                k1 = k
                while k1 < len(ok) and not ok[k1]:
                    k1 += 1
                if 0 < k and k1 < len(ok) and (k1 - k) * 3.0 < 45 and seco_ok[k:k1].all():
                    ok[k:k1] = True
                k = k1
            k = 0
            while k < len(ok):
                if not ok[k]:
                    k += 1
                    continue
                k1 = k
                while k1 < len(ok) and ok[k1]:
                    k1 += 1
                if (k1 - k) * 3.0 >= 40:
                    R = Q[k:k1]
                    for _ in range(3):                         # suavizado
                        R = np.vstack([R[0], (R[:-2] + 2 * R[1:-1] + R[2:]) / 4, R[-1]])
                    S = self._remuestrear(R, 6.0)
                    pts_ = [(float(R[0][0]), float(R[0][1]))] + [(p[0], p[1]) for p in S[1:]] + [(float(R[-1][0]), float(R[-1][1]))]
                    out.append(pts_)
                k = k1
        return out

    def _empalmar_orilla(self, calles, tol=12.0):
        """Las calles del damero terminan en la franja de la orilla, a unos metros de la calle de la orilla: cada punta a
        menos de 'tol' m de ella se lleva al punto más cercano de esa calle, y ahí la calle de la orilla gana un vértice.
        Así las dos comparten el punto (un cruce en T, con su esquina, sus andenes cortados y su cebra)."""
        ori = [c for c in calles if c["tipo"] == "orilla" and len(c["pts"]) >= 2]
        if not ori:
            return
        for c in calles:
            if c["tipo"] != "damero" or len(c["pts"]) < 2:
                continue
            for e in (0, -1):
                x, y = c["pts"][e]
                ox_, oy_ = c["pts"][1 if e == 0 else -2]            # el otro extremo: la calle no puede quedar al revés
                mejor = None
                for co in ori:
                    P = np.asarray(co["pts"], float)
                    A, B = P[:-1], P[1:]
                    d = B - A
                    L2 = np.maximum((d * d).sum(1), 1e-9)
                    t = np.clip(((x - A[:, 0]) * d[:, 0] + (y - A[:, 1]) * d[:, 1]) / L2, 0, 1)
                    Q = A + d * t[:, None]
                    dd = np.hypot(Q[:, 0] - x, Q[:, 1] - y)
                    k = int(np.argmin(dd))
                    if dd[k] < tol and (mejor is None or dd[k] < mejor[0]):
                        mejor = (float(dd[k]), co, k, float(t[k]), (float(Q[k, 0]), float(Q[k, 1])))
                if mejor is None:
                    continue
                _, co, k, t, q = mejor
                pts = co["pts"]
                if t * math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) < 1.0:
                    q = tuple(pts[k])                               # cae sobre un vértice: se usa ese
                elif (1 - t) * math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]) < 1.0:
                    q = tuple(pts[k + 1])
                else:
                    pts.insert(k + 1, q)
                if math.hypot(q[0] - ox_, q[1] - oy_) < 6.0:
                    continue
                c["pts"][e] = (float(q[0]), float(q[1]))

    def _sitio_plaza(self, ox, oy, ang):
        """La plaza (la manzana junto a la calle real) en tierra firme y no muy empinada: se corre a lo largo de la calle
        real hasta 80 m, o pasa al otro lado de ella, hasta que toda la manzana (y 6 m alrededor) quede lejos del agua
        y con pendiente media de menos de 20 %."""
        def vale(ox_, oy_, ang_):
            ux, uy = math.cos(ang_), math.sin(ang_)
            vx, vy = -uy, ux
            pend = []
            for u in np.arange(-MANZANA / 2 - 6, MANZANA / 2 + 6.1, 5.0):
                for v in np.arange(CALLE / 2 - 2, CALLE / 2 + MANZANA + 6.1, 5.0):
                    x, y = ox_ + u * ux + v * vx, oy_ + u * uy + v * vy
                    if not (0 <= x < self.nx * self.dx and 0 <= y < self.ny * self.dx):
                        return False
                    i, j = int(y // self.dx), int(x // self.dx)
                    if self._orilla(i, j) < 6 or self.agua[i, j]:
                        return False
                    # ninguna vía atraviesa la plaza (la calle real va por su borde)
                    if CALLE / 2 + 1 <= v <= CALLE / 2 + MANZANA - 1 and abs(u) <= MANZANA / 2 - 1 and self._dvia([x], [y])[0] < 0.5:
                        return False
                    pend.append(self.pend[i, j])
            return float(np.mean(pend)) < 0.2
        for giro in (0.0, math.pi):
            for corre in (0, 15, -15, 30, -30, 45, -45, 60, -60, 80, -80, 110, -110, 140, -140):
                a_ = ang + giro
                x_, y_ = ox + corre * math.cos(ang), oy + corre * math.sin(ang)
                if vale(x_, y_, a_):
                    return x_, y_, a_
        # sin sitio bueno: al menos que ninguna vía la atraviese (aunque quede empinada o cerca del agua)
        def sin_via(ox_, oy_, ang_):
            ux, uy = math.cos(ang_), math.sin(ang_)
            vx, vy = -uy, ux
            U, V = np.meshgrid(np.arange(-MANZANA / 2 + 1, MANZANA / 2 - 0.9, 5.0), np.arange(CALLE / 2 + 1, CALLE / 2 + MANZANA - 0.9, 5.0))
            xs, ys = ox_ + U.ravel() * ux + V.ravel() * vx, oy_ + U.ravel() * uy + V.ravel() * vy
            dentro = (xs >= 0) & (ys >= 0) & (xs < self.nx * self.dx) & (ys < self.ny * self.dx)
            return dentro.all() and not (self._dvia(xs, ys) < 0.5).any() and not self.agua[(ys // self.dx).astype(int), (xs // self.dx).astype(int)].any()
        for giro in (0.0, math.pi):
            for corre in (0, 15, -15, 30, -30, 45, -45, 60, -60, 80, -80, 110, -110, 140, -140):
                a_ = ang + giro
                x_, y_ = ox + corre * math.cos(ang), oy + corre * math.sin(ang)
                if sin_via(x_, y_, a_):
                    return x_, y_, a_
        return ox, oy, ang

    def _pend_en(self, x, y):
        if not (0 <= x < self.nx * self.dx and 0 <= y < self.ny * self.dx):
            return 9.0
        return float(self.pend[int(y // self.dx), int(x // self.dx)])

    @staticmethod
    def _remuestrear(P, paso):
        """Puntos cada 'paso' m a lo largo de la polilínea P (n, 2) [m] con su tangente unitaria: (x, y, tx, ty)."""
        out = []
        d = np.hypot(*np.diff(P, axis=0).T)
        s_ = np.r_[0, np.cumsum(d)]
        for sv in np.arange(paso / 2, s_[-1], paso):
            k = int(np.clip(np.searchsorted(s_, sv) - 1, 0, len(d) - 1))
            if d[k] < 1e-6:
                continue
            t = (sv - s_[k]) / d[k]
            p = P[k] + (P[k + 1] - P[k]) * t
            tg = (P[k + 1] - P[k]) / d[k]
            out.append((float(p[0]), float(p[1]), float(tg[0]), float(tg[1])))
        return out

    def _calles_de_ladera(self, a, ox, oy, en_damero):
        """Calles que siguen las curvas de nivel donde el terreno alrededor del pueblo es empinado (12-80 %), separadas
        unos 46 m (dos fondos de lote y la calle), fuera del damero, del agua y de las vías."""
        import contourpy
        from scipy.ndimage import gaussian_filter
        r = int((R_CASCO + 40) // self.dx)
        ci, cj = int(oy // self.dx), int(ox // self.dx)
        i0, i1, j0, j1 = max(0, ci - r), min(self.ny, ci + r + 1), max(0, cj - r), min(self.nx, cj + r + 1)
        if i1 - i0 < 8 or j1 - j0 < 8:
            return []
        zs = gaussian_filter(self.z[i0:i1, j0:j1].astype(np.float64), max(1.0, 25.0 / self.dx))
        gy, gx = np.gradient(zs, self.dx)
        pend = np.hypot(gx, gy)
        yy, xx = np.mgrid[i0:i1, j0:j1]
        dist = np.hypot((xx + 0.5) * self.dx - ox, (yy + 0.5) * self.dx - oy)
        zona = (dist < R_CASCO) & (self.dist_agua[i0:i1, j0:j1] > 12)
        if zona.sum() < 20:
            return []
        s_m = float(np.median(pend[zona]))
        if s_m < 0.10:
            return []                                              # terreno plano: crece el damero
        dz = max(1.0, s_m * 46.0)
        niveles = np.arange(np.floor(zs[zona].min() / dz) * dz, zs[zona].max(), dz)
        gen = contourpy.contour_generator(z=zs, line_type="Separate")
        segs_via = getattr(self, "_segs_via", np.zeros((0, 5)))
        out = []
        for lv in niveles:
            for ln in gen.lines(lv):
                P = np.column_stack([(ln[:, 0] + j0 + 0.5) * self.dx, (ln[:, 1] + i0 + 0.5) * self.dx])
                if len(P) < 3:
                    continue
                pts = self._remuestrear(P, 4.0)
                if not pts:
                    continue
                Q = np.array([(p[0], p[1]) for p in pts])
                jj = np.clip(((Q[:, 0] // self.dx) - j0).astype(int), 0, j1 - j0 - 1)
                ii = np.clip(((Q[:, 1] // self.dx) - i0).astype(int), 0, i1 - i0 - 1)
                ok = (np.hypot(Q[:, 0] - ox, Q[:, 1] - oy) < R_CASCO) & (pend[ii, jj] >= 0.10) & (pend[ii, jj] < 0.8)
                ok &= self.dist_agua[ii + i0, jj + j0] > 12
                ok &= np.array([not en_damero(px, py) for px, py in Q])
                if len(segs_via):
                    ok &= _dist_segs(Q[:, 0], Q[:, 1], segs_via) > CALLE_LADERA / 2 + 10
                # tramos seguidos de al menos 40 m
                k = 0
                while k < len(ok):
                    if not ok[k]:
                        k += 1
                        continue
                    k1 = k
                    while k1 < len(ok) and ok[k1]:
                        k1 += 1
                    if (k1 - k) * 4.0 >= 40:
                        R = Q[k:k1]
                        if len(R) >= 3:                                # suavizado
                            R = np.vstack([R[0], (R[:-2] + R[1:-1] + R[2:]) / 3, R[-1]])
                        out.append([(float(p[0]), float(p[1])) for p in R[::2]] + ([(float(R[-1][0]), float(R[-1][1]))] if len(R) % 2 == 0 else []))
                    k = k1
        return out

    def _callejones(self, lad, calles):
        """Cada ~80 m de una calle de ladera baja un callejón (en la dirección de la pendiente) hasta otra calle."""
        if not lad:
            return []
        segs = []
        for c in calles:
            P = np.asarray(c["pts"], float)
            for p0, p1 in zip(P[:-1], P[1:]):
                segs.append([p0[0], p0[1], p1[0], p1[1], 0.0])
        segs = np.asarray(segs, float)
        out = []
        for idx, pts in enumerate(lad):
            P = np.asarray(pts, float)
            for x, y, tx, ty in self._remuestrear(P, 80.0):
                for sd in (-1, 1):
                    cx, cy = x, y
                    z0 = self._z_en(cx, cy)
                    camino = [(cx, cy)]
                    nx_, ny_ = -ty * sd, tx * sd
                    if self._z_en(cx + nx_ * 6, cy + ny_ * 6) > z0:          # solo hacia abajo
                        continue
                    llego = False
                    for _ in range(18):
                        cx, cy = cx + nx_ * 4, cy + ny_ * 4
                        if self._pend_en(cx, cy) > 0.9 or not (0 <= cx < self.nx * self.dx and 0 <= cy < self.ny * self.dx):
                            break
                        if self.dist_agua[int(cy // self.dx), int(cx // self.dx)] < 8:
                            break
                        camino.append((cx, cy))
                        if len(camino) > 3 and _dist_segs([cx], [cy], segs)[0] < 2.0:
                            llego = True
                            break
                    if llego:
                        out.append((camino, idx))
        return out

    def _z_en(self, x, y):
        i = int(np.clip(y // self.dx, 0, self.ny - 1))
        j = int(np.clip(x // self.dx, 0, self.nx - 1))
        return float(self.z[i, j])

    def _depurar_lotes(self, x, y, fx, fy, calle, costo, calles):
        """Quita los lotes cuya casa queda sobre otra calle y, entre dos lotes a menos de 7 m, el de mayor costo."""
        from scipy.spatial import cKDTree
        n = len(x)
        keep = np.ones(n, bool)
        # casa (6,5 m detrás del frente del lote = el centro del lote) contra los ejes de las calles que no son la suya
        cx, cy = x, y
        for ci, c in enumerate(calles):
            P = np.asarray(c["pts"], float)
            sg = np.column_stack([P[:-1, 0], P[:-1, 1], P[1:, 0], P[1:, 1], np.full(len(P) - 1, c["ancho"] / 2)])
            d = _dist_segs(cx, cy, sg)
            propia = calle == ci
            if c["tipo"] == "damero":
                propia = calle == -1                               # los lotes del damero dan a sus propias calles
                keep &= ~(~propia & (d < 4.0))
                keep &= ~(propia & (d < FONDO - 2.0))
            else:
                keep &= ~(~propia & (d < 5.0))
        t = cKDTree(np.column_stack([x, y]))
        for i, j in sorted(t.query_pairs(7.0)):
            if keep[i] and keep[j]:
                if costo[i] <= costo[j]:
                    keep[j] = False
                else:
                    keep[i] = False
        return keep

    def _recortar_patios(self, pl):
        """El patio de cada lote llega hasta su fondo, pero se corta antes del agua, de otra calle o del borde del mapa."""
        segs = []
        for c in pl["calles_def"]:
            P = np.asarray(c["pts"], float)
            for p0, p1 in zip(P[:-1], P[1:]):
                segs.append([p0[0], p0[1], p1[0], p1[1], c["ancho"] / 2])
        segs = np.asarray(segs, float) if segs else np.zeros((0, 5))
        from scipy.spatial import cKDTree
        arbol = cKDTree(np.column_stack([pl["x"], pl["y"]]))
        for k in range(len(pl["x"])):
            ex, ey = pl["x"][k] + pl["fx"][k] * FONDO, pl["y"][k] + pl["fy"][k] * FONDO      # borde de la calle
            sx, sy = pl["fy"][k], -pl["fx"][k]
            prof = float(pl["prof"][k])
            for t in np.arange(10.0, prof + 0.1, 2.0):
                corta = False
                for a in (-3.8, 0.0, 3.8):                          # el patio tiene 8 m de ancho: se mira a lo ancho
                    px, py = ex - pl["fx"][k] * t + sx * a, ey - pl["fy"][k] * t + sy * a
                    if not (0 <= px < self.nx * self.dx and 0 <= py < self.ny * self.dx) \
                            or self._orilla(int(py // self.dx), int(px // self.dx)) < 3.0 \
                            or (len(segs) and _dist_segs([px], [py], segs)[0] < 1.0) \
                            or self._dvia([px], [py])[0] < 1.5:
                        corta = True
                        break
                    # la casa de otro lote (su centro a menos de 6,5 m) también corta el patio
                    if any(j != k for j in arbol.query_ball_point([px, py], 6.5)):
                        corta = True
                        break
                if corta:
                    prof = max(8.0, t - 1.0)
                    break
            pl["prof"][k] = prof

    def _huella_vale(self, xs, ys, fx, fy, fondo, pend_max=0.5):
        """¿El edificio que ocupa esos lotes (frente hacia (fx, fy)) y llega 'fondo' m hacia adentro de la manzana queda
        todo en tierra firme (a 6 m o más del agua), dentro del mapa y con pendiente moderada?"""
        ex, ey = float(np.mean(xs)) + fx * FONDO, float(np.mean(ys)) + fy * FONDO          # sobre el borde de la manzana
        ancho = max(10.0, float(np.hypot(xs.max() - xs.min(), ys.max() - ys.min())) + 6.0)
        sx, sy = -fy, fx
        for t in np.arange(0.0, fondo + 0.1, 3.0):
            for w in np.linspace(-ancho / 2, ancho / 2, 5):
                px, py = ex - fx * t + sx * w, ey - fy * t + sy * w
                if not (0 <= px < self.nx * self.dx and 0 <= py < self.ny * self.dx):
                    return False
                i, j = int(py // self.dx), int(px // self.dx)
                canal = getattr(self, "canal_prot", None)
                if self._orilla(i, j) < (2 if canal is not None and canal[i, j] else 4) or self.pend[i, j] > pend_max:
                    return False
                if t >= 1.5 and self._dvia([px], [py])[0] < 1.5:     # ninguna vía pasa por el edificio
                    return False
        return True

    def _lotes_vs_vias(self, pl):
        """Qué lotes del plano quedan sobre una vía: toda la casa (sus esquinas y su centro) a 1 m o más del borde de la
        calzada, y el centro del lote a 5 m o más."""
        x, y, fx, fy = pl["x"], pl["y"], pl["fx"], pl["fy"]
        sx, sy = fy, -fx
        d = self._dvia(x, y)
        malo = d < 5.0
        for a in (-4.0, 4.0):
            for b in (-3.5, 5.8):
                malo |= self._dvia(x + sx * a + fx * b, y + sy * a + fy * b) < 1.0
        pl["sobre_via"] = malo
        pl["ver_vias"] = self.ver_vias

    def _via_cruza_casco(self, pl):
        """¿Alguna vía pasa sobre una casa, un patio o un edificio de este plano?"""
        occ = self._ocupados(pl["aid"])
        for k in occ:
            if self._lote_choca(pl, k, lambda xs, ys: self._dvia(xs, ys) < 1.0):
                return True
        return False

    def _lote_choca(self, pl, k, prueba):
        """¿El rectángulo del lote k (casa y patio) toca algo según prueba(xs, ys) -> bool[]?"""
        x, y, fx, fy = pl["x"][k], pl["y"][k], pl["fx"][k], pl["fy"][k]
        sx, sy = fy, -fx
        prof = float(pl["prof"][k]) if "prof" in pl else 16.0
        a = np.array([-3.8, 0.0, 3.8])
        b = np.arange(5.8, -(prof - FONDO) - 0.01, -2.5)
        A, B = np.meshgrid(a, b)
        return bool(np.asarray(prueba(x + sx * A.ravel() + fx * B.ravel(), y + sy * A.ravel() + fy * B.ravel())).any())

    def _ocupados(self, aid):
        occ = {}
        for hid, (a_, k) in list(self.casa_urb.items()):
            h = self.hogares.get(hid)
            pl = self.planes.get(a_)
            if not h or not h.vivo or pl is None or h.casa != int(pl["celda"][k]):
                del self.casa_urb[hid]
                continue
            if a_ == aid:
                occ[k] = hid
        return occ

    def _lote_vale(self, pl, k, celdas_ocupadas):
        c = int(pl["celda"][k])
        if c < 0 or pl["res"][k] or pl["sobre_via"][k]:          # (dos lotes de 8 m pueden caer en la misma celda de 10 m)
            return False
        i, j = divmod(c, self.nx)
        # (también sobre una finca: el pueblo crece loteando las fincas de su borde)
        canal = getattr(self, "canal_prot", None)
        # la casa (unos 6 m alrededor del centro del lote) a 10 m de la orilla real, o a 6 m del muro de un canal
        lejos_agua = self._orilla(i, j) >= (6 if canal is not None and canal[i, j] else 10) and self._orilla_vis()[0][i, j] >= 8
        return (self.uso[i, j] not in (AGUA, ROCA, DERRUMBE, MINA) and lejos_agua and self.pend[i, j] < 0.45
                and self.lote_de[i, j] != -2)

    def _casa_urbana(self, h, flat):
        """Dónde va de verdad la casa que se pone en 'flat': en el casco de un pueblo, el lote libre más cercano a la
        plaza; en el campo, fuera de la franja de las vías."""
        if not hasattr(self, "planes"):
            return flat
        self.casa_urb.pop(h.id, None)
        a = self._asentamiento_cerca(flat, R_CASCO / 1000)
        if a is None:
            return self._fuera_de_via(flat)
        pl = self.planes.get(a["id"])
        if pl is None:
            pl = self.planes[a["id"]] = self._hacer_plan(a)
        occ = self._ocupados(a["id"])
        llenas = {int(pl["celda"][k]) for k in occ}
        for k in pl["orden"]:
            if k not in occ and self._lote_vale(pl, k, llenas):
                self.casa_urb[h.id] = (a["id"], int(k))
                c = int(pl["celda"][k])
                i, j = divmod(c, self.nx)
                yy, xx = np.mgrid[max(0, i - 1):min(self.ny, i + 2), max(0, j - 1):min(self.nx, j + 2)]
                self._lotear(yy.ravel() * self.nx + xx.ravel())
                return c
        return self._fuera_de_via(flat)

    def _lotear(self, celdas):
        """Esas celdas salen de las fincas para el casco del pueblo (casas, calles, plaza)."""
        celdas = np.asarray(celdas, np.int64)
        ids = np.unique(self.lote_de.flat[celdas])
        for lid in ids[ids >= 0]:
            lt = self.lotes.get(int(lid))
            if lt is None:
                continue
            quedan = lt.celdas[~np.isin(lt.celdas, celdas)]
            if len(quedan) < 3:
                h = self.hogares.get(lt.hogar)
                if h and lt.id in h.lotes:
                    h.lotes.remove(lt.id)
                del self.lotes[lt.id]
                quitar = lt.celdas
            else:
                quitar = lt.celdas[np.isin(lt.celdas, celdas)]
                lt.celdas = quedan
                lt.ha = len(quedan) * self.dx * self.dx / 10000
            i, j = np.divmod(quitar, self.nx)
            self.lote_de[i, j] = URBANO
            self.cult[i, j] = 0
            self.uso[i, j] = np.where(np.isin(self.uso[i, j], (CULTIVO, POTRERO, ROZA, BOSQUE, RASTROJO)), ABIERTO, self.uso[i, j])

    def pos_casa(self, h):
        """Posición [km] y frente (vector unitario hacia la calle, o None en el campo) de la casa de un hogar."""
        cu = getattr(self, "casa_urb", {}).get(h.id)
        if cu:
            pl = self.planes.get(cu[0])
            if pl is not None and h.casa == int(pl["celda"][cu[1]]):
                k = cu[1]
                return float(pl["x"][k]) / 1000, float(pl["y"][k]) / 1000, (float(pl["fx"][k]), float(pl["fy"][k]))
        x, y = self._xy(h.casa)
        return x, y, None

    def plaza_de(self, x_km, y_km, r_km=0.2):
        """Centro [km] de la plaza del pueblo que queda en (x, y), o None."""
        for pl in getattr(self, "planes", {}).values():
            px, py = self._centro_plaza(pl)
            if math.hypot(pl["ox"] / 1000 - x_km, pl["oy"] / 1000 - y_km) < r_km:
                return px, py
        return None

    def _centro_plaza(self, pl):
        vx, vy = -math.sin(pl["ang"]), math.cos(pl["ang"])
        return (pl["ox"] + vx * PASO / 2) / 1000, (pl["oy"] + vy * PASO / 2) / 1000

    def _reubicar_pueblo(self, a, pl_viejo=None):
        """Pone en el plano las casas que quedan en el casco (las de los hogares más viejos primero)."""
        cx, cy = (a["j"] + 0.5) * self.dx, (a["i"] + 0.5) * self.dx
        hs = []
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0:
                continue
            i, j = divmod(h.casa, self.nx)
            cu = self.casa_urb.get(h.id)
            if (cu and cu[0] == a["id"]) or math.hypot((j + 0.5) * self.dx - cx, (i + 0.5) * self.dx - cy) <= R_CASCO:
                if self._asentamiento_cerca(h.casa, R_CASCO / 1000) is a:
                    hs.append(h)
        for h in hs:
            self.casa_urb.pop(h.id, None)
        for h in sorted(hs, key=lambda h: h.id):
            vieja = h.casa
            self._quitar_solar(vieja)
            self._poner_casa(h, vieja)

    def rutas_fuera_del_casco(self, ru):
        """Los pedazos de la ruta ru que quedan fuera de los cascos (para dibujarla: adentro la reemplazan las calles).
        Cada pedazo lleva un punto de adentro en cada punta que toca un casco, para que llegue a la calle; las
        distancias, el perfil y las obras se recortan y se miden desde su propio inicio."""
        xy, pf = ru.get("xy_km"), ru.get("perfil") or {}
        d = pf.get("d_km")
        if not xy or not d or len(xy) != len(d) or not any(pl.get("zona_urb") for pl in getattr(self, "planes", {}).values()):
            return [ru]
        P = np.asarray(xy, float) * 1000
        dentro = self._en_casco(P[:, 0], P[:, 1])
        if not dentro.any():
            return [ru]
        n = len(P)
        dd_ = np.asarray(d, float)
        for e in ru.get("estructuras", []):                # un puente, viaducto o túnel siempre se dibuja entero
            dentro &= ~((dd_ >= e["d0_km"] - 0.012) & (dd_ <= e["d1_km"] + 0.012))
        afuera = ~dentro
        piezas = []
        q = 0
        while q < n:
            if not afuera[q]:
                q += 1
                continue
            q1 = q
            while q1 + 1 < n and afuera[q1 + 1]:
                q1 += 1
            a, b = max(0, q - 1), min(n - 1, q1 + 1)
            q = q1 + 1
            if b - a < 1:
                continue
            d0, d1 = float(d[a]), float(d[b])
            r = {k: v for k, v in ru.items() if k not in ("xy_km", "perfil", "estructuras", "puentes_km", "alcantarillas_km")}
            r["xy_km"] = xy[a:b + 1]
            r["perfil"] = {k: [round(x - d0, 4) for x in v[a:b + 1]] if k == "d_km" else v[a:b + 1] for k, v in pf.items()
                           if isinstance(v, list) and len(v) == n}
            # las obras que tocan el pedazo, recortadas a él (si no, quedaba la rasante del tablero sin su puente: un
            # terraplén atravesando el río)
            r["estructuras"] = [dict(e, d0_km=round(max(e["d0_km"], d0) - d0, 4), d1_km=round(min(e["d1_km"], d1) - d0, 4))
                                for e in ru.get("estructuras", []) if e["d1_km"] > d0 + 1e-6 and e["d0_km"] < d1 - 1e-6]
            r["puentes_km"] = [[round(max(x0, d0) - d0, 4), round(min(x1, d1) - d0, 4)] for x0, x1 in ru.get("puentes_km", [])
                               if x1 > d0 + 1e-6 and x0 < d1 - 1e-6]
            r["alcantarillas_km"] = [[round(x[0] - d0, 4), round(x[1] - d0, 4)] + list(x[2:]) for x in ru.get("alcantarillas_km", [])
                                     if x[0] >= d0 - 1e-6 and x[1] <= d1 + 1e-6]
            r["largo_km"] = round(d1 - d0, 4)
            piezas.append(r)
        return piezas

    def _planes_al_dia(self):
        """Al abrir una partida: si algún plano de pueblo es de una versión anterior, se rehacen ya (no al mes)."""
        if any(pl.get("v") != PLAN_V for pl in getattr(self, "planes", {}).values()):
            self._urbano_mes()

    def _urbano_mes(self):
        """Una vez al mes: planos nuevos (o rehechos si llegó la vía), lotes sobre vías nuevas, calles y plaza
        reservadas y los edificios públicos en su lote."""
        if not hasattr(self, "planes"):
            return
        vias_nuevas = self._actualizar_vias()
        self._ordenar_casas_campo()
        vivos = {a["id"]: a for a in self.asentamientos if a["vivo"]}
        for aid in [k for k in self.planes if k not in vivos]:
            del self.planes[aid]
        for a in vivos.values():
            pl = self.planes.get(a["id"])
            nuevo = pl is None
            if pl is not None and pl.get("v") != PLAN_V:
                nuevo = True                                         # plano de una versión anterior: se rehace
            elif pl is not None and not pl["con_via"] and vias_nuevas:
                o = self._eje_urbano(a)
                nuevo = o[3]                                         # llegó una vía: se rehace con la calle real
            if nuevo:
                pl = self.planes[a["id"]] = self._hacer_plan(a)
            if not pl.get("poblado"):                                # la primera vez: las casas del casco al plano
                pl["poblado"] = True
                self._reubicar_pueblo(a)
            elif pl["ver_vias"] != self.ver_vias:
                # una vía nueva que pasa por el casco: el plano se rehace (que no atraviese casas, patios ni edificios)
                sv = getattr(self, "_segs_via", np.zeros((0, 5)))
                if len(sv) and _dist_segs([pl["ox"]], [pl["oy"]], sv)[0] < R_CASCO + 60 and self._via_cruza_casco(pl):
                    pl = self.planes[a["id"]] = self._hacer_plan(a)
                    pl["poblado"] = True
                    self._reubicar_pueblo(a)
                else:
                    self._lotes_vs_vias(pl)
        self._zonas_urbanas()
        self._reservar_cascos()
        if hasattr(self, "canales"):
            self._pestes_patio()
            self._canalizar()
        for s in getattr(self, "servicios", []):
            pl = self.planes.get(s.get("asent"))
            g = GRUPO_SERVICIO.get(s["tipo"])
            if pl is not None and g in pl["edif"]:
                x, y = pl["edif"][g][:2]
                s["i"] = int(np.clip(y // self.dx, 0, self.ny - 1))
                s["j"] = int(np.clip(x // self.dx, 0, self.nx - 1))

    def _reservar_cascos(self):
        """Calles a la vista (y reservadas): las del damero alrededor de las manzanas con casas (y de la plaza y los
        edificios públicos), el tramo de cada calle de ladera que ya tiene casas y los callejones que salen de ellas."""
        calle = np.zeros((self.ny, self.nx), bool)
        plaza = np.zeros((self.ny, self.nx), bool)
        sv = getattr(self, "_segs_via", np.zeros((0, 5)))
        for aid, pl in self.planes.items():
            occ = self._ocupados(aid)
            bloques = {(0, 0)} | {(int(pl["bk"][k]), int(pl["bm"][k])) for k in occ if pl["tipo"][k] == 0}
            for g, (x_, y_, fx_, fy_) in pl["edif"].items():
                d = np.hypot(pl["x"] - x_, pl["y"] - y_)
                k = int(np.argmin(d))
                bloques.add((int(pl["bk"][k]), int(pl["bm"][k])))
            con_casas = {}
            for k in occ:
                ci = int(pl["calle"][k])
                if ci >= 0:
                    con_casas.setdefault(ci, []).append(k)
            mostradas = set()
            tramos = []
            for ci, c in enumerate(pl["calles_def"]):
                P = np.asarray(c["pts"], float)
                if c["tipo"] == "damero":
                    if not (c["bloques"] & bloques):
                        continue
                elif c["tipo"] == "ladera":
                    if ci not in con_casas:
                        continue
                    # solo el tramo con casas (más 12 m a cada lado)
                    s_ = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
                    proy = []
                    for k in con_casas[ci]:
                        d = np.hypot(P[:, 0] - pl["x"][k], P[:, 1] - pl["y"][k])
                        proy.append(s_[int(np.argmin(d))])
                    a0, a1 = max(0.0, min(proy) - 12), min(s_[-1], max(proy) + 12)
                    sel = (s_ >= a0) & (s_ <= a1)
                    if sel.sum() < 2:
                        continue
                    P = P[sel]
                elif c["tipo"] == "orilla":
                    # los tramos frente a lo construido: a 40 m o menos de una casa o un edificio (y 12 m más a cada lado)
                    cx_ = [pl["x"][k] for k in occ] + [e[0] for e in pl["edif"].values()]
                    cy_ = [pl["y"][k] for k in occ] + [e[1] for e in pl["edif"].values()]
                    if not cx_:
                        continue
                    from scipy.spatial import cKDTree
                    dd, _ = cKDTree(np.column_stack([cx_, cy_])).query(P)
                    s_ = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
                    cerca = dd <= 40.0
                    if not cerca.any():
                        continue
                    sc = s_[cerca]
                    sel = (s_ >= sc.min() - 12.0) & (s_ <= sc.max() + 12.0)     # de corrido, de punta a punta
                    # cada tramo seguido, como calle aparte
                    k0 = 0
                    while k0 < len(sel):
                        if not sel[k0]:
                            k0 += 1
                            continue
                        k1 = k0
                        while k1 + 1 < len(sel) and sel[k1 + 1]:
                            k1 += 1
                        for p0, p1 in zip(P[k0:k1], P[k0 + 1:k1 + 1]):
                            tramos.append((p0, p1, c["ancho"], c["tipo"]))
                        k0 = k1 + 1
                    mostradas.add(ci)
                    continue
                elif c["tipo"] == "callejon":
                    if c.get("de") is None:
                        continue
                    lad_ids = [i for i, cc in enumerate(pl["calles_def"]) if cc["tipo"] == "ladera"]
                    origen = lad_ids[c["de"]] if c["de"] < len(lad_ids) else None
                    if origen not in mostradas:
                        continue
                mostradas.add(ci)
                for p0, p1 in zip(P[:-1], P[1:]):
                    tramos.append((p0, p1, c["ancho"], c["tipo"]))
            calles = []
            # frentes de lo construido (lotes con casa, edificios) y la plaza: una calle empinada solo se hace si algo da a ella
            frentes = [(pl["x"][k] + pl["fx"][k] * FONDO, pl["y"][k] + pl["fy"][k] * FONDO) for k in occ]
            frentes += [(x_ + fx_ * FONDO, y_ + fy_ * FONDO) for x_, y_, fx_, fy_ in pl["edif"].values()]
            FR = np.array(frentes, float).reshape(-1, 2)
            pzx, pzy = [v * 1000 for v in self._centro_plaza(pl)]
            for p0, p1, ancho, tipo in tramos:
                (xa, ya), (xb, yb) = p0, p1
                n = 9
                xs, ys = np.linspace(xa, xb, n), np.linspace(ya, yb, n)
                ii = np.clip((ys // self.dx).astype(int), 0, self.ny - 1)
                jj = np.clip((xs // self.dx).astype(int), 0, self.nx - 1)
                fuera = (xs < 0) | (ys < 0) | (xs >= self.nx * self.dx) | (ys >= self.ny * self.dx)
                # una calle cruza una quebrada con un puentecito; no atraviesa lagos ni sube laderas muy empinadas
                mojado = self._moja(xs, ys)
                # (las del damero ya vienen recortadas en la orilla: si les queda agua es su puentecito sobre la quebrada)
                if fuera.any() or mojado.mean() > (0.85 if tipo == "damero" else 0.4) or (self.pend[ii, jj] > 1.3).mean() > 0.25:
                    continue
                # muy empinada para carros: escalinata (como en los pueblos de montaña)
                zz = self.z[ii, jj]
                if abs(float(zz[-1] - zz[0])) / max(1.0, math.hypot(xb - xa, yb - ya)) > 0.18 or (self.pend[ii, jj] > 0.6).mean() > 0.25:
                    seg = np.array([[xa, ya, xb, yb, ancho / 2]])
                    lado_plaza = math.hypot((xa + xb) / 2 - pzx, (ya + yb) / 2 - pzy) < MANZANA / 2 + CALLE / 2 + 6
                    if not lado_plaza:
                        # solo el tramo frente a lo construido (y 10 m a cada lado): nada de escalinatas a ninguna parte
                        cerca = FR[_dist_segs(FR[:, 0], FR[:, 1], seg) < 4.0] if len(FR) else np.zeros((0, 2))
                        if not len(cerca):
                            continue
                        Lseg = math.hypot(xb - xa, yb - ya)
                        tx_, ty_ = (xb - xa) / max(Lseg, 1e-6), (yb - ya) / max(Lseg, 1e-6)
                        pr = (cerca[:, 0] - xa) * tx_ + (cerca[:, 1] - ya) * ty_
                        s0, s1 = max(0.0, float(pr.min()) - 10), min(Lseg, float(pr.max()) + 10)
                        xa, ya, xb, yb = xa + tx_ * s0, ya + ty_ * s0, xa + tx_ * s1, ya + ty_ * s1
                        xs, ys = np.linspace(xa, xb, n), np.linspace(ya, yb, n)
                        ii = np.clip((ys // self.dx).astype(int), 0, self.ny - 1)
                        jj = np.clip((xs // self.dx).astype(int), 0, self.nx - 1)
                        mojado = self._moja(xs, ys)
                    tipo = "escalinata" if tipo != "callejon" else tipo
                    if tipo == "escalinata":
                        ancho = 4.5                                    # una escalinata no es tan ancha como la calle
                es_via = bool((_dist_segs(xs, ys, sv) < 3.0).mean() > 0.6) if len(sv) else False
                calles.append([round(xa / 1000, 5), round(ya / 1000, 5), round(xb / 1000, 5), round(yb / 1000, 5), es_via,
                               bool(mojado.any()), ancho, tipo])
                self._marcar_franja(calle, xa, ya, xb, yb, ancho / 2)
            # todo lo construido, conectado: los pedazos sueltos de la red de calles se unen a la principal (la que toca una
            # vía) y cada lote o edificio sin calle al frente recibe un callejón de acceso
            for c_ in self._conectar_calles(pl, calles, sv, occ):
                calles.append(c_)
                self._marcar_franja(calle, c_[0] * 1000, c_[1] * 1000, c_[2] * 1000, c_[3] * 1000, c_[6] / 2)
            pl["calles"] = calles
            calle &= ~self.agua
            # la plaza: la manzana (0, 0)
            ux, uy = math.cos(pl["ang"]), math.sin(pl["ang"])
            vx, vy = -uy, ux
            P_ = lambda u, v: (pl["ox"] + u * ux + v * vx, pl["oy"] + u * uy + v * vy)
            c = [P_(-MANZANA / 2, CALLE / 2), P_(MANZANA / 2, CALLE / 2), P_(MANZANA / 2, PASO - CALLE / 2), P_(-MANZANA / 2, PASO - CALLE / 2)]
            self._marcar_poligono(plaza, c)
            pl["plaza"] = [[round(x / 1000, 5), round(y / 1000, 5)] for x, y in c]
            # el centro de cada manzana con casas son los patios: las fincas que quedaban adentro se lotean
            adentro = np.zeros((self.ny, self.nx), bool)
            for bm_ in bloques:
                if bm_ == (0, 0) or bm_ not in pl.get("manzanas", {}):
                    continue
                u0, u1, v0, v1 = pl["manzanas"][bm_]
                self._marcar_poligono(adentro, [P_(u0, v0), P_(u1, v0), P_(u1, v1), P_(u0, v1)])
            finca_ad = adentro & (self.lote_de >= 0)
            if finca_ad.any():
                self._lotear(np.flatnonzero(finca_ad))
            # y el monte o rastrojo que quedaba adentro (aun en la reserva) se vuelve patio; solo quedan los frutales
            ad = adentro & ~self.agua & np.isin(self.lote_de, (-1, -2, URBANO))
            if ad.any():
                self.lote_de[ad] = URBANO
                self.uso[ad & np.isin(self.uso, (BOSQUE, RASTROJO, QUEMADO))] = ABIERTO
                ii, jj = np.nonzero(ad)
                a_ = self.arb[ii, jj]
                a_[(a_ >= 1) & ~np.isin(self.arb_esp[ii, jj], self.intro_idx)] = 0
                self.arb[ii, jj] = a_
            # los lotes de las manzanas con casas también quedan para casas
            for k in np.nonzero((pl["tipo"] == 0) & np.isin(pl["bk"] * 100 + pl["bm"], [b * 100 + m for b, m in bloques]))[0]:
                cel = int(pl["celda"][k])
                if cel >= 0 and self.lote_de.flat[cel] == -1:
                    self.lote_de.flat[cel] = URBANO
        finca = (calle | plaza) & (self.lote_de >= 0)
        if finca.any():
            self._lotear(np.flatnonzero(finca))
        nuevo = (calle | plaza) & (self.lote_de == -1) & ~self.agua
        self.lote_de[nuevo] = URBANO
        self.arb[calle & (self.lote_de == URBANO)] = 0                    # en las calles no queda monte
        self.uso[(calle | plaza) & (self.lote_de == URBANO) & np.isin(self.uso, (BOSQUE, RASTROJO))] = ABIERTO
        self.calle_mask, self.plaza_mask = calle, plaza

    @staticmethod
    def _cercano(px, py, segs):
        """Punto más cercano (distancia, qx, qy, índice) de (px, py) sobre los segmentos (n, 4+) [m]."""
        x0, y0, x1, y1 = segs[:, 0], segs[:, 1], segs[:, 2], segs[:, 3]
        dx_, dy_ = x1 - x0, y1 - y0
        t = np.clip(((px - x0) * dx_ + (py - y0) * dy_) / np.maximum(dx_ * dx_ + dy_ * dy_, 1e-9), 0, 1)
        qx, qy = x0 + t * dx_, y0 + t * dy_
        d = np.hypot(px - qx, py - qy)
        k = int(np.argmin(d))
        return float(d[k]), float(qx[k]), float(qy[k]), k

    def _tramos_rectos(self, xa, ya, xb, yb, ancho, tipo, paso=12.0):
        """Una línea recta [m] partida en tramos de calle (con su puente si cruzan agua)."""
        L = math.hypot(xb - xa, yb - ya)
        n = max(1, int(math.ceil(L / paso)))
        out = []
        for q in range(n):
            ax, ay = xa + (xb - xa) * q / n, ya + (yb - ya) * q / n
            bx, by = xa + (xb - xa) * (q + 1) / n, ya + (yb - ya) * (q + 1) / n
            if not (0 <= ax < self.nx * self.dx and 0 <= ay < self.ny * self.dx and 0 <= bx < self.nx * self.dx and 0 <= by < self.ny * self.dx):
                return []
            mid = bool(self._moja([(ax + bx) / 2], [(ay + by) / 2])[0])
            pend = abs(self._z_en(bx, by) - self._z_en(ax, ay)) / max(1.0, L / n)
            t_ = "escalinata" if pend > 0.18 and tipo != "callejon" else tipo
            out.append([round(ax / 1000, 5), round(ay / 1000, 5), round(bx / 1000, 5), round(by / 1000, 5), False, bool(mid),
                         min(ancho, 4.0) if t_ == "escalinata" else ancho, t_])
        return out

    def _choca_casco(self, pl, occ, xs, ys, excluir=()):
        """¿Algún punto cae dentro de una casa o patio ocupado (o de un edificio) del plano?"""
        xs, ys = np.asarray(xs, float), np.asarray(ys, float)
        for k in occ:
            if k in excluir:
                continue
            x, y, fx, fy = pl["x"][k], pl["y"][k], pl["fx"][k], pl["fy"][k]
            a = (xs - x) * fy - (ys - y) * fx
            b = (xs - x) * fx + (ys - y) * fy
            prof = float(pl["prof"][k]) if "prof" in pl else 16.0
            if ((np.abs(a) < 4.3) & (b < FONDO - 0.3) & (b > -(prof - FONDO) - 0.5)).any():
                return True
        for g, (x, y, fx, fy) in pl["edif"].items():
            a = (xs - x) * fy - (ys - y) * fx
            b = (xs - x) * fx + (ys - y) * fy
            if ((np.abs(a) < 12) & (b < FONDO - 0.3) & (b > FONDO - FONDO_EDIF.get(g, 12.0) - 2)).any():
                return True
        return False

    def _linea_libre(self, pl, occ, xa, ya, xb, yb, excluir=()):
        L = math.hypot(xb - xa, yb - ya)
        n = max(2, int(L / 2.0) + 1)
        t = np.linspace(0.08 if L > 4 else 0.0, 0.95, n)
        return not self._choca_casco(pl, occ, xa + (xb - xa) * t, ya + (yb - ya) * t, excluir)

    def _conectar_calles(self, pl, calles, sv, occ):
        """Conectores que faltan para que la red del casco sea una sola y toque una vía, y callejones de acceso para los
        lotes y edificios sin calle al frente. Devuelve tramos nuevos en el formato de pl["calles"]."""
        nuevos = []
        if not calles:
            return nuevos
        S = np.array([[c[0] * 1000, c[1] * 1000, c[2] * 1000, c[3] * 1000] for c in calles], float)
        n = len(S)
        padre = list(range(n))

        def raiz(a):
            while padre[a] != a:
                padre[a] = padre[padre[a]]
                a = padre[a]
            return a
        for i in range(n):
            # vecinos: los segmentos que pasan a menos de 4 m de una de sus puntas (o que cruzan este)
            for pt in ((S[i, 0], S[i, 1]), (S[i, 2], S[i, 3])):
                x0, y0, x1, y1 = S[:, 0], S[:, 1], S[:, 2], S[:, 3]
                dx_, dy_ = x1 - x0, y1 - y0
                t = np.clip(((pt[0] - x0) * dx_ + (pt[1] - y0) * dy_) / np.maximum(dx_ * dx_ + dy_ * dy_, 1e-9), 0, 1)
                dd = np.hypot(pt[0] - x0 - t * dx_, pt[1] - y0 - t * dy_)
                for j in np.nonzero(dd < 4.0)[0]:
                    if j != i:
                        padre[raiz(i)] = raiz(int(j))
        comps = {}
        for i in range(n):
            comps.setdefault(raiz(i), []).append(i)
        vias = np.asarray(sv, float)[:, :4] if len(sv) else np.zeros((0, 4))

        def toca_via(lst):
            if not len(vias):
                return False
            pts = np.concatenate([S[lst, :2], S[lst, 2:4]])
            return bool((_dist_segs(pts[:, 0], pts[:, 1], np.column_stack([vias, np.zeros(len(vias))])) < 8).any())
        orden = sorted(comps.values(), key=lambda l: (not toca_via(l), -len(l)))
        red = [vias] if len(vias) else []
        principal = orden[0]
        red.append(S[principal])
        if not toca_via(principal) and len(vias):                   # la principal tampoco toca una vía: se une a la más cercana
            orden = [principal] + orden[1:]
            red = [vias]
            pend = orden
        else:
            pend = orden[1:]
        for lst in pend:
            R = np.concatenate(red) if red else np.zeros((0, 4))
            if not len(R):
                red.append(S[lst])
                continue
            # el conector más corto que no atraviese casas, patios ni edificios
            cands = []
            for i in lst:
                for px, py in ((S[i, 0], S[i, 1]), (S[i, 2], S[i, 3])):
                    x0, y0, x1, y1 = R[:, 0], R[:, 1], R[:, 2], R[:, 3]
                    dx_, dy_ = x1 - x0, y1 - y0
                    for tt in (None, 0.0, 0.5, 1.0):
                        if tt is None:
                            t_ = np.clip(((px - x0) * dx_ + (py - y0) * dy_) / np.maximum(dx_ * dx_ + dy_ * dy_, 1e-9), 0, 1)
                        else:
                            t_ = np.full(len(R), tt)
                        qx, qy = x0 + t_ * dx_, y0 + t_ * dy_
                        dd = np.hypot(px - qx, py - qy)
                        for j in np.argsort(dd)[:6]:
                            cands.append((float(dd[j]), px, py, float(qx[j]), float(qy[j])))
            cands.sort()
            mejor = next((c for c in cands if 2.0 < c[0] <= 300 and self._linea_libre(pl, occ, c[1], c[2], c[3], c[4])), None)
            if mejor:
                tr = self._tramos_rectos(mejor[1], mejor[2], mejor[3], mejor[4], 6.0, "conector")
                nuevos += tr
                red.append(np.array([[t[0] * 1000, t[1] * 1000, t[2] * 1000, t[3] * 1000] for t in tr], float).reshape(-1, 4))
            red.append(S[lst])
        # acceso de cada lote y edificio: su frente (2,5 m dentro de la calle) a menos de 6 m de una calle o vía
        R = np.concatenate(red + ([np.array([[t[0] * 1000, t[1] * 1000, t[2] * 1000, t[3] * 1000] for t in nuevos], float).reshape(-1, 4)] if nuevos else []))
        frentes = [(pl["x"][k] + pl["fx"][k] * (FONDO + 2.5), pl["y"][k] + pl["fy"][k] * (FONDO + 2.5)) for k in occ]
        frentes += [(x + fx * (FONDO + 2.5), y + fy * (FONDO + 2.5)) for x, y, fx, fy in pl["edif"].values()]
        propios = list(occ) + [None] * len(pl["edif"])
        for (px, py), dueno in zip(frentes, propios):
            d, qx, qy, _ = self._cercano(px, py, R)
            if 6.0 < d <= 90:
                if not self._linea_libre(pl, occ, px, py, qx, qy, excluir=(dueno,)):
                    # el más cercano atraviesa algo: probar las puntas de los tramos de la red, de la más cerca a la más lejos
                    P2 = np.concatenate([R[:, :2], R[:, 2:4]])
                    dd = np.hypot(P2[:, 0] - px, P2[:, 1] - py)
                    alt = next(((float(P2[j, 0]), float(P2[j, 1])) for j in np.argsort(dd)[:20]
                                if dd[j] <= 120 and self._linea_libre(pl, occ, px, py, P2[j, 0], P2[j, 1], excluir=(dueno,))), None)
                    if alt is None:
                        continue
                    qx, qy = alt
                tr = self._tramos_rectos(px, py, qx, qy, CALLEJON, "callejon")
                nuevos += tr
                if tr:
                    R = np.vstack([R, np.array([[t[0] * 1000, t[1] * 1000, t[2] * 1000, t[3] * 1000] for t in tr], float)])
        return nuevos

    def senderos_vista(self):
        """Senderos de las casas del campo: cada una, de la más cercana a la red hacia afuera, se une con una línea al
        punto más cercano de las vías, las calles de los pueblos o una casa ya conectada (como los caminos de herradura
        que van de finca en finca). Devuelve tramos [x0, y0, x1, y1] en km."""
        clave = (self.semana // 4, len(self.hogares))
        if getattr(self, "_senderos", (None,))[0] == clave:
            return self._senderos[1]
        segs = [np.asarray(self._segmentos_vias(), float)[:, :4]] if len(self._segmentos_vias()) else []
        for pl in getattr(self, "planes", {}).values():
            if pl.get("calles"):
                segs.append(np.array([[c[0] * 1000, c[1] * 1000, c[2] * 1000, c[3] * 1000] for c in pl["calles"]], float))
        if not segs:
            self._senderos = (clave, [])
            return []
        R = np.concatenate(segs)
        casas = [self._xy(h.casa) for h in self.hogares.values() if h.vivo and h.casa >= 0 and h.id not in getattr(self, "casa_urb", {})]
        P = np.array([[x * 1000, y * 1000] for x, y in casas], float).reshape(-1, 2)
        d0 = np.array([self._cercano(px, py, R)[0] for px, py in P]) if len(P) else np.zeros(0)
        out = []
        conectadas = []                                         # puntas de los senderos ya hechos (y las casas)
        from scipy.spatial import cKDTree
        todas = np.array([[x * 1000, y * 1000] for x, y in (self._xy(h.casa) for h in self.hogares.values() if h.vivo and h.casa >= 0)], float)
        arbol = cKDTree(todas) if len(todas) else None
        urb = getattr(self, "calle_mask", np.zeros((self.ny, self.nx), bool)) | getattr(self, "plaza_mask", np.zeros((self.ny, self.nx), bool)) \
            | (self.lote_de == URBANO)

        def libre(px, py, qx, qy):
            """El sendero no pasa a menos de 9 m de otra casa ni por el casco de un pueblo (sus puntas no cuentan)."""
            L = math.hypot(qx - px, qy - py)
            n = max(2, int(L / 4.0))
            for t in np.linspace(0, 1, n)[1:-1]:
                x_, y_ = px + (qx - px) * t, py + (qy - py) * t
                if not (0 <= x_ < self.nx * self.dx and 0 <= y_ < self.ny * self.dx):
                    return False
                if urb[int(y_ // self.dx), int(x_ // self.dx)] and math.hypot(x_ - qx, y_ - qy) > 12:
                    return False
                if arbol is not None:
                    for j in arbol.query_ball_point([x_, y_], 9.0):
                        cx_, cy_ = todas[j]
                        if math.hypot(cx_ - px, cy_ - py) > 1 and math.hypot(cx_ - qx, cy_ - qy) > 1:
                            return False
            return True
        for k in np.argsort(d0):
            px, py = P[k]
            cands = []
            d, qx, qy, _ = self._cercano(px, py, R)
            cands.append((d, qx, qy))
            # otros puntos de la red (puntas de tramos) y las casas ya conectadas, de la más cerca a la más lejos
            P2 = np.concatenate([R[:, :2], R[:, 2:4]])
            dd = np.hypot(P2[:, 0] - px, P2[:, 1] - py)
            cands += [(float(dd[j]), float(P2[j, 0]), float(P2[j, 1])) for j in np.argsort(dd)[:8]]
            if conectadas:
                C = np.array(conectadas)
                dc = np.hypot(C[:, 0] - px, C[:, 1] - py)
                cands += [(float(dc[j]), float(C[j, 0]), float(C[j, 1])) for j in np.argsort(dc)[:8]]
            cands.sort()
            conectadas.append((px, py))
            elegido = next((c for c in cands if 8 <= c[0] <= 1200 and libre(px, py, c[1], c[2])), None)
            if elegido is None:
                continue
            d, qx, qy = elegido
            # en tramos de 20 m; se descartan los que caen en un lago
            n = max(1, int(math.ceil(d / 20)))
            for q in range(n):
                ax, ay = px + (qx - px) * q / n, py + (qy - py) * q / n
                bx, by = px + (qx - px) * (q + 1) / n, py + (qy - py) * (q + 1) / n
                if 0 <= ax < self.nx * self.dx and 0 <= ay < self.ny * self.dx:
                    out.append([round(ax / 1000, 5), round(ay / 1000, 5), round(bx / 1000, 5), round(by / 1000, 5)])
        self._senderos = (clave, out)
        return out

    def _marcar_franja(self, m, xa, ya, xb, yb, semi):
        r = semi + self.dx * 0.3
        j0, j1 = int(max(0, (min(xa, xb) - r) // self.dx)), int(min(self.nx - 1, (max(xa, xb) + r) // self.dx))
        i0, i1 = int(max(0, (min(ya, yb) - r) // self.dx)), int(min(self.ny - 1, (max(ya, yb) + r) // self.dx))
        if j1 < j0 or i1 < i0:
            return
        yy, xx = np.mgrid[i0:i1 + 1, j0:j1 + 1]
        d = _dist_segs((xx.ravel() + 0.5) * self.dx, (yy.ravel() + 0.5) * self.dx, np.array([[xa, ya, xb, yb, 0.0]]))
        m[i0:i1 + 1, j0:j1 + 1] |= (d <= r).reshape(yy.shape)

    def _marcar_poligono(self, m, c):
        c = np.asarray(c)
        j0, j1 = int(max(0, c[:, 0].min() // self.dx)), int(min(self.nx - 1, c[:, 0].max() // self.dx))
        i0, i1 = int(max(0, c[:, 1].min() // self.dx)), int(min(self.ny - 1, c[:, 1].max() // self.dx))
        if j1 < j0 or i1 < i0:
            return
        yy, xx = np.mgrid[i0:i1 + 1, j0:j1 + 1]
        px, py = (xx + 0.5) * self.dx, (yy + 0.5) * self.dx
        dentro = np.ones(yy.shape, bool)
        for k in range(4):
            (x0, y0), (x1, y1) = c[k], c[(k + 1) % 4]
            dentro &= ((x1 - x0) * (py - y0) - (y1 - y0) * (px - x0)) >= 0
        m[i0:i1 + 1, j0:j1 + 1] |= dentro

    # ------------------------------------------------------------------ patio: gallinas y cerdos
    def _patio_semana(self, h, nuevo_mes):
        """Gallinas y cerdos del patio. Las gallinas comen maíz (o yuca o plátano) y ponen huevos; los cerdos se engordan
        unos seis meses con lo mismo y se matan: la carne va a la despensa (lo que sobra se vende en el mercado). Con
        hambre se comen gallinas y se mata el cerdo antes. Cada mes nacen pollitos, se compran pollas y lechones y el
        zorro o la chucha se llevan alguna gallina en el campo. En el pueblo el patio es chico: menos animales."""
        d = h.despensa
        g = getattr(h, "gallinas", 0) or 0
        c = getattr(h, "cerdos", 0) or 0
        urb = h.id in getattr(self, "casa_urb", {})
        C = self.contador

        def comer(kg):
            tot = 0.0
            for b in ("maiz", "yuca", "platano"):
                q = min(d.get(b, 0.0) - (20.0 if b == "maiz" else 0.0), kg - tot)   # 20 kg de maíz quedan para la casa
                if q > 0:
                    d[b] -= q
                    tot += q
                if tot >= kg - 1e-6:
                    break
            return tot / max(kg, 1e-6)
        if g:
            f = comer(0.45 * g)
            huevos = g * 0.24 * (0.5 + 0.5 * f)                       # las que no comen maíz rebuscan y ponen menos
            d["huevos"] = d.get("huevos", 0) + huevos
            C["prod_huevos"] = C.get("prod_huevos", 0) + huevos
        if c:
            f = comer(2.5 * c)
            h.cerdo_sem = (getattr(h, "cerdo_sem", 0) or 0) + 0.4 + 0.6 * f
            if h.cerdo_sem >= 26 or (h.comida_ratio < 0.6 and h.cerdo_sem >= 10):
                kg = c * 70.0 * min(1.0, h.cerdo_sem / 26)
                d["carne"] = d.get("carne", 0) + kg
                C["prod_carne"] = C.get("prod_carne", 0) + kg
                C["prod_cerdo"] = C.get("prod_cerdo", 0) + kg
                h.cerdos, h.cerdo_sem = 0, 0.0
        if h.comida_ratio < 0.6 and (h.gallinas or 0) > 2:           # hambre: se comen gallinas
            n = min(2, h.gallinas - 2)
            h.gallinas -= n
            d["carne"] = d.get("carne", 0) + 1.5 * n
        if not nuevo_mes:
            return
        cap_g, cap_c = (12, 2) if urb else (30, 5)
        g = h.gallinas or 0
        if g >= 2 and d.get("maiz", 0) > 25:
            h.gallinas = min(cap_g, g + int(self.rng.binomial(g, 0.08)))   # pollitos
        if (h.gallinas or 0) < 4 and h.dinero > 3:
            n = int(min(cap_g // 2 - (h.gallinas or 0), h.dinero // 1.5))
            if n > 0:
                h.gallinas = (h.gallinas or 0) + n
                h.dinero -= 0.4 * n
        comida = d.get("maiz", 0) + d.get("yuca", 0) + d.get("platano", 0)
        if not (h.cerdos or 0) and h.dinero > 10 and (comida > 40 or urb):
            n = int(min(cap_c, 1 + (comida > 120) + (h.dinero > 60)))
            h.cerdos, h.cerdo_sem = n, 0.0
            h.dinero -= 3.5 * n
            if not any("cerdo" in t for _, t in h.historia[-6:]):
                h.historia.append((self.semana, f"Compra {n} lechón{'es' if n > 1 else ''} para engordar."))
        if not urb and (h.gallinas or 0) and self.rng.random() < 0.12:
            h.gallinas -= max(1, int((h.gallinas or 0) * 0.1))         # el zorro o la chucha

    def _pestes_patio(self):
        """Una vez al mes, en cada zona de mercado, puede llegar una peste de las gallinas o de los cerdos."""
        self.aves_peste_mes = 0
        for m_id, m in enumerate(self.mercados):
            if self.rng.random() < 0.006:
                hs = [h for h in self.hogares.values() if h.vivo and h.mercado == m_id and (h.gallinas or 0) > 0]
                muertas = 0
                for h in hs:
                    k = int(round(h.gallinas * 0.75))
                    h.gallinas -= k
                    muertas += k
                if muertas >= 20:
                    self.aves_peste_mes += muertas
                    x, y = (m["j"] + 0.5) * self.dx / 1000, (m["i"] + 0.5) * self.dx / 1000
                    self._noticia("economia", f"Una peste de las gallinas mata {muertas} aves en {len(hs)} patios de {m.get('nombre', 'la zona')}: "
                                           f"faltan huevos en el mercado.", x, y)
            if self.rng.random() < 0.003:
                hs = [h for h in self.hogares.values() if h.vivo and h.mercado == m_id and (h.cerdos or 0) > 0]
                n = sum(h.cerdos for h in hs)
                for h in hs:
                    h.cerdos, h.cerdo_sem = 0, 0.0
                if n >= 5:
                    x, y = (m["j"] + 0.5) * self.dx / 1000, (m["i"] + 0.5) * self.dx / 1000
                    self._noticia("economia", f"La peste porcina mata {n} cerdos de engorde en {m.get('nombre', 'la zona')}: "
                                           f"{len(hs)} familias pierden lo que llevaban invertido.", x, y)

    # ------------------------------------------------------------------ canalización del río
    def _canalizar(self):
        """El municipio canaliza el río donde cruza un casco con muchas casas: muros de piedra en las orillas del tramo
        urbano. Las casas protegidas (hasta ~110 m del canal) casi no se inundan con crecientes de menos de 100 años, y
        se pueden construir más cerca del río; pero el agua sale más rápido del tramo canalizado: aguas abajo (hasta
        2,5 km, en la zona inundable más baja) las crecientes llegan con más fuerza."""
        M = getattr(self, "municipio", None)
        if not M or M["tesoro"] < 1500 or self.semana - getattr(self, "ult_canal", -999) < 52:
            return
        from scipy.ndimage import distance_transform_edt
        hechos = {c["aid"] for c in self.canales}
        # primero el pueblo con más casas (la cabecera suele serlo)
        for aid, pl in sorted(self.planes.items(), key=lambda t: -len(self._ocupados(t[0]))):
            if aid in hechos:
                continue
            occ = self._ocupados(aid)
            if len(occ) < 25:
                continue
            px, py = [v * 1000 for v in self._centro_plaza(pl)]
            r = int(380 // self.dx)
            ci, cj = int(py // self.dx), int(px // self.dx)
            i0, i1, j0, j1 = max(0, ci - r), min(self.ny, ci + r + 1), max(0, cj - r), min(self.nx, cj + r + 1)
            yy, xx = np.mgrid[i0:i1, j0:j1]
            dpl = np.hypot((xx + 0.5) * self.dx - px, (yy + 0.5) * self.dx - py)
            casas = np.zeros(dpl.shape, bool)
            for k in occ:
                ii, jj = int(pl["y"][k] // self.dx) - i0, int(pl["x"][k] // self.dx) - j0
                if 0 <= ii < casas.shape[0] and 0 <= jj < casas.shape[1]:
                    casas[ii, jj] = True
            dcas = distance_transform_edt(~casas) * self.dx
            canal = self.agua[i0:i1, j0:j1] & (dpl < 330) & (dcas < 70)
            largo = float(canal.sum()) * self.dx * 0.8
            if largo < 60:
                continue
            costo = 6.0 * largo
            if M["tesoro"] < costo + 300:
                continue
            win = (slice(i0, i1), slice(j0, j1))
            self.canal_mask[win] |= canal
            dcan = distance_transform_edt(~canal) * self.dx
            prot = (dcan < 110) & (dpl < R_CASCO) & ~self.agua[win]
            self.canal_prot[win] |= prot
            # aguas abajo: lo inundable y más bajo que el canal, a menos de 2,5 km
            zmin = float(self.z[win][canal].min())
            R2 = int(2600 // self.dx)
            I0, I1, J0, J1 = max(0, ci - R2), min(self.ny, ci + R2 + 1), max(0, cj - R2), min(self.nx, cj + R2 + 1)
            big = np.zeros((I1 - I0, J1 - J0), bool)
            big[i0 - I0:i1 - I0, j0 - J0:j1 - J0] = canal
            dbig = distance_transform_edt(~big) * self.dx
            abajo = (dbig < 2500) & (self.inund100[I0:I1, J0:J1] > 0.05) & (self.z[I0:I1, J0:J1] < zmin - 0.5)
            abajo &= ~self.canal_prot[I0:I1, J0:J1]
            self.canal_abajo[I0:I1, J0:J1] |= abajo
            M["tesoro"] -= costo
            M["gasto_anio"] += costo
            self._sumar("gasto_municipal", costo)
            self.pool_materiales += 0.5 * costo
            self.ult_canal = self.semana
            a = next((a_ for a_ in self.asentamientos if a_["id"] == aid), None)
            nprot = sum(1 for k in occ if self.canal_prot[int(pl["y"][k] // self.dx), int(pl["x"][k] // self.dx)])
            self.canales.append({"aid": aid, "semana": self.semana, "largo_m": round(largo), "costo": round(costo),
                                 "celdas": [int((yy_ + i0) * self.nx + (xx_ + j0)) for yy_, xx_ in zip(*np.nonzero(canal))]})
            self._noticia("estado", f"El municipio canaliza el río a su paso por {a['nombre'] if a else 'el pueblo'}: "
                                    f"{largo:.0f} m de muros de piedra protegen {nprot} casas de las crecientes. Aguas abajo, "
                                    f"el agua llegará con más fuerza.", px / 1000, py / 1000)
            return

    def efecto_canal(self, d, T):
        """Profundidad de la creciente con los canales: casi nada en la zona protegida (si la creciente no pasa de 100
        años; si pasa, el agua rebosa los muros a la mitad) y un 35 % más aguas abajo."""
        if not getattr(self, "canales", None):
            return d
        d = np.where(self.canal_prot, d * (0.15 if T < 100 else 0.5), d)
        return np.where(self.canal_abajo, d * 1.35, d)

    # ------------------------------------------------------------------ árboles introducidos
    @staticmethod
    def _lindero(L):
        """Celdas en el borde de su lote, de un solo lado del lindero (la de arriba y la de la izquierda): una
        hilera de árboles por lindero, no dos."""
        m = np.zeros(L.shape, bool)
        m[:-1, :] |= L[:-1, :] != L[1:, :]
        m[:, :-1] |= L[:, :-1] != L[:, 1:]
        return m & (L >= 0)

    def _T_actual(self):
        return self.T0 + self.dT

    def _poner_arboles(self, mask, especie_de, cupos, prob, rng):
        """Siembra en los cupos vacíos (los primeros 'cupos') de las celdas de mask, con probabilidad prob.
        especie_de: arreglo (n,) con el índice de especie de cada celda. Devuelve cuántos."""
        ii, jj = np.nonzero(mask)
        if not len(ii):
            return 0
        a = self.arb[ii, jj, :cupos]
        nuevo = (a == 0) & (rng.random(a.shape) < prob)
        if not nuevo.any():
            return 0
        a[nuevo] = 2
        self.arb[ii, jj, :cupos] = a
        e = self.arb_esp[ii, jj, :cupos]
        e[nuevo] = np.broadcast_to(especie_de[:, None], e.shape)[nuevo]
        self.arb_esp[ii, jj, :cupos] = e
        return int(nuevo.sum())

    def _elegir(self, T, opciones, rng):
        """Especie para cada celda según su temperatura: opciones = [(nombre, peso)], filtradas por su rango."""
        idx = np.array([self.especies.index(n) for n, _ in opciones], np.uint8)
        w = np.array([[p if INTRO[n][0] <= t <= INTRO[n][1] else 0.0 for n, p in opciones] for t in np.round(T)], float)
        sinop = w.sum(axis=1) <= 0
        w[sinop] = 1.0
        c = (w / w.sum(axis=1, keepdims=True)).cumsum(axis=1)
        k = (rng.random((len(T), 1)) > c).sum(axis=1)
        return idx[np.minimum(k, len(opciones) - 1)], ~sinop

    def _sembrar_anio(self):
        rng = self.rng
        T = self._T_actual()
        n = 0
        # 1. frutales y árboles del solar
        sol = (self.uso == SOLAR) & ~getattr(self, "calle_mask", np.zeros_like(self.agua))
        if sol.any():
            t = T[sol]
            e, ok = self._elegir(t, [("mango", 3), ("naranjo", 3), ("guayabo", 2), ("aguacate", 3), ("urapán", 2), ("eucalipto", 1)], rng)
            m = sol.copy()
            m[sol] = ok
            n += self._poner_arboles(m, e[ok], 2, 0.3, rng)
        # 2. cercas vivas en los linderos de los potreros
        pot = self.uso == POTRERO
        L = self.lote_de
        lind = self._lindero(L) & pot & ~self.via_mask
        if lind.any():
            t = T[lind]
            e, ok = self._elegir(t, [("matarratón", 6), ("guayabo", 1), ("urapán", 3), ("eucalipto", 3)], rng)
            m = lind.copy()
            m[lind] = ok
            n += self._poner_arboles(m, e[ok], 2, 0.25, rng)
        # 3. plantaciones de pino y eucalipto en los rastrojos de tierra fría (uno de cada cinco lotes en descanso)
        ras = (self.uso == RASTROJO) & (L >= 0) & (T < 19) & (L % 5 == 0)
        if ras.any():
            e = np.where(L[ras] % 2 == 0, self.especies.index("pino pátula"), self.especies.index("eucalipto")).astype(np.uint8)
            n += self._poner_arboles(ras, e, 8, 0.6, rng)               # plantación: cupos llenos (3 x 3 m)
        self.intro_sembrados_anio = n

    def _regar_anio(self):
        """Los introducidos se riegan por semilla a la tierra abierta y los rastrojos cercanos (y el guayabo también a
        los potreros); los adultos (6 años o más) son los que dan semilla."""
        from scipy.ndimage import uniform_filter
        rng = self.rng
        T = self._T_actual()
        n = 0
        urb = getattr(self, "calle_mask", np.zeros_like(self.agua)) | getattr(self, "plaza_mask", np.zeros_like(self.agua))
        for nombre, (t0, t1, inv, alc) in INTRO.items():
            if inv <= 0:
                continue
            s = self.especies.index(nombre)
            adultos = ((self.arb >= 8) & (self.arb_esp == s)).sum(axis=2).astype(np.float32)
            if not adultos.any():
                continue
            r = max(1, int(round(alc / self.dx)))
            dens = uniform_filter(adultos, size=2 * r + 1, mode="constant")
            dest = np.isin(self.uso, (ABIERTO, RASTROJO, QUEMADO)).astype(np.float32)
            dest += 0.15 * (self.uso == BOSQUE)
            if nombre == "guayabo":
                dest += 0.4 * (self.uso == POTRERO)
            p = inv * np.minimum(1.0, dens) * dest * ((T >= t0) & (T <= t1)) * ~urb * ~self.via_mask
            m = p > 1e-4
            if not m.any():
                continue
            # cada cupo vacío de esas celdas nace con probabilidad p
            ii, jj = np.nonzero(m)
            a = self.arb[ii, jj]
            nace = (a == 0) & (rng.random(a.shape) < p[ii, jj][:, None])
            a[nace] = 2
            self.arb[ii, jj] = a
            ee = self.arb_esp[ii, jj]
            ee[nace] = s
            self.arb_esp[ii, jj] = ee
            n += int(nace.sum())
        self.intro_invasores_anio = n

    def _contar_intro(self):
        self.intro_n = int(((self.arb >= 2) & np.isin(self.arb_esp, self.intro_idx)).sum())

    def _anio_fase4(self):
        if not hasattr(self, "planes"):
            return
        self._sembrar_anio()
        self._regar_anio()
        self._contar_intro()

    # ------------------------------------------------------------------ lo que necesita la vista 3D
    def codigos_vista(self, win):
        """Códigos de vegetación 3D por celda para los árboles introducidos, las calles y la plaza (0 = sin cambio)."""
        out = np.zeros(self.uso[win].shape, np.uint8)
        if not hasattr(self, "planes"):
            return out
        arb, esp, uso = self.arb[win], self.arb_esp[win], self.uso[win]
        T = self._T_actual()[win]
        vivo = arb >= 2
        cuenta = {n: (vivo & (esp == self.especies.index(n))).sum(axis=2) for n in INTRO}
        tot = sum(cuenta.values())
        cal = T >= 19
        hay = tot >= 1
        L = self.lote_de[win]
        lind = self._lindero(L)
        pot = uso == POTRERO
        out[pot & hay & ~lind] = np.where(cal, V_POT_CAL, V_POT_FRI)[pot & hay & ~lind]
        out[pot & hay & lind] = np.where(cal, V_CERCA_CAL, V_CERCA_FRI)[pot & hay & lind]
        sol = (uso == SOLAR) & hay
        out[sol] = np.where(cal, V_SOL_CAL, V_SOL_FRI)[sol]
        monte = np.isin(uso, (BOSQUE, ABIERTO, RASTROJO, QUEMADO)) & (tot >= 2)
        euca = cuenta["eucalipto"] + cuenta["urapán"]
        pino = cuenta["pino pátula"]
        frut = cuenta["mango"] + cuenta["guayabo"] + cuenta["naranjo"] + cuenta["aguacate"] + cuenta["matarratón"]
        out[monte & (euca >= pino) & (euca >= frut)] = V_EUCA
        out[monte & (pino > euca) & (pino >= frut)] = V_PINO
        out[monte & (frut > euca) & (frut > pino)] = V_FRUTAL
        # patios del casco (lo que no es casa, calle ni plaza): prado con algún plátano o frutal, no el monte de antes
        patio = (L == URBANO) & np.isin(uso, (ABIERTO, BOSQUE, RASTROJO, QUEMADO)) & (out == 0)
        out[patio] = V_PATIO
        out[self.plaza_mask[win]] = V_PLAZA
        out[self.calle_mask[win]] = 255                                # calle: nada crece
        # cultivos: las plantas de cada uno; recién sembrado o arado, tierra sola
        cu = uso == CULTIVO
        if cu.any():
            cult = self.cult[win]
            etapa = self._etapas(L, cu)
            claves = list(self.E["cultivos"])
            for q, k in enumerate(claves):
                m = cu & (cult == q + 1)
                if not m.any():
                    continue
                cod = V_CULTIVO.get(k, 63)
                out[m] = cod
                if not self.E["cultivos"][k]["perenne"]:
                    out[m & (etapa < 0.12)] = 255
                    if k == "maiz":
                        out[m & (etapa >= 0.12) & (etapa < 0.45)] = V_MAIZ_TIERNO
        return out

    def _etapas(self, L, cu):
        """Etapa de cada celda cultivada: 0 recién sembrado, 1 lista para cosechar (perennes: crecidos)."""
        etapa = np.zeros(L.shape, np.float32)
        if not cu.any():
            return etapa
        ids, inv = np.unique(L[cu], return_inverse=True)
        val = np.zeros(len(ids), np.float32)
        for q, lid in enumerate(ids):
            val[q] = self._etapa_lote(self.lotes.get(int(lid)))
        etapa[cu] = val[inv.ravel()]
        return etapa

    def _etapa_lote(self, lt):
        if lt is None or lt.estado != "cultivo" or lt.cultivo is None:
            return 0.0
        cd = self.E["cultivos"][lt.cultivo]
        if cd["perenne"]:
            return min(1.0, (self.semana - lt.sembrado) / max(1.0, cd["ciclo_sem"])) if lt.sembrado >= 0 else 1.0
        return 1.0 - float(np.clip((lt.prox_cosecha - self.semana) / max(1.0, cd["ciclo_sem"]), 0, 1))

    def texturas_fincas(self, win):
        """Para pintar el suelo de las fincas en 3D, por celda:
        C (float, 0-1): cultivo anual, cultivo perenne, potrero, calle o plaza;
        D (uint8): lote (huella 1-255, 0 = sin lote), cultivo (índice de cult), etapa (0 recién sembrado - 255 listo
        para cosechar) y orientación de los surcos (0-255)."""
        uso, cult, L = self.uso[win], self.cult[win], self.lote_de[win]
        claves = list(self.E["cultivos"])
        anual = np.zeros(len(claves) + 1, bool)
        for q, k in enumerate(claves):
            anual[q + 1] = not self.E["cultivos"][k]["perenne"]
        cu = uso == CULTIVO
        C = np.zeros(uso.shape + (4,), np.float32)
        C[..., 0] = cu & anual[cult]
        C[..., 1] = cu & ~anual[cult]
        C[..., 2] = uso == POTRERO
        if hasattr(self, "calle_mask"):
            C[..., 3] = np.maximum(self.calle_mask[win], 0.5 * self.plaza_mask[win])
        D = np.zeros(uso.shape + (4,), np.uint8)
        lote = L >= 0
        D[..., 0] = np.where(lote, 1 + (L * 37 + 11) % 255, 0)
        D[..., 1] = cult
        D[..., 3] = (L * 89 + 7) % 256
        etapa = self._etapas(L, cu)
        D[..., 2] = np.clip(etapa * 255, 0, 255).astype(np.uint8)
        return C, D

    # ------------------------------------------------------------------ linderos suaves y cercas
    def _contornos_lotes(self, win):
        """Contorno suavizado de cada lote en la ventana: {lote: [(anillo (n, 2) en celdas de la ventana, exterior)]}.
        Marching squares sobre la máscara del lote (corta las esquinas de las celdas en diagonal) y dos pasadas de
        Chaikin: el lindero deja de ser una escalera de celdas de 10 m."""
        import contourpy
        L = self.lote_de[win]
        out = {}
        ids = np.unique(L[L >= 0])
        for lid in ids:
            ii, jj = np.nonzero(L == lid)
            i0, i1, j0, j1 = ii.min() - 1, ii.max() + 2, jj.min() - 1, jj.max() + 2
            m = np.zeros((i1 - i0, j1 - j0), np.float64)
            m[ii - i0, jj - j0] = 1.0
            anillos = contourpy.contour_generator(z=m, line_type="Separate").lines(0.5)
            res = []
            for a in anillos:
                if len(a) < 4:
                    continue
                for _ in range(2):                                         # Chaikin (anillo cerrado)
                    b = a[:-1] if np.allclose(a[0], a[-1]) else a
                    q_ = 0.75 * b + 0.25 * np.roll(b, -1, axis=0)
                    r_ = 0.25 * b + 0.75 * np.roll(b, -1, axis=0)
                    a = np.empty((2 * len(b), 2))
                    a[0::2], a[1::2] = q_, r_
                    a = np.vstack([a, a[:1]])
                x, y = a[:, 0] + j0, a[:, 1] + i0
                area = 0.5 * float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))
                res.append([np.column_stack([x, y]), area])
            if res:
                sgn = np.sign(max(res, key=lambda t: abs(t[1]))[1])
                out[int(lid)] = [(r[0], np.sign(r[1]) == sgn) for r in res]
        return out

    def _clase_lote(self, lt):
        """0 otro (descanso, roza), 1 anual, 2 perenne, 3 potrero."""
        if lt is None:
            return 0
        if lt.estado == "potrero":
            return 3
        if lt.estado == "cultivo" and lt.cultivo is not None:
            return 2 if self.E["cultivos"][lt.cultivo]["perenne"] else 1
        return 0

    def texturas_fincas_finas(self, win, sub=SUB_FINCAS):
        """Como texturas_fincas, pero a 'sub' píxeles por celda y con los lotes dibujados como polígonos suavizados."""
        from PIL import Image, ImageDraw
        from scipy.ndimage import zoom
        H, W = self.uso[win].shape
        cont = self._contornos_lotes(win)
        img = Image.new("I", (W * sub, H * sub), 0)
        dr = ImageDraw.Draw(img)
        orden = sorted(cont, key=lambda l: -len(self.lotes[l].celdas) if l in self.lotes else 0)
        for lid in orden:                                           # de mayor a menor: los chicos quedan encima
            for anillo, ext in sorted(cont[lid], key=lambda t: not t[1]):
                pts = [((x + 0.5) * sub, (y + 0.5) * sub) for x, y in anillo]
                if len(pts) >= 3:
                    dr.polygon(pts, fill=(lid + 1) if ext else 0)
        Lh = np.asarray(img, np.int64) - 1                          # -1 = sin lote
        claves = list(self.E["cultivos"])
        ids = np.unique(Lh[Lh >= 0])
        clase = np.zeros(len(ids), np.uint8)
        cultv = np.zeros(len(ids), np.uint8)
        etap = np.zeros(len(ids), np.float32)
        for q, lid in enumerate(ids):
            lt = self.lotes.get(int(lid))
            clase[q] = self._clase_lote(lt)
            if lt is not None and lt.estado == "cultivo" and lt.cultivo in claves:
                cultv[q] = claves.index(lt.cultivo) + 1
                etap[q] = self._etapa_lote(lt)
        pos = np.searchsorted(ids, np.maximum(Lh, 0)) if len(ids) else np.zeros(Lh.shape, int)
        hay = Lh >= 0
        cl = np.where(hay, clase[np.minimum(pos, len(ids) - 1)] if len(ids) else 0, 0)
        C = np.zeros(Lh.shape + (4,), np.float32)
        C[..., 0] = cl == 1
        C[..., 1] = cl == 2
        C[..., 2] = cl == 3
        if hasattr(self, "calle_mask"):
            urb = np.maximum(self.calle_mask[win], 0.5 * self.plaza_mask[win]).astype(np.float32)
            C[..., 3] = np.clip(zoom(urb, sub, order=1), 0, 1)[:H * sub, :W * sub]
        D = np.zeros(Lh.shape + (4,), np.uint8)
        D[..., 0] = np.where(hay, 1 + (Lh * 37 + 11) % 255, 0)
        if len(ids):
            D[..., 1] = np.where(hay, cultv[np.minimum(pos, len(ids) - 1)], 0)
            D[..., 2] = np.where(hay, np.clip(etap[np.minimum(pos, len(ids) - 1)] * 255, 0, 255), 0)
        D[..., 3] = np.where(hay, (Lh * 89 + 7) % 256, 0)
        return C, D

    def cercas(self, win):
        """Linderos de los lotes como polilíneas suavizadas [km], una sola vez por lindero: alambre de púas (tipo 0)
        alrededor de los potreros y seto bajo (tipo 1) entre cultivos."""
        cont = self._contornos_lotes(win)
        L = self.lote_de[win]
        H, W = L.shape
        y0c, x0c = win[0].start, win[1].start
        out = []
        for lid, anillos in cont.items():
            lt = self.lotes.get(lid)
            cl = self._clase_lote(lt)
            for anillo, ext in anillos:
                a = anillo
                d = np.diff(a, axis=0)
                ln = np.hypot(d[:, 0], d[:, 1]) + 1e-9
                nrm = np.column_stack([d[:, 1], -d[:, 0]]) / ln[:, None]
                mid = (a[:-1] + a[1:]) / 2
                # al otro lado: probar los dos sentidos y quedarse con el que no es este lote
                otro = []
                for sgn in (1, -1):
                    p = mid + sgn * 0.7 * nrm
                    jj = np.clip(np.round(p[:, 0]).astype(int), 0, W - 1)
                    ii = np.clip(np.round(p[:, 1]).astype(int), 0, H - 1)
                    otro.append(L[ii, jj])
                vec = np.where(otro[0] != lid, otro[0], otro[1])
                guardar = (vec < 0) | (vec > lid)
                if not guardar.any():
                    continue
                cl_otro = np.array([self._clase_lote(self.lotes.get(int(v))) if v >= 0 else 0 for v in vec])
                tipo = np.where((cl == 3) | (cl_otro == 3), 0, 1)
                k = 0
                while k < len(guardar):
                    if not guardar[k]:
                        k += 1
                        continue
                    t = tipo[k]
                    k1 = k
                    while k1 < len(guardar) and guardar[k1] and tipo[k1] == t:
                        k1 += 1
                    pts = a[k:k1 + 1]
                    xy = [[round((x + x0c + 0.5) * self.dx / 1000, 5), round((y + y0c + 0.5) * self.dx / 1000, 5)] for x, y in pts]
                    for tramo in self._cerca_sin_cruces(xy):
                        out.append({"t": int(t), "xy": tramo, "id": int(lid)})
                    k = k1
        return out

    def _cerca_sin_cruces(self, xy):
        """Parte una cerca donde pasaría por una vía, un sendero, el solar de una casa o el casco de un pueblo (la cerca
        se abre: portillo o lindero que no se cerca)."""
        P = np.asarray(xy, float) * 1000
        if len(P) < 2:
            return []
        # remuestreo cada 2 m para no saltarse un cruce
        Q = [P[0]]
        for p0, p1 in zip(P[:-1], P[1:]):
            n = max(1, int(np.hypot(*(p1 - p0)) / 2.0))
            for t in range(1, n + 1):
                Q.append(p0 + (p1 - p0) * t / n)
        Q = np.array(Q)
        ii = np.clip((Q[:, 1] // self.dx).astype(int), 0, self.ny - 1)
        jj = np.clip((Q[:, 0] // self.dx).astype(int), 0, self.nx - 1)
        malo = self._dvia(Q[:, 0], Q[:, 1]) < 1.5
        malo |= (self.uso[ii, jj] == SOLAR) | (self.lote_de[ii, jj] == URBANO)
        # ni a menos de 9 m de una casa (con su corredor, ramada o corral)
        clave = (id(self), self.semana, len(self.hogares))
        if _ARBOL_CASAS.get("clave") != clave:                  # (en memoria, no en la partida guardada)
            from scipy.spatial import cKDTree
            pts = [[c * 1000 for c in self.pos_casa(h)[:2]] for h in self.hogares.values() if h.vivo and h.casa >= 0]
            _ARBOL_CASAS.update(clave=clave, arbol=cKDTree(np.array(pts)) if pts else None)
        arbol = _ARBOL_CASAS["arbol"]
        if arbol is not None:
            malo |= arbol.query(Q)[0] < 9.0
        if hasattr(self, "calle_mask"):
            malo |= self.calle_mask[ii, jj] | self.plaza_mask[ii, jj]
        sd = getattr(self, "_senderos", (None, []))[1]
        if sd:
            S = np.asarray(sd, float) * 1000
            S5 = np.column_stack([S, np.full(len(S), 0.7)])
            cerca = (Q[:, 0].min() - 50 < np.maximum(S[:, 0], S[:, 2])) & (Q[:, 0].max() + 50 > np.minimum(S[:, 0], S[:, 2])) \
                & (Q[:, 1].min() - 50 < np.maximum(S[:, 1], S[:, 3])) & (Q[:, 1].max() + 50 > np.minimum(S[:, 1], S[:, 3]))
            if cerca.any():
                malo |= _dist_segs(Q[:, 0], Q[:, 1], S5[cerca]) < 1.2
        out, act = [], []
        for q, m in zip(Q, malo):
            if m:
                if len(act) >= 2:
                    out.append(act)
                act = []
            else:
                act.append([round(q[0] / 1000, 5), round(q[1] / 1000, 5)])
        if len(act) >= 2:
            out.append(act)
        return out

    def ganado_vista(self):
        """Cada res en un potrero de su dueño: en hato, alrededor de un punto que cambia cada semana."""
        out = []
        for h in self.hogares.values():
            if not h.vivo or not h.reses:
                continue
            pots = [self.lotes[l] for l in h.lotes if l in self.lotes and self.lotes[l].estado == "potrero"]
            if not pots:
                continue
            rg = np.random.default_rng((self.semilla * 31 + h.id * 131 + self.semana) % (2 ** 32))
            cel = np.concatenate([lt.celdas for lt in pots])
            if hasattr(self, "via_mask"):                       # ninguna res parada sobre una vía
                cel = cel[~self.via_mask.flat[cel]]
                if not len(cel):
                    continue
            centro = int(cel[int(rg.integers(0, len(cel)))])
            ci, cj = divmod(centro, self.nx)
            ii, jj = np.divmod(cel, self.nx)
            d = np.hypot(ii - ci, jj - cj)
            cerca = cel[np.argsort(d)[:max(4, min(len(cel), h.reses * 3))]]
            for q in range(min(h.reses, 60)):
                c = int(cerca[int(rg.integers(0, len(cerca)))])
                x, y = self._xy(c)
                x += float(rg.uniform(-0.45, 0.45)) * self.dx / 1000
                y += float(rg.uniform(-0.45, 0.45)) * self.dx / 1000
                out.append([round(x, 5), round(y, 5), h.id * 61 + q])
        return out
