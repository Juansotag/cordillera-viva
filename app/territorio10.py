"""
Fase 10 del simulador de territorio: la sociedad.

Cada persona guarda su escolaridad (grados aprobados), su título (normalista, enfermería, médico...), si tiene
antecedentes judiciales, qué tan religiosa es, su puesto y si está embarazada. Sobre eso:

- Puestos con sueldo fijo por un año (se fija cada enero según el jornal del año anterior): profesores y directores,
  médicos y enfermeros, capitán y policías, alcalde y funcionarios, cajeros de los bancos y curas. Se contrata primero a
  alguien del territorio que cumpla los requisitos (bachiller para todo contrato; título para profesores y enfermeros; sin
  antecedentes para la policía) y al que el sueldo le convenga; si no hay nadie, para los puestos que lo permiten llega
  alguien de afuera con su familia. Médicos, capitanes y curas siempre vienen de afuera.
- La escuela enseña: grados 1 a 11, cursos por grado (o multigrado si hay menos de 12 niños), un profesor por curso de
  hasta 30, un director por sede; repitencia baja que sube con el hambre, la mala salud y los cursos sin profesor; el
  título de bachiller. Cada familia decide si manda a los niños (casi siempre sí). Sedes que se amplían o se duplican.
- Salud con médico y enfermeros; policía con capitán por 4 años y agentes según los delitos; iglesia con cura, diezmo y
  pastoral social.
- Gobierno: partidos que nacen según la gente, elecciones cada 4 años, alcalde y concejo (3 más uno por cada 100 adultos,
  hasta 21), voto por interés económico, presupuesto, funcionarios, préstamos y moción de censura con 3/4 del concejo.
- Bancos con accionistas (las familias prestamistas) y cajeros; tiendas que compran afuera y venden con un margen que
  depende de la oferta y la demanda, con ayudantes de la familia.
- Demografía: hijos adultos que se van solos, padres viejos que se van a vivir con el hijo de más plata y reparten lo
  suyo por partes iguales, casas vacías que se venden.
"""
from __future__ import annotations

import math

import numpy as np

import territorio2 as T2
from territorio2 import SEM, _miles

# ---------------------------------------------------------------------- parámetros
JORNALES_MES = 24.0             # jornales de un mes de trabajo: el sueldo de referencia es 24 jornales
SUELDO_X = {                    # sueldo mensual de cada puesto, en sueldos de referencia (fijo todo el año)
    "profesor": 1.8, "director": 2.5, "medico": 4.0, "enfermero": 1.4, "capitan": 2.5, "policia": 1.2,
    "alcalde": 3.0, "funcionario": 1.2, "cajero": 1.4, "cura": 1.2}
NOMBRE_PUESTO = {"profesor": "profesor", "director": "director de escuela", "medico": "médico", "enfermero": "enfermero",
                 "capitan": "capitán de policía", "policia": "policía", "alcalde": "alcalde", "funcionario": "funcionario de la alcaldía",
                 "cajero": "cajero", "cura": "cura párroco"}
SOLO_AFUERA = {"medico", "capitan", "cura"}                   # no se forman aquí
AFUERA_OK = {"profesor", "director", "medico", "capitan", "cura", "cajero"}
TITULO = {"profesor": "normalista", "director": "normalista", "enfermero": "enfermería", "medico": "médico", "cura": "sacerdote"}
FORMACION_SEM = {"normalista": 104, "enfermería": 78}        # dos años y año y medio
PRIORIDAD = ["medico", "capitan", "director", "profesor", "cura", "enfermero", "policia", "cajero", "funcionario"]
GRADOS = 11
CURSO_MIN, CURSO_MAX, AULAS_INI, AULAS_MAX = 12, 30, 3, 9
R_ESCUELA_KM, R_SALUD_KM, R_POLICIA_KM, R_TRABAJO_KM = 3.0, 3.5, 3.0, 8.0
CAPITAN_SEM = 4 * SEM
DIEZMO = 0.03                   # parte del ingreso que da al mes una familia muy religiosa
CAJERO_SUELDOS = 200            # un cajero por cada 200 sueldos anuales de referencia en depósitos
MARGEN_SIN_TIENDA = 0.35        # sin tienda en la zona: comprar en la puerta (y pagar el flete hasta allá)
MARGEN_MIN, MARGEN_MAX = 0.08, 0.60
CAP_TIENDA = 10.0               # ventas (a precio de afuera) que atiende una tienda al mes, en sueldos de referencia
PERIODO_SEM = 4 * SEM
SGP_EDU, SGP_SALUD = 0.85, 0.70  # parte de la nómina de educación y salud que manda la Nación al nacer el municipio
SGP_GENERAL = 0.10              # propósito general: hasta 0,10 sueldos de referencia por habitante al año (nada si es rico)
SGP_MIN = 0.10                  # lo que la Nación pone siempre, aun en el municipio más rico (el resto lo pone el municipio)
SGP_PASO = 0.10                 # cuánto puede cambiar la parte de la Nación en un año
TASA_REF = 0.025                # la tasa con que se mide lo que el municipio podría recaudar
CUPO_NORMA, CUPO_TOPE = 30, 60  # alumnos por profesor: la norma, y hasta cuánto se amontonan si no hay plata
CLIENTES_CAJERO = 150           # un cajero por cada 150 clientes (ahorradores y deudores) del banco
MESES_SIN_PAGO = 3              # el que lleva tres meses sin sueldo renuncia
EDAD_RETIRO = 65                # jubilación obligatoria de los puestos con sueldo (el alcalde, elegido, no se jubila)
EDAD_RETIRO_CURA = 75           # el cura párroco se retira más tarde
PENSION_TASA = 0.65             # pensión: 65 % del último sueldo con 20 años de servicio (proporcional si son menos)
PENSION_MIN_ANIOS = 5           # con menos de cinco años en el puesto no hay pensión
PARTIDOS = {                    # plataforma: impuesto a los ingresos, tamaño de la nómina, subsidio a los pobres, deuda
    "conservador": {"tasa": 0.015, "nomina": 0.8, "subsidio": 0.0, "deuda": 0.0, "color": "#2a5bd7"},
    "liberal": {"tasa": 0.020, "nomina": 1.0, "subsidio": 0.05, "deuda": 0.5, "color": "#d93a2b"},
    "socialista": {"tasa": 0.035, "nomina": 1.3, "subsidio": 0.30, "deuda": 0.5, "color": "#b0186d"},
    "cristiano": {"tasa": 0.020, "nomina": 1.0, "subsidio": 0.15, "deuda": 0.0, "color": "#7b4fc4"},
    "tecnocrata": {"tasa": 0.025, "nomina": 1.1, "subsidio": 0.05, "deuda": 1.0, "color": "#13866f"}}
NOMBRE_PARTIDO = {"conservador": "Partido Conservador", "liberal": "Partido Liberal", "socialista": "Partido Socialista",
                  "cristiano": "Partido Cristiano", "tecnocrata": "Movimiento Tecnócrata"}


