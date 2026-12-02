"""Fauna silvestre de Colombia para el simulador: catálogo de especies con su hábitat y la riqueza de especies.

Cada especie dice dónde vive (biomas de og.BIOMAS, rango de temperatura media y su relación con el agua), cómo vive
(en tierra, en los árboles, nadando, en la orilla, volando o planeando), en grupos de cuántos, qué tan común es y a
qué distancia huye de una persona. El mismo catálogo sirve para la capa 2D de riqueza de fauna, para la vista 3D (que
siembra y anima los animales) y para las fichas del catálogo.

Densidad: grupos por km² de hábitat, "visibles y creíbles": algo más que lo real para que se encuentren al recorrer,
pero respetando lo raro (un jaguar o un oso de anteojos es un hallazgo; garzas y chigüiros son comunes).
"""
from __future__ import annotations

import numpy as np

# biomas de og.BIOMAS: 1 nival, 2 superpáramo, 3 páramo, 4 bosque andino, 5 bosque subandino, 6 selva húmeda,
# 7 bosque seco, 8 matorral xerófilo, 9 sabana, 10 sabana inundable, 11 manglar, 12 playa, 13 humedal,
# 14 bosque de galería, 15 roca, 16 matorral de montaña, 17 selva inundable
CALIDOS = (6, 7, 8, 9, 10, 11, 12, 13, 14, 17)

