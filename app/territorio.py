"""
Simulador de uso del territorio (fase 1): colonización de un mapa de orografía.

Llegan hogares por una puerta al mundo exterior, tumban monte (árboles reales: cada celda fina tiene cupos de árbol con
especie y edad), siembran según el piso térmico, comercian en mercados locales que se forman solos y exportan por la
puerta. Nacen, mueren, forman hogares nuevos, se van si les va mal. Los asentamientos aparecen donde se juntan las
casas y se nombran según su lugar. Todo va a series de tiempo y a un periódico de noticias.

Paso: una semana. Año 0, semana 0. Ver docs/territorio_diseno.md.
"""
from __future__ import annotations

import io
import json
import math
import os
import pickle
import threading
import time

import numpy as np

import territorio2 as T2
import territorio3 as T3
import territorio4 as T4
import territorio5 as T5
import territorio6 as T6
import territorio7 as T7
import territorio8 as T8
import territorio9 as T9
import territorio10 as T10
import territorio11 as T11

AQUI = os.path.dirname(os.path.abspath(__file__))
SEM_ANIO = 52

# usos del suelo de cada celda fina
BOSQUE, ABIERTO, RASTROJO, CULTIVO, POTRERO, SOLAR, AGUA, ROCA, ROZA = range(9)
DERRUMBE, MINA, QUEMADO = T2.DERRUMBE, T2.MINA, T2.QUEMADO
USOS = ("bosque", "abierto natural", "rastrojo", "cultivo", "potrero", "solar (casa)", "agua", "roca", "roza (tumbando)",
        "derrumbe", "mina", "quemado")
LIBRE_USOS = (BOSQUE, ABIERTO, RASTROJO, QUEMADO)
ES_LIBRE = np.zeros(256, bool)
ES_LIBRE[list(LIBRE_USOS)] = True

# temporadas de lluvia (régimen bimodal): peso de cada mes, media 1
ESTACION = np.array([0.55, 0.6, 1.0, 1.45, 1.35, 0.75, 0.6, 0.7, 1.0, 1.5, 1.45, 0.85])
ESTACION = ESTACION / ESTACION.mean()
SIEMBRA_MESES = {2, 3, 8, 9}                       # se siembra al empezar las lluvias

# El modelo de relieve fija los bordes del mapa a su nivel base, así que junto al borde el terreno puede caer en
# despeñadero. Solo se reserva una franja mínima (una o dos celdas): lo empinado ya lo descartan los filtros de pendiente
# de casas y lotes, y el resto del borde es territorio habitable como cualquier otro. La puerta va un poco adentro.
BORDE_M = 20.0
PUERTA_ADENTRO_M = 100.0
RADIO_FUNDADORES_KM = (0.6, 1.0, 1.6, 2.5)           # las familias de la semana 0 se quedan a esto de la puerta
# Pueblos: junto a cada puerta (estación, parada, puerto) nace un caserío que no se muere; y una parte de las familias
# con finca vive en el casco del pueblo más cercano si su finca les queda a pie.
CASCO_FRAC = 0.25               # fracción de las familias de la comarca de un pueblo que quiere vivir en el casco
CASCO_RADIO_KM = 3.5            # la comarca: familias con casa a menos de esto del centro
CASCO_FINCA_KM = 3.0            # la finca más lejana a menos de esto del pueblo (se va y se vuelve a pie)
CASCO_PROB_MES = 0.04           # probabilidad mensual de que una familia que cumple se decida a mudarse
R_CASCO_M = 400.0               # a menos de esto del centro ya se vive en el casco

COLOR_CULTIVO = {"maiz": (226, 196, 84), "frijol": (165, 112, 66), "yuca": (205, 182, 118), "platano": (118, 168, 58),
                 "papa": (186, 146, 104), "arracacha": (214, 204, 150), "hortalizas": (86, 172, 92), "cafe": (106, 58, 40),
                 "cacao": (150, 78, 48), "cana": (172, 204, 88), "tabaco": (192, 158, 68), "fique": (128, 150, 118)}


def cargar_epoca(ruta=None):
    with open(ruta or os.path.join(AQUI, "territorio_epoca.json"), encoding="utf-8") as f:
        return json.load(f)


def _trapecio(v, a, b, c, d):
    """1 entre b y c, baja lineal a 0 en a y d."""
    v = np.asarray(v, np.float32)
    sube = np.clip((v - a) / max(b - a, 1e-6), 0, 1)
    baja = np.clip((d - v) / max(d - c, 1e-6), 0, 1)
    return np.minimum(sube, baja)


def _mil(v):
    return f"{v:,.0f}".replace(",", ".")


def _gini(x):
    x = np.sort(np.asarray(x, float))
    n = len(x)
    if n < 2 or x.sum() <= 0:
        return 0.0
    i = np.arange(1, n + 1)
    return float((2 * (i * x).sum() / (n * x.sum())) - (n + 1) / n)


class Lote:
    __slots__ = ("id", "hogar", "celdas", "estado", "cultivo", "trabajo_rest", "sembrado", "prox_cosecha", "lluvia",
                 "lluvia_esp", "ultimo_uso", "ha", "insumos", "dano")

    def __init__(self, id_, hogar, celdas, ha):
        self.id, self.hogar, self.celdas, self.ha = id_, hogar, celdas, ha
        self.estado, self.cultivo, self.trabajo_rest = "tumbando", None, 0.0
        self.sembrado = self.prox_cosecha = -1
        self.lluvia = self.lluvia_esp = 0.0
        self.ultimo_uso = 0
        self.insumos = 0
        self.dano = 0.0


class Hogar:
    __slots__ = ("id", "apellido", "miembros", "dinero", "despensa", "casa", "lotes", "reses", "mulas", "herr_sem",
                 "semilla", "fertil", "bienestar", "sem_mal", "llego", "mercado", "arriero", "ingreso_sem", "comida_ratio",
                 "padres", "hijos_hogares", "libre", "contratado", "historia", "fundador", "vivo", "serv", "minero",
                 "carga_m", "carga_g", "espera_lote", "gallinas", "cerdos", "cerdo_sem", "deuda", "mora", "pescador", "ahorro", "banco", "acreedor", "tasa", "presta", "tasa_presta", "boga")

    def __init__(self, id_, apellido, semana):
        self.id, self.apellido = id_, apellido
        self.miembros = []
        self.dinero = 0.0
        self.despensa = {}
        self.casa = -1
        self.lotes = []
        self.reses = self.mulas = 0
        self.herr_sem = 0
        self.semilla = self.fertil = False
        self.bienestar, self.sem_mal = 0.7, 0
        self.llego = semana
        self.mercado = 0
        self.arriero = False
        self.ingreso_sem = 0.0
        self.comida_ratio = 1.0
        self.padres = []
        self.hijos_hogares = []
        self.libre = 0.0
        self.contratado = 0.0
        self.historia = []
        self.fundador = False
        self.vivo = True
        self.serv = {}
        self.minero = None
        self.carga_m = self.carga_g = 0.0
        self.espera_lote = -1
        self.gallinas = self.cerdos = 0
        self.cerdo_sem = 0.0
        self.deuda = 0.0
        self.mora = 0
        self.pescador = False
        self.ahorro = 0.0
        self.banco = None
        self.acreedor = None
        self.tasa = 0.0
        self.presta = False
        self.tasa_presta = 0.0
        self.boga = False


