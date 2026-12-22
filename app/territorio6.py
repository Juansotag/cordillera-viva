"""
Fase 6 del simulador de territorio: economía más completa.

- Crédito: los hogares piden prestado para comprar ganado o mulas, montar una mina o comer cuando no tienen plata (fiado),
  pagan intereses cada mes y, si no pagan, les embargan reses, mulas o tierra. El municipio se endeuda para mejorar un
  camino que se paga solo con lo que ahorra la gente.
- Flete variable: la tarifa por kg y km sube cuando faltan recuas para la carga y baja cuando sobran.
- Precio en la puerta según el volumen: cuanto más exporta el territorio de un bien, peor se lo pagan en la puerta.
- Municipio que mira hacia adelante: tráfico proyectado para mejorar caminos y caminos de fomento hacia tierra buena
  sin camino.
- Pesca de oficio, turbidez que baja por el río y monte de toda la cuenca en la capacidad de los ríos.

Es un mixin de territorio.Partida que va primero.
"""
from __future__ import annotations

import math

import numpy as np

from territorio2 import NIVELES_CAMINO, FACTOR_CAMINO, UMBRAL_CAMINO, COSTO_KM, SEM, _miles

# ---------------------------------------------------------------- precio en la puerta según el volumen
# Volumen exportado al año con el que el precio en la puerta baja un 13 % ((1 + 1)^-0,2). Unidades de cada bien.
VOL_REF = {"cafe": 150000.0, "cacao": 80000.0, "tabaco": 80000.0, "fique": 80000.0, "ganado": 400.0,
           "oro": 20000.0, "carbon_min": 3.0e6, "cal": 1.5e6, "sal": 2.0e5}
ELAST_VOL = 0.2                 # exponente: precio = base · (1 + V / V_ref)^-0,2
PRECIO_VOL_MIN = 0.6            # el volumen nunca baja el precio más de un 40 %

# ---------------------------------------------------------------- flete
FLETE_SENS = 0.4                # cuánto sube o baja la tarifa con la escasez o el exceso de recuas
FLETE_MIN, FLETE_MAX = 0.7, 1.4

# ---------------------------------------------------------------- crédito
TASA_MES = 0.015                # interés de los hogares: 1,5 % al mes (unos 20 % al año)
AMORT_MES = 0.04                # abono mensual a capital: la deuda se paga en unos dos años
CUPO_HA = 25.0                  # cada hectárea propia respalda $25 de préstamo
CUPO_FRAC = 0.6                 # se presta hasta el 60 % de lo que vale la garantía
CUPO_BASE = 10.0                # todos tienen un pequeño fiado en la tienda
FIADO_MAX = 8.0                 # lo más que se fía de una vez para comer
MORA_EMBARGO = 6                # meses sin pagar ni los intereses antes del embargo
EMBARGO_MIN = 25.0              # por menos de esto no se embarga: la deuda se castiga y el hogar queda un año sin crédito
TIERRA_MIN = 15.0               # la finca solo se remata si después de reses y mulas todavía se deben más de esto
TASA_MUNI = 0.01                # el municipio paga 1 % al mes y abona 1,5 % del capital (unos seis años)
AMORT_MUNI = 0.015
CUPO_MUNI = 1.0                 # el municipio se endeuda hasta un año de recaudo: así el pago no pasa del 30 % de lo que
                                # recauda
PAGO_SOLO_MUNI = 4.0            # pide prestado solo si la obra se paga sola en menos de 4 años

# ---------------------------------------------------------------- caminos de fomento
FOMENTO_CADA_SEM = 2 * SEM      # a lo más un camino de fomento cada dos años
FOMENTO_LEJOS_M = 1500.0        # la zona tiene que estar a más de esto de cualquier camino
JORNALES_KM = 40.0              # (los mismos jornales de una trocha: 40 por km × (1 + 4 · pendiente))

# ---------------------------------------------------------------- pesca de oficio
Q_PESCA = 0.0015                # fracción de los peces de su zona que saca un jornal de pesca

# ---------------------------------------------------------------- uso del suelo (los códigos de territorio.py)
BOSQUE, ABIERTO, RASTROJO, CULTIVO, POTRERO = 0, 1, 2, 3, 4