class Fase10:
    # ------------------------------------------------------------------ arranque y migración
    def _init_fase10(self):
        n = len(self.p_nombre)
        rg = self.rng
        self.p_esc = [0.0] * n
        self.p_grado = [0] * n             # grado que cursa este año (0: no estudia)
        self.p_sede = [-1] * n             # sede (sid) donde estudia
        self.p_titulo = [""] * n
        self.p_form = [""] * n             # título que está estudiando
        self.p_form_fin = [-1] * n
        self.p_antec = [False] * n
        self.p_relig = [0.7] * n
        self.p_cargo = [-1] * n            # id del puesto
        self.p_emb = [-1] * n              # semana del parto (-1: no está embarazada)
        for p in range(n):
            e = self.edad(p)
            self.p_relig[p] = float(rg.beta(6, 2.5))
            if e >= 18:                    # los colonos llegan con pocos años de escuela
                self.p_esc[p] = float(np.clip(round(rg.normal(3.0, 2.0)), 0, 11))
            elif e >= 7:
                self.p_esc[p] = float(np.clip(round(min(e - 6, rg.normal(2.0, 1.5))), 0, 11))
            if hasattr(self, "p_preso") and self.p_preso[p] >= 0:
                self.p_antec[p] = True                   # ya estuvo preso alguna vez
        self.puestos = {}
        self.sig_puesto = 0
        self.tiendas = {}
        self.sig_tienda = 0
        self.parroquias = {}
        self.gob = None
        self.casas_vacias = getattr(self, "casas_vacias", {})
        self.predios = {int(h.casa): h.id for h in self.hogares.values() if h.vivo and h.casa >= 0}
        self.ing_ema = {}
        self.margen_zona = {}
        self.imp_zona = {}
        self.h_ext = set()
        self.sueldo_ref = max(1.0, float(getattr(self, "salario", 1.0))) * JORNALES_MES
        self.sueldos = {t: x * self.sueldo_ref for t, x in SUELDO_X.items()}
        self.edu_anio = -1
        self.ppto_anio = -1
        self.f10 = {}
        self.sid_sig = 0
        for s in self.servicios:
            self._sid(s)
        n_ser = len(self.series.get("semana", []))
        for e in self._series_fase10():
            if e["id"] not in self.series:
                self.catalogo.append(e)
                self.series[e["id"]] = [0.0] * n_ser
        if self.municipio is not None:
            self.municipio.setdefault("transfer_anio", 0.0)
        self.sociedad_v = 1

    def _migrar_fase10(self):
        if getattr(self, "sociedad_v", 0) < 1:
            self._init_fase10()
        self._migrar_sedes()
        if getattr(self, "politica_v", 0) < 1:           # las noticias de elecciones, partidos y censura pasan a Política
            self.politica_v = 1
            for n in self.noticias:
                if n.get("tipo") == "estado" and str(n.get("texto", "")).startswith(
                        ("Elecciones", "Nace el", "El concejo saca", "Arranca la campaña")):
                    n["tipo"] = "politica"
        if getattr(self, "celibato_v", 0) < 1:           # un cura que se había casado deja el sacerdocio (y la parroquia)
            for p in range(len(self.p_titulo)):
                if self.p_titulo[p] == "sacerdote" and self.p_vivo[p] and self.p_pareja[p] >= 0:
                    pu = self.puestos.get(self.p_cargo[p]) if self.p_cargo[p] >= 0 else None
                    if pu is not None and pu.get("pid") == p:
                        self._despedir(pu, "dejó el sacerdocio para casarse")
                    self.p_titulo[p] = ""
            self.celibato_v = 1

    def _sid(self, s):
        if "sid" not in s:
            s["sid"] = self.sid_sig
            self.sid_sig += 1
        if s["tipo"] == "escuela":
            s.setdefault("aulas", AULAS_INI)
        return s["sid"]

    def _serv_por_sid(self, sid):
        return next((s for s in self.servicios if s.get("sid") == sid), None)

    def _persona_extra(self, pid, padre, madre):
        """Atributos nuevos de una persona recién creada: religiosidad parecida a la de los padres, sin escuela."""
        r = []
        for q in (padre, madre):
            if q is not None and 0 <= q < len(self.p_relig):
                r.append(self.p_relig[q])
        rel = float(np.clip((np.mean(r) if r else self.rng.beta(6, 2.5)) + self.rng.normal(0, 0.08), 0, 1))
        for arr, v in ((self.p_esc, 0.0), (self.p_grado, 0), (self.p_sede, -1), (self.p_titulo, ""), (self.p_form, ""),
                       (self.p_form_fin, -1), (self.p_antec, False), (self.p_relig, rel), (self.p_cargo, -1), (self.p_emb, -1)):
            arr.append(v)
        if not r:                          # llega adulto de afuera: algunos años de escuela
            e = self.edad(pid)
            if e >= 18:
                self.p_esc[pid] = float(np.clip(round(self.rng.normal(3.5, 2.2)), 0, 11))
            elif e >= 7:
                self.p_esc[pid] = float(np.clip(round(min(e - 6, self.rng.normal(2.0, 1.5))), 0, 11))

    # ------------------------------------------------------------------ factores que usa el resto del modelo
    def _factor_jornal(self, p):
        """Fracción de su trabajo de campo que pone la persona: con puesto, nada; estudiando o en formación, un poco
        (ayuda en la tarde); ayudante de tienda, poco; embarazada, menos."""
        f = 1.0
        if self.p_cargo[p] >= 0 or self.p_oficio[p] == "tendero":
            return 0.0
        if self.p_grado[p] > 0 or self.p_form[p]:
            f *= 0.3
        if self.p_oficio[p] == "ayudante":
            f *= 0.3
        if self.p_emb[p] >= 0:
            f *= 0.6
        return f

    def _factor_escolaridad(self, h):
        """Lo que rinde el trabajo de la casa según los años de escuela de sus adultos: +1,5 % por año (un bachiller,
        +16 %)."""
        es = [self.p_esc[p] for p in h.miembros if self.p_vivo[p] and self.edad(p) >= 15]
        return 1.0 + 0.015 * (float(np.mean(es)) if es else 0.0)

    def _factor_fecundidad(self, p):
        """La fecundidad baja con la escolaridad de la madre (una bachiller tiene un 30 % menos de hijos)."""
        return 1.0 - 0.3 * min(1.0, self.p_esc[p] / 11)

    # ------------------------------------------------------------------ ayudas
    def _xy_serv(self, s):
        return (s["j"] + 0.5) * self.dx / 1000, (s["i"] + 0.5) * self.dx / 1000

    def _urbano(self, h):
        return h.id in getattr(self, "casa_urb", {})

    def _ha(self, h):
        return sum(self.lotes[l].ha for l in h.lotes if l in self.lotes)

    def _adultos(self, h):
        return [p for p in h.miembros if self.p_vivo[p] and self.edad(p) >= 18]

    def _sede_xy(self, pu):
        k, v = pu["sede"]
        if k == "serv":
            s = self._serv_por_sid(v)
            return self._xy_serv(s) if s else None
        if k == "banco":
            b = next((b for b in self.bancos if b["id"] == v), None)
            return ((b["j"] + 0.5) * self.dx / 1000, (b["i"] + 0.5) * self.dx / 1000) if b else None
        if k == "asent":
            a = next((a for a in self.asentamientos if a["id"] == v), None)
            return ((a["j"] + 0.5) * self.dx / 1000, (a["i"] + 0.5) * self.dx / 1000) if a else None
        return None

    def _sede_nombre(self, pu):
        k, v = pu["sede"]
        if k == "serv":
            s = self._serv_por_sid(v)
            if not s:
                return ""
            a = next((a for a in self.asentamientos if a["id"] == s.get("asent")), None)
            return f"{T2.SERVICIOS[s['tipo']][0]}{' de ' + a['nombre'] if a else ''}"
        if k == "banco":
            b = next((b for b in self.bancos if b["id"] == v), None)
            return b["nombre"] if b else ""
        if k == "asent":
            a = next((a for a in self.asentamientos if a["id"] == v), None)
            return f"parroquia de {a['nombre']}" if a else ""
        return ""

    # ------------------------------------------------------------------ puestos
    def _puestos_de(self, tipo, sede):
        return [pu for pu in self.puestos.values() if pu["tipo"] == tipo and pu["sede"] == sede]

    def _ajustar_puestos(self, tipo, emp, sede, n):
        """Deja exactamente n puestos de ese tipo en esa sede: crea los que faltan (vacantes) y quita los que sobran
        (primero los vacantes, después los últimos contratados)."""
        ps = self._puestos_de(tipo, sede)
        while len(ps) < n:
            pu = {"id": self.sig_puesto, "tipo": tipo, "emp": emp, "sede": sede, "pid": -1, "desde": -1, "ext": False}
            self.sig_puesto += 1
            self.puestos[pu["id"]] = pu
            ps.append(pu)
        if len(ps) > n:
            ps.sort(key=lambda pu: (pu["pid"] >= 0, pu["desde"]))
            for pu in ps[:len(ps) - n]:
                self._quitar_puesto(pu, "se acaba su puesto")

    def _quitar_puesto(self, pu, motivo):
        if pu["pid"] >= 0:
            self._despedir(pu, motivo)
        self.puestos.pop(pu["id"], None)

    def _despedir(self, pu, motivo):
        p = pu["pid"]
        if p >= 0 and p < len(self.p_cargo) and self.p_cargo[p] == pu["id"]:
            self.p_cargo[p] = -1
            h = self.hogares.get(self.p_hogar[p])
            if h is not None and self.p_vivo[p]:
                h.historia.append((self.semana, f"{self.p_nombre[p]} deja de ser {NOMBRE_PUESTO[pu['tipo']]}: {motivo}."))
        pu["pid"], pu["desde"], pu["ext"] = -1, -1, False

    def _ocupar(self, pu, p, externo=False):
        pu["pid"], pu["desde"], pu["ext"] = p, self.semana, externo
        self.p_cargo[p] = pu["id"]
        if self.p_grado[p]:
            self.p_grado[p], self.p_sede[p] = 0, -1
        h = self.hogares.get(self.p_hogar[p])
        if h is not None:
            h.historia.append((self.semana, f"{self.p_nombre[p]} entra como {NOMBRE_PUESTO[pu['tipo']]} ({self._sede_nombre(pu)})."))

    def _cumple(self, p, tipo):
        if not self.p_vivo[p] or self.p_cargo[p] >= 0 or self.p_grado[p] > 0 or self.p_form[p]:
            return False
        e = self.edad(p)
        if not (18 <= e <= EDAD_RETIRO - 3) or self.p_preso[p] > self.semana or self.p_oficio[p] == "tendero":
            return False
        if self.p_esc[p] < GRADOS:                      # todo puesto de contrato pide el bachillerato
            return False
        if tipo in TITULO and self.p_titulo[p] != TITULO[tipo]:
            return False
        if tipo == "policia" and self.p_antec[p]:
            return False
        return True

    def _oportunidad(self, h):
        """Lo que gana al mes un adulto de esa casa trabajando su tierra: el sueldo de referencia, más si hay mucha tierra."""
        ad = max(1, len(self._adultos(h)))
        return self.sueldo_ref * (0.9 + 0.4 * min(3.0, self._ha(h) / ad))

    def _contratar_mes(self):
        vacs = sorted([pu for pu in self.puestos.values() if pu["pid"] < 0 and pu["tipo"] != "alcalde"],
                      key=lambda pu: PRIORIDAD.index(pu["tipo"]) if pu["tipo"] in PRIORIDAD else 99)
        if not vacs:
            return
        bach = [p for p in range(len(self.p_vivo)) if self.p_vivo[p] and self.p_esc[p] >= GRADOS and self.p_cargo[p] < 0]
        tomados = set()
        for pu in vacs:
            xy = self._sede_xy(pu)
            if xy is None:
                self._quitar_puesto(pu, "cerró")
                continue
            tipo = pu["tipo"]
            mejor = None
            if tipo not in SOLO_AFUERA:
                for p in bach:
                    if p in tomados or not self._cumple(p, tipo):
                        continue
                    h = self.hogares.get(self.p_hogar[p])
                    if h is None or h.casa < 0:
                        continue
                    x, y = self._xy(h.casa)
                    d = math.hypot(x - xy[0], y - xy[1])
                    if d > R_TRABAJO_KM or self.sueldos[tipo] < self._oportunidad(h):
                        continue
                    sc = d - 0.05 * self.edad(p)
                    if mejor is None or sc < mejor[0]:
                        mejor = (sc, p)
            if mejor is not None:
                tomados.add(mejor[1])
                self._ocupar(pu, mejor[1])
            elif tipo in AFUERA_OK and self.rng.random() < (0.6 if tipo in SOLO_AFUERA else 0.35):
                self._llega_de_afuera(pu, xy)

    def _llega_de_afuera(self, pu, xy):
        """Llega alguien de afuera para el puesto, con su familia, y busca casa cerca."""
        N = self.E["nombres"]
        tipo = pu["tipo"]
        sexo = 0 if tipo in ("cura", "capitan") and (tipo == "cura" or self.rng.random() < 0.9) else int(self.rng.integers(0, 2))
        ape, ape2 = str(self.rng.choice(N["apellidos"])), str(self.rng.choice(N["apellidos"]))
        h = self._nuevo_hogar(ape)
        p = self._nueva_persona(sexo, float(self.rng.uniform(24, 45)), h.id, apellido=f"{ape} {ape2}")
        h.miembros = [p]
        self.p_esc[p] = float(GRADOS)
        self.p_titulo[p] = TITULO.get(tipo, "")
        if tipo == "cura":
            self.p_relig[p] = 1.0
        elif self.rng.random() < 0.6:                    # con su pareja y algunos hijos
            ape_c = str(self.rng.choice(N["apellidos"]))
            c = self._nueva_persona(1 - sexo, max(20.0, self.edad(p) + float(self.rng.normal(-2, 3))), h.id,
                                    apellido=f"{ape_c} {self.rng.choice(N['apellidos'])}")
            self.p_esc[c] = float(np.clip(round(self.rng.normal(8, 3)), 0, 11))
            self.p_pareja[p], self.p_pareja[c] = c, p
            h.miembros.append(c)
            padre, madre = (p, c) if sexo == 0 else (c, p)
            for _ in range(int(self.rng.integers(0, 3))):
                k = self._nueva_persona(int(self.rng.integers(0, 2)), float(self.rng.uniform(0, 12)), h.id, padre, madre,
                                        f"{self._ape1(padre)} {self._ape1(madre)}")
                self.p_esc[k] = float(np.clip(self.edad(k) - 6, 0, 11))
                h.miembros.append(k)
        h.dinero = 3 * self.sueldos[tipo]
        h.despensa = {"maiz": 40.0 * len(h.miembros), "frijol": 10.0}
        fi = int(np.clip(xy[1] * 1000 / self.dx, 0, self.ny - 1))
        fj = int(np.clip(xy[0] * 1000 / self.dx, 0, self.nx - 1))
        cerca = fi * self.nx + fj
        casa = self._casa_vacia(h, cerca, 1.5) if hasattr(self, "_casa_vacia") else None
        if casa is None:
            casa = self._buscar_sitio(cerca, radio_km=1.5, cerca_de=cerca)
        if casa is None:
            for q in h.miembros:
                self.p_vivo[q] = False
                self.p_causa[q] = "no vino"
            h.vivo = False
            return
        self._poner_casa(h, casa)
        self.h_ext.add(h.id)
        self._ocupar(pu, p, externo=True)
        h.historia.append((self.semana, f"Llega de afuera {self.p_nombre[p]}, {NOMBRE_PUESTO[tipo]}, con {len(h.miembros)} personas."))
        self.contador["llegadas"] = self.contador.get("llegadas", 0) + len(h.miembros)
        if f"llega_{tipo}" not in self.hitos:
            self.hitos.add(f"llega_{tipo}")
            self._noticia("poblacion", f"Llega {self.p_nombre[p]}, {('la ' if sexo == 1 else 'el ')}{NOMBRE_PUESTO[tipo]} "
                                       f"de {self._sede_nombre(pu)}: viene de afuera.", *xy)

    def _revisar_puestos(self):
        """Vacantes por muerte, salida o cárcel; el capitán deja el cargo a los 4 años (se va o se queda); el que lleva
        tres meses sin sueldo renuncia."""
        for pu in list(self.puestos.values()):
            p = pu["pid"]
            if p < 0:
                continue
            if pu.get("sin_pago", 0) >= MESES_SIN_PAGO * SEM / 12 and pu["tipo"] != "alcalde":
                pu["sin_pago"] = 0
                self._despedir(pu, "el municipio no le paga")
                continue
            h = self.hogares.get(self.p_hogar[p])
            if not self.p_vivo[p] or h is None or not h.vivo or self.p_preso[p] > self.semana or self.p_cargo[p] != pu["id"]:
                if self.p_cargo[p] == pu["id"]:
                    self.p_cargo[p] = -1
                pu["pid"], pu["desde"], pu["ext"] = -1, -1, False
                continue
            tope = EDAD_RETIRO_CURA if pu["tipo"] == "cura" else EDAD_RETIRO
            if pu["tipo"] != "alcalde" and self.edad(p) >= tope:
                self._jubilar(pu, p, h, tope)
                continue
            if pu["tipo"] == "capitan" and self.semana - pu["desde"] >= CAPITAN_SEM:
                self._despedir(pu, "terminan sus cuatro años")
                if self.rng.random() < 0.5 or h.id not in self.h_ext:
                    h.historia.append((self.semana, f"{self.p_nombre[p]} se queda a vivir en el territorio."))
                else:
                    self._se_va(h, "el capitán terminó su periodo y se fue")

    def _jubilar(self, pu, p, h, tope):
        """Jubilación obligatoria: deja el puesto (que queda vacante) y, si sirvió al menos cinco años, recibe de la
        Nación una pensión mensual de hasta el 65 % de su sueldo (proporcional a los años, completa con 20)."""
        anios = max(0.0, (self.semana - pu["desde"]) / SEM) if pu["desde"] >= 0 else 0.0
        self._despedir(pu, f"se jubila a los {tope} años")
        if anios >= PENSION_MIN_ANIOS:
            x = PENSION_TASA * SUELDO_X[pu["tipo"]] * min(1.0, anios / 20.0)     # en sueldos de referencia al mes
            pens = getattr(self, "pensiones", None)
            if pens is None:
                pens = self.pensiones = {}
            pens[p] = max(pens.get(p, 0.0), x)
            h.historia.append((self.semana, f"{self.p_nombre[p]} se pensiona tras {anios:.0f} años: "
                                            f"${_miles(x * self.sueldo_ref)} al mes, que paga la Nación."))
        else:
            h.historia.append((self.semana, f"{self.p_nombre[p]} se jubila sin pensión: estuvo menos de "
                                            f"{PENSION_MIN_ANIOS} años en el puesto."))
        self._sumar10("jubilados", 1)

    def _pagar_pensiones(self):
        pens = getattr(self, "pensiones", None)
        if not pens:
            return
        f = 12 / SEM
        for p in list(pens):
            if not self.p_vivo[p]:
                del pens[p]
                continue
            h = self.hogares.get(self.p_hogar[p])
            if h is None or not h.vivo:
                continue
            monto = pens[p] * self.sueldo_ref * f
            h.dinero += monto
            h.ingreso_sem += monto
            self._sumar10("pensiones", monto)

    def _formacion_mes(self):
        """Bachilleres del territorio que se forman como normalistas o enfermeros cuando hacen falta."""
        for p in range(len(self.p_form)):
            if self.p_form[p] and self.p_form_fin[p] <= self.semana:
                if self.p_vivo[p]:
                    self.p_titulo[p] = self.p_form[p]
                    h = self.hogares.get(self.p_hogar[p])
                    if h:
                        h.historia.append((self.semana, f"{self.p_nombre[p]} se gradúa: {self.p_form[p]}."))
                self.p_form[p], self.p_form_fin[p] = "", -1
        falta = {"normalista": 0, "enfermería": 0}
        for pu in self.puestos.values():
            t = TITULO.get(pu["tipo"])
            if t in falta and (pu["pid"] < 0 or pu["ext"]):
                falta[t] += 1
        en = {"normalista": 0, "enfermería": 0}
        for f in self.p_form:
            if f in en:
                en[f] += 1
        for t in falta:
            hueco = falta[t] - en[t]
            if hueco <= 0:
                continue
            cand = [p for p in range(len(self.p_vivo)) if self.p_vivo[p] and self.p_esc[p] >= GRADOS and not self.p_titulo[p]
                    and not self.p_form[p] and self.p_cargo[p] < 0 and 17 <= self.edad(p) <= 32]
            self.rng.shuffle(cand)
            for p in cand[:hueco]:
                if self.rng.random() < 0.3:
                    self.p_form[p], self.p_form_fin[p] = t, self.semana + FORMACION_SEM[t]
                    h = self.hogares.get(self.p_hogar[p])
                    if h:
                        h.historia.append((self.semana, f"{self.p_nombre[p]} empieza a estudiar para {t}."))

    # ------------------------------------------------------------------ pagos de cada semana
    def _semana_fase10(self):
        if getattr(self, "sociedad_v", 0) < 1:
            return
        for h in self.hogares.values():                  # ingreso promedio de cada casa (para decidir y votar)
            if h.vivo:
                self.ing_ema[h.id] = 0.96 * self.ing_ema.get(h.id, h.ingreso_sem) + 0.04 * h.ingreso_sem
        M = self.municipio
        f = 12 / SEM
        for pu in self.puestos.values():
            p = pu["pid"]
            if p < 0:
                continue
            monto = self.sueldos[pu["tipo"]] * f
            emp = pu["emp"]
            if emp == "muni":
                if M is not None:                         # sin municipio todavía, la Nación paga el sueldo completo
                    pagado = min(monto, max(0.0, M["tesoro"]))
                    M["tesoro"] -= pagado
                    M["gasto_anio"] = M.get("gasto_anio", 0.0) + pagado
                    M["nomina_anio"] = M.get("nomina_anio", 0.0) + pagado
                    self._sumar("gasto_municipal", pagado)
                    if pagado < monto - 1e-6:
                        M["atraso"] = M.get("atraso", 0.0) + monto - pagado
                        pu["sin_pago"] = pu.get("sin_pago", 0) + 1
                    else:
                        pu["sin_pago"] = 0
                    monto = pagado
                else:
                    self._sumar10("nacion_directo", monto)
            elif emp.startswith("banco"):
                b = next((b for b in self.bancos if b["id"] == pu["sede"][1] and b["vivo"]), None)
                if b is None:
                    continue
                self._sacar(b, monto)
            elif emp.startswith("iglesia"):
                par = self.parroquias.get(pu["sede"][1])
                if par is not None:
                    de_caja = min(monto, par["caja"])
                    par["caja"] -= de_caja
                    par["gasto_anio"] = par.get("gasto_anio", 0.0) + de_caja
            h = self.hogares.get(self.p_hogar[p])
            if h is not None and h.vivo:
                h.dinero += monto
                h.ingreso_sem += monto
        self._pagar_pensiones()

    # ------------------------------------------------------------------ el mes
    def _mes_fase10(self):
        if getattr(self, "sociedad_v", 0) < 1:
            self._init_fase10()
        self.f10_ult, self.f10 = getattr(self, "f10", {}), {}
        for s in self.servicios:
            self._sid(s)
        woy = self.semana % SEM
        anio = self.semana // SEM
        if woy >= 4 and self.edu_anio < anio:            # febrero: año escolar nuevo y presupuesto
            self.edu_anio = anio
            self._sueldos_del_anio()
            self._anio_escolar()
            self._presupuesto()
            self._bancos_anio()
            self._viejos_con_hijos()
            for par in self.parroquias.values():          # lo del año que pasó
                par["diezmo_ult"], par["pastoral_ult"] = par.get("diezmo_anio", 0.0), par.get("pastoral_anio", 0.0)
                par["diezmo_anio"] = par["pastoral_anio"] = par["gasto_anio"] = 0.0
        self._revisar_puestos()
        for s in self._sedes():                          # cuántos cursos tuvieron profesor este mes
            cur = len(s.get("cursos", []))
            if cur:
                pr = sum(1 for pu in self._puestos_de("profesor", ("serv", s["sid"])) if pu["pid"] >= 0)
                s["cob_suma"] = s.get("cob_suma", 0.0) + min(1.0, pr / cur)
                s["cob_n"] = s.get("cob_n", 0) + 1
        self._personal_servicios()
        self._contratar_mes()
        self._formacion_mes()
        self._salud_mes()
        self._iglesia_mes()
        self._gobierno_mes()
        self._bancos_mes10()
        self._tiendas_mes()
        self._hijos_que_se_van()
        self._transferencias_mes()

    def _sueldos_del_anio(self):
        s = self.series.get("salario", [])
        w = float(np.mean(s[-SEM:])) if s else float(getattr(self, "salario", 1.0))
        self.sueldo_ref = max(0.5, w) * JORNALES_MES
        self.sueldos = {t: x * self.sueldo_ref for t, x in SUELDO_X.items()}

    # ------------------------------------------------------------------ educación
    def _sedes(self):
        return [s for s in self.servicios if s["tipo"] == "escuela"]

    def _sede_cerca(self, h, sedes):
        if h.casa < 0 or not sedes:
            return None, 99.0
        hi, hj = divmod(h.casa, self.nx)
        mejor = min(sedes, key=lambda s: (s["i"] - hi) ** 2 + (s["j"] - hj) ** 2)
        return mejor, math.hypot(mejor["i"] - hi, mejor["j"] - hj) * self.dx / 1000

    def _sede_con_cupo(self, h, sedes, cupo):
        """La sede más cercana que todavía tiene cupo (alumnos < cupo por curso × aulas); si todas están llenas, o la que
        tiene cupo queda a más de 1 km más lejos que la más cercana, la más cercana."""
        if h.casa < 0 or not sedes:
            return None, 99.0
        hi, hj = divmod(h.casa, self.nx)
        orden = sorted(sedes, key=lambda s: (s["i"] - hi) ** 2 + (s["j"] - hj) ** 2)
        d0 = math.hypot(orden[0]["i"] - hi, orden[0]["j"] - hj) * self.dx / 1000
        cap = self._cupo_curso()
        for s in orden:
            d = math.hypot(s["i"] - hi, s["j"] - hj) * self.dx / 1000
            if d > d0 + 1.0:
                break
            if len(cupo.get(s["sid"], [])) < cap * s.get("aulas", AULAS_INI):
                return s, d
        return orden[0], d0

    def _sitio_sede(self, s, sep_km=0.3, radio_km=1.5):
        """Dónde va una sede nueva: tierra libre y plana (no calle, plaza, vía, casa ni agua), a más de sep_km de toda
        otra escuela y lo más cerca posible del pueblo (o de la sede llena)."""
        a = next((a for a in self.asentamientos if a["id"] == s.get("asent")), None)
        ci, cj = (a["i"], a["j"]) if a else (s["i"], s["j"])
        r = int(radio_km * 1000 / self.dx)
        i0, i1, j0, j1 = max(0, ci - r), min(self.ny, ci + r + 1), max(0, cj - r), min(self.nx, cj + r + 1)
        from territorio import ES_LIBRE
        ok = ES_LIBRE[self.uso[i0:i1, j0:j1]] & (self.lote_de[i0:i1, j0:j1] == -1) & (self.pend[i0:i1, j0:j1] < 0.3)
        ok &= self._interior(i0, i1, j0, j1) & ~np.asarray(self.agua[i0:i1, j0:j1], bool)
        for m in ("calle_mask", "plaza_mask", "via_mask"):
            if hasattr(self, m):
                ok &= ~np.asarray(getattr(self, m)[i0:i1, j0:j1], bool)
        if hasattr(self, "_orilla_vis"):
            ok &= self._orilla_vis()[0][i0:i1, j0:j1] >= 15
        yy, xx = np.mgrid[i0:i1, j0:j1]
        for o in self._sedes():
            ok &= np.hypot(yy - o["i"], xx - o["j"]) * self.dx / 1000 >= sep_km
        if not ok.any():
            return None
        d = np.where(ok, np.hypot(yy - ci, xx - cj), np.inf)
        q = int(np.argmin(d))
        return int(yy.ravel()[q]), int(xx.ravel()[q])

    def _migrar_sedes(self):
        """Partidas de antes: cada año se abría una sede nueva en la misma celda de la escuela llena (y como todos se
        matriculaban en la primera, la siguiente también se llenaba). Las sedes repetidas sin alumnos se cierran y las
        que tienen alumnos se llevan a un sitio propio."""
        if getattr(self, "sedes_v", 0) >= 1:
            return
        self.sedes_v = 1
        cuenta = {}
        for p in range(len(self.p_sede)):
            if self.p_vivo[p] and self.p_sede[p] is not None and self.p_sede[p] >= 0:
                cuenta[self.p_sede[p]] = cuenta.get(self.p_sede[p], 0) + 1
        vistos = set()
        for s in sorted(self._sedes(), key=lambda s: (s.get("sede", 1), s.get("semana", 0))):
            k = (s["i"], s["j"])
            if k not in vistos:
                vistos.add(k)
                continue
            if cuenta.get(s.get("sid"), 0) == 0:
                self._cerrar_servicio(s)
                continue
            sit = self._sitio_sede(s)
            if sit is None:
                self._cerrar_servicio(s)
                continue
            s["i"], s["j"] = sit
            vistos.add(sit)
        self.cerrados = {k: v for k, v in getattr(self, "cerrados", {}).items() if k[0] != "escuela"}

    def _anio_escolar(self):
        """Fin de un año escolar y comienzo del siguiente: se promueve o se repite; se gradúan los bachilleres; cada
        familia decide si matricula a sus niños; se arman los cursos y se piden los profesores."""
        sedes = self._sedes()
        cob = {s["sid"]: (s["cob_suma"] / s["cob_n"] if s.get("cob_n") else 0.0) for s in sedes}
        haci = {s["sid"]: max(1.0, s.get("tam_curso", 0.0) / CUPO_NORMA) for s in sedes}   # 60 por curso: el doble
        for s in sedes:
            s["cobertura_docente"] = round(cob[s["sid"]], 2)
        pasan = repiten = grad = 0
        for p in range(len(self.p_grado)):
            g = self.p_grado[p]
            if g <= 0:
                continue
            if self.p_vivo[p]:
                h = self.hogares.get(self.p_hogar[p])
                hambre = max(0.0, 0.85 - getattr(h, "comida_ratio", 1.0)) / 0.85 if h else 0.0
                c = cob.get(self.p_sede[p], 0.0)
                rep = min(0.9, (0.03 + 0.20 * hambre + 0.12 * (1 - self.p_salud[p]) + 0.45 * (1 - c)) * haci.get(self.p_sede[p], 1.0))
                if self.rng.random() < rep:
                    repiten += 1
                else:
                    pasan += 1
                    self.p_esc[p] = float(min(GRADOS, g))
                    self.p_relig[p] = max(0.0, self.p_relig[p] - 0.004)
                    if self.p_esc[p] >= GRADOS:
                        grad += 1
                        if h:
                            h.historia.append((self.semana, f"{self.p_nombre[p]} se gradúa de bachiller."))
                        if "primer_bachiller" not in self.hitos:
                            self.hitos.add("primer_bachiller")
                            self._noticia("poblacion", f"{self.p_nombre[p]} es el primer bachiller del territorio.",
                                          *(self._xy(h.casa) if h and h.casa >= 0 else (None, None)))
            self.p_grado[p], self.p_sede[p] = 0, -1
        self.edu_ult = {"pasan": pasan, "repiten": repiten, "graduados": grad,
                        "repitencia": 100 * repiten / max(1, pasan + repiten)}
        # matrícula
        en_edad = matric = 0
        cupo = {s["sid"]: [] for s in sedes}
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0:
                continue
            s, d = self._sede_con_cupo(h, sedes, cupo)
            for p in h.miembros:
                if not self.p_vivo[p]:
                    continue
                e = self.edad(p)
                if not (6 <= e < 18) or self.p_esc[p] >= GRADOS or self.p_cargo[p] >= 0:
                    continue
                if e < 17:
                    en_edad += 1
                if s is None or d > R_ESCUELA_KM:
                    continue
                atraso = max(0.0, e - self.p_esc[p] - 7)
                pr = 0.97 - 0.35 * max(0.0, 0.5 - h.bienestar) - 0.04 * atraso - 0.08 * max(0.0, d - 1.5)
                if self.p_esc[p] == 0 and e >= 11:
                    pr = 0.3                             # empezar la primaria ya grande: pocos lo hacen
                if e >= 16:
                    pr -= 0.15
                if self.rng.random() < pr:
                    self.p_grado[p] = int(self.p_esc[p]) + 1
                    self.p_sede[p] = s["sid"]
                    cupo[s["sid"]].append(p)
                    if e < 17:
                        matric += 1
        self.edu_ult["cobertura"] = 100 * matric / max(1, en_edad)
        self.edu_ult["matricula"] = sum(len(v) for v in cupo.values())
        # cursos de cada sede, ampliaciones y sedes nuevas
        for s in list(sedes):
            alumnos = cupo.get(s["sid"], [])
            if len(alumnos) > self._cupo_curso() * s["aulas"]:
                her = [o for o in self._sedes() if o is not s and o.get("asent") == s.get("asent") and o.get("aulas", AULAS_INI) < AULAS_MAX]
                if s["aulas"] < AULAS_MAX:
                    self._ampliar_sede(s, len(alumnos))
                elif her:                              # antes de abrir otra, se amplía una sede del mismo pueblo que no
                    o = min(her, key=lambda o: o.get("aulas", AULAS_INI))   # esté completa (el año que viene se reparten)
                    self._ampliar_sede(o, len(cupo.get(o["sid"], [])) + len(alumnos) - self._cupo_curso() * s["aulas"])
                else:
                    nueva = self._nueva_sede(s)
                    if nueva is not None:              # la mitad más joven se pasa a la sede nueva
                        alumnos.sort(key=lambda p: self.p_grado[p])
                        mitad = alumnos[:len(alumnos) // 2]
                        for p in mitad:
                            self.p_sede[p] = nueva["sid"]
                        cupo[nueva["sid"]] = mitad
                        cupo[s["sid"]] = alumnos[len(alumnos) // 2:]
        for s in self._sedes():
            self._armar_cursos(s, cupo.get(s["sid"], []))

    def _armar_cursos(self, s, alumnos):
        por = [0] * (GRADOS + 1)
        for p in alumnos:
            por[self.p_grado[p]] += 1
        cursos, grupo, n = [], [], 0
        for g in range(1, GRADOS + 1):
            if por[g] == 0:
                continue
            grupo.append(g)
            n += por[g]
            if n >= CURSO_MIN:
                cursos.append((grupo, n))
                grupo, n = [], 0
        if grupo:
            if cursos and n < CURSO_MIN:                   # el resto se pega al último curso
                g0, n0 = cursos.pop()
                cursos.append((g0 + grupo, n0 + n))
            else:
                cursos.append((grupo, n))
        s["grupos"] = cursos
        s["alumnos"] = len(alumnos)
        self._repartir_cursos(s)
        s["cob_suma"], s["cob_n"] = 0.0, 0

    def _repartir_cursos(self, s):
        """Parte cada grupo de grados en cursos de a lo sumo 'cupo' alumnos (30 por norma; hasta 60 si el municipio
        no tiene con qué pagar más profesores) y pide un profesor por curso."""
        cupo = self._cupo_curso()
        out = []
        for grados, n in s.get("grupos", []):
            k = max(1, math.ceil(n / cupo))
            for q in range(k):
                out.append({"grados": grados, "n": n // k + (1 if q < n % k else 0)})
        s["cursos"] = out
        s["tam_curso"] = round(sum(c["n"] for c in out) / len(out), 1) if out else 0.0
        sede = ("serv", s["sid"])
        self._ajustar_puestos("profesor", "muni", sede, len(out))
        # director solo en sedes de 4 cursos o más; en las chicas uno de los profesores hace de director (escuela unitaria)
        self._ajustar_puestos("director", "muni", sede, 1 if len(out) >= 4 else 0)

    def _ampliar_sede(self, s, n):
        M = self.municipio
        costo = 40.0 * self.sueldo_ref / 10
        if M is not None and M["tesoro"] > costo:
            M["tesoro"] -= costo
            M["gasto_anio"] += costo
            self._sumar("gasto_municipal", costo)
            self.pool_materiales += 0.5 * costo
        s["aulas"] = min(AULAS_MAX, s["aulas"] + 3)
        a = next((a for a in self.asentamientos if a["id"] == s.get("asent")), None)
        self._noticia("estado", f"Se amplía la escuela{' de ' + a['nombre'] if a else ''}: ahora tiene {s['aulas']} aulas "
                                f"para {n} alumnos.", *self._xy_serv(s))

    def _nueva_sede(self, s):
        sit = self._sitio_sede(s)
        if sit is None:
            return None
        i, j = sit
        self.uso[max(0, i - 1):i + 2, max(0, j - 1):j + 2] = np.where(
            np.isin(self.uso[max(0, i - 1):i + 2, max(0, j - 1):j + 2], (0, 1, 2, 3)), 6, self.uso[max(0, i - 1):i + 2, max(0, j - 1):j + 2])
        nueva = {"tipo": "escuela", "asent": s.get("asent"), "semana": self.semana, "i": i, "j": j, "aulas": AULAS_INI,
                 "sede": sum(1 for x in self.servicios if x["tipo"] == "escuela" and x.get("asent") == s.get("asent")) + 1}
        self.servicios.append(nueva)
        self._sid(nueva)
        a = next((a for a in self.asentamientos if a["id"] == s.get("asent")), None)
        self._noticia("estado", f"Abre una sede nueva de la escuela{' de ' + a['nombre'] if a else ''}: la otra ya no cabe.",
                      *self._xy_serv(nueva))
        return nueva

    # ------------------------------------------------------------------ salud, policía e iglesia
    def _personal_servicios(self):
        """Cuántos puestos pide cada servicio: médicos y enfermeros, capitán y agentes, funcionarios, cajeros, curas."""
        hog = [h for h in self.hogares.values() if h.vivo and h.casa >= 0]
        salud = [s for s in self.servicios if s["tipo"] in ("puesto_salud", "hospital")]
        polic = [s for s in self.servicios if s["tipo"] in ("estacion_policia", "inspeccion")]
        cubre_s = {s["sid"]: [] for s in salud}
        cubre_p = {s["sid"]: 0 for s in polic}
        for h in hog:
            hi, hj = divmod(h.casa, self.nx)
            if salud:
                s = min(salud, key=lambda x: (x["i"] - hi) ** 2 + (x["j"] - hj) ** 2)
                if math.hypot(s["i"] - hi, s["j"] - hj) * self.dx / 1000 <= R_SALUD_KM:
                    cubre_s[s["sid"]].append(h)
            if polic:
                s = min(polic, key=lambda x: (x["i"] - hi) ** 2 + (x["j"] - hj) ** 2)
                if math.hypot(s["i"] - hi, s["j"] - hj) * self.dx / 1000 <= R_POLICIA_KM:
                    cubre_p[s["sid"]] += 1
        self._cubre_salud = {k: [h.id for h in v] for k, v in cubre_s.items()}
        for s in salud:
            hs = cubre_s[s["sid"]]
            enf = sum(1 for h in hs for p in h.miembros if self.p_vivo[p] and (self.p_salud[p] < 0.45 or self.p_herido[p] > 0))
            sede = ("serv", s["sid"])
            self._ajustar_puestos("medico", "muni", sede, 3 if s["tipo"] == "hospital" else 1)
            tope = 12 if s["tipo"] == "hospital" else 6
            ef = (self.municipio or {}).get("enf_frac", 1.0)            # en crisis, la mitad de los enfermeros
            self._ajustar_puestos("enfermero", "muni", sede, int(np.clip(math.ceil(ef * max(enf / 25, len(hs) / 150)), 1, tope)))
            s["enfermos"], s["hogares"] = enf, len(hs)
        del_anio = sum(sum(v[-SEM:]) for k, v in self.series.items() if k.startswith("delito_")) / 4.33
        tot = max(1, sum(cubre_p.values()))
        pob = sum(1 for v in self.p_vivo if v)
        for s in polic:
            sede = ("serv", s["sid"])
            if s["tipo"] == "estacion_policia":
                self._ajustar_puestos("capitan", "muni", sede, 1)
            share = cubre_p[s["sid"]] / tot
            maximo = max(1, int(pob * share / 400))
            recorte = getattr(self, "recorte_policia", False)
            n = 1 if recorte else int(np.clip(math.ceil(del_anio * share / 6), 1, maximo))
            self._ajustar_puestos("policia", "muni", sede, n)
            s["hogares"], s["delitos_anio"] = cubre_p[s["sid"]], round(del_anio * share, 1)
        # alcaldía: alcalde (lo pone la elección) y funcionarios (los decide el presupuesto)
        alc = next((s for s in self.servicios if s["tipo"] == "alcaldia"), None)
        if alc is not None and self.gob is not None:
            self._ajustar_puestos("funcionario", "muni", ("serv", self._sid(alc)), self.gob.get("funcionarios", 1))
        # cajeros
        for b in self.bancos:
            if not b["vivo"]:
                for pu in self._puestos_de("cajero", ("banco", b["id"])):
                    self._quitar_puesto(pu, "cerró el banco")
                continue
            tag = f"b{b['id']}"
            cli = sum(1 for h in hog if getattr(h, "banco", None) == b["id"] or getattr(h, "acreedor", None) == tag)
            n = max(1, math.ceil(cli / CLIENTES_CAJERO))
            b["clientes"] = cli
            self._ajustar_puestos("cajero", f"banco{b['id']}", ("banco", b["id"]), int(min(n, 12)))
        # curas: una parroquia en cada pueblo con iglesia (desde caserío grande); las capillas las atiende el cura más cercano
        for a in self.asentamientos:
            if a["vivo"] and a["nivel"] >= 2 and a["id"] not in self.parroquias:
                self.parroquias[a["id"]] = {"caja": 0.0, "diezmo_anio": 0.0, "pastoral_anio": 0.0, "gasto_anio": 0.0,
                                            "beneficiarios": [], "creada": self.semana}
        for aid, par in list(self.parroquias.items()):
            a = next((a for a in self.asentamientos if a["id"] == aid), None)
            vivo = a is not None and a["vivo"]
            self._ajustar_puestos("cura", f"iglesia{aid}", ("asent", aid), 1 if vivo else 0)
            if not vivo:
                del self.parroquias[aid]

    def _salud_mes(self):
        """Cuánto baja el riesgo de enfermar y morir en cada casa según el centro de salud que le toca y su personal: el
        hospital lo baja 40 % y el puesto 25 % con todo el personal; sin médico, solo un 30 % de eso."""
        ef = {}
        for s in self.servicios:
            if s["tipo"] not in ("puesto_salud", "hospital"):
                continue
            sede = ("serv", s["sid"])
            med = self._puestos_de("medico", sede)
            enf = self._puestos_de("enfermero", sede)
            f_med = sum(1 for pu in med if pu["pid"] >= 0) / max(1, len(med))
            f_enf = sum(1 for pu in enf if pu["pid"] >= 0) / max(1, len(enf))
            red = (0.40 if s["tipo"] == "hospital" else 0.25) * (0.3 + 0.7 * f_med) * (0.8 + 0.2 * f_enf)
            s["reduccion"] = round(red, 3)
            for hid in getattr(self, "_cubre_salud", {}).get(s["sid"], []):
                ef[hid] = 1 - red
        self._salud_ef = ef

    def _efecto_salud(self, h):
        return self._salud_ef.get(h.id, 1.0) if hasattr(self, "_salud_ef") else 1.0

    def _policia_de(self, h):
        polic = [s for s in self.servicios if s["tipo"] in ("estacion_policia", "inspeccion")]
        if not polic or h.casa < 0:
            return None
        hi, hj = divmod(h.casa, self.nx)
        s = min(polic, key=lambda x: (x["i"] - hi) ** 2 + (x["j"] - hj) ** 2)
        return s if math.hypot(s["i"] - hi, s["j"] - hj) * self.dx / 1000 <= R_POLICIA_KM else None

    def _fuerza(self, s):
        ag = self._puestos_de("policia", ("serv", s["sid"]))
        f = sum(1 for pu in ag if pu["pid"] >= 0) / max(1, len(ag)) if ag else 0.0
        cap = any(pu["pid"] >= 0 for pu in self._puestos_de("capitan", ("serv", s["sid"])))
        return f, cap

    def _efecto_policia(self, h):
        """Multiplicador del riesgo de que alguien de la casa delinca: baja hasta 40 % con la policía completa."""
        s = self._policia_de(h)
        if s is None:
            return 1.0
        f, _ = self._fuerza(s)
        return 1.0 - 0.4 * f

    def _prob_captura(self, victima):
        s = self._policia_de(victima)
        if s is None:
            return 0.0
        f, cap = self._fuerza(s)
        return 0.15 + 0.45 * f + (0.1 if cap else 0.0)

    def _iglesia_mes(self):
        """Diezmo y pastoral social. Cada casa da al mes una parte de su ingreso que crece con su religiosidad (hasta
        3 %) a la parroquia más cercana; la parroquia paga al cura (si no alcanza, pone la diócesis), gasta 5 % en el
        templo y reparte la mitad de lo que le sobra entre las familias más pobres de su zona."""
        if not self.parroquias:
            return
        pars = [(aid, next((a for a in self.asentamientos if a["id"] == aid), None)) for aid in self.parroquias]
        pars = [(aid, a) for aid, a in pars if a is not None]
        if not pars:
            return
        zona = {aid: [] for aid, _ in pars}
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0:
                continue
            hi, hj = divmod(h.casa, self.nx)
            aid, a = min(pars, key=lambda t: (t[1]["i"] - hi) ** 2 + (t[1]["j"] - hj) ** 2)
            if math.hypot(a["i"] - hi, a["j"] - hj) * self.dx / 1000 > 8:
                continue
            zona[aid].append(h)
            ad = self._adultos(h)
            if not ad:
                continue
            r = float(np.mean([self.p_relig[p] for p in ad]))
            ing = max(0.0, self.ing_ema.get(h.id, 0.0)) * SEM / 12
            d = min(DIEZMO * r * ing, 0.5 * max(0.0, h.dinero))
            if d > 0:
                h.dinero -= d
                par = self.parroquias[aid]
                par["caja"] += d
                par["diezmo_mes"] = par.get("diezmo_mes", 0.0) + d
                par["diezmo_anio"] = par.get("diezmo_anio", 0.0) + d
                self._sumar10("diezmo", d)
        for aid, par in self.parroquias.items():
            # pastoral social: el 30 % de lo recogido en el mes va de una vez a las familias más pobres de la parroquia
            pobres = sorted([h for h in zona.get(aid, []) if h.bienestar < 0.5 or getattr(h, "comida_ratio", 1) < 0.85],
                            key=lambda h: h.bienestar)[:10]
            mes = par.pop("diezmo_mes", 0.0)
            if pobres and mes > 0:
                da = 0.3 * mes
                for h in pobres:
                    h.dinero += da / len(pobres)
                    h.ingreso_sem += da / len(pobres)
                par["caja"] -= da
                par["pastoral_anio"] = par.get("pastoral_anio", 0.0) + da
                par["beneficiarios"] = [h.id for h in pobres]
                self._sumar10("pastoral", da)
            templo = 0.05 * par["caja"]
            par["caja"] -= templo
            self.pool_materiales += templo
            sobra = par["caja"] - 2 * self.sueldos["cura"]
            if sobra <= 0:
                continue
            pobres = sorted([h for h in zona.get(aid, []) if h.bienestar < 0.5 or getattr(h, "comida_ratio", 1) < 0.85],
                            key=lambda h: h.bienestar)[:10]
            if not pobres:
                continue
            reparte = 0.5 * sobra
            for h in pobres:
                h.dinero += reparte / len(pobres)
                h.ingreso_sem += reparte / len(pobres)
            par["caja"] -= reparte
            par["pastoral_anio"] = par.get("pastoral_anio", 0.0) + reparte
            par["beneficiarios"] = [h.id for h in pobres]
            self._sumar10("pastoral", reparte)


    def _sumar10(self, k, v):
        self.f10[k] = self.f10.get(k, 0.0) + v

    # ------------------------------------------------------------------ gobierno
    def _sgp(self):
        """Partes que pone la Nación: (de la nómina de educación, de la de salud, propósito general por habitante al año
        en sueldos de referencia). Cambian cada febrero según la autonomía del municipio (ver _autonomia)."""
        M = self.municipio or {}
        return (M.get("sgp_edu", SGP_EDU), M.get("sgp_sal", SGP_SALUD), M.get("sgp_gen", SGP_GENERAL))

    def _autonomia(self, rec, gasto_pot):
        """Qué tanto puede pagarse el municipio solo: lo que recaudaría con una tasa del 2,5 % (con la eficiencia de
        recaudo que tiene: sin funcionarios cobra la mitad), más una décima parte de lo que tiene guardado, frente a todo lo que cuesta su nómina y su mantenimiento en un año.
        0 = nada (la Nación pone casi todo); 1 o más = se paga solo (la Nación pone el 10 %)."""
        M = self.municipio
        tasa = max(1e-3, self._plataforma()["tasa"])
        base = rec / tasa                                # lo que se gravó el año pasado, con el recaudo que de verdad tiene
        propio = TASA_REF * base + 0.1 * max(0.0, M["tesoro"])
        return propio / max(1.0, gasto_pot)

    def _ajustar_sgp(self, a):
        """Cada febrero la Nación acerca su parte a la meta, a lo sumo 10 puntos por año: con autonomía 0 pone el 95 %
        de educación, el 85 % de salud y todo el propósito general; con autonomía 1, el 10 % y nada de propósito general."""
        M = self.municipio
        a = max(0.0, min(1.0, a))
        a = M["auton_s"] = 0.6 * M.get("auton_s", a) + 0.4 * a      # promedio de varios años: un año bueno no basta
        meta_e = max(SGP_MIN, 0.95 - 0.85 * a)
        meta_s = max(SGP_MIN, 0.85 - 0.75 * a)
        meta_g = SGP_GENERAL * (1 - a)
        e0, s0, g0 = self._sgp()
        paso = lambda v, m, d: v + max(-d / 2, min(d, m - v))       # la Nación se retira despacio y vuelve rápido
        M["sgp_edu"], M["sgp_sal"] = paso(e0, meta_e, SGP_PASO), paso(s0, meta_s, SGP_PASO)
        M["sgp_gen"] = paso(g0, meta_g, SGP_GENERAL * 0.25)
        M["autonomia"] = round(a, 3)
        ult = M.get("sgp_aviso", SGP_EDU)
        if abs(M["sgp_edu"] - ult) >= 0.05:
            M["sgp_aviso"] = M["sgp_edu"]
            sube = M["sgp_edu"] > ult
            self._noticia("estado", f"La Nación {'sube' if sube else 'baja'} sus giros a {M['nombre']}: el municipio "
                                    f"{'puede pagarse menos' if sube else 'ya puede pagarse más'} de lo que cuesta "
                                    f"(autonomía {round(100 * a)} %). Ahora la Nación pone el {round(100 * M['sgp_edu'])} % "
                                    f"de la nómina de educación y el {round(100 * M['sgp_sal'])} % de la de salud.")

    def _cupo_curso(self):
        M = self.municipio
        return int(M.get("cupo_curso", CUPO_NORMA)) if M else CUPO_NORMA

    def _profesores_con(self, cupo):
        return sum(math.ceil(n / cupo) for s in self._sedes() for _, n in s.get("grupos", []))

    def _transferencias_mes(self):
        """La Nación le manda al municipio su parte de la nómina de educación y de salud, y el propósito general."""
        M = self.municipio
        if M is None:
            return
        edu = sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values() if pu["pid"] >= 0 and pu["tipo"] in ("profesor", "director"))
        sal = sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values() if pu["pid"] >= 0 and pu["tipo"] in ("medico", "enfermero"))
        pob = sum(1 for v in self.p_vivo if v)
        se, ss, sg = self._sgp()
        t = se * edu + ss * sal + sg * self.sueldo_ref * pob / 12
        self._sumar10("giro_edu", se * edu)
        self._sumar10("giro_sal", ss * sal)
        self._sumar10("giro_gen", sg * self.sueldo_ref * pob / 12)
        M["tesoro"] += t
        M["transfer_anio"] = M.get("transfer_anio", 0.0) + t
        self._sumar10("transferencias", t)

    def _plataforma(self):
        if self.gob and self.gob.get("partido") in PARTIDOS:
            return PARTIDOS[self.gob["partido"]]
        return {"tasa": 0.02, "nomina": 1.0, "subsidio": 0.0, "deuda": 0.5}

    def _eficiencia(self):
        """Fracción del impuesto que de verdad se recauda: la mitad sin funcionarios; completa con uno por cada 150
        familias (el Movimiento Tecnócrata recauda 15 % más)."""
        alc = next((s for s in self.servicios if s["tipo"] == "alcaldia"), None)
        f = 0
        if alc is not None:
            f = sum(1 for pu in self._puestos_de("funcionario", ("serv", self._sid(alc))) if pu["pid"] >= 0)
        hog = sum(1 for h in self.hogares.values() if h.vivo)
        e = 0.5 + 0.5 * min(1.0, f / max(1.0, hog / 150))
        if self.gob and self.gob.get("partido") == "tecnocrata":
            e *= 1.15
        return min(1.0, e)

    def _tasa_impuesto(self):
        """La tasa del partido del alcalde por la eficiencia del recaudo (se recalcula una vez al mes)."""
        t = getattr(self, "_tasa_c", None)
        if t is None or t[0] != self.semana // 4:
            t = (self.semana // 4, self._plataforma()["tasa"] * self._eficiencia())
            self._tasa_c = t
        return t[1]

    def _nomina_mes(self, solo_muni=True):
        return sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values()
                   if pu["pid"] >= 0 and (pu["emp"] == "muni" or not solo_muni))

    def _reserva_nomina(self):
        """Lo que el municipio guarda para pagar la nómina antes de gastar en caminos: tres meses de su parte."""
        M = self.municipio
        if M is None:
            return 0.0
        edu = sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values() if pu["pid"] >= 0 and pu["tipo"] in ("profesor", "director"))
        sal = sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values() if pu["pid"] >= 0 and pu["tipo"] in ("medico", "enfermero"))
        se, ss, _ = self._sgp()
        propia = self._nomina_mes() - se * edu - ss * sal
        return 3 * max(0.0, propia)

    def _adultos_todos(self):
        return [p for p in range(len(self.p_vivo)) if self.p_vivo[p] and self.edad(p) >= 18 and self.p_preso[p] <= self.semana]

    def _simpatia(self, p, k):
        def azar(q):
            x = (q * 2654435761 + (list(PARTIDOS).index(k) + 1) * 40503 + 12345) % 4294967296
            x = (x ^ (x >> 15)) * 2246822519 % 4294967296
            return (x ^ (x >> 13)) / 4294967296.0 - 0.5
        padres = [q for q in (self.p_padre[p], self.p_madre[p]) if q is not None and q >= 0] if hasattr(self, "p_padre") else []
        v = azar(p)
        if padres:
            v = 0.4 * v + 0.6 * sum(azar(q) for q in padres) / len(padres)
        return 0.4 * v

    def _utilidad(self, p, h, base):
        """Lo que la persona espera ganar o perder al año con cada partido, en sueldos anuales de referencia: el impuesto
        sobre el ingreso de su casa, el subsidio si es pobre, la probabilidad de un puesto si es bachiller sin trabajo y
        la estabilidad del suyo si es empleado público. Más unos pocos sesgos de valores: la religiosidad, la edad, el
        campo o el pueblo y los años de escuela."""
        W = 12 * self.sueldo_ref
        ing = max(0.0, self.ing_ema.get(h.id, 0.0)) * SEM
        pobre = h.bienestar < 0.5 or ing < 0.5 * W
        out = {}
        r, e, esc = self.p_relig[p], self.edad(p), self.p_esc[p]
        urb = self._urbano(h)
        empleado = self.p_cargo[p] >= 0 and self.puestos.get(self.p_cargo[p], {}).get("emp") == "muni"
        dueno = any(self.p_oficio[q] == "tendero" for q in h.miembros if self.p_vivo[q])
        for k, P in PARTIDOS.items():
            u = -P["tasa"] * ing / W
            if pobre:                                    # la promesa de subsidio pesa, pero con tope: nadie cree que le
                u += P["subsidio"] * min(0.5, base["subsidio_pp"] / W)   # van a dar más de medio año de sueldo
            if esc >= GRADOS and self.p_cargo[p] < 0:
                u += 0.1 * (P["nomina"] - 1.0) * SUELDO_X["funcionario"]
            if empleado:
                u += 0.3 * (P["nomina"] - 1.0) * SUELDO_X["funcionario"]
            # valores
            u += {"cristiano": 0.5, "conservador": 0.3, "socialista": -0.3}.get(k, 0.0) * (r - 0.6)
            if e >= 55:
                u += 0.15 if k == "conservador" else 0.0
            u += (0.10 if k in ("liberal", "tecnocrata") else 0.0) if urb else (0.08 if k == "conservador" else 0.0)
            u += 0.25 * (esc - base.get("esc_media", 0.4 * GRADOS)) / GRADOS if k == "tecnocrata" else 0.0   # frente al promedio
            if dueno and k == "liberal":
                u += 0.12
            # simpatía propia por cada partido (la familia, el gamonal, el amigo): fija para cada persona, de -0,2 a 0,2,
            # parecida a la de sus padres; sin ella, una sola cuenta económica arrastraba a todo el pueblo al mismo lado
            u += self._simpatia(p, k)
            out[k] = u
        return out

    def _elecciones(self, motivo):
        M = self.municipio
        alc = next((s for s in self.servicios if s["tipo"] == "alcaldia"), None)
        if M is None:
            return
        adultos = self._adultos_todos()
        if len(adultos) < 10:
            return
        hog = {p: self.hogares.get(self.p_hogar[p]) for p in adultos}
        n_pob = sum(1 for h in self.hogares.values() if h.vivo and h.bienestar < 0.5) or 1
        rec = float(sum(self.series.get("recaudo", [])[-SEM:]))
        base = {"subsidio_pp": max(rec, M["tesoro"] * 0.2) / n_pob,
                "esc_media": float(np.mean([self.p_esc[p] for p in adultos])) if adultos else 0.4 * GRADOS}
        U = {p: self._utilidad(p, hog[p], base) for p in adultos if hog[p] is not None}
        # partidos: existen los que preferiría (sin azar) al menos el 8 % de los adultos; siempre al menos dos
        pref = {}
        for p, u in U.items():
            k = max(u, key=u.get)
            pref[k] = pref.get(k, 0) + 1
        tot = max(1, len(U))
        previos = set(self.gob["activos"]) if self.gob else set()
        activos = [k for k in PARTIDOS if pref.get(k, 0) / tot >= 0.08 or (k in previos and pref.get(k, 0) / tot >= 0.04)]
        for k in sorted(PARTIDOS, key=lambda k: -pref.get(k, 0)):
            if len(activos) >= 2:
                break
            if k not in activos:
                activos.append(k)
        nuevos = [k for k in activos if k not in previos]
        # candidatos: el de más prestigio que prefiere cada partido, mayor de edad y sin antecedentes
        riq = sorted(self.hogares.values(), key=lambda h: h.dinero + getattr(h, "ahorro", 0.0))
        rango = {h.id: k / max(1, len(riq) - 1) for k, h in enumerate(riq)}

        def prestigio(p):
            e = self.edad(p)
            return self.p_esc[p] / GRADOS + 0.6 * rango.get(self.p_hogar[p], 0) + (0.3 if 30 <= e <= 65 else 0) \
                + (0.2 if self.p_cargo[p] >= 0 else 0) + 0.15 * float(self.rng.random())
        miembros = {k: [] for k in activos}
        for p, u in U.items():
            k = max(activos, key=lambda k_: u[k_])
            if not self.p_antec[p] and self.puestos.get(self.p_cargo[p], {}).get("tipo") not in ("capitan", "cura"):
                miembros[k].append(p)
        cand = {k: max(v, key=prestigio) for k, v in miembros.items() if v}
        activos = [k for k in activos if k in cand]
        if not activos:
            return
        # votación: cada adulto vota (o no) por el partido que más le conviene, con algo de azar
        votos = {k: 0 for k in activos}
        votantes = 0
        orden_p = list(PARTIDOS)
        por_casa = {}                                    # casa -> [votos por partido (en el orden de PARTIDOS)..., abstención]
        por_persona = {}                                 # persona -> partido ("" = no votó)
        for p, u in U.items():
            h = hog[p]
            fila = por_casa.setdefault(int(h.casa), [0] * (len(orden_p) + 1)) if h.casa >= 0 else None
            sale = 0.45 + 0.35 * self.p_esc[p] / GRADOS + (0.1 if self._urbano(h) else 0.0)
            if self.rng.random() > sale:
                por_persona[int(p)] = ""
                if fila is not None:
                    fila[-1] += 1
                continue
            votantes += 1
            k = max(activos, key=lambda k_: 4.0 * u[k_] + float(self.rng.gumbel()) * 0.35)
            votos[k] += 1
            por_persona[int(p)] = k
            if fila is not None:
                fila[orden_p.index(k)] += 1
        if votantes == 0:
            return
        gana = max(votos, key=votos.get)
        alcalde = cand[gana]
        # concejo: 3 más uno por cada 100 adultos, hasta 21, repartido por D'Hondt
        n_c = int(min(21, 3 + len(adultos) // 100))
        sillas = {k: 0 for k in activos}
        for _ in range(n_c):
            k = max(activos, key=lambda k_: votos[k_] / (sillas[k_] + 1))
            sillas[k] += 1
        concejo = []
        for k in activos:
            lista = sorted([p for p in miembros[k] if p != alcalde], key=prestigio, reverse=True)[:sillas[k]]
            concejo += [(int(p), k) for p in lista]
        # el alcalde deja su puesto anterior y ocupa el de alcalde
        if self.gob and self.gob.get("alcalde", -1) >= 0:
            for pu in self.puestos.values():
                if pu["tipo"] == "alcalde" and pu["pid"] >= 0:
                    self._despedir(pu, "termina su periodo" if motivo == "periodo" else "lo saca el concejo")
        for q in range(len(self.p_oficio)):
            if self.p_oficio[q] == "concejal":
                self.p_oficio[q] = ""
        if self.p_cargo[alcalde] >= 0 and self.p_cargo[alcalde] in self.puestos:
            self._despedir(self.puestos[self.p_cargo[alcalde]], "lo eligen alcalde")
        sede = ("serv", self._sid(alc)) if alc is not None else ("asent", M["cabecera"])
        for pu in list(self.puestos.values()):
            if pu["tipo"] == "alcalde" and pu["sede"] != sede:
                self._quitar_puesto(pu, "cambia la sede")
        self._ajustar_puestos("alcalde", "muni", sede, 1)
        pu_a = self._puestos_de("alcalde", sede)[0]
        if pu_a["pid"] >= 0:
            self._despedir(pu_a, "termina su periodo")
        self._ocupar(pu_a, alcalde)
        for p, k in concejo:
            if self.p_oficio[p] == "":
                self.p_oficio[p] = "concejal"
        hist = (self.gob or {}).get("historial", [])
        res = {"semana": self.semana, "motivo": motivo, "votos": votos, "votantes": votantes, "adultos": len(adultos),
               "alcalde": int(alcalde), "partido": gana, "sillas": sillas, "candidatos": {k: int(v) for k, v in cand.items()},
               "mapa": [[c_] + v_ for c_, v_ in por_casa.items()], "orden": orden_p}
        hist.append(res)
        # el voto de cada persona en las últimas elecciones (para su ficha): {semana: {persona: partido}}
        vp = getattr(self, "votos_persona", {})
        vp[self.semana] = por_persona
        self.votos_persona = {k_: vp[k_] for k_ in sorted(vp)[-6:]}
        f_prev = (self.gob or {}).get("funcionarios", 1)
        self.gob = {"partido": gana, "alcalde": int(alcalde), "concejo": concejo, "activos": activos, "historial": hist[-12:],
                    "proxima": self.semana + PERIODO_SEM, "funcionarios": f_prev, "ultima": res}
        for k in nuevos:
            self._noticia("politica", f"Nace el {NOMBRE_PARTIDO[k]}: lo apoya el {100 * pref.get(k, 0) / tot:.0f} % de los adultos.")
        for k in previos:
            if k not in activos:
                self._noticia("politica", f"El {NOMBRE_PARTIDO[k]} no se presenta: ya casi nadie lo prefiere "
                                          f"({100 * pref.get(k, 0) / tot:.0f} % de los adultos).")
        corto = lambda k: NOMBRE_PARTIDO[k].split(' ', 1)[1] if ' ' in NOMBRE_PARTIDO[k] else k
        txt = ", ".join(f"{corto(k)} {100 * v / votantes:.0f} %" for k, v in sorted(votos.items(), key=lambda kv: -kv[1]))
        x, y = self._xy_serv(alc) if alc is not None else (None, None)
        el_nuevo = "la nueva alcaldesa" if self.p_sexo[alcalde] == 1 else "el nuevo alcalde"
        self._noticia("politica", f"{'Elecciones' if motivo == 'periodo' else 'Elecciones anticipadas'}: {self.p_nombre[alcalde]} "
                                  f"({NOMBRE_PARTIDO[gana]}) es {el_nuevo} de {M['nombre']}. Votos: {txt}. Votó el "
                                  f"{100 * votantes / len(adultos):.0f} %. Concejo de {n_c}.", x, y)
        self._noticias_eleccion(res, hist[:-1], corto, x, y)

    def _noticias_eleccion(self, res, antes, corto, x, y):
        """Lo que deja cada elección, además del ganador: si el partido repite o cambia, el margen, el nuevo concejo y
        cómo votó cada pueblo (y el campo)."""
        votos, gana, tot = res["votos"], res["partido"], max(1, res["votantes"])
        orden = sorted(votos, key=lambda k: -votos[k])
        seguidas = 1
        for h_ in reversed(antes):
            if h_.get("partido") != gana:
                break
            seguidas += 1
        margen = 100 * (votos[orden[0]] - (votos[orden[1]] if len(orden) > 1 else 0)) / tot
        if antes and antes[-1].get("partido") != gana:
            self._noticia("politica", f"Cambio de gobierno: el {NOMBRE_PARTIDO[gana]} le quita la alcaldía al "
                                      f"{NOMBRE_PARTIDO[antes[-1]['partido']]}.", x, y)
        elif seguidas >= 2:
            self._noticia("politica", f"El {NOMBRE_PARTIDO[gana]} gana por {['', '', 'segunda', 'tercera', 'cuarta', 'quinta'][seguidas] if seguidas <= 5 else str(seguidas) + 'ª'}"
                                      f" vez seguida.", x, y)
        if len(orden) > 1 and margen < 3:
            self._noticia("politica", f"Elección reñida: el {corto(orden[0])} le saca al {corto(orden[1])} apenas "
                                      f"{votos[orden[0]] - votos[orden[1]]} voto{'' if votos[orden[0]] - votos[orden[1]] == 1 else 's'} "
                                      f"({f'{margen:.1f}'.replace('.', ',')} puntos).", x, y)
        sil = res.get("sillas", {})
        plural = {"Conservador": "conservadores", "Liberal": "liberales"}
        partes = [f"{v} {corto(k).lower() if v == 1 else plural.get(corto(k), corto(k).lower() + 's')}"
                  for k, v in sorted(sil.items(), key=lambda kv: -kv[1]) if v]
        if partes:
            n_c = sum(sil.values())
            mayoria = next((k for k, v in sil.items() if 2 * v > n_c), None)
            alc_ = "la alcaldesa" if self.p_sexo[res["alcalde"]] == 1 else "el alcalde"
            cola = (f"el {corto(mayoria)} tiene mayoría" if mayoria == gana else
                    f"{alc_} gobierna con el concejo en contra (mayoría del {corto(mayoria)})" if mayoria else
                    f"nadie tiene mayoría: {alc_} tendrá que negociar")
            self._noticia("politica", f"El nuevo concejo: {', '.join(partes)}; {cola}.", x, y)
        # cómo votó cada pueblo (con el mapa de esta elección)
        try:
            V = self.votos_mapa(-1)
        except Exception:
            V = None
        if V and len(V.get("pueblos", [])) >= 2:
            trozos = []
            for pu in sorted(V["pueblos"], key=lambda q: -sum(q["votos"].values())):
                n = sum(pu["votos"].values())
                if n < 5:
                    continue
                kg = max(pu["votos"], key=pu["votos"].get)
                trozos.append(f"{pu['nombre']}, {corto(kg)} ({100 * pu['votos'][kg] / n:.0f} %)")
            if len(trozos) >= 2:
                distintos = len({t.split(', ')[1].split(' (')[0] for t in trozos})
                self._noticia("politica", f"Así votaron los pueblos: {'; '.join(trozos)}."
                                          + (" El territorio está partido." if distintos >= 2 else ""), x, y)

    def _gobierno_mes(self):
        M = self.municipio
        if M is None:
            return
        if self.gob is None or self.semana >= self.gob.get("proxima", 0):
            self._elecciones("periodo")
            return
        # dos meses antes, la campaña
        g = self.gob
        if 0 < g.get("proxima", 0) - self.semana <= 9 and g.get("campana") != g.get("proxima"):
            g["campana"] = g["proxima"]
            act = [k for k in g.get("activos", [])]
            if act:
                quien = self.p_nombre[g["alcalde"]] if g.get("alcalde", -1) >= 0 else "el alcalde"
                self._noticia("politica", f"Arranca la campaña para la alcaldía de {M['nombre']}: se presentan "
                                          f"{len(act)} partidos ({', '.join(NOMBRE_PARTIDO[k] for k in act)}). El "
                                          f"{NOMBRE_PARTIDO[g['partido']]}, de {quien}, defiende su gestión.")
        # el alcalde se murió, se fue o está preso: elecciones anticipadas
        a = self.gob.get("alcalde", -1)
        if a >= 0 and (not self.p_vivo[a] or self.p_preso[a] > self.semana):
            if g.get("vacante_avisada") != a:
                g["vacante_avisada"] = a
                por = "muere" if not self.p_vivo[a] else "cae preso"
                self._noticia("politica", f"El alcalde {self.p_nombre[a]} {por}: habrá elecciones anticipadas en {M['nombre']}.")
            self._elecciones("vacante")
            return
        # concejales que ya no están
        self.gob["concejo"] = [(p, k) for p, k in self.gob["concejo"] if self.p_vivo[p]]

    def _deterioro_caminos(self):
        """Si el año pasado el municipio no alcanzó a pagar más de una cuarta parte del mantenimiento, los caminos se
        gastan: los tramos carreteables o de carretera con menos tráfico por peso de mantenimiento bajan un nivel, hasta que
        lo que dejan de costar al año cubre lo que faltó. Así la red se acomoda a lo que el municipio puede sostener."""
        M = self.municipio
        falta, M["mant_falta"] = M.get("mant_falta", 0.0), 0.0
        if falta > 0.25 * max(1.0, M.get("costo_anual", 0.0)):
            self._bajar_caminos(falta, "Sin plata para mantenerlos")

    def _bajar_caminos(self, falta, motivo):
        """Baja un nivel los tramos carreteables o de carretera con menos tráfico por peso de mantenimiento hasta ahorrar
        'falta' al año. Devuelve lo ahorrado."""
        M = self.municipio
        if not hasattr(self, "trazados"):
            return 0.0
        import territorio5 as T5
        cand = sorted([(t.get("trafico", 0.0) / max(1e-6, T5.MANT_KM[t["nivel"]] * t["largo_km"]), tid, t)
                       for tid, t in self._abiertos().items()
                       if t["nivel"] >= 3 and not t.get("tren") and not t.get("acceso") and not t.get("mejorando")],
                      key=lambda c: c[0])
        ahorro, bajan = 0.0, []
        for _, tid, t in cand:
            if ahorro >= falta:
                break
            ahorro += (T5.MANT_KM[t["nivel"]] - T5.MANT_KM[t["nivel"] - 1]) * t["largo_km"]
            t["nivel"] -= 1
            t["deteriorado"] = self.semana
            bajan.append(t)
            self._red_cambio(t["xy"])
        if bajan:
            self._recalcular_transporte()
            km = sum(t["largo_km"] for t in bajan)
            M["costo_anual"] = max(0.0, M.get("costo_anual", 0.0) - ahorro)
            M["km_deteriorados"] = M.get("km_deteriorados", 0.0) + km
            self._noticia("caminos", f"{motivo}, se deterioran {len(bajan)} tramos de camino ({km:.1f} km) "
                                     f"en {M['nombre']}: bajan de nivel y ahora cuestan ${_miles(ahorro)} menos al año.")
        return ahorro

    def _presupuesto(self):
        """Cada febrero: el concejo aprueba el presupuesto. Gastos: la nómina del municipio (menos lo que manda la
        Nación) y el mantenimiento. Ingresos: lo recaudado el año anterior. Si no alcanza: primero menos funcionarios
        (hasta uno), después un préstamo si la mayoría del concejo es de partidos que aceptan deuda, después solo los
        policías mínimos y, al final, se cierra la inspección o la cárcel. Si sobra, la plataforma decide cuántos
        funcionarios más y cuánto subsidio. Después se vota la moción de censura."""
        M = self.municipio
        if M is None or self.gob is None:
            return
        P = self._plataforma()
        hog = sum(1 for h in self.hogares.values() if h.vivo)
        rec = float(sum(self.series.get("recaudo", [])[-SEM:]))
        self._deterioro_caminos()
        # acuerdo de reestructuración (como la Ley 550): con una deuda de más de tres años de recaudo, el banco congela los
        # intereses y el municipio solo abona capital, hasta que la deuda baje de año y medio de recaudo
        d_ = M.get("deuda", 0.0)
        if not M.get("acuerdo") and d_ > 3 * max(rec, 100):
            M["acuerdo"] = True
            self._noticia("estado", f"{M['nombre']} entra en acuerdo de reestructuración: debe ${_miles(d_)}, más de tres años "
                                    f"de lo que recauda. El banco le congela los intereses y el municipio solo abona capital.")
        elif M.get("acuerdo") and d_ < 1.5 * max(rec, 100):
            M["acuerdo"] = False
            self._noticia("estado", f"{M['nombre']} sale del acuerdo de reestructuración: la deuda ya es manejable.")
        edu = sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values() if pu["tipo"] in ("profesor", "director"))
        sal = sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values() if pu["tipo"] in ("medico", "enfermero"))
        pob = sum(1 for v in self.p_vivo if v)
        mant = M.get("costo_anual", 0.0)
        # cuánto se puede pagar solo el municipio y, con eso, cuánto pone la Nación este año
        meta0 = max(1, round(P["nomina"] * max(1.0, hog / 150)))
        gasto_pot = 12 * sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values()
                             if pu["emp"] == "muni" and pu["tipo"] != "funcionario") \
            + 12 * meta0 * self.sueldos["funcionario"] + mant
        self._ajustar_sgp(self._autonomia(rec, gasto_pot))
        se, ss, sg = self._sgp()
        transf = 12 * (se * edu + ss * sal) + sg * self.sueldo_ref * pob
        import territorio6 as T6                         # la cuota del año de la deuda también es gasto
        d_ = M.get("deuda", 0.0)
        tm = 0.0 if M.get("acuerdo") else self._tasa_muni_mes()
        servicio_deuda = min(d_ * (1 + 12 * tm), 12 * d_ * (tm + T6.AMORT_MUNI)) if d_ > 0 else 0.0

        def gasto(nf, pol_min=False):
            g = 0.0
            for pu in self.puestos.values():
                if pu["emp"] != "muni" or pu["tipo"] == "funcionario":
                    continue
                if pol_min and pu["tipo"] == "policia":
                    continue
                g += 12 * self.sueldos[pu["tipo"]]
            g += 12 * nf * self.sueldos["funcionario"]
            return g + mant + servicio_deuda
        ingreso = rec + transf + 0.3 * max(0.0, M["tesoro"])
        meta = max(1, round(P["nomina"] * max(1.0, hog / 150)))
        nf = meta
        while nf > 1 and gasto(nf) > ingreso:
            nf -= 1
        deficit = gasto(nf) - ingreso
        decision = []
        if deficit > 0:                                   # antes de recortar o pedir prestado, se gasta lo ahorrado
            ahorros = max(0.0, 0.7 * M["tesoro"] - self._reserva_nomina() - 200)
            deficit -= min(deficit, ahorros)
        self.recorte_policia = False
        if deficit > 0:
            sillas_deuda = sum(1 for _, k in self.gob["concejo"] if PARTIDOS[k]["deuda"] > 0)
            if sillas_deuda * 2 > len(self.gob["concejo"]) and M.get("deuda", 0.0) < 1.5 * max(rec, 100) \
                    and deficit >= max(100.0, 0.03 * gasto(nf)):  # no se pide prestado para un hueco chico
                self._prestamo_muni(deficit)
                decision.append(f"pide prestados ${_miles(deficit)}")
                deficit = 0
        if deficit > 0:                                   # amontonar los cursos: menos profesores, más repitencia
            cupo0 = cupo = self._cupo_curso()
            p0, ahorro = self._profesores_con(cupo0), 0.0
            costo_prof = 12 * self.sueldos["profesor"] * (1 - se)
            while cupo < CUPO_TOPE and ahorro < deficit:
                cupo += 5
                ahorro = (p0 - self._profesores_con(cupo)) * costo_prof
            while cupo > cupo0 and self._profesores_con(cupo - 5) == self._profesores_con(cupo):
                cupo -= 5                                 # solo hasta donde de verdad sobra un profesor
            if cupo > cupo0 and ahorro > 0:
                M["cupo_curso"] = cupo
                for sd in self._sedes():
                    self._repartir_cursos(sd)
                deficit -= ahorro
                decision.append(f"amontona los cursos hasta {cupo} alumnos por profesor ({p0 - self._profesores_con(cupo)} profesores menos)")
        if deficit > 0 and M.get("enf_frac", 1.0) > 0.5:  # la mitad de los enfermeros
            ahorro = 0.5 * sum(12 * self.sueldos["enfermero"] for pu in self.puestos.values() if pu["tipo"] == "enfermero") * (1 - ss)
            M["enf_frac"] = 0.5
            deficit -= ahorro
            decision.append("deja la mitad de los enfermeros")
        if deficit > 0:                                   # dejar de mantener los caminos más caros y menos usados
            ahorro = self._bajar_caminos(deficit, "El concejo deja de mantenerlos")
            if ahorro > 0:
                deficit -= ahorro
                mant -= ahorro
                decision.append(f"deja de mantener caminos (ahorra ${_miles(ahorro)} al año)")
        if deficit > 0:
            self.recorte_policia = True
            decision.append("deja solo un policía por estación")
            deficit = gasto(nf, True) - ingreso
        if deficit > 0:
            for t in ("inspeccion", "carcel"):
                s = next((s for s in self.servicios if s["tipo"] == t), None)
                if s is not None:
                    self._cerrar_servicio(s)
                    decision.append(f"cierra la {T2.SERVICIOS[t][0]}")
                    deficit -= 12 * self.sueldos["policia"] + T2.SERVICIOS[t][2]
                    if deficit <= 0:
                        break
        # si sobra, primero se deshace lo recortado: los enfermeros y, de a 5 alumnos, el hacinamiento (con un mes de
        # nómina guardado basta para esto)
        sobra = M["tesoro"] - self._reserva_nomina() / 3 - 200
        if deficit <= 0 and not decision and sobra > 0:
            if M.get("enf_frac", 1.0) < 1.0:
                M["enf_frac"] = 1.0
                decision.append("vuelve a contratar todos los enfermeros")
            cupo = self._cupo_curso()
            while cupo > CUPO_NORMA:
                extra = (self._profesores_con(cupo - 5) - self._profesores_con(cupo)) * 12 * self.sueldos["profesor"] * (1 - se)
                if extra > 0.5 * sobra:
                    break
                cupo -= 5
                sobra -= extra
            if cupo < self._cupo_curso():
                M["cupo_curso"] = cupo
                for sd in self._sedes():
                    self._repartir_cursos(sd)
                decision.append(f"descongestiona los cursos: hasta {cupo} alumnos por profesor")
        sobra = M["tesoro"] - self._reserva_nomina() - 200
        # subsidio de la plataforma: una parte de lo que sobra va a las familias más pobres
        if P["subsidio"] > 0 and sobra > 0 and deficit <= 0 and not decision:   # nada de subsidio con plata prestada
            pobres = sorted([h for h in self.hogares.values() if h.vivo and h.bienestar < 0.5], key=lambda h: h.bienestar)[:max(1, hog // 10)]
            if pobres:
                monto = min(P["subsidio"] * sobra, len(pobres) * 3 * self.sueldo_ref)   # hasta 3 sueldos por familia
                for h in pobres:
                    h.dinero += monto / len(pobres)
                    h.ingreso_sem += monto / len(pobres)
                M["tesoro"] -= monto
                M["gasto_anio"] = M.get("gasto_anio", 0.0) + monto
                self._sumar("gasto_municipal", monto)
                self._sumar10("subsidio", monto)
                decision.append(f"reparte ${_miles(monto)} de subsidio entre {len(pobres)} familias pobres")
        self.gob["funcionarios"] = int(nf)
        M["presupuesto"] = {"anio": self.semana // SEM, "recaudo": round(rec, 1), "transferencias": round(transf, 1),
                            "autonomia": M.get("autonomia"), "sgp_edu": round(100 * se), "sgp_sal": round(100 * ss),
                            "sgp_gen": round(sg * self.sueldo_ref * pob, 1), "cupo_curso": self._cupo_curso(),
                            "enfermeros_mitad": M.get("enf_frac", 1.0) < 1.0,
                            "nomina": round(gasto(nf) - mant - servicio_deuda, 1), "mantenimiento": round(mant, 1),
                            "deuda_servicio": round(servicio_deuda, 1), "funcionarios": int(nf),
                            "decisiones": decision}
        M["transfer_anio"] = 0.0
        M["nomina_anio"] = 0.0
        M["atraso_anio"] = M.pop("atraso", 0.0)
        if decision:
            alc = next((s for s in self.servicios if s["tipo"] == "alcaldia"), None)
            self._noticia("estado", f"El concejo de {M['nombre']} aprueba el presupuesto: " + "; ".join(decision) + ".",
                          *(self._xy_serv(alc) if alc else (None, None)))
        self._censura(deficit > 0)

    def _cerrar_servicio(self, s):
        for pu in list(self.puestos.values()):
            if pu["sede"] == ("serv", s.get("sid")):
                self._quitar_puesto(pu, "cierran el servicio")
        if s in self.servicios:
            self.servicios.remove(s)
        self.cerrados = getattr(self, "cerrados", {})
        self.cerrados[(s["tipo"], s.get("asent"))] = self.semana + 2 * SEM
        for h in self.hogares.values():
            if h.vivo and h.casa >= 0:
                h.serv = self._servicios_cerca(h.casa)

    def _censura(self, en_rojo):
        """Moción de censura: cada concejal de otro partido vota sacar al alcalde con una probabilidad que sube con el
        hambre y con las cuentas en rojo; con 3/4 del concejo, se va y hay elecciones."""
        g = self.gob
        if not g or not g["concejo"]:
            return
        hambre = self.series["hambre_pct"][-1] if self.series.get("hambre_pct") else 0.0
        pr = 0.1 + 0.5 * min(1.0, hambre / 30) + (0.3 if en_rojo else 0.0)
        si = sum(1 for _, k in g["concejo"] if k != g["partido"] and self.rng.random() < pr)
        if si * 4 >= 3 * len(g["concejo"]) and len(g["concejo"]) >= 3:
            M = self.municipio
            self._noticia("politica", f"El concejo saca al alcalde {self.p_nombre[g['alcalde']]}: {si} de {len(g['concejo'])} "
                                    f"concejales votan la censura. Habrá elecciones.")
            self._elecciones("censura")

    # ------------------------------------------------------------------ bancos: accionistas y cajeros
    def _acciones(self, b):
        if "acc" not in b:
            if b["tipo"] == "estado":
                b["acc"] = {"nacion": 1.0}
            elif b.get("dueno") is not None:
                b["acc"] = {str(b["dueno"]): 1.0}
            else:
                b["acc"] = {"x": 1.0}
        return b["acc"]

    def _bancos_mes10(self):
        for b in self.bancos:
            if b["vivo"]:
                self._acciones(b)

    def _bancos_anio(self):
        """Las familias prestamistas de la zona compran las acciones que tiene la gente de afuera (a su valor en libros),
        hasta con un cuarto de su plata. Si el banco está corto de capital y le piden más crédito del que da, emite
        acciones nuevas que también compran ellas (esa plata entra a sus reservas)."""
        prest = [h for h in self.hogares.values() if h.vivo and getattr(h, "presta", False) and h.casa >= 0]
        for b in self.bancos:
            if not b["vivo"] or b["tipo"] == "estado":
                continue
            acc = self._acciones(b)
            K = max(1.0, self._capital(b))
            cerca = [h for h in prest if self._dist_km(h, b["i"], b["j"]) < 6]
            self.rng.shuffle(cerca)
            for h in cerca:
                x = acc.get("x", 0.0)
                if x <= 0.01:
                    break
                monto = min(0.25 * h.dinero, x * K)
                if monto < 0.02 * K:
                    continue
                h.dinero -= monto
                frac = monto / K
                acc["x"] = x - frac
                acc[str(h.id)] = acc.get(str(h.id), 0.0) + frac
                h.historia.append((self.semana, f"Compra acciones de {b['nombre']} por ${_miles(monto)}."))
            L = self._cartera(b)
            if b.get("tension", 0.0) > 0.3 and K < 0.12 * max(L, 1.0):
                for h in cerca[:3]:
                    monto = 0.2 * h.dinero
                    if monto < 0.02 * K:
                        continue
                    h.dinero -= monto
                    K2 = K + monto
                    for k in list(acc):
                        acc[k] *= K / K2
                    acc[str(h.id)] = acc.get(str(h.id), 0.0) + monto / K2
                    b["R"] += monto
                    K = K2
            tot = sum(acc.values()) or 1.0
            for k in list(acc):
                acc[k] /= tot
                if acc[k] < 1e-4:
                    del acc[k]

    def _sueldos_banco(self, b):
        return sum(self.sueldos["cajero"] for pu in self._puestos_de("cajero", ("banco", b["id"])) if pu["pid"] >= 0)

    def _dividendo(self, b, monto):
        """Reparte un dividendo entre los accionistas del banco (lo de afuera sale del territorio)."""
        for k, f in self._acciones(b).items():
            if k in ("x", "nacion"):
                continue
            h = self.hogares.get(int(k))
            if h is not None and h.vivo:
                h.dinero += monto * f
                h.ingreso_sem += monto * f

    # ------------------------------------------------------------------ tiendas
    def _precio_import(self, h, g, flete_local):
        """Precio de un bien de afuera para la casa h: precio de afuera más el margen de las tiendas de su zona y el flete
        hasta el mercado; sin tienda en la zona, el margen de comprar en la puerta y el flete hasta allá."""
        z = h.mercado
        if any(t["zona"] == z for t in self.tiendas.values()):
            m = self.margen_zona.get(z, 0.25)
            return self.p_ext[g] * (1 + m) + flete_local
        k = 5 if g == "herramientas" else 1
        return self.p_ext[g] * (1 + MARGEN_SIN_TIENDA) + self._cpuerta(h.casa) * k * self.E["bienes"][g].get("kg_unidad", 1.0)

    def _registrar_compra(self, h, g, q):
        if q <= 0:
            return
        z = h.mercado
        d = self.imp_zona.setdefault(z, {"valor": 0.0, "kg": 0.0, "rubros": {}})
        v = q * self.p_ext[g]
        d["valor"] += v
        d["kg"] += q * self.E["bienes"][g].get("kg_unidad", 1.0)
        r = RUBRO.get(g, "otros")
        d["rubros"][r] = d["rubros"].get(r, 0.0) + v

    def _tiendas_mes(self):
        """Cada tienda se lleva su parte del margen de las compras de su zona (por su tamaño: el tendero y hasta dos
        ayudantes de la casa) y paga el flete desde la puerta. El margen sube si la demanda supera lo que las tiendas
        alcanzan a atender y baja si sobran tiendas. Entra una tienda nueva cuando lo que ganaría supera lo que gana la
        familia; cierra la que pierde seis meses seguidos."""
        imp, self.imp_zona = self.imp_zona, {}
        tarifa = self._tarifa() if hasattr(self, "_tarifa") else 1.0
        por_z = {}
        for t in list(self.tiendas.values()):
            h = self.hogares.get(t["hid"])
            p = t["pid"]
            if h is None or not h.vivo or not self.p_vivo[p] or self.p_hogar[p] != h.id or self.p_preso[p] > self.semana:
                self._cerrar_tienda(t, "el tendero ya no está")
                continue
            t["zona"] = h.mercado
            t["casa"] = h.casa
            self._ayudantes(t, h)
            por_z.setdefault(t["zona"], []).append(t)
        zonas = set(por_z) | set(imp)
        for z in zonas:
            d = imp.get(z, {"valor": 0.0, "kg": 0.0, "rubros": {}})
            ts = por_z.get(z, [])
            m = self.margen_zona.get(z, 0.25)
            if ts:
                cap = sum(1 + 0.6 * len(t["ayudantes"]) for t in ts) * CAP_TIENDA * self.sueldo_ref
                m = float(np.clip(m * (1 + 0.25 * (d["valor"] / max(cap, 1.0) - 1)), MARGEN_MIN, MARGEN_MAX))
                self.margen_zona[z] = m
                peso = sum(1 + 0.6 * len(t["ayudantes"]) for t in ts)
                for t in ts:
                    f = (1 + 0.6 * len(t["ayudantes"])) / peso
                    bruto = f * d["valor"] * m
                    flete = f * d["kg"] * self._cpuerta(t["casa"]) / max(tarifa, 1e-9) * tarifa
                    neto = bruto - flete
                    h = self.hogares[t["hid"]]
                    h.dinero += neto
                    h.ingreso_sem += neto
                    self.pool_transporte += max(0.0, flete)
                    t["ventas_mes"] = d["valor"] * f
                    t["ganancia_mes"] = neto
                    t["rubros"] = {k: v * f for k, v in d["rubros"].items()}
                    t["malos"] = t.get("malos", 0) + 1 if neto < 0.3 * self.sueldo_ref else 0
                    self._sumar10("ventas_tiendas", d["valor"] * f)
                    if t["malos"] >= 6:
                        self._cerrar_tienda(t, "no le dejaba nada")
            else:
                self.margen_zona[z] = 0.25
            # entrada: lo que ganaría una tienda más
            n = len(por_z.get(z, []))
            gan = d["valor"] * self.margen_zona.get(z, 0.25) / (n + 1) - d["kg"] / (n + 1) * 0.01
            if gan <= 1.2 * self.sueldo_ref or d["valor"] <= 0:
                continue
            self._abrir_tienda(z, gan)

    def _ayudantes(self, t, h):
        for p in t.get("ayudantes", []):
            if p < len(self.p_oficio) and self.p_oficio[p] == "ayudante":
                self.p_oficio[p] = ""
        cand = [p for p in h.miembros if self.p_vivo[p] and 12 <= self.edad(p) <= 30 and p != t["pid"] and self.p_cargo[p] < 0
                and self.p_pareja[p] < 0 and self.p_oficio[p] == ""]
        cand.sort(key=lambda p: -self.edad(p))
        t["ayudantes"] = cand[:2]
        for p in t["ayudantes"]:
            self.p_oficio[p] = "ayudante"

    def _abrir_tienda(self, z, gan):
        cand = []
        for h in self.hogares.values():
            if not h.vivo or h.casa < 0 or h.mercado != z or h.dinero < 3 * self.sueldo_ref:
                continue
            for p in h.miembros:
                if not self.p_vivo[p] or not (18 <= self.edad(p) <= 60) or self.p_cargo[p] >= 0 or self.p_oficio[p] == "tendero" \
                        or self.p_preso[p] > self.semana:
                    continue
                if gan < 1.2 * self._oportunidad(h):
                    continue
                hijo_tendero = any(t["hid"] == h.id for t in self.tiendas.values()) or \
                    any(t["pid"] in (self.p_padre[p], self.p_madre[p]) for t in self.tiendas.values())
                sc = (2.0 if self._urbano(h) else 0.0) + (1.0 if hijo_tendero else 0.0) + self.p_esc[p] / GRADOS + float(self.rng.random())
                cand.append((sc, p, h))
        if not cand:
            return
        _, p, h = max(cand, key=lambda c: c[0])
        capital = 2 * self.sueldo_ref
        h.dinero -= capital                                   # el primer surtido
        t = {"id": self.sig_tienda, "hid": h.id, "pid": p, "zona": z, "casa": h.casa, "desde": self.semana, "ayudantes": [],
             "ventas_mes": 0.0, "ganancia_mes": 0.0, "rubros": {}, "malos": 0}
        self.sig_tienda += 1
        self.tiendas[t["id"]] = t
        self.p_oficio[p] = "tendero"
        self._ayudantes(t, h)
        h.historia.append((self.semana, f"{self.p_nombre[p]} abre una tienda en su casa."))
        if "primera_tienda" not in self.hitos:
            self.hitos.add("primera_tienda")
            self._noticia("economia", f"{self.p_nombre[p]} abre la primera tienda del territorio: trae de afuera sal, telas, "
                                      f"herramientas, semilla y remedios.", *self._xy(h.casa))

    def _cerrar_tienda(self, t, motivo):
        p = t["pid"]
        if p < len(self.p_oficio) and self.p_oficio[p] == "tendero":
            self.p_oficio[p] = ""
        for q in t.get("ayudantes", []):
            if q < len(self.p_oficio) and self.p_oficio[q] == "ayudante":
                self.p_oficio[q] = ""
        h = self.hogares.get(t["hid"])
        if h is not None and h.vivo:
            h.historia.append((self.semana, f"Cierra la tienda de {self.p_nombre[p]}: {motivo}."))
        self.tiendas.pop(t["id"], None)

    # ------------------------------------------------------------------ casas y familias
    def _casa_vacia(self, h, cerca, radio_km):
        """Si hay una casa vacía cerca, la familia nueva se la compra al dueño (seis sueldos de referencia)."""
        if not self.casas_vacias or cerca is None or cerca < 0:
            return None
        ci, cj = divmod(int(cerca), self.nx)
        mejor = None
        for f, dueno in self.casas_vacias.items():
            i, j = divmod(int(f), self.nx)
            d = math.hypot(i - ci, j - cj) * self.dx / 1000
            if d <= radio_km and (mejor is None or d < mejor[0]):
                mejor = (d, f, dueno)
        if mejor is None:
            return None
        _, f, dueno = mejor
        precio = 6 * self.sueldo_ref
        if h.dinero < precio:
            return None
        del self.casas_vacias[f]
        h.dinero -= precio
        o = self.hogares.get(dueno)
        if o is not None and o.vivo:
            o.dinero += precio
            o.historia.append((self.semana, f"Le vende una casa vacía a la familia {h.apellido} por ${precio:.0f}."))
        return int(f)

    def _hijos_que_se_van(self):
        """Hijos adultos solteros que se van a vivir solos: sobre todo donde hay poca tierra por adulto o si trabajan
        lejos."""
        nuevos = []
        for h in list(self.hogares.values()):
            if not h.vivo or h.casa < 0:
                continue
            ad = self._adultos(h)
            if len(ad) < 3:
                continue
            ha_ad = self._ha(h) / len(ad)
            for p in ad:
                e = self.edad(p)
                if not (20 <= e <= 40) or self.p_pareja[p] != -1 or self.p_oficio[p] in ("tendero", "ayudante"):
                    continue
                if not any(self.p_vivo[q] and q in (self.p_padre[p], self.p_madre[p]) for q in h.miembros):
                    continue
                pr = 0.008 * (1.5 if ha_ad < 0.5 else 1.0)
                lejos = None
                if self.p_cargo[p] >= 0 and self.p_cargo[p] in self.puestos:
                    xy = self._sede_xy(self.puestos[self.p_cargo[p]])
                    if xy is not None:
                        x, y = self._xy(h.casa)
                        if math.hypot(x - xy[0], y - xy[1]) > 3:
                            pr *= 3
                            lejos = xy
                if self.rng.random() < pr:
                    nuevos.append((p, h, lejos))
        for p, h, lejos in nuevos:
            if self.p_hogar[p] != h.id or not self.p_vivo[p]:
                continue
            n = self._nuevo_hogar(self._ape1(p) or h.apellido)
            if lejos is not None:
                fi = int(np.clip(lejos[1] * 1000 / self.dx, 0, self.ny - 1))
                fj = int(np.clip(lejos[0] * 1000 / self.dx, 0, self.nx - 1))
                cerca = fi * self.nx + fj
            else:
                cerca = h.casa
            n.dinero = 0.05 * h.dinero
            casa = self._casa_vacia(n, cerca, 2.0)
            if casa is None:
                casa = self._buscar_sitio(cerca, radio_km=2.0, cerca_de=cerca)
            if casa is None:
                n.vivo = False
                continue
            h.dinero -= n.dinero
            h.miembros.remove(p)
            n.miembros = [p]
            self.p_hogar[p] = n.id
            n.padres = [h.id]
            h.hijos_hogares.append(n.id)
            n.despensa = {"maiz": 30.0}
            n.semilla, n.fertil = h.semilla, h.fertil
            self._poner_casa(n, casa)
            n.historia.append((self.semana, f"{self.p_nombre[p]} se va de la casa de sus padres a vivir solo."))
            h.historia.append((self.semana, f"{self.p_nombre[p]} se va a vivir solo."))

    def _viejos_con_hijos(self):
        """Los padres viejos (todos de 65 o más, o una persona sola de 60 o más) reparten sus propiedades por partes
        iguales entre sus hijos e hijas y se van a vivir con el hijo o la hija de más plata."""
        for h in list(self.hogares.values()):
            if not h.vivo:
                continue
            vivos = [p for p in h.miembros if self.p_vivo[p]]
            if not vivos:
                continue
            eds = [self.edad(p) for p in vivos]
            if not (min(eds) >= 65 or (len(vivos) == 1 and eds[0] >= 60)):
                continue
            if any(self.p_cargo[p] >= 0 or self.p_oficio[p] == "tendero" for p in vivos):
                continue
            hijos = [self.hogares[x] for x in h.hijos_hogares if x in self.hogares and self.hogares[x].vivo and self.hogares[x].casa >= 0]
            if not hijos:
                continue
            destino = max(hijos, key=lambda x: x.dinero + getattr(x, "ahorro", 0.0))
            if getattr(h, "deuda", 0.0) > 0:
                destino.deuda = getattr(destino, "deuda", 0.0) + h.deuda
                if getattr(destino, "acreedor", None) is None:
                    destino.acreedor, destino.tasa = getattr(h, "acreedor", None), getattr(h, "tasa", 0.0)
                h.deuda = 0.0
            self._repartir_herencia(h, hijos)
            for p in vivos:
                h.miembros.remove(p)
                destino.miembros.append(p)
                self.p_hogar[p] = destino.id
            h.miembros = []
            h.vivo = False
            nombres = " y ".join(self.p_nombre[p] for p in vivos)
            h.historia.append((self.semana, f"{nombres} reparten lo suyo entre sus {len(hijos)} hijos y se van a vivir con la "
                                            f"familia {destino.apellido}."))
            destino.historia.append((self.semana, f"Llegan a vivir aquí {nombres}, ya mayores."))

    # ------------------------------------------------------------------ series
    def _series_fase10(self):
        def s(id_, nombre, unidad, grupo, definicion):
            return {"id": id_, "nombre": nombre, "unidad": unidad, "grupo": grupo, "definicion": definicion, "frecuencia": "semanal"}
        g, e, c = "Sociedad", "Educación", "Gobierno"
        out = [s("matricula", "Matrícula", "alumnos", e, "Niños y jóvenes matriculados este año escolar."),
               s("cobertura_escolar", "Cobertura escolar", "%", e, "Matriculados de 6 a 16 años sobre todos los de esa edad sin bachillerato."),
               s("repitencia", "Repitencia", "%", e, "Alumnos que repitieron el año escolar pasado."),
               s("bachilleres", "Bachilleres", "personas", e, "Personas vivas con los 11 grados."),
               s("escolaridad_media", "Escolaridad media", "años", e, "Grados aprobados en promedio por los adultos de 25 años o más."),
               s("profesores", "Profesores", "personas", e, "Profesores y directores contratados."),
               s("alumnos_por_profesor", "Alumnos por profesor", "alumnos", e, "Matrícula sobre profesores contratados."),
               s("medicos", "Médicos", "personas", g, "Médicos contratados."),
               s("enfermeros", "Enfermeros", "personas", g, "Enfermeros contratados."),
               s("policias", "Policías", "personas", g, "Capitanes y agentes contratados."),
               s("funcionarios", "Funcionarios", "personas", c, "Funcionarios de la alcaldía (los decide el presupuesto)."),
               s("empleo_publico", "Empleo con sueldo", "personas", g, "Personas con un puesto de sueldo (municipio, bancos, iglesia)."),
               s("vacantes", "Puestos sin llenar", "puestos", g, "Puestos que nadie ocupa."),
               s("de_afuera", "Empleados que vinieron de afuera", "%", g, "Parte de los puestos ocupados por gente que llegó para el cargo."),
               s("nomina_municipal", "Nómina municipal", "$/mes", c, "Lo que paga el municipio en sueldos al mes."),
               s("transferencias", "Transferencias de la Nación", "$/mes", c, "Plata que manda la Nación para pagar educación y salud."),
               s("autonomia", "Autonomía fiscal", "%", c, "Lo que el municipio podría pagarse solo (recaudo a tasa de 2,5 % más un quinto del tesoro) frente a lo que cuesta en un año."),
               s("sgp_edu", "Parte de la Nación en educación", "%", c, "Qué parte de la nómina de educación pone la Nación."),
               s("sgp_sal", "Parte de la Nación en salud", "%", c, "Qué parte de la nómina de salud pone la Nación."),
               s("cupo_curso", "Tope de alumnos por curso", "alumnos", e, "30 por norma; más si el municipio no tiene con qué pagar profesores."),
               s("alumnos_por_curso", "Alumnos por curso", "alumnos", e, "Tamaño promedio de los cursos de todas las sedes (hacinamiento sobre 30)."),
               s("giro_educacion", "Giro de la Nación para educación", "$/mes", c, "Parte de la nómina de profesores y directores que pone la Nación."),
               s("giro_salud", "Giro de la Nación para salud", "$/mes", c, "Parte de la nómina de médicos y enfermeros que pone la Nación."),
               s("giro_general", "Giro de propósito general", "$/mes", c, "Lo que la Nación manda por habitante, menos entre más autonomía."),
               s("recaudo_mes", "Recaudo propio", "$/mes", c, "Impuesto cobrado a los ingresos, promedio de los últimos 12 meses."),
               s("nomina_propia", "Nómina que paga el municipio", "$/mes", c, "Sueldos de los puestos del municipio menos lo que pone la Nación."),
               s("mantenimiento_mes", "Mantenimiento de caminos y edificios", "$/mes", c, "Lo que cuesta al mes mantener la red y los edificios."),
               s("atraso_sueldos", "Sueldos atrasados", "$", c, "Sueldos del municipio que no se pagaron en lo que va del año."),
               s("enfermeros_norma", "Enfermeros frente a la norma", "%", c, "100 % normal; 50 % si el concejo recortó la mitad."),
               s("acuerdo_reestructuracion", "En acuerdo de reestructuración", "sí = 1", c, "1 si el municipio está en acuerdo con el banco por su deuda."),
               s("km_deteriorados", "Caminos deteriorados por falta de mantenimiento", "km", c, "Kilómetros que han bajado de nivel desde el comienzo."),
               s("tasa_impuesto", "Impuesto efectivo", "%", c, "Parte del ingreso que de verdad cobra el municipio (tasa del partido × eficiencia)."),
               s("concejales", "Concejales", "personas", c, "Tamaño del concejo: 3 más uno por cada 100 adultos, hasta 21."),
               s("participacion", "Participación electoral", "%", c, "Adultos que votaron en la última elección."),
               s("tiendas", "Tiendas", "número", "Economía", "Tiendas abiertas."),
               s("tenderos", "Tenderos y ayudantes", "personas", "Economía", "Personas que trabajan en las tiendas."),
               s("margen_comercio", "Margen de las tiendas", "%", "Economía", "Margen promedio sobre el precio de afuera en las zonas con tienda."),
               s("ventas_tiendas", "Ventas de las tiendas", "$/mes", "Economía", "Valor (a precio de afuera) de lo que vendieron las tiendas."),
               s("cajeros", "Cajeros", "personas", "Banca", "Cajeros de los bancos."),
               s("accionistas", "Accionistas del territorio", "familias", "Banca", "Familias dueñas de acciones de algún banco."),
               s("diezmo", "Diezmo", "$/mes", g, "Lo que recogen las parroquias."),
               s("pastoral", "Pastoral social", "$/mes", g, "Lo que reparten las parroquias entre los más pobres."),
               s("embarazadas", "Embarazadas", "mujeres", "Población", "Mujeres embarazadas ahora.")]
        out += [s(f"votos_{k}", f"Votos: {NOMBRE_PARTIDO[k]}", "%", c, "Porcentaje de los votos en la última elección.") for k in PARTIDOS]
        return out

    def _registrar_fase10(self, put):
        if getattr(self, "sociedad_v", 0) < 1 or "matricula" not in self.series:
            return
        if self.semana % 4 != 0 and hasattr(self, "_f10c"):
            for k, v in self._f10c.items():
                put(k, v)
            return
        v = {}
        mat = sum(1 for g in self.p_grado if g > 0)
        v["matricula"] = mat
        eu = getattr(self, "edu_ult", {})
        v["cobertura_escolar"] = eu.get("cobertura", 0.0)
        v["repitencia"] = eu.get("repitencia", 0.0)
        v["bachilleres"] = sum(1 for p in range(len(self.p_esc)) if self.p_vivo[p] and self.p_esc[p] >= GRADOS)
        ad = [self.p_esc[p] for p in range(len(self.p_esc)) if self.p_vivo[p] and self.edad(p) >= 25]
        v["escolaridad_media"] = float(np.mean(ad)) if ad else 0.0
        occ = [pu for pu in self.puestos.values() if pu["pid"] >= 0]
        cnt = {}
        for pu in occ:
            cnt[pu["tipo"]] = cnt.get(pu["tipo"], 0) + 1
        v["profesores"] = cnt.get("profesor", 0) + cnt.get("director", 0)
        v["alumnos_por_profesor"] = mat / max(1, cnt.get("profesor", 0))
        v["medicos"] = cnt.get("medico", 0)
        v["enfermeros"] = cnt.get("enfermero", 0)
        v["policias"] = cnt.get("policia", 0) + cnt.get("capitan", 0)
        v["funcionarios"] = cnt.get("funcionario", 0)
        v["empleo_publico"] = len(occ)
        v["vacantes"] = sum(1 for pu in self.puestos.values() if pu["pid"] < 0)
        v["de_afuera"] = 100 * sum(1 for pu in occ if pu["ext"]) / max(1, len(occ))
        v["nomina_municipal"] = self._nomina_mes()
        v["transferencias"] = self.f10_ult.get("transferencias", 0.0) if hasattr(self, "f10_ult") else 0.0
        se, ss, _ = self._sgp()
        v["autonomia"] = 100 * (self.municipio or {}).get("autonomia", 0.0) if self.municipio else 0.0
        v["sgp_edu"], v["sgp_sal"] = (100 * se, 100 * ss) if self.municipio else (100.0, 100.0)
        v["cupo_curso"] = float(self._cupo_curso())
        sedes = self._sedes()
        ncur = sum(len(s_.get("cursos", [])) for s_ in sedes)
        v["alumnos_por_curso"] = sum(c_["n"] for s_ in sedes for c_ in s_.get("cursos", [])) / ncur if ncur else 0.0
        fu = getattr(self, "f10_ult", {})
        v["giro_educacion"], v["giro_salud"], v["giro_general"] = fu.get("giro_edu", 0.0), fu.get("giro_sal", 0.0), fu.get("giro_gen", 0.0)
        Mx = self.municipio or {}
        v["recaudo_mes"] = float(sum(self.series.get("recaudo", [])[-SEM:])) / 12 if self.municipio else 0.0
        if self.municipio:
            ed_ = sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values() if pu["pid"] >= 0 and pu["tipo"] in ("profesor", "director"))
            sa_ = sum(self.sueldos[pu["tipo"]] for pu in self.puestos.values() if pu["pid"] >= 0 and pu["tipo"] in ("medico", "enfermero"))
            v["nomina_propia"] = max(0.0, self._nomina_mes() - se * ed_ - ss * sa_)
        else:
            v["nomina_propia"] = 0.0
        v["mantenimiento_mes"] = Mx.get("costo_anual", 0.0) / 12
        v["atraso_sueldos"] = Mx.get("atraso", 0.0)
        v["enfermeros_norma"] = 100 * Mx.get("enf_frac", 1.0)
        v["acuerdo_reestructuracion"] = 1.0 if Mx.get("acuerdo") else 0.0
        v["km_deteriorados"] = Mx.get("km_deteriorados", 0.0)
        v["tasa_impuesto"] = 100 * self._tasa_impuesto() if self.municipio else 0.0
        g = self.gob or {}
        v["concejales"] = len(g.get("concejo", []))
        u = g.get("ultima")
        v["participacion"] = 100 * u["votantes"] / max(1, u["adultos"]) if u else 0.0
        for k in PARTIDOS:
            v[f"votos_{k}"] = 100 * u["votos"].get(k, 0) / max(1, u["votantes"]) if u else 0.0
        v["tiendas"] = len(self.tiendas)
        v["tenderos"] = sum(1 + len(t.get("ayudantes", [])) for t in self.tiendas.values())
        ms = [self.margen_zona.get(t["zona"], 0.25) for t in self.tiendas.values()]
        v["margen_comercio"] = 100 * float(np.mean(ms)) if ms else 0.0
        f = getattr(self, "f10_ult", {})
        v["ventas_tiendas"] = f.get("ventas_tiendas", 0.0)
        v["cajeros"] = cnt.get("cajero", 0)
        acc = set()
        for b in self.bancos:
            if b["vivo"]:
                acc |= {k for k in self._acciones(b) if k not in ("x", "nacion")}
        v["accionistas"] = len(acc)
        v["diezmo"] = f.get("diezmo", 0.0)
        v["pastoral"] = f.get("pastoral", 0.0)
        v["embarazadas"] = sum(1 for p in range(len(self.p_emb)) if self.p_emb[p] >= 0 and self.p_vivo[p])
        self._f10c = v
        n_ser = len(self.series.get("semana", [])) - 1
        for k, x in v.items():
            if k not in self.series:                     # una serie nueva en una partida vieja: ceros hacia atrás
                e = next((e for e in self._series_fase10() if e["id"] == k), None)
                if e is not None:
                    self.catalogo.append(e)
                self.series[k] = [0.0] * max(0, n_ser)
            put(k, x)


RUBRO = {"sal": "víveres", "telas": "ropa", "herramientas": "herramientas", "medicinas": "droguería",
         "semilla": "insumos agrícolas", "fertilizante": "insumos agrícolas"}


class FichasSociedad:
    """Lo que las fichas y la tabla de familias muestran de la sociedad (va antes de la fase 9 en la herencia)."""

    def _pfila(self, p):
        h = self.hogares.get(self.p_hogar[p])
        return {"id": int(p), "nombre": self.p_nombre[p], "edad": round(self.edad(p), 1), "hogar": h.id if h else None,
                "familia": f"Familia {h.apellido}" if h else None}

    def _puesto_txt(self, p):
        if getattr(self, "sociedad_v", 0) < 1:
            return None
        c = self.p_cargo[p]
        if c >= 0 and c in self.puestos:
            pu = self.puestos[c]
            return f"{NOMBRE_PUESTO[pu['tipo']]} ({self._sede_nombre(pu)})" + (" · vino de afuera" if pu["ext"] else "")
        o = self.p_oficio[p]
        if o == "tendero":
            return "tendero"
        if o == "ayudante":
            return "ayudante de la tienda"
        return None

    def persona_social(self, p):
        if getattr(self, "sociedad_v", 0) < 1 or p >= len(self.p_esc):
            return {}
        g = self.gob or {}
        concejal = next((k for q, k in g.get("concejo", []) if q == p), None)
        return {"escolaridad": self.p_esc[p], "bachiller": self.p_esc[p] >= GRADOS, "titulo": self.p_titulo[p] or None,
                "estudia": self.p_grado[p] or None, "formacion": self.p_form[p] or None, "puesto": self._puesto_txt(p),
                "religiosidad": round(self.p_relig[p], 2), "antecedentes": bool(self.p_antec[p]),
                "embarazada": self.p_emb[p] >= 0 and self.p_vivo[p],
                "pension": round(getattr(self, "pensiones", {}).get(p, 0.0) * self.sueldo_ref, 1) or None,
                "concejal": NOMBRE_PARTIDO[concejal] if concejal else None,
                "alcalde": g.get("alcalde") == p, "partido_alcalde": NOMBRE_PARTIDO.get(g.get("partido")) if g.get("alcalde") == p else None,
                "votos": [{"anio": sem // 52, "partido": NOMBRE_PARTIDO.get(v[p]) if v[p] else None,
                           "color": PARTIDOS[v[p]]["color"] if v[p] else None}
                          for sem, v in sorted(getattr(self, "votos_persona", {}).items(), reverse=True) if p in v]}

    def hogar_extra(self, h):
        out = super().hogar_extra(h)
        if getattr(self, "sociedad_v", 0) < 1:
            return out
        ult = max(getattr(self, "votos_persona", {}) or {0: {}}, default=0)
        vult = getattr(self, "votos_persona", {}).get(ult, {})
        out["miembros_extra"] = {str(p): {"esc": self.p_esc[p], "estudia": self.p_grado[p] or None, "puesto": self._puesto_txt(p),
                                          "titulo": self.p_titulo[p] or None, "embarazada": self.p_emb[p] >= 0,
                                          "voto": (NOMBRE_PARTIDO.get(vult[p]) or "no votó") if p in vult else None}
                                 for p in h.miembros if self.p_vivo[p]}
        out["anio_voto"] = ult // 52 if vult else None
        en_tierra = False
        if h.casa >= 0:
            ci, cj = divmod(h.casa, self.nx)
            w = self.lote_de[max(0, ci - 3):ci + 4, max(0, cj - 3):cj + 4]
            en_tierra = bool(np.isin(w, h.lotes).any()) if h.lotes else False
        out["casa_propia"] = self.predios.get(int(h.casa)) == h.id if h.casa >= 0 else False
        out["casa_en_su_tierra"] = en_tierra
        out["casas_vacias"] = sum(1 for d in self.casas_vacias.values() if d == h.id)
        out["tiendas"] = [{"id": t["id"], "duenio": self.p_nombre[t["pid"]], "ventas_mes": round(t.get("ventas_mes", 0.0), 1),
                           "ganancia_mes": round(t.get("ganancia_mes", 0.0), 1)} for t in self.tiendas.values() if t["hid"] == h.id]
        acc = []
        for b in self.bancos:
            if b["vivo"]:
                f = self._acciones(b).get(str(h.id))
                if f:
                    acc.append({"banco": b["nombre"], "id": b["id"], "pct": round(100 * f, 1)})
        out["acciones"] = acc
        return out

    def tablero_foto(self, aid=None):
        """Lo de hoy para el tablero, más la política (concejo, alcalde e historial de elecciones) y los puestos con
        sueldo (ocupados por gente del territorio o de afuera, y vacantes) con los pensionados."""
        out = super().tablero_foto(aid)
        if getattr(self, "sociedad_v", 0) < 1:
            return out
        g = self.gob or {}
        alc = g.get("alcalde", -1)
        out["gobierno"] = {
            "partidos": {k: {"nombre": NOMBRE_PARTIDO[k], "color": v["color"]} for k, v in PARTIDOS.items()},
            "concejo": [k for _, k in g.get("concejo", [])],
            "partido_alcalde": g.get("partido"), "alcalde": self.p_nombre[alc] if alc is not None and alc >= 0 else None,
            "proxima": g.get("proxima"),
            "elecciones": [{"semana": e["semana"], "motivo": e["motivo"], "votos": e["votos"], "sillas": e["sillas"],
                            "votantes": e["votantes"], "adultos": e["adultos"], "partido": e["partido"],
                            "alcalde": self.p_nombre[e["alcalde"]]} for e in g.get("historial", [])]}
        pu = {}
        for p_ in self.puestos.values():
            r = pu.setdefault(p_["tipo"], [0, 0, 0])
            r[2 if p_["pid"] < 0 else 1 if p_["ext"] else 0] += 1
        pens = getattr(self, "pensiones", {})
        out["puestos"] = {"por_tipo": {NOMBRE_PUESTO[t]: v for t, v in sorted(pu.items(), key=lambda kv: -sum(kv[1]))},
                          "sueldos": {NOMBRE_PUESTO[t]: round(self.sueldos[t], 1) for t in pu},
                          "sueldo_ref": round(self.sueldo_ref, 1),
                          "pensionados": sum(1 for p in pens if self.p_vivo[p]),
                          "pensiones_mes": round(sum(v for p, v in pens.items() if self.p_vivo[p]) * self.sueldo_ref, 1)}
        return out

    def familias(self):
        filas = super().familias()
        if getattr(self, "sociedad_v", 0) < 1:
            return filas
        for f in filas:
            h = self.hogares[f["id"]]
            vivos = [p for p in h.miembros if self.p_vivo[p]]
            ad = [p for p in vivos if self.edad(p) >= 18]
            pu = [self._puesto_txt(p) for p in vivos if self._puesto_txt(p)]
            f["oficio"] = pu[0].split(" (")[0] if pu else ""
            f["escolaridad"] = round(float(np.mean([self.p_esc[p] for p in ad])), 1) if ad else 0.0
            f["estudian"] = sum(1 for p in vivos if self.p_grado[p] > 0)
        return filas

    def votos_mapa(self, k=-1):
        """Los votos de una elección para el mapa: cada casa (con su partido más votado), y el resultado de cada pueblo y
        del campo. k: índice en el historial (-1 = la última)."""
        hist = (self.gob or {}).get("historial", [])
        if not hist:
            return {"elecciones": [], "casas": [], "pueblos": []}
        k = int(k) if -len(hist) <= int(k) < len(hist) else -1
        e = hist[k]
        orden = e.get("orden", list(PARTIDOS))
        casas, por_lugar = [], {}
        for fila in e.get("mapa", []):
            c_, v_ = int(fila[0]), fila[1:]
            x, y = self._xy(c_)
            n = sum(v_[:-1])
            gana = orden[int(np.argmax(v_[:-1]))] if n else None
            casas.append([round(x, 4), round(y, 4), gana, int(n), int(v_[-1])])
            a = self._asentamiento_cerca(c_, 0.42) if hasattr(self, "_asentamiento_cerca") else None
            lugar = a["id"] if a else "campo"
            acc = por_lugar.setdefault(lugar, [0] * len(v_))
            for i_, q in enumerate(v_):
                acc[i_] += q
        pueblos = []
        for lugar, acc in por_lugar.items():
            a = next((a_ for a_ in self.asentamientos if a_["id"] == lugar), None) if lugar != "campo" else None
            pueblos.append({"id": lugar, "nombre": a["nombre"] if a else "El campo",
                            "x": round((a["j"] + 0.5) * self.dx / 1000, 4) if a else None,
                            "y": round((a["i"] + 0.5) * self.dx / 1000, 4) if a else None,
                            "votos": {orden[i_]: int(q) for i_, q in enumerate(acc[:-1]) if q}, "abstencion": int(acc[-1])})
        return {"elecciones": [{"k": i_, "anio": h_["semana"] // 52, "gana": NOMBRE_PARTIDO[h_["partido"]],
                                "con_mapa": bool(h_.get("mapa"))} for i_, h_ in enumerate(hist)],
                "k": k % len(hist), "anio": e["semana"] // 52, "gana": e["partido"], "alcalde": self.p_nombre[e["alcalde"]],
                "partidos": {q: {"nombre": NOMBRE_PARTIDO[q], "color": PARTIDOS[q]["color"]} for q in PARTIDOS},
                "votos": e["votos"], "votantes": e["votantes"], "adultos": e["adultos"], "casas": casas, "pueblos": pueblos}

    def ficha_extra(self, tipo, ident):
        if getattr(self, "sociedad_v", 0) >= 1:
            if tipo == "iglesia":
                return self._ficha_iglesia(int(ident))
            if tipo == "tienda":
                return self._ficha_tienda(int(ident))
            if tipo == "servicio" and str(ident).startswith("sid:"):
                s = self._serv_por_sid(int(str(ident)[4:]))
                return self._ficha_servicio(str(self.servicios.index(s))) if s else None
        return super().ficha_extra(tipo, ident)

    def _personal(self, sede, tipo):
        out = []
        for pu in self._puestos_de(tipo, sede):
            if pu["pid"] >= 0:
                r = self._pfila(pu["pid"])
                r["desde"] = pu["desde"]
                r["afuera"] = pu["ext"]
                out.append(r)
            else:
                out.append({"id": None, "nombre": "(sin llenar)"})
        return out

    def _ficha_servicio(self, ident):
        f = super()._ficha_servicio(ident)
        if f is None or getattr(self, "sociedad_v", 0) < 1:
            return f
        if ":" in ident:
            t, a = ident.split(":", 1)
            s = next((s for s in self.servicios if str(s.get("asent")) == a and (s["tipo"] == t or
                      (t == "policia" and s["tipo"] in ("estacion_policia", "inspeccion")) or
                      (t == "salud" and s["tipo"] in ("hospital", "puesto_salud")))), None)
        else:
            k = int(ident)
            s = self.servicios[k] if 0 <= k < len(self.servicios) else None
        if s is None:
            return f
        sede = ("serv", self._sid(s))
        t = s["tipo"]
        f["sueldos"] = {k: round(v, 1) for k, v in self.sueldos.items()}
        if t == "escuela":
            profs = self._personal(sede, "profesor")
            cursos = []
            for k, c in enumerate(s.get("cursos", [])):
                pr = profs[k] if k < len(profs) else {"id": None, "nombre": "(sin profesor)"}
                cursos.append({"grados": c["grados"], "n": c["n"], "profesor": pr})
            al = [p for p in range(len(self.p_grado)) if self.p_grado[p] > 0 and self.p_sede[p] == s["sid"] and self.p_vivo[p]]
            f.update({"sede_n": s.get("sede", 1), "aulas": s.get("aulas", AULAS_INI), "capacidad": CURSO_MAX * s.get("aulas", AULAS_INI),
                      "cursos": cursos, "director": self._personal(sede, "director"),
                      "cobertura_docente": s.get("cobertura_docente"), "edu": getattr(self, "edu_ult", {}),
                      "alumnos": sorted([dict(self._pfila(p), grado=self.p_grado[p]) for p in al], key=lambda r: (r["grado"], r["nombre"])),
                      "n_alumnos": len(al),
                      "nota": "Grados 1 a 11. Un grado con 12 niños o más tiene su curso; si no, se junta con el siguiente (multigrado). "
                              "Más de 30 en un curso: se parte. Un profesor por curso y un director por sede; 30 alumnos por aula; "
                              "si se llena, se amplía (hasta 9 aulas) o se abre otra sede."})
        elif t in ("puesto_salud", "hospital"):
            f.update({"medicos": self._personal(sede, "medico"), "enfermeros": self._personal(sede, "enfermero"),
                      "reduccion": s.get("reduccion")})
        elif t in ("estacion_policia", "inspeccion"):
            pu_c = self._puestos_de("capitan", sede)
            cap = self._personal(sede, "capitan")
            if cap and pu_c and pu_c[0]["pid"] >= 0:
                cap[0]["hasta"] = pu_c[0]["desde"] + CAPITAN_SEM
            f.update({"capitan": cap, "agentes": self._personal(sede, "policia"), "delitos_anio": s.get("delitos_anio")})
        elif t == "alcaldia":
            g = self.gob or {}
            M = self.municipio or {}
            f.update({"alcalde": self._pfila(g["alcalde"]) if g.get("alcalde") is not None and g.get("alcalde", -1) >= 0 else None,
                      "partido": NOMBRE_PARTIDO.get(g.get("partido")), "plataforma": PARTIDOS.get(g.get("partido")),
                      "concejo": [dict(self._pfila(p), partido=NOMBRE_PARTIDO[k], puesto=self._puesto_txt(p)) for p, k in g.get("concejo", [])],
                      "funcionarios": self._personal(sede, "funcionario"), "proxima": g.get("proxima"),
                      "presupuesto": M.get("presupuesto"), "eficiencia": round(self._eficiencia(), 2),
                      "tasa_efectiva": round(100 * self._tasa_impuesto(), 2), "nomina_mes": round(self._nomina_mes(), 1),
                      "elecciones": [{"semana": e["semana"], "motivo": e["motivo"], "partido": NOMBRE_PARTIDO[e["partido"]],
                                      "alcalde": self.p_nombre[e["alcalde"]], "votantes": e["votantes"], "adultos": e["adultos"],
                                      "votos": {NOMBRE_PARTIDO[k]: v for k, v in e["votos"].items()},
                                      "sillas": {NOMBRE_PARTIDO[k]: v for k, v in e["sillas"].items()}} for e in reversed(g.get("historial", []))],
                      "partidos": {NOMBRE_PARTIDO[k]: v for k, v in PARTIDOS.items()}})
        return f

    def _ficha_banco(self, bid):
        f = super()._ficha_banco(bid)
        if f is None or getattr(self, "sociedad_v", 0) < 1:
            return f
        b = next((b for b in self.bancos if b["id"] == bid), None)
        acc = []
        for k, v in sorted(self._acciones(b).items(), key=lambda kv: -kv[1]):
            if k == "x":
                acc.append({"id": None, "nombre": "Inversionistas de afuera", "pct": round(100 * v, 1)})
            elif k == "nacion":
                acc.append({"id": None, "nombre": "La Nación", "pct": round(100 * v, 1)})
            else:
                h = self.hogares.get(int(k))
                acc.append({"id": int(k), "nombre": f"Familia {h.apellido}" if h else "una familia", "pct": round(100 * v, 1)})
        f.update({"accionistas": acc, "cajeros": self._personal(("banco", bid), "cajero"), "clientes": b.get("clientes")})
        return f

    def _ficha_iglesia(self, aid):
        par = self.parroquias.get(aid)
        a = next((a for a in self.asentamientos if a["id"] == aid), None)
        if a is None:
            return None
        cura = self._personal(("asent", aid), "cura") if par is not None else []
        return {"tipo": "iglesia", "nombre": f"{'Iglesia' if a['nivel'] >= 2 else 'Capilla'} de {a['nombre']}", "pueblo": aid,
                "parroquia": par is not None, "cura": cura, "caja": round(par["caja"], 1) if par else None,
                "diezmo_anio": round(par.get("diezmo_anio", 0.0), 1) if par else None,
                "pastoral_anio": round(par.get("pastoral_anio", 0.0), 1) if par else None,
                "beneficiarios": [self._pfila(self.hogares[h].miembros[0]) | {"familia": f"Familia {self.hogares[h].apellido}", "hogar": h}
                                  for h in (par or {}).get("beneficiarios", []) if h in self.hogares and self.hogares[h].miembros],
                "x": (a["j"] + 0.5) * self.dx / 1000, "y": (a["i"] + 0.5) * self.dx / 1000,
                "nota": "Cada familia da al mes hasta el 3 % de su ingreso según qué tan religiosa sea. El 30 % de lo que entra va de una vez "
                        "a las diez familias más pobres de la parroquia; del resto sale el sueldo del cura (lo que falte lo pone la "
                        "diócesis), un 5 % para el templo y, si sobra más de dos sueldos, la mitad también se reparte."
                        if par is not None else "Capilla sin párroco propio: la atiende el cura del pueblo más grande cercano."}

    def _ficha_tienda(self, tid):
        t = self.tiendas.get(tid)
        if t is None:
            return None
        h = self.hogares.get(t["hid"])
        x, y = self._xy(t["casa"])
        m = self.margen_zona.get(t["zona"], 0.25)
        n = sum(1 for o in self.tiendas.values() if o["zona"] == t["zona"])
        return {"tipo": "tienda", "nombre": f"Tienda de {self.p_nombre[t['pid']]}", "duenio": self._pfila(t["pid"]),
                "hogar": t["hid"], "familia": f"Familia {h.apellido}" if h else None, "desde": t["desde"],
                "ayudantes": [self._pfila(p) for p in t.get("ayudantes", [])], "ventas_mes": round(t.get("ventas_mes", 0.0), 1),
                "ganancia_mes": round(t.get("ganancia_mes", 0.0), 1), "rubros": {k: round(v, 1) for k, v in t.get("rubros", {}).items()},
                "margen": round(100 * m, 1), "competidores": n - 1, "x": x, "y": y,
                "nota": "Compra afuera y vende con un margen sobre el precio de afuera. El margen sube cuando la gente de la zona compra "
                        "más de lo que sus tiendas alcanzan a atender y baja cuando sobran tiendas. Cada tienda se lleva su parte según "
                        "su tamaño (el tendero y hasta dos ayudantes de la casa) y paga el flete desde la puerta."}

    def tiendas_vista(self):
        if getattr(self, "sociedad_v", 0) < 1:
            return []
        out = []
        for t in self.tiendas.values():
            h = self.hogares.get(t["hid"])
            if h is None or h.casa < 0:
                continue
            x, y = self.pos_casa(h)[:2] if hasattr(self, "pos_casa") else self._xy(h.casa)
            out.append({"id": t["id"], "x": round(x, 4), "y": round(y, 4), "nombre": f"Tienda de {self.p_nombre[t['pid']]}"})
        return out
