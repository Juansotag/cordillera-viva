"""
Fase 8 del simulador de territorio: el mercado de crédito.

Nadie "pide prestado" al aire: le presta alguien.
- Prestamistas: las familias con mucha plata prestan la suya, caro (3 a 5 % al mes), a sus vecinos; también fían en la
  tienda. Los intereses se quedan en el territorio.
- Bancos: una caja del Estado (tipo Caja Agraria) abre sucursal en la cabecera cuando nace el municipio; los bancos
  privados entran en un pueblo cuando el negocio da (rentabilidad esperada sobre su capital mayor que la de afuera) y
  salen, o quiebran, cuando pierden.
- Cada banco lleva su balance: reservas + préstamos + colocaciones afuera = depósitos + deuda afuera + capital. El
  capital no se anota aparte: sale de esa identidad, así que los intereses, los costos y las pérdidas lo mueven solos.
- Encaje (reserva fraccional): las reservas no pueden bajar de una fracción de los depósitos. Lo que se presta vuelve
  como depósito de otro y se vuelve a prestar: el multiplicador del dinero sale solo.
- Tasas: la de préstamo cubre el costo del dinero (la tasa de referencia del banco central), la pérdida esperada de la
  cartera y un margen que baja con la competencia; la de depósito sube cuando al banco le falta liquidez.
- Quiebras: un banco privado cuyo capital se vuelve negativo quiebra; sus préstamos se venden y los ahorradores pierden
  la parte que no alcanza a cubrirse.

Es un mixin de territorio.Partida que va primero (reemplaza el prestamista de afuera de la fase 6).
"""
from __future__ import annotations

import math

import numpy as np

from territorio2 import SEM, _miles
from territorio4 import MEDIOS, medio_de
from territorio6 import CUPO_HA, CUPO_FRAC, CUPO_BASE, FIADO_MAX, MORA_EMBARGO, EMBARGO_MIN, TASA_MES

I_REF_MEDIA = 0.06              # tasa de referencia del banco central, anual
ENCAJE = 0.15                   # fracción de los depósitos que se guarda en reserva
SPREAD_EXT = 0.02               # lo que paga un banco de más al pedir prestado afuera (anual)
MARGEN_BASE = 0.05              # margen de monopolio (anual); con n bancos: 0,05 / n^0,7
COSTO_OPER = 0.01               # costo de operar, anual, sobre préstamos y depósitos
COSTO_FIJO_MES = 3.0            # sueldos de la sucursal ($/mes), se le pagan a una familia del pueblo
ROE_ENTRADA = 0.12              # rentabilidad anual que pide un inversionista para abrir un banco
CAPITAL_MIN = 150.0
CAPITAL_ESTADO = 800.0
SOLVENCIA = 0.08                # capital mínimo frente a los préstamos para seguir prestando
TASA_PRESTAMISTA = 0.035        # mensual, sin bancos cerca
DIST_BANCO_KM = 8.0             # más lejos de la sucursal no se va al banco
DIST_PRESTAMISTA_KM = 5.0
SPREAD_AFUERA = 0.02            # colocar la plata fuera del territorio rinde la referencia menos 2 puntos
DEPOSITO_MIN = 0.01             # por menos de 1 % al año (descontada la distancia), la gente guarda la plata en la casa
MARGEN_PRESTAMISTA = 0.02       # margen mensual del prestamista sin competencia; baja con más prestamistas cerca
COBRO_PRESTAMISTA = 0.003       # lo que le cuesta al prestamista cobrar (mensual)
RESCATE_COLCHON = 1.25          # el rescate deja el capital apenas en 1,25 veces el mínimo de solvencia (no más)
INTERVENCION_SEM = 104          # tras un rescate la caja queda intervenida dos años: crédito más caro y más corto
VEDA_CAJA_SEM = 260             # si la Nación liquida la caja, no abre otra en cinco años
CAJA_LOCAL = 0.4                # la caja del Estado debe prestar en la zona al menos el 40 % de sus depósitos
ZONA_KM = 2.0                   # tamaño de las zonas donde se mide la demanda de crédito que nadie atiende