# modo: "tierra" camina; "arboreo" vive en las copas; "agua" nada; "orilla" en el borde del agua (vadea);
#       "vuela" cruza el cielo en bandada; "planea" da vueltas alto; "mar" vuela sobre la costa
# agua: None, o (relación, distancia m): "cerca" = a menos de d m de un río o lago; "orilla" = en la franja de d m
#       junto al agua; "en" = dentro de ríos de al menos d m de ancho o de lagos
FAUNA = [
    # ---- mamíferos
    dict(id="chiguiro", nombre="Chigüiro", cientifico="Hydrochoerus hydrochaeris", clase="mamífero", modo="tierra",
         biomas=(9, 10, 13, 17, 14, 6, 7), T=(20, 40), agua=("cerca", 150), grupo=(3, 9), dens=3.0, huye=35, nada=True,
         nota="El roedor más grande del mundo. Vive en manadas junto al agua de sabanas inundables, esteros y selvas."),
    dict(id="danta", nombre="Danta", cientifico="Tapirus terrestris", clase="mamífero", modo="tierra",
         biomas=(6, 17, 14), T=(20, 40), agua=("cerca", 400), grupo=(1, 1), dens=0.3, huye=40, nada=True,
         nota="Solitaria y esquiva; recorre la selva cerca de ríos y salados. Escasa por la cacería."),
    dict(id="danta_montana", nombre="Danta de montaña", cientifico="Tapirus pinchaque", clase="mamífero", modo="tierra",
         biomas=(4, 3, 16), T=(3, 17), agua=None, grupo=(1, 1), dens=0.2, huye=50,
         nota="La danta lanuda de los Andes: bosques altos y páramos. En peligro."),
    dict(id="venado", nombre="Venado cola blanca", cientifico="Odocoileus virginianus", clase="mamífero", modo="tierra",
         biomas=(7, 9, 10, 16, 3, 8), T=(5, 40), agua=None, grupo=(1, 3), dens=1.2, huye=60,
         nota="De sabanas, bosques secos y páramos abiertos. Al menor ruido huye mostrando la cola blanca."),
    dict(id="oso_anteojos", nombre="Oso de anteojos", cientifico="Tremarctos ornatus", clase="mamífero", modo="tierra",
         biomas=(4, 3, 16, 5), T=(3, 20), agua=None, grupo=(1, 1), dens=0.15, huye=30,
         nota="El único oso de Sudamérica. Come bromelias y frutos en bosques andinos y páramos. Vulnerable."),
    dict(id="jaguar", nombre="Jaguar", cientifico="Panthera onca", clase="mamífero", modo="tierra",
         biomas=(6, 17, 14, 7), T=(20, 40), agua=None, grupo=(1, 1), dens=0.05, huye=25,
         nota="El felino más grande de América. Ve sin ser visto: encontrarlo es un hallazgo."),
    dict(id="aullador", nombre="Mono aullador", cientifico="Alouatta seniculus", clase="mamífero", modo="arboreo",
         biomas=(6, 17, 14, 5, 7), T=(14, 40), agua=None, grupo=(3, 7), dens=1.5, huye=0,
         nota="Rojizo, en tropas en las copas. Su aullido se oye a kilómetros al amanecer."),
    dict(id="perezoso", nombre="Perezoso de tres dedos", cientifico="Bradypus variegatus", clase="mamífero",
         modo="arboreo", biomas=(6, 17, 14), T=(20, 40), agua=None, grupo=(1, 1), dens=1.5, huye=0,
         nota="Pasa casi todo el día colgado en las copas de yarumos y ceibas."),
    dict(id="armadillo", nombre="Armadillo", cientifico="Dasypus novemcinctus", clase="mamífero", modo="tierra",
         biomas=(7, 9, 6, 5, 14, 17), T=(15, 40), agua=None, grupo=(1, 1), dens=2.0, huye=12,
         nota="Hoza el suelo buscando insectos; corre a su madriguera si se asusta."),
    dict(id="zorro", nombre="Zorro perruno", cientifico="Cerdocyon thous", clase="mamífero", modo="tierra",
         biomas=(7, 9, 16, 5, 4, 14, 10), T=(8, 40), agua=None, grupo=(1, 2), dens=0.8, huye=40,
         nota="El zorro más común de Colombia, en bordes de bosque y sabanas, de día y de noche."),
    dict(id="coati", nombre="Coatí", cientifico="Nasua nasua", clase="mamífero", modo="tierra",
         biomas=(5, 4, 6, 14), T=(10, 40), agua=None, grupo=(4, 10), dens=0.8, huye=25,
         nota="En grupos ruidosos que recorren el suelo del bosque con la cola anillada levantada."),
    dict(id="conejo", nombre="Conejo de monte", cientifico="Sylvilagus brasiliensis", clase="mamífero", modo="tierra",
         biomas=(3, 16, 9, 2, 4), T=(2, 30), agua=None, grupo=(1, 1), dens=3.0, huye=15,
         nota="De pastizales, páramos y bordes de bosque; se queda quieto y sale disparado."),
    dict(id="nutria", nombre="Nutria neotropical", cientifico="Lontra longicaudis", clase="mamífero", modo="agua",
         biomas=None, T=(8, 40), agua=("en", 3), grupo=(1, 2), dens=1.0, huye=20,
         nota="Nada en ríos limpios de agua corriente; asoma la cabeza y se sumerge."),
    dict(id="delfin", nombre="Delfín rosado", cientifico="Inia geoffrensis", clase="mamífero", modo="agua",
         biomas=None, T=(22, 40), agua=("en", 40), grupo=(1, 3), dens=0.8, huye=0,
         nota="De los grandes ríos de la Amazonia y la Orinoquia: sale a respirar y vuelve a hundirse."),
    # ---- reptiles
    dict(id="babilla", nombre="Babilla", cientifico="Caiman crocodilus", clase="reptil", modo="agua",
         biomas=None, T=(22, 40), agua=("en", 3), grupo=(1, 3), dens=2.0, huye=8,
         nota="Flota quieta con solo los ojos y el lomo afuera en ríos lentos, ciénagas y lagos de tierra caliente."),
    dict(id="iguana", nombre="Iguana verde", cientifico="Iguana iguana", clase="reptil", modo="tierra",
         biomas=(7, 14, 6, 17, 9, 10), T=(22, 40), agua=("cerca", 100), grupo=(1, 1), dens=3.0, huye=6,
         nota="Se asolea cerca del agua en bosques secos y de galería; buena nadadora."),
    dict(id="tortuga", nombre="Tortuga de río", cientifico="Podocnemis lewyana", clase="reptil", modo="orilla",
         biomas=None, T=(22, 40), agua=("orilla", 15), grupo=(2, 5), dens=1.5, huye=10,
         nota="Tortuga del Magdalena y el Sinú: se asolea en las playas y troncos de la orilla. En peligro."),
    # ---- aves
    dict(id="garza", nombre="Garza blanca", cientifico="Ardea alba", clase="ave", modo="orilla",
         biomas=None, T=(10, 40), agua=("orilla", 12), grupo=(1, 6), dens=4.0, huye=30,
         nota="Pesca quieta en la orilla de ríos, ciénagas y lagos; si se le acerca alguien, levanta vuelo."),
    dict(id="chavarri", nombre="Chavarrí", cientifico="Chauna chavaria", clase="ave", modo="orilla",
         biomas=None, T=(22, 40), agua=("orilla", 20), grupo=(2, 2), dens=1.0, huye=30,
         nota="Grande y gris, de las ciénagas del Caribe; anda en parejas y grita fuerte. Casi amenazado."),
    dict(id="pisingo", nombre="Pisingo", cientifico="Dendrocygna autumnalis", clase="ave", modo="agua",
         biomas=None, T=(18, 40), agua=("en", 15), grupo=(6, 14), dens=2.0, huye=30,
         nota="Pato de pico rojo que nada en bandadas en lagos, ciénagas y remansos."),
    dict(id="cormoran", nombre="Pato cuervo", cientifico="Phalacrocorax brasilianus", clase="ave", modo="agua",
         biomas=None, T=(5, 40), agua=("en", 25), grupo=(2, 6), dens=1.0, huye=30,
         nota="Cormorán negro que nada hundido hasta el cuello y bucea tras los peces."),
    dict(id="guacamaya", nombre="Guacamaya roja", cientifico="Ara macao", clase="ave", modo="vuela",
         biomas=(6, 17, 14, 7), T=(20, 40), agua=None, grupo=(2, 4), dens=0.35, huye=0,
         nota="Cruza la selva en parejas, roja, azul y amarilla, chillando."),
    dict(id="loro", nombre="Loro real", cientifico="Amazona ochrocephala", clase="ave", modo="vuela",
         biomas=(6, 5, 7, 14, 17, 9), T=(16, 40), agua=None, grupo=(6, 16), dens=0.4, huye=0,
         nota="Bandadas verdes y bulliciosas que van y vienen entre los árboles frutales."),
    dict(id="tucan", nombre="Tucán", cientifico="Ramphastos sulfuratus", clase="ave", modo="arboreo",
         biomas=(6, 5, 17, 14), T=(18, 40), agua=None, grupo=(1, 2), dens=2.0, huye=0,
         nota="Posado en lo alto de las copas, con su pico enorme de colores."),
    dict(id="gallinazo", nombre="Gallinazo", cientifico="Coragyps atratus", clase="ave", modo="planea",
         biomas=(5, 6, 7, 8, 9, 10, 13, 14, 16, 17, 4), T=(8, 40), agua=None, grupo=(3, 9), dens=0.3, huye=0,
         nota="Planea en círculos en las corrientes de aire caliente buscando carroña."),
    dict(id="condor", nombre="Cóndor de los Andes", cientifico="Vultur gryphus", clase="ave", modo="planea",
         biomas=(3, 2, 4, 16, 15), T=(-5, 14), agua=None, grupo=(1, 1), dens=0.05, huye=0,
         nota="Ave nacional: planea sobre páramos y riscos con más de 3 m de envergadura. En peligro."),
    dict(id="pelicano", nombre="Pelícano pardo", cientifico="Pelecanus occidentalis", clase="ave", modo="mar",
         biomas=None, T=(20, 40), agua=None, grupo=(3, 8), dens=2.0, huye=0,
         nota="Vuela en fila a ras del mar a lo largo de la costa y se lanza en picada a pescar."),
    dict(id="fragata", nombre="Fragata", cientifico="Fregata magnificens", clase="ave", modo="mar",
         biomas=None, T=(20, 40), agua=None, grupo=(1, 3), dens=0.5, huye=0,
         nota="Planea alto sobre la costa sin batir las alas, con la cola en tijera."),
]
POR_ID = {e["id"]: e for e in FAUNA}


