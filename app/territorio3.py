"""
Fase 3 del simulador de territorio: fauna real.

Los animales grandes son individuos (posición, edad, sexo): chigüiro, danta, danta de montaña, venado, oso de anteojos,
jaguar, babilla y tropas de mono aullador. Se mueven cada semana por su hábitat (el del catálogo de fauna, recortado por
el uso del suelo de ahora), huyen de las casas, se reproducen hasta la capacidad de su hábitat y mueren de viejos o por
quedarse sin monte. Los hogares cazan para comer (más si tienen hambre); el jaguar mata reses cuando le falta presa y el
ganadero se venga; el oso se come el maíz del borde del monte.
Los peces son biomasa por tramo de río (bocachico, bagre, capitán, trucha según la temperatura): crecen, se pescan y
pierden capacidad con el lavado de las minas y la tierra que arrastra un río sin monte.
Es un mixin de territorio.Partida.
"""
from __future__ import annotations

import math

import numpy as np

SEM = 52
# id: nombre, paso semanal [km], crecimiento máx/año, vida [años], kg de carne (0 = no se caza para comer),
#     necesita monte, tolera potrero, tamaño de grupo que cuenta como un individuo
ESPECIES = {
    "chiguiro": ("chigüiro", 0.3, 0.6, 10, 30, False, True, 1),
    "danta": ("danta", 1.0, 0.12, 25, 150, True, False, 1),
    "danta_montana": ("danta de montaña", 0.8, 0.10, 25, 120, True, False, 1),
    "venado": ("venado", 0.8, 0.35, 12, 30, False, True, 1),
    "oso_anteojos": ("oso de anteojos", 1.2, 0.15, 25, 0, True, False, 1),
    "jaguar": ("jaguar", 2.5, 0.15, 15, 0, True, False, 1),
    "babilla": ("babilla", 0.15, 0.30, 30, 12, False, False, 1),
    "aullador": ("tropa de monos aulladores", 0.3, 0.15, 20, 0, True, False, 5),
}
PRESAS = ("chiguiro", "danta", "danta_montana", "venado", "babilla")
COLORES = {"chiguiro": "#9b6b3d", "danta": "#3b3b3b", "danta_montana": "#5a4636", "venado": "#c98b4a",
           "oso_anteojos": "#141414", "jaguar": "#e0a32e", "babilla": "#5f7a3a", "aullador": "#a0391f"}
PECES = (("bocachico", 22, 40), ("bagre", 22, 40), ("capitán", 12, 22), ("trucha", 0, 15))


def _articulo(nombre):
    return "la" if nombre.split(" ")[0][-1] == "a" and not nombre.startswith("tropa") else "el"