class Partida(T11.Fase11, T10.FichasSociedad, T10.Fase10, T9.Fase9, T8.Fase8, T7.Fase7, T6.Fase6, T5.Fase5, T2.Fase2, T3.Fase3, T4.Fase4):
    """Estado completo de una partida. Se avanza con paso(); todo lo aleatorio sale de self.rng (repetible)."""
    _ESTACION = ESTACION

    def __init__(self, tr, pid, form):
        self.E = cargar_epoca()
        self.mid, self.pid = tr["id"], pid
        self.form = dict(form)
        self.nombre = str(form.get("nombre") or "Partida")
        self.semilla = int(form.get("semilla", 1))
        self.rng = np.random.default_rng(self.semilla)
        self.semana = 0
        self.creada = time.time()
        self._preparar_terreno(tr)
        self._preparar_arboles()
        self._preparar_economia()
        # personas (listas paralelas)
        self.p_nombre, self.p_sexo, self.p_nac, self.p_hogar, self.p_vivo = [], [], [], [], []
        self.p_salud, self.p_padre, self.p_madre, self.p_pareja, self.p_muerte, self.p_causa = [], [], [], [], [], []
        self.p_llego, self.p_oficio = [], []
        self.hogares: dict[int, Hogar] = {}
        self.lotes: dict[int, Lote] = {}
        self.sig_hogar = self.sig_lote = 0
        self.asentamientos = []                    # dicts
        self.sig_asent = 0
        self.nombres_usados = set()
        self.noticias = []
        self.series = {}
        self.catalogo = []
        self.contador = {}                         # acumuladores de la semana (producción, muertes...)
        self.hitos = set()
        self.ver_mapa = 0
        self._init_fase2(tr)
        self._init_fase3(tr)
        self._init_fase4()
        # una partida nueva ya nace con el borde y las fincas de la versión actual: las migraciones de partidas viejas
        # (correr el borde, rehacer la forma de todas las fincas) no le aplican al cargarla
        self.borde_v = 1
        self.lotes_v = 3
        self.soldado_v = 1
        self.perfil_v = 1
        self._preparar_orillas(tr)
        self._catalogo_series()
        self._init_fase6()
        self._init_fase7()
        self._init_fase8()
        self._puertas_iniciales()
        self.puerto_auto_v = 1
        self.red11_v, self.cruces = 1, {}               # (fase 11: una sola red desde el comienzo)
        self._recalcular_transporte()
        if hasattr(self, "_pedir_acceso"):              # la vía que une la puerta con el mundo de afuera
            self._pedir_acceso()
        self.acceso_v = 1
        n0 = int(form.get("colonos_iniciales", 8))
        for _ in range(n0):
            self._llega_hogar(inicial=True)
        p = self.puertas[0]
        self._noticia("llegada", f"Llegan las primeras {n0} familias por {p['nombre']}. Traen semillas, herramientas y "
                                 f"provisiones para unas semanas.", p["x"], p["y"])

    def __getstate__(self):
        d = dict(self.__dict__)
        for k in ("apt", "_atr", "_atr_sem", "_arbol_segs", "_G_ida"):
            d.pop(k, None)
        return d

    def __setstate__(self, d):
        self.__dict__.update(d)
        self._aptitudes()

    # ------------------------------------------------------------------ terreno
    def _preparar_terreno(self, tr):
        res, c = tr["res"], tr["capas"]
        self.dx = float(res.params.dx)
        z = np.asarray(res.z, np.float32)
        self.ny, self.nx = z.shape
        self.Lx, self.Ly = self.nx * self.dx / 1000, self.ny * self.dx / 1000
        self.z = z
        self.cota = float(tr.get("parametros", {}).get("cota_agua", 0.0) or 0.0)
        self.T0 = np.asarray(res.temperatura if res.temperatura is not None else np.full(z.shape, 24.0), np.float32)
        P = res.precipitacion if res.precipitacion is not None else np.full(z.shape, 1.5)
        self.Pmm = (np.asarray(P, np.float32) * 1000.0)
        self.pend = np.asarray(c["pendiente"], np.float32)
        agua = np.asarray(c["rios"], bool).copy()
        if "lago_prof" in c:
            agua |= np.asarray(c["lago_prof"]) > 0.05
        if "oceano" in c:
            agua |= np.asarray(c["oceano"], bool)
        self.agua = agua
        self.lago = (np.asarray(c["lago_prof"]) > 0.05) if "lago_prof" in c else np.zeros(z.shape, bool)
        self.strahler = np.asarray(c["strahler"], np.int16)
        self.ancho_rio = np.asarray(c["ancho_cauce"], np.float32) if "ancho_cauce" in c else np.zeros(z.shape, np.float32)
        from orografia import BIOMAS
        self.BIOMAS = BIOMAS
        self.bioma = np.asarray(c["bioma"], np.uint8)
        veg = np.asarray(res.vegetacion if res.vegetacion is not None else np.full(z.shape, 0.6), np.float32)
        self.veg = veg
        roca = (self.bioma == BIOMAS.index("roca y suelo desnudo")) | (self.bioma == BIOMAS.index("nival")) | (self.pend > 1.3)
        self.uso = np.full(z.shape, ABIERTO, np.uint8)
        self.uso[roca] = ROCA
        self.uso[agua] = AGUA
        self.cult = np.zeros(z.shape, np.uint8)         # cultivo (índice + 1) de las celdas en cultivo
        self.lote_de = np.full(z.shape, -1, np.int32)
        # fertilidad potencial: sedimento y llanuras más fértiles, laderas y roca dura menos
        sed = np.asarray(res.sedimento, np.float32) if getattr(res, "sedimento", None) is not None else np.zeros(z.shape, np.float32)
        lit = np.asarray(res.litologia, np.int8) if getattr(res, "litologia", None) is not None else np.zeros(z.shape, np.int8)
        pot = 0.6 + 0.25 * np.tanh(np.maximum(sed, 0) / 2.0) - 0.25 * np.minimum(self.pend, 1.0) - 0.08 * (lit == 1) + 0.1 * veg
        self.fert_pot = np.clip(pot, 0.15, 1.0).astype(np.float32)
        self.fert = self.fert_pot.copy()
        from scipy.ndimage import distance_transform_edt
        self.dist_agua = (distance_transform_edt(~agua) * self.dx).astype(np.float32)
        # rejilla gruesa para decidir (~250 m)
        self.fc = max(1, int(round(self.E["asentamientos"]["celda_m"] / self.dx)))
        self.nyc, self.nxc = math.ceil(self.ny / self.fc), math.ceil(self.nx / self.fc)
        self.P_media = float(self.Pmm.mean())
        self.clima_e = 0.0                              # índice tipo El Niño / La Niña
        self.dT = 0.0
        self.lluvia_f = 1.0                             # lluvia de la semana / normal de la semana
        self.lluvia_hist = []
        self._aptitudes()

    def _borde_celdas(self):
        """Ancho en celdas de la franja del borde que no se habita (250 m, o menos en mapas chicos)."""
        L = min(self.nx, self.ny) * self.dx
        return max(1, int(math.ceil(min(BORDE_M, 0.06 * L) / self.dx)))

    def _interior(self, i0=0, i1=None, j0=0, j1=None):
        """Máscara (de la ventana dada) de las celdas fuera de la franja del borde."""
        b = self._borde_celdas()
        i1 = self.ny if i1 is None else i1
        j1 = self.nx if j1 is None else j1
        ii = np.arange(i0, i1)[:, None]
        jj = np.arange(j0, j1)[None, :]
        return (ii >= b) & (ii < self.ny - b) & (jj >= b) & (jj < self.nx - b)

    def _en_interior(self, i, j):
        b = self._borde_celdas()
        return b <= i < self.ny - b and b <= j < self.nx - b

    def _aptitudes(self):
        """Aptitud (0-1) de cada cultivo y del potrero en cada celda, con la temperatura de ahora (calentamiento). En la
        franja del borde (el despeñadero del modelo de relieve) es cero."""
        T = self.T0 + self.dT
        self.apt = {}
        dentro = self._interior().astype(np.float32)
        for k, cdef in list(self.E["cultivos"].items()) + [("potrero", self.E["potrero"])]:
            a = _trapecio(T, *cdef["T"]) * _trapecio(self.Pmm, *cdef["P"])
            s = np.clip(1.0 - (self.pend - 0.5 * cdef["pend_max"]) / (0.5 * cdef["pend_max"]), 0, 1)
            self.apt[k] = (a * s * dentro).astype(np.float32)

    def _gruesa(self, a, modo="media"):
        f = self.fc
        py, px = self.nyc * f - self.ny, self.nxc * f - self.nx
        b = np.pad(a, ((0, py), (0, px)), mode="edge").reshape(self.nyc, f, self.nxc, f)
        return b.mean(axis=(1, 3)) if modo == "media" else b.sum(axis=(1, 3))

    # ------------------------------------------------------------------ árboles reales
    def _preparar_arboles(self):
        A = self.E["arboles"]
        K = int(A["cupos"])
        self.K = K
        esp = []
        for lst in A["especies_por_bioma"].values():
            for nombre, _ in lst:
                if nombre not in esp:
                    esp.append(nombre)
        self.especies = esp
        dens = np.zeros(self.bioma.shape, np.float32)
        self.arb_esp = np.zeros((self.ny, self.nx, K), np.uint8)
        for nb, d in A["densidad_por_bioma"].items():
            if nb in self.BIOMAS:
                dens[self.bioma == self.BIOMAS.index(nb)] = d
        dens *= np.clip(self.veg * 1.2, 0, 1)
        dens[(self.uso == AGUA) | (self.uso == ROCA)] = 0
        vivo = self.rng.random((self.ny, self.nx, K), dtype=np.float32) < dens[..., None]
        edad = self.rng.integers(3, 140, size=(self.ny, self.nx, K), dtype=np.int16)
        self.arb = np.where(vivo, np.minimum(edad + 2, 255), 0).astype(np.uint8)   # 0 vacío, 1 tocón, >=2 edad+2
        for nb, lst in A["especies_por_bioma"].items():
            if nb not in self.BIOMAS:
                continue
            m = self.bioma == self.BIOMAS.index(nb)
            n = int(m.sum())
            if not n:
                continue
            w = np.array([p for _, p in lst], float)
            idx = np.array([esp.index(s) for s, _ in lst], np.uint8)
            self.arb_esp[m] = idx[self.rng.choice(len(lst), size=(n, K), p=w / w.sum())]
        self.dens_bioma = dens
        n_vivos = (self.arb >= 2).sum(axis=2)
        self.uso[(self.uso == ABIERTO) & (n_vivos >= 3)] = BOSQUE
        self.talados_sem = 0
        self.regenerados_anio = 0

    def _talar(self, celdas):
        """Tumba los árboles de esas celdas (quedan tocones). Devuelve (árboles, m³ de madera)."""
        i, j = np.divmod(celdas, self.nx)
        a = self.arb[i, j]
        vivos = a >= 2
        n = int(vivos.sum())
        edad = np.where(vivos, a.astype(np.float32) - 2, 0)
        A = self.E["arboles"]
        vol = float((A["madera_m3_arbol_adulto"] * np.clip(edad / A["edad_adulto"], 0.05, 2.0) ** 1.3 * vivos).sum())
        self.arb[i, j] = np.where(vivos, 1, a)
        self.talados_sem += n
        return n, vol

    def _anio_arboles(self):
        """Una vez al año: los árboles crecen, algunos mueren, los tocones se pudren y el monte se regenera donde
        nadie cultiva (más cerca del bosque, más rápido)."""
        A = self.E["arboles"]
        a = self.arb
        vivo = a >= 2
        r = self.rng.random(a.shape, dtype=np.float32)
        a[vivo & (a < 255)] += 1
        muere = vivo & (r < A["mortalidad_anio"])
        a[muere] = 1
        pudre = (a == 1) & (r > 0.85)
        a[pudre] = 0
        # regeneración: celdas sin uso humano activo
        n_viv = (a >= 2).sum(axis=2).astype(np.float32)
        bosque_c = self._gruesa(n_viv / self.K)
        vecino = np.repeat(np.repeat(bosque_c, self.fc, 0), self.fc, 1)[:self.ny, :self.nx]
        puede = np.isin(self.uso, (BOSQUE, ABIERTO, RASTROJO)) & (self.dens_bioma > 0) & (self.lote_de != T4.URBANO)
        p = (A["regeneracion_anio"] * (0.3 + vecino) * np.minimum(1, self.dens_bioma * 1.5))
        p = np.where(puede, p, 0)[..., None]
        r2 = self.rng.random(a.shape, dtype=np.float32)
        nace = (a == 0) & (r2 < p) & (r2 < self.dens_bioma[..., None])
        a[nace] = 2
        self.regenerados_anio = int(nace.sum())
        n_viv = (a >= 2).sum(axis=2)
        # el rastrojo sin dueño con árboles vuelve a ser monte
        self.uso[(self.uso == RASTROJO) & (self.lote_de < 0) & (n_viv >= 4)] = BOSQUE
        self.uso[(self.uso == ABIERTO) & (n_viv >= 4)] = BOSQUE
        # fertilidad: se recupera bajo monte y rastrojo (13 % de lo que le falta cada año: un barbecho de 5 a 8 años
        # devuelve casi toda la fertilidad); el cultivo en ladera la erosiona
        rec = np.isin(self.uso, (BOSQUE, RASTROJO, ABIERTO))
        self.fert = np.where(rec, self.fert + 0.13 * (self.fert_pot - self.fert), self.fert)
        ero = (self.uso == CULTIVO)
        self.fert = np.where(ero, self.fert - 0.02 * np.minimum(self.pend, 1.0), self.fert).astype(np.float32)
        np.clip(self.fert, 0.05, 1.0, out=self.fert)

    # ------------------------------------------------------------------ economía y puertas
    def _preparar_economia(self):
        B = self.E["bienes"]
        self.bienes = list(B)
        self.comidas = [g for g in self.bienes if B[g]["grupo"] == "comida"]
        self.exportables = [g for g in self.bienes if B[g]["grupo"] == "exportacion"]
        self.p_ext = {g: float(B[g]["precio"]) for g in self.bienes}
        self.x_ext = {g: 0.0 for g in self.bienes}     # desviación logarítmica del precio externo
        vol = {"estable": 0.6, "volatil": 1.6}.get(str(self.form.get("precios", "volatil")), 1.0)
        self.vol_precios = vol
        self.salario = 1.0
        self.pool_transporte = 0.0
        self.pool_arrieros_anio = 0.0

    def _puertas_iniciales(self):
        self.puertas = []
        px, py = self.form.get("puerta_x"), self.form.get("puerta_y")
        if (px is None or py is None) and hasattr(self, "_elegir_puerta_inicial"):
            # fase 7: la mejor salida del mapa (puerto si hay mar o río navegable, o la tierra del borde más baja y plana)
            el = self._elegir_puerta_inicial()
            if el is not None:
                i, j, tipo, E = el
                nom = self._nombre_lugar(i, j, puerta=True)
                self.puertas.append({"id": 0, "i": int(i), "j": int(j), "x": (j + 0.5) * self.dx / 1000,
                                     "y": (i + 0.5) * self.dx / 1000, "tipo": tipo,
                                     "nombre": f"{T7.TIPOS_PUERTA[tipo]} de {nom}", "lugar": nom, "E": float(E)})
                return
        if px is not None and py is not None:
            i = int(np.clip(float(py) * 1000 / self.dx, 0, self.ny - 1))
            j = int(np.clip(float(px) * 1000 / self.dx, 0, self.nx - 1))
            i, j = self._tierra_cerca(i, j)
            # en 'auto' (o 'puerto'), junto a agua navegable que sale del mapa la puerta es un puerto en la orilla
            if str(self.form.get("tipo_puerta", "auto")) in ("auto", "puerto") and hasattr(self, "_puerto_junto"):
                pj = self._puerto_junto(i, j)
                if pj is not None:
                    i, j, tipo, E = pj
                    nom = self._nombre_lugar(i, j, puerta=True)
                    self.puertas.append({"id": 0, "i": int(i), "j": int(j), "x": (j + 0.5) * self.dx / 1000,
                                         "y": (i + 0.5) * self.dx / 1000, "tipo": tipo,
                                         "nombre": f"{T7.TIPOS_PUERTA[tipo]} de {nom}", "lugar": nom, "E": float(E)})
                    self.puerto_auto_v = 1
                    return
        else:
            borde = np.zeros(self.z.shape, bool)
            borde[[0, -1], :] = True
            borde[:, [0, -1]] = True
            ok = borde & (self.uso != AGUA) & (self.uso != ROCA) & (self.pend < 0.6)
            if not ok.any():
                ok = borde & (self.uso != AGUA)
            puerto = not ok.any()
            if puerto:
                # isla: el borde es todo mar; la gente llega por barco a la costa más cercana al borde
                tierra = (self.uso != AGUA) & (self.uso != ROCA) & (self.pend < 0.6)
                if not tierra.any():
                    tierra = self.uso != AGUA
                ii, jj = np.nonzero(tierra)
                dist = np.minimum.reduce([ii, jj, self.ny - 1 - ii, self.nx - 1 - jj])
                q = int(np.argmin(dist))
                i, j = int(ii[q]), int(jj[q])
            else:
                zz = np.where(ok, self.z, np.inf)
                i, j = np.unravel_index(int(np.argmin(zz)), zz.shape)
        puerto = locals().get("puerto", False)
        if not puerto:
            i, j = self._puerta_adentro(int(i), int(j))
        tipo = str(self.form.get("tipo_puerta", "parada"))
        if tipo not in ("parada", "terminal", "estacion"):
            tipo = "parada"
        if puerto:
            tipo = "puerto_mar"
        base = T7.TIPOS_PUERTA.get(tipo, "Parada de mulas")
        nom = self._nombre_lugar(i, j, puerta=True)
        self.puertas.append({"id": 0, "i": int(i), "j": int(j), "x": (j + 0.5) * self.dx / 1000, "y": (i + 0.5) * self.dx / 1000,
                             "tipo": tipo, "nombre": f"{base} de {nom}", "lugar": nom})
        if hasattr(self, "_E_de_punto"):
            self.puertas[-1]["E"] = self._E_de_punto(int(i), int(j), tipo)

    def _puerta_adentro(self, i, j):
        """La puerta no va en el borde mismo (ahí el relieve cae en despeñadero y ningún camino llega): va en la tierra
        firme más cercana a 400 m o más del borde, poco empinada, sin agua ni roca."""
        b = max(int(math.ceil(min(PUERTA_ADENTRO_M, 0.1 * min(self.nx, self.ny) * self.dx) / self.dx)), self._borde_celdas() + 2)
        r = max(3 * b, int(math.ceil(1500.0 / self.dx)))     # se busca tierra firme hasta ~1,5 km a la redonda
        i0, i1, j0, j1 = max(0, i - r), min(self.ny, i + r + 1), max(0, j - r), min(self.nx, j + r + 1)
        yy, xx = np.mgrid[i0:i1, j0:j1]
        dentro = (yy >= b) & (yy < self.ny - b) & (xx >= b) & (xx < self.nx - b)
        firme = (self.uso[i0:i1, j0:j1] != AGUA) & (self.uso[i0:i1, j0:j1] != ROCA)
        for lim in (0.25, 0.45, 0.8, 9.0):
            ok = dentro & firme & (self.pend[i0:i1, j0:j1] < lim)
            if ok.any():
                d = np.where(ok, (yy - i) ** 2 + (xx - j) ** 2, np.inf)
                q = int(np.argmin(d))
                return i0 + q // (j1 - j0), j0 + q % (j1 - j0)
        return int(np.clip(i, b, self.ny - 1 - b)), int(np.clip(j, b, self.nx - 1 - b))

    def _tierra_cerca(self, i, j):
        r = 1
        while r < 200:
            i0, i1, j0, j1 = max(0, i - r), min(self.ny, i + r + 1), max(0, j - r), min(self.nx, j + r + 1)
            w = (self.uso[i0:i1, j0:j1] != AGUA) & (self.uso[i0:i1, j0:j1] != ROCA)
            if w.any():
                a, b = np.argwhere(w)[0]
                return i0 + a, j0 + b
            r *= 2
        return i, j

    def _recalcular_transporte(self):
        """Costo de llevar 1 kg desde cada celda gruesa a cada mercado (puertas y veredas en adelante), por el monte o
        por trocha: Dijkstra en la rejilla gruesa con un costo por km que sube con la pendiente y el bosque."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        M = self.E["mercado"]
        pend_c = self._gruesa(np.minimum(self.pend, 2.0))
        bos_c = self._gruesa((self.uso == BOSQUE).astype(np.float32))
        agua_c = self._gruesa(self.lago.astype(np.float32))
        roca_c = self._gruesa((self.uso == ROCA).astype(np.float32))
        k = 1 + M["pendiente_factor"] * pend_c + M["monte_factor"] * bos_c + 25 * agua_c + 4 * roca_c
        ny, nx = k.shape
        idx = np.arange(ny * nx).reshape(ny, nx)
        filas, cols, pesos = [], [], []
        lado = self.fc * self.dx / 1000
        for di, dj in ((0, 1), (1, 0), (1, 1), (1, -1)):
            a = idx[max(0, -di):ny - max(0, di), max(0, -dj):nx - max(0, dj)]
            b = idx[max(0, di):ny - max(0, -di) or None, max(0, dj):nx - max(0, -dj) or None]
            ka = k.ravel()[a.ravel()]
            kb = k.ravel()[b.ravel()]
            w = 0.5 * (ka + kb) * lado * math.hypot(di, dj) * self._factores_aristas(a.ravel(), b.ravel())
            filas += [a.ravel(), b.ravel()]
            cols += [b.ravel(), a.ravel()]
            pesos += [w, w]
        G = coo_matrix((np.concatenate(pesos), (np.concatenate(filas), np.concatenate(cols))), shape=(ny * nx, ny * nx)).tocsr()
        self._G = G
        mercados = [{"tipo": "puerta", "ref": p["id"], "i": p["i"], "j": p["j"], "nombre": p["nombre"]} for p in self.puertas]
        nivel_m = [n for n, _ in self.E["asentamientos"]["niveles"]].index(self.E["asentamientos"]["mercado_desde"])
        for a in self.asentamientos:
            if a["vivo"] and a["nivel"] >= nivel_m:
                mercados.append({"tipo": "pueblo", "ref": a["id"], "i": a["i"], "j": a["j"], "nombre": a["nombre"]})
        fuentes = [int((m["i"] // self.fc) * nx + m["j"] // self.fc) for m in mercados]
        D, self.pred = dijkstra(G, indices=fuentes, return_predecessors=True)   # [mercado, celda] km equivalentes
        tarifa = self._tarifa()
        self.km_mercado = D
        self.c_puerta = D[0].reshape(ny, nx) * tarifa        # $/kg a la puerta principal
        if len(self.puertas) > 1:
            self.c_puerta = np.minimum.reduce([D[q].reshape(ny, nx) for q in range(len(self.puertas))]) * tarifa
        self.mercado_de = np.argmin(D, axis=0).reshape(ny, nx)
        self.c_mercado = D.min(axis=0).reshape(ny, nx) * tarifa
        # costo de cada mercado a la puerta y precios locales
        viejos = getattr(self, "mercados", [])
        previos = {(m["tipo"], m["ref"]): m for m in viejos}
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

    def _mercado_celda(self, flat):
        i, j = divmod(int(flat), self.nx)
        return self.mercado_de[i // self.fc, j // self.fc]

    def _cmerc(self, flat):
        i, j = divmod(int(flat), self.nx)
        return float(self.c_mercado[i // self.fc, j // self.fc])

    def _cpuerta(self, flat):
        i, j = divmod(int(flat), self.nx)
        return float(self.c_puerta[i // self.fc, j // self.fc])

    def _limites(self, m, g):
        """Precio mínimo (exportar a la puerta) y máximo (traer de afuera) de un bien en el mercado m."""
        B = self.E["bienes"][g]
        t = m["c_puerta"] * B.get("kg_unidad", 1.0)
        bajo = max(0.01 * self.p_ext[g], self.p_ext[g] - t)
        alto = self.p_ext[g] * (1 + self.E["mercado"]["margen_importacion"]) + t
        if B["grupo"] in ("exportacion", "mineria"):
            alto = bajo
        return bajo, alto

    # ------------------------------------------------------------------ personas y hogares
    def _nueva_persona(self, sexo, edad_anios, hogar, padre=-1, madre=-1, apellido=""):
        N = self.E["nombres"]
        nombre = str(self.rng.choice(N["hombres"] if sexo == 0 else N["mujeres"]))
        pid = len(self.p_nombre)
        self.p_nombre.append(f"{nombre} {apellido}".strip())
        self.p_sexo.append(sexo)
        self.p_nac.append(self.semana - int(edad_anios * SEM_ANIO + self.rng.integers(0, SEM_ANIO)))
        self.p_hogar.append(hogar)
        self.p_vivo.append(True)
        self.p_salud.append(1.0)
        self.p_padre.append(padre)
        self.p_madre.append(madre)
        self.p_pareja.append(-1)
        self.p_muerte.append(-1)
        self.p_causa.append("")
        self.p_llego.append(self.semana)
        self.p_oficio.append("")
        if hasattr(self, "p_herido"):
            self.p_herido.append(0)
            self.p_preso.append(-1)
        if hasattr(self, "p_esc"):                       # fase 10: escolaridad, religiosidad, cargo...
            self._persona_extra(pid, padre, madre)
        return pid

    def _ape1(self, p):
        """Primer apellido de la persona p (el nombre es «Nombre Apellido1 [Apellido2]»)."""
        t = self.p_nombre[p].split()
        return t[1] if len(t) > 1 else ""

    def edad(self, p):
        return (self.semana - self.p_nac[p]) / SEM_ANIO

    def _nuevo_hogar(self, apellido):
        h = Hogar(self.sig_hogar, apellido, self.semana)
        self.hogares[h.id] = h
        self.sig_hogar += 1
        return h

    def _llega_hogar(self, inicial=False):
        L, N = self.E["llegadas"], self.E["nombres"]
        ape = str(self.rng.choice(N["apellidos"]))
        h = self._nuevo_hogar(ape)
        h.fundador = inicial or self.semana < SEM_ANIO * 2
        ape_m = str(self.rng.choice(N["apellidos"]))
        padre = self._nueva_persona(0, float(self.rng.uniform(19, 42)), h.id, apellido=f"{ape} {self.rng.choice(N['apellidos'])}")
        madre = self._nueva_persona(1, float(self.rng.uniform(17, 38)), h.id, apellido=f"{ape_m} {self.rng.choice(N['apellidos'])}")
        self.p_pareja[padre], self.p_pareja[madre] = madre, padre
        h.miembros = [padre, madre]
        n_hijos = int(self.rng.integers(0, L["hijos_max"] + 1))
        ed_m = self.edad(madre)
        for _ in range(n_hijos):
            e = float(self.rng.uniform(0, max(0.5, min(16, ed_m - 16))))
            h.miembros.append(self._nueva_persona(int(self.rng.integers(0, 2)), e, h.id, padre, madre, f"{ape} {ape_m}"))
        h.dinero = float(np.exp(math.log(L["dinero_mediana"]) + L["dinero_sigma"] * self.rng.standard_normal()))
        h.mulas = int(self.rng.random() < 0.4)
        h.despensa = {"maiz": 120.0 + 25 * len(h.miembros), "frijol": 30.0, "panela": 10.0}
        p = self.puertas[0]
        casa = None
        if inicial:
            # las primeras familias se quedan juntas cerca de la puerta, para ayudarse (a 1 km; si no hay tierra, más allá)
            for r_ in RADIO_FUNDADORES_KM:
                casa = self._buscar_sitio(p["i"] * self.nx + p["j"], radio_km=r_, cerca_de=p["i"] * self.nx + p["j"])
                if casa is not None:
                    break
        if casa is None:
            casa = self._buscar_sitio(p["i"] * self.nx + p["j"], radio_km=None)
        if casa is None:
            self._se_va(h, "no encontró tierra")
            return None
        self._poner_casa(h, casa)
        h.historia.append((self.semana, f"Llega por {p['nombre']} con {len(h.miembros)} personas y ${h.dinero:.0f}."))
        self.contador["llegadas"] = self.contador.get("llegadas", 0) + len(h.miembros)
        return h

    def _poner_casa(self, h, flat):
        flat = self._casa_urbana(h, flat)              # en el casco: un lote del plano; en el campo: fuera de las vías
        i, j = divmod(int(flat), self.nx)
        i0, i1, j0, j1 = max(0, i - 1), min(self.ny, i + 2), max(0, j - 1), min(self.nx, j + 2)
        w = self.uso[i0:i1, j0:j1]
        libre = ES_LIBRE[w] & np.isin(self.lote_de[i0:i1, j0:j1], (-1, T4.URBANO))
        if hasattr(self, "calle_mask"):
            libre &= ~self.calle_mask[i0:i1, j0:j1] & ~self.plaza_mask[i0:i1, j0:j1]
        celdas = (np.argwhere(libre) + [i0, j0])
        if len(celdas):
            self._talar(celdas[:, 0] * self.nx + celdas[:, 1])
            self.uso[celdas[:, 0], celdas[:, 1]] = SOLAR
        h.casa = int(flat)
        h.mercado = int(self._mercado_celda(flat))
        if hasattr(self, "predios"):                       # la casa queda registrada a nombre de la familia
            self.predios[int(flat)] = h.id

    def _buscar_sitio(self, desde, radio_km=None, cerca_de=None):
        """Celda para una casa nueva. Sin radio: la mejor zona de colonización de todo el mapa (frontera), con algo de
        azar. Con radio: cerca de 'cerca_de' (los padres)."""
        score = self._atractivo()
        if radio_km is None and hasattr(self, "_peso_entrada"):
            score = score * self._peso_entrada()            # la colonización entra por la puerta (fase 7)
        if radio_km is not None and cerca_de is not None:
            ci, cj = divmod(int(cerca_de), self.nx)
            yy, xx = np.mgrid[0:self.nyc, 0:self.nxc]
            d = np.hypot((yy + 0.5) * self.fc - ci, (xx + 0.5) * self.fc - cj) * self.dx / 1000
            score = np.where(d <= radio_km, score, 0)
        if score.max() <= 0:
            return None
        s = score.ravel()
        p = s ** 3
        p = p / p.sum()
        for _ in range(6):
            c = int(self.rng.choice(len(s), p=p))
            ci, cj = divmod(c, self.nxc)
            i0, j0 = ci * self.fc, cj * self.fc
            i1, j1 = min(self.ny, i0 + self.fc), min(self.nx, j0 + self.fc)
            libre = (ES_LIBRE[self.uso[i0:i1, j0:j1]] & (self.lote_de[i0:i1, j0:j1] == -1)
                     & (self.pend[i0:i1, j0:j1] < 0.45) & self._interior(i0, i1, j0, j1))
            if not libre.any():
                continue
            # cerca del agua y en lo menos empinado
            costo = self.pend[i0:i1, j0:j1] * 3 + np.minimum(self.dist_agua[i0:i1, j0:j1], 600) / 300 \
                + self.rng.random(libre.shape) * 0.5
            if hasattr(self, "memoria"):
                costo = costo + 4 * self.memoria["inundacion"][ci, cj] * (self.inund100[i0:i1, j0:j1] > 0.2) \
                    + 3 * self.memoria["deslizamiento"][ci, cj] * self.sus0[i0:i1, j0:j1]
            costo = np.where(libre, costo, np.inf)
            a, b = np.unravel_index(int(np.argmin(costo)), costo.shape)
            return (i0 + a) * self.nx + (j0 + b)
        return None

    def _atractivo(self):
        """Puntaje de cada celda gruesa para irse a vivir: tierra libre y apta, cerca de un mercado."""
        if self.semana - getattr(self, "_atr_sem", -99) < 4:
            return self._atr
        libre = (ES_LIBRE[self.uso] & (self.lote_de == -1)).astype(np.float32)
        mejor = np.zeros((self.nyc, self.nxc), np.float32)
        for k, cdef in self.E["cultivos"].items():
            B = self.E["bienes"][cdef["producto"]]
            precio = self.p_ext[cdef["producto"]]
            v = self._gruesa(self.apt[k] * self.fert * libre) * cdef["rend_kg_ha"] * precio / cdef["jornales_ha"]
            neto = v - self.c_puerta * cdef["rend_kg_ha"] / cdef["jornales_ha"] * (0.6 if B["grupo"] == "comida" else 1)
            mejor = np.maximum(mejor, neto)
        frac = self._gruesa(libre)
        pob = self._gruesa(self.uso == SOLAR, "suma")
        social = 1 + 0.15 * np.minimum(pob, 6)
        apiñado = 1 / (1 + 0.03 * pob ** 2)
        s = np.maximum(mejor, 0) * np.sqrt(frac) * social * apiñado
        if hasattr(self, "memoria"):                   # donde ya pasó algo, la gente lo piensa dos veces
            s = s * (1 - 0.7 * self.memoria["inundacion"] * self.inund_c) * (1 - 0.5 * self.memoria["deslizamiento"] * self.sus_c)
        s[frac < 0.15] = 0
        self._atr, self._atr_sem = s.astype(np.float64), self.semana
        return self._atr

    def _se_va(self, h, motivo):
        if not h.vivo:
            return
        n = 0
        for p in h.miembros:
            if self.p_vivo[p]:
                self.p_vivo[p] = False
                self.p_causa[p] = "se fue"
                self.p_muerte[p] = self.semana
                n += 1
        self.contador["salidas"] = self.contador.get("salidas", 0) + n
        self._soltar_tierra(h)
        h.vivo = False
        h.historia.append((self.semana, f"Se va del territorio: {motivo}."))
        self.contador["hogares_se_van"] = self.contador.get("hogares_se_van", 0) + 1

    def _soltar_tierra(self, h, a_hogar=None):
        for lid in list(h.lotes):
            lt = self.lotes[lid]
            if a_hogar is not None:
                lt.hogar = a_hogar.id
                a_hogar.lotes.append(lid)
                continue
            i, j = np.divmod(lt.celdas, self.nx)
            self.lote_de[i, j] = -1
            self.uso[i, j] = np.where(np.isin(self.uso[i, j], (CULTIVO, POTRERO, ROZA)), RASTROJO, self.uso[i, j])
            self.cult[i, j] = 0
            del self.lotes[lid]
        h.lotes = []
        if h.casa >= 0 and a_hogar is None:
            i, j = divmod(h.casa, self.nx)
            w = self.uso[max(0, i - 1):i + 2, max(0, j - 1):j + 2]
            w[w == SOLAR] = RASTROJO
        self.ver_mapa += 1

    # ------------------------------------------------------------------ lotes
    def _capacidad(self, h):
        """Jornales por semana que el hogar puede poner en el campo."""
        Tb = self.E["trabajo"]
        j = 0.0
        for p in h.miembros:
            if not self.p_vivo[p] or self.p_herido[p] > 0 or self.p_preso[p] > self.semana:
                continue
            e = self.edad(p)
            base = Tb["jornales_adulto_sem"] if 15 <= e < 60 else Tb["jornales_joven_sem"] if (10 <= e < 15 or 60 <= e < 72) else 0
            if base and hasattr(self, "p_esc"):              # estudia, tiene un puesto, está embarazada (fase 10)
                base *= self._factor_jornal(p)
            j += base * (0.4 + 0.6 * self.p_salud[p])
        herr = 1.0 if h.herr_sem < Tb["vida_herramientas_sem"] else Tb["sin_herramientas"]
        if hasattr(self, "p_esc"):
            escuela = self._factor_escolaridad(h)               # lo que la gente aprendió en la escuela
        else:
            escuela = 1.05 if getattr(h, "serv", {}).get("escuela") else 1.0
        return j * (1 - Tb["fraccion_casa"]) * herr * escuela

    def _carga(self, h):
        """Jornales por semana que piden los lotes del hogar."""
        c = 0.0
        for lid in h.lotes:
            lt = self.lotes[lid]
            if lt.estado == "cultivo":
                c += self.E["cultivos"][lt.cultivo]["jornales_ha"] * lt.ha / (self.E["cultivos"][lt.cultivo]["ciclo_sem"]
                                                                              if not self.E["cultivos"][lt.cultivo]["perenne"] else 52)
            elif lt.estado == "potrero":
                c += self.E["potrero"]["jornales_ha"] * lt.ha / 52
        return c

    def _abrir_lote(self, h, uso_obj):
        """Escoge dónde abrir un lote nuevo cerca de la casa y qué sembrar. uso_obj: 'comida', 'venta' o 'potrero'."""
        if getattr(h, "espera_lote", -1) > self.semana:
            return None
        lt = self._abrir_lote_(h, uso_obj)
        if lt is None:
            # con hambre se vuelve a buscar pronto; sin apuro, en medio año
            h.espera_lote = self.semana + (8 if getattr(h, "comida_ratio", 1.0) < 0.85 else 26)
        return lt

    def _crecer_lote(self, si, sj, n_obj, valida, prefer=None):
        """Celdas de un lote que crece desde (si, sj): de la más 'cercana' a la más lejana según una distancia elíptica
        (alargada 1-1,8 veces a lo largo de las curvas de nivel; en lo plano, con una orientación al azar) más un ruido
        fijo por celda, que deja el borde irregular. 'prefer' (un conjunto de celdas) se toma antes que las demás."""
        import heapq
        i0, i1 = max(0, si - 2), min(self.ny - 1, si + 2)
        j0, j1 = max(0, sj - 2), min(self.nx - 1, sj + 2)
        gi, gj = float(self.z[i1, sj] - self.z[i0, sj]), float(self.z[si, j1] - self.z[si, j0])
        ang = math.atan2(gi, gj) + math.pi / 2 if abs(gi) + abs(gj) > 0.3 else float(self.rng.random()) * math.pi
        ca, sa = math.cos(ang), math.sin(ang)
        alarg = 1.0 + 0.8 * float(self.rng.random())

        def prio(u, v):
            du, dv = v - sj, u - si
            a = du * ca + dv * sa
            b = -du * sa + dv * ca
            ruido = ((u * 73856093) ^ (v * 19349663)) % 1000 / 1000.0
            p = math.hypot(a / alarg, b) + 0.9 * ruido
            if prefer is not None and (u * self.nx + v) in prefer:
                p -= 1.5
            return p
        vistos = {(si, sj)}
        heap, celdas = [(0.0, si, sj)], []
        while heap and len(celdas) < n_obj:
            _, a, b = heapq.heappop(heap)
            celdas.append(a * self.nx + b)
            for da, db in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                u, v = a + da, b + db
                if 0 <= u < self.ny and 0 <= v < self.nx and (u, v) not in vistos:
                    vistos.add((u, v))
                    if valida(u, v):
                        heapq.heappush(heap, (prio(u, v), u, v))
        return celdas

    def _abrir_lote_(self, h, uso_obj):
        ci, cj = divmod(h.casa, self.nx)
        for R in (35, 70, 120):
            i0, i1, j0, j1 = max(0, ci - R), min(self.ny, ci + R + 1), max(0, cj - R), min(self.nx, cj + R + 1)
            libre = ES_LIBRE[self.uso[i0:i1, j0:j1]] & (self.lote_de[i0:i1, j0:j1] == -1)
            if libre.sum() > 40:
                break
        else:
            return None
        cand = np.argwhere(libre)
        sel = cand[self.rng.choice(len(cand), size=min(25, len(cand)), replace=False)]
        fi, fj = sel[:, 0] + i0, sel[:, 1] + j0
        opciones = ["potrero"] if uso_obj == "potrero" else [
            k for k, c in self.E["cultivos"].items()
            if (uso_obj == "comida") == (self.E["bienes"][c["producto"]]["grupo"] == "comida")]
        if uso_obj == "venta" and h.dinero < 25:
            opciones = [k for k in opciones if not self.E["cultivos"][k]["perenne"]
                        or self.E["cultivos"][k]["anios_produccion"] <= 1.5] or opciones
        mejor, m_v = None, -1e9
        m = self.mercados[h.mercado]
        for k in opciones:
            ap = self.apt[k][fi, fj] * self.fert[fi, fj]
            if k == "potrero":
                val = ap * self.E["potrero"]["reses_ha"] * 0.2 * self.p_ext["ganado"] / max(self.E["potrero"]["jornales_ha"], 1)
            else:
                c = self.E["cultivos"][k]
                g = c["producto"]
                B = self.E["bienes"][g]
                precio = m["p"][g] - self._cmerc(h.casa) if B["grupo"] == "comida" else self.p_ext[g] - self._cpuerta(h.casa)
                if uso_obj == "comida":
                    precio = max(precio, 0.02) + 0.25 * B["raciones_kg"] * 0.12      # vale más comer lo propio
                if c["perenne"]:
                    anual = c["rend_kg_ha"] * max(0.2, 1 - c["anios_produccion"] / 8)
                    trabajo = c["jornales_ha"]
                else:
                    ciclos = min(2.0, 52 / c["ciclo_sem"])
                    anual, trabajo = c["rend_kg_ha"] * ciclos, c["jornales_ha"] * ciclos
                val = ap * anual * precio / trabajo
            # árboles a tumbar: cuesta trabajo
            arb = (self.arb[fi, fj] >= 2).sum(axis=1)
            val = val - 0.02 * arb - 0.012 * np.hypot(fi - ci, fj - cj)      # mejor pegado a la casa
            val = val + self.rng.gumbel(size=val.shape) * 0.05
            q = int(np.argmax(val))
            if val[q] > m_v and ap[q] > 0.15:
                mejor, m_v = (k, fi[q], fj[q]), val[q]
        if mejor is None:
            return None
        k, si, sj = mejor
        n_pers = sum(1 for p in h.miembros if self.p_vivo[p])
        ha_obj = {"comida": max(0.5, 0.2 * n_pers), "venta": 0.75 if h.dinero < 80 else 1.25, "potrero": 1.5 if h.dinero < 600 else 3.0}[uso_obj]
        n_obj = int(ha_obj * 10000 / (self.dx * self.dx))
        apt_k = self.apt[k]
        # crece desde la semilla por celdas libres y aptas, como una elipse irregular alargada a lo largo de las curvas
        # de nivel (así se trazan las fincas en la ladera; con un BFS salían rombos)
        celdas = self._crecer_lote(si, sj, n_obj, lambda u, v: self.uso[u, v] in LIBRE_USOS and self.lote_de[u, v] == -1
                                   and apt_k[u, v] > 0.1)
        if len(celdas) < max(6, n_obj // 4):
            return None
        celdas = np.array(celdas, np.int64)
        lt = Lote(self.sig_lote, h.id, celdas, len(celdas) * self.dx * self.dx / 10000)
        self.sig_lote += 1
        i, j = np.divmod(celdas, self.nx)
        Tb = self.E["trabajo"]
        arboles = int((self.arb[i, j] >= 2).sum())
        lt.trabajo_rest = len(celdas) * Tb["tumba_jornal_celda"] + arboles * Tb["tumba_jornal_arbol"]
        lt.cultivo = k
        lt.estado = "tumbando"
        self.lote_de[i, j] = lt.id
        self.uso[i, j] = ROZA
        self.lotes[lt.id] = lt
        h.lotes.append(lt.id)
        self.ver_mapa += 1
        return lt

    def _sembrar(self, h, lt):
        if lt.cultivo == "potrero":
            lt.estado = "potrero"
            i, j = np.divmod(lt.celdas, self.nx)
            self.uso[i, j] = POTRERO
            self.cult[i, j] = 0
            return
        c = self.E["cultivos"][lt.cultivo]
        lt.estado = "cultivo"
        lt.sembrado = self.semana
        lt.prox_cosecha = self.semana + (int(c["anios_produccion"] * 52) if c["perenne"] else c["ciclo_sem"])
        lt.lluvia = lt.lluvia_esp = 0.0
        lt.insumos = (1 if h.semilla else 0) + (2 if h.fertil else 0)
        if h.semilla and h.dinero > self.p_ext["semilla"] * lt.ha:
            if getattr(self, "sociedad_v", 0) >= 1:
                h.dinero -= self._precio_import(h, "semilla", 0.0) * lt.ha
                self._registrar_compra(h, "semilla", lt.ha)
            else:
                h.dinero -= self.p_ext["semilla"] * lt.ha * (1 + self.E["mercado"]["margen_importacion"])
            self.contador["importaciones"] = self.contador.get("importaciones", 0) + self.p_ext["semilla"] * lt.ha
        else:
            lt.insumos &= ~1
        if h.fertil and h.dinero > self.p_ext["fertilizante"] * lt.ha:
            if getattr(self, "sociedad_v", 0) >= 1:
                h.dinero -= self._precio_import(h, "fertilizante", 0.0) * lt.ha
                self._registrar_compra(h, "fertilizante", lt.ha)
            else:
                h.dinero -= self.p_ext["fertilizante"] * lt.ha * (1 + self.E["mercado"]["margen_importacion"])
            self.contador["importaciones"] = self.contador.get("importaciones", 0) + self.p_ext["fertilizante"] * lt.ha
            i, j = np.divmod(lt.celdas, self.nx)
            self.fert[i, j] = np.minimum(1.0, self.fert[i, j] + 0.08)
        else:
            lt.insumos &= ~2
        i, j = np.divmod(lt.celdas, self.nx)
        self.uso[i, j] = CULTIVO
        self.cult[i, j] = list(self.E["cultivos"]).index(lt.cultivo) + 1
        lt.ultimo_uso = self.semana
        self.ver_mapa += 1

    def _cosechar(self, h, lt, f_trabajo):
        c = self.E["cultivos"][lt.cultivo]
        i, j = np.divmod(lt.celdas, self.nx)
        apt = float((self.apt[lt.cultivo][i, j] * self.fert[i, j]).mean())
        r = lt.lluvia / max(lt.lluvia_esp, 1e-6)
        f_clima = float(np.clip(1 - 1.5 * max(0, 0.8 - r) - 0.5 * max(0, r - 1.7), 0.15, 1.05))
        f_ins = (1.25 if lt.insumos & 1 else 1.0) * (1.15 if lt.insumos & 2 else 1.0)
        frac = 1.0 if not c["perenne"] else c["cosecha_cada_sem"] / 52
        dano = getattr(lt, "dano", 0.0)
        kg = c["rend_kg_ha"] * frac * lt.ha * apt * f_clima * f_ins * min(1.0, f_trabajo) * (1 - dano)
        lt.dano = 0.0
        if f_clima < 0.85 and r < 0.8:
            v = c["rend_kg_ha"] * frac * lt.ha * apt * (1 - f_clima) * self.p_ext[c["producto"]]
            self._sumar("perdida_sequía", v)
            if self.sequia is not None:
                self.sequia["perdida"] += v
        g = c["producto"]
        h.despensa[g] = h.despensa.get(g, 0.0) + kg
        self.contador[f"prod_{g}"] = self.contador.get(f"prod_{g}", 0.0) + kg
        self.fert[i, j] = np.maximum(0.05, self.fert[i, j] - c["agota"] * (0.5 if c["perenne"] else 1.0))
        lt.ultimo_uso = self.semana
        lt.lluvia = lt.lluvia_esp = 0.0
        if f_clima < 0.6:
            self.contador["cosechas_perdidas"] = self.contador.get("cosechas_perdidas", 0) + 1
        if g in ("cafe", "cacao", "panela", "tabaco", "fique") and f"primera_{g}" not in self.hitos:
            self.hitos.add(f"primera_{g}")
            a = self._asentamiento_cerca(h.casa)
            donde = f" cerca de {a['nombre']}" if a else ""
            self._noticia("economia", f"Se recoge la primera cosecha de {self.E['bienes'][g]['nombre'].lower()} del "
                                      f"territorio{donde}: {_mil(kg)} kg de la familia {h.apellido}.",
                          *self._xy(h.casa))
        if c["perenne"]:
            lt.prox_cosecha = self.semana + c["cosecha_cada_sem"]
            if self.semana - lt.sembrado > c["vida_anios"] * 52:
                lt.estado = "descanso"
                self._descansar(lt)
        else:
            if float(self.fert[i, j].mean()) < 0.32:
                lt.estado = "descanso"
                self._descansar(lt)
            else:
                lt.estado = "esperando"
                i_, j_ = i, j
                self.uso[i_, j_] = RASTROJO
                self.cult[i_, j_] = 0
                self.ver_mapa += 1

    def _descansar(self, lt):
        i, j = np.divmod(lt.celdas, self.nx)
        self.uso[i, j] = RASTROJO
        self.cult[i, j] = 0
        lt.ultimo_uso = self.semana
        self.ver_mapa += 1

    # ------------------------------------------------------------------ el paso semanal
    def paso(self):
        self.contador = {}
        self.talados_sem = 0
        woy = self.semana % SEM_ANIO
        mes = woy * 12 // SEM_ANIO
        nuevo_mes = (woy * 12) % SEM_ANIO < 12 or woy == 0
        self._clima(mes, woy)
        self._amenazas_semana(mes)
        self._precios_externos(woy)
        for h in self.hogares.values():
            h.ingreso_sem = 0.0
        if nuevo_mes:
            self._llegadas()
        self._hogares_semana(mes, nuevo_mes)
        if getattr(self, "sociedad_v", 0) >= 1:
            self._semana_fase10()
        self._fauna_semana()
        self._mercados()
        self._consumo()
        if nuevo_mes:
            self._demografia_mes()
            self._asentamientos_mes()
            self._urbano_mes()
            self._trafico_mes()
            self._mes_fase6()
            self._mes_fase8()
            self._mes_fase7()
            self._mes_fase10()
            self._estado_mes()
            self._plagas_mes()
            self._epidemias_mes()
            self._delito_mes()
            self._mineria_mes()
            self._puertas_y_tren()
            self._fauna_mes()
        if woy == SEM_ANIO - 1:
            self._anio()
        self._registrar()
        self.semana += 1

    def _clima(self, mes, woy):
        if woy % 4 == 0:
            self.clima_e = 0.97 * self.clima_e + 0.25 * float(self.rng.standard_normal())
        anio = self.semana / SEM_ANIO
        inten = float(self.form.get("cambio_climatico", 1.0))
        self.dT = inten * 3.0 * min(1.0, anio / 100) ** 1.4 + inten * 0.004 * max(0, anio - 100)
        self.dT = min(self.dT, 3.5 * inten)
        k = 1.1 / (1 + 0.3 * self.dT)                  # más calor: lluvias más extremas
        f = ESTACION[mes] * math.exp(-0.22 * self.clima_e) * float(self.rng.gamma(k, 1 / k))
        self.lluvia_f = f
        self.lluvia_sem_mm = self.P_media / SEM_ANIO * f
        self.lluvia_hist.append(self.lluvia_sem_mm)
        for lt in self.lotes.values():
            if lt.estado == "cultivo":
                lt.lluvia += f
                lt.lluvia_esp += ESTACION[mes]

    def _precios_externos(self, woy):
        for g in self.bienes:
            B = self.E["bienes"][g]
            imp = B["grupo"] == "importado"
            s = (0.012 if imp else 0.03) * self.vol_precios
            x = 0.992 * self.x_ext[g] + s * float(self.rng.standard_normal())
            if B["grupo"] == "exportacion" and self.rng.random() < self.vol_precios / (SEM_ANIO * 18):
                salto = float(self.rng.choice([-1, 1])) * float(self.rng.uniform(0.3, 0.6))
                x = float(np.clip(x + salto, -1.2, 1.2))
                if B["grupo"] == "exportacion":
                    p_nuevo = B["precio"] * math.exp(x)
                    if salto > 0:
                        self._noticia("precios", f"Bonanza: el precio del {B['nombre'].lower()} sube a ${p_nuevo:.2f} por "
                                                 f"{B['unidad']} en {self.puertas[0]['nombre']}.")
                    else:
                        self._noticia("precios", f"Se desploma el precio del {B['nombre'].lower()}: ${p_nuevo:.2f} por "
                                                 f"{B['unidad']} en {self.puertas[0]['nombre']}.")
            self.x_ext[g] = float(np.clip(x, -1.2, 1.2))
            # el volumen que exporta el territorio baja el precio en la puerta (fase 6)
            self.p_ext[g] = B["precio"] * math.exp(self.x_ext[g]) * getattr(self, "f_vol", {}).get(g, 1.0)

    def _frontera(self):
        """Fracción de la tierra utilizable que sigue libre (monte, rastrojo o abierto sin dueño)."""
        util = (self.uso != AGUA) & (self.uso != ROCA)
        # solo cuenta la tierra donde algo se da (algún cultivo o el potrero con aptitud > 0,15): el páramo frío no es frontera
        if getattr(self, "_apta_sem", -1) != self.semana or not hasattr(self, "_apta"):
            self._apta = np.maximum.reduce([self.apt[k] for k in self.apt]) > 0.15
            self._apta_sem = self.semana
        util &= self._apta
        libre = ES_LIBRE[self.uso] & (self.lote_de == -1) & util
        return float(libre.sum()) / max(1, int(util.sum()))

    def _llegadas(self):
        L = self.E["llegadas"]
        vivos = [h for h in self.hogares.values() if h.vivo]
        bien = float(np.mean([h.bienestar for h in vivos])) if vivos else 0.7
        frontera = self._frontera()
        atr = float(np.clip((bien - 0.55) * 4, 0, 1.5)) * min(1.0, (frontera / 0.6) ** 1.5)
        # la noticia corre: si a los que ya están les va mal, llegan menos aun con tierra libre
        voz = float(np.clip((bien - 0.35) / 0.25, 0, 1))
        n = int(self.rng.poisson(L["hogares_mes_min"] * min(1.0, frontera / 0.2) * voz)) \
            + int(self.rng.poisson(L["hogares_mes_extra"] * atr))
        if self.semana < getattr(self, "fiebre_oro_hasta", -1):
            n += int(self.rng.poisson(1.5))
        for _ in range(n):
            self._llega_hogar()
        hist = getattr(self, "llegadas_hist", [])
        media = float(np.mean(hist[-12:])) if hist else 0.0
        if n >= 8 and n > 1.8 * media + 2:
            self._noticia("llegada", f"Llegan {n} familias en un mes por {self.puertas[0]['nombre']}: corre la voz de que hay tierra.",
                          self.puertas[0]["x"], self.puertas[0]["y"])
        if frontera < 0.1 and "frontera_cerrada" not in self.hitos:
            self.hitos.add("frontera_cerrada")
            self._noticia("territorio", "Ya casi no queda monte libre: los que llegan ahora tienen que trabajar como jornaleros o seguir de largo.")
        hist.append(n)
        self.llegadas_hist = hist[-24:]

    def _hogares_semana(self, mes, nuevo_mes):
        siembra = mes in SIEMBRA_MESES
        Tb = self.E["trabajo"]
        demanda_j, oferta_j = {}, {}
        ad = {}
        for h in self.hogares.values():
            if h.vivo:
                a = ad.setdefault(h.mercado, [0, 0, 0])
                a[0] += h.semilla
                a[1] += h.fertil
                a[2] += 1
        self._adopcion = {m: (a[0] / a[2], a[1] / a[2]) for m, a in ad.items()}
        for h in list(self.hogares.values()):
            if not h.vivo:
                continue
            h.herr_sem += 1
            cap = self._capacidad(h)
            carga = self._carga(h)
            libre = cap - carga
            h.libre = libre
            h.contratado = 0.0
            # tumba en curso: con el trabajo libre (y jornaleros si hay plata)
            for lid in list(h.lotes):
                lt = self.lotes[lid]
                if lt.estado == "tumbando":
                    pone = max(0.0, libre) * 0.8
                    if h.dinero > 60 and lt.trabajo_rest > pone:
                        extra = min(lt.trabajo_rest - pone, 6.0)
                        demanda_j[h.id] = demanda_j.get(h.id, 0) + extra
                        pone += 0
                    lt.trabajo_rest -= pone
                    libre -= pone
                    if lt.trabajo_rest <= 0:
                        n, vol = self._talar(lt.celdas)
                        # casi todo se quema en la roza: un poco de madera para vender y leña para la casa
                        h.despensa["madera"] = h.despensa.get("madera", 0) + 0.03 * vol
                        self.contador["prod_madera"] = self.contador.get("prod_madera", 0) + 0.03 * vol
                        self.contador["prod_lena"] = self.contador.get("prod_lena", 0) + 0.08 * vol
                        self.contador["madera_m3"] = self.contador.get("madera_m3", 0) + 0.11 * vol
                        lt.estado = "esperando"
                        i, j = np.divmod(lt.celdas, self.nx)
                        self.uso[i, j] = RASTROJO
                        self.ver_mapa += 1
                        self._quemas.append(int(lt.celdas[len(lt.celdas) // 2]))
                        h.historia.append((self.semana, f"Termina de tumbar {lt.ha:.1f} ha ({n} árboles)."))
                elif lt.estado == "esperando" and (siembra or lt.cultivo == "potrero" or
                                                   (lt.cultivo and self.E["cultivos"][lt.cultivo]["perenne"])):
                    self._sembrar(h, lt)
                elif lt.estado == "cultivo" and self.semana >= lt.prox_cosecha:
                    f_t = 1.0 if carga <= 0 else min(1.0, (cap + h.contratado) / carga)
                    self._cosechar(h, lt, f_t)
                elif lt.estado == "descanso" and self.semana - lt.ultimo_uso > 3 * SEM_ANIO:
                    i, j = np.divmod(lt.celdas, self.nx)
                    self.lote_de[i, j] = -1
                    h.lotes.remove(lid)
                    del self.lotes[lid]
            if getattr(h, "minero", None) is not None and libre > 0.5:
                j_m = libre * 0.8
                self._minar_semana(h, j_m)
                libre -= j_m
            elif getattr(h, "pescador", False) and libre > 0.5:
                j_p = libre * 0.8
                self._pescar_semana(h, j_p)
                libre -= j_p
            if libre < 0 and h.dinero > 5:
                demanda_j[h.id] = demanda_j.get(h.id, 0) + min(-libre, h.dinero / max(self.salario, 0.1) * 0.5)
            elif libre > 1:
                oferta_j[h.id] = libre * (0.9 if not h.lotes else 0.45)   # el que tiene tierra prefiere trabajar la suya
            # ganado y gallinas
            if h.reses:
                pot = sum(self.lotes[l].ha for l in h.lotes if self.lotes[l].estado == "potrero")
                cap_r = pot * self.E["potrero"]["reses_ha"]
                leche = h.reses * self.E["potrero"]["fraccion_lecheras"] * self.E["potrero"]["leche_l_vaca_dia"] * 7
                h.despensa["leche"] = h.despensa.get("leche", 0) + leche
                self.contador["prod_leche"] = self.contador.get("prod_leche", 0) + leche
                if nuevo_mes:
                    crece = self.rng.binomial(h.reses, self.E["potrero"]["crecimiento_hato_anio"] / 12)
                    h.reses += int(crece)
                    sobra = int(h.reses - cap_r)
                    if sobra > 0:
                        h.reses -= sobra
                        m = self.mercados[h.mercado]
                        carne = 0.15 * sobra * self.E["potrero"]["carne_kg_res"]
                        h.despensa["carne"] = h.despensa.get("carne", 0) + carne
                        self.contador["prod_carne"] = self.contador.get("prod_carne", 0) + carne
                        vivas = sobra * 0.85
                        ingreso = vivas * max(0.0, self.p_ext["ganado"] - self._cpuerta(h.casa) * 60)
                        h.dinero += ingreso
                        h.ingreso_sem += ingreso
                        self._impuesto(h, ingreso)
                        self.contador["exportaciones"] = self.contador.get("exportaciones", 0) + ingreso
                        self.contador["prod_ganado"] = self.contador.get("prod_ganado", 0) + vivas
                        self._exportado("ganado", vivas)
            if hasattr(self, "canales"):                    # gallinas y cerdos del patio (fase 4)
                self._patio_semana(h, nuevo_mes)
            else:
                huevos = 0.4
                h.despensa["huevos"] = h.despensa.get("huevos", 0) + huevos
                self.contador["prod_huevos"] = self.contador.get("prod_huevos", 0) + huevos
            # decisiones del mes (escalonadas por hogar)
            if (self.semana + h.id) % 4 == 0:
                self._decidir(h, cap, carga)
        self._mercado_trabajo(demanda_j, oferta_j)

    def _decidir(self, h, cap, carga):
        """Una vez al mes: abrir lotes, comprar ganado, insumos, volverse arriero."""
        tumbando = any(self.lotes[l].estado == "tumbando" for l in h.lotes)
        n = sum(1 for p in h.miembros if self.p_vivo[p])
        necesidad = n * self.E["consumo"]["raciones_persona_sem"] * 52
        prod_com = 0.0
        for l in h.lotes:
            lt = self.lotes[l]
            if lt.cultivo and lt.cultivo != "potrero" and lt.estado in ("cultivo", "esperando", "tumbando"):
                c = self.E["cultivos"][lt.cultivo]
                B = self.E["bienes"][c["producto"]]
                if B["grupo"] == "comida":
                    ciclos = 52 / c["ciclo_sem"] if not c["perenne"] else 1
                    # lo que de verdad rinde el lote (aptitud × fertilidad), no un 0,6 fijo: en tierra fría la cosecha
                    # real es mucho menor y, con el 0,6, el hogar creía que le alcanzaba y no abría más tierra
                    li, lj = np.divmod(lt.celdas, self.nx)
                    rinde = float((self.apt[lt.cultivo][li, lj] * self.fert[li, lj]).mean())
                    prod_com += c["rend_kg_ha"] * lt.ha * rinde * ciclos * B["raciones_kg"]
        libre_anual = (cap - carga) * 52
        self._decidir_mineria(h, libre_anual)
        self._decidir_pesca(h, libre_anual)
        if not tumbando and libre_anual > 25:
            if prod_com < necesidad * 1.1:
                self._abrir_lote(h, "comida")
            elif libre_anual > 60:
                self._abrir_lote(h, "venta")
        precio_res = self.p_ext["ganado"] * (1 + self.E["mercado"]["margen_importacion"])
        cultivado = sum(self.lotes[l].ha for l in h.lotes if self.lotes[l].estado == "cultivo")
        # con crédito (fase 6): cuenta también lo que le prestarían, con la finca y el ganado de garantía
        cupo = self._cupo(h) + getattr(h, "ahorro", 0.0)          # lo que le prestarían más sus ahorros en el banco
        if h.dinero + cupo > 3 * precio_res and not tumbando and cultivado >= 0.5 and self.semana - h.llego > 52:
            pot = sum(self.lotes[l].ha for l in h.lotes if self.lotes[l].estado == "potrero")
            if pot * self.E["potrero"]["reses_ha"] <= h.reses + 1:
                if h.dinero > 3 * precio_res and self.rng.random() < 0.25:
                    self._abrir_lote(h, "potrero")
            else:
                compra = int(min(pot * self.E["potrero"]["reses_ha"] - h.reses, (h.dinero + cupo - 2 * precio_res) // precio_res))
                if compra > 0 and compra * precio_res > h.dinero - 1:
                    self._prestar(h, compra * precio_res - h.dinero + 1, "para comprar ganado")
                    compra = int(min(compra, (h.dinero - 1) // precio_res))
                if compra > 0:
                    h.reses += compra
                    h.dinero -= compra * precio_res
                    self.contador["importaciones"] = self.contador.get("importaciones", 0) + compra * self.p_ext["ganado"]
                    if h.reses >= 10 and "ganadero" not in "".join(t for _, t in h.historia[-3:]):
                        h.historia.append((self.semana, f"Ya tiene {h.reses} reses: es ganadero."))
        # insumos por adopción: copia a los vecinos que los usan
        if not (h.semilla and h.fertil) and h.dinero > 30:
            uso_s, uso_f = self._adopcion.get(h.mercado, (0.0, 0.0))
            if not h.semilla and self.rng.random() < 0.003 + 0.025 * uso_s:
                h.semilla = True
                h.historia.append((self.semana, "Empieza a sembrar con semilla mejorada."))
            if not h.fertil and h.dinero > 60 and self.rng.random() < 0.002 + 0.02 * uso_f:
                h.fertil = True
                h.historia.append((self.semana, "Empieza a usar fertilizante."))
        # a vivir al pueblo (cerca de la plaza): los sin tierra y los arrieros siempre que puedan; los demás mientras el
        # pueblo tenga menos de CASCO_FRAC de las familias de su comarca en el casco, si su finca queda a pie del pueblo
        # (casa en el pueblo y finca afuera, como en la mayoría de los municipios rurales)
        sin_finca = not h.lotes or h.arriero
        if (sin_finca and self.rng.random() < 0.35) or (h.lotes and self.rng.random() < CASCO_PROB_MES):
            a = self._asentamiento_cerca(h.casa, CASCO_RADIO_KM)
            if a and not sin_finca:
                falta = getattr(self, "_casco_falta", {}).get(a["id"], 0)
                ci, cj = a["i"], a["j"]
                lejos = max((math.hypot(int(self.lotes[lid].celdas[0]) // self.nx - ci, int(self.lotes[lid].celdas[0]) % self.nx - cj)
                             for lid in h.lotes if lid in self.lotes and len(self.lotes[lid].celdas)), default=0.0) * self.dx / 1000
                if falta <= 0 or lejos > CASCO_FINCA_KM:
                    a = None
                else:
                    self._casco_falta[a["id"]] = falta - 1
            if a and math.hypot(divmod(h.casa, self.nx)[0] - a["i"], divmod(h.casa, self.nx)[1] - a["j"]) * self.dx > R_CASCO_M:
                nueva = self._sitio_en_pueblo(a)
                if nueva is not None:
                    i, j = divmod(h.casa, self.nx)
                    w = self.uso[max(0, i - 1):i + 2, max(0, j - 1):j + 2]
                    w[w == SOLAR] = RASTROJO
                    self._poner_casa(h, nueva)
                    h.historia.append((self.semana, f"Se muda a {a['nombre']}."))
        # arriería: comprar mulas si el negocio de transporte paga
        pool_anual = self.pool_arrieros_anio * 0.02 * 52 * 0.7        # lo que cobrarían todos los arrieros en un año
        carga_anual = getattr(self, "carga_anual", 0.0) * 0.02 * 52      # kg que se mueven al año
        hacen_falta = carga_anual / 40000.0                             # una recua mueve ~40 t al año
        if h.arriero and self._n_arrieros() > 1.3 * hacen_falta + 1 and self.rng.random() < 0.08:
            h.arriero = False
            h.historia.append((self.semana, "Deja la arriería: hay demasiadas recuas para la carga que hay."))
        costo_mulas = 2 * self.p_ext["mulas"] * (1 + self.E["mercado"]["margen_importacion"])
        if (not h.arriero and h.dinero + self._cupo(h) > 1.5 * costo_mulas and self.rng.random() < 0.3
                and self._n_arrieros() < hacen_falta and pool_anual / (1 + self._n_arrieros()) > 45 * self.salario * 1.5):
            if h.dinero < costo_mulas + 5:
                self._prestar(h, costo_mulas + 5 - h.dinero, "para comprar mulas")
            if h.dinero < costo_mulas:
                return
            h.arriero = True
            h.mulas += 2
            h.dinero -= 2 * self.p_ext["mulas"] * (1 + self.E["mercado"]["margen_importacion"])
            h.historia.append((self.semana, "Compra mulas y se vuelve arriero."))
            if "primer_arriero" not in self.hitos:
                self.hitos.add("primer_arriero")
                self._noticia("economia", f"La familia {h.apellido} compra mulas y empieza a arriar carga: la primera recua del territorio.", *self._xy(h.casa))

    def _n_arrieros(self):
        return sum(1 for h in self.hogares.values() if h.vivo and h.arriero)

    def _mercado_trabajo(self, demanda, oferta):
        """Jornales entre hogares. La demanda baja si el jornal sube (se contrata hasta donde rinde: ~1,2 $ por jornal,
        más con buenos precios de exportación) y la oferta sube con el jornal (nadie se emplea por debajo de lo que le
        rinde su propia parcela). El jornal se mueve despacio hacia donde se cruzan."""
        w = self.salario
        ix = float(np.mean([self.x_ext[g] for g in self.exportables])) if self.exportables else 0.0
        vmp = 1.2 * math.exp(ix)
        demanda = {k: v * float(np.clip(vmp / w, 0, 1.5)) for k, v in demanda.items()}
        oferta = {k: v * float(np.clip(w / (0.45 if self.hogares[k].comida_ratio < 0.85 else 0.7), 0, 1.2))
                  for k, v in oferta.items()}
        D, S = sum(demanda.values()), sum(oferta.values())
        if D <= 0 or S <= 0:
            if D > 0:
                self.salario = min(4.5, w * 1.02)
            elif S > 0:
                self.salario = max(0.3, w * 0.99)
            return
        L = min(D, S)
        for hid, d in demanda.items():
            h = self.hogares[hid]
            j = d * L / D
            pago = min(h.dinero, j * self.salario)
            h.dinero -= pago
            h.contratado += pago / max(self.salario, 1e-6)
            # el trabajo contratado avanza la tumba
            for lid in h.lotes:
                lt = self.lotes[lid]
                if lt.estado == "tumbando":
                    lt.trabajo_rest -= pago / max(self.salario, 1e-6)
                    break
        for hid, s in oferta.items():
            h = self.hogares[hid]
            j = s * L / S
            h.dinero += j * self.salario
            h.ingreso_sem += j * self.salario
        self.contador["jornales"] = L
        self.salario = float(np.clip(w * math.exp(0.04 * math.log(D / S)), 0.3, 4.5))

    def _mercados(self):
        """Mercado semanal: cada hogar vende lo que le sobra y compra la comida que le falta en su mercado; lo de
        exportación va a la puerta. El precio local se mueve hacia el equilibrio entre exportar e importar."""
        B, C = self.E["bienes"], self.E["consumo"]
        for m in self.mercados:
            for g in self.bienes:
                m["S"][g] = m["D"][g] = 0.0
            m["fv"], m["fc"] = {}, {}
        ordenes = []
        carga = 0.0
        for h in self.hogares.values():
            if not h.vivo:
                continue
            m = self.mercados[h.mercado]
            cm, cp = self._cmerc(h.casa), self._cpuerta(h.casa)
            kg_g = kg_m = 0.0
            n = sum(1 for p in h.miembros if self.p_vivo[p])
            nec = n * C["raciones_persona_sem"]
            rac = sum(h.despensa.get(g, 0) * B[g]["raciones_kg"] for g in self.comidas)
            # ventas: exportables a la puerta; comida y bosque por encima de la reserva
            for g, q in list(h.despensa.items()):
                if q <= 1e-6:
                    continue
                grupo = B[g]["grupo"]
                if grupo == "exportacion" and g != "ganado":
                    cp = self._cpuerta(h.casa) * B[g].get("kg_unidad", 1.0)
                    precio = self.p_ext[g] - cp
                    if precio > 0:
                        carga += q * B[g].get("kg_unidad", 1.0)
                        kg_g += q * B[g].get("kg_unidad", 1.0)
                        ingreso = q * precio
                        h.dinero += ingreso
                        h.ingreso_sem += ingreso
                        self._impuesto(h, ingreso)
                        h.despensa[g] = 0.0
                        self.pool_transporte += q * cp
                        self.contador["exportaciones"] = self.contador.get("exportaciones", 0) + q * self.p_ext[g]
                        self.contador["transporte"] = self.contador.get("transporte", 0) + q * cp
                        self._exportado(g, q)
                elif grupo == "comida":
                    reserva = C["reserva_sem"] * nec if B[g]["perdida_sem"] < 0.05 else 2 * nec
                    sobra_rac = rac - reserva
                    if sobra_rac > 0:
                        vende = min(q, sobra_rac / B[g]["raciones_kg"])
                        if vende > 0.5 and m["p"][g] - cm > 0.005:
                            ordenes.append((h, m, g, vende, "v", cm))
                            kg_m += vende
                            m["S"][g] += vende
                            rac -= vende * B[g]["raciones_kg"]
                elif grupo == "bosque" and m["p"][g] - cm * B[g].get("kg_unidad", 1.0) > 0:
                    ordenes.append((h, m, g, q, "v", cm * B[g].get("kg_unidad", 1.0)))
                    m["S"][g] += q
            # compras de comida: si la despensa no alcanza para unas semanas
            falta = C["comida_compra_sem"] * nec - rac
            if falta > 0 and h.dinero <= 0.5 and h.comida_ratio < 0.85:
                self._fiado(h, falta)                     # la tienda fía un poco (fase 6)
            if falta > 0 and h.dinero > 0.5:
                g = min(self.comidas, key=lambda x: (m["p"][x] + cm) / B[x]["raciones_kg"] + (0 if B[x]["perdida_sem"] < 0.2 else 0.05))
                q = min(falta / B[g]["raciones_kg"], h.dinero / (m["p"][g] + cm))
                if q > 0.1:
                    ordenes.append((h, m, g, q, "c", cm))
                    m["D"][g] += q
                    kg_m += q
            # importados (sal, telas, herramientas, medicinas) una vez al mes
            if (self.semana + h.id) % 4 == 0:
                compras = {"sal": n * C["sal_persona_anio"] / 12, "telas": n * C["telas_persona_anio"] / 12}
                if h.herr_sem >= self.E["trabajo"]["vida_herramientas_sem"]:
                    compras["herramientas"] = 1
                if any(self.p_salud[p] < 0.6 for p in h.miembros if self.p_vivo[p]):
                    compras["medicinas"] = 2
                soc = getattr(self, "sociedad_v", 0) >= 1
                for g, q in compras.items():
                    if soc:                                  # las tiendas de la zona ponen el margen (fase 10)
                        precio = self._precio_import(h, g, cm * (1 if g != "herramientas" else 5))
                    else:
                        precio = self.p_ext[g] * (1 + self.E["mercado"]["margen_importacion"]) + cm * (1 if g != "herramientas" else 5)
                    q = min(q, h.dinero / max(precio, 1e-6))
                    if q <= 0:
                        continue
                    h.dinero -= q * precio
                    if soc and g != "sal":
                        self._registrar_compra(h, g, q)
                    kg_g += q * B[g].get("kg_unidad", 1.0)
                    if g == "sal":
                        # sal de las minas del territorio: lo que paga el hogar (sin el flete) le llega al salinero
                        local = self._vender_sal_local(q, self.p_ext["sal"] * (1 + self.E["mercado"]["margen_importacion"]))
                        self.pool_transporte += local * cm
                        q -= local
                        if q <= 1e-9:
                            continue
                    self.contador["importaciones"] = self.contador.get("importaciones", 0) + q * self.p_ext[g]
                    if g == "herramientas" and q >= 1:
                        h.herr_sem = 0
                    if g == "medicinas":
                        for p in h.miembros:
                            if self.p_vivo[p]:
                                self.p_salud[p] = min(1.0, self.p_salud[p] + 0.1)
            h.carga_m = 0.9 * getattr(h, "carga_m", 0.0) + 0.1 * kg_m
            h.carga_g = 0.9 * getattr(h, "carga_g", 0.0) + 0.1 * kg_g
        # despeje de cada mercado
        for m in self.mercados:
            for g in self.bienes:
                S, D = m["S"][g], m["D"][g]
                if S <= 0 and D <= 0:
                    continue
                bajo, alto = self._limites(m, g)
                p = m["p"][g]
                # lo que no se cruza se exporta (si el precio está en el piso) o se importa (si está en el techo)
                m["fv"][g] = 1.0 if S <= D else (1.0 if p <= bajo * 1.02 else D / S)
                m["fc"][g] = 1.0 if D <= S else (1.0 if p >= alto * 0.98 else S / D)
                m["p"][g] = float(np.clip(p * math.exp(self.E["mercado"]["ajuste_precio"] * (D - S) / (D + S + 1e-9)), bajo, alto))
                if S > D and p <= bajo * 1.02:
                    self.contador["exportaciones"] = self.contador.get("exportaciones", 0) + (S - D) * self.p_ext[g]
                if D > S and p >= alto * 0.98:
                    self.contador["importaciones"] = self.contador.get("importaciones", 0) + (D - S) * self.p_ext[g]
        for h, m, g, q, lado, cm in ordenes:
            p = m["p"][g]
            carga += q * B[g].get("kg_unidad", 1.0)
            if lado == "v":
                q2 = q * m["fv"].get(g, 1.0)
                h.despensa[g] = h.despensa.get(g, 0) - q2
                ingreso = q2 * max(0.0, p - cm)
                h.dinero += ingreso
                h.ingreso_sem += ingreso
                self._impuesto(h, ingreso)
                self.pool_transporte += q2 * cm
            else:
                q2 = q * m["fc"].get(g, 1.0)
                costo = q2 * (p + cm)
                if costo > h.dinero:
                    q2 = h.dinero / (p + cm)
                    costo = h.dinero
                h.dinero -= costo
                h.despensa[g] = h.despensa.get(g, 0) + q2
                self.pool_transporte += q2 * cm
        self.carga_anual = 0.98 * getattr(self, "carga_anual", 0.0) + carga
        # el transporte lo cobran los arrieros del territorio (si los hay)
        arr = [h for h in self.hogares.values() if h.vivo and h.arriero]
        pool_total = self.pool_transporte
        self.contador["transporte"] = self.contador.get("transporte", 0) + pool_total
        # la parte del flete que se hace por el agua es de los bogas (fase 7); el resto, de los arrieros
        pool_agua = pool_total * getattr(self, "frac_agua", 0.0)
        pool = pool_total - pool_agua
        self.pool_agua_anio = 0.98 * getattr(self, "pool_agua_anio", 0.0) + pool_agua
        bogas = [h for h in self.hogares.values() if h.vivo and getattr(h, "boga", False)]
        if bogas and pool_agua > 0:
            for h in bogas:
                parte = pool_agua * 0.7 / len(bogas)
                h.dinero += parte
                h.ingreso_sem += parte
            self.contador["ingreso_bogas"] = pool_agua * 0.7
        self.pool_arrieros_anio = 0.98 * self.pool_arrieros_anio + pool
        if arr and pool > 0:
            mulas = sum(h.mulas for h in arr) or 1
            for h in arr:
                parte = pool * 0.7 * h.mulas / mulas
                h.dinero += parte
                h.ingreso_sem += parte
            self.contador["ingreso_arrieros"] = pool * 0.7
        self.pool_transporte = 0.0

    def _consumo(self):
        B, C, Dm = self.E["bienes"], self.E["consumo"], self.E["demografia"]
        hambre = 0
        vivos = 0
        for h in self.hogares.values():
            if not h.vivo:
                continue
            vivos += 1
            pers = [p for p in h.miembros if self.p_vivo[p]]
            nec = sum((0.6 if self.edad(p) < 10 else 1.0) for p in pers) * C["raciones_persona_sem"]
            falta = nec
            for g in sorted(self.comidas, key=lambda x: -B[x]["perdida_sem"]):
                q = h.despensa.get(g, 0.0)
                if q <= 0 or falta <= 0:
                    continue
                usa = min(q, falta / B[g]["raciones_kg"])
                h.despensa[g] = q - usa
                falta -= usa * B[g]["raciones_kg"]
            # pérdidas de lo almacenado
            for g in list(h.despensa):
                if g in B:
                    h.despensa[g] *= (1 - B[g]["perdida_sem"])
            ratio = 1 - max(0.0, falta) / max(nec, 1e-6)
            h.comida_ratio = ratio
            if ratio < 0.85:
                hambre += 1
            for p in pers:
                if self.p_herido[p] > 0:
                    self.p_herido[p] -= 1
                if ratio < 0.85:
                    self.p_salud[p] = max(0.0, self.p_salud[p] - Dm["hambre_salud_sem"] * (0.85 - ratio) / 0.85 * 2)
                else:
                    self.p_salud[p] = min(1.0, self.p_salud[p] + Dm["recupera_salud_sem"])
            n = max(1, len(pers))
            ing = 0.85 * h.bienestar + 0.15 * min(1.0, h.ingreso_sem / (n * 0.5))
            b = 0.75 * ratio + 0.25 * min(1.0, h.dinero / (8 * n))
            h.bienestar = 0.94 * h.bienestar + 0.06 * (0.8 * b + 0.2 * ing)
            if h.bienestar < 0.42:
                h.sem_mal += 1
            else:
                h.sem_mal = max(0, h.sem_mal - 1)
            if h.sem_mal > 26 and self.rng.random() < 0.15:
                self._se_va(h, "no le alcanzaba para vivir")
        self.contador["hogares_hambre"] = hambre
        self.contador["hogares_vivos"] = vivos

    def _demografia_mes(self):
        Dm = self.E["demografia"]
        nacimientos, muertes = 0, {}
        vivos = [p for p in range(len(self.p_vivo)) if self.p_vivo[p]]
        fmort = {}
        for p in vivos:
            e = self.edad(p)
            h = self.hogares[self.p_hogar[p]]
            if h.id not in fmort:
                fmort[h.id] = self._factor_mortalidad(h)
            haz = Dm["mort_base"] + (Dm["mort_infantil"] if e < 1 else 0.012 if e < 5 else 0) \
                + 0.01 * math.exp(Dm["gompertz_b"] * (e - Dm["gompertz_edad"]))
            i, j = divmod(h.casa, self.nx)
            fiebre = (self.T0[i, j] + self.dT >= Dm["fiebre_T"] and self.Pmm[i, j] >= Dm["fiebre_P"])
            haz *= (1 + 3 * (1 - self.p_salud[p])) * (Dm["fiebre_factor"] if fiebre else 1) * fmort[h.id]
            if self.rng.random() < 1 - math.exp(-haz / 12):
                causa = "hambre" if self.p_salud[p] < 0.3 else "infantil" if e < 5 else "vejez" if e > 65 else \
                    ("fiebres" if fiebre and self.rng.random() < 0.5 else "enfermedad")
                if fmort[h.id] > 1.5 and self.rng.random() < 0.7 and self._contar_muerte_epidemia(h):
                    causa = "epidemia"
                self._muere(p, causa)
                muertes[causa] = muertes.get(causa, 0) + 1
        # nacimientos: la mujer en edad, con pareja y sin un bebé de menos de 2 años queda embarazada con la probabilidad
        # de la fecundidad (que baja con su escolaridad); nueve meses después nace la criatura, con los dos apellidos
        emb = getattr(self, "p_emb", None)
        for p in vivos:
            if not self.p_vivo[p] or self.p_sexo[p] != 1:
                continue
            e = self.edad(p)
            par = self.p_pareja[p]
            h = self.hogares[self.p_hogar[p]]
            if emb is not None and emb[p] >= 0:
                if emb[p] > self.semana:
                    continue
                emb[p] = -1                                 # parto
                padre_ = par if par >= 0 else -1
            else:
                if not (Dm["edad_madre"][0] <= e <= Dm["edad_madre"][1]) or par < 0 or not self.p_vivo[par]:
                    continue
                hijos_peq = sum(1 for q in h.miembros if self.p_vivo[q] and self.edad(q) < 2)
                if hijos_peq:
                    continue
                tierra = sum(self.lotes[l].ha for l in h.lotes) / max(1, len(h.miembros))
                f = Dm["fecundidad_anual"] * float(np.clip(h.bienestar * 1.4, 0.3, 1.25)) * (0.7 if tierra < 0.15 and self.semana - h.llego > 52 else 1)
                if emb is not None:
                    f *= self._factor_fecundidad(p)
                if self.rng.random() >= f / 12:
                    continue
                if emb is not None:
                    emb[p] = self.semana + 39                # nueve meses
                    continue
                padre_ = par
            if True:
                ape = f"{self._ape1(padre_)} {self._ape1(p)}".strip() if padre_ >= 0 else f"{self._ape1(p)}"
                hijo = self._nueva_persona(int(self.rng.integers(0, 2)), 0, h.id, padre_, p, ape)
                self.p_nac[hijo] = self.semana
                h.miembros.append(hijo)
                nacimientos += 1
                if "primer_nacimiento" not in self.hitos:
                    self.hitos.add("primer_nacimiento")
                    self._noticia("poblacion", f"Nace {self.p_nombre[hijo]}, la primera criatura nacida en el territorio.", *self._xy(h.casa))
        # parejas nuevas. Cada soltero (o viudo de menos de 60) busca cada mes con una probabilidad fija; la candidata
        # se escoge entre las solteras con un peso que cae con la distancia entre las casas (a la mitad cada 1,4 km),
        # con la diferencia de edad (lo usual: él unos 3 años mayor) y con lo distinto de su escolaridad. Si no hay nadie
        # cerca, muchas veces ese mes no pasa nada. No se casan hermanos, ni padres con hijos, ni los de una misma casa.
        def soltero(p):
            e = self.edad(p)
            return self.p_vivo[p] and Dm["edad_pareja"] <= e < (60 if self.p_pareja[p] == -2 else 45) and self.p_pareja[p] in (-1, -2) \
                and (not hasattr(self, "p_preso") or self.p_preso[p] <= self.semana) \
                and not (hasattr(self, "p_titulo") and self.p_titulo[p] == "sacerdote")     # el cura no se casa (celibato)
        solteros = [p for p in vivos if soltero(p)]
        hombres = [p for p in solteros if self.p_sexo[p] == 0]
        mujeres = [p for p in solteros if self.p_sexo[p] == 1]
        self.rng.shuffle(hombres)
        if mujeres:
            xy = np.array([self._xy(self.hogares[self.p_hogar[q]].casa) if self.hogares[self.p_hogar[q]].casa >= 0 else (-99, -99)
                           for q in mujeres])
            ed = np.array([self.edad(q) for q in mujeres])
            es = np.array([self.p_esc[q] if hasattr(self, "p_esc") else 0.0 for q in mujeres])
            libre = np.ones(len(mujeres), bool)
        for hm in hombres:
            if self.rng.random() > Dm["prob_pareja_mes"] or not mujeres or not libre.any():
                continue
            hh = self.hogares[self.p_hogar[hm]]
            if hh.casa < 0:
                continue
            x, y = self._xy(hh.casa)
            d = np.hypot(xy[:, 0] - x, xy[:, 1] - y)
            e_h = self.edad(hm)
            w = np.exp(-d / 2.0) * np.exp(-np.abs(e_h - ed - 3) / 6.0)
            if hasattr(self, "p_esc"):
                w = w * np.exp(-np.abs(es - self.p_esc[hm]) / 6.0)
            pa, ma = self.p_padre[hm], self.p_madre[hm]
            for k_, q in enumerate(mujeres):                # parientes y gente de la misma casa: no
                if not libre[k_]:
                    continue
                if self.p_hogar[q] == self.p_hogar[hm] or (pa >= 0 and self.p_padre[q] == pa) or (ma >= 0 and self.p_madre[q] == ma) \
                        or self.p_padre[q] == hm or self.p_madre[hm] == q:
                    w[k_] = 0.0
            w = np.where(libre, w, 0.0)
            tot = float(w.sum())
            if tot <= 1e-9 or self.rng.random() > min(1.0, tot):
                continue
            k = int(self.rng.choice(len(mujeres), p=w / tot))
            libre[k] = False
            self._casar(hm, mujeres[k])
        self.contador["nacimientos"] = nacimientos
        for c, n in muertes.items():
            self.contador[f"muertes_{c}"] = n
        self.contador["muertes"] = sum(muertes.values())

    def _muere(self, p, causa):
        self.p_vivo[p] = False
        self.p_muerte[p] = self.semana
        self.p_causa[p] = causa
        h = self.hogares[self.p_hogar[p]]
        par = self.p_pareja[p]
        if par >= 0:
            self.p_pareja[par] = -2 if self.p_vivo[par] else par          # viudo(a): no vuelve a buscar pareja aquí
        e = self.edad(p)
        h.historia.append((self.semana, f"Muere {self.p_nombre[p]} a los {e:.0f} años ({causa})."))
        if h.fundador and e >= 18 and self.p_padre[p] < 0 and "fund_" + str(p) not in self.hitos:
            self.hitos.add("fund_" + str(p))
            a = self._asentamiento_cerca(h.casa)
            if a:
                self._noticia("poblacion", f"Muere {self.p_nombre[p]}, de las familias fundadoras de {a['nombre']}, a los {e:.0f} años.", *self._xy(h.casa))
        adultos = [q for q in h.miembros if self.p_vivo[q] and self.edad(q) >= 15]
        if not adultos:
            # herencia: la tierra se reparte entre los hogares de los hijos; los menores se van con ellos
            herederos = [self.hogares[x] for x in h.hijos_hogares if self.hogares[x].vivo]
            menores = [q for q in h.miembros if self.p_vivo[q]]
            if herederos:
                self._repartir_herencia(h, herederos)
                for q in menores:
                    hh = herederos[0]
                    hh.miembros.append(q)
                    self.p_hogar[q] = hh.id
                h.miembros = []
                h.vivo = False
                h.historia.append((self.semana, "El hogar se disuelve; la tierra pasa a los hijos."))
            else:
                self._se_va(h, "quedaron solo menores, que se fueron con parientes de afuera")

    def _juntar_hogar(self, v, destino):
        """El hogar v se quedó sin nadie (su gente se fue a vivir a 'destino'): tierra, plata, animales y casa pasan allá."""
        for lid in list(v.lotes):
            if lid in self.lotes:
                self.lotes[lid].hogar = destino.id
                destino.lotes.append(lid)
        v.lotes = []
        destino.dinero += v.dinero
        v.dinero = 0.0
        if getattr(v, "ahorro", 0.0) > 0 and hasattr(self, "_retirar"):
            self._retirar(v, v.ahorro)
        destino.dinero += v.dinero
        v.dinero = 0.0
        if getattr(v, "deuda", 0.0) > 0:
            if getattr(destino, "deuda", 0.0) <= 0:
                destino.acreedor, destino.tasa = getattr(v, "acreedor", None), getattr(v, "tasa", 0.0)
            destino.deuda = getattr(destino, "deuda", 0.0) + v.deuda
            v.deuda = 0.0
        destino.reses += v.reses
        destino.mulas += v.mulas
        v.reses = v.mulas = 0
        if v.casa >= 0 and hasattr(self, "casas_vacias"):
            self.casas_vacias[int(v.casa)] = destino.id
        v.vivo = False

    def _repartir_herencia(self, h, herederos):
        """Reparte lo del hogar h por partes iguales entre los hogares de sus hijos e hijas: los lotes por área (cada lote
        va al que menos ha recibido), la plata y el ahorro en partes iguales y la casa queda a nombre del que menos
        tierra recibió."""
        lotes = sorted(h.lotes, key=lambda l: -self.lotes[l].ha if l in self.lotes else 0)
        h.lotes = []
        rec = {hh.id: 0.0 for hh in herederos}
        for lid in lotes:
            if lid not in self.lotes:
                continue
            hh = min(herederos, key=lambda x: rec[x.id])
            self.lotes[lid].hogar = hh.id
            hh.lotes.append(lid)
            rec[hh.id] += self.lotes[lid].ha
        plata = h.dinero + getattr(h, "ahorro", 0.0)
        h.dinero = 0.0
        if getattr(h, "ahorro", 0.0) > 0 and hasattr(self, "_retirar"):
            try:
                self._retirar(h, h.ahorro)
            except Exception:  # noqa: BLE001
                pass
            h.dinero = 0.0
        if hasattr(h, "ahorro"):
            h.ahorro = 0.0
        reses = h.reses
        h.reses = 0
        for k_, hh in enumerate(herederos):
            hh.dinero += plata / len(herederos)
            hh.reses += reses // len(herederos) + (1 if k_ < reses % len(herederos) else 0)
            hh.historia.append((self.semana, f"Hereda de la familia {h.apellido}: {rec[hh.id]:.1f} ha y ${plata / len(herederos):.0f}."))
        if h.casa >= 0 and hasattr(self, "casas_vacias"):
            dueno = min(herederos, key=lambda x: rec[x.id])
            self.casas_vacias[int(h.casa)] = dueno.id

    def _casar(self, hm, mj):
        Dm = self.E["demografia"]
        hp, mp = self.hogares[self.p_hogar[hm]], self.hogares[self.p_hogar[mj]]
        # un viudo o una viuda con casa propia recibe a su nueva pareja en su casa (con sus hijos y su tierra)
        for cabeza, otro, hc, ho in ((hm, mj, hp, mp), (mj, hm, mp, hp)):
            if self.p_pareja[cabeza] == -2 and hc.casa >= 0 and not any(
                    self.p_vivo[q] and q in (self.p_padre[cabeza], self.p_madre[cabeza]) for q in hc.miembros):
                if otro in ho.miembros:
                    ho.miembros.remove(otro)
                hc.miembros.append(otro)
                self.p_hogar[otro] = hc.id
                self.p_pareja[hm], self.p_pareja[mj] = mj, hm
                hc.historia.append((self.semana, f"{self.p_nombre[cabeza]} se vuelve a casar, con {self.p_nombre[otro]}."))
                if not [q for q in ho.miembros if self.p_vivo[q]]:
                    self._juntar_hogar(ho, hc)
                return
        ape = self._ape1(hm) or hp.apellido
        nuevo = self._nuevo_hogar(ape)
        for p, viejo in ((hm, hp), (mj, mp)):
            if p in viejo.miembros:
                viejo.miembros.remove(p)
            self.p_hogar[p] = nuevo.id
        nuevo.miembros = [hm, mj]
        self.p_pareja[hm], self.p_pareja[mj] = mj, hm
        nuevo.dinero = 0.12 * hp.dinero + 0.12 * mp.dinero
        hp.dinero *= 0.88
        mp.dinero *= 0.88
        nuevo.padres = [hp.id, mp.id]
        hp.hijos_hogares.append(nuevo.id)
        mp.hijos_hogares.append(nuevo.id)
        nuevo.despensa = {"maiz": 60.0}
        nuevo.semilla, nuevo.fertil = hp.semilla or mp.semilla, hp.fertil or mp.fertil
        for v in (hp, mp):                                   # si una de las casas queda vacía, lo suyo pasa al hogar nuevo
            if v.vivo and not [q for q in v.miembros if self.p_vivo[q]]:
                self._juntar_hogar(v, nuevo)
        # se van a vivir cerca de la familia de él o de la de ella: más probable donde hay más tierra que repartir
        ha_p = sum(self.lotes[l].ha for l in hp.lotes if l in self.lotes)
        ha_m = sum(self.lotes[l].ha for l in mp.lotes if l in self.lotes)
        lado = hp if self.rng.random() < (ha_p + 1) / (ha_p + ha_m + 2) else mp
        if lado.casa < 0:
            lado = hp if lado is mp else mp
        if len(lado.lotes) >= 3:                              # un lote de esa familia, si le sobran
            lid = lado.lotes.pop()
            self.lotes[lid].hogar = nuevo.id
            nuevo.lotes.append(lid)
        casa = None
        if hasattr(self, "_casa_vacia"):
            casa = self._casa_vacia(nuevo, lado.casa, 1.5)
        if casa is None and lado.casa >= 0:
            casa = self._buscar_sitio(lado.casa, radio_km=1.5, cerca_de=lado.casa)
        if casa is None:
            casa = self._buscar_sitio(max(hp.casa, mp.casa))
        if casa is None:
            self._se_va(nuevo, "no encontraron tierra para su hogar")
            return
        self._poner_casa(nuevo, casa)
        nuevo.historia.append((self.semana, f"{self.p_nombre[hm]} y {self.p_nombre[mj]} forman hogar, cerca de la familia "
                                            f"{'de él' if lado is hp else 'de ella'}."))

    # ------------------------------------------------------------------ asentamientos
    def _asentamientos_mes(self):
        """Asentamientos: donde viven muchas familias a menos de ~700 m (una vereda es dispersa) aparece un centro; su
        población es la de su zona (hasta ~1,5 km). Los centros no se mueven; los sin tierra se mudan a ellos."""
        from scipy.ndimage import uniform_filter, maximum_filter
        A = self.E["asentamientos"]
        niveles = A["niveles"]
        pob = np.zeros((self.nyc, self.nxc), np.float64)
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                i, j = divmod(h.casa, self.nx)
                pob[i // self.fc, j // self.fc] += sum(1 for p in h.miembros if self.p_vivo[p])
        lado = self.fc * self.dx                                  # m por celda gruesa
        r = max(1, int(round(700 / lado)))
        dens = uniform_filter(pob, size=2 * r + 1, mode="constant") * (2 * r + 1) ** 2
        sep = max(2, int(round(1500 / lado)))
        pico = (dens >= maximum_filter(dens, size=2 * sep + 1) - 1e-9) & (dens >= niveles[0][1])
        vivos = [a for a in self.asentamientos if a["vivo"]]
        centros = [(a["i"] // self.fc, a["j"] // self.fc, a) for a in vivos]
        cambio = False
        for ci, cj in sorted(zip(*np.nonzero(pico)), key=lambda t: -dens[t]):
            if any(math.hypot(ci - a, cj - b) < sep for a, b, _ in centros):
                continue
            # centro: la casa más cercana a la celda de mayor densidad
            ii, jj = int((ci + 0.5) * self.fc), int((cj + 0.5) * self.fc)
            mejor = None
            for h in self.hogares.values():
                if h.vivo and h.casa >= 0:
                    i, j = divmod(h.casa, self.nx)
                    d = (i - ii) ** 2 + (j - jj) ** 2
                    if mejor is None or d < mejor[0]:
                        mejor = (d, i, j)
            if mejor:
                _, ii, jj = mejor
            nombre = self._nombre_lugar(ii, jj)
            a = {"id": self.sig_asent, "nombre": nombre, "i": ii, "j": jj, "nivel": 0, "poblacion": int(dens[ci, cj]),
                 "fundado": self.semana, "vivo": True, "max_nivel": 0, "historia": []}
            self.sig_asent += 1
            self.asentamientos.append(a)
            centros.append((ii // self.fc, jj // self.fc, a))
            txt = f"Se funda {nombre}: ya viven {int(dens[ci, cj])} personas alrededor."
            a["historia"].append((self.semana, txt))
            self._noticia("asentamiento", txt, *self._xy(ii * self.nx + jj))
            cambio = True
        # junto a cada puerta nace un caserío desde el comienzo: tiendas, bodegas y posada para los que llegan
        for pu in self.puertas:
            pi_, pj_ = int(pu["i"]), int(pu["j"])
            if any(math.hypot(pi_ // self.fc - a, pj_ // self.fc - b) < sep for a, b, _ in centros):
                continue
            nombre = pu.get("lugar") or self._nombre_lugar(pi_, pj_)
            a = {"id": self.sig_asent, "nombre": nombre, "i": pi_, "j": pj_, "nivel": 0, "poblacion": 0,
                 "fundado": self.semana, "vivo": True, "max_nivel": 0, "historia": [], "puerta": True}
            self.sig_asent += 1
            self.asentamientos.append(a)
            centros.append((pi_ // self.fc, pj_ // self.fc, a))
            txt = f"Junto {T7.al_de(pu['nombre'], 'a')} nace el caserío de {nombre}: tiendas, bodegas y una posada para los que llegan."
            a["historia"].append((self.semana, txt))
            self._noticia("asentamiento", txt, *self._xy(pi_ * self.nx + pj_))
            cambio = True
        # población de cada uno: su zona (la celda gruesa va al centro más cercano a menos de ~1,5 km)
        if centros:
            yy, xx = np.mgrid[0:self.nyc, 0:self.nxc]
            d = np.stack([np.hypot(yy - a, xx - b) for a, b, _ in centros])
            cerca = np.argmin(d, axis=0)
            dentro = d.min(axis=0) <= sep
            tot = np.bincount(cerca[dentro].ravel(), weights=pob[dentro].ravel(), minlength=len(centros))
            for k, (_, _, a) in enumerate(centros):
                a["poblacion"] = int(tot[k])
                n = a["poblacion"]
                if n < niveles[0][1] * 0.5 and self.semana - a["fundado"] > 52 and not a.get("puerta"):
                    a["vivo"] = False
                    txt = f"{a['nombre']} queda casi vacío: sus familias se fueron o se dispersaron."
                    a["historia"].append((self.semana, txt))
                    self._noticia("asentamiento", txt, *self._xy(a["i"] * self.nx + a["j"]))
                    cambio = True
                    continue
                nivel = max([q for q, (_, umbral) in enumerate(niveles) if n >= umbral] or [0])
                if nivel > a["max_nivel"]:
                    txt = f"{a['nombre']} pasa a ser {niveles[nivel][0]}: {n} habitantes en su zona."
                    if niveles[nivel][0] == A["mercado_desde"]:
                        txt += " Ya tiene plaza de mercado."
                    a["historia"].append((self.semana, txt))
                    self._noticia("asentamiento", txt, *self._xy(a["i"] * self.nx + a["j"]))
                    a["max_nivel"] = nivel
                    cambio = True
                a["nivel"] = nivel
        # cuántas familias más quiere cada pueblo en su casco este mes (CASCO_FRAC de su comarca)
        self._casco_falta = {}
        vivos = [a for a in self.asentamientos if a["vivo"]]
        if vivos:
            casas = np.array([divmod(h.casa, self.nx) for h in self.hogares.values() if h.vivo and h.casa >= 0], float).reshape(-1, 2)
            for a in vivos:
                if not len(casas):
                    break
                d = np.hypot(casas[:, 0] - a["i"], casas[:, 1] - a["j"]) * self.dx
                comarca = int((d <= CASCO_RADIO_KM * 1000).sum())
                en_casco = int((d <= R_CASCO_M).sum())
                self._casco_falta[a["id"]] = max(0, int(round(CASCO_FRAC * comarca)) - en_casco)
        if cambio or self.semana % 26 == 0:
            self._recalcular_transporte()

    def _sitio_en_pueblo(self, a):
        """Un solar libre y plano en el casco del pueblo (a menos de ~200 m de su centro)."""
        if hasattr(self, "planes"):                   # con plano urbano: el lote libre más cercano a la plaza
            pl = self.planes.get(a["id"])
            if pl is not None:
                occ = self._ocupados(a["id"])
                llenas = {int(pl["celda"][k]) for k in occ}
                for k in pl["orden"]:
                    if k not in occ and self._lote_vale(pl, k, llenas):
                        return int(pl["celda"][k])
                return None
        r = max(3, int(200 / self.dx))
        i0, i1, j0, j1 = max(0, a["i"] - r), min(self.ny, a["i"] + r + 1), max(0, a["j"] - r), min(self.nx, a["j"] + r + 1)
        libre = np.isin(self.uso[i0:i1, j0:j1], LIBRE_USOS + (CULTIVO, POTRERO)) & (self.lote_de[i0:i1, j0:j1] == -1) \
            & (self.pend[i0:i1, j0:j1] < 0.5)
        if not libre.any():
            return None
        yy, xx = np.mgrid[i0:i1, j0:j1]
        d = np.hypot(yy - a["i"], xx - a["j"]) + self.rng.random(libre.shape) * 2
        d = np.where(libre, d, np.inf)
        q = int(np.argmin(d))
        return int((i0 + q // (j1 - j0)) * self.nx + (j0 + q % (j1 - j0)))

    def _asentamiento_cerca(self, flat, km=1.0):
        i, j = divmod(int(flat), self.nx)
        mejor, dm = None, km * 1000 / self.dx
        for a in self.asentamientos:
            if not a["vivo"]:
                continue
            d = math.hypot(a["i"] - i, a["j"] - j)
            if d < dm:
                mejor, dm = a, d
        return mejor

    # ------------------------------------------------------------------ nombres de lugar
    GENERO = {"ceiba": "f", "palma": "f", "guadua": "f", "palma de cera": "f"}

    def _nombre_lugar(self, i, j, puerta=False):
        """Nombre según el lugar: agua, frío o calor, relieve y árbol dominante."""
        r = max(3, int(300 / self.dx))
        i0, i1, j0, j1 = max(0, i - r), min(self.ny, i + r + 1), max(0, j - r), min(self.nx, j + r + 1)
        rg = np.random.default_rng(self.semilla * 7919 + i * 131 + j)
        T = float(self.T0[i, j])
        orden = int(self.strahler[i0:i1, j0:j1].max())
        ancho = float(self.ancho_rio[i0:i1, j0:j1].max())
        lago = bool(self.lago[i0:i1, j0:j1].any())
        pend = float(self.pend[i0:i1, j0:j1].mean())
        rel = float(self.z[i, j] - self.z[i0:i1, j0:j1].mean())
        a = self.arb[i0:i1, j0:j1]
        e = self.arb_esp[i0:i1, j0:j1]
        cuenta = np.bincount(e[a >= 2].ravel(), minlength=len(self.especies)) if (a >= 2).any() else None
        arbol = self.especies[int(np.argmax(cuenta))] if cuenta is not None and cuenta.max() > 3 else None
        col = self.E["arboles"]["colectivo"]
        frio = T < 15
        calido = T >= 23
        seco = float(self.Pmm[i, j]) < 1300
        cands = []

        def de(sp):
            g = self.GENERO.get(sp, "m")
            nom = sp.capitalize() if " " not in sp else sp[0].upper() + sp[1:]
            return f"de la {nom}" if g == "f" else f"del {nom}"
        if ancho >= 10 or orden >= 5:
            pez = "Capitán" if frio else rg.choice(["Bagre", "Bocachico"])
            cands += [f"Puerto {pez}", f"Puerto {rg.choice(['Nuevo', 'Claro', 'Viejo'])}", "La Playa", f"Playa {rg.choice(['Larga', 'Rica', 'Grande'])}"]
        elif orden >= 3:
            cands += ["La Vega", f"Vega {rg.choice(['Honda', 'Larga', 'Grande', 'Bonita'])}", f"Quebrada {rg.choice(['Honda', 'Clara', 'Negra', 'Seca' if seco else 'Grande'])}"]
        if lago:
            cands += ["La Laguna", f"Laguna {rg.choice(['Verde', 'Clara', 'Grande', 'Negra'])}"]
        if frio:
            cands += ["Aguas Frías", "El Frío", f"Alto {rg.choice(['Frío', 'Bonito', 'Grande'])}"]
        if pend > 0.45 or rel > 25:
            if arbol:
                cands += [f"Loma {de(arbol)}", f"Alto {de(arbol)}", f"Cuchilla {de(arbol)}"]
            cands += ["La Cuchilla", f"Loma {rg.choice(['Larga', 'Linda', 'Alta', 'Redonda'])}"]
        if pend < 0.12:
            cands += [f"Llano {rg.choice(['Grande', 'Seco' if seco else 'Verde', 'Bonito', 'Largo'])}", "La Sabana" if calido else "La Planada"]
        if calido and not seco:
            cands += [f"El {rg.choice(['Bosque', 'Retiro', 'Encanto', 'Porvenir'])}"]
        if arbol:
            colectivo = col.get(arbol, arbol.capitalize())
            cands += ["Las Palmas" if colectivo == "Palmas" else f"El {colectivo}"] * 2
        if not cands:
            cands = [f"El {rg.choice(['Porvenir', 'Retiro', 'Encanto', 'Progreso', 'Recreo'])}"]
        rg.shuffle(cands)
        for c in cands:
            c = c.replace("El El ", "El ").replace("El La", "La")
            if c not in self.nombres_usados:
                self.nombres_usados.add(c)
                return c
        base = cands[0]
        for suf in ("Alto", "Bajo", "Nuevo", "Segundo"):
            c = f"{base} {suf}" if suf in ("Alto", "Bajo") else f"{base} ({suf})"
            if c not in self.nombres_usados:
                self.nombres_usados.add(c)
                return c
        return base

    # ------------------------------------------------------------------ año, noticias, series
    def _anio(self):
        self._anio_fase2()
        self._anio_arboles()
        self._anio_fase4()
        self._anio_fase7()
        self._aptitudes()
        anio = (self.semana + 1) // SEM_ANIO
        pob = sum(1 for v in self.p_vivo if v)
        for umbral in (500, 1000, 2000, 5000, 10000, 20000, 50000):
            if pob >= umbral and f"pob_{umbral}" not in self.hitos:
                self.hitos.add(f"pob_{umbral}")
                self._noticia("poblacion", f"El territorio pasa de {_mil(umbral)} habitantes.")
        ha_b = float((self.uso == BOSQUE).sum()) * self.dx * self.dx / 10000
        if anio % 10 == 0:
            self._noticia("territorio", f"Año {anio}: quedan {_mil(ha_b)} ha de monte; viven {_mil(pob)} personas.")
        self.ver_mapa += 1

    def _xy(self, flat):
        i, j = divmod(int(flat), self.nx)
        return (j + 0.5) * self.dx / 1000, (i + 0.5) * self.dx / 1000

    def _noticia(self, tipo, texto, x=None, y=None):
        self.noticias.append({"n": len(self.noticias), "semana": self.semana, "tipo": tipo, "texto": texto, "x": x, "y": y})

    def _catalogo_series(self):
        cat = []

        def s(id_, nombre, unidad, grupo, definicion):
            cat.append({"id": id_, "nombre": nombre, "unidad": unidad, "grupo": grupo, "definicion": definicion,
                        "frecuencia": "semanal"})
        s("lluvia_mm", "Lluvia de la semana", "mm", "Clima", "Lluvia media sobre el mapa en la semana (temporada × fase húmeda/seca × azar).")
        s("lluvia_12m_mm", "Lluvia de los últimos 12 meses", "mm", "Clima", "Suma móvil de 52 semanas de la lluvia semanal.")
        s("anomalia_lluvia_pct", "Anomalía de lluvia (12 meses)", "%", "Clima", "Lluvia de 12 meses frente a la normal del mapa.")
        s("indice_enso", "Fase húmeda / seca", "índice", "Clima", "Índice tipo El Niño / La Niña: positivo = años secos, negativo = húmedos.")
        s("calentamiento_c", "Calentamiento", "°C", "Clima", "Aumento de temperatura sobre el clima inicial (escenario de cambio climático).")
        s("temperatura_c", "Temperatura media del mapa", "°C", "Clima", "Temperatura media del mapa más el calentamiento.")
        s("poblacion", "Población", "personas", "Población", "Personas que viven en el territorio.")
        s("hogares", "Hogares", "hogares", "Población", "Hogares que viven en el territorio.")
        s("tamano_hogar", "Tamaño medio del hogar", "personas", "Población", "Personas por hogar.")
        s("edad_media", "Edad media", "años", "Población", "Edad media de los habitantes.")
        s("ninos_pct", "Menores de 15 años", "%", "Población", "Fracción de la población con menos de 15 años.")
        s("nacimientos", "Nacimientos", "personas/mes", "Población", "Nacimientos del mes (se registran la primera semana de cada mes).")
        s("muertes", "Muertes", "personas/mes", "Población", "Muertes del mes por todas las causas.")
        for c, txt in (("hambre", "hambre"), ("infantil", "mortalidad infantil (< 5 años)"), ("vejez", "vejez"),
                       ("fiebres", "fiebres de tierra caliente"), ("enfermedad", "otras enfermedades")):
            s(f"muertes_{c}", f"Muertes por {txt}", "personas/mes", "Población", f"Muertes del mes cuya causa fue {txt}.")
        s("llegadas", "Llegadas", "personas/semana", "Población", "Personas que llegan por las puertas.")
        s("salidas", "Salidas", "personas/semana", "Población", "Personas que se van del territorio.")
        s("asentamientos", "Asentamientos", "número", "Población", "Caseríos, veredas, corregimientos y pueblos con vida.")
        s("pob_mayor", "Población del asentamiento mayor", "personas", "Población", "Habitantes del asentamiento más grande.")
        B = self.E["bienes"]
        for g in self.bienes:
            if B[g]["grupo"] != "importado":
                s(f"prod_{g}", f"Producción de {B[g]['nombre'].lower()}", f"{B[g]['unidad']}/semana", "Producción",
                  f"Cantidad de {B[g]['nombre'].lower()} producida en la semana (cosechas, ordeño, sacrificio, tala).")
        for g in self.bienes:
            s(f"precio_ext_{g}", f"Precio externo: {B[g]['nombre'].lower()}", f"$/{B[g]['unidad']}", "Precios",
              f"Precio de {B[g]['nombre'].lower()} en el mundo exterior, puesto en la puerta.")
        for g in self.bienes:
            if B[g]["grupo"] in ("comida", "bosque"):
                s(f"precio_local_{g}", f"Precio local: {B[g]['nombre'].lower()}", f"$/{B[g]['unidad']}", "Precios",
                  f"Precio medio de {B[g]['nombre'].lower()} en los mercados del territorio.")
        s("salario", "Salario rural", "$/jornal", "Economía", "Pago de un jornal en el mercado de trabajo del territorio.")
        s("jornales", "Jornales contratados", "jornales/semana", "Economía", "Trabajo pagado entre hogares en la semana.")
        s("ingreso_pc", "Ingreso por persona", "$/semana", "Economía", "Ingreso monetario medio por habitante en la semana (ventas, jornales, arriería).")
        s("dinero_total", "Dinero de los hogares", "$", "Economía", "Suma del dinero de todos los hogares.")
        s("dinero_mediano", "Dinero del hogar mediano", "$", "Economía", "Mediana del dinero por hogar.")
        s("gini", "Desigualdad (Gini del dinero)", "0-1", "Economía", "Coeficiente de Gini del dinero de los hogares.")
        s("exportaciones", "Exportaciones", "$/semana", "Economía", "Valor, a precio externo, de lo que sale por las puertas.")
        s("importaciones", "Importaciones", "$/semana", "Economía", "Valor, a precio externo, de lo que entra por las puertas.")
        s("transporte", "Gasto en transporte", "$/semana", "Economía", "Lo que cuesta llevar carga a los mercados y a la puerta.")
        s("ingreso_arrieros", "Ingreso de los arrieros", "$/semana", "Economía", "Parte del transporte que cobran los arrieros del territorio.")
        s("arrieros", "Hogares arrieros", "hogares", "Economía", "Hogares que viven de arriar carga con mulas.")
        s("hambre_pct", "Hogares con hambre", "%", "Economía", "Hogares que esta semana comieron menos del 85 % de lo que necesitan.")
        s("adopcion_semilla_pct", "Hogares con semilla mejorada", "%", "Economía", "Hogares que adoptaron semilla mejorada.")
        s("adopcion_fertilizante_pct", "Hogares con fertilizante", "%", "Economía", "Hogares que adoptaron fertilizante.")
        s("cosechas_perdidas", "Cosechas perdidas por clima", "lotes/semana", "Economía", "Cosechas con menos del 60 % de lo normal por sequía o exceso de lluvia.")
        for u, nombre in ((BOSQUE, "monte"), (ABIERTO, "abierto natural"), (RASTROJO, "rastrojo"), (ROZA, "roza (tumbando)"),
                          (CULTIVO, "cultivos"), (POTRERO, "potreros"), (SOLAR, "solares (casas)")):
            s(f"ha_{USOS[u].split(' ')[0]}", f"Área de {nombre}", "ha", "Territorio", f"Hectáreas con uso '{USOS[u]}'.")
        for k, c in self.E["cultivos"].items():
            s(f"ha_cult_{k}", f"Área de {c['nombre'].lower()}", "ha", "Territorio", f"Hectáreas sembradas con {c['nombre'].lower()}.")
        s("arboles", "Árboles vivos", "árboles", "Territorio", "Árboles de más de ~10 cm de tronco (individuos reales).")
        s("arboles_talados", "Árboles talados", "árboles/semana", "Territorio", "Árboles tumbados en la semana para abrir lotes y solares.")
        s("arboles_regenerados", "Árboles nuevos (regeneración)", "árboles/año", "Territorio", "Árboles que nacieron en el último año en monte y rastrojo.")
        s("madera_m3", "Madera extraída", "m³/semana", "Territorio", "Madera y leña aprovechadas de las tumbas.")
        s("fertilidad_cultivos", "Fertilidad de los cultivos", "0-1", "Territorio", "Fertilidad media del suelo en las celdas cultivadas.")
        s("suelo_degradado_ha", "Suelo degradado", "ha", "Territorio", "Hectáreas con fertilidad menor a 0,3.")
        s("tierra_ocupada_pct", "Tierra apropiada", "%", "Territorio", "Fracción de la tierra utilizable que tiene dueño.")
        s("reses", "Reses", "cabezas", "Ganadería", "Ganado vacuno en el territorio.")
        s("mulas", "Mulas", "cabezas", "Ganadería", "Mulas de carga en el territorio.")
        cat += self._series_fase2()
        cat += self._series_fase3()
        cat += self._series_fase4()
        self.catalogo = cat
        self.series = {c["id"]: [] for c in cat}
        self.series["semana"] = []

    def _registrar(self):
        S, C = self.series, self.contador
        S["semana"].append(self.semana)
        vivos_h = [h for h in self.hogares.values() if h.vivo]
        pers = [p for p in range(len(self.p_vivo)) if self.p_vivo[p]]
        pob = len(pers)
        lh = self.lluvia_hist[-52:]

        def put(k, v):
            S[k].append(round(float(v), 4))
        put("lluvia_mm", self.lluvia_sem_mm)
        put("lluvia_12m_mm", sum(lh) * (52 / max(1, len(lh))))
        put("anomalia_lluvia_pct", (sum(lh) * (52 / max(1, len(lh))) / self.P_media - 1) * 100)
        put("indice_enso", self.clima_e)
        put("calentamiento_c", self.dT)
        put("temperatura_c", float(self.T0.mean()) + self.dT)
        put("poblacion", pob)
        put("hogares", len(vivos_h))
        put("tamano_hogar", pob / max(1, len(vivos_h)))
        edades = [self.edad(p) for p in pers]
        put("edad_media", np.mean(edades) if edades else 0)
        put("ninos_pct", 100 * np.mean([e < 15 for e in edades]) if edades else 0)
        for k in ("nacimientos", "muertes", "muertes_hambre", "muertes_infantil", "muertes_vejez", "muertes_fiebres",
                  "muertes_enfermedad", "llegadas", "salidas", "jornales", "exportaciones", "importaciones", "transporte",
                  "ingreso_arrieros", "cosechas_perdidas", "madera_m3"):
            put(k, C.get(k, 0))
        vivos_a = [a for a in self.asentamientos if a["vivo"]]
        put("asentamientos", len(vivos_a))
        put("pob_mayor", max([a["poblacion"] for a in vivos_a], default=0))
        for g in self.bienes:
            if f"prod_{g}" in S:
                put(f"prod_{g}", C.get(f"prod_{g}", 0))
            put(f"precio_ext_{g}", self.p_ext[g])
            if f"precio_local_{g}" in S:
                put(f"precio_local_{g}", np.mean([m["p"][g] for m in self.mercados]))
        put("salario", self.salario)
        dinero = [h.dinero for h in vivos_h]
        put("ingreso_pc", sum(h.ingreso_sem for h in vivos_h) / max(1, pob))
        put("dinero_total", sum(dinero))
        put("dinero_mediano", np.median(dinero) if dinero else 0)
        put("gini", _gini(dinero) if dinero else 0)
        put("arrieros", sum(1 for h in vivos_h if h.arriero))
        put("hambre_pct", 100 * C.get("hogares_hambre", 0) / max(1, C.get("hogares_vivos", 1)))
        put("adopcion_semilla_pct", 100 * np.mean([h.semilla for h in vivos_h]) if vivos_h else 0)
        put("adopcion_fertilizante_pct", 100 * np.mean([h.fertil for h in vivos_h]) if vivos_h else 0)
        if self.semana % 4 == 0 or not hasattr(self, "_terr"):
            T_ = {}
            cuenta = np.bincount(self.uso.ravel(), minlength=12)
            ha = self.dx * self.dx / 10000
            for u in (BOSQUE, ABIERTO, RASTROJO, ROZA, CULTIVO, POTRERO, SOLAR):
                T_[f"ha_{USOS[u].split(' ')[0]}"] = cuenta[u] * ha
            cc = np.bincount(self.cult.ravel(), minlength=len(self.E["cultivos"]) + 1)
            for q, k in enumerate(self.E["cultivos"]):
                T_[f"ha_cult_{k}"] = cc[q + 1] * ha
            T_["arboles"] = int((self.arb >= 2).sum())
            cul = self.uso == CULTIVO
            T_["fertilidad_cultivos"] = float(self.fert[cul].mean()) if cul.any() else 0
            util = (self.uso != AGUA) & (self.uso != ROCA)
            T_["suelo_degradado_ha"] = float(((self.fert < 0.3) & util).sum()) * ha
            T_["tierra_ocupada_pct"] = 100 * float(((self.lote_de >= 0) | (self.uso == SOLAR)).sum()) / max(1, int(util.sum()))
            self._terr = T_
        for k, v in self._terr.items():
            put(k, v)
        put("arboles_talados", self.talados_sem)
        put("arboles_regenerados", self.regenerados_anio)
        put("reses", sum(h.reses for h in vivos_h))
        put("mulas", sum(h.mulas for h in vivos_h))
        self._registrar_fase2(put)
        self._registrar_fase3(put)
        self._registrar_fase4(put)
        self._registrar_fase6(put)
        self._registrar_fase7(put)
        self._registrar_fase8(put)
        self._registrar_fase10(put)

    # ------------------------------------------------------------------ vistas para la página
    def resumen(self):
        S = self.series
        ult = lambda k: S[k][-1] if S.get(k) else 0
        return {"semana": self.semana, "anio": self.semana // SEM_ANIO, "semana_anio": self.semana % SEM_ANIO,
                "poblacion": ult("poblacion"), "hogares": ult("hogares"), "asentamientos": ult("asentamientos"),
                "ha_monte": ult("ha_bosque"), "ha_cultivo": ult("ha_cultivo"), "ha_potrero": ult("ha_potrero"),
                "salario": ult("salario"), "hambre_pct": ult("hambre_pct"), "calentamiento": ult("calentamiento_c"),
                "lluvia_12m": ult("lluvia_12m_mm"), "gini": ult("gini"), "ingreso_pc": ult("ingreso_pc"),
                "reses": ult("reses"), "arboles": ult("arboles"), "pae": ult("pae"), "tesoro": ult("tesoro"),
                "municipio": self.municipio["nombre"] if self.municipio else None, "eventos": len(self.eventos),
                "presos": ult("presos"), "km_caminos": sum(ult(f"km_camino_{n}") for n in range(1, 5))}

    def pueblos(self):
        nv = self.E["asentamientos"]["niveles"]
        return [{"id": a["id"], "nombre": a["nombre"], "x": (a["j"] + 0.5) * self.dx / 1000, "y": (a["i"] + 0.5) * self.dx / 1000,
                 "nivel": a["nivel"], "nivel_txt": nv[a["nivel"]][0], "poblacion": a["poblacion"], "vivo": a["vivo"]}
                for a in self.asentamientos] + [{"id": f"p{p['id']}", "nombre": p["nombre"], "x": p["x"], "y": p["y"],
                                                 "nivel": -1, "nivel_txt": "puerta", "poblacion": 0, "vivo": True}
                                                for p in self.puertas] + (
            [{"id": "muelle", "nombre": self.muelle["nombre"], "x": self.muelle["x"], "y": self.muelle["y"], "nivel": -1,
              "nivel_txt": "puerto", "poblacion": 0, "vivo": True}] if getattr(self, "muelle", None) else [])

    def imagen_uso(self, f=1):
        """RGBA del uso humano del suelo (transparente donde no hay nada humano), fila 0 = norte."""
        rgba = np.zeros((self.ny, self.nx, 4), np.uint8)
        rgba[self.uso == RASTROJO] = (156, 164, 96, 150)
        rgba[self.uso == ROZA] = (128, 86, 54, 215)
        rgba[self.uso == POTRERO] = (206, 214, 118, 205)
        for q, k in enumerate(self.E["cultivos"]):
            m = self.cult == q + 1
            if m.any():
                rgba[m] = (*COLOR_CULTIVO.get(k, (200, 200, 120)), 225)
        rgba[self.uso == DERRUMBE] = (160, 128, 98, 235)
        rgba[self.uso == MINA] = (78, 70, 64, 240)
        rgba[self.uso == QUEMADO] = (46, 38, 34, 215)
        rgba[(self.lote_de == -2) & np.isin(self.uso, (BOSQUE, RASTROJO, ABIERTO))] = (24, 110, 60, 90)   # reserva forestal
        if hasattr(self, "calle_mask"):                 # casco: plaza y calles
            rgba[self.plaza_mask] = (120, 150, 90, 235)
            rgba[self.calle_mask] = (205, 196, 176, 245)
        rgba[self.uso == SOLAR] = (176, 38, 28, 255)
        if f > 1:
            rgba = rgba[::f, ::f]
        return np.flipud(rgba)

    def leyenda_uso(self):
        """Lo que de verdad hay en el mapa de usos: [nombre, color hex, ha], de más a menos área (cada cultivo con su
        propio color, el mismo de imagen_uso). Los caminos van aparte, solo los niveles que existen."""
        ha_c = self.dx * self.dx / 10000
        hexc = lambda c: "#%02x%02x%02x" % tuple(int(v) for v in c[:3])
        out = []
        bc = np.bincount(self.cult[self.cult > 0].ravel(), minlength=len(self.E["cultivos"]) + 1)
        for q, k in enumerate(self.E["cultivos"]):
            if bc[q + 1] > 0:
                out.append([self.E["cultivos"][k]["nombre"], hexc(COLOR_CULTIVO.get(k, (200, 200, 120))), round(float(bc[q + 1]) * ha_c, 1)])
        for u, nom, col in ((POTRERO, "Potrero", (206, 214, 118)), (RASTROJO, "Rastrojo", (156, 164, 96)), (ROZA, "Roza (tumbando)", (128, 86, 54)),
                            (DERRUMBE, "Derrumbe", (160, 128, 98)), (MINA, "Mina", (78, 70, 64)), (QUEMADO, "Quemado", (46, 38, 34))):
            n = int((self.uso == u).sum()) if u != POTRERO else int(((self.uso == u) & (self.cult == 0)).sum())
            if n:
                out.append([nom, hexc(col), round(n * ha_c, 1)])
        r = int(((self.lote_de == -2) & np.isin(self.uso, (BOSQUE, RASTROJO, ABIERTO))).sum())
        if r:
            out.append(["Reserva forestal", "#186e3c", round(r * ha_c, 1)])
        if getattr(self, "calle_mask", None) is not None and self.calle_mask.any():
            out.append(["Calles y plazas", "#cdc4b0", round(float((self.calle_mask | self.plaza_mask).sum()) * ha_c, 1)])
        out.sort(key=lambda e: -e[2])
        casas = int((self.uso == SOLAR).sum())
        if casas:
            out.append(["Casa", "#b0261c", None])
        niveles = sorted({int(e["nivel"]) for e in self.caminos.values()} | {int(t["nivel"]) for t in getattr(self, "trazados", {}).values()})
        return {"usos": out, "caminos": [n for n in niveles if n >= 1]}

    def ficha(self, tipo, ident=None, x=None, y=None):
        nv = self.E["asentamientos"]["niveles"]
        if tipo == "celda":
            j = int(np.clip(float(x) * 1000 / self.dx, 0, self.nx - 1))
            i = int(np.clip(float(y) * 1000 / self.dx, 0, self.ny - 1))
            a = self.arb[i, j]
            arboles = [{"especie": self.especies[int(self.arb_esp[i, j, k])], "estado": "tocón" if a[k] == 1 else "vivo",
                        "edad": int(a[k]) - 2 if a[k] >= 2 else None} for k in range(self.K) if a[k] >= 1]
            lid = int(self.lote_de[i, j])
            lote = None
            hogar = None
            if lid >= 0 and lid in self.lotes:
                lt = self.lotes[lid]
                lote = {"id": lid, "estado": lt.estado, "cultivo": (self.E["cultivos"][lt.cultivo]["nombre"]
                                                                     if lt.cultivo in self.E["cultivos"] else lt.cultivo),
                        "ha": round(lt.ha, 2), "sembrado_semana": lt.sembrado}
                hogar = lt.hogar
            if hogar is None:
                for h in self.hogares.values():
                    if h.vivo and h.casa >= 0:
                        hi, hj = divmod(h.casa, self.nx)
                        if abs(hi - i) <= 1 and abs(hj - j) <= 1:
                            hogar = h.id
                            break
            cerca = self._asentamiento_cerca(i * self.nx + j, 1.5)
            return {"tipo": "celda", "x": x, "y": y, "uso": USOS[int(self.uso[i, j])],
                    "altitud_m": round(float(self.z[i, j]) + self.cota), "temperatura_c": round(float(self.T0[i, j] + self.dT), 1),
                    "lluvia_mm": round(float(self.Pmm[i, j])), "pendiente_pct": round(float(self.pend[i, j]) * 100),
                    "fertilidad": round(float(self.fert[i, j]), 2), "arboles": arboles, "lote": lote, "hogar": hogar,
                    "cerca_de": cerca["nombre"] if cerca else None,
                    "cambio_relieve_m": round(float(self.z[i, j] - self.z0[i, j]), 1) if hasattr(self, "z0") else 0,
                    "inundable": bool(self.inund100[i, j] > 0.2) if hasattr(self, "inund100") else False,
                    "susceptibilidad_derrumbe": round(float(self.sus0[i, j]), 2) if hasattr(self, "sus0") else 0,
                    "camino": self._camino_cerca(i, j),
                    "fauna": self.fauna_cerca(float(x), float(y))[0], "peces": self.fauna_cerca(float(x), float(y))[1],
                    "aptitud": {self.E["cultivos"][k]["nombre"] if k in self.E["cultivos"] else "Potrero": round(float(v[i, j]), 2)
                                for k, v in self.apt.items() if v[i, j] > 0.05}}
        if tipo == "hogar":
            h = self.hogares.get(int(ident))
            if not h:
                return None
            miembros = [{"id": p, "nombre": self.p_nombre[p], "edad": round(self.edad(p) if self.p_vivo[p] else
                                                                            (self.p_muerte[p] - self.p_nac[p]) / SEM_ANIO),
                         "sexo": "mujer" if self.p_sexo[p] else "hombre", "vivo": self.p_vivo[p], "salud": round(self.p_salud[p], 2),
                         "herido": self.p_herido[p] > 0, "preso": self.p_preso[p] > self.semana, "causa": self.p_causa[p] or None}
                        for p in h.miembros]
            lotes = [{"id": l, "estado": self.lotes[l].estado, "ha": round(self.lotes[l].ha, 2),
                      "cultivo": self.E["cultivos"][self.lotes[l].cultivo]["nombre"] if self.lotes[l].cultivo in self.E["cultivos"]
                      else self.lotes[l].cultivo} for l in h.lotes]
            cerca = self._asentamiento_cerca(h.casa, 1.5) if h.casa >= 0 else None
            x_, y_ = self._xy(h.casa) if h.casa >= 0 else (None, None)
            return {"tipo": "hogar", "id": h.id, "nombre": f"Familia {h.apellido}", "vivo": h.vivo, "dinero": round(h.dinero, 1),
                    "bienestar": round(h.bienestar, 2), "reses": h.reses, "mulas": h.mulas, "arriero": h.arriero,
                    "semilla_mejorada": h.semilla, "fertilizante": h.fertil, "llego_semana": h.llego, "miembros": miembros,
                    "minero": T2.MINERALES[self.yacimientos[h.minero]["tipo"]][2] if getattr(h, "minero", None) is not None else None,
                    "lotes": lotes, "x": x_, "y": y_, "cerca_de": cerca["nombre"] if cerca else None,
                    "despensa": {self.E["bienes"][g]["nombre"]: round(q, 1) for g, q in h.despensa.items() if q > 0.5},
                    "historia": [{"semana": s, "texto": t} for s, t in h.historia[-30:]],
                    **(self.hogar_extra(h) if hasattr(self, "hogar_extra") else {})}
        if tipo == "persona":
            p = int(ident)
            if p < 0 or p >= len(self.p_nombre):
                return None
            hijos = [q for q in range(len(self.p_nombre)) if self.p_padre[q] == p or self.p_madre[q] == p]
            edad = self.edad(p) if self.p_vivo[p] else (self.p_muerte[p] - self.p_nac[p]) / SEM_ANIO
            return {"tipo": "persona", "id": p, "nombre": self.p_nombre[p], "sexo": "mujer" if self.p_sexo[p] else "hombre",
                    "edad": round(edad, 1), "vivo": self.p_vivo[p], "salud": round(self.p_salud[p], 2),
                    "nacio_semana": self.p_nac[p], "hogar": self.p_hogar[p], "causa": self.p_causa[p] or None,
                    "muerte_semana": self.p_muerte[p] if self.p_muerte[p] >= 0 else None,
                    "padre": {"id": self.p_padre[p], "nombre": self.p_nombre[self.p_padre[p]]} if self.p_padre[p] >= 0 else None,
                    "madre": {"id": self.p_madre[p], "nombre": self.p_nombre[self.p_madre[p]]} if self.p_madre[p] >= 0 else None,
                    "pareja": {"id": self.p_pareja[p], "nombre": self.p_nombre[self.p_pareja[p]]} if self.p_pareja[p] >= 0 else None,
                    "hijos": [{"id": q, "nombre": self.p_nombre[q], "vivo": self.p_vivo[q]} for q in hijos],
                    **(self.persona_social(p) if hasattr(self, "persona_social") else {})}
        if tipo == "pueblo":
            a = next((a for a in self.asentamientos if str(a["id"]) == str(ident)), None)
            if not a:
                return None
            hogares = [h for h in self.hogares.values() if h.vivo and h.casa >= 0 and
                       math.hypot(divmod(h.casa, self.nx)[0] - a["i"], divmod(h.casa, self.nx)[1] - a["j"]) * self.dx < 800]
            ha = {}
            for h in hogares:
                for l in h.lotes:
                    lt = self.lotes[l]
                    if lt.estado in ("cultivo", "potrero"):
                        nom = "Potrero" if lt.cultivo == "potrero" else self.E["cultivos"][lt.cultivo]["nombre"]
                        ha[nom] = ha.get(nom, 0) + lt.ha
            return {"tipo": "pueblo", "id": a["id"], "nombre": a["nombre"], "nivel": nv[a["nivel"]][0], "poblacion": a["poblacion"],
                    "fundado_semana": a["fundado"], "vivo": a["vivo"], "x": (a["j"] + 0.5) * self.dx / 1000,
                    "y": (a["i"] + 0.5) * self.dx / 1000,
                    "altitud_m": round(float(self.z[a["i"], a["j"]]) + self.cota),
                    "temperatura_c": round(float(self.T0[a["i"], a["j"]] + self.dT), 1),
                    "hogares_cerca": [{"id": h.id, "nombre": f"Familia {h.apellido}"} for h in hogares[:40]],
                    "servicios": [T2.SERVICIOS[s_["tipo"]][0] for s_ in getattr(self, "servicios", []) if s_["asent"] == a["id"]],
                    "cabecera": bool(self.municipio and self.municipio["cabecera"] == a["id"]),
                    "tesoro": round(self.municipio["tesoro"], 1) if self.municipio and self.municipio["cabecera"] == a["id"] else None,
                    "epidemia": self.epidemias[a["id"]]["enfermedad"] if a["id"] in getattr(self, "epidemias", {}) else None,
                    "camino": T2.NIVELES_CAMINO[a.get("camino", 0)] or None, "estacion_tren": bool(a.get("estacion")),
                    "usos_ha": {k: round(v, 1) for k, v in sorted(ha.items(), key=lambda kv: -kv[1])},
                    "historia": [{"semana": s, "texto": t} for s, t in a["historia"]]}
        if hasattr(self, "ficha_extra"):
            return self.ficha_extra(tipo, ident)
        return None


# ---------------------------------------------------------------------- partidas en curso (hilo por partida)
VELOCIDADES = {"lenta": 1.0, "normal": 0.25, "rapida": 0.0}


class Corredor:
    def __init__(self, partida, carpeta):
        self.p = partida
        self.carpeta = carpeta
        self.lock = threading.Lock()
        self.corriendo = False
        self.velocidad = "normal"
        self.hilo = None
        self.error = None
        self.ms_paso = 0.0
        self.lock_guardar = threading.Lock()          # un solo guardado a la vez (el automático y el de pausa chocaban)
        self.error_guardado = None
        self.guardada = None

    def play(self, velocidad=None):
        if velocidad in VELOCIDADES:
            self.velocidad = velocidad
        if self.corriendo:
            return
        self.corriendo = True
        self.hilo = threading.Thread(target=self._bucle, daemon=True)
        self.hilo.start()

    def pausa(self):
        self.corriendo = False

    def _bucle(self):
        import traceback
        ultimo_guardado = time.time()
        while self.corriendo:
            t0 = time.time()
            try:
                with self.lock:
                    self.p.paso()
            except Exception as ex:  # noqa: BLE001
                self.error = f"{type(ex).__name__}: {ex}"
                traceback.print_exc()
                self.corriendo = False
                break
            dt = time.time() - t0
            self.ms_paso = 0.9 * self.ms_paso + 0.1 * dt * 1000 if self.ms_paso else dt * 1000
            if time.time() - ultimo_guardado > 120:
                try:
                    self.guardar()
                except Exception:  # noqa: BLE001  (un guardado fallido no detiene la partida; se reintenta en 2 min)
                    traceback.print_exc()
                ultimo_guardado = time.time()
            espera = VELOCIDADES[self.velocidad] - dt
            if espera > 0:
                time.sleep(espera)
            else:
                time.sleep(0.001)

    def guardar(self):
        """Guarda la partida. Un solo guardado a la vez; cada uno escribe su propio temporal y lo pone en su sitio con
        reintentos (en Windows el antivirus o el indexador pueden tener el archivo abierto unos segundos). Si al final no
        se pudo, queda en error_guardado (la página lo muestra) y se lanza la excepción."""
        os.makedirs(self.carpeta, exist_ok=True)
        with self.lock_guardar:
            with self.lock:
                datos = pickle.dumps(self.p, protocol=pickle.HIGHEST_PROTOCOL)
                meta = {"pid": self.p.pid, "nombre": self.p.nombre, "semana": self.p.semana, "creada": self.p.creada,
                        "guardada": time.time(), "poblacion": self.p.series["poblacion"][-1] if self.p.series["poblacion"] else 0,
                        "form": self.p.form}
            destino = os.path.join(self.carpeta, "partida.pkl")
            for viejo in os.listdir(self.carpeta):        # temporales de guardados que fallaron antes
                if viejo.startswith("partida.pkl.") and viejo.endswith(".tmp"):
                    try:
                        os.remove(os.path.join(self.carpeta, viejo))
                    except OSError:
                        pass
            tmp = os.path.join(self.carpeta, f"partida.pkl.{os.getpid()}.{int(time.time() * 1000)}.tmp")
            ultimo = None
            try:
                with open(tmp, "wb") as f:
                    f.write(datos)
                    f.flush()
                    os.fsync(f.fileno())
                del datos
                for intento in range(40):                 # hasta ~20 s
                    try:
                        os.replace(tmp, destino)
                        ultimo = None
                        break
                    except PermissionError as ex:
                        ultimo = ex
                        time.sleep(0.5)
                if ultimo is not None:
                    raise ultimo
                mtmp = os.path.join(self.carpeta, "meta.json.tmp")
                with open(mtmp, "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False)
                for intento in range(20):
                    try:
                        os.replace(mtmp, os.path.join(self.carpeta, "meta.json"))
                        break
                    except PermissionError:
                        time.sleep(0.25)
                self.error_guardado = None
                self.guardada = meta["guardada"]
            except Exception as ex:  # noqa: BLE001
                self.error_guardado = f"{type(ex).__name__}: {ex}"
                try:
                    if os.path.exists(tmp):
                        os.remove(tmp)
                except OSError:
                    pass
                raise


def descomprimir_partida(carpeta):
    """Una partida copiada comprimida (partida.pkl.gz, como los ejemplos) se descomprime la primera vez que se abre."""
    pkl, gz = os.path.join(carpeta, "partida.pkl"), os.path.join(carpeta, "partida.pkl.gz")
    if not os.path.exists(pkl) and os.path.exists(gz):
        import gzip, shutil
        tmp = pkl + ".gz.tmp"
        with gzip.open(gz, "rb") as fi, open(tmp, "wb") as fo:
            shutil.copyfileobj(fi, fo, 1 << 20)
        os.replace(tmp, pkl)
        os.remove(gz)
    return os.path.exists(pkl)


def cargar_partida(carpeta):
    descomprimir_partida(carpeta)
    with open(os.path.join(carpeta, "partida.pkl"), "rb") as f:
        return pickle.load(f)


# fase 5: la red única de caminos reemplaza los métodos de transporte que la partida define en su propio cuerpo (los de un
# mixin no ganan sobre los de la clase); la capacidad de trabajo descuenta el convite de las trochas
Partida._capacidad_base = Partida._capacidad
for _nombre in ("_recalcular_transporte", "_mercado_celda", "_cmerc", "_cpuerta", "_capacidad"):
    setattr(Partida, _nombre, getattr(T5.Fase5, _nombre))
# fase 11: una sola red de caminos (grafo de verdad; el monte casi no se cruza)
for _nombre in ("_recalcular_transporte", "_mercado_celda", "_cmerc", "_cpuerta"):
    setattr(Partida, _nombre, getattr(T11.Fase11, _nombre))
