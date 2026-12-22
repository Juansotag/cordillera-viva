"""
Fase 9 del simulador de territorio: mirar por dentro.

- La tabla de las familias (riqueza, deudas, producción, propiedades) y dónde están en el mapa.
- Fichas de los edificios y las obras: la escuela con sus alumnos, el puesto de salud o el hospital con sus enfermos, la
  cárcel con sus presos, la policía, la alcaldía, cada banco con sus préstamos y sus ahorradores, las minas con sus
  mineros, los puertos, los muelles y los embarcaderos.
- La ficha de un hogar con su plata, su cuenta, su deuda, lo que produce y la forma de sus lotes (para verlos en el mapa).

Nada de esto cambia la simulación: solo la lee.
"""
from __future__ import annotations

import math

import territorio2 as T2
from territorio2 import SEM
from territorio4 import NOMBRE_MEDIO, medio_de

R_ESCUELA_KM, R_SALUD_KM, R_POLICIA_KM = 2.5, 3.5, 3.0      # los mismos alcances de _servicios_cerca
SALUD_ENFERMO = 0.45                                         # salud por debajo de esto: enfermo


class Fase9:
    # ------------------------------------------------------------------ ayudas
    def _persona_fila(self, p):
        h = self.hogares.get(self.p_hogar[p])
        return {"id": int(p), "nombre": self.p_nombre[p], "edad": round(self.edad(p), 1),
                "hogar": h.id if h else None, "familia": f"Familia {h.apellido}" if h else None}

    def _acreedor_txt(self, a):
        if a is None:
            return None
        a = str(a)
        if a == "x":
            return "un prestamista de afuera"
        if a.startswith("b"):
            b = next((b for b in self.bancos if str(b["id"]) == a[1:]), None)
            return b["nombre"] if b else "un banco que cerró"
        if a.startswith("h"):
            o = self.hogares.get(int(a[1:]))
            return f"la familia {o.apellido}" if o else "un vecino"
        return a

    def _banco_nombre(self, bid):
        if bid is None:
            return None
        b = next((b for b in getattr(self, "bancos", []) if b["id"] == bid), None)
        return b["nombre"] if b else None

    def _ha_hogar(self, h):
        return sum(self.lotes[l].ha for l in h.lotes if l in self.lotes)

    def _casa_xy(self, h):
        if h.casa < 0:
            return None, None
        if hasattr(self, "pos_casa"):
            x, y, _ = self.pos_casa(h)
            return round(x, 4), round(y, 4)
        x, y = self._xy(h.casa)
        return round(x, 4), round(y, 4)

    def _mas_cercano(self, tipos, i, j):
        """El servicio de esos tipos más cercano a la celda (i, j) y su distancia en km."""
        mejor = None
        for s in getattr(self, "servicios", []):
            if s["tipo"] in tipos:
                d = math.hypot(s["i"] - i, s["j"] - j) * self.dx / 1000
                if mejor is None or d < mejor[1]:
                    mejor = (s, d)
        return mejor

    # ------------------------------------------------------------------ tabla de familias
    def familias(self):
        """Una fila por hogar vivo, con lo que tiene, lo que debe y lo que produce."""
        de = self._pertenencia() if hasattr(self, "_pertenencia") else {}
        nom = {a["id"]: a["nombre"] for a in self.asentamientos}
        out = []
        for h in self.hogares.values():
            if not h.vivo:
                continue
            ha = self._ha_hogar(h)
            x, y = self._casa_xy(h)
            vivos = [p for p in h.miembros if self.p_vivo[p]]
            out.append({
                "id": h.id, "familia": h.apellido, "pueblo": nom.get(de.get(h.id, -1), "disperso"),
                "personas": len(vivos), "medio": NOMBRE_MEDIO[medio_de(h, ha, self)],
                "dinero": round(float(h.dinero), 1), "ahorro": round(float(getattr(h, "ahorro", 0.0)), 1),
                "deuda": round(float(getattr(h, "deuda", 0.0)), 1),
                "riqueza": round(float(h.dinero) + float(getattr(h, "ahorro", 0.0)) - float(getattr(h, "deuda", 0.0))
                                 + h.reses * float(self.p_ext.get("ganado", 0.0)) * 0.5, 1),
                "ingreso": round(float(h.ingreso_sem), 2),
                "carga_t": round((getattr(h, "carga_m", 0.0) + getattr(h, "carga_g", 0.0)) * SEM / 1000, 2),
                "ha": round(ha, 2), "lotes": len(h.lotes), "reses": int(h.reses), "mulas": int(h.mulas),
                "presta": bool(getattr(h, "presta", False)), "mora": int(getattr(h, "mora", 0) or 0),
                "x": x, "y": y})
        return out

    def lotes_forma(self, h):
        """Celdas (km) de los lotes del hogar, para pintarlos en el mapa: [[x, y, estado], ...] y el lado de la celda."""
        out = []
        for l in h.lotes:
            lt = self.lotes.get(l)
            if not lt:
                continue
            paso = max(1, len(lt.celdas) // 400)        # un lote muy grande se manda salteado
            for c in lt.celdas[::paso]:
                i, j = divmod(int(c), self.nx)
                out.append([round((j + 0.5) * self.dx / 1000, 4), round((i + 0.5) * self.dx / 1000, 4), lt.estado])
        return out

    def hogar_extra(self, h):
        """Lo que la ficha del hogar agrega: plata, cuenta, deuda, producción y la forma de los lotes."""
        ha = self._ha_hogar(h)
        presta = bool(getattr(h, "presta", False))
        deudores = []
        if presta:
            tag = f"h{h.id}"
            deudores = [{"id": o.id, "nombre": f"Familia {o.apellido}", "deuda": round(o.deuda, 1)}
                        for o in self.hogares.values() if o.vivo and getattr(o, "acreedor", None) == tag and o.deuda > 0.5]
        return {"medio": NOMBRE_MEDIO[medio_de(h, ha, self)], "ahorro": round(float(getattr(h, "ahorro", 0.0)), 1),
                "banco": self._banco_nombre(getattr(h, "banco", None)),
                "deuda": round(float(getattr(h, "deuda", 0.0)), 1),
                "acreedor": self._acreedor_txt(getattr(h, "acreedor", None)) if getattr(h, "deuda", 0.0) > 0.5 else None,
                "tasa_mes": round(100 * float(getattr(h, "tasa", 0.0)), 2) if getattr(h, "deuda", 0.0) > 0.5 else None,
                "mora": int(getattr(h, "mora", 0) or 0),
                "presta": presta, "tasa_presta": round(100 * float(getattr(h, "tasa_presta", 0.0) or 0.0), 2) if presta else None,
                "deudores": deudores, "ingreso": round(float(h.ingreso_sem), 2),
                "carga_t": round((getattr(h, "carga_m", 0.0) + getattr(h, "carga_g", 0.0)) * SEM / 1000, 2),
                "ha": round(ha, 2), "pescador": bool(getattr(h, "pescador", False)), "boga": bool(getattr(h, "boga", False)),
                "gallinas": int(getattr(h, "gallinas", 0) or 0), "cerdos": int(getattr(h, "cerdos", 0) or 0),
                "celdas_lotes": self.lotes_forma(h), "dx_km": self.dx / 1000}

    # ------------------------------------------------------------------ fichas de edificios y obras
    def ficha_extra(self, tipo, ident):
        if tipo == "servicio":
            return self._ficha_servicio(str(ident))
        if tipo == "banco":
            return self._ficha_banco(int(ident))
        if tipo == "obra":
            return self._ficha_obra(str(ident))
        return None

    def _ficha_servicio(self, ident):
        # ident: "tipo:asentamiento" (como los dibuja la vista 3D) o el índice en self.servicios
        if ":" in ident:
            t, a = ident.split(":", 1)
            cand = [s for s in self.servicios if str(s.get("asent")) == a and (s["tipo"] == t or T2.SERVICIOS.get(s["tipo"]) and t == s["tipo"])]
            if not cand and t in ("policia", "salud"):
                grupo = {"policia": ("estacion_policia", "inspeccion"), "salud": ("hospital", "puesto_salud")}[t]
                cand = [s for s in self.servicios if str(s.get("asent")) == a and s["tipo"] in grupo]
            s = cand[0] if cand else None
        else:
            k = int(ident)
            s = self.servicios[k] if 0 <= k < len(self.servicios) else None
        if s is None:
            return None
        t = s["tipo"]
        a = next((x for x in self.asentamientos if x["id"] == s.get("asent")), None)
        nombre = T2.SERVICIOS[t][0]
        out = {"tipo": "servicio", "servicio": t, "nombre": f"{nombre[0].upper()}{nombre[1:]}" + (f" de {a['nombre']}" if a else ""),
               "x": (s["j"] + 0.5) * self.dx / 1000, "y": (s["i"] + 0.5) * self.dx / 1000,
               "abierto_semana": s.get("semana"), "costo_anual": T2.SERVICIOS[t][2]}
        si, sj = s["i"], s["j"]
        if t == "escuela":
            alumnos = []
            for h in self.hogares.values():
                if not h.vivo or h.casa < 0:
                    continue
                hi, hj = divmod(h.casa, self.nx)
                m = self._mas_cercano(("escuela",), hi, hj)
                if not m or m[0] is not s or m[1] > R_ESCUELA_KM:
                    continue
                for p in h.miembros:
                    if self.p_vivo[p] and 6 <= self.edad(p) < 15 and self.p_preso[p] <= self.semana:
                        alumnos.append(self._persona_fila(p))
            alumnos.sort(key=lambda r: r["edad"])
            out.update({"alumnos": alumnos, "n_alumnos": len(alumnos),
                        "nota": f"Estudian los niños de 6 a 14 años que viven a menos de {R_ESCUELA_KM:g} km y no tienen otra escuela más cerca."})
        elif t in ("puesto_salud", "hospital"):
            enfermos, cubre = [], 0
            for h in self.hogares.values():
                if not h.vivo or h.casa < 0:
                    continue
                hi, hj = divmod(h.casa, self.nx)
                m = self._mas_cercano(("puesto_salud", "hospital"), hi, hj)
                if not m or m[0] is not s or m[1] > R_SALUD_KM:
                    continue
                cubre += 1
                for p in h.miembros:
                    if self.p_vivo[p] and (self.p_salud[p] < SALUD_ENFERMO or self.p_herido[p] > 0):
                        r = self._persona_fila(p)
                        r["salud"] = round(float(self.p_salud[p]), 2)
                        r["herido"] = bool(self.p_herido[p] > 0)
                        enfermos.append(r)
            enfermos.sort(key=lambda r: r["salud"])
            epi = [ep["enfermedad"] for aid, ep in getattr(self, "epidemias", {}).items()]
            out.update({"enfermos": enfermos, "n_enfermos": len(enfermos), "hogares_cubiertos": cubre, "epidemias": epi,
                        "nota": f"Atiende a las familias a menos de {R_SALUD_KM:g} km que no tienen otro puesto más cerca. "
                                f"Enfermo: salud por debajo de {SALUD_ENFERMO:g} o herido. "
                                + ("El hospital baja el riesgo de enfermar un 40 %." if t == "hospital" else "El puesto baja el riesgo de enfermar un 25 %.")})
        elif t == "carcel":
            presos = []
            for p in range(len(self.p_nombre)):
                if self.p_vivo[p] and self.p_preso[p] > self.semana:
                    r = self._persona_fila(p)
                    r["sale_semana"] = int(self.p_preso[p])
                    h = self.hogares.get(self.p_hogar[p])
                    motivo = None
                    if h:
                        for sem, txt in reversed(h.historia):
                            if txt.startswith(self.p_nombre[p]) and "cárcel por" in txt:
                                motivo = txt.split("cárcel por", 1)[1].strip(" .")
                                break
                    r["motivo"] = motivo
                    presos.append(r)
            out.update({"presos": presos, "n_presos": len(presos),
                        "nota": "Aquí van todos los que la policía captura en el territorio (es la única cárcel)."})
        elif t in ("estacion_policia", "inspeccion"):
            cubre, presos = 0, []
            for h in self.hogares.values():
                if not h.vivo or h.casa < 0:
                    continue
                hi, hj = divmod(h.casa, self.nx)
                m = self._mas_cercano(("estacion_policia", "inspeccion"), hi, hj)
                if not m or m[0] is not s or m[1] > R_POLICIA_KM:
                    continue
                cubre += 1
                for p in h.miembros:
                    if self.p_vivo[p] and self.p_preso[p] > self.semana:
                        presos.append(self._persona_fila(p))
            delitos = {k[len("delito_"):]: int(v[-1]) for k, v in self.series.items()      # el último mes, en todo el territorio
                       if k.startswith("delito_") and v and v[-1]}
            out.update({"hogares_cubiertos": cubre, "presos": presos, "n_presos": len(presos), "delitos": delitos,
                        "nota": f"Cuida a las familias a menos de {R_POLICIA_KM:g} km: el robo baja un 40 % y más de la mitad "
                                "de los delitos terminan con el autor capturado."})
        elif t == "alcaldia":
            M = self.municipio or {}
            out.update({"municipio": M.get("nombre"), "tesoro": round(float(M.get("tesoro", 0.0)), 1),
                        "recaudo_anio": round(float(M.get("recaudo_anio", 0.0)), 1),
                        "costo_anual_servicios": round(float(M.get("costo_anual", 0.0)), 1),
                        "deuda": round(float(M.get("deuda", 0.0)), 1), "acreedor": self._acreedor_txt(M.get("acreedor")),
                        "servicios": [T2.SERVICIOS[x["tipo"]][0] for x in self.servicios]})
        return out

    def _ficha_banco(self, bid):
        b = next((b for b in getattr(self, "bancos", []) if b["id"] == bid), None)
        if b is None:
            return None
        tag = f"b{bid}"
        L, D = self._cartera(b), self._depositos(b)
        prestamos = sorted([{"id": h.id, "nombre": f"Familia {h.apellido}", "deuda": round(h.deuda, 1),
                             "tasa_mes": round(100 * float(getattr(h, "tasa", 0.0)), 2), "mora": int(getattr(h, "mora", 0) or 0)}
                            for h in self.hogares.values() if h.vivo and getattr(h, "acreedor", None) == tag and h.deuda > 0.5],
                           key=lambda r: -r["deuda"])
        M = self.municipio or {}
        if M.get("acreedor") == tag and M.get("deuda", 0) > 0.5:
            prestamos.insert(0, {"id": None, "nombre": f"Municipio de {M.get('nombre', '')}", "deuda": round(M["deuda"], 1),
                                 "tasa_mes": None, "mora": 0})
        ahorradores = sorted([{"id": h.id, "nombre": f"Familia {h.apellido}", "ahorro": round(h.ahorro, 1)}
                              for h in self.hogares.values() if h.vivo and getattr(h, "banco", None) == bid and getattr(h, "ahorro", 0) > 0.5],
                             key=lambda r: -r["ahorro"])
        dueno = self.hogares.get(b.get("dueno")) if b.get("dueno") is not None else None
        a = next((x for x in self.asentamientos if x["id"] == b.get("asent")), None)
        return {"tipo": "banco", "id": bid, "nombre": b["nombre"], "clase": "caja del Estado" if b["tipo"] == "estado" else "banco privado",
                "pueblo": a["nombre"] if a else None, "abierto_semana": b.get("semana"),
                "dueno": {"id": dueno.id, "nombre": f"Familia {dueno.apellido}"} if dueno else None,
                "depositos": round(D, 1), "prestamos_total": round(L, 1), "reservas": round(b["R"], 1),
                "afuera": round(float(b.get("X", 0.0)), 1), "capital": round(self._capital(b, L, D), 1),
                "tasa_prestamo": round(100 * b["i_l"], 1), "tasa_deposito": round(100 * b["i_d"], 1),
                "prestamos": prestamos, "ahorradores": ahorradores,
                "intervenida_hasta": b.get("intervenida_hasta") if b.get("intervenida_hasta", -1) > self.semana else None,
                "rescates": len(b.get("rescates", [])), "rescatado_total": round(float(b.get("rescatado_total", 0.0)), 1),
                "x": (b["j"] + 0.5) * self.dx / 1000, "y": (b["i"] + 0.5) * self.dx / 1000}

    def _ficha_obra(self, ref):
        from territorio7 import NAV_NOMBRE
        if ref.startswith("mina"):
            y = next((y for y in getattr(self, "yacimientos", []) if str(y["id"]) == ref[4:]), None)
            if y is None:
                return None
            k = self.yacimientos.index(y)
            mineros = [{"id": h.id, "nombre": f"Familia {h.apellido}"} for h in self.hogares.values()
                       if h.vivo and getattr(h, "minero", None) == k]
            s = getattr(self, "senderos_o", {}).get(ref)
            return {"tipo": "obra", "obra": "mina", "nombre": f"Mina de {T2.MINERALES[y['tipo']][2]}", "mineral": y["tipo"],
                    "abierta": bool(y.get("abierto")), "mineros": mineros, "ley": round(float(y.get("ley", 0.0)), 3),
                    "reserva": round(float(y.get("reserva", 0.0)), 1), "extraido": round(float(y.get("extraido", 0.0)), 1),
                    "costo_puerta": round(float(self._cpuerta(int(y["i"]) * self.nx + int(y["j"]))), 4),
                    "sendero_km": round(float(s["kmeq"]) / 0.8, 2) if s and s.get("kmeq") else None,
                    "x": (y["j"] + 0.5) * self.dx / 1000, "y": (y["i"] + 0.5) * self.dx / 1000}
        if ref == "muelle0" and getattr(self, "muelle", None):
            m = self.muelle
            return {"tipo": "obra", "obra": "muelle", "nombre": m.get("nombre") or "Muelle", "estado": "abierto",
                    "quien": "el municipio", "navegacion": "vapor", "abierto_semana": m.get("semana"),
                    "familias_aportaron": None, "x": m["x"], "y": m["y"]}
        if ref.startswith("agua"):
            k = int(ref[4:])
            n = self.nodos_agua[k] if 0 <= k < len(getattr(self, "nodos_agua", [])) else None
            if n is None:
                return None
            emb = n.get("tipo") == "embarcadero"
            s_ = n.get("sitio")
            return {"tipo": "obra", "obra": n.get("tipo"), "nombre": "Embarcadero" if emb else "Muelle",
                    "estado": n.get("estado"), "quien": "los vecinos, en convite" if emb else "el municipio",
                    "navegacion": NAV_NOMBRE.get(n.get("clase", 2), ""), "abierto_semana": n.get("semana"),
                    "familias_aportaron": len(n.get("aporta", []) or []),
                    "x": (s_[1] + 0.5) * self.dx / 1000 if s_ else None, "y": (s_[0] + 0.5) * self.dx / 1000 if s_ else None}
        if ref.startswith("puerta"):
            q = int(ref[6:])
            p = self.puertas[q] if 0 <= q < len(self.puertas) else None
            if p is None:
                return None
            ct = round(float(getattr(self, "_carga_puerta", {}).get(q, 0.0)), 1)
            NOM = {"puerto_mar": "Puerto marítimo", "puerto_rio": "Puerto fluvial", "parada": "Parada de mulas",
                   "terminal": "Terminal terrestre", "estacion": "Estación de tren"}
            return {"tipo": "obra", "obra": p.get("tipo"), "nombre": p["nombre"], "clase": NOM.get(p.get("tipo"), p.get("tipo")),
                    "carga_t": ct, "x": p["x"], "y": p["y"],
                    "nota": "Por aquí entra y sale todo lo que se compra y se vende afuera; también entran las familias que llegan."}
        return None