class Fase3:
    def _init_fase3(self, tr):
        import fauna
        res, c = tr["res"], tr["capas"]
        T = np.asarray(res.temperatura if res.temperatura is not None else self.T0, np.float32)
        lago = self.lago
        mar = np.asarray(c["oceano"], bool) if "oceano" in c else np.zeros(self.z.shape, bool)
        ag = fauna._agua(c, lago, mar)
        self.hab0 = {}
        for sp in ESPECIES:
            e = fauna.POR_ID[sp]
            self.hab0[sp] = fauna.habitat(e, c, T, np.asarray(c["bioma"]), self.dx, bool(res.params.continental), lago, mar, ag)
        self.animales = {}
        rg = np.random.default_rng(self.semilla * 97 + 3)
        area_c = self.lado_km ** 2
        self._habitat_mes()
        for sp, (nom, paso, r, vida, kg, monte, pot, grupo) in ESPECIES.items():
            e = fauna.POR_ID[sp]
            dens = e["dens"] * (sum(e["grupo"]) / 2 if grupo == 1 else 1)     # individuos (o tropas) por km² de hábitat
            hab = self.hab_c[sp]
            K = float(hab.sum() * area_c * dens)
            n = int(rg.poisson(K * 0.9)) if K > 0.3 else 0
            pos = []
            if n:
                p = hab.ravel() / hab.sum()
                cel = rg.choice(len(p), size=n, p=p)
                ci, cj = np.divmod(cel, self.nxc)
                x = (cj + rg.random(n)) * self.lado_km
                y = (ci + rg.random(n)) * self.lado_km
                pos = (x, y)
            self.animales[sp] = {"x": np.asarray(pos[0] if n else [], float), "y": np.asarray(pos[1] if n else [], float),
                                 "edad": rg.integers(0, vida * SEM, size=n).astype(np.int32),
                                 "sexo": rg.integers(0, 2, size=n).astype(np.int8), "malas": np.zeros(n, np.int16),
                                 "dens": dens, "inicial": n}
        # peces: biomasa por celda gruesa con río
        rios = np.asarray(c["rios"], bool) | lago
        self.rio_c = self._gruesa(rios.astype(np.float32), "suma")                     # celdas de agua por celda gruesa
        self.T_c = self._gruesa(np.asarray(self.T0, np.float32))
        Kp = self._K_peces()
        self.peces = Kp * 0.8
        self.pesca_inicial = None
        self.cont3 = {}

    def _migrar_fase3(self, tr):
        if hasattr(self, "animales"):
            return
        import territorio
        E = territorio.cargar_epoca()
        for g in ("carne_monte", "pescado"):
            self.E["bienes"][g] = E["bienes"][g]
            if g not in self.bienes:
                self.bienes.append(g)
                self.comidas.append(g)
            self.p_ext.setdefault(g, float(E["bienes"][g]["precio"]))
            self.x_ext.setdefault(g, 0.0)
            for m in self.mercados:
                m["p"].setdefault(g, self.p_ext[g])
                m["S"].setdefault(g, 0.0)
                m["D"].setdefault(g, 0.0)
        self._init_fase3(tr)
        n = len(self.series.get("semana", []))
        for g in ("carne_monte", "pescado"):           # las series de los dos bienes nuevos
            B = self.E["bienes"][g]
            for k, nombre, unidad, grupo, defi in (
                    (f"prod_{g}", f"Producción de {B['nombre'].lower()}", f"{B['unidad']}/semana", "Producción", "Caza o pesca de la semana."),
                    (f"precio_ext_{g}", f"Precio externo: {B['nombre'].lower()}", f"$/{B['unidad']}", "Precios", "Precio en el mundo exterior."),
                    (f"precio_local_{g}", f"Precio local: {B['nombre'].lower()}", f"$/{B['unidad']}", "Precios", "Precio medio en los mercados del territorio.")):
                if k not in self.series:
                    self.catalogo.append({"id": k, "nombre": nombre, "unidad": unidad, "grupo": grupo, "definicion": defi, "frecuencia": "semanal"})
                    self.series[k] = [0.0] * n
        for e in self._series_fase3():
            if e["id"] not in self.series:
                self.catalogo.append(e)
                self.series[e["id"]] = [0.0] * n

    # ------------------------------------------------------------------ hábitat de ahora
    def _habitat_mes(self):
        """Calidad del hábitat de cada especie por celda gruesa (0-1): su hábitat natural, recortado por el monte que
        queda, y la presión humana (casas cerca)."""
        monte = (self.uso == 0) | ((self.uso == 2) & ((self.arb >= 2).sum(axis=2) >= 3))
        abierto = np.isin(self.uso, (1, 2, 4, 11))
        casas = self._gruesa((self.uso == 5).astype(np.float32), "suma")
        self.presion_c = casas
        self.hab_c = {}
        for sp, (nom, paso, r, vida, kg, nec_monte, pot, grupo) in ESPECIES.items():
            h = self.hab0[sp]
            if sp == "babilla":
                ok = h
            elif nec_monte:
                ok = h & monte
            else:
                ok = h & (monte | abierto if pot else monte | (self.uso == 1) | (self.uso == 2))
            q = self._gruesa(ok.astype(np.float32))
            sensib = 0.25 if nec_monte else 0.08
            self.hab_c[sp] = (q / (1 + sensib * casas)).astype(np.float32)

    def _K(self, sp):
        return float(self.hab_c[sp].sum() * self.lado_km ** 2 * self.animales[sp]["dens"])

    def _K_peces(self):
        area = self.rio_c * self.dx * self.dx                                      # m² de agua
        monte = self._gruesa(((self.uso == 0) | (self.uso == 1) | (self.uso == 2)).astype(np.float32))
        if hasattr(self, "rec_c"):                       # fase 6: pesa también el monte de toda la cuenca de arriba
            monte = 0.5 * monte + 0.5 * self._monte_cuenca()
        sed = getattr(self, "sedimento_c", np.zeros_like(area))
        return (area * 0.008 * (0.55 + 0.45 * monte) * (1 - 0.7 * np.clip(sed, 0, 1))).astype(np.float64)

    # ------------------------------------------------------------------ cada semana: moverse
    def _fauna_semana(self):
        if not hasattr(self, "animales"):
            return
        for sp, A in self.animales.items():
            n = len(A["x"])
            if not n:
                continue
            paso = ESPECIES[sp][1]
            ang = self.rng.random(n) * 6.2832
            L = paso * (0.3 + self.rng.random(n))
            nx_ = np.clip(A["x"] + np.cos(ang) * L, 0, self.Lx - 1e-3)
            ny_ = np.clip(A["y"] + np.sin(ang) * L, 0, self.Ly - 1e-3)
            h = self.hab_c[sp]
            ci, cj = (A["y"] / self.lado_km).astype(int), (A["x"] / self.lado_km).astype(int)
            ni, nj = (ny_ / self.lado_km).astype(int), (nx_ / self.lado_km).astype(int)
            ci, cj = np.clip(ci, 0, self.nyc - 1), np.clip(cj, 0, self.nxc - 1)
            ni, nj = np.clip(ni, 0, self.nyc - 1), np.clip(nj, 0, self.nxc - 1)
            q0, q1 = h[ci, cj], h[ni, nj]
            acepta = (q1 >= q0) | (self.rng.random(n) < q1 / np.maximum(q0, 1e-3))
            malos = np.nonzero(q0 < 0.12)[0]
            if len(malos):                                    # rumbo al mejor hábitat a menos de ~1 km
                from scipy.ndimage import maximum_filter
                R = 4
                hm = maximum_filter(h, size=2 * R + 1)
                for k in malos[:200]:
                    a, b = ci[k], cj[k]
                    if hm[a, b] <= q0[k]:
                        continue
                    w = h[max(0, a - R):a + R + 1, max(0, b - R):b + R + 1]
                    u, v = np.unravel_index(int(np.argmax(w)), w.shape)
                    tx, ty = (max(0, b - R) + v + 0.5) * self.lado_km, (max(0, a - R) + u + 0.5) * self.lado_km
                    d = math.hypot(tx - A["x"][k], ty - A["y"][k]) or 1e-6
                    s = min(1.0, paso * 1.3 / d)
                    nx_[k] = A["x"][k] + (tx - A["x"][k]) * s
                    ny_[k] = A["y"][k] + (ty - A["y"][k]) * s
                    acepta[k] = True
                    ni[k], nj[k] = min(int(ny_[k] / self.lado_km), self.nyc - 1), min(int(nx_[k] / self.lado_km), self.nxc - 1)
                q1 = h[ni, nj]
            A["x"] = np.where(acepta, nx_, A["x"])
            A["y"] = np.where(acepta, ny_, A["y"])
            A["edad"] += 1
            qa = np.where(acepta, q1, q0)
            A["malas"] = np.where(qa < 0.05, A["malas"] + 1, 0).astype(np.int16)

    # ------------------------------------------------------------------ cada mes: nacer, morir, cazar, pescar
    def _fauna_mes(self):
        if not hasattr(self, "animales"):
            return
        self._habitat_mes()
        for sp, A in self.animales.items():
            nom, paso, r, vida, kg, monte, pot, grupo = ESPECIES[sp]
            n = len(A["x"])
            if n:
                # muertes: vejez y hambre (sin hábitat varias semanas)
                p = 1 / (vida * 12) + np.where(A["edad"] > vida * SEM, 0.15, 0) + np.where(A["malas"] > 12, 0.1, 0)
                vive = self.rng.random(n) >= p
                self._quitar(sp, ~vive, "natural")
            n = len(A["x"])
            K = self._K(sp)
            if n >= 2:
                hembras = int((A["sexo"] == 1).sum())
                machos = n - hembras
                if hembras and machos:
                    lam = hembras * 2 * r / 12 * max(0.0, 1 - n / max(K, 1e-6))
                    nac = int(self.rng.poisson(lam)) if lam > 0 else 0
                    if nac:
                        madres = self.rng.choice(np.nonzero(A["sexo"] == 1)[0], size=nac)
                        self._agregar(sp, A["x"][madres] + self.rng.normal(0, 0.1, nac), A["y"][madres] + self.rng.normal(0, 0.1, nac))
            if A["inicial"] > 0 and len(A["x"]) == 0 and f"extinto_{sp}" not in self.hitos:
                self.hitos.add(f"extinto_{sp}")
                self._noticia("naturaleza", f"Ya nadie ha vuelto a ver {_articulo(nom)} {nom} en el territorio: desapareció de aquí.")
        self._cazar_mes()
        self._jaguar_y_oso_mes()
        self._peces_mes()

    def _agregar(self, sp, x, y):
        A = self.animales[sp]
        n = len(x)
        A["x"] = np.r_[A["x"], np.clip(x, 0, self.Lx - 1e-3)]
        A["y"] = np.r_[A["y"], np.clip(y, 0, self.Ly - 1e-3)]
        A["edad"] = np.r_[A["edad"], np.zeros(n, np.int32)]
        A["sexo"] = np.r_[A["sexo"], self.rng.integers(0, 2, size=n).astype(np.int8)]
        A["malas"] = np.r_[A["malas"], np.zeros(n, np.int16)]
        self.cont3[f"nacen_{sp}"] = self.cont3.get(f"nacen_{sp}", 0) + n

    def _quitar(self, sp, mask, causa):
        A = self.animales[sp]
        k = int(mask.sum())
        if not k:
            return
        for c in ("x", "y", "edad", "sexo", "malas"):
            A[c] = A[c][~mask]
        self.cont3[f"{causa}_{sp}"] = self.cont3.get(f"{causa}_{sp}", 0) + k

    def _cazar_mes(self):
        """Los hogares cerca del monte salen a cazar (más si tienen hambre): una presa a menos de ~1,5 km."""
        pres = [(sp, self.animales[sp]) for sp in PRESAS if len(self.animales[sp]["x"])]
        if not pres:
            return
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0:
                continue
            p = 0.025 + (0.12 if h.comida_ratio < 0.9 else 0)
            if self.rng.random() >= p:
                continue
            hx, hy = self._xy(h.casa)
            mejor = None
            for sp, A in pres:
                if not len(A["x"]):
                    continue
                d = np.hypot(A["x"] - hx, A["y"] - hy)
                k = int(np.argmin(d))
                if d[k] < 1.0 and (mejor is None or d[k] < mejor[2]):
                    mejor = (sp, k, d[k])
            if mejor is None or self.rng.random() >= 0.3:
                continue
            sp, k, _ = mejor
            m = np.zeros(len(self.animales[sp]["x"]), bool)
            m[k] = True
            self._quitar(sp, m, "cazado")
            carne = ESPECIES[sp][4]
            h.despensa["carne_monte"] = h.despensa.get("carne_monte", 0.0) + carne
            self.contador["prod_carne_monte"] = self.contador.get("prod_carne_monte", 0) + carne

    def _jaguar_y_oso_mes(self):
        J = self.animales.get("jaguar")
        if J is not None and len(J["x"]):
            pot = self.uso == 4
            if pot.any():
                pc = self._gruesa(pot.astype(np.float32))
                for k in range(len(J["x"])):
                    ci, cj = int(J["y"][k] / self.lado_km), int(J["x"][k] / self.lado_km)
                    ci, cj = min(ci, self.nyc - 1), min(cj, self.nxc - 1)
                    i0, i1, j0, j1 = max(0, ci - 4), ci + 5, max(0, cj - 4), cj + 5
                    if pc[i0:i1, j0:j1].max() < 0.1:
                        continue
                    presas = sum(int((np.hypot(self.animales[s]["x"] - J["x"][k], self.animales[s]["y"] - J["y"][k]) < 2).sum())
                                 for s in PRESAS)
                    if presas >= 4 or self.rng.random() >= 0.3:
                        continue
                    # la res del potrero más cercano
                    w = pot[i0 * self.fc:i1 * self.fc, j0 * self.fc:j1 * self.fc]
                    ii, jj = np.nonzero(w)
                    if not len(ii):
                        continue
                    q = int(self.rng.integers(0, len(ii)))
                    lid = int(self.lote_de[i0 * self.fc + ii[q], j0 * self.fc + jj[q]])
                    lt = self.lotes.get(lid)
                    h = self.hogares.get(lt.hogar) if lt else None
                    if not h or h.reses <= 0:
                        continue
                    h.reses -= 1
                    self.contador["ganado_depredado"] = self.contador.get("ganado_depredado", 0) + 1
                    v = self.p_ext["ganado"]
                    self._sumar("perdida_fauna", v)
                    a = self._asentamiento_cerca(h.casa, 3.0)
                    donde = f" cerca de {a['nombre']}" if a else ""
                    venganza = self.rng.random() < 0.45
                    if f"jaguar_ataque" not in self.hitos or venganza:
                        self.hitos.add("jaguar_ataque")
                        txt = f"Un jaguar mata una res de la familia {h.apellido}{donde}."
                        if venganza:
                            txt += " Los vaqueros lo persiguen y lo matan."
                        self._noticia("naturaleza", txt, *self._xy(h.casa))
                    h.historia.append((self.semana, "Un jaguar le mata una res." + (" Lo matan." if venganza else "")))
                    if venganza:
                        m = np.zeros(len(J["x"]), bool)
                        m[k] = True
                        self._quitar("jaguar", m, "matado")
                        break
        O = self.animales.get("oso_anteojos")
        if O is not None and len(O["x"]):
            for k in range(len(O["x"])):
                if self.rng.random() >= 0.15:
                    continue
                i = int(np.clip(O["y"][k] * 1000 / self.dx, 0, self.ny - 1))
                j = int(np.clip(O["x"][k] * 1000 / self.dx, 0, self.nx - 1))
                r = int(600 / self.dx)
                w = self.lote_de[max(0, i - r):i + r, max(0, j - r):j + r]
                ids = np.unique(w[w >= 0])
                for lid in ids[:1]:
                    lt = self.lotes.get(int(lid))
                    if lt and lt.estado == "cultivo" and lt.cultivo == "maiz":
                        lt.dano = min(1.0, getattr(lt, "dano", 0.0) + 0.3)
                        self._sumar("perdida_fauna", self._valor_lote(lt) * 0.3)
                        h = self.hogares.get(lt.hogar)
                        if h and self.rng.random() < 0.25:
                            m = np.zeros(len(O["x"]), bool)
                            m[k] = True
                            self._quitar("oso_anteojos", m, "matado")
                            self._noticia("naturaleza", f"Un oso de anteojos se come el maíz de la familia {h.apellido} y lo matan.", *self._xy(h.casa))
                            return

    def _peces_mes(self):
        # lavado de las minas de río: ensucia la celda gruesa de la mina y las vecinas
        if hasattr(self, "_sedimento_rios"):             # fase 6: baja por el cauce y suma la tierra de la cuenca pelada
            sed = self._sedimento_rios()
        else:
            sed = np.zeros((self.nyc, self.nxc))
            for y in getattr(self, "yacimientos", []):
                if y["tipo"] in ("oro", "arena") and y["mineros"] > 0:
                    ci, cj = y["i"] // self.fc, y["j"] // self.fc
                    sed[max(0, ci - 3):ci + 4, max(0, cj - 3):cj + 4] += 0.15 * y["mineros"]
        self.sedimento_c = np.clip(0.8 * getattr(self, "sedimento_c", sed) + 0.2 * np.clip(sed, 0, 1), 0, 1)
        if self.sedimento_c.max() > 0.4 and "rio_turbio" not in self.hitos:
            self.hitos.add("rio_turbio")
            ci, cj = np.unravel_index(int(np.argmax(self.sedimento_c)), self.sedimento_c.shape)
            self._noticia("naturaleza", "La quebrada baja turbia por el lavado de las minas: los pescadores dicen que ya no pica.", *self._cxy(ci * self.nxc + cj))
        K = self._K_peces()
        N = self.peces
        N += 0.8 / 12 * N * (1 - N / np.maximum(K, 1e-6))
        N = np.where(K > 0, np.clip(N, 0.02 * K, None), 0)
        N = np.minimum(N, K * 1.05)
        pescado = float(getattr(self, "pesca_of_mes", 0.0))     # lo de los pescadores de oficio (se suma cada semana)
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0 or getattr(h, "pescador", False):
                continue
            if self.dist_agua.flat[h.casa] > 600 or self.rng.random() >= (0.3 + (0.4 if h.comida_ratio < 0.9 else 0)):
                continue
            i, j = divmod(h.casa, self.nx)
            ci, cj = i // self.fc, j // self.fc
            i0, i1, j0, j1 = max(0, ci - 2), ci + 3, max(0, cj - 2), cj + 3
            w = N[i0:i1, j0:j1]
            if w.max() <= 0:
                continue
            a, b = np.unravel_index(int(np.argmax(w)), w.shape)
            cap = min(w[a, b] * 0.04, 30.0)
            N[i0 + a, j0 + b] -= cap
            h.despensa["pescado"] = h.despensa.get("pescado", 0.0) + cap
            pescado += cap
        self.peces = N
        self.contador["prod_pescado"] = self.contador.get("prod_pescado", 0) + pescado
        self.cont3["pesca_mes"] = pescado
        tot = float(N.sum())
        if self.pesca_inicial is None and tot > 0:
            self.pesca_inicial = tot
        if self.pesca_inicial and tot < 0.3 * self.pesca_inicial and "escasea_pescado" not in self.hitos:
            self.hitos.add("escasea_pescado")
            self._noticia("naturaleza", "Escasea el pescado: en los ríos del territorio queda menos de la tercera parte del que había.")

    # ------------------------------------------------------------------ series y vistas
    def _series_fase3(self):
        out = []

        def s(id_, nombre, unidad, definicion):
            out.append({"id": id_, "nombre": nombre, "unidad": unidad, "grupo": "Naturaleza", "definicion": definicion,
                        "frecuencia": "semanal"})
        for sp, v in ESPECIES.items():
            s(f"fauna_{sp}", f"Población: {v[0]}", "individuos" if v[7] == 1 else "tropas",
              f"Individuos vivos de {v[0]} en el territorio (cada uno con posición, edad y sexo).")
        s("cazados", "Animales cazados", "animales/mes", "Animales de monte cazados para comer en el mes.")
        s("fauna_matados", "Animales matados por conflicto", "animales/mes", "Jaguares y osos que matan por atacar reses o cultivos.")
        s("ganado_depredado", "Reses que mata el jaguar", "reses/semana", "Ganado muerto por jaguares.")
        s("pesca_kg", "Pesca", "kg/mes", "Pescado que sacan los hogares de ríos y lagos en el mes.")
        for nom, _, _ in PECES:
            s(f"peces_{nom}", f"Biomasa de {nom}", "kg", f"Kilos de {nom} en los ríos del territorio (según la temperatura del agua).")
        s("peces_total", "Biomasa de peces", "kg", "Kilos de pescado en los ríos y lagos del territorio.")
        s("ha_reserva", "Reserva forestal", "ha", "Hectáreas declaradas reserva forestal por el municipio (no se pueden tumbar).")
        s("sedimento_rios", "Ríos turbios por minería", "0-1", "Turbidez media de los tramos con lavado minero (máximo del territorio).")
        return out

    def _registrar_fase3(self, put):
        if not hasattr(self, "animales"):
            return
        C3 = self.cont3
        for sp, A in self.animales.items():
            put(f"fauna_{sp}", len(A["x"]))
        put("cazados", sum(v for k, v in C3.items() if k.startswith("cazado_")))
        put("fauna_matados", sum(v for k, v in C3.items() if k.startswith("matado_")))
        put("ganado_depredado", self.contador.get("ganado_depredado", 0))
        put("pesca_kg", C3.get("pesca_mes", 0))
        tot = 0.0
        for nom, t0, t1 in PECES:
            share = np.where((self.T_c >= t0) & (self.T_c < t1), 1.0, 0.0)
            if nom in ("bocachico", "bagre"):
                share = share * (0.6 if nom == "bocachico" else 0.4)
            elif nom == "capitán":
                share = np.where(self.T_c < 15, 0.5, share)
            elif nom == "trucha":
                share = share * 0.5
            v = float((self.peces * share).sum())
            put(f"peces_{nom}", v)
        put("peces_total", float(self.peces.sum()))
        put("sedimento_rios", float(getattr(self, "sedimento_c", np.zeros(1)).max()))
        if self.semana % 4 == 0 or not hasattr(self, "_ha_res"):
            self._ha_res = float((self.lote_de == -2).sum()) * self.dx * self.dx / 10000
        put("ha_reserva", self._ha_res)
        self.cont3 = {}

    def vista_fase3(self):
        if not hasattr(self, "animales"):
            return {"animales": [], "colores": COLORES, "nombres": {}}
        an = []
        for k, (sp, A) in enumerate(self.animales.items()):
            for x, y in zip(A["x"], A["y"]):
                an.append([round(float(x), 3), round(float(y), 3), sp])
        return {"animales": an, "colores": COLORES, "nombres": {sp: v[0] for sp, v in ESPECIES.items()}}

    def fauna_cerca(self, x, y, km=0.6):
        if not hasattr(self, "animales"):
            return {}, {}
        out = {}
        for sp, A in self.animales.items():
            n = int((np.hypot(A["x"] - x, A["y"] - y) < km).sum())
            if n:
                out[ESPECIES[sp][0]] = n
        ci, cj = min(int(y / self.lado_km), self.nyc - 1), min(int(x / self.lado_km), self.nxc - 1)
        pec = {}
        if self.peces[ci, cj] > 0:
            T = float(self.T_c[ci, cj])
            pec = {nom: round(float(self.peces[ci, cj]) * (0.6 if nom == "bocachico" else 0.4 if nom == "bagre" else 0.5), 1)
                   for nom, t0, t1 in PECES if t0 <= T < t1}
        return out, pec