# abundancia para la vista 3D: las densidades de arriba multiplicadas por este factor (más animales a la vista; los que
# vuelan, menos, para que el cielo no se llene de bandadas)
ABUNDANCIA = {"vuela": 1.5, "planea": 1.5, "mar": 1.5}
ABUNDANCIA_BASE = 3.0


def catalogo() -> list:
    """El catálogo para el cliente (listas en vez de tuplas; densidad ya multiplicada por la abundancia)."""
    out = []
    for e in FAUNA:
        d = dict(e)
        d["dens"] = round(e["dens"] * ABUNDANCIA.get(e["modo"], ABUNDANCIA_BASE), 3)
        for k in ("biomas", "T", "agua", "grupo"):
            if d.get(k) is not None:
                d[k] = list(d[k])
        out.append(d)
    return out


def _agua(c, lago, mar):
    """Máscaras del agua para el hábitat: ríos (con su ancho), lagos, mar, y la distancia [celdas] a ríos y lagos."""
    from scipy.ndimage import distance_transform_edt
    rios = np.asarray(c["rios"], bool)
    W = np.asarray(c["ancho_cauce"], np.float32) if "ancho_cauce" in c else np.where(rios, 3.0, 0.0)
    # para "cerca" y "orilla" cuentan los ríos de verdad (de 4 m de ancho o más) y los lagos, no cada hilo de arroyo
    agua_dulce = (rios & (W >= 4.0)) | lago
    d = distance_transform_edt(~agua_dulce) if agua_dulce.any() else np.full(rios.shape, 1e9)
    return rios, W, d