class Fase6:
    # ------------------------------------------------------------------ estado y migración
    def _init_fase6(self):
        self.f_flete = 1.0
        self.vol_mes = {}
        self.vol_anual = {g: 0.0 for g in self.bienes}
        self.f_vol = {g: 1.0 for g in self.bienes}
        self.sal_dueno = {}
        self.pesca_of_acum = self.pesca_of_mes = 0.0
        self.c6, self.c6_ult = {}, {}
        self.fomento_sem = -10 ** 6
        self._preparar_cuenca()
        n = len(self.series.get("semana", []))
        for e in self._series_fase6():
            if e["id"] not in self.series:
                self.catalogo.append(e)
                self.series[e["id"]] = [0.0] * n
        self.econ6_v = 1

    def _migrar_fase6(self):
        if getattr(self, "econ6_v", 0) >= 1:
            return
        # el oro de las partidas viejas tenía la ley de antes (mediana 0,35 g por jornal): se sube a la de ahora (0,5)
        for y in getattr(self, "yacimientos", []):
            if y["tipo"] == "oro":
                y["ley"] *= 0.5 / 0.35
                y["reserva"] *= 0.5 / 0.35
        self._init_fase6()

    # ------------------------------------------------------------------ cada mes
    def _mes_fase6(self):
        if getattr(self, "econ6_v", 0) < 1:
            self._init_fase6()
        self.c6_ult, self.c6 = self.c6, {}
        self.pesca_of_mes, self.pesca_of_acum = self.pesca_of_acum, 0.0
        self.c6_ult["pesca_oficio"] = self.pesca_of_mes
        self._actualizar_volumenes()
        self._actualizar_flete()
        self._exportar_sal()
        self._cobrar_deudas()
        self._credito_municipal()
        self._fomento()

    def _sumar6(self, k, v):
        self.c6[k] = self.c6.get(k, 0.0) + v

    # ------------------------------------------------------------------ precio en la puerta según el volumen
    def _exportado(self, g, q):
        if q > 0:
            self.vol_mes[g] = self.vol_mes.get(g, 0.0) + q

    def _actualizar_volumenes(self):
        """Volumen exportado al año (promedio móvil de unos 12 meses) y el factor de precio de cada bien."""
        for g in self.bienes:
            v = self.vol_mes.get(g, 0.0) * 12
            self.vol_anual[g] = (11 * self.vol_anual.get(g, 0.0) + v) / 12
            ref = self.E["bienes"][g].get("volumen_ref", VOL_REF.get(g))
            if ref:
                self.f_vol[g] = max(PRECIO_VOL_MIN, (1 + self.vol_anual[g] / ref) ** -ELAST_VOL)
        self.vol_mes = {}

    # ------------------------------------------------------------------ flete
    def _tarifa(self):
        return self.E["mercado"]["tarifa_kg_km"] * getattr(self, "f_flete", 1.0)

    def _actualizar_flete(self):
        """La tarifa sigue a la escasez de recuas: faltan, sube; sobran, baja. Los arrieros de afuera cubren la mitad de
        lo que hace falta, así que sin arrieros propios el flete sube poco (unos 13 %); sin carga, queda en la referencia."""
        hf = getattr(self, "carga_anual", 0.0) * 0.02 * 52 / 40000.0         # recuas que hacen falta
        n = self._n_arrieros()
        obj = float(np.clip(1 + FLETE_SENS * (0.5 * hf - n) / (1.5 * hf + n + 1), FLETE_MIN, FLETE_MAX))
        viejo = getattr(self, "f_flete", 1.0)
        nuevo = 0.8 * viejo + 0.2 * obj
        if abs(nuevo - viejo) < 1e-6:
            return
        r = nuevo / viejo
        self.f_flete = nuevo
        if hasattr(self, "c_puerta"):                     # los costos ya calculados se reescalan (sin rehacer Dijkstra)
            self.c_puerta = self.c_puerta * r
            self.c_mercado = self.c_mercado * r
            for m in self.mercados:
                m["c_puerta"] *= r
            self._atr_sem = -99                           # el atractivo se recalcula con el flete nuevo
        if nuevo > 1.12 and "flete_caro" not in self.hitos:
            self.hitos.add("flete_caro")
            self._noticia("economia", "Faltan recuas para tanta carga: los arrieros suben el flete.")

    # ------------------------------------------------------------------ crédito de los hogares
    def _cupo(self, h):
        """Lo que todavía le prestan al hogar: 60 % de su garantía (tierra, reses, mulas) más un pequeño fiado, menos lo
        que ya debe. Con la cuota atrasada no le prestan."""
        if getattr(h, "mora", 0) > 0 or not h.vivo or getattr(self, "sin_credito", {}).get(h.id, -1) > self.semana:
            return 0.0
        ha = sum(self.lotes[l].ha for l in h.lotes if l in self.lotes)
        gar = CUPO_HA * ha + 0.5 * self.p_ext["ganado"] * h.reses + 0.5 * self.p_ext["mulas"] * h.mulas
        return max(0.0, CUPO_FRAC * gar + CUPO_BASE - getattr(h, "deuda", 0.0))

    def _prestar(self, h, monto, motivo=None):
        m = min(float(monto), self._cupo(h))
        if m < 0.5:
            return 0.0
        h.deuda = getattr(h, "deuda", 0.0) + m
        h.dinero += m
        self._sumar6("prestado", m)
        if motivo:
            h.historia.append((self.semana, f"Pide un préstamo de ${m:,.0f} {motivo}.".replace(",", ".")))
            if "primer_credito" not in self.hitos:
                self.hitos.add("primer_credito")
                self._noticia("economia", f"La familia {h.apellido} pide el primer préstamo del territorio, {motivo}: "
                                          f"paga 1,5 % de interés al mes.", *self._xy(h.casa))
        return m

    def _cobrar_deudas(self):
        for h in self.hogares.values():
            d = getattr(h, "deuda", 0.0)
            if not h.vivo or d <= 0.01:
                if h.vivo and d:
                    h.deuda, h.mora = 0.0, 0
                continue
            interes = d * TASA_MES
            cuota = min(d + interes, interes + AMORT_MES * d)
            paga = min(cuota, max(0.0, h.dinero - 0.5))
            h.dinero -= paga
            h.deuda = d + interes - paga
            self._sumar6("intereses", min(paga, interes))
            self.contador["importaciones"] = self.contador.get("importaciones", 0) + min(paga, interes)
            # al día si pagó la cuota; atrasado solo si no alcanzó ni a los intereses (si pagó los intereses pero no el
            # abono, el prestamista espera)
            if paga >= 0.999 * cuota:
                h.mora = 0
            elif paga < 0.999 * interes:
                h.mora = getattr(h, "mora", 0) + 1
            if h.mora >= MORA_EMBARGO:
                if h.deuda >= EMBARGO_MIN:
                    self._embargar(h)
                else:                                     # deuda chica: se castiga, sin crédito por un año
                    self._sumar6("castigado", h.deuda)
                    h.deuda, h.mora = 0.0, 0
                    self.sin_credito = getattr(self, "sin_credito", {})
                    self.sin_credito[h.id] = self.semana + SEM
            if h.deuda <= 0.01:
                h.deuda, h.mora = 0.0, 0

    def _embargar(self, h):
        """Seis meses sin pagar: se venden las reses y las mulas y, si no alcanza, la finca pasa a otro vecino con plata
        (o vuelve a quedar libre). Lo que quede sin cubrir se castiga."""
        cobrado = 0.0
        pr = self.p_ext["ganado"] * 0.7
        while h.deuda > 0.01 and h.reses > 0:
            h.reses -= 1
            h.deuda -= pr
            cobrado += pr
        pm = self.p_ext["mulas"] * 0.6
        while h.deuda > 0.01 and h.mulas > 0:
            h.mulas -= 1
            h.deuda -= pm
            cobrado += pm
            if h.mulas < 2:
                h.arriero = False
        perdio_tierra = 0.0
        while h.deuda > TIERRA_MIN and h.lotes:
            lid = max(h.lotes, key=lambda l: self.lotes[l].ha if l in self.lotes else 0)
            lt = self.lotes.get(lid)
            h.lotes.remove(lid)
            if lt is None:
                continue
            valor = CUPO_HA * lt.ha
            comprador = self._comprador_tierra(h, lt, valor)
            if comprador is not None:
                lt.hogar = comprador.id
                comprador.lotes.append(lid)
                comprador.dinero -= valor
                comprador.historia.append((self.semana, f"Compra en remate {lt.ha:.1f} ha de la familia {h.apellido}."))
            else:
                i, j = np.divmod(lt.celdas, self.nx)
                self.lote_de[i, j] = -1
                self.uso[i, j] = np.where(np.isin(self.uso[i, j], (CULTIVO, POTRERO)), RASTROJO, self.uso[i, j])
                self.cult[i, j] = 0
                del self.lotes[lid]
                self.ver_mapa += 1
            h.deuda -= valor
            cobrado += valor
            perdio_tierra += lt.ha
        castigo = max(0.0, h.deuda)
        h.deuda, h.mora = 0.0, 0
        h.bienestar = max(0.0, h.bienestar - 0.1)
        self._sumar6("embargos", 1)
        txt = "Le embargan" + (f" {perdio_tierra:.1f} ha de tierra" if perdio_tierra else " lo que tenía") + " por no pagar el préstamo."
        h.historia.append((self.semana, txt))
        if "primer_embargo" not in self.hitos:
            self.hitos.add("primer_embargo")
            self._noticia("economia", f"Primer embargo del territorio: la familia {h.apellido} no pudo pagar su préstamo"
                                      + (f" y pierde {perdio_tierra:.1f} ha." if perdio_tierra else "."), *self._xy(h.casa))
        _ = cobrado, castigo

    def _comprador_tierra(self, h, lt, valor):
        """El vecino con más plata a menos de 5 km, si le alcanza (la tierra se concentra en los que tienen)."""
        i0, j0 = divmod(int(lt.celdas[0]), self.nx)
        mejor = None
        for o in self.hogares.values():
            if not o.vivo or o.id == h.id or o.casa < 0 or o.dinero < valor + 20:
                continue
            i, j = divmod(o.casa, self.nx)
            if math.hypot(i - i0, j - j0) * self.dx > 5000:
                continue
            if mejor is None or o.dinero > mejor.dinero:
                mejor = o
        return mejor

    def _fiado(self, h, falta_raciones):
        """Sin plata para comer: la tienda fía un poco (si el hogar no está atrasado)."""
        if h.dinero > 0.5 or falta_raciones <= 0:
            return 0.0
        # la tienda le fía al que tiene cosecha por venir (finca, mina, recua o pesca) y todavía debe poco
        if not (h.lotes or h.arriero or getattr(h, "minero", None) is not None or getattr(h, "pescador", False)):
            return 0.0
        if getattr(h, "deuda", 0.0) > 2 * FIADO_MAX:
            return 0.0
        return self._prestar(h, min(FIADO_MAX, 0.15 * falta_raciones))

    # ------------------------------------------------------------------ municipio: tráfico proyectado y crédito
    def _trafico_proyectado(self, t):
        """El tráfico de hoy proyectado 5 años con el crecimiento de los últimos años (0 a 25 % al año)."""
        h = t.get("traf_hist", [])
        tr = t.get("trafico", 0.0)
        if len(h) >= 2 and h[0] > 1:
            anios = min(3, len(h) - 1)
            base = h[-1 - anios]
            g = (max(tr, 1e-6) / max(base, 1e-6)) ** (1 / anios) - 1 if base > 1 else 0.0
            g = float(np.clip(g, 0.0, 0.25))
        else:
            g = 0.0
        return tr * (1 + g) ** 5

    def _ahorro_mejora(self, t, n_nuevo, trafico=None):
        """Lo que la gente se ahorraría al año en fletes si el camino sube a n_nuevo, con el tráfico dado."""
        trafico = self._trafico_proyectado(t) if trafico is None else trafico
        df = FACTOR_CAMINO[t["nivel"]] - FACTOR_CAMINO[n_nuevo]
        return trafico * 1000 * t["largo_km"] * df * (1 + 6 * t.get("pend", 0.0)) * self._tarifa()

    def _credito_municipal(self):
        M = self.municipio
        if not M:
            return
        d = M.get("deuda", 0.0)
        if d > 0.01:
            interes = 0.0 if M.get("acuerdo") else d * self._tasa_muni_mes()   # en acuerdo de reestructuración, sin intereses
            cuota = min(d + interes, interes + AMORT_MUNI * d)
            paga = min(cuota, max(0.0, M["tesoro"] - 50))
            M["tesoro"] -= paga
            M["gasto_anio"] = M.get("gasto_anio", 0.0) + paga
            self._sumar("gasto_municipal", paga)
            M["deuda"] = max(0.0, d + interes - paga)
            self._sumar6("intereses_muni", min(paga, interes))
            self._pago_muni(paga, min(paga, interes))
        rec = float(sum(self.series.get("recaudo", [])[-52:]))
        cupo = CUPO_MUNI * rec - M.get("deuda", 0.0)
        if cupo < 100 or not hasattr(self, "_candidatos_mejora"):
            return
        cand = self._candidatos_mejora()
        if not cand:
            return
        _, tid, n, costo = cand[0]
        disp = M["tesoro"] - 200
        if costo <= disp or costo - disp > cupo:
            return
        t = self.trazados[tid]
        if self._ahorro_mejora(t, n) * PAGO_SOLO_MUNI < costo:
            return
        monto = costo - disp + 10
        self._prestamo_muni(monto)
        g = self._mejorar_caminos(costo + 0.5)           # la obra arranca de una vez (la plata no se va en otra cosa)
        M["tesoro"] -= g
        M["gasto_anio"] = M.get("gasto_anio", 0.0) + g
        self._sumar("gasto_municipal", g)
        x, y = t["xy"][0]
        self._noticia("estado", f"El municipio pide un préstamo de ${_miles(monto)} para llevar "
                                f"{t.get('nombre') or 'un camino'} a {NIVELES_CAMINO[n]}: se paga con lo que ahorran "
                                f"los que lo usan.", x, y)

    # ganchos del crédito del municipio (la fase 8 los cambia: le presta la caja del Estado, a la tasa del mercado)
    def _tasa_muni_mes(self):
        return TASA_MUNI

    def _prestamo_muni(self, monto):
        M = self.municipio
        M["deuda"] = M.get("deuda", 0.0) + monto
        M["tesoro"] += monto
        self._sumar6("prestado_muni", monto)

    def _pago_muni(self, paga, interes):
        return None

    # ------------------------------------------------------------------ caminos de fomento
    def _fomento(self):
        """Cada dos años, como mucho: el municipio abre un camino de herradura hacia la mejor tierra libre que no tiene
        camino cerca, antes de que llegue la gente (lo paga con jornales y materiales)."""
        M = self.municipio
        if not M or self.semana - getattr(self, "fomento_sem", -10 ** 6) < FOMENTO_CADA_SEM:
            return
        if not hasattr(self, "_geo_red") or self._frontera() < 0.2:
            return
        pend = getattr(self, "trazos_pendientes", [])
        if len(pend) >= 2:
            return
        atr = self._atractivo()
        if not (atr > 0).any():
            return
        geo = self._geo_red()
        if geo["arbol"] is None:
            return
        ii, jj = np.nonzero(atr > np.percentile(atr[atr > 0], 75))
        if not len(ii):
            return
        lado = self.fc * self.dx
        xs, ys = (jj + 0.5) * lado, (ii + 0.5) * lado
        dist, _ = geo["arbol"].query(np.c_[xs, ys])
        ok = dist > FOMENTO_LEJOS_M
        if not ok.any():
            return
        puntaje = atr[ii, jj] * np.minimum(dist, 5000.0) * ok
        k = int(np.argmax(puntaje))
        x, y = float(xs[k]) / 1000, float(ys[k]) / 1000
        c = int(ii[k]) * self.nxc + int(jj[k])
        dest = self._punto_red(x, y, c)
        if dest is None:
            return
        L = math.hypot(dest[0] - x, dest[1] - y) * 1.3
        costo = (COSTO_KM[2] + JORNALES_KM * self.salario) * L * 1.3
        disp = M["tesoro"] - 200
        rec = float(sum(self.series.get("recaudo", [])[-52:]))
        cupo = max(0.0, CUPO_MUNI * rec - M.get("deuda", 0.0))
        if costo > disp + cupo:
            return
        self.fomento_sem = self.semana
        a = self._asentamiento_cerca(int(y * 1000 // self.dx) * self.nx + int(x * 1000 // self.dx), 3.0)
        pend.append({"clave": f"f{c}_{self.semana}", "tipo": "fomento", "origen": [round(x, 4), round(y, 4)],
                     "destino": [round(dest[0], 4), round(dest[1], 4)], "nivel": 2, "zona": [x, y], "aporta": [],
                     "nombre": f"camino de fomento de {a['nombre']}" if a else "camino de fomento"})
        self.trazos_pendientes = pend

    def _abrir_fomento(self, job, xy, r):
        """El trazado del camino de fomento llegó: queda abierto de una vez como camino de herradura. El municipio paga
        los jornales (a las familias más pobres) y los materiales; si no le alcanza, se endeuda."""
        M = self.municipio
        if not M:
            return
        t = self._tramo_de(xy, 2, job.get("nombre"), "fomento", ruta=r)
        p = t.get("pend", 0.0)
        jornales = JORNALES_KM * (1 + 4 * p) * t["largo_km"]
        materiales = COSTO_KM[2] * t["largo_km"] * (1 + 2 * p)
        costo = jornales * self.salario + materiales
        falta = costo - max(0.0, M["tesoro"] - 100)
        if falta > 0:
            self._prestamo_muni(falta)
        M["tesoro"] -= costo
        M["gasto_anio"] = M.get("gasto_anio", 0.0) + costo
        self._sumar("gasto_municipal", costo)
        self.pool_materiales += 0.3 * materiales
        pobres = sorted((h for h in self.hogares.values() if h.vivo), key=lambda h: h.dinero)[:20]
        if pobres:
            parte = jornales * self.salario / len(pobres)
            for h in pobres:
                h.dinero += parte
                h.ingreso_sem += parte
        nid = self._nuevo_id()
        self.trazados[nid] = t
        self._soldar_puntas(nid)
        self._red_cambio(xy)
        self._recalcular_transporte()
        x0, y0 = xy[0]
        self._noticia("caminos", f"El municipio abre el {t.get('nombre') or 'camino de fomento'} "
                                 f"({_miles(t['largo_km'], 1)} km de herradura) hacia tierra libre: espera que lleguen colonos.",
                      x0, y0)

    # ------------------------------------------------------------------ sal: el salinero cobra
    def _vender_sal_local(self, q, precio_kg):
        """Vende hasta q kg de la sal del territorio a precio_kg (sin el flete) y le paga a cada salinero su parte.
        Devuelve los kg vendidos."""
        stock = getattr(self, "sal_local", 0.0)
        q = min(q, stock)
        if q <= 0:
            return 0.0
        self.sal_local = stock - q
        dueno = self.sal_dueno
        tot = sum(dueno.values())
        if tot > 0:
            f = q / tot
            for hid in list(dueno):
                kg = dueno[hid] * f
                dueno[hid] -= kg
                h = self.hogares.get(hid)
                if h is not None and h.vivo:
                    pago = kg * precio_kg
                    h.dinero += pago
                    h.ingreso_sem += pago
                    self._impuesto(h, pago)
                if dueno[hid] < 1e-6:
                    del dueno[hid]
        return q

    def _exportar_sal(self):
        """La sal que pasa de un año de consumo del territorio sale a venderse afuera (precio de la puerta menos el flete
        desde la mina) y se le paga a cada salinero su parte."""
        stock = getattr(self, "sal_local", 0.0)
        consumo = sum(1 for v in self.p_vivo if v) * self.E["consumo"]["sal_persona_anio"]
        exceso = stock - consumo
        minas = [y for y in getattr(self, "yacimientos", []) if y["tipo"] == "sal" and y["abierto"]]
        if exceso <= 1 or not minas:
            return
        y = minas[0]
        precio = self.p_ext["sal"] - self._cpuerta(y["i"] * self.nx + y["j"])
        if precio <= 0:
            return
        q = self._vender_sal_local(exceso, precio)
        self._exportado("sal", q)
        self.contador["exportaciones"] = self.contador.get("exportaciones", 0) + q * self.p_ext["sal"]
        if q > 100 and "exporta_sal" not in self.hitos:
            self.hitos.add("exporta_sal")
            self._noticia("mineria", "La sal del territorio ya alcanza para vender afuera: sale en recuas hacia la puerta.",
                          *self._xy(y["i"] * self.nx + y["j"]))

    # ------------------------------------------------------------------ cuencas: turbidez que baja y monte de la cuenca
    def _preparar_cuenca(self):
        """Dirección de drenaje en la rejilla gruesa (hacia la vecina más baja) y orden de arriba hacia abajo."""
        zc = self._gruesa(np.asarray(self.z, np.float32)).astype(np.float64)
        ny, nx = zc.shape
        P = np.pad(zc, 1, constant_values=np.inf)
        idx = np.arange(ny * nx).reshape(ny, nx)
        Ip = np.pad(idx, 1, constant_values=-1)
        mejor = zc.copy()
        rec = np.full((ny, nx), -1, np.int64)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                if di == 0 and dj == 0:
                    continue
                v = P[1 + di:1 + di + ny, 1 + dj:1 + dj + nx]
                w = Ip[1 + di:1 + di + ny, 1 + dj:1 + dj + nx]
                baja = v < mejor
                mejor = np.where(baja, v, mejor)
                rec = np.where(baja, w, rec)
        self.rec_c = rec.ravel()
        self.orden_c = np.argsort(-zc.ravel(), kind="stable")

    def _acumular_c(self, local):
        acc = np.asarray(local, np.float64).ravel().copy()
        rec = self.rec_c
        for c in self.orden_c:
            r = rec[c]
            if r >= 0:
                acc[r] += acc[c]
        return acc.reshape(self.nyc, self.nxc)

    def _monte_cuenca(self):
        """Fracción de monte en toda la cuenca que drena a cada celda gruesa (se calcula una vez al mes)."""
        if getattr(self, "_mc_sem", -99) == self.semana and hasattr(self, "_mc"):
            return self._mc
        if not hasattr(self, "rec_c"):
            self._preparar_cuenca()
        tierra = self._gruesa((self.uso != 6).astype(np.float32))
        monte = self._gruesa(((self.uso == BOSQUE) | (self.uso == ABIERTO) | (self.uso == RASTROJO)).astype(np.float32))
        self._mc = self._acumular_c(monte) / np.maximum(self._acumular_c(tierra), 1e-6)
        self._mc_sem = self.semana
        return self._mc

    def _sedimento_rios(self):
        """Turbidez de cada celda gruesa: el lavado de las minas de río baja por el cauce (se va asentando, 7 % por cada
        250 m) y una cuenca pelada suelta tierra."""
        if not hasattr(self, "rec_c"):
            self._preparar_cuenca()
        sed = np.zeros(self.nyc * self.nxc)
        rec = self.rec_c
        for y in getattr(self, "yacimientos", []):
            if y["tipo"] in ("oro", "arena") and y["mineros"] > 0:
                c = (y["i"] // self.fc) * self.nxc + y["j"] // self.fc
                s = 0.15 * y["mineros"]
                for _ in range(60):
                    sed[c] += s
                    s *= 0.93
                    c = rec[c]
                    if c < 0 or s < 0.005:
                        break
        mc = self._monte_cuenca()
        sed = sed.reshape(self.nyc, self.nxc) + 0.3 * np.clip((0.7 - mc) / 0.7, 0, 1)
        return np.clip(sed, 0, 1)

    # ------------------------------------------------------------------ pesca de oficio
    def _ventana_peces(self, h):
        i, j = divmod(h.casa, self.nx)
        ci, cj = i // self.fc, j // self.fc
        return slice(max(0, ci - 2), ci + 3), slice(max(0, cj - 2), cj + 3)

    def _valor_pesca(self, h):
        """Lo que rinde un jornal de pesca: la fracción Q_PESCA de los peces de su zona al precio del mercado menos el
        flete."""
        if not hasattr(self, "peces") or h.casa < 0 or self.dist_agua.flat[h.casa] > 600:
            return 0.0
        a, b = self._ventana_peces(h)
        N = float(self.peces[a, b].sum())
        m = self.mercados[h.mercado]
        precio = m["p"].get("pescado", self.p_ext["pescado"]) - self._cmerc(h.casa)
        return Q_PESCA * N * max(0.0, precio)

    def _decidir_pesca(self, h, libre_anual):
        if not hasattr(self, "peces"):
            return
        if getattr(h, "pescador", False):
            if self._valor_pesca(h) < 0.7 * self.salario:
                h.pescador = False
                h.historia.append((self.semana, "Deja la pesca: ya no saca lo que necesita."))
            return
        if getattr(h, "minero", None) is not None or h.arriero or libre_anual < 30:
            return
        umbral = (0.9 if not h.lotes else 1.25) * self.salario
        if self._valor_pesca(h) > umbral:
            h.pescador = True
            h.historia.append((self.semana, "Se vuelve pescador: vive de lo que saca del agua."))
            if "primer_pescador" not in self.hitos:
                self.hitos.add("primer_pescador")
                self._noticia("economia", f"La familia {h.apellido} se dedica a la pesca y vende el pescado en el mercado.",
                              *self._xy(h.casa))

    def _pescar_semana(self, h, jornales):
        a, b = self._ventana_peces(h)
        N = self.peces[a, b]
        if N.sum() <= 0:
            return
        cap = N * (1 - math.exp(-Q_PESCA * jornales))
        self.peces[a, b] = N - cap
        kg = float(cap.sum())
        h.despensa["pescado"] = h.despensa.get("pescado", 0.0) + kg
        self.contador["prod_pescado"] = self.contador.get("prod_pescado", 0) + kg
        self.pesca_of_acum = getattr(self, "pesca_of_acum", 0.0) + kg

    # ------------------------------------------------------------------ series
    def _series_fase6(self):
        def s(id_, nombre, unidad, grupo, definicion):
            return {"id": id_, "nombre": nombre, "unidad": unidad, "grupo": grupo, "definicion": definicion,
                    "frecuencia": "semanal"}
        return [s("deuda_hogares", "Deuda de los hogares", "$", "Crédito", "Lo que deben todos los hogares (capital e intereses atrasados)."),
                s("hogares_endeudados", "Hogares endeudados", "hogares", "Crédito", "Hogares con algún préstamo por pagar."),
                s("hogares_en_mora", "Hogares atrasados", "hogares", "Crédito", "Hogares que no pagaron completa su última cuota."),
                s("prestado_mes", "Préstamos nuevos", "$/mes", "Crédito", "Lo que se prestó a los hogares el mes pasado."),
                s("intereses_mes", "Intereses pagados", "$/mes", "Crédito", "Intereses que pagaron los hogares el mes pasado (salen del territorio)."),
                s("embargos_mes", "Embargos", "casos/mes", "Crédito", "Hogares a los que les embargaron reses, mulas o tierra el mes pasado."),
                s("deuda_municipal", "Deuda del municipio", "$", "Estado", "Lo que debe el municipio por préstamos para obras."),
                s("factor_flete", "Factor del flete", "× referencia", "Infraestructura", "Tarifa del flete frente a la de referencia: sube si faltan recuas, baja si sobran."),
                s("rebaja_precio_volumen", "Rebaja del precio por volumen", "%", "Economía", "Lo más que baja el precio en la puerta de un bien porque el territorio exporta mucho."),
                s("pescadores", "Pescadores de oficio", "hogares", "Pesca", "Hogares que viven de pescar y vender el pescado."),
                s("pesca_oficio_kg", "Pesca de oficio", "kg/mes", "Pesca", "Pescado que sacaron los pescadores de oficio el mes pasado.")]

    def _registrar_fase6(self, put):
        if getattr(self, "econ6_v", 0) < 1 or "deuda_hogares" not in self.series:
            return
        vivos = [h for h in self.hogares.values() if h.vivo]
        put("deuda_hogares", sum(getattr(h, "deuda", 0.0) for h in vivos))
        put("hogares_endeudados", sum(1 for h in vivos if getattr(h, "deuda", 0.0) > 0.01))
        put("hogares_en_mora", sum(1 for h in vivos if getattr(h, "mora", 0) > 0))
        U = self.c6_ult
        put("prestado_mes", U.get("prestado", 0.0))
        put("intereses_mes", U.get("intereses", 0.0))
        put("embargos_mes", U.get("embargos", 0.0))
        put("deuda_municipal", (self.municipio or {}).get("deuda", 0.0))
        put("factor_flete", getattr(self, "f_flete", 1.0))
        put("rebaja_precio_volumen", 100 * (1 - min(self.f_vol.values(), default=1.0)))
        put("pescadores", sum(1 for h in vivos if getattr(h, "pescador", False)))
        put("pesca_oficio_kg", U.get("pesca_oficio", 0.0))