# ---------------------------------------------------------------------- modo vivo: la semana de cada persona
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
TAREA_TXT = {"tumbar": "tumbando monte", "sembrar": "sembrando", "desyerbar": "desyerbando", "cosechar": "cosechando",
             "arrear": "arreando el ganado", "minar": "en la mina", "arriar": "arriando la recua", "jornalear": "de jornalero",
             "pescar": "pescando", "lavar": "lavando ropa en el río", "cazar": "de cacería", "escuela": "en la escuela",
             "jugar": "jugando", "casa": "en la casa", "mercado": "en el mercado", "cargar": "cargando la cosecha"}


def _agenda_vivo(self, x, y, r_km=1.2, max_n=260):
    """Qué hace cada persona que vive o trabaja cerca de (x, y) en cada día de esta semana, según el estado de la
    partida: el lote de su hogar (tumbar, sembrar, desyerbar, cosechar, arrear), la mina, la arriería, el jornal, la
    pesca, la escuela o el mercado del domingo. Repetible: sale de la semilla, la semana y la persona."""
    sem = self.semana
    out = []
    woy = sem % SEM
    mes = woy * 12 // SEM
    escuelas = [s for s in getattr(self, "servicios", []) if s["tipo"] == "escuela"]
    for h in self.hogares.values():
        if not h.vivo or h.casa < 0:
            continue
        hx, hy = self.pos_casa(h)[:2] if hasattr(self, "planes") else self._xy(h.casa)
        if math.hypot(hx - x, hy - y) > r_km + 1.5:
            continue
        rg = np.random.default_rng((self.semilla * 1000003 + h.id * 7919 + sem) % (2 ** 32))
        lotes = [self.lotes[l] for l in h.lotes if l in self.lotes]

        def sitio_de(lt):
            c = int(lt.celdas[int(rg.integers(0, len(lt.celdas)))])
            return list(self._xy(c))
        # el oficio del día para los adultos, según lo que pide la finca
        trabajos = []
        for lt in lotes:
            if lt.estado == "tumbando":
                trabajos.append(("tumbar", lt))
            elif lt.estado == "cultivo":
                cerca = 0 <= lt.prox_cosecha - sem <= 2
                trabajos.append(("cosechar" if cerca else "desyerbar", lt))
            elif lt.estado == "esperando":
                trabajos.append(("sembrar", lt))
            elif lt.estado == "potrero":
                trabajos.append(("arrear", lt))
        a_m = self.mercados[h.mercado] if h.mercado < len(self.mercados) else self.mercados[0]
        mx, my = (a_m["j"] + 0.5) * self.dx / 1000, (a_m["i"] + 0.5) * self.dx / 1000
        pz = self.plaza_de(mx, my) if hasattr(self, "planes") else None
        if pz:                                          # el mercado es en la plaza del pueblo
            mx, my = pz
        cerca_rio = self.dist_agua.flat[h.casa] < 600
        rio_xy = None
        if cerca_rio:
            i, j = divmod(h.casa, self.nx)
            r = int(600 / self.dx)
            w = self.agua[max(0, i - r):i + r, max(0, j - r):j + r]
            ii, jj = np.nonzero(w)
            if len(ii):
                k = int(np.argmin((ii + max(0, i - r) - i) ** 2 + (jj + max(0, j - r) - j) ** 2))
                rio_xy = [(max(0, j - r) + jj[k] + 0.5) * self.dx / 1000, (max(0, i - r) + ii[k] + 0.5) * self.dx / 1000]
        for p in h.miembros:
            if not self.p_vivo[p] or self.p_preso[p] > sem:
                continue
            e = self.edad(p)
            if e < 3:
                continue
            dias = []
            for d in range(7):
                t, sitio = "casa", [hx, hy]
                if d == 6:
                    if e >= 6 and rg.random() < 0.75:
                        t, sitio = "mercado", [mx + rg.normal(0, 0.03), my + rg.normal(0, 0.03)]
                elif self.p_herido[p] > 0 or e >= 68:
                    t = "casa"
                elif e < 15:
                    esc = min(escuelas, key=lambda s: (s["i"] - h.casa // self.nx) ** 2 + (s["j"] - h.casa % self.nx) ** 2) if escuelas else None
                    if esc and e >= 6 and d < 5 and math.hypot(esc["i"] - h.casa // self.nx, esc["j"] - h.casa % self.nx) * self.dx < 2500:
                        t, sitio = "escuela", [(esc["j"] + 0.5) * self.dx / 1000 + rg.normal(0, 0.01), (esc["i"] + 0.5) * self.dx / 1000 + rg.normal(0, 0.01)]
                    elif e >= 10 and trabajos and rg.random() < 0.5:
                        t, lt = trabajos[int(rg.integers(0, len(trabajos)))]
                        sitio = sitio_de(lt)
                    else:
                        t, sitio = "jugar", [hx + rg.normal(0, 0.02), hy + rg.normal(0, 0.02)]
                else:
                    hombre = self.p_sexo[p] == 0
                    u = rg.random()
                    if getattr(h, "minero", None) is not None and hombre and u < 0.8:
                        y_ = self.yacimientos[h.minero]
                        t, sitio = "minar", [(y_["j"] + 0.5) * self.dx / 1000 + rg.normal(0, 0.015), (y_["i"] + 0.5) * self.dx / 1000 + rg.normal(0, 0.015)]
                    elif h.arriero and hombre and d in (1, 4):
                        t, sitio = "arriar", [mx, my]
                    elif rio_xy and ((not hombre and d == 2) or (hombre and d == 5 and u < 0.5)):
                        t, sitio = ("lavar" if not hombre else "pescar"), [rio_xy[0] + rg.normal(0, 0.01), rio_xy[1] + rg.normal(0, 0.01)]
                    elif trabajos and (hombre or u < 0.55):
                        t, lt = trabajos[int(rg.integers(0, len(trabajos)))]
                        sitio = sitio_de(lt)
                    elif not lotes and hombre:
                        otro = next((o for o in self.hogares.values() if o.vivo and o.lotes and o.id != h.id
                                     and o.mercado == h.mercado), None)
                        if otro:
                            lt = self.lotes.get(otro.lotes[0])
                            if lt:
                                t, sitio = "jornalear", sitio_de(lt)
                    elif hombre and u < 0.1:
                        t, sitio = "cazar", [hx + rg.normal(0, 0.4), hy + rg.normal(0, 0.4)]
                dias.append([t, round(float(sitio[0]), 4), round(float(sitio[1]), 4)])
            cerca = math.hypot(hx - x, hy - y) <= r_km or any(math.hypot(d_[1] - x, d_[2] - y) <= r_km for d_ in dias)
            if not cerca:
                continue
            out.append({"id": p, "nombre": self.p_nombre[p], "edad": round(e), "sexo": int(self.p_sexo[p]), "hogar": h.id,
                        "casa": [round(hx, 4), round(hy, 4)], "dias": dias, "mulas": h.mulas if h.arriero else 0,
                        "rico": bool(h.dinero > 80)})
    if len(out) > max_n:
        out.sort(key=lambda o: math.hypot(o["casa"][0] - x, o["casa"][1] - y))
        out = out[:max_n]
    # reses de los potreros cerca (para pastar)
    reses = []
    for h in self.hogares.values():
        if not h.vivo or not h.reses:
            continue
        pots = [self.lotes[l] for l in h.lotes if l in self.lotes and self.lotes[l].estado == "potrero"]
        if not pots:
            continue
        rg = np.random.default_rng((self.semilla * 31 + h.id * 131 + sem // 4) % (2 ** 32))
        for q in range(min(h.reses, 25)):
            lt = pots[q % len(pots)]
            c = int(lt.celdas[int(rg.integers(0, len(lt.celdas)))])
            cx, cy = self._xy(c)
            if math.hypot(cx - x, cy - y) <= r_km:
                reses.append([round(cx, 4), round(cy, 4)])
    return {"semana": sem, "anio": sem // SEM, "mes": mes, "personas": out, "reses": reses[:400], "tareas": TAREA_TXT}


Fase3.agenda_vivo = _agenda_vivo