def habitat(e, c, T, bioma, dx, continental, lago, mar, agua=None) -> np.ndarray:
    """Máscara de las celdas donde vive la especie e."""
    rios, W, d = agua or _agua(c, lago, mar)
    m = np.ones(bioma.shape, bool) if e["biomas"] is None else np.isin(bioma, e["biomas"])
    m &= (T >= e["T"][0]) & (T <= e["T"][1])
    if e["modo"] == "mar":
        if continental or not mar.any():
            return np.zeros(bioma.shape, bool)
        from scipy.ndimage import distance_transform_edt
        dm = distance_transform_edt(~mar) * dx
        dt = distance_transform_edt(mar) * dx
        return (mar & (dt < 800)) | (~mar & (dm < 300))           # la franja de costa, del lado del mar y de la tierra
    a = e["agua"]
    if a is None:
        m &= ~(rios | lago | mar) if e["modo"] in ("tierra", "arboreo") else ~mar
    elif a[0] == "cerca":
        m &= (d * dx <= a[1]) & ~mar
    elif a[0] == "orilla":
        m = (d * dx <= a[1]) & (d > 0) & (T >= e["T"][0]) & (T <= e["T"][1]) & ~mar
    elif a[0] == "en":
        # los lagos sirven a los que viven en aguas quietas; los que piden ríos grandes (delfín) solo van en ellos
        m = ((rios & (W >= a[1])) | (lago if a[1] < 30 else False)) & (T >= e["T"][0]) & (T <= e["T"][1])
    return m


def riqueza(c, T, bioma, dx, continental, lago, mar) -> np.ndarray:
    """Número de especies del catálogo que viven en cada celda."""
    ag = _agua(c, lago, mar)
    r = np.zeros(bioma.shape, np.uint8)
    for e in FAUNA:
        r += habitat(e, c, T, bioma, dx, continental, lago, mar, ag).astype(np.uint8)
    return r