class Fase8:
    # ------------------------------------------------------------------ estado y migración
    def _init_fase8(self):
        self.bancos = []
        self.i_ref = I_REF_MEDIA
        self.quiebras = 0
        self.c8, self.c8_ult = {}, {}
        n = len(self.series.get("semana", []))
        for e in self._series_fase8():
            if e["id"] not in self.series:
                self.catalogo.append(e)
                self.series[e["id"]] = [0.0] * n
        self.dem_credito = {}                             # zona -> [pedido, no atendido] (promedio móvil)
        self.banca_v = 2

    def _migrar_fase8(self):
        if getattr(self, "banca_v", 0) >= 1:              # series que se van sumando (de qué viven los hogares...)
            n = len(self.series.get("semana", []))
            for e in self._series_fase8():
                if e["id"] not in self.series:
                    self.catalogo.append(e)
                    self.series[e["id"]] = [0.0] * n
        if getattr(self, "banca_v", 0) == 1:              # fase 8.2: series nuevas del mercado de capitales
            n = len(self.series.get("semana", []))
            for e in self._series_fase8():
                if e["id"] not in self.series:
                    self.catalogo.append(e)
                    self.series[e["id"]] = [0.0] * n
            self.dem_credito = {}
            self.banca_v = 2
        if getattr(self, "banca_v", 0) < 1:
            self._init_fase8()
            for h in self.hogares.values():               # las deudas de antes eran con un prestamista de afuera
                if getattr(h, "deuda", 0.0) > 0 and getattr(h, "acreedor", None) is None:
                    h.acreedor, h.tasa = "x", TASA_MES

    def _sumar8(self, k, v):
        self.c8[k] = self.c8.get(k, 0.0) + v

    # ------------------------------------------------------------------ ayudas
    def _banco(self, bid):
        return next((b for b in self.bancos if b["id"] == bid and b["vivo"]), None)

    def _dist_km(self, h, i, j):
        hi, hj = divmod(h.casa, self.nx)
        return math.hypot(hi - i, hj - j) * self.dx / 1000

    def _garantia(self, h):
        ha = sum(self.lotes[l].ha for l in h.lotes if l in self.lotes)
        return CUPO_HA * ha + 0.5 * self.p_ext["ganado"] * h.reses + 0.5 * self.p_ext["mulas"] * h.mulas

    def _cartera(self, b):
        """Préstamos del banco: lo que le deben los hogares (y el municipio, si le prestó)."""
        tag = f"b{b['id']}"
        L = sum(getattr(h, "deuda", 0.0) for h in self.hogares.values() if h.vivo and getattr(h, "acreedor", None) == tag)
        M = self.municipio or {}
        if M.get("acreedor") == tag:
            L += M.get("deuda", 0.0)
        return L

    def _depositos(self, b):
        return sum(getattr(h, "ahorro", 0.0) for h in self.hogares.values() if getattr(h, "banco", None) == b["id"])

    def _capital(self, b, L=None, D=None):
        L = self._cartera(b) if L is None else L
        D = self._depositos(b) if D is None else D
        return b["R"] + b["X"] + L - D - b["B"]

    def _disponible(self, b):
        """Lo que el banco puede prestar hoy: reservas por encima del encaje, lo colocado afuera y lo que podría pedir
        afuera (hasta dos veces su capital), si sigue solvente."""
        L, D = self._cartera(b), self._depositos(b)
        K = self._capital(b, L, D)
        if K < SOLVENCIA * L or K <= 0:
            return 0.0
        return max(0.0, b["R"] - ENCAJE * D) + b["X"] + max(0.0, 2 * K - b["B"])

    def _sacar(self, b, monto):
        """El banco entrega monto: de sus reservas, de lo colocado afuera y, si no alcanza, pidiendo afuera."""
        b["R"] -= monto
        if b["R"] < 0:
            de_x = min(b["X"], -b["R"])
            b["X"] -= de_x
            b["R"] += de_x
        if b["R"] < 0:
            b["B"] += -b["R"]
            b["R"] = 0.0

    # ------------------------------------------------------------------ prestar (reemplaza la fase 6)
    def _cupo(self, h):
        if getattr(h, "mora", 0) > 0 or not h.vivo or getattr(self, "sin_credito", {}).get(h.id, -1) > self.semana:
            return 0.0
        return max(0.0, CUPO_FRAC * self._garantia(h) + CUPO_BASE - getattr(h, "deuda", 0.0))

    def _ofertas(self, h, monto, fiado=False):
        """Quién le prestaría al hogar y a qué tasa mensual (efectiva, con lo que le cuesta llegar): bancos con
        sucursal a menos de 8 km y prestamistas vecinos a menos de 5 km. Con deuda viva, solo su acreedor."""
        if h.casa < 0:
            return []
        ac = getattr(h, "acreedor", None) if getattr(h, "deuda", 0.0) > 0.01 else None
        gar = self._garantia(h)
        out = []
        if not fiado:
            for b in self.bancos:
                if not b["vivo"] or (ac and ac != f"b{b['id']}"):
                    continue
                d = self._dist_km(h, b["i"], b["j"])
                if d > DIST_BANCO_KM:
                    continue
                frac = 0.8 if self._caja_debe_prestar(b) else CUPO_FRAC        # la caja del Estado afloja si presta poco aquí
                if self._intervenida(b):
                    frac = 0.6 * CUPO_FRAC                                     # intervenida: presta a menos y menos plata
                cupo = max(0.0, frac * gar - getattr(h, "deuda", 0.0))           # el banco no fía: solo con garantía
                cap = min(cupo, self._disponible(b))
                b["pedido"] = b.get("pedido", 0.0) + monto
                if cap < monto:
                    b["negado"] = b.get("negado", 0.0) + max(0.0, min(monto, cupo) - cap)
                if cap >= 0.5:
                    out.append((b["i_l"] / 12 + 0.002 * d, f"b{b['id']}", cap))
        for o in self.hogares.values():
            if not o.vivo or o.id == h.id or not getattr(o, "presta", False) or (ac and ac != f"h{o.id}"):
                continue
            d = self._dist_km(h, *divmod(o.casa, self.nx))
            if d > DIST_PRESTAMISTA_KM:
                continue
            cupo = max(0.0, CUPO_FRAC * gar + CUPO_BASE - getattr(h, "deuda", 0.0))
            cap = min(cupo, max(0.0, o.dinero + getattr(o, "ahorro", 0.0) - 350.0))   # presta también de sus ahorros
            if cap >= 0.5:
                out.append((self._tasa_prestamista(o), f"h{o.id}", cap))
        if ac and ac.startswith("x"):                    # deuda vieja con el prestamista de afuera (fase 6)
            out.append((TASA_MES, ac, max(0.0, CUPO_FRAC * gar + CUPO_BASE - getattr(h, "deuda", 0.0))))
        return sorted(out)

    def _tasa_prestamista(self, o):
        """La tasa que ofrece el prestamista (mensual): la fija cada mes en _prestamistas, según el mercado."""
        return float(getattr(o, "tasa_presta", 0.0) or TASA_PRESTAMISTA)

    def _caja_debe_prestar(self, b):
        return b["tipo"] == "estado" and b.get("L_ult", 0.0) < CAJA_LOCAL * b.get("D_ult", 0.0) and not self._intervenida(b)

    def _intervenida(self, b):
        return b.get("intervenida_hasta", -1) > self.semana

    def _rescatar_caja(self, b):
        """La caja del Estado con el capital comido: la Nación la rescata una vez, con lo justo, y la interviene; si vuelve
        a perder su capital mientras está intervenida, o es su tercer rescate en diez años, la liquida como a un banco
        privado (los ahorradores recuperan lo que alcancen los activos) y no abre otra caja en cinco años."""
        resc = [w for w in b.get("rescates", []) if w > self.semana - 10 * SEM]
        if self._intervenida(b) or len(resc) >= 2:
            f, D = self._liquidar(b, 0.7)
            self.quiebras = getattr(self, "quiebras", 0) + 1
            self._sumar8("quiebras", 1)
            self.veda_caja = self.semana + VEDA_CAJA_SEM
            perdido = (1 - f) * D
            rec = f"recuperan el {math.floor(100 * f)} % (pierden ${_miles(perdido)})" if perdido >= 1 else "recuperan todo"
            self._noticia("economia", f"La Nación no rescata otra vez a {b['nombre']} y la liquida: sus préstamos se venden "
                                      f"y los ahorradores {rec}. No habrá caja del Estado en cinco años.",
                          *self._xy(b["i"] * self.nx + b["j"]))
            return
        L = self._cartera(b)
        K = self._capital(b, L)
        meta = max(RESCATE_COLCHON * SOLVENCIA * L, 0.1 * CAPITAL_ESTADO)
        monto = meta - K
        b["R"] += monto
        b["K_prev"] = self._capital(b)
        b["rescates"] = resc + [self.semana]
        b["intervenida_hasta"] = self.semana + INTERVENCION_SEM
        b["rescatado_total"] = b.get("rescatado_total", 0.0) + monto
        self._noticia("economia", f"La Nación rescata a {b['nombre']} con ${_miles(monto)}, lo justo para que siga abierta, "
                                  f"y la interviene dos años: presta más caro y a menos gente. Si vuelve a perder su capital, "
                                  f"la liquida.", *self._xy(b["i"] * self.nx + b["j"]))

    def _zona(self, h):
        i, j = divmod(h.casa, self.nx)
        z = max(1, int(round(ZONA_KM * 1000 / self.dx)))
        return (i // z, j // z)

    def _tasa_afuera(self):
        return max(0.005, getattr(self, "i_ref", I_REF_MEDIA) - SPREAD_AFUERA)

    def _prestar(self, h, monto, motivo=None, fiado=False):
        """El hogar usa primero sus ahorros; lo que falte se lo presta el mejor oferente (banco o prestamista)."""
        if getattr(self, "banca_v", 0) < 1:
            self._init_fase8()
        monto = float(monto)
        ah = getattr(h, "ahorro", 0.0)
        if ah > 0.5 and not fiado:
            saca = min(ah, monto)
            self._retirar(h, saca)
            monto -= saca
        if monto < 0.5 or getattr(h, "mora", 0) > 0 or getattr(self, "sin_credito", {}).get(h.id, -1) > self.semana:
            return 0.0
        pedido = monto
        dado = self._prestar_de(h, monto, motivo, fiado)
        # la demanda de crédito que nadie atendió (dentro de lo que el hogar podría respaldar) presiona las tasas de su zona
        alcanzable = min(pedido, max(0.0, CUPO_FRAC * self._garantia(h) + (CUPO_BASE if fiado else 0.0)))
        d = getattr(self, "dem_credito", {}).setdefault(self._zona(h), [0.0, 0.0])
        d[0] += pedido
        d[1] += max(0.0, alcanzable - dado)
        return dado

    def _prestar_de(self, h, monto, motivo, fiado):
        for tasa, quien, cap in self._ofertas(h, monto, fiado):
            m = min(monto, cap)
            if m < 0.5:
                continue
            if quien.startswith("b"):
                b = self._banco(int(quien[1:]))
                self._sacar(b, m)
                self._sumar8("prestado_bancos", m)
            elif quien.startswith("h"):
                o = self.hogares[int(quien[1:])]
                if o.dinero - 350.0 < m:                      # lo que no tiene en efectivo lo saca de su cuenta
                    self._retirar(o, m - max(0.0, o.dinero - 350.0))
                o.dinero -= m
                self._sumar8("prestado_prestamistas", m)
            d0 = getattr(h, "deuda", 0.0)
            h.tasa = (getattr(h, "tasa", tasa) * d0 + tasa * m) / (d0 + m)
            h.deuda = d0 + m
            h.acreedor = quien
            h.dinero += m
            self._sumar6("prestado", m)
            if motivo:
                de = self._nombre_acreedor(quien)
                h.historia.append((self.semana, f"Le pide prestados ${m:,.0f} {motivo} a {de}, al {100 * tasa:.1f} % mensual.".replace(",", ".")))
                if "primer_credito" not in self.hitos:
                    self.hitos.add("primer_credito")
                    self._noticia("economia", f"La familia {h.apellido} le pide el primer préstamo del territorio a {de}, "
                                              f"{motivo}, al {100 * tasa:.1f} % mensual.", *self._xy(h.casa))
            return m
        return 0.0

    def _nombre_acreedor(self, quien):
        if not quien:
            return "un prestamista de afuera"
        if quien.startswith("b"):
            b = next((b for b in self.bancos if b["id"] == int(quien[1:])), None)
            return b["nombre"] if b else "un banco"
        if quien.startswith("h"):
            o = self.hogares.get(int(quien[1:]))
            return f"la familia {o.apellido}" if o else "un vecino"
        return "un prestamista de afuera"

    def _fiado(self, h, falta_raciones):
        if h.dinero > 0.5 or falta_raciones <= 0:
            return 0.0
        if not (h.lotes or h.arriero or getattr(h, "minero", None) is not None or getattr(h, "pescador", False)):
            return 0.0
        if getattr(h, "deuda", 0.0) > 2 * FIADO_MAX:
            return 0.0
        return self._prestar(h, min(FIADO_MAX, 0.15 * falta_raciones), None, fiado=True)

    # ------------------------------------------------------------------ cobrar (reemplaza la fase 6)
    def _recibe(self, quien, monto, interes):
        """Le llega un pago al acreedor."""
        if not quien or quien.startswith("x"):
            self.contador["importaciones"] = self.contador.get("importaciones", 0) + interes
            return
        if quien.startswith("b"):
            b = next((b for b in self.bancos if b["id"] == int(quien[1:])), None)
            if b is not None:
                b["R"] += monto
                b["interes_mes"] = b.get("interes_mes", 0.0) + interes
            return
        o = self.hogares.get(int(quien[1:]))
        if o is not None and o.vivo:
            o.dinero += monto
            o.ingreso_sem += interes
            self._sumar8("intereses_prestamistas", interes)

    def _cobrar_deudas(self):
        for h in self.hogares.values():
            d = getattr(h, "deuda", 0.0)
            if not h.vivo or d <= 0.01:
                if d and (not h.vivo):
                    self._perdida(getattr(h, "acreedor", None), d)
                    h.deuda = 0.0
                elif h.vivo and d:
                    h.deuda, h.mora = 0.0, 0
                continue
            tasa = getattr(h, "tasa", TASA_MES)
            interes = d * tasa
            cuota = min(d + interes, interes + 0.04 * d)
            paga = min(cuota, max(0.0, h.dinero - 0.5))
            h.dinero -= paga
            h.deuda = d + interes - paga
            self._recibe(getattr(h, "acreedor", None), paga, min(paga, interes))
            self._sumar6("intereses", min(paga, interes))
            if paga >= 0.999 * cuota:
                h.mora = 0
            elif paga < 0.999 * interes:
                h.mora = getattr(h, "mora", 0) + 1
            if h.mora >= MORA_EMBARGO:
                if h.deuda >= EMBARGO_MIN:
                    self._embargar(h)
                else:
                    self._sumar6("castigado", h.deuda)
                    self._perdida(getattr(h, "acreedor", None), h.deuda)
                    h.deuda, h.mora = 0.0, 0
                    self.sin_credito = getattr(self, "sin_credito", {})
                    self.sin_credito[h.id] = self.semana + SEM
            if h.deuda <= 0.01:
                h.deuda, h.mora = 0.0, 0

    def _perdida(self, quien, monto):
        """Una deuda que no se paga: la pierde el acreedor (al banco le baja el capital, porque sale de su cartera)."""
        if monto <= 0 or not quien:
            return
        if quien.startswith("h"):
            pp = getattr(self, "perd_prest", {})
            pp[int(quien[1:])] = pp.get(int(quien[1:]), 0.0) + monto
            self.perd_prest = pp
            return
        if quien.startswith("b"):
            b = next((b for b in self.bancos if b["id"] == int(quien[1:])), None)
            if b is not None:
                b["perdida_mes"] = b.get("perdida_mes", 0.0) + monto
                self._sumar8("perdidas_bancos", monto)

    def _embargar(self, h):
        """Como en la fase 6, pero lo que se remata le llega al acreedor y lo que no alcanza lo pierde él."""
        quien = getattr(h, "acreedor", None)
        antes = deuda0 = h.deuda
        # el remate de la fase 6 resta lo rematado de la deuda y castiga el resto: aquí se mide cuánto se cobró
        reses0, mulas0, ha0 = h.reses, h.mulas, sum(self.lotes[l].ha for l in h.lotes if l in self.lotes)
        super()._embargar(h)
        cobrado = (reses0 - h.reses) * self.p_ext["ganado"] * 0.7 + (mulas0 - h.mulas) * self.p_ext["mulas"] * 0.6 + \
            (ha0 - sum(self.lotes[l].ha for l in h.lotes if l in self.lotes)) * CUPO_HA
        cobrado = min(cobrado, deuda0)
        self._recibe(quien, cobrado, 0.0)
        self._perdida(quien, max(0.0, antes - cobrado))

    # ------------------------------------------------------------------ municipio (ganchos de la fase 6)
    def _tasa_muni_mes(self):
        return (getattr(self, "i_ref", I_REF_MEDIA) + 0.02) / 12

    def _prestamo_muni(self, monto):
        """El municipio le pide prestado a la caja del Estado si hay sucursal; si no, al banco de fomento de la Nación."""
        M = self.municipio
        caja = next((b for b in self.bancos if b["vivo"] and b["tipo"] == "estado"), None)
        if caja is not None and M.get("acreedor") in (None, f"b{caja['id']}"):
            self._sacar(caja, monto)
            M["acreedor"] = f"b{caja['id']}"
        M["deuda"] = M.get("deuda", 0.0) + monto
        M["tesoro"] += monto
        self._sumar6("prestado_muni", monto)

    def _pago_muni(self, paga, interes):
        M = self.municipio or {}
        q = M.get("acreedor")
        if q:
            self._recibe(q, paga, interes)
        if M.get("deuda", 0.0) <= 0.01:
            M["acreedor"] = None

    # ------------------------------------------------------------------ cada mes
    def _mes_fase8(self):
        if getattr(self, "banca_v", 0) < 1:
            self._init_fase8()
        self.c8_ult, self.c8 = self.c8, {}
        # tasa de referencia del banco central: vuelve despacio a su media, con choques
        self.i_ref = float(np.clip(I_REF_MEDIA + 0.97 * (self.i_ref - I_REF_MEDIA) + 0.003 * self.rng.standard_normal(), 0.02, 0.15))
        self._prestamistas()
        self._ahorrar()
        n = sum(1 for b in self.bancos if b["vivo"])
        for b in self.bancos:
            if b["vivo"]:
                self._mes_banco(b, n)
        if self.semana % SEM < 5:
            self._entrada_bancos()

    def _prestamistas(self):
        """El mercado del crédito informal. Cada mes cada familia con más de $600 (en efectivo y ahorros) calcula la
        tasa que podría cobrar: su costo de oportunidad (lo que le pagaría el mejor banco cercano por esa plata), su
        pérdida esperada, un margen que baja con la competencia (prestamistas y bancos a menos de 5 km) y sube con la
        demanda que nadie atiende en su zona. Presta si esa tasa le deja más que depositar; deja de prestar si ya no."""
        # demanda no atendida por zona (promedio móvil): tensión = no atendido / pedido
        dem = getattr(self, "dem_credito", {})
        self.tension = getattr(self, "tension", {})
        for z, (ped, no) in list(dem.items()):
            t0 = self.tension.get(z, 0.0)
            self.tension[z] = 0.8 * t0 + 0.2 * (no / ped if ped > 0 else 0.0)
        self.dem_credito = {}
        # lo que tiene prestado cada prestamista (para su pérdida esperada)
        cartera = {}
        for h in self.hogares.values():
            a = getattr(h, "acreedor", None)
            if h.vivo and a and a.startswith("h") and h.deuda > 0:
                cartera[int(a[1:])] = cartera.get(int(a[1:]), 0.0) + h.deuda
        perd = getattr(self, "perd_prest", {})
        self.pd_prest = getattr(self, "pd_prest", {})
        prestan = [h for h in self.hogares.values() if h.vivo and getattr(h, "presta", False) and h.casa >= 0]
        riq = [h.dinero + getattr(h, "ahorro", 0.0) for h in self.hogares.values() if h.vivo]
        umbral = max(600.0, float(np.percentile(riq, 90))) if riq else 600.0     # prestan las familias del 10 % más rico
        vivos_b = [b for b in self.bancos if b["vivo"]]
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0:
                continue
            riqueza = h.dinero + getattr(h, "ahorro", 0.0)
            if not getattr(h, "presta", False) and riqueza < umbral:
                continue
            hi, hj = divmod(h.casa, self.nx)
            ops = [b["i_d"] - 0.003 * self._dist_km(h, b["i"], b["j"]) for b in vivos_b
                   if self._dist_km(h, b["i"], b["j"]) <= DIST_BANCO_KM]
            oport = max(ops) / 12 if ops else 0.0
            L = cartera.get(h.id, 0.0)
            pd = float(np.clip(0.9 * self.pd_prest.get(h.id, 0.02) + 0.1 * 12 * perd.pop(h.id, 0.0) / max(L, 100.0), 0.0, 0.4))
            self.pd_prest[h.id] = pd
            n_comp = sum(1 for o in prestan if o.id != h.id and self._dist_km(o, hi, hj) <= DIST_PRESTAMISTA_KM) + \
                sum(1 for b in vivos_b if self._dist_km(h, b["i"], b["j"]) <= DIST_PRESTAMISTA_KM)
            ten = self.tension.get(self._zona(h), 0.0)
            margen = MARGEN_PRESTAMISTA / (n_comp + 1) ** 0.7 * (1 + 2 * ten)
            tasa = float(np.clip((oport + pd / 12) / (1 - pd / 12) + margen + COBRO_PRESTAMISTA, 0.008, 0.06))
            h.tasa_presta = tasa
            if getattr(h, "presta", False):
                if riqueza < 0.5 * umbral or tasa < oport + 0.002:
                    h.presta = False
            elif riqueza > umbral and tasa > oport + 0.005:
                h.presta = True
                if "primer_prestamista" not in self.hitos:
                    self.hitos.add("primer_prestamista")
                    self._noticia("economia", f"La familia {h.apellido} empieza a prestar plata a sus vecinos, al "
                                              f"{100 * tasa:.1f} % mensual.", *self._xy(h.casa))

    def _retirar(self, h, monto):
        b = self._banco(getattr(h, "banco", None))
        monto = min(monto, getattr(h, "ahorro", 0.0))
        if monto <= 0:
            return 0.0
        h.ahorro -= monto
        h.dinero += monto
        if b is not None:
            self._sacar(b, monto)
        return monto

    def _ahorrar(self):
        """Cada familia guarda en efectivo unas semanas de gasto y deposita el resto en el banco que mejor le pague
        (si tiene uno a menos de 8 km); si le falta efectivo, saca de su cuenta."""
        vivos = [b for b in self.bancos if b["vivo"]]
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0:
                continue
            n = sum(1 for p in h.miembros if self.p_vivo[p])
            # en la casa se guarda lo del gasto y lo de las decisiones del año (unas reses, mulas, jornaleros): se
            # deposita solo lo que sobra
            colchon = max(12.0 * max(1, n), 250.0)
            if h.dinero < 0.5 * colchon and getattr(h, "ahorro", 0.0) > 0:
                self._retirar(h, colchon - h.dinero)
                continue
            bh = self._banco(getattr(h, "banco", None))
            if bh is not None and getattr(h, "ahorro", 0.0) > 0 and bh["i_d"] - 0.003 * self._dist_km(h, bh["i"], bh["j"]) < 0.5 * DEPOSITO_MIN:
                self._retirar(h, 0.25 * h.ahorro)         # un banco que casi no paga va perdiendo los ahorros
            if not vivos or h.dinero < 2 * colchon:
                continue
            ops = [(b["i_d"] - 0.003 * self._dist_km(h, b["i"], b["j"]), b) for b in vivos
                   if self._dist_km(h, b["i"], b["j"]) <= DIST_BANCO_KM]
            ops = [o for o in ops if o[0] >= DEPOSITO_MIN]   # por menos, la plata se queda en la casa
            if not ops:
                continue
            _, b = max(ops, key=lambda t: t[0])
            if getattr(h, "banco", None) not in (None, b["id"]) and getattr(h, "ahorro", 0.0) > 0:
                if self._banco(h.banco) is not None and _ < ops[0][0] + 0.01:
                    b = self._banco(h.banco)             # cambiarse de banco solo si paga claramente más
                else:
                    self._retirar(h, h.ahorro)
            x = h.dinero - 1.5 * colchon
            h.dinero -= x
            h.ahorro = getattr(h, "ahorro", 0.0) + x
            h.banco = b["id"]
            b["R"] += x
            if "primer_ahorro" not in self.hitos:
                self.hitos.add("primer_ahorro")
                self._noticia("economia", f"La familia {h.apellido} abre la primera cuenta de ahorros en {b['nombre']}.", *self._xy(h.casa))

    def _mes_banco(self, b, n_bancos):
        L, D = self._cartera(b), self._depositos(b)
        # intereses de lo colocado y lo debido afuera, y de los depósitos
        b["X"] *= 1 + self._tasa_afuera() / 12         # colocar afuera rinde la referencia menos 3 puntos
        b["B"] *= 1 + (self.i_ref + SPREAD_EXT) / 12
        tag_d = b["i_d"] / 12
        for h in self.hogares.values():
            if getattr(h, "banco", None) == b["id"] and getattr(h, "ahorro", 0.0) > 0:
                h.ahorro *= 1 + tag_d
        # sueldos de la sucursal: a una familia del pueblo
        costo = COSTO_FIJO_MES + COSTO_OPER / 12 * (L + D)
        if getattr(self, "sociedad_v", 0) >= 1:          # los sueldos de los cajeros ya salen aparte (fase 10)
            self._sacar(b, max(0.0, costo - self._sueldos_banco(b)))
        else:
            self._sacar(b, costo)
        emp = self.hogares.get(b.get("empleado"))
        if emp is None or not emp.vivo:
            cerca = [h for h in self.hogares.values() if h.vivo and h.casa >= 0 and self._dist_km(h, b["i"], b["j"]) < 1.5]
            emp = min(cerca, key=lambda h: h.dinero) if cerca else None
            b["empleado"] = emp.id if emp else None
        if emp is not None and getattr(self, "sociedad_v", 0) < 1:   # con la fase 10 los cajeros cobran su sueldo aparte
            emp.dinero += costo
            emp.ingreso_sem += costo
        # liquidez: reservas al encaje más un 5 %; lo que sobra paga la deuda de afuera y después se coloca afuera
        D = self._depositos(b)
        meta = (ENCAJE + 0.05) * D
        if b["R"] > meta:
            ex = b["R"] - meta
            paga = min(ex, b["B"])
            b["B"] -= paga
            b["R"] -= paga
            ex -= paga
            b["X"] += ex
            b["R"] -= ex
        elif b["R"] < ENCAJE * D:
            self._sacar(b, 0.0)
            falta = ENCAJE * D - b["R"]
            de_x = min(falta, b["X"])
            b["X"] -= de_x
            b["R"] += de_x
            falta -= de_x
            if falta > 0:
                b["B"] += falta
                b["R"] += falta
        # tasas. Préstamo: el costo del dinero (lo que paga por los depósitos o lo que ganaría colocándolo afuera, lo
        # mayor), la pérdida esperada, el margen de competencia, el costo de operar y la presión de la demanda que no
        # alcanza a atender. La caja del Estado que presta poco en la zona baja su tasa (crédito de fomento).
        L = self._cartera(b)
        perd = b.pop("perdida_mes", 0.0)
        tasa_perd = 12 * perd / max(L, 500.0)          # con una cartera chica, una pérdida no dispara el riesgo
        b["pd"] = float(np.clip(0.95 * b.get("pd", 0.02) + 0.05 * tasa_perd, 0.0, 0.25))
        ped, neg = b.pop("pedido", 0.0), b.pop("negado", 0.0)
        b["tension"] = float(0.8 * b.get("tension", 0.0) + 0.2 * (neg / ped if ped > 0 else 0.0))
        afuera = self._tasa_afuera()
        costo_dinero = max(b["i_d"], afuera)
        margen = 0.03 if b["tipo"] == "estado" else MARGEN_BASE / max(1, n_bancos) ** 0.7
        i_l = (costo_dinero + b["pd"]) / (1 - b["pd"]) + margen + COSTO_OPER + 0.05 * b["tension"]
        b["L_ult"], b["D_ult"] = L, D
        if self._caja_debe_prestar(b):
            i_l -= 0.03
        if self._intervenida(b):
            i_l += 0.03                                   # intervenida: cobra el riesgo y tres puntos más
        b["i_l"] = float(np.clip(i_l, costo_dinero + b["pd"] + 0.01, 0.6))
        # depósito: lo que rinde de verdad la plata del banco (sus préstamos menos la pérdida, y lo colocado afuera),
        # menos el costo de operar y el margen de competencia; un punto más si le falta liquidez. La gente no deposita
        # por debajo de 1 % al año, así que un banco que paga casi nada se queda sin ahorros
        rinde = (L * (b["i_l"] - b["pd"]) + b["X"] * afuera) / max(L + b["X"], 1.0)
        meta = rinde - COSTO_OPER - (0.01 if b["tipo"] == "estado" else 0.5 * MARGEN_BASE / max(1, n_bancos) ** 0.7)
        liq = (b["R"] + b["X"]) / max(D, 1.0)
        if liq < ENCAJE + 0.05:
            meta += 0.01
        b["i_d"] = float(np.clip(0.7 * b["i_d"] + 0.3 * meta, 0.0, max(0.0, rinde)))
        # resultado del mes y del año
        K = self._capital(b)
        b["ganancia_anio"] = b.get("ganancia_anio", 0.0) + (K - b.get("K_prev", K))
        b["K_prev"] = K
        b["interes_mes"] = 0.0
        if self.semana % SEM < 5:
            roe = b["ganancia_anio"] / max(b.get("K_ini", CAPITAL_MIN), 1.0)
            b["roe"] = roe
            b["anios_mal"] = b.get("anios_mal", 0) + 1 if roe < 0 else 0
            b["ganancia_anio"] = 0.0
            # dividendos: el capital que sobra (más de 1,5 veces el inicial) se le paga al dueño
            if b["tipo"] == "privado" and K > 1.5 * b.get("K_ini", CAPITAL_MIN):
                div = K - 1.5 * b["K_ini"]
                self._sacar(b, div)
                if getattr(self, "sociedad_v", 0) >= 1:
                    self._dividendo(b, div)                 # entre todos los accionistas (fase 10)
                else:
                    d_ = self.hogares.get(b.get("dueno"))
                    if d_ is not None and d_.vivo:
                        d_.dinero += div
                        d_.ingreso_sem += div
                b["K_prev"] = self._capital(b)
        if K < 0:
            if b["tipo"] == "estado":
                self._rescatar_caja(b)                        # rescate con lo justo, intervención y, si reincide, liquidación
            else:
                self._quiebra(b)
        elif b["tipo"] == "privado" and b.get("anios_mal", 0) >= 3:
            self._cerrar(b)

    # ------------------------------------------------------------------ entrar, salir y quebrar
    def _entrada_bancos(self):
        """La caja del Estado abre con el municipio; un banco privado abre en un pueblo si espera ganar sobre su capital
        más que afuera (12 % al año)."""
        M = self.municipio
        if M and not any(b["tipo"] == "estado" for b in self.bancos if b["vivo"]) and getattr(self, "veda_caja", -1) <= self.semana:
            cab = next((a for a in self.asentamientos if a["id"] == M["cabecera"] and a["vivo"]), None)
            if cab:
                self._abrir_banco(cab, "estado", None, CAPITAL_ESTADO)
        vivos_a = sorted([a for a in self.asentamientos if a["vivo"] and a["nivel"] >= 2], key=lambda a: -a["poblacion"])
        duenos = {b.get("dueno") for b in self.bancos if b["vivo"]}
        for a in vivos_a[:3]:
            locales = [b for b in self.bancos if b["vivo"] and math.hypot(b["i"] - a["i"], b["j"] - a["j"]) * self.dx < DIST_BANCO_KM * 1000]
            n = len(locales)
            hs = [h for h in self.hogares.values() if h.vivo and h.casa >= 0 and self._dist_km(h, a["i"], a["j"]) <= DIST_BANCO_KM]
            pob = sum(sum(1 for p in h.miembros if self.p_vivo[p]) for h in hs)
            if len(hs) < 30 or n >= 1 + pob // 400:        # una sucursal más por cada 400 habitantes de la zona
                continue
            Lpot = sum(min(CUPO_FRAC * self._garantia(h), 60.0) for h in hs) * 0.3 + \
                sum(getattr(h, "deuda", 0.0) for h in hs if str(getattr(h, "acreedor", "")).startswith("h"))
            Dpot = sum(max(0.0, h.dinero - 12 * max(1, len(h.miembros))) + getattr(h, "ahorro", 0.0) for h in hs)
            # ganancia esperada al año: su parte del mercado (1 / (n + 1)) gana el margen sobre los préstamos y la
            # diferencia entre colocar afuera y pagar los depósitos, menos los sueldos y el costo de operar
            parte = 1.0 / (n + 1)
            margen = MARGEN_BASE / (n + 1) ** 0.7
            pi = parte * (Lpot * margen + Dpot * min(margen, max(0.0, self._tasa_afuera() - DEPOSITO_MIN - COSTO_OPER))) \
                - 12 * COSTO_FIJO_MES
            K = max(CAPITAL_MIN, SOLVENCIA * parte * (Lpot + Dpot))
            if pi / K > ROE_ENTRADA:
                ricos = [h for h in hs if h.id not in duenos]
                rico = max(ricos, key=lambda h: h.dinero) if ricos else None
                dueno = rico if rico is not None and rico.dinero > K + 100 else None
                if dueno is not None:
                    dueno.dinero -= K
                self._abrir_banco(a, "privado", dueno, K)
                return

    def _abrir_banco(self, a, tipo, dueno, K):
        bid = len(self.bancos)
        if tipo == "estado":
            nombre = f"Caja Agraria de {a['nombre']}"
        elif dueno is not None:
            nombre = f"Banco {dueno.apellido}"
        else:
            usados = {b["nombre"] for b in self.bancos}
            nombre = next((f"{n} de {a['nombre']}" for n in ("Banco", "Banco Comercial", "Banco Popular", "Banco del Comercio",
                                                              "Banco Agrícola", "Banco Industrial") if f"{n} de {a['nombre']}" not in usados),
                          f"Banco de {a['nombre']}")
        if any(b["nombre"] == nombre for b in self.bancos):
            nombre = f"{nombre} ({bid + 1})"
        b = {"id": bid, "nombre": nombre, "tipo": tipo, "asent": a["id"], "i": a["i"], "j": a["j"], "R": float(K), "X": 0.0,
             "B": 0.0, "K_ini": float(K), "K_prev": float(K), "i_d": 0.02, "i_l": 0.14, "pd": 0.03, "vivo": True,
             "dueno": dueno.id if dueno else None, "semana": self.semana, "anios_mal": 0}
        self.bancos.append(b)
        quien = f" con la plata de la familia {dueno.apellido}" if dueno else (" con capital de afuera" if tipo == "privado" else "")
        self._noticia("economia", f"Abre {nombre} en {a['nombre']}{quien}: recibe ahorros y presta con garantía.",
                      *self._xy(a["i"] * self.nx + a["j"]))
        if dueno is not None:
            dueno.historia.append((self.semana, f"Funda el {nombre} con ${_miles(K)}."))

    def _traspasar_cartera(self, b, precio):
        """Los préstamos del banco pasan a otro banco (el más grande que pueda pagarlos) a 'precio' por peso; si nadie
        los compra, se los cobra un liquidador de afuera (los deudores siguen debiendo). Devuelve lo recibido."""
        tag = f"b{b['id']}"
        deudores = [h for h in self.hogares.values() if h.vivo and getattr(h, "acreedor", None) == tag and h.deuda > 0]
        L = sum(h.deuda for h in deudores)
        otros = sorted([o for o in self.bancos if o["vivo"] and o["id"] != b["id"]], key=lambda o: -self._capital(o))
        for o in otros:
            if self._disponible(o) >= precio * L:
                for h in deudores:
                    h.acreedor = f"b{o['id']}"
                self._sacar(o, precio * L)
                return precio * L
        for h in deudores:
            h.acreedor = "x"                              # un liquidador de afuera
        return precio * L

    def _liquidar(self, b, precio):
        recibido = self._traspasar_cartera(b, precio)
        activos = b["R"] + b["X"] + recibido
        activos -= min(activos, b["B"])                   # primero se le paga a los de afuera
        ah = [h for h in self.hogares.values() if getattr(h, "banco", None) == b["id"] and getattr(h, "ahorro", 0.0) > 0]
        D = sum(h.ahorro for h in ah)
        f = min(1.0, activos / D) if D > 0 else 1.0
        for h in ah:
            h.dinero += h.ahorro * f
            h.ahorro = 0.0
            h.banco = None
        M = self.municipio or {}
        if M.get("acreedor") == f"b{b['id']}":
            M["acreedor"] = None
        b["vivo"] = False
        b["R"] = b["X"] = b["B"] = 0.0
        return f, D

    def _quiebra(self, b):
        f, D = self._liquidar(b, 0.7)
        self.quiebras = getattr(self, "quiebras", 0) + 1
        self._sumar8("quiebras", 1)
        perdido = (1 - f) * D
        rec = f"recuperan el {math.floor(100 * f)} % (pierden ${_miles(perdido)})" if perdido >= 1 else "recuperan todo"
        self._noticia("economia", f"Quiebra el {b['nombre']}: las pérdidas se comieron su capital. Sus préstamos se "
                                  f"venden y los ahorradores {rec}.",
                      *self._xy(b["i"] * self.nx + b["j"]))

    def _cerrar(self, b):
        f, D = self._liquidar(b, 0.9)
        self._noticia("economia", f"Cierra el {b['nombre']}: llevaba tres años perdiendo plata. Devuelve los ahorros "
                                  f"({100 * f:.0f} %) y vende sus préstamos.", *self._xy(b["i"] * self.nx + b["j"]))

    # ------------------------------------------------------------------ vista 3D y tablero
    def bancos_vista(self):
        """Dónde se dibuja cada banco: en la casa del casco más cercana a la plaza de su pueblo (la sede funciona ahí);
        si no hay casas en el casco, junto a la plaza."""
        out = []
        usadas = set()
        for b in self.bancos:
            if not b["vivo"]:
                continue
            mejor = None
            for h in self.hogares.values():
                if not h.vivo or h.casa < 0 or h.id in usadas:
                    continue
                x, y, fr = self.pos_casa(h)
                if not fr:
                    continue
                d = math.hypot(x * 1000 / self.dx - b["j"], y * 1000 / self.dx - b["i"])
                if mejor is None or d < mejor[0]:
                    mejor = (d, h, x, y, fr)
            if mejor is not None and mejor[0] * self.dx < 400:
                _, h, x, y, fr = mejor
                usadas.add(h.id)
                out.append({"tipo": "banco", "x": x, "y": y, "fx": fr[0], "fy": fr[1], "casa": h.id, "nombre": b["nombre"],
                            "estado": b["tipo"] == "estado", "id": b["id"]})
            else:
                out.append({"tipo": "banco", "x": (b["j"] + 0.5) * self.dx / 1000 + 0.02, "y": (b["i"] + 0.5) * self.dx / 1000,
                            "fx": -1.0, "fy": 0.0, "casa": None, "nombre": b["nombre"], "estado": b["tipo"] == "estado",
                            "id": b["id"]})
        return out

    def bancos_foto(self):
        out = []
        for b in self.bancos:
            if not b["vivo"]:
                continue
            L, D = self._cartera(b), self._depositos(b)
            out.append({"nombre": b["nombre"], "tipo": b["tipo"], "prestamos": round(L, 1), "depositos": round(D, 1),
                        "reservas": round(b["R"], 1), "capital": round(self._capital(b, L, D), 1),
                        "tasa_prestamo": round(100 * b["i_l"], 1), "tasa_deposito": round(100 * b["i_d"], 1)})
        return out

    # ------------------------------------------------------------------ series
    def _series_fase8(self):
        def s(id_, nombre, unidad, grupo, definicion):
            return {"id": id_, "nombre": nombre, "unidad": unidad, "grupo": grupo, "definicion": definicion,
                    "frecuencia": "semanal"}
        g = "Banca"
        return [s("bancos", "Bancos abiertos", "número", g, "Sucursales abiertas (la caja del Estado y los bancos privados)."),
                s("prestamistas", "Prestamistas", "hogares", g, "Familias que prestan su plata a los vecinos."),
                s("tasa_referencia", "Tasa de referencia", "% anual", g, "Tasa del banco central: lo que gana un banco colocando su plata afuera."),
                s("tasa_prestamo", "Tasa de los préstamos bancarios", "% anual", g, "Promedio de las tasas de préstamo de los bancos, pesado por su cartera."),
                s("tasa_deposito", "Tasa de los depósitos", "% anual", g, "Promedio de lo que pagan los bancos por los ahorros, pesado por sus depósitos."),
                s("tasa_prestamistas", "Tasa de los prestamistas", "% anual", g, "Promedio de lo que cobran las familias que prestan."),
                s("efectivo", "Efectivo en manos de la gente", "$", g, "Plata que guardan los hogares en la casa."),
                s("depositos", "Depósitos", "$", g, "Ahorros de los hogares en los bancos."),
                s("reservas", "Reservas de los bancos", "$", g, "Efectivo que guardan los bancos (al menos el encaje de los depósitos)."),
                s("prestamos_bancos", "Préstamos de los bancos", "$", g, "Lo que les deben los hogares y el municipio a los bancos."),
                s("prestamos_informales", "Préstamos de los prestamistas", "$", g, "Lo que les deben los hogares a las familias que prestan."),
                s("oferta_dinero", "Dinero (efectivo + depósitos)", "$", g, "M1 del territorio: efectivo de la gente más sus depósitos."),
                s("base_monetaria", "Base monetaria", "$", g, "Efectivo de la gente más las reservas de los bancos."),
                s("multiplicador", "Multiplicador del dinero", "×", g, "Dinero dividido por la base monetaria."),
                s("multiplicador_teorico", "Multiplicador teórico", "×", g, "(1 + c) / (c + encaje), con c = efectivo / depósitos."),
                s("capital_bancos", "Capital de los bancos", "$", g, "Activos menos pasivos de todos los bancos."),
                s("mora_bancos", "Pérdida esperada de los bancos", "% anual", g, "Promedio de la pérdida por préstamos que no se pagan."),
                s("quiebras", "Quiebras de bancos", "número", g, "Bancos que han quebrado desde el comienzo."),
                s("tasa_afuera", "Tasa de colocación afuera", "% anual", g, "Lo que gana un banco colocando su plata fuera del territorio (la referencia menos 3 puntos)."),
                s("credito_no_atendido", "Crédito pedido que nadie atendió", "%", g, "Parte de lo que pidieron los hogares (dentro de lo que podían respaldar) que ningún banco ni prestamista prestó."),
                s("prestamos_caja_pct", "Préstamos de la caja frente a sus depósitos", "%", g, "Cuánto presta la caja del Estado en la zona por cada 100 pesos de depósitos (debe llegar a 40).")] + \
            [s(k, f"Hogares que viven de: {n.lower()}", "hogares", "Población",
               "Hogares cuyo medio principal de vida es este (la misma clasificación que la gráfica de hoy en el tablero).")
             for k, n in MEDIOS]

    def _registrar_fase8(self, put):
        if getattr(self, "banca_v", 0) < 1 or "bancos" not in self.series:
            return
        if "medio_finca" in self.series:                  # de qué viven los hogares (cada semana)
            cuenta = {k: 0 for k, _ in MEDIOS}
            for h in self.hogares.values():
                if h.vivo:
                    cuenta[medio_de(h, sum(self.lotes[l].ha for l in h.lotes if l in self.lotes), self)] += 1
            for k, v in cuenta.items():
                put(k, v)
        if self.semana % 4 != 0 and hasattr(self, "_f8"):
            for k, v in self._f8.items():
                put(k, v)
            return
        vivos = [h for h in self.hogares.values() if h.vivo]
        bs = [b for b in self.bancos if b["vivo"]]
        Ls = {b["id"]: self._cartera(b) for b in bs}
        Ds = {b["id"]: self._depositos(b) for b in bs}
        C = sum(max(0.0, h.dinero) for h in vivos)
        D = sum(Ds.values())
        R = sum(b["R"] for b in bs)
        Lb = sum(Ls.values())
        inf = [h for h in vivos if str(getattr(h, "acreedor", "")).startswith("h") and h.deuda > 0]
        c = C / D if D > 0 else 0.0
        F = {"bancos": len(bs), "prestamistas": sum(1 for h in vivos if getattr(h, "presta", False)),
             "tasa_referencia": 100 * self.i_ref,
             "tasa_prestamo": 100 * (sum(b["i_l"] * Ls[b["id"]] for b in bs) / Lb if Lb > 0 else (np.mean([b["i_l"] for b in bs]) if bs else 0.0)),
             "tasa_deposito": 100 * (sum(b["i_d"] * Ds[b["id"]] for b in bs) / D if D > 0 else (np.mean([b["i_d"] for b in bs]) if bs else 0.0)),
             "tasa_prestamistas": 1200 * (sum(h.tasa * h.deuda for h in inf) / sum(h.deuda for h in inf) if inf else
                                         (float(np.mean([o.tasa_presta for o in vivos if getattr(o, "presta", False)])) if any(getattr(o, "presta", False) for o in vivos) else 0.0)),
             "efectivo": C, "depositos": D, "reservas": R, "prestamos_bancos": Lb,
             "prestamos_informales": sum(h.deuda for h in inf), "oferta_dinero": C + D, "base_monetaria": C + R,
             "multiplicador": (C + D) / max(C + R, 1e-6),
             "multiplicador_teorico": (1 + c) / (c + ENCAJE) if D > 0 else 1.0,
             "capital_bancos": sum(self._capital(b, Ls[b["id"]], Ds[b["id"]]) for b in bs),
             "mora_bancos": 100 * (np.mean([b.get("pd", 0) for b in bs]) if bs else 0.0),
             "quiebras": getattr(self, "quiebras", 0),
             "tasa_afuera": 100 * self._tasa_afuera(),
             "credito_no_atendido": 100 * (float(np.mean(list(getattr(self, "tension", {}).values()))) if getattr(self, "tension", {}) else 0.0),
             "prestamos_caja_pct": next((100 * Ls[b["id"]] / max(Ds[b["id"]], 1.0) for b in bs if b["tipo"] == "estado"), 0.0)}
        self._f8 = F
        for k, v in F.items():
            put(k, v)
