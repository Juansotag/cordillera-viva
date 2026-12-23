"""
Herramienta web local para el simulador de orografía.

    python app/servidor.py                         -> abre http://127.0.0.1:5050
    python app/servidor.py --puerto=8000 --sin-navegador

Cada mapa que generas se guarda en mis_mapas/ y se simula en su propio proceso: puedes lanzar
varios, seguir usando la página y volver a abrirlos después (pestaña Mis mapas).
Todo corre en tu computador; el servidor solo escucha en 127.0.0.1.
"""
from __future__ import annotations

import io
import json
import math
import os
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
import zipfile
from collections import OrderedDict

import numpy as np
from flask import Flask, jsonify, request, send_file, send_from_directory

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)
import orografia as og  # noqa: E402
import mapas  # noqa: E402
import fauna  # noqa: E402
import empalmes  # noqa: E402
import territorio  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
from matplotlib import colormaps  # noqa: E402
from matplotlib.colors import to_hex, to_rgb  # noqa: E402
from PIL import Image  # noqa: E402

app = Flask(__name__, static_folder=os.path.join(AQUI, "static"))
ABIERTOS: "OrderedDict[str, dict]" = OrderedDict()   # mapas cargados en memoria
MAX_ABIERTOS = 2
CANDADO = threading.Lock()
CARGANDO: dict = {}                                  # un candado por mapa mientras se lee del disco
PIXELES_MAX = 1400            # las imágenes del mapa se reducen a este tamaño como máximo
COLORES_LITO = ("#d9c7a0", "#6e6259", "#e8a33d", "#c0392b")
NOMBRES_LITO = ("roca blanda", "roca dura", "sedimento", "zona de falla")
COLORES_REGIMEN = ("#00000000", "#d98c4a", "#7fb2d9", "#1f4fbf")


def _f(d, k, defecto, tipo=float):
    return mapas._f(d, k, defecto, tipo)


@app.errorhandler(Exception)
def _error(ex):
    """Errores sin capturar: JSON con mensaje. Datos mal formados (tipos, faltantes) son 400, el resto 500."""
    from werkzeug.exceptions import HTTPException
    if isinstance(ex, HTTPException):
        return jsonify(error=ex.description), ex.code
    if isinstance(ex, (ValueError, KeyError, TypeError, IndexError)):
        return jsonify(error=f"Datos inválidos: {ex}"), 400
    import traceback
    traceback.print_exc()
    return jsonify(error=f"Error interno: {type(ex).__name__}: {ex}"), 500


# ----------------------------------------------------------------------------
# Generar mapas (procesos en segundo plano)
# ----------------------------------------------------------------------------
@app.post("/api/estimar")
def api_estimar():
    try:
        return jsonify(mapas.estimar(request.get_json(force=True) or {}))
    except Exception as ex:
        return jsonify(error=str(ex)), 400


@app.post("/api/simular")
def api_simular():
    d = request.get_json(force=True) or {}
    try:
        mid = mapas.crear(d)
    except Exception as ex:
        return jsonify(error=str(ex)), 400
    mapas.planificar()
    return jsonify(id=mid)


@app.get("/api/mapas")
def api_mapas():
    mapas.planificar()
    return jsonify(mapas=mapas.listar())


_CANDADO_MINI = threading.Lock()


def _miniatura_satelite(mid, lado=360):
    """Miniatura en vista satélite hecha desde el GeoTIFF guardado, leído ya reducido (no carga el mapa completo,
    que en mapas grandes pesa GB). Se guarda junto al mapa para no rehacerla."""
    import rasterio
    from rasterio.enums import Resampling
    from types import SimpleNamespace
    from dataclasses import replace as _rep
    from PIL import Image
    c = mapas.carpeta(mid)
    with rasterio.open(os.path.join(c, "mapa.tif")) as src:
        chico = src.height * src.width <= 4_000_000
    if chico:
        # mapas que caben de sobra en memoria: el mismo dibujo que la vista satélite del mapa abierto (con los biomas
        # de ahora: selva inundable, ríos anchos...), reducido al tamaño de la miniatura
        tr = _cargar(mid)
        ny, nx = tr["res"].z.shape
        img = _render(tr, "satelite", f=max(1, math.ceil(max(ny, nx) / lado)))[0]
        ruta = os.path.join(c, "miniatura_satelite.png")
        Image.fromarray((np.flipud(np.clip(img, 0, 1)) * 255).astype(np.uint8)).save(ruta + ".tmp", format="PNG")
        os.replace(ruta + ".tmp", ruta)
        return ruta
    with rasterio.open(os.path.join(c, "mapa.tif")) as src:
        nombres = list(src.descriptions)
        if not all(nombres):
            nombres = src.tags().get("BANDAS", "").split(",")
        f = max(1, math.ceil(max(src.height, src.width) / lado))
        forma = (math.ceil(src.height / f), math.ceil(src.width / f))

        def leer(n, rs=Resampling.average):
            if n not in nombres:
                return None
            return np.flipud(src.read(nombres.index(n) + 1, out_shape=forma, resampling=rs)).astype(np.float32)
        z = leer("elevacion")
        cob, temp, veg = leer("cobertura", Resampling.nearest), leer("temperatura"), leer("vegetacion")
        # al leer reducido no hay "máximo": un bloque con río tiene promedio > 0, y el área del río se recupera
        # multiplicando el promedio por las f² celdas del bloque (el resto del bloque aporta poco)
        capas = {"pendiente": np.tan(np.radians(leer("pendiente_grados"))), "rios": leer("rios") > 0.5 / (f * f),
                 "area": leer("area_drenaje") * f * f}
        lp = leer("lago_prof")
        if lp is not None:
            capas["lago_prof"] = lp
        fr_rio = leer("rios")
        for k in ("ancho_cauce", "prof_cauce"):    # el río con su ancho real: promedio del bloque / fracción de río
            v_ = leer(k)
            if v_ is not None and fr_rio is not None:
                capas[k] = np.where(fr_rio > 0, v_ / np.maximum(fr_rio, 1e-6), 0.0).astype(np.float32)
    resumen = mapas._leer(os.path.join(c, "resumen.json"), {})
    params = mapas._leer(os.path.join(c, "parametros.json"), {})
    try:
        p = mapas.construir(params)["params"]
    except Exception:  # noqa: BLE001
        p = og.Parametros()
    p = _rep(p, dx=float(resumen.get("dx", p.dx)), continental=bool(resumen.get("continental", p.continental)),
             nivel_mar=float(resumen.get("nivel_mar", 0.0)))
    res = SimpleNamespace(z=z, cobertura=None if cob is None else cob.astype(np.uint8), temperatura=temp,
                          vegetacion=veg, params=p)
    nm = float(z.min()) - 0.01 if p.continental else p.nivel_mar
    win = (slice(0, z.shape[0]), slice(0, z.shape[1]))
    img = _satelite({"res": res, "capas": capas}, lambda a, modo="media": np.asarray(a), z, p.dx * f, nm, z > nm, 1, win)
    ruta = os.path.join(c, "miniatura_satelite.png")
    Image.fromarray((np.flipud(img) * 255).astype(np.uint8)).save(ruta + ".tmp", format="PNG")
    os.replace(ruta + ".tmp", ruta)
    return ruta


@app.get("/api/mapas/<mid>/miniatura.png")
def api_miniatura(mid):
    """Miniatura de la galería: la vista satélite (se hace la primera vez que se pide); si no se puede, el relieve."""
    c = mapas.carpeta(mid)
    ruta = os.path.join(c, "miniatura_satelite.png")
    if not os.path.exists(ruta) and os.path.exists(os.path.join(c, "mapa.tif"))             and mapas.leer_estado(mid).get("estado") == "listo":
        with _CANDADO_MINI:                              # de a una: la galería pide muchas a la vez
            if not os.path.exists(ruta):
                try:
                    _miniatura_satelite(mid)
                except Exception:  # noqa: BLE001
                    import traceback
                    traceback.print_exc()
    if not os.path.exists(ruta):
        ruta = os.path.join(c, "miniatura.png")
    if not os.path.exists(ruta):
        return jsonify(error="Sin miniatura"), 404
    return send_file(ruta, mimetype="image/png", max_age=3600)


@app.get("/api/mapas/<mid>/parametros")
def api_parametros(mid):
    return jsonify(mapas._leer(os.path.join(mapas.carpeta(mid), "parametros.json"), {}))


@app.post("/api/mapas/<mid>/cancelar")
def api_cancelar(mid):
    mapas.cancelar(mid)
    mapas.planificar()
    return jsonify(ok=True)


def _es_admin():
    """¿La petición trae la clave de administrador? (encabezado X-Clave; la página la manda si se abrió con ?clave=)"""
    return bool(mapas.CLAVE_ADMIN) and request.headers.get("X-Clave", "") == mapas.CLAVE_ADMIN


@app.delete("/api/mapas/<mid>")
def api_borrar(mid):
    if mapas.DEMO and not _es_admin():
        return jsonify(error="En la demostración no se borran mapas."), 403
    with CANDADO:
        ABIERTOS.pop(mid, None)
    mapas.borrar(mid)
    mapas.planificar()
    return jsonify(ok=True)


def _cargar(mid: str) -> dict:
    """Lee un mapa guardado y lo deja listo para mostrar, leer valores y rutear."""
    import rasterio
    c = mapas.carpeta(mid)
    with rasterio.open(os.path.join(c, "mapa.tif")) as src:
        nombres = list(src.descriptions)
        if not all(nombres):
            nombres = src.tags().get("BANDAS", "").split(",")
        b = {n: np.flipud(src.read(i + 1)) for i, n in enumerate(nombres)}
    resumen = mapas._leer(os.path.join(c, "resumen.json"), {})
    params = mapas._leer(os.path.join(c, "parametros.json"), {})
    estado = mapas._leer(os.path.join(c, "estado.json"), {})
    try:                                             # los mismos parámetros con que se simuló (límite de árboles, lluvia...)
        p = mapas.construir(params)["params"]
    except Exception:  # noqa: BLE001  (mapas viejos o formularios incompletos)
        p = og.Parametros()
    from dataclasses import replace as _rep
    p = _rep(p, dx=float(resumen["dx"]), continental=bool(resumen.get("continental")),
             nivel_mar=float(resumen.get("nivel_mar", 0.0)), tiempo_total=resumen.get("tiempo_Ma", 1) * 1e6)
    with np.load(os.path.join(c, "historia.npz")) as h:
        historia, tiempos = h["historia"], h["tiempos"]
    z = b.pop("elevacion").astype(np.float64)
    entero = lambda k, t: b[k].astype(t) if k in b else None
    res = og.Resultado(z=z, z0=b.get("elevacion_inicial"), params=p, tiempos=tiempos, historia=historia,
                       serie=resumen.get("serie", {}), sedimento=b.get("sedimento"), precipitacion=b.get("precipitacion"),
                       litologia=entero("litologia", np.int8) if "litologia" in b else np.zeros(z.shape, np.int8),
                       levantamiento=b.get("levantamiento"), vegetacion=b.get("vegetacion"),
                       cobertura=entero("cobertura", np.uint8), temperatura=b.get("temperatura"))
    capas = {"z": z, "pendiente": np.tan(np.radians(b["pendiente_grados"])).astype(np.float32),
             "area": b["area_drenaje"], "caudal": b["caudal"], "rios": b["rios"] > 0.5,
             "strahler": b["strahler"].astype(np.int16), "hand": b["hand"], "twi": b["twi"], "oceano": b["oceano"] > 0.5}
    for k in ("sedimento", "precipitacion", "levantamiento", "vegetacion", "temperatura"):
        if getattr(res, k) is not None:
            capas[k] = getattr(res, k)
    capas["litologia"] = res.litologia
    if res.cobertura is not None:
        capas["cobertura"] = res.cobertura
    for k in mapas.CAPAS_AGUA:
        if k in b:
            capas[k] = b[k].astype(np.uint8) if k in ("regimen", "agua") else b[k]
    tr = {"id": mid, "res": res, "capas": capas, "resumen": resumen, "parametros": params, "cache": {},
          "nombre": estado.get("nombre", mid), "estado": estado, "rutas": [], "carpeta": c}
    _aplicar_clima(tr)
    return tr


def _clima_de(tr):
    """Ajustes de clima del mapa: los guardados en clima.json o, si no hay, los de su simulación. Los mapas hechos con
    los valores de antes (24 °C al nivel del mar, 6,5 °C/km, límite de árboles a 7 °C) pasan a los de Colombia."""
    guardado = mapas._leer(os.path.join(tr["carpeta"], "clima.json"), None)
    if guardado:
        return guardado
    par, p = tr["parametros"], tr["res"].params
    T_mar = float(par.get("T_mar", 24.0))
    viejo = "cota_agua" not in par                   # hecho antes de que hubiera cota del agua: valores de antes
    return {"T_mar": 28.0 if viejo and abs(T_mar - 24.0) < 1e-6 else T_mar,
            "gradiente": 5.5 if viejo else float(par.get("gradiente", 5.5)),
            "cota_agua": float(par.get("cota_agua", 0.0)), "agua_dulce": bool(par.get("agua_dulce", False))}


def _manchas(shape, paso):
    """Ruido suave de media ~0 y desviación ~1 (valores al azar cada 'paso' celdas, interpolados), fijo por mapa."""
    from scipy.ndimage import zoom
    ny, nx = shape
    g = np.random.default_rng(12345).standard_normal((ny // paso + 3, nx // paso + 3)).astype(np.float32)
    f = zoom(g, paso, order=3)[:ny, :nx]
    return (f / max(float(f.std()), 1e-6)).astype(np.float32)


def _reparar_vegetacion(tr):
    """Mapas hechos antes de LAGO_MIN_VEG: el motor contaba como lago (sin plantas) toda celda 1 mm bajo su cota de
    desborde, y las llanuras aluviales, llenas de charcos de centímetros, quedaban enteras de arena. Aquí esas celdas
    (sin plantas, en una depresión de menos de 0,1 m, fuera del mar y de los lagos de verdad) reciben la vegetación
    que les da el clima y el relieve. La erosión del último paso no está guardada; en una llanura es casi nula."""
    res, c = tr["res"], tr["capas"]
    tr["veg_reparada"] = True
    z, V = res.z, np.asarray(res.vegetacion, np.float32)
    borde = np.zeros(z.shape, bool)
    borde[0, :] = borde[-1, :] = borde[:, 0] = borde[:, -1] = True
    base = borde if (res.params.sedimentos or res.params.continental) else borde | (z <= res.params.nivel_mar)
    hondo = og._priority_flood(z, base, 1e-6) - z
    mar = c["oceano"]
    charco = (hondo > 1e-3) & (hondo <= og.LAGO_MIN_VEG) & ~mar & (V < 1e-4)
    if not charco.any():
        return
    P = res.precipitacion if res.precipitacion is not None else np.full(z.shape, res.params.P)
    V0, _, _ = og.vegetacion_mapa(z, np.asarray(P, np.float64), np.asarray(c["area"], np.float64),
                                  np.asarray(c["pendiente"], np.float64), np.zeros(z.shape), res.litologia, mar,
                                  hondo > og.LAGO_MIN_VEG, res.params)
    V = V.copy()
    V[charco] = V0[charco]
    res.vegetacion = V
    c["vegetacion"] = V


def _aplicar_clima(tr, ajustes=None):
    """Temperatura con altitud absoluta, cobertura y biomas del mapa según sus ajustes de clima (sin volver a simular:
    el relieve no cambia, solo el clima, la vegetación y los biomas)."""
    from dataclasses import replace as _rep
    res, c = tr["res"], tr["capas"]
    a = ajustes or _clima_de(tr)
    p = _rep(res.params, T_mar=float(a["T_mar"]), gradiente_termico=float(a["gradiente"]),
             cota_agua=float(a["cota_agua"]), agua_dulce=bool(a["agua_dulce"]),
             T_bosque=10.5 if abs(res.params.T_bosque - 7.0) < 1e-6 else res.params.T_bosque)
    res.params = p
    z = res.z
    T = og.temperatura_media(z, p).astype(np.float32)
    mar = c["oceano"]
    lago = c["lago_prof"] > 0.05 if "lago_prof" in c else np.zeros(z.shape, bool)
    if res.vegetacion is not None and not tr.get("veg_reparada"):
        _reparar_vegetacion(tr)
    V = res.vegetacion if res.vegetacion is not None else np.full(z.shape, 0.6, np.float32)
    twi = np.nan_to_num(np.asarray(c["twi"], np.float64), nan=0.0)
    # para clasificar humedales, el índice de humedad lleva una variación suave (±1,2, manchas de ~150 m): en una
    # llanura plana el TWI es casi un plano y los humedales salían con bordes rectos de regla
    twi = twi + 1.2 * _manchas(z.shape, max(4, int(round(150.0 / max(p.dx, 1e-6)))))
    P = res.precipitacion if res.precipitacion is not None else p.P
    res.temperatura = T
    c["temperatura"] = T
    if res.cobertura is not None:
        res.cobertura = og.cobertura(V, T, twi, z, mar, lago, p)
        c["cobertura"] = res.cobertura
    c["bioma"] = og.biomas(T, P, twi, V, z, np.asarray(c["pendiente"], np.float64), mar, lago, c["rios"],
                           np.asarray(c["area"], np.float64), p.dx, p)
    if res.cobertura is not None:                    # la selva inundable es bosque, no humedal (suelo de hojarasca)
        res.cobertura = np.where((c["bioma"] == 17) & (res.cobertura == 6), np.uint8(5), res.cobertura).astype(np.uint8)
        c["cobertura"] = res.cobertura
    tr["clima"] = a
    tr["cache"] = {}
    c.pop("fauna_riqueza", None)


@app.get("/api/clima/<mid>")
def api_clima(mid):
    """Ajustes de clima del mapa y qué fracción de la tierra ocupa cada bioma."""
    tr, err = _abierto(mid)
    if err:
        return err
    b = tr["capas"]["bioma"]
    tierra = b > 0
    frac = {og.BIOMAS[k]: round(float(np.mean(b[tierra] == k)) * 100, 1) for k in np.unique(b[tierra])} if tierra.any() else {}
    return jsonify(clima=tr["clima"], continental=bool(tr["res"].params.continental), biomas=frac,
                   z_min=float(tr["res"].z.min()), z_max=float(tr["res"].z.max()))


@app.post("/api/clima/<mid>")
def api_clima_cambiar(mid):
    """Cambia el clima de un mapa ya hecho (temperatura al nivel del mar, °C/km, cota del agua y si es un lago) y
    recalcula temperatura, cobertura y biomas. Se guarda en clima.json."""
    tr, err = _abierto(mid)
    if err:
        return err
    d = request.get_json(force=True) or {}
    a = dict(tr["clima"])
    a["T_mar"] = float(np.clip(_f(d, "T_mar", a["T_mar"]), -10, 35))
    a["gradiente"] = float(np.clip(_f(d, "gradiente", a["gradiente"]), 3.0, 9.0))
    a["cota_agua"] = float(np.clip(_f(d, "cota_agua", a["cota_agua"]), 0, 6000))
    a["agua_dulce"] = bool(d.get("agua_dulce", a["agua_dulce"]))
    _aplicar_clima(tr, a)
    with open(os.path.join(tr["carpeta"], "clima.json"), "w", encoding="utf-8") as fh:
        json.dump(a, fh, ensure_ascii=False, indent=1)
    for f_ in ("miniatura_satelite.png",):                       # la miniatura cambia con la cobertura
        try:
            os.remove(os.path.join(tr["carpeta"], f_))
        except OSError:
            pass
    return api_clima(mid)


def _abierto(mid):
    with CANDADO:
        tr = ABIERTOS.get(mid)
        if tr is not None:
            ABIERTOS.move_to_end(mid)
            return tr, None
    try:
        est = mapas.leer_estado(mid)
    except ValueError as ex:
        return None, (jsonify(error=str(ex)), 400)
    if est.get("estado") != "listo":
        return None, (jsonify(error="Ese mapa no está listo o ya no existe."), 404)
    with CANDADO:
        cand = CARGANDO.setdefault(mid, threading.Lock())
    with cand:                                       # el segundo que llega espera y usa lo que cargó el primero
        with CANDADO:
            tr = ABIERTOS.get(mid)
        if tr is not None:
            return tr, None
        try:
            tr = _cargar(mid)
        except MemoryError:
            return None, (jsonify(error="No hay memoria para abrir este mapa. Cierra otras simulaciones e intenta de nuevo."), 507)
        except (OSError, KeyError) as ex:
            return None, (jsonify(error=f"No pude leer los archivos de este mapa ({type(ex).__name__}: {ex})."), 500)
        with CANDADO:
            ABIERTOS[mid] = tr
            while len(ABIERTOS) > MAX_ABIERTOS:
                ABIERTOS.popitem(last=False)
    return tr, None


def CAPAS_DISPONIBLES(tr):
    res, c = tr["res"], tr["capas"]
    capas = ["satelite", "relieve", "rios"]
    if "agua" in c:
        capas += ["regimen", "inundacion", "freatico"]   # "agua" quedó dentro de "rios"
    capas += ["pendiente", "hand", "precipitacion"]
    if res.sedimento is not None:
        capas.append("sedimento")
    capas.append("litologia")
    if res.cobertura is not None:
        capas += ["biomas", "cobertura", "vegetacion", "temperatura", "fauna"]
    if res.levantamiento is not None and np.ptp(res.levantamiento) > 0:
        capas.append("levantamiento")
    return capas


@app.get("/api/estado/<mid>")
def api_estado(mid):
    tr, err = _abierto(mid)
    if err:
        return err
    res, r = tr["res"], tr["resumen"]
    ny, nx = res.z.shape
    m = {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in (r.get("metricas") or {}).items()}
    f = max(1, math.ceil(max(ny, nx) / PIXELES_MAX))
    return jsonify(id=mid, nombre=tr["nombre"], estado="listo", L_km=nx * res.params.dx / 1000,
                   L_km_y=ny * res.params.dx / 1000, nx=nx, ny=ny, dx=res.params.dx, z_min=float(res.z.min()),
                   z_max=float(res.z.max()), continental=res.params.continental, metricas=m, cobertura=r.get("cobertura", {}),
                   agua=r.get("agua", {}), capas=CAPAS_DISPONIBLES(tr), n_historia=len(res.historia),
                   tiempos_Ma=[t / 1e6 for t in res.tiempos], tiempo_Ma=r.get("tiempo_Ma"), multiescala=r.get("multiescala"),
                   segundos=tr["estado"].get("segundos"), img_px=[math.ceil(nx / f), math.ceil(ny / f)],
                   parametros=tr["parametros"], clima=tr.get("clima"))


# ----------------------------------------------------------------------------
# Capas: imágenes y leyendas
# ----------------------------------------------------------------------------
def _reducir(a, f, modo="media"):
    if f <= 1:
        return a
    ny, nx = a.shape[:2]
    pad = ((0, (-ny) % f), (0, (-nx) % f)) + ((0, 0),) * (a.ndim - 2)
    if pad[0][1] or pad[1][1]:
        a = np.pad(a, pad, mode="edge")
    b = a.reshape(a.shape[0] // f, f, a.shape[1] // f, f, *a.shape[2:])
    if modo == "max":
        return b.max(axis=(1, 3))
    if modo == "moda":                       # clases: la de la esquina del bloque (rápido y estable)
        return b[:, 0, :, 0]
    return b.mean(axis=(1, 3))


def _rampa(cmap, n=7):
    return [to_hex(colormaps[cmap](t)) for t in np.linspace(0, 1, n)]


def _escalar(v, cmap, vmin, vmax):
    x = np.clip((v - vmin) / max(vmax - vmin, 1e-12), 0, 1)
    return colormaps[cmap](np.nan_to_num(x))[..., :3]


def _ventana(tr, args):
    """Recorte pedido por la vista (x0, x1, y0, y1 en km). Devuelve (slices, factor)."""
    res = tr["res"]
    ny, nx = res.z.shape
    dx = res.params.dx
    if args.get("x0") is None:
        return (slice(0, ny), slice(0, nx)), max(1, math.ceil(max(ny, nx) / PIXELES_MAX))
    j0 = int(np.clip(math.floor(float(args["x0"]) * 1000 / dx), 0, nx - 1))
    j1 = int(np.clip(math.ceil(float(args["x1"]) * 1000 / dx), j0 + 1, nx))
    i0 = int(np.clip(math.floor(float(args["y0"]) * 1000 / dx), 0, ny - 1))
    i1 = int(np.clip(math.ceil(float(args["y1"]) * 1000 / dx), i0 + 1, ny))
    return (slice(i0, i1), slice(j0, j1)), max(1, math.ceil(max(i1 - i0, j1 - j0) / PIXELES_MAX))


# color natural de cada bioma (índices de og.BIOMAS) visto desde arriba
COLOR_SATELITE_BIOMA = {
    0: (0.30, 0.38, 0.26), 1: (0.93, 0.94, 0.96), 2: (0.58, 0.55, 0.47), 3: (0.56, 0.54, 0.37),
    4: (0.15, 0.25, 0.12), 5: (0.15, 0.28, 0.11), 6: (0.09, 0.22, 0.08), 7: (0.36, 0.37, 0.20),
    8: (0.64, 0.56, 0.41), 9: (0.60, 0.59, 0.33), 10: (0.42, 0.50, 0.30), 11: (0.10, 0.22, 0.14),
    12: (0.82, 0.76, 0.60), 13: (0.30, 0.38, 0.26), 14: (0.11, 0.24, 0.10), 15: (0.58, 0.51, 0.41),
    16: (0.37, 0.41, 0.22), 17: (0.10, 0.24, 0.10)}               # 17: selva inundable


def _leyenda_satelite(tr, win):
    """Leyenda de la vista satelital: los biomas presentes con su color natural."""
    c = tr["capas"]
    if "bioma" not in c:
        return [["bosque", "#22401b"], ["matorral", "#5e6838"], ["pastizal", "#7d8a4c"], ["páramo", "#8f8a5e"],
                ["roca y suelo desnudo", "#8a7f71"], ["arena", "#d1c29a"], ["agua", "#1d3a40"]]
    bi = np.asarray(c["bioma"])[win]
    cuenta = np.bincount(bi.ravel(), minlength=len(og.BIOMAS))
    hay = [k for k in range(1, len(og.BIOMAS)) if cuenta[k] > 0.002 * bi.size]
    return [[og.BIOMAS[k], to_hex(COLOR_SATELITE_BIOMA[k])] for k in hay] + [["agua", "#1d3a40"]]


def _agua_rios_img(z, rios, W, H, S, V, mar, lago, dxr):
    """Fracción de cada píxel cubierta por el agua de los ríos, en la malla de una imagen (celdas de dxr m): el cauce
    con su ancho real (W, en m) y, en los ríos anchos y de poca pendiente, el mismo "lago alargado" de la vista 3D (el
    fondo del valle junto al cauce bajo la cota del río; la tierra desnuda hasta un poco más arriba). Antes las imágenes
    pintaban cada río como una línea de un píxel aunque midiera 100 m de ancho."""
    from scipy.ndimage import distance_transform_edt, binary_propagation
    out = np.zeros(z.shape, np.float32)
    if W is None or not rios.any():
        return out
    W = np.where(rios, np.nan_to_num(np.asarray(W, np.float64)), 0.0)
    d, (iw, jw) = distance_transform_edt(~rios, return_indices=True)
    d = d * dxr
    Wn = W[iw, jw]
    out = np.where(d == 0, np.minimum(1.0, Wn / dxr), np.clip((Wn / 2 - d) / dxr + 0.5, 0.0, 1.0)).astype(np.float32)
    del d, iw, jw, Wn
    ancho = rios & (W >= 2.5) & (np.asarray(S) < 0.02)
    if ancho.any():
        dW, (iw, jw) = distance_transform_edt(~ancho, return_indices=True)
        dW = dW * dxr
        lvW = z[iw, jw] - 0.3
        Wa = W[iw, jw]
        HW = np.asarray(H, np.float64)[iw, jw] if H is not None else np.ones(z.shape)
        Rr = np.minimum(np.minimum(6.0 * Wa + 20.0, Wa + 100.0), 400.0)
        Rv = np.minimum(Rr, 0.75 * Wa + 15.0)
        Vb = np.asarray(V, np.float64) if V is not None else np.zeros(z.shape)
        cand = (dW < Rr) & ~mar & ~lago & (((z <= lvW + 0.3) & (dW < Rv)) | ((z <= lvW + 0.6 + 0.5 * HW) & (Vb < 0.3)))
        Fg = binary_propagation(ancho, mask=cand | ancho)
        out = np.maximum(out, Fg.astype(np.float32))
    return out


def _satelite(tr, R, z, dxr, nm, tierra, f, win):
    """Imagen con colores naturales, como una foto de satélite: mezcla de coberturas, roca en pendientes fuertes,
    arena en las playas, agua con su color y el relieve iluminado desde el noroeste sin exageración."""
    from matplotlib.colors import LightSource
    res, c = tr["res"], tr["capas"]
    p = res.params
    sh = z.shape
    col = {"bosque": (0.13, 0.25, 0.10), "matorral": (0.37, 0.41, 0.22), "pastizal": (0.49, 0.54, 0.30),
           "paramo": (0.56, 0.54, 0.37), "humedal": (0.30, 0.38, 0.26), "suelo": (0.58, 0.51, 0.41),
           "nieve": (0.93, 0.94, 0.96), "roca": (0.54, 0.50, 0.45), "arena": (0.82, 0.76, 0.60)}
    C = lambda k: np.array(col[k], np.float32)
    if "bioma" in c and res.vegetacion is not None:
        # color de cada bioma visto desde arriba: el bosque cerrado oscuro, la sabana y el desierto claros
        bi = np.asarray(c["bioma"])[win]
        V = np.asarray(res.vegetacion)[win]
        img = np.zeros(sh + (3,), np.float32)
        for k in np.unique(bi):
            img += _reducir((bi == k).astype(np.float32), f)[..., None] * np.array(COLOR_SATELITE_BIOMA[int(k)], np.float32)
        # dentro de cada bioma, menos vegetación deja ver el suelo (y en los bosques, los claros)
        v = np.clip(_reducir(V, f), 0, 1)[..., None]                 # V ya está recortada a la ventana
        img = img * (0.7 + 0.3 * v) + C("suelo") * 0.3 * (1 - v)
        nieve = _reducir((np.asarray(res.cobertura)[win] == 2).astype(np.float32), f)[..., None] if res.cobertura is not None else 0
        img = img * (1 - nieve) + C("nieve") * nieve
    elif res.cobertura is not None:
        cob = np.asarray(res.cobertura)[win]
        frio = (np.asarray(res.temperatura)[win] < p.T_bosque) if res.temperatura is not None else np.zeros(cob.shape, bool)
        fr = lambda m: _reducir(m.astype(np.float32), f)       # fracción de cada cobertura en la celda reducida
        img = (fr(cob == 5)[..., None] * C("bosque") + fr(cob == 4)[..., None] * C("matorral")
               + fr((cob == 3) & ~frio)[..., None] * C("pastizal") + fr((cob == 3) & frio)[..., None] * C("paramo")
               + fr(cob == 6)[..., None] * C("humedal") + fr(cob == 1)[..., None] * C("suelo") + fr(cob == 2)[..., None] * C("nieve")
               + fr(cob == 0)[..., None] * C("humedal"))
        if res.vegetacion is not None:                          # menos vegetación: se asoma el suelo
            v = np.clip(R(res.vegetacion), 0, 1)[..., None]
            img = img * (0.75 + 0.25 * v) + C("suelo") * 0.25 * (1 - v)
    else:
        img = np.broadcast_to(C("suelo"), sh + (3,)).copy()
    # grano: variación fija por celda real (no cambia al acercarse), como texturas del suelo en una foto
    I = np.arange(win[0].start, win[0].start + sh[0] * f, f)[:sh[0], None]
    J = np.arange(win[1].start, win[1].start + sh[1] * f, f)[None, :sh[1]]
    g = np.sin(I * 12.9898 + J * 78.233) * 43758.5453
    img *= (0.94 + 0.12 * (g - np.floor(g)))[..., None]
    # roca donde la pendiente real pasa de ~35°
    tg = R(c["pendiente"])
    w = np.clip((tg - 0.65) / 0.5, 0, 1)[..., None]
    img = img * (1 - w) + C("roca") * w
    # playas: poca altura sobre el mar y poca pendiente (con biomas, la playa ya es un bioma)
    if not p.continental and "bioma" not in c:
        wa = (np.clip((3.0 - (z - nm)) / 2.0, 0, 1) * np.clip((0.4 - tg) / 0.25, 0, 1))[..., None] * tierra[..., None]
        img = img * (1 - wa) + C("arena") * wa
    # relieve iluminado (sin exageración) y un poco de neblina azulada
    ls = LightSource(azdeg=315, altdeg=42)
    hs = ls.hillshade(np.where(tierra, z, nm), vert_exag=1.0, dx=dxr, dy=dxr)
    img = img * (0.45 + 0.75 * hs[..., None])
    img = img * 0.94 + np.array([0.55, 0.62, 0.70]) * 0.06
    # agua: ríos (más anchos y oscuros con más caudal), lagos y mar por profundidad
    rios = R(c["rios"].astype(np.float32), "max") > 0
    agua_c = np.array([0.11, 0.22, 0.25])
    if "lago_prof" in c:
        lp = R(c["lago_prof"], "max")
        lago = (lp > 0.05) & tierra
        pr = np.clip(lp / 8.0, 0, 1)[..., None]
        img = np.where(lago[..., None], np.array([0.16, 0.30, 0.32]) * (1 - pr) + np.array([0.06, 0.15, 0.20]) * pr, img)
        rios &= ~lago
    la = np.log10(np.maximum(R(c["area"], "max"), 1))
    amin, amax = math.log10(og.umbral_rios_m2(p.dx)), math.log10(max(float(c["area"].max()), 10))
    a = np.where(rios, 0.45 + 0.55 * np.clip((la - amin) / max(amax - amin, 1e-9), 0, 1), 0)
    # los ríos con su ancho real y el agua de los ríos anchos (como en la vista 3D), no solo una línea de un píxel
    if "ancho_cauce" in c:
        lago_ = (R(c["lago_prof"], "max") > 0.05) if "lago_prof" in c else np.zeros(z.shape, bool)
        mar_ = ~tierra if not p.continental else np.zeros(z.shape, bool)
        fr = _agua_rios_img(z, rios, R(c["ancho_cauce"], "max"),
                            R(c["prof_cauce"], "max") if "prof_cauce" in c else None, R(c["pendiente"]),
                            R(res.vegetacion) if res.vegetacion is not None else None, mar_, lago_, dxr)
        a = np.maximum(a, fr * tierra)
    a = a[..., None]
    img = img * (1 - a) + agua_c * a
    if not p.continental:
        prof = np.clip((nm - z) / 60.0, 0, 1)[..., None]
        mar = np.array([0.22, 0.47, 0.50]) * (1 - prof) ** 1.5 + np.array([0.04, 0.12, 0.24]) * (1 - (1 - prof) ** 1.5)
        img = np.where(tierra[..., None], img, mar)
    return np.clip(img, 0, 1)


def _render(tr, nombre: str, ventana=None, f=None):
    """Devuelve (imagen RGB 0-1 con fila 0 = sur, leyenda). ventana = (slice filas, slice columnas)."""
    res, c = tr["res"], tr["capas"]
    p = res.params
    ny, nx = res.z.shape
    win = ventana or (slice(0, ny), slice(0, nx))
    f = f or max(1, math.ceil(max(ny, nx) / PIXELES_MAX))
    completo = ventana is None
    ref = None if completo else tr["cache"].get(nombre) or _render(tr, nombre)[1]
    nm = float(res.z.min()) - 0.01 if p.continental else p.nivel_mar   # continente: sin mar aunque haya cotas bajo 0
    dxr = p.dx * f
    R = lambda a, modo="media": _reducir(np.asarray(a)[win], f, modo)
    z = R(res.z)
    zmax = max(float(res.z.max()), nm + 1)
    sombra = og.sombreado(z, dxr, nm, zmax=zmax)
    gris = sombra.mean(axis=2, keepdims=True) * np.ones(3)
    tierra = z > nm
    mar_ley = [] if p.continental else [["mar", "#5b8fc7"]]
    hips = [to_hex(x) for x in ("#5a8f4e", "#a3b86c", "#e3d79a", "#c49a6c", "#8c6a4f", "#f2efe9")]
    rango = lambda a, b: (ref["vmin"], ref["vmax"]) if ref and "vmin" in ref else (a, b)

    if nombre in ("relieve", "rios"):
        ley = {"tipo": "continua", "titulo": "Elevación", "unidad": "m", "vmin": max(nm, float(res.z.min())),
               "vmax": zmax, "colores": hips, "extra": mar_ley}
        if nombre == "relieve":
            return sombra, ley
        # capa "Agua": ríos, lagos y humedales sobre el relieve (los ríos no se dibujan dentro de los lagos)
        rios = R(c["rios"].astype(np.float32), "max") > 0
        lago = np.zeros(z.shape, bool)
        if "lago_prof" in c:
            lp = R(c["lago_prof"], "max")
            lago = (lp > 0.05) & tierra
            rios &= ~lago
        area = R(c["area"], "max")
        la = np.log10(np.maximum(area, 1))
        amin, amax = math.log10(og.umbral_rios_m2(p.dx)), math.log10(max(float(c["area"].max()), 10))
        alfa = np.zeros(z.shape)
        alfa[rios] = 0.35 + 0.65 * np.clip((la[rios] - amin) / max(amax - amin, 1e-9), 0, 1)
        img = sombra * (1 - alfa[..., None]) + np.array([0.08, 0.30, 0.75]) * alfa[..., None]
        extra = [["río (más oscuro = más caudal)", "#144dbf"]]
        if "agua" in c:
            hum = (R(c["agua"], "max").astype(int) == 4) & ~lago & ~rios & tierra
            img = np.where(hum[..., None], img * 0.55 + np.array(to_rgb("#58a89a")) * 0.45, img)
            if hum.any():
                extra.append(["humedal / suelo saturado", "#58a89a"])
        if lago.any():
            todo = c["lago_prof"][c["lago_prof"] > 0.05]
            pr = np.clip(lp / max(float(np.percentile(todo, 95)) if todo.size else 1, 0.5), 0, 1)[..., None]
            somero, hondo = np.array([0.45, 0.68, 0.88]), np.array([0.10, 0.27, 0.58])
            col = somero * (1 - pr) + hondo * pr
            img = np.where(lago[..., None], col * (0.85 + 0.15 * sombra), img)
            extra.append(["lago (más oscuro = más hondo)", "#2f63a8"])
        ley["extra"] = mar_ley + extra
        return img, ley
    if nombre == "agua":
        cols = np.array([to_rgb(h[:7]) for h in og.COLORES_AGUA])
        a = R(c["agua"], "max").astype(int)
        lp = R(c["lago_prof"], "max")
        img = sombra * 0.55 + gris * 0.45
        hay = a > 0
        mezcla = np.where(a == 4, 0.5, np.where(a == 5, 0.55, 0.9))[..., None]
        img = np.where(hay[..., None], img * (1 - mezcla) + cols[a] * mezcla, img)
        prof = np.clip(lp / max(float(np.percentile(c["lago_prof"][c["lago_prof"] > 0], 95)) if (c["lago_prof"] > 0).any() else 1, 1), 0, 1)
        img = np.where((a == 2)[..., None], img * (1 - 0.35 * prof[..., None]), img)
        presentes = sorted(set(np.unique(a).tolist()) - {0})
        return img, {"tipo": "categorias", "titulo": "Agua superficial y suelo saturado",
                     "items": [[og.CLASES_AGUA[k], og.COLORES_AGUA[k][:7]] for k in presentes if not (p.continental and k == 1)]}
    if nombre == "regimen":
        reg = R(c["regimen"], "max").astype(int)
        lago = (R(c["lago_prof"], "max") > 0.05) & tierra if "lago_prof" in c else np.zeros(z.shape, bool)
        reg[lago] = 0                                        # dentro de un lago no hay cauce que dibujar
        cols = np.array([to_rgb(h[:7]) for h in COLORES_REGIMEN])
        img = gris * 0.5 + sombra * 0.5
        img = np.where((reg > 0)[..., None], cols[reg], img)
        img = np.where(lago[..., None], np.array(to_rgb("#2f63a8")) * (0.85 + 0.15 * sombra), img)
        presentes = sorted(set(np.unique(reg).tolist()) - {0})
        return img, {"tipo": "categorias", "titulo": "Régimen de los cauces",
                     "items": [[og.REGIMENES[k], COLORES_REGIMEN[k]] for k in presentes]
                     + ([["lago", "#2f63a8"]] if lago.any() else []) + mar_ley}
    if nombre == "inundacion":
        v = R(c["inundacion_m"], "max")
        a, b = rango(0, max(float(np.percentile(c["inundacion_m"][c["inundacion_m"] > 0], 98))
                            if (c["inundacion_m"] > 0).any() else 1, 0.5))
        color = _escalar(v, "Blues", -0.25 * b, b)
        img = np.where((v > 0.05)[..., None], gris * 0.25 + color * 0.8, gris * 0.55 + sombra * 0.45)
        T = (tr["resumen"].get("agua") or {}).get("periodo_retorno_anios", 100)
        return np.clip(img, 0, 1), {"tipo": "continua", "titulo": f"Profundidad en la creciente de {T:g} años",
                                    "unidad": "m", "vmin": a, "vmax": b, "colores": _rampa("Blues")[2:], "extra": mar_ley}
    if nombre == "satelite":
        return _satelite(tr, R, z, dxr, nm, tierra, f, win), {
            "tipo": "categorias", "titulo": "Vista satelital (colores naturales)",
            "items": _leyenda_satelite(tr, win)}
    if nombre == "biomas":
        cols = np.array([to_rgb(h) for h in og.COLORES_BIOMAS])
        bi = R(c["bioma"], "moda")
        img = (gris * 0.5 + 0.5) * 0.2 + cols[bi] * 0.8
        presentes = sorted(set(np.unique(bi).tolist()))
        return img, {"tipo": "categorias", "titulo": "Biomas",
                     "items": [[og.BIOMAS[k], og.COLORES_BIOMAS[k]] for k in presentes]}
    if nombre == "cobertura":
        cols = np.array([to_rgb(h) for h in og.COLORES_COBERTURA])
        cob = R(res.cobertura, "moda")
        img = (gris * 0.5 + 0.5) * 0.15 + cols[cob] * 0.85
        presentes = sorted(set(np.unique(cob).tolist()))
        return img, {"tipo": "categorias", "titulo": "Cobertura del suelo",
                     "items": [[og.COBERTURAS[k], og.COLORES_COBERTURA[k]] for k in presentes]}
    if nombre == "litologia":
        cols = np.array([to_rgb(h) for h in COLORES_LITO])
        lito = R(res.litologia, "moda")
        alfa = np.where(tierra, 0.75, 0)[..., None]
        img = sombra * (1 - alfa) + cols[lito] * alfa
        presentes = sorted(set(np.unique(lito[tierra]).tolist())) if tierra.any() else []
        return img, {"tipo": "categorias", "titulo": "Roca aflorante",
                     "items": [[NOMBRES_LITO[k], COLORES_LITO[k]] for k in presentes] + mar_ley}
    if nombre == "pendiente":
        v, cmap, t, u = np.degrees(np.arctan(R(c["pendiente"]))), "magma_r", "Pendiente", "°"
        a, b = rango(0, 35)
    elif nombre == "hand":
        v = R(c["hand"])
        t_ = c["hand"][~c["oceano"]] if (~c["oceano"]).any() else np.array([1.0])
        a, b = rango(0, float(np.nanpercentile(t_[::max(1, t_.size // 200000)], 95)))
        cmap, t, u = "YlGnBu_r", "Altura sobre el cauce más cercano (HAND)", "m"
    elif nombre == "freatico":
        v = R(c["freatico_prof"])
        tt = c["freatico_prof"][~c["oceano"]] if (~c["oceano"]).any() else np.array([1.0])
        a, b = rango(0, max(float(np.percentile(tt[::max(1, tt.size // 200000)], 95)), 1))
        cmap, t, u = "PuBuGn_r", "Profundidad del nivel freático", "m"
    elif nombre == "precipitacion":
        v = R(res.precipitacion)
        cmap, t, u = "Blues", "Lluvia media", "m/año"
        a, b = rango(0, float(np.max(res.precipitacion)))
    elif nombre == "sedimento":
        v = R(res.sedimento)
        cmap, t, u = "YlOrBr", "Espesor de sedimento", "m"
        a, b = rango(0, max(float(np.percentile(res.sedimento[::3, ::3], 99.5)), 1))
    elif nombre == "vegetacion":
        v, cmap, t, u = R(res.vegetacion), "YlGn", "Cobertura vegetal", "fracción del suelo"
        a, b = 0, 1
    elif nombre == "temperatura":
        v = R(res.temperatura)
        cmap, t, u = "coolwarm", "Temperatura media", "°C"
        a, b = rango(float(np.min(res.temperatura)), float(np.max(res.temperatura)))
    elif nombre == "fauna":
        v = R(_riqueza_fauna(tr).astype(np.float32))
        cmap, t, u = "YlOrRd", "Riqueza de fauna (especies del catálogo que viven en cada lugar)", "especies"
        a, b = rango(0, max(1.0, float(_riqueza_fauna(tr).max())))
    elif nombre == "levantamiento":
        v = R(res.levantamiento) * 1e3
        mx = float(np.abs(res.levantamiento).max()) * 1e3
        cmap, t, u = "RdBu_r", "Levantamiento tectónico", "mm/año"
        a, b = rango(-mx, mx)
    else:
        raise KeyError(nombre)
    color = _escalar(v, cmap, a, b)
    img = np.clip(gris * 0.45 + color * 0.75, 0, 1)
    if nombre not in ("precipitacion", "levantamiento"):
        img = np.where(tierra[..., None], img, sombra)
    return img, {"tipo": "continua", "titulo": t, "unidad": u, "vmin": a, "vmax": b, "colores": _rampa(cmap),
                 "extra": mar_ley if nombre not in ("precipitacion", "levantamiento") else []}


def _riqueza_fauna(tr):
    """Número de especies del catálogo de fauna que viven en cada celda (se calcula una vez por mapa y clima)."""
    res, c = tr["res"], tr["capas"]
    if "fauna_riqueza" not in c:
        lago = (c["lago_prof"] > 0.05) if "lago_prof" in c else np.zeros(res.z.shape, bool)
        T = np.asarray(res.temperatura) if res.temperatura is not None else np.full(res.z.shape, 25.0)
        c["fauna_riqueza"] = fauna.riqueza(c, T, np.asarray(c["bioma"]), res.params.dx, bool(res.params.continental),
                                           lago, np.asarray(c["oceano"], bool))
    return c["fauna_riqueza"]


def _imagen(rgb, tam=None):
    im = Image.fromarray((np.flipud(np.clip(rgb, 0, 1)) * 255).astype(np.uint8))   # fila 0 = norte
    if tam and im.size != tuple(tam):
        im = im.resize(tuple(tam), Image.BILINEAR)
    return im


def _png(rgb, tam=None):
    buf = io.BytesIO()
    _imagen(rgb, tam).save(buf, "PNG")
    buf.seek(0)
    return buf


def _tam(win, f):
    """Tamaño exacto en píxeles (ancho, alto) de una ventana reducida f veces: la imagen cubre
    justo el área pedida aunque el número de celdas no sea múltiplo de f."""
    return (max(1, round((win[1].stop - win[1].start) / f)), max(1, round((win[0].stop - win[0].start) / f)))


@app.get("/api/capa/<mid>/<nombre>.png")
def api_capa(mid, nombre):
    tr, err = _abierto(mid)
    if err:
        return err
    if nombre not in CAPAS_DISPONIBLES(tr):
        return jsonify(error=f"Capa desconocida: {nombre}"), 404
    win, f = _ventana(tr, request.args)
    recorte = request.args.get("x0") is not None
    img, ley = _render(tr, nombre, win if recorte else None, f)
    if not recorte:
        tr["cache"][nombre] = ley
    return send_file(_png(img, _tam(win, f)), mimetype="image/png", max_age=0)


@app.get("/api/leyenda/<mid>/<nombre>")
def api_leyenda(mid, nombre):
    tr, err = _abierto(mid)
    if err:
        return err
    if nombre not in tr["cache"]:
        tr["cache"][nombre] = _render(tr, nombre)[1]
    return jsonify(tr["cache"][nombre])


@app.get("/api/historia/<mid>/<int:i>.png")
def api_historia(mid, i):
    tr, err = _abierto(mid)
    if err:
        return err
    res = tr["res"]
    p = res.params
    ny, nx = res.z.shape
    i = int(np.clip(i, 0, len(res.historia) - 1))
    h = res.historia[i].astype(np.float64)
    fh = max(1, math.ceil(max(h.shape) / PIXELES_MAX))
    z = _reducir(h, fh)
    dx_h = p.dx * nx / h.shape[1] * fh
    rgb = og.sombreado(z, dx_h, float(res.z.min()) - 0.01 if p.continental else p.nivel_mar,
                       zmax=float(max(np.max(res.historia), res.z.max())))
    f = max(1, math.ceil(max(ny, nx) / PIXELES_MAX))
    return send_file(_png(rgb, _tam((slice(0, ny), slice(0, nx)), f)), mimetype="image/png", max_age=0)


@app.get("/api/punto/<mid>")
def api_punto(mid):
    """Valores de las capas en un punto (para leer el mapa al pasar el cursor)."""
    tr, err = _abierto(mid)
    if err:
        return err
    res, c = tr["res"], tr["capas"]
    p = res.params
    ny, nx = res.z.shape
    x, y = float(request.args.get("x", 0)), float(request.args.get("y", 0))
    j, i = int(np.clip(x * 1000 / p.dx, 0, nx - 1)), int(np.clip(y * 1000 / p.dx, 0, ny - 1))
    out = {"x": x, "y": y, "z": round(float(res.z[i, j]), 1),
           "pendiente": round(float(np.degrees(np.arctan(c["pendiente"][i, j]))), 1),
           "mar": bool(c["oceano"][i, j]), "rio": bool(c["rios"][i, j])}
    if res.cobertura is not None:
        out["cobertura"] = og.COBERTURAS[int(res.cobertura[i, j])]
    if "bioma" in c and not c["oceano"][i, j]:
        out["bioma"] = og.BIOMAS[int(c["bioma"][i, j])]
    if "temperatura" in c:
        out["T"] = round(float(c["temperatura"][i, j]), 1)
    out["msnm"] = round(float(max(res.z[i, j] - p.nivel_mar, 0.0) + max(p.cota_agua, 0.0)))   # altitud sobre el nivel del mar
    out["roca"] = NOMBRES_LITO[int(res.litologia[i, j])]
    if "agua" in c:
        a = int(c["agua"][i, j])
        out.update(agua=og.CLASES_AGUA[a] if a else None, freatico=round(float(c["freatico_prof"][i, j]), 1),
                   inundacion=round(float(c["inundacion_m"][i, j]), 2), lago=round(float(c["lago_prof"][i, j]), 1))
        if c["rios"][i, j]:
            out.update(caudal=round(float(c["caudal_m3s"][i, j]), 3), ancho=round(float(c["ancho_cauce"][i, j]), 1),
                       regimen=og.REGIMENES[int(c["regimen"][i, j])])
    return jsonify(out)


@app.post("/api/inundacion/<mid>")
def api_inundacion(mid):
    """Recalcula la creciente de diseño con otro periodo de retorno o duración de la tormenta."""
    tr, err = _abierto(mid)
    if err:
        return err
    d = request.get_json(force=True) or {}
    res, c = tr["res"], tr["capas"]
    p = res.params
    est = tr["parametros"].get("estacionalidad", 0.3)
    hid = og.hidrologia(res.z, p.dx, res.precipitacion if res.precipitacion is not None else p.P, p.nivel_mar,
                        p.continental, res.cobertura, res.litologia, periodo_retorno=_f(d, "periodo_retorno", 100.0),
                        duracion_h=_f(d, "duracion_h", 6.0), estacionalidad=float(est),
                        aporte_Q=og.aporte_rios_paso(res.z.shape, p))
    for k in mapas.CAPAS_AGUA:
        c[k] = hid[k]
    tr["resumen"]["agua"] = hid["resumen"]
    tr["creciente"] = {"T": hid["resumen"].get("periodo_retorno_anios"), "h": hid["resumen"].get("duracion_h")}
    for k in ("agua", "inundacion", "rios", "regimen"):
        tr["cache"].pop(k, None)
    return jsonify(agua=hid["resumen"])


# ----------------------------------------------------------------------------
# 3D: alturas reducidas
# ----------------------------------------------------------------------------
@app.get("/api/alturas/<mid>")
def api_alturas(mid):
    """Alturas reducidas a n celdas en el lado mayor, float32, fila 0 = norte."""
    tr, err = _abierto(mid)
    if err:
        return err
    res = tr["res"]
    ny, nx = res.z.shape
    n = int(np.clip(int(request.args.get("n", 768)), 64, 2048))
    (si, sj), _ = _ventana(tr, request.args)       # sin x0..y1: todo el mapa
    i0, i1, j0, j1 = si.start, si.stop, sj.start, sj.stop
    f = max(1, math.ceil(max(i1 - i0, j1 - j0) / n))
    # recorta a un múltiplo de f para que cada celda reducida cubra f × f celdas reales
    i1 = i0 + max(1, (i1 - i0) // f) * f if (i1 - i0) >= f else i1
    j1 = j0 + max(1, (j1 - j0) // f) * f if (j1 - j0) >= f else j1
    z = np.flipud(_reducir(res.z[i0:i1, j0:j1], f)).astype(np.float32)
    resp = send_file(io.BytesIO(z.tobytes()), mimetype="application/octet-stream", max_age=0)
    resp.headers["X-Filas"], resp.headers["X-Columnas"] = str(z.shape[0]), str(z.shape[1])
    resp.headers["X-Ventana"] = f"{j0},{j1},{i0},{i1}"
    resp.headers["Access-Control-Expose-Headers"] = "X-Filas, X-Columnas, X-Ventana"
    return resp


# tipos de planta para la vista 3D: 0 nada, 1 bosque, 2 matorral, 3 pastizal, 4 páramo, 5 humedal, 6 suelo desnudo
_PLANTA_DE_COBERTURA = np.array([0, 6, 0, 3, 2, 1, 5], np.uint8)   # índices de og.COBERTURAS


@app.get("/api/vegetacion3d/<mid>")
def api_vegetacion3d(mid):
    """Bioma (índice de og.BIOMAS; 0 = agua o cauce) y densidad de la vegetación (0-255) por celda en la misma ventana y
    reducción que /api/alturas: dos bloques uint8 seguidos, fila 0 = norte."""
    tr, err = _abierto(mid)
    if err:
        return err
    res, c = tr["res"], tr["capas"]
    if res.cobertura is None:
        return jsonify(error="Este mapa no tiene cobertura vegetal."), 404
    n = int(np.clip(int(request.args.get("n", 768)), 64, 2048))
    (si, sj), _ = _ventana(tr, request.args)
    i0, i1, j0, j1 = si.start, si.stop, sj.start, sj.stop
    f = max(1, math.ceil(max(i1 - i0, j1 - j0) / n))
    i1 = i0 + max(1, (i1 - i0) // f) * f if (i1 - i0) >= f else i1
    j1 = j0 + max(1, (j1 - j0) // f) * f if (j1 - j0) >= f else j1
    win = (slice(i0, i1), slice(j0, j1))
    tipo = c["bioma"][win].astype(np.uint8)                          # las plantas van según el bioma (og.BIOMAS)
    agua = c["rios"][win].copy()                                     # en los cauces y lagos no crece nada
    if "lago_prof" in c:
        agua |= c["lago_prof"][win] > 0.05
    tipo = np.where(agua, 0, tipo).astype(np.uint8)
    if res.temperatura is not None:                                  # 18: humedal cálido (ciénaga), con otras plantas
        tipo[(tipo == 13) & (np.asarray(res.temperatura)[win] >= 18.0)] = 18
    veg = res.vegetacion[win] if res.vegetacion is not None else np.full(tipo.shape, 0.6)
    cp = _partida_de_peticion(mid)
    if cp is not None:                                               # vista 3D de una partida: el uso del suelo de ahora
        with cp.lock:
            usoP, cultP = cp.p.uso[win].copy(), cp.p.cult[win].copy()
            vivos = (cp.p.arb[win] >= 2).sum(axis=2) / cp.p.K
            claves = list(cp.p.E["cultivos"])
            cod = cp.p.codigos_vista(win) if hasattr(cp.p, "codigos_vista") else None
        tipo, veg = _veg_partida(tipo, veg, usoP, cultP, vivos, claves)
        if cod is not None:                                          # árboles introducidos, plaza y calles
            tipo = np.where(cod == 255, 0, np.where(cod > 0, cod, tipo)).astype(np.uint8)
            veg = np.where((cod > 0) & (cod < 255), 0.85, veg).astype(np.float32)
    tipo = np.flipud(_reducir(tipo, f, "moda")).astype(np.uint8)
    dens = np.flipud(np.clip(_reducir(np.asarray(veg, np.float32), f) * 255, 0, 255)).astype(np.uint8)
    resp = send_file(io.BytesIO(tipo.tobytes() + dens.tobytes()), mimetype="application/octet-stream", max_age=0)
    resp.headers["X-Filas"], resp.headers["X-Columnas"] = str(tipo.shape[0]), str(tipo.shape[1])
    resp.headers["X-Ventana"] = f"{j0},{j1},{i0},{i1}"
    resp.headers["Access-Control-Expose-Headers"] = "X-Filas, X-Columnas, X-Ventana"
    return resp


_DIRS8 = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))


def _cauce_fino(tr, big, win, fz, no_inundar=None, subir=None):
    """Cauces y agua en la malla fina de la vista 3D de cerca (fz vértices por celda, la misma que arma el cliente al
    ampliar las alturas).
    Un solo eje hidráulico por río: la línea suave de la red (og.muestras_de_rios) con caudal, ancho W y profundidad
    H en cada punto. Primero se fija el LECHO a lo largo de toda la red (bajo el terreno, y nunca subiendo aguas
    abajo, encadenado de celda en celda hasta el lago o el mar); el agua sale de él: cota = lecho + profundidad. Así
    el agua nunca flota ni queda enterrada, es continua de la cabecera (donde W y H parten de cero) a la
    desembocadura, y los ríos empinados son bajitos (rápidos) y los de llanura más hondos. El cauce se talla al ancho
    real del agua (al menos lo que exige la malla para que haya un vértice bajo la cinta). Donde el río entra a un
    lago o al mar deja un abanico de sedimento bajo el agua.
    big = ventana con margen (celdas), win = ventana pedida. Devuelve, en la malla fina de win (fila 0 = sur):
    dz (cambio del terreno), nivel (cota del agua para consultas), agua (0-1, lecho mojado), orilla (0-1),
    nivel de los lagos (lo que se dibuja como malla), las cintas de agua de los ríos y el abanico (0-1)."""
    from scipy.ndimage import distance_transform_edt, map_coordinates, gaussian_filter, binary_dilation
    res, c = tr["res"], tr["capas"]
    p = res.params
    dx = p.dx
    zb = res.z[big].astype(np.float64)
    nyb, nxb = zb.shape
    lago = c["lago_prof"][big] if "lago_prof" in c else np.zeros(zb.shape, np.float32)
    # las pozas diminutas (menos de 8 celdas, < 800 m²) son hoyos del relieve a lo largo del cauce, no lagos: se dibujan
    # como río (si no, una cadena de pozas de 1-5 celdas, cada una plana a su cota, dejaba el agua en dientes de sierra)
    if (lago > 0.05).any():
        from scipy.ndimage import label as _label
        lab_, n_ = _label(lago > 0.05, structure=np.ones((3, 3), bool))
        tam_ = np.bincount(lab_.ravel())
        chica = (lab_ > 0) & (tam_[lab_] < 8)
        if chica.any():
            lago = np.where(chica, 0.0, lago).astype(np.float32)
    rio = c["rios"][big] & ~(lago > 0.05) & ~c["oceano"][big]
    if "ancho_cauce" in c and "prof_cauce" in c:
        W, H = c["ancho_cauce"][big], c["prof_cauce"][big]
    else:
        Q = c["caudal_m3s"][big] if "caudal_m3s" in c else np.full(zb.shape, 2.0, np.float32)
        W, H = 5 * np.sqrt(np.maximum(Q, 0.05)), 0.3 * np.maximum(Q, 0.05) ** 0.4
    area = c["area"][big]
    # malla fina de big: el vértice (b, a) está en la celda (b/fz, a/fz) (centros de celda en enteros)
    Fb, Cb = (nyb - 1) * fz + 1, (nxb - 1) * fz + 1
    yy, xx = np.meshgrid(np.arange(Fb) / fz, np.arange(Cb) / fz, indexing="ij")
    # el terreno fino es una spline cúbica de las celdas (pasa por sus centros); el cliente interpola en línea recta:
    # zf_lin es lo que él arma y la diferencia viaja en dz. Con la interpolación lineal, dentro de cada celda de 10 m las
    # curvas de nivel son rectas y la orilla de cualquier agua plana (pozas, lagos) salía poligonal
    zf_lin = map_coordinates(zb, [yy, xx], order=1)
    # (la spline puede ondular junto a escalones fuertes, como el de la costa: se limita a ±20 cm y se apaga cerca del
    # nivel del mar, donde esas ondas se veían como arcos oscuros bajo el agua y dentaban la orilla)
    zc_ = map_coordinates(zb, [yy, xx], order=3, mode="nearest")
    w_costa = 1.0 if p.continental else np.clip((zf_lin - (p.nivel_mar + 0.5)) / 1.5, 0, 1)
    zf = zf_lin + w_costa * np.clip(zc_ - zf_lin, -0.2, 0.2)
    del zc_
    lagof = map_coordinates(lago.astype(np.float64), [yy, xx], order=1)
    marf = map_coordinates(c["oceano"][big].astype(np.float32), [yy, xx], order=1) > 0.5
    del yy, xx
    corte = np.zeros(zf.shape)
    cerca_cauce = np.zeros(zf.shape, bool)
    moja = np.zeros(zf.shape, bool)
    nivel = np.full(zf.shape, np.nan)
    orilla = np.zeros(zf.shape, np.float32)
    abanico = np.zeros(zf.shape, np.float32)
    nivel_rio = np.full(zf.shape, np.nan)
    dist_orilla = np.full(zf.shape, 1e3)
    semi_rio = np.zeros(zf.shape)
    nm = p.nivel_mar
    celda = dx / fz
    nt, nc = 4 * fz + 1, 2 * fz + 1
    mar_b = c["oceano"][big] if not p.continental else np.zeros(rio.shape, bool)
    quieta = mar_b | (lago > 0.05)                           # agua quieta: mar y lagos
    ii, jj = np.nonzero(rio)
    muestras, bocas = None, []
    if ii.size:
        recep = None
        if "receptor" in c:                                  # receptor del flujo en coordenadas de la ventana (llanos)
            rg = np.asarray(c["receptor"])[big].astype(np.int64)
            nxg = c["receptor"].shape[1]
            recep = (rg // nxg - big[0].start, rg % nxg - big[1].start)
        Pi, Pj, Ws, Hs, _, _, Ti, Tj, red = og.muestras_de_rios(zb, rio, W, H, area, fz, red=True, receptor=recep)
        n_r = ii.size
        rec, don, sec, kr = red["rec"], red["donante"], red["sec"], red["kr"]
        n_s = Pi.size                                        # muestras de celdas y empalmes
        # nacimientos (celdas sin afluente): el ancho y la profundidad crecen desde cero a lo largo de la celda
        fh = np.ones(n_s)
        # (solo si de verdad nace ahí: un río grande que entra a la ventana desde afuera tampoco tiene afluente dentro)
        cab = np.nonzero((don < 0) & (area[ii, jj] < 2.0 * og.umbral_rios_m2(dx)))[0]
        if cab.size:
            fh[(cab[:, None] * nt + np.arange(nt)[None, :]).ravel()] = np.tile(np.linspace(0, 1, nt) ** 0.8, cab.size)
        # desembocaduras: las celdas junto a agua quieta se prolongan hacia ella (hasta 1,5 celdas adentro)
        ext = []                                             # (celda, cota del agua quieta, dirección)
        salidas = []                                         # (celda, cota del lago, inicio, n): ríos que salen de lagos
        if quieta.any():
            junto = binary_dilation(quieta, structure=np.ones((3, 3), bool))[ii, jj]
            fin_c = np.nonzero(junto & (rec < 0))[0]         # solo donde el río termina (no tiene receptor de río)
            if fin_c.size:
                _, (oi, oj) = distance_transform_edt(~quieta, return_indices=True)
                ult = fin_c * nt + nt - 1
                bi0 = np.clip(np.rint(Pi[ult]).astype(int), 0, nyb - 1)
                bj0 = np.clip(np.rint(Pj[ult]).astype(int), 0, nxb - 1)
                qi, qj = oi[bi0, bj0], oj[bi0, bj0]
                cota_q = np.where(mar_b[qi, qj], nm, zb[qi, qj] + lago[qi, qj])
                vi, vj = qi - Pi[ult], qj - Pj[ult]
                tn = np.hypot(vi, vj) + 1e-9
                largo_ = tn + 1.5
                for m in range(fin_c.size):              # muestras densas: dos por celda fina
                    u = ult[m]
                    ne = int(np.ceil(largo_[m] * fz * 2)) + 1
                    te = np.linspace(0, 1, ne)
                    ini_e = Pi.size
                    # curva suave: sale en la dirección en que venía el río y llega a 1,5 celdas dentro del agua quieta
                    di0, dj0 = Pi[u] - Pi[u - 2], Pj[u] - Pj[u - 2]
                    n0 = np.hypot(di0, dj0)
                    qi_, qj_ = Pi[u] + largo_[m] * vi[m] / tn[m], Pj[u] + largo_[m] * vj[m] / tn[m]
                    ci_ = Pi[u] + (di0 / n0 * largo_[m] / 2 if n0 > 1e-6 else (qi_ - Pi[u]) / 2)
                    cj_ = Pj[u] + (dj0 / n0 * largo_[m] / 2 if n0 > 1e-6 else (qj_ - Pj[u]) / 2)
                    Pi = np.r_[Pi, (1 - te) ** 2 * Pi[u] + 2 * (1 - te) * te * ci_ + te ** 2 * qi_]
                    Pj = np.r_[Pj, (1 - te) ** 2 * Pj[u] + 2 * (1 - te) * te * cj_ + te ** 2 * qj_]
                    Ws, Hs, fh = np.r_[Ws, np.full(ne, Ws[u])], np.r_[Hs, np.full(ne, Hs[u])], np.r_[fh, np.full(ne, fh[u])]
                    ext.append((fin_c[m], cota_q[m], vi[m] / tn[m], vj[m] / tn[m], ini_e, ne))
            # desagües: un río que sale de un lago (sin afluente de río, junto al agua quieta) arranca desde dentro del
            # lago; su primer tramo va de 1 celda dentro del agua hasta el comienzo de su curva
            sal_c = np.nonzero(junto & (don < 0) & (rec >= 0))[0]
            if sal_c.size:
                if not fin_c.size:
                    _, (oi, oj) = distance_transform_edt(~quieta, return_indices=True)
                for k in sal_c:
                    u = k * nt
                    bi1 = int(np.clip(np.rint(Pi[u]), 0, nyb - 1)); bj1 = int(np.clip(np.rint(Pj[u]), 0, nxb - 1))
                    qi, qj = oi[bi1, bj1], oj[bi1, bj1]
                    cq = nm if mar_b[qi, qj] else zb[qi, qj] + lago[qi, qj]
                    vi1, vj1 = qi - Pi[u], qj - Pj[u]
                    t1 = np.hypot(vi1, vj1) + 1e-9
                    ne = int(np.ceil((t1 + 1.0) * fz * 2)) + 1
                    te = np.linspace(0, 1, ne)
                    ini_e = Pi.size
                    Pi = np.r_[Pi, Pi[u] + (1 - te) * (t1 + 1.0) * vi1 / t1]
                    Pj = np.r_[Pj, Pj[u] + (1 - te) * (t1 + 1.0) * vj1 / t1]
                    Ws, Hs, fh = np.r_[Ws, np.full(ne, Ws[u])], np.r_[Hs, np.full(ne, Hs[u])], np.r_[fh, np.full(ne, fh[u])]
                    salidas.append((k, cq, ini_e, ne))
        # terreno bajo la línea (en la malla fina, como lo dibuja el cliente)
        zt = map_coordinates(zf, [Pi * fz, Pj * fz], order=1, mode="nearest")
        Hb, Wr = Hs * fh, Ws * fh
        largo_m = lambda q: float(np.hypot(np.diff(Pi[q]), np.diff(Pj[q])).sum() * dx)
        orden = np.argsort(-zb[ii, jj], kind="stable")       # aguas arriba primero (el receptor siempre es más bajo)
        bloque = lambda k: slice(k * nt, (k + 1) * nt)
        base_c = n_r * nt

        def lecho_red(prof):
            """Lecho bajo el terreno (agua 0,15 m bajo la orilla) que nunca sube aguas abajo, en toda la red."""
            bed = zt - prof - 0.3                            # agua 30 cm bajo la orilla: el cauce se nota
            entra = np.full(n_r, np.inf)
            for k in orden:
                sl = bloque(k)
                seg = bed[sl]
                seg[0] = min(seg[0], entra[k])
                seg = np.minimum.accumulate(seg)
                bed[sl] = seg
                if rec[k] >= 0:
                    entra[rec[k]] = min(entra[rec[k]], seg[-1])
            for m, (s_, r_) in enumerate(zip(sec, kr)):     # empalmes: del final del afluente al medio del receptor
                a0, a1 = bed[s_ * nt + nt - 1], bed[r_ * nt + nt // 2]
                sl = slice(base_c + m * nc, base_c + (m + 1) * nc)
                bed[sl] = np.minimum.accumulate(np.minimum(bed[sl], np.linspace(a0, max(a1, min(a0, a1)), nc)))
            for (k, cq, _, _, ie, ne) in ext:                # al agua quieta: baja hasta quedar bajo ella
                sl = slice(ie, ie + ne)
                a0 = bed[k * nt + nt - 1]
                # sigue el terreno (en un acantilado cae como cascada) y a la vez baja hasta quedar bajo el agua quieta
                bed[sl] = np.minimum.accumulate(np.minimum(np.minimum(bed[sl], np.linspace(a0, min(a0, cq - prof[sl][-1] - 0.4), ne)), a0))
            for (k, cq, ie, ne) in salidas:                  # del lago (justo bajo su nivel) al comienzo de la celda
                b0 = bed[k * nt]
                bed[ie:ie + ne] = np.linspace(max(cq - prof[ie] - 0.05, b0), b0, ne)
            return bed

        # profundidad según la pendiente (Manning): con el mismo caudal, un río empinado es bajito y rápido y uno de
        # llanura es más hondo y lento. Pendiente de referencia 1 %: factor (0,01/S)^0,3 entre 0,45 y 1,8
        bed1 = lecho_red(Hb)
        S = np.full(Pi.size, 0.01)
        todos = [bloque(k) for k in range(n_r)] + [slice(base_c + m * nc, base_c + (m + 1) * nc) for m in range(sec.size)] \
            + [slice(ie, ie + ne) for (_, _, _, _, ie, ne) in ext] + [slice(ie, ie + ne) for (_, _, ie, ne) in salidas]
        for sl in todos:
            idx = np.arange(Pi.size)[sl]
            L_ = largo_m(idx)
            if L_ > 0.5:
                S[sl] = max(bed1[idx[0]] - bed1[idx[-1]], 0.0) / L_
        # pendiente suavizada a lo largo del río (cada muestra con las de ±1 tramo, por la red)
        Sk = np.array([S[k * nt] for k in range(n_r)])
        Sm = Sk.copy()
        tiene_r, tiene_d = rec >= 0, don >= 0
        # en cada celda la pendiente va de la media con su afluente principal a la media con su receptor: continua de
        # celda en celda (si no, la profundidad y la espuma saltaban en escalones a lo ancho del río)
        Ss = np.where(tiene_d, (Sk + Sk[np.maximum(don, 0)]) / 2, Sk)
        Se = np.where(tiene_r, (Sk + Sk[np.maximum(rec, 0)]) / 2, Sk)
        S[:n_r * nt] = (Ss[:, None] + (Se - Ss)[:, None] * np.linspace(0, 1, nt)[None, :]).ravel()
        fS = np.clip((0.01 / np.maximum(S, 1e-4)) ** 0.3, 0.45, 1.8)
        Hef = Hb * fS
        bed = lecho_red(Hef)
        lev = bed + Hef
        if not p.continental:                                # el agua de un río nunca baja del nivel del mar
            lev = np.maximum(lev, nm + 0.02)
        # el ancho varía un poco a lo largo del río (±18 %, suave): un arroyo natural no es una cinta de ancho constante
        semi_s = Wr / 2 * (1.0 + 0.18 * np.sin(Pi * dx / 7.3 + 1.7 * np.cos(Pj * dx / 11.0)) * np.minimum(1.0, fh * 2))
        # --- arroyos (angostos o empinados): pozas planas encadenadas por cascadas (step-pool). La superficie del agua
        # baja a saltos de hs metros; cada poza es honda justo bajo su caída y sube hasta un labio de roca en su salida,
        # y es más ancha en el medio que en el labio. Los ríos anchos y de poca pendiente siguen lisos (lago alargado)
        arroyo = (Wr / 2 < 1.25) | ((S >= 0.02) & (Wr / 2 < 4.0))   # un río ancho nunca se escalona
        if arroyo.any():
            # alto de cada salto: el que da una poza de al menos 3 vértices de la malla fina (o 5 anchos) con la
            # pendiente del arroyo; si no, la poza mide menos que un cuadro y se ve como una rampa lisa
            hs = np.clip(S * np.maximum(3.0 * celda, 5.0 * Wr), 0.25, 2.5)
            lev_st = np.ceil(lev / hs) * hs
            for sl in todos:                                     # nunca sube aguas abajo dentro de un tramo
                lev_st[sl] = np.minimum.accumulate(lev_st[sl])
            frac = np.clip((lev_st - lev) / hs, 0.0, 1.0)        # 0 al pie de la caída, 1 en el labio
            bed_st = np.minimum(lev_st - Hef - hs * (1.0 - frac), lev_st - 0.05)
            lev = np.where(arroyo, lev_st, lev)
            bed = np.where(arroyo, bed_st, bed)
            semi_s = np.where(arroyo, semi_s * (0.75 + 0.5 * np.sin(np.pi * np.clip(1.0 - frac, 0, 1)) +
                                                0.15 * np.sin(Pi * dx / 3.1 + Pj * dx / 4.7)), semi_s)
        if not p.continental:
            lev = np.maximum(lev, nm + 0.02)
        # pendiente local del agua (para la espuma y la salpicadura): por tramo, de su lecho
        pend = S.copy()
        # --- tallado en la malla fina. Cada vértice cercano a un río se proyecta EXACTAMENTE sobre la línea del río (el
        # tramo entre dos muestras más cercano): ahí se interpolan la cota del agua, el lecho, el ancho y la profundidad.
        # Así el agua de un vértice y la del vecino siguen la misma línea sin escalones, y la distancia firmada a la
        # orilla (distancia al eje menos el medio ancho) sirve de máscara por píxel en el cliente (como en los motores:
        # el ancho del agua no depende de la malla, un arroyo de 40 cm se dibuja de 40 cm)
        from scipy.spatial import cKDTree
        b = np.clip(np.rint(Pi * fz).astype(np.int64), 0, Fb - 1)
        a = np.clip(np.rint(Pj * fz).astype(np.int64), 0, Cb - 1)
        tramos = [(k * nt, nt) for k in range(n_r)] + [(base_c + m * nc, nc) for m in range(sec.size)] \
            + [(ie, ne) for (_, _, _, _, ie, ne) in ext] + [(ie, ne) for (_, _, ie, ne) in salidas]
        tid = np.full(Pi.size, -1, np.int64)
        for t_i, (ini, ln) in enumerate(tramos):
            tid[ini:ini + ln] = t_i
        marca = np.zeros(zf.shape, bool)
        marca[b, a] = True
        dist0 = distance_transform_edt(~marca) * celda       # aproximada: solo para elegir la franja a calcular
        lim = 0.75 * celda + float(np.max(semi_s)) + (float(np.max(Hef)) + 3.0) / 0.6 + 2.0 * celda + 2.0
        lim = max(lim, min(400.0, 12.0 * float(np.max(semi_s)) + 20.0, 2.0 * float(np.max(semi_s)) + 100.0) + celda)   # corredor de los ríos anchos
        vi_, vj_ = np.nonzero(dist0 < lim)
        V = np.c_[vi_, vj_].astype(np.float64)
        Pq = np.c_[Pi * fz, Pj * fz]
        arbol = cKDTree(Pq)
        dmin, k0 = arbol.query(V)
        kb, nbb, tb = k0.copy(), k0.copy(), np.zeros(k0.size)
        for off in (-1, 1):
            nb = np.clip(k0 + off, 0, Pi.size - 1)
            ok = (nb != k0) & (tid[nb] == tid[k0])
            ab = Pq[nb] - Pq[k0]
            l2 = np.maximum((ab ** 2).sum(1), 1e-12)
            t = np.clip(((V - Pq[k0]) * ab).sum(1) / l2, 0, 1)
            d = np.hypot(*(V - (Pq[k0] + ab * t[:, None])).T)
            mejor = ok & (d < dmin - 1e-9)
            dmin = np.where(mejor, d, dmin); nbb = np.where(mejor, nb, nbb); tb = np.where(mejor, t, tb)
        ip = lambda x: x[kb] * (1 - tb) + x[nbb] * tb
        # desplazamiento lateral CON SIGNO (a un lado negativo, al otro positivo): es lineal a través del río, así que
        # se puede interpolar entre vértices y comparar con el medio ancho en cada píxel (la distancia sin signo es una
        # "V": entre dos vértices a lado y lado de un arroyo angosto su promedio daba fuera del agua)
        tan = np.zeros((Pi.size, 2))
        prv = np.where((np.arange(Pi.size) > 0) & (tid[np.maximum(np.arange(Pi.size) - 1, 0)] == tid), np.arange(Pi.size) - 1, np.arange(Pi.size))
        nxt = np.where((np.arange(Pi.size) < Pi.size - 1) & (tid[np.minimum(np.arange(Pi.size) + 1, Pi.size - 1)] == tid), np.arange(Pi.size) + 1, np.arange(Pi.size))
        tan = Pq[nxt] - Pq[prv]
        tq = tan[kb] * (1 - tb)[:, None] + tan[nbb] * tb[:, None]
        Q = Pq[kb] * (1 - tb)[:, None] + Pq[nbb] * tb[:, None]
        cruz = tq[:, 0] * (V[:, 1] - Q[:, 1]) - tq[:, 1] * (V[:, 0] - Q[:, 0])
        lateral = np.where(cruz >= 0, 1.0, -1.0) * dmin * celda

        def grid(vals, fill):
            g = np.full(zf.shape, fill, np.float64)
            g[vi_, vj_] = vals
            return g
        d_m = grid(dmin * celda, 1e9)
        semi, Hv, lv, bv, fhv = (grid(ip(x), 0.0) for x in (semi_s, Hef, lev, bed, fh))
        pv = grid(ip(pend), 1.0)                             # pendiente del río más cercano
        # pie del cauce: el ancho del agua, pero al menos 0,75 celdas finas (todo punto de la línea tiene un vértice a
        # menos de 0,71 celdas). Entre el agua y el pie el fondo queda 10 cm bajo el agua (la superficie del agua y el
        # fondo usan los mismos triángulos: quedan paralelos, sin escalones ni bordes colgando). Afuera, la orilla sube
        # 0,6 m por metro (menos que el talud de roca) hasta el terreno.
        # (media celda fina de repisa bajo el agua pasado el ancho: si la orilla subiera justo en el borde, el triángulo
        # que lo cruza levantaría el terreno sobre el agua cerca del borde; la máscara por píxel corta el agua en su ancho)
        # (una celda fina entera: con media, a 5 m por vértice el terreno subía antes del borde del agua en los triángulos
        # de la orilla y el borde salía en dientes; así el borde lo decide la máscara del río, que es suave)
        pie = np.maximum(semi + 1.0 * celda, 0.75 * celda)
        dentro = d_m < pie
        # el terreno se ajusta al río (como hacen los motores: el terreno baja bajo el río y, donde queda más bajo, sube
        # hasta él). Bajo el agua toma exactamente el perfil del cauce, cortando o rellenando; afuera queda entre un
        # techo (orilla que sube 0,6 m por metro: corte) y un piso (dique que baja 1 m por metro: relleno)
        perfil = np.minimum(np.where(d_m < semi, bv + Hv * (d_m / np.maximum(semi, 1e-3)) ** 2, lv - 0.1), lv - 0.1)
        fuera_ = np.maximum(0.0, d_m - pie)
        techo, piso = lv - 0.1 + 0.6 * fuera_, lv - 0.1 - 1.0 * fuera_
        nuevo = np.where(dentro, perfil, np.clip(zf, piso, techo))
        corte = np.where(dentro, zf - nuevo, np.clip(zf - nuevo, -3.0, Hv + 3.0))
        cerca = d_m < pie + (Hv + 3.0) / 0.6 + 1.0
        corte[~cerca] = 0
        corte *= np.minimum(1.0, fhv * 4)                    # en el nacimiento el cauce aparece con el agua
        cerca_cauce = d_m < pie + 0.5
        moja = d_m < semi * 0.85                             # lecho mojado: dentro del agua (sin halo oscuro afuera)
        nivel = np.where(d_m < pie + 0.3, lv, np.nan)        # cota del agua para consultas (plantas, cantos, caminar)
        orilla = (np.clip(1 - (d_m - semi) / (0.4 + 0.5 * semi), 0, 1) * np.minimum(1, fhv * 4)).astype(np.float32)
        # superficie de agua para dibujar (la misma malla que los lagos): la cota del río proyectada, en el pie y una
        # celda y media más (así los cuadros del borde están completos); distancia firmada a la orilla y medio ancho
        nivel_rio = np.where(d_m < pie + 1.5 * celda, lv, np.nan)
        dist_orilla = np.where(np.isfinite(nivel_rio), grid(lateral, 1e3), 1e3)   # desplazamiento lateral [m]
        # (a más de 8 m del eje el medio ancho vale 0: entre un vértice a un lado y otro al otro lado, lejos del río, el
        # desplazamiento interpolado pasa por cero y, con un ancho prestado, pintaba un cauce fantasma paralelo al río)
        # (y solo cerca de su propio río: a más del ancho + 0,8 celdas el medio ancho vale 0. En la frontera entre dos
        # ríos, un vértice mide su desplazamiento respecto a uno y su vecino respecto al otro: interpolado pasa por cero
        # y pintaba un cauce fantasma curvo, con piedras, entre los dos)
        semi_rio = np.where((np.abs(dist_orilla) > 8.0) | (d_m > semi + 0.8 * celda) | (fhv < 0.25), 0.0, semi)
        # (fhv < 0,25: en el nacimiento el agua aún no se ve; sin esto quedaba una cola de lecho con cantos y sin agua)
        muestras = (Pi, Pj, lev, semi_s, Hef, pend, b, a)
        # abanicos: dónde y hacia dónde entra cada río al agua quieta
        for (k, cq, vi_, vj_, ie, ne) in ext:
            sl = np.arange(ie, ie + ne)
            q0 = sl[np.argmax(lev[sl] <= cq + 0.02)] if (lev[sl] <= cq + 0.02).any() else sl[-1]
            bocas.append((Pi[q0] * fz, Pj[q0] * fz, vi_, vj_, cq, Ws[q0]))
    if not p.continental:                                    # junto al mar el cauce baja apenas bajo el nivel del mar
        corte = np.minimum(corte, np.maximum(0, zf - (nm - 0.5)))
    # lagos: superficie plana a la cota del lago (la de su celda de lago más cercana), hasta 1,5 celdas afuera; la
    # orilla es donde ese plano corta el terreno, no el borde interpolado de las celdas
    lg = lago > 0.05
    if lg.any():
        # cada poza o lago llena, desde sus celdas, solo los vértices CONECTADOS que quedan bajo su nivel (hasta 6 celdas
        # afuera), de la más baja a la más alta, sin entrar al cauce del río (la cascada que sale de ella). Antes cada
        # vértice tomaba el nivel de la celda de lago más cercana: entre dos pozas a distinta cota la frontera era una
        # recta y el plano de la poza alta se cortaba en ella, con bordes poligonales
        from scipy.ndimage import label, binary_propagation, find_objects
        lab, nlab = label(lg, structure=np.ones((3, 3), bool))
        bi_ = np.clip(np.rint(np.arange(Fb) / fz).astype(int), 0, nyb - 1)
        bj_ = np.clip(np.rint(np.arange(Cb) / fz).astype(int), 0, nxb - 1)
        labf = lab[np.ix_(bi_, bj_)]
        nivel_cel = zb + lago
        banda_rio = np.isfinite(nivel_rio) & (labf == 0)
        nl = np.full(zf.shape, np.nan)
        niveles = sorted((float(np.median(nivel_cel[sl][lab[sl] == k + 1])), k + 1, sl)
                         for k, sl in enumerate(find_objects(lab)) if sl is not None)
        m3 = 6 * fz
        for lev_k, k, sl in niveles:
            f0, f1 = max(0, sl[0].start * fz - m3), min(Fb, (sl[0].stop - 1) * fz + m3 + 1)
            c0, c1 = max(0, sl[1].start * fz - m3), min(Cb, (sl[1].stop - 1) * fz + m3 + 1)
            semilla = labf[f0:f1, c0:c1] == k
            libre = np.isnan(nl[f0:f1, c0:c1])
            puede = ((zf[f0:f1, c0:c1] < lev_k + 0.02) & ~banda_rio[f0:f1, c0:c1] & libre) | (semilla & libre)
            reg = binary_propagation(semilla & libre, mask=puede)
            sub = nl[f0:f1, c0:c1]
            sub[reg] = lev_k
        cerca_l = np.isfinite(nl)
        nivel = np.where(cerca_l, nl, nivel)
        nivel_lagos = np.where(cerca_l, nl, np.nan)
        corte[cerca_l & ~cerca_cauce] = 0                    # el cauce del río que entra sí se talla
    else:
        cerca_l = np.zeros(zf.shape, bool)
        nivel_lagos = np.full(zf.shape, np.nan)
    # en el agua quieta no se rellena (el dique del río no entra al lago ni al mar; el abanico va aparte)
    quieta_f = (marf & (zf < nm)) | (cerca_l & (np.where(np.isfinite(nivel_lagos), nivel_lagos, -np.inf) > zf))
    corte[quieta_f & (corte < 0)] = 0
    nivel[marf] = np.nan                                     # en el mar el agua es la del mar
    nivel_lagos[marf] = np.nan
    # una sola superficie de agua para ríos y lagos (como la "water zone" de Unreal: todos los cuerpos de agua comparten
    # la malla y se funden). En el lago manda su plano; junto a él, el río. Distancia a la orilla: en el lago, muy dentro
    # (con el terreno SIN tallar: el plano de una poza no cubre el cauce más bajo que sale de ella aguas abajo; antes se
    # extendía sobre él y se cortaba en dientes de sierra)
    en_lago_ = np.isfinite(nivel_lagos) & (nivel_lagos > zf - 0.05)
    nivel_dib = np.where(en_lago_ | (np.isfinite(nivel_lagos) & ~np.isfinite(nivel_rio)), nivel_lagos, nivel_rio)
    # en el mar manda el mar; el río solo se quita donde el agua del mar ya lo cubre (la máscara del mar, interpolada,
    # se mete en la playa y cortaba el río 10-15 m antes del agua)
    nivel_dib[marf & ~np.isfinite(nivel_rio)] = np.nan
    # el río llega hasta la orilla del mar y ahí termina: donde el terreno ya está bajo el agua del mar no hay río (antes
    # seguía como una franja con su color y su lecho de cantos encima del mar)
    # (solo DENTRO del mar: en el último tramo el agua del río va al nivel del mar y su lecho queda bajo él aun en tierra;
    # con la regla sin la máscara del mar se borraba todo ese tramo y la tierra tapaba la desembocadura)
    if not p.continental:
        en_mar = marf & ((zf - corte) < nm - 0.02)
        nivel_dib[en_mar & ~en_lago_] = np.nan
    dist_dib = np.where(en_lago_, 0.0, dist_orilla)
    # (para el color del fondo, solo lo que de verdad queda bajo el agua del lago: si no, la orilla plana se manchaba)
    bajo_lago = np.isfinite(nivel_lagos) & (nivel_lagos > zf - corte + 0.1)   # (el agua ya se ve a 10 cm)
    semi_dib = np.where(bajo_lago & en_lago_, 50.0, np.where(en_lago_, 0.0, semi_rio))
    if not p.continental:                                    # ni lecho de río pintado bajo el mar (el de verdad)
        semi_dib = np.where(marf & ((zf - corte) < nm - 0.02), 0.0, semi_dib)
    corte[marf & ~cerca_cauce] = 0
    # abanico (delta) de sedimento donde el río entra al agua quieta: un cono de ±40° hacia adentro, de radio
    # 4·W + 12 m (12 a 60 m), que levanta el fondo hasta 0,15 m bajo el agua en la boca y lo deja caer hacia afuera
    for (bf, af, vi_, vj_, cq, w_) in bocas:
        R = float(np.clip(4 * w_ + 12, 12, 60)) / celda      # en celdas finas
        i0, i1 = int(max(0, bf - R)), int(min(Fb, bf + R + 1))
        j0, j1 = int(max(0, af - R)), int(min(Cb, af + R + 1))
        if i0 >= i1 or j0 >= j1:
            continue
        gi, gj = np.mgrid[i0:i1, j0:j1]
        ri_, rj_ = gi - bf, gj - af
        r = np.hypot(ri_, rj_) + 1e-9
        cosang = (ri_ * vi_ + rj_ * vj_) / r
        w = np.clip(1 - r / R, 0, 1) * np.clip((cosang - 0.77) / 0.23, 0, 1) ** 0.5
        w = np.where(r < 1.5, np.clip(1 - r / R, 0, 1), w)  # junto a la boca, alrededor también
        if not (w > 0).any():
            continue
        objetivo = cq - 0.15 - 0.6 * (r / R)
        nr_ = nivel_rio[i0:i1, j0:j1]                        # nunca sobre el agua del propio río
        objetivo = np.where(np.isfinite(nr_), np.minimum(objetivo, nr_ - 0.1), objetivo)
        zz = zf[i0:i1, j0:j1] - corte[i0:i1, j0:j1]
        sube = np.where((zz < objetivo) & (w > 0), (objetivo - zz) * w, 0.0)
        corte[i0:i1, j0:j1] -= sube                          # corte negativo: el fondo sube
        abanico[i0:i1, j0:j1] = np.maximum(abanico[i0:i1, j0:j1], (w * (sube > 0)).astype(np.float32))
    # lecho mojado: 1 en los ríos, 0,6 en los lagos (el sombreador pone cantos solo en los ríos)
    bajo_agua = np.isfinite(nivel) & ((zf - corte) < nivel - 0.02)
    agua = np.where(bajo_agua & moja, 1.0, np.where(bajo_agua & en_lago_, 0.6, 0.0)).astype(np.float32)
    # --- ríos anchos y de poca pendiente: un LAGO ALARGADO. El agua llena, a la cota del río (que baja suave por el
    # eje), todo el fondo del valle conectado al cauce que queda por debajo de esa cota más una tolerancia, dentro de un
    # corredor (hasta 12 anchos o 400 m): la arena y el lodo expuestos de la llanura pasan a ser río. Se dibuja con la
    # malla de los lagos (sin máscara por píxel: la orilla es donde el agua corta el terreno) y el fondo se excava hondo
    # (el doble de la profundidad hidráulica, mínimo 1,5 m) con orillas en talud. Así un río grande es continuo, ancho
    # y profundo, y no una cinta sobre un arenal con charcos
    if muestras is not None:
        from scipy.ndimage import binary_propagation
        # (la cercanía se mide a las muestras del RÍO ANCHO, no al cauce más cercano de cualquier tipo: en un playón
        # el más cercano es un arroyito que lo cruza, y entonces el playón no se inundaba aunque estuviera a ras del río)
        Pi_m, Pj_m, lev_m, semi_m, Hef_m, pend_m, b_m, a_m = muestras
        ancho_s = (semi_m >= 1.25) & (pend_m < 0.02)
        F = np.zeros(zf.shape, bool)
        if ancho_s.any():
            from scipy.spatial import cKDTree
            marcaW = np.zeros(zf.shape, bool)
            marcaW[b_m[ancho_s], a_m[ancho_s]] = True
            selW = distance_transform_edt(~marcaW) * celda < 420.0
            wi, wj = np.nonzero(selW)
            dW, kW = cKDTree(np.c_[Pi_m[ancho_s] * fz, Pj_m[ancho_s] * fz]).query(np.c_[wi, wj])
            gW = lambda vals, fill: (lambda g: (g.__setitem__((wi, wj), vals), g)[1])(np.full(zf.shape, fill, np.float64))
            dWm = gW(dW * celda, 1e9)
            lv = np.where(selW, gW(lev_m[ancho_s][kW], np.nan), lv)
            Hv = np.where(selW, gW(Hef_m[ancho_s][kW], 0.0), Hv)
            semiW = gW(semi_m[ancho_s][kW], 0.0)
            sin_mar = ~(marf & (zf < nm + 0.05)) if not p.continental else np.ones(zf.shape, bool)
            R_v = np.minimum(np.minimum(12.0 * semiW + 20.0, 2.0 * semiW + 100.0), 400.0)
            # se inunda la tierra DESNUDA (arena y lodo expuestos, poca vegetación) hasta 0,6 m + media profundidad sobre el
            # río; la que tiene vegetación solo si está casi a ras del agua (30 cm): la llanura con bosque sigue siendo tierra
            if res.vegetacion is not None:                   # vegetación en cada vértice (vértice i = celda i/fz)
                vy, vx = np.meshgrid(np.arange(zf.shape[0]) / fz, np.arange(zf.shape[1]) / fz, indexing="ij")
                Vf = map_coordinates(np.asarray(res.vegetacion, np.float64)[big], [vy, vx], order=1, mode="nearest")
                del vy, vx
            else:
                Vf = np.zeros(zf.shape)
            # y la vegetada solo cerca del cauce (1,5 semianchos + 15 m): en un piso de valle plano e inclinado, llenarla
            # hasta todo el corredor dejaba manchas de agua de bordes rectos a un solo lado del río
            R_veg = np.minimum(R_v, 1.5 * semiW + 15.0)
            cand = selW & (dWm < R_v) & sin_mar & ~en_lago_ & (((zf <= lv + 0.3) & (dWm < R_veg)) |
                                                               ((zf <= lv + 0.6 + 0.5 * Hv) & (Vf < 0.3)))
            if no_inundar is not None:                       # la tierra que usa la partida no se vuelve lago
                ny_, nx_ = np.meshgrid(np.arange(zf.shape[0]) / fz, np.arange(zf.shape[1]) / fz, indexing="ij")
                cand &= map_coordinates(no_inundar.astype(np.float32), [ny_, nx_], order=0, mode="nearest") < 0.5
                del ny_, nx_
            semilla = selW & (dWm < np.maximum(semiW, 0.75 * celda)) & sin_mar & ~en_lago_
            F = binary_propagation(semilla, mask=cand | semilla)
        if F.any():
            if True:
                dE = distance_transform_edt(F) * celda       # distancia a la orilla del lago alargado [m]
                # nivel suave: en un meandro dos tramos del río a distinta cota quedan vecinos y cada vértice tomaba el
                # de su tramo más cercano; en la frontera el agua daba un salto (y se pintaba como rápido)
                sg = max(2.0, 20.0 / celda)
                num = gaussian_filter(np.where(F, lv, 0.0), sg)
                den = gaussian_filter(F.astype(np.float64), sg)
                lv = np.where(F, num / np.maximum(den, 1e-6), lv)
                Hd = np.maximum(2.0 * Hv, 1.5)
                fondo = lv - np.minimum(Hd, 0.25 + 0.35 * dE)
                corte = np.where(F, zf - np.minimum(zf - corte, fondo), corte)
                nivel = np.where(F, lv, nivel)
                nivel_dib = np.where(F, lv, nivel_dib)
                semi_dib = np.where(F, 50.0, semi_dib)
                dist_dib = np.where(F, 0.0, dist_dib)
                agua = np.where(F, np.float32(0.6), agua).astype(np.float32)
                orilla = np.where(F, np.float32(0.0), orilla).astype(np.float32)
    # cintas de agua de los ríos: una por tramo de la línea suave (la curva de cada celda, los empalmes y la entrada al
    # agua quieta). Se descartan las muestras ya hundidas en el agua quieta. Por muestra: x, y [km], cota del agua [m],
    # medio ancho [m], profundidad [m] y pendiente [m/m]
    largos, filas = [], []
    if muestras is not None:
        Pi, Pj, lev, semi_s, Hef, pend, b_, a_ = muestras
        cota_quieta = np.where(marf, nm, np.where(cerca_l, np.where(np.isfinite(nivel_lagos), nivel_lagos, -np.inf), -np.inf))
        # la cinta termina en la orilla del agua quieta: se descarta donde el terreno ya está bajo esa agua
        hundida = (lev < cota_quieta[b_, a_] - 0.04) & (zf[b_, a_] < cota_quieta[b_, a_])
        dq = distance_transform_edt(~quieta_f) * celda if quieta_f.any() else np.full(zf.shape, 1e3)
        X = (big[1].start + Pj + 0.5) * dx / 1000
        Y = (big[0].start + Pi + 0.5) * dx / 1000
        for ini, ln in tramos:
            sel = np.arange(ini, ini + ln)
            ok = ~hundida[sel]
            if ok.sum() < 2:
                continue
            bordes = np.diff(np.r_[0, ok.astype(np.int8), 0])
            for u, v in zip(np.nonzero(bordes == 1)[0], np.nonzero(bordes == -1)[0]):
                if v - u < 2:
                    continue
                q = sel[u:v]
                # cerca del agua quieta la cinta se desvanece (profundidad y espuma a cero): se funde con el lago o el mar
                fq = np.clip(dq[b_[q], a_[q]] / (3.0 + 2.0 * semi_s[q]), 0, 1)
                espuma = pend[q] * fq * np.clip(semi_s[q] / 1.0, 0.25, 1.0)     # un hilo de agua casi no hace espuma
                largos.append(q.size)
                filas.append(np.c_[X[q], Y[q], lev[q], semi_s[q], Hef[q] * fq, espuma])
    cintas = (np.asarray(largos, np.uint32),
              np.concatenate(filas).astype(np.float32) if filas else np.zeros((0, 6), np.float32))
    ra = ((win[0].start - big[0].start) * fz, (win[0].stop - 1 - big[0].start) * fz + 1)
    ca = ((win[1].start - big[1].start) * fz, (win[1].stop - 1 - big[1].start) * fz + 1)
    cr = (slice(*ra), slice(*ca))
    if subir is not None and subir.any():                # el casco junto al río ancho, relleno sobre el agua (malecón)
        sy_, sx_ = np.meshgrid(np.arange(zf.shape[0]) / fz, np.arange(zf.shape[1]) / fz, indexing="ij")
        corte = corte - map_coordinates(np.asarray(subir, np.float64), [sy_, sx_], order=1, mode="nearest")
        del sy_, sx_
    return ((zf - corte - zf_lin)[cr].astype(np.float32), nivel[cr].astype(np.float32), agua[cr], orilla[cr],
            nivel_dib[cr].astype(np.float32), cintas, abanico[cr],
            np.clip(dist_dib, -1e3, 1e3)[cr].astype(np.float32), semi_dib[cr].astype(np.float32))


@app.get("/api/suelo3d/<mid>")
def api_suelo3d(mid):
    """Materiales del suelo para pintar la vista 3D con colores naturales, en la misma ventana y reducción que
    /api/alturas (fila 0 = norte). Devuelve tres bloques seguidos:
      A  uint8 × 4 por celda: fracción de bosque, matorral, páramo y humedal (0-255)
      B  uint8 × 4 por celda: suelo desnudo, nieve, agua (ríos y lagos) y orilla de los cauces
      dz float32 por celda: cambio de altura [m] del lecho: los cauces se hunden según su ancho y profundidad
         (geometría hidráulica); los lagos conservan su fondo.
      nivel float32 por celda: cota de la superficie del agua de ríos y lagos [m], NaN donde no hay agua.
    El pastizal es lo que falta para sumar 1."""
    tr, err = _abierto(mid)
    if err:
        return err
    res, c = tr["res"], tr["capas"]
    ny, nx = res.z.shape
    dx = res.params.dx
    n = int(np.clip(int(request.args.get("n", 768)), 64, 2048))
    (si, sj), _ = _ventana(tr, request.args)
    i0, i1, j0, j1 = si.start, si.stop, sj.start, sj.stop
    f = max(1, math.ceil(max(i1 - i0, j1 - j0) / n))
    i1 = i0 + max(1, (i1 - i0) // f) * f if (i1 - i0) >= f else i1
    j1 = j0 + max(1, (j1 - j0) // f) * f if (j1 - j0) >= f else j1
    # margen para que un cauce justo afuera de la ventana también talle su orilla adentro
    mg = int(math.ceil(80.0 / dx)) + 2
    I0, I1, J0, J1 = max(0, i0 - mg), min(ny, i1 + mg), max(0, j0 - mg), min(nx, j1 + mg)
    big = (slice(I0, I1), slice(J0, J1))
    rec = (slice(i0 - I0, i1 - I0), slice(j0 - J0, j1 - J0))
    lago = c["lago_prof"][big] if "lago_prof" in c else np.zeros((I1 - I0, J1 - J0), np.float32)
    en_lago = lago > 0.05
    rio = c["rios"][big] & ~en_lago & ~c["oceano"][big]
    # en una partida, el "lago alargado" de los ríos anchos no cubre la tierra que la gente usa (fincas, casco, calles,
    # caminos, cultivos, potreros y las casas con 10 m alrededor): eso es tierra, aunque quede a ras del río
    no_inundar = None
    subir = None
    urb_ = None
    dov_ = None
    cp0 = _partida_de_peticion(mid)
    if cp0 is not None:
        with cp0.lock:
            pp = cp0.p
            T4_ = territorio.T4
            u_ = pp.uso[big]
            m_ = (pp.lote_de[big] >= 0) | (pp.lote_de[big] == T4_.URBANO) | np.isin(u_, (T4_.SOLAR, T4_.CULTIVO, T4_.POTRERO, T4_.ROZA, T4_.MINA))
            for k_ in ("calle_mask", "plaza_mask", "via_mask"):
                if getattr(pp, k_, None) is not None:
                    m_ |= np.asarray(getattr(pp, k_))[big]
            # y todo el casco: sus manzanas y 30 m alrededor de cada calle (si no, el agua se colaba por las puntas de la
            # calle de la orilla y quedaba una franja inundada entre ella y el damero)
            calles_ = np.zeros(u_.shape, bool)
            for k_ in ("calle_mask", "plaza_mask"):
                if getattr(pp, k_, None) is not None:
                    calles_ |= np.asarray(getattr(pp, k_))[big]
            from scipy.ndimage import binary_dilation as _bd
            if calles_.any():
                m_ |= _bd(calles_, iterations=max(1, int(round(30.0 / dx))))
            urb_ = np.zeros(u_.shape, bool)               # el casco: sus manzanas y 30 m alrededor de cada calle
            if calles_.any():
                urb_ |= _bd(calles_, iterations=max(1, int(round(30.0 / dx))))
            if hasattr(pp, "_en_casco"):
                yy_, xx_ = np.mgrid[I0:I1, J0:J1]
                urb_ |= pp._en_casco((xx_ + 0.5) * dx, (yy_ + 0.5) * dx)
            m_ |= urb_
            dov_ = pp._orilla_vis()[0][big] if hasattr(pp, "_orilla_vis") else None
            casas_ = np.zeros(u_.shape, bool)
            for h_ in pp.hogares.values():
                if h_.vivo and h_.casa >= 0:
                    ci_, cj_ = divmod(h_.casa, pp.nx)
                    if I0 <= ci_ < I1 and J0 <= cj_ < J1:
                        casas_[ci_ - I0, cj_ - J0] = True
        from scipy.ndimage import binary_dilation
        no_inundar = binary_dilation(m_ | casas_, iterations=1) & ~c["rios"][big]
    corte = np.zeros(rio.shape, np.float32)
    orilla = np.zeros(rio.shape, np.float32)
    agua_rio = np.zeros(rio.shape, bool)
    if rio.any():
        from scipy.ndimage import distance_transform_edt
        if "ancho_cauce" in c and "prof_cauce" in c:
            W, H = c["ancho_cauce"][big], c["prof_cauce"][big]
        else:
            Q = c["caudal_m3s"][big] if "caudal_m3s" in c else np.full(rio.shape, 2.0, np.float32)
            W, H = 5 * np.sqrt(np.maximum(Q, 0.05)), 0.3 * np.maximum(Q, 0.05) ** 0.4
        if f > 2:                                            # vista general: el cauce mide menos que una celda reducida
            corte = np.where(rio, 0.4 + 1.1 * H, 0).astype(np.float32)
            agua_rio, orilla = rio, rio.astype(np.float32)
            dist = None
        else:
            dist, (ii, jj) = distance_transform_edt(~rio, return_indices=True)
    if rio.any() and dist is not None:
        d_m = dist * dx
        semi = np.maximum(W[ii, jj] / 2, 0.7 * dx)           # al menos algo más de una celda de ancho
        prof = 0.4 + 1.1 * H[ii, jj]                         # lámina de agua bajo la orilla + profundidad del cauce
        perfil = np.clip(1 - (d_m / semi) ** 2, 0, 1)
        orilla = np.clip(1 - d_m / (semi + 0.8 * dx), 0, 1)   # franja de grava: el cauce y poco más
        # los cauces son cadenas de celdas D8 y en diagonal se ven escalonados: se suavizan el perfil y la orilla, y se
        # reescala para que el fondo conserve su profundidad (el máximo local vuelve a ser el de antes de suavizar)
        from scipy.ndimage import gaussian_filter, maximum_filter
        def suave(a):
            b = gaussian_filter(a.astype(np.float32), 1.0)
            return np.clip(b * maximum_filter(a, 5) / np.maximum(maximum_filter(b, 5), 1e-6), 0, 1)
        perfil, orilla = suave(perfil), suave(orilla).astype(np.float32)
        # el lecho se talla respecto de la cota del río (la de su celda más cercana), no de la de cada celda: en un
        # valle ancho las vecinas son más altas y el fondo quedaba seco sobre el agua. Centro a −prof, y sube hacia
        # la orilla hasta 0,6 m sobre el río; nunca se levanta el terreno.
        # la cota del río es una media suave de las cotas de sus celdas cercanas: con la de una sola celda, en un
        # arroyo empinado el agua quedaba en escalones de hasta un metro entre celdas vecinas
        zb_ = res.z[big]
        num = gaussian_filter(np.where(rio, zb_, 0).astype(np.float32), 1.5)
        den = gaussian_filter(rio.astype(np.float32), 1.5)
        z_rio = np.where(den > 1e-3, num / np.maximum(den, 1e-6), zb_[ii, jj]).astype(np.float32)
        lecho = z_rio - prof * perfil + (1 - perfil) * 0.6
        # como mucho la profundidad del cauce + 1 m: con celdas grandes el ancho del cauce abarca laderas mucho más
        # altas que el río, y bajarlas hasta su cota abriría zanjas de decenas de metros
        corte = np.clip(zb_ - lecho, 0, prof + 1.0).astype(np.float32)
        corte[perfil <= 0.02] = 0
        agua_rio = ((zb_ - corte) < z_rio - 0.35) & (perfil > 0.02)   # donde el lecho queda bajo el agua
    # nivel del agua: una superficie aparte del terreno. En los ríos va 0,3 m bajo la orilla (la cota del cauce más
    # cercano, igual en todo el ancho); en los lagos, a la cota de desborde. El terreno solo forma el lecho.
    zb = res.z[big]
    nivel = np.full(rio.shape, np.nan, np.float32)
    if rio.any():
        if dist is None:
            nivel = np.where(rio, zb - 0.3, np.nan).astype(np.float32)
        else:
            nivel = np.where(perfil > 0.02, z_rio - 0.3, np.nan).astype(np.float32)
    # ríos anchos y de poca pendiente también en la malla general (de lejos): un lago alargado que llena el fondo del
    # valle conectado al río bajo su cota más una tolerancia (los playones y la arena expuesta pasan a ser río)
    if rio.any() and "ancho_cauce" in c:
        from scipy.ndimage import binary_propagation, gaussian_filter as _gf, distance_transform_edt as _edt
        Wb = c["ancho_cauce"][big]
        ancho = rio & (Wb >= 2.5) & (c["pendiente"][big] < 0.02)
        if ancho.any():
            dW, (iw, jw) = _edt(~ancho, return_indices=True)
            lvW = zb[iw, jw] - 0.3
            HW = (c["prof_cauce"][big][iw, jw] if "prof_cauce" in c else np.full(zb.shape, 1.0))
            R = np.minimum(np.minimum(12.0 * Wb[iw, jw] / 2 + 20.0, Wb[iw, jw] + 100.0), 400.0)
            Vb = np.asarray(res.vegetacion, np.float64)[big] if res.vegetacion is not None else np.zeros(zb.shape)
            R_veg = np.minimum(R, 0.75 * Wb[iw, jw] + 15.0)          # la tierra con vegetación, solo junto al cauce
            cand = (dW * dx < R) & ~en_lago & ~c["oceano"][big] & (((zb <= lvW + 0.3) & (dW * dx < R_veg)) |
                                                                   ((zb <= lvW + 0.6 + 0.5 * HW) & (Vb < 0.3)))
            if no_inundar is not None:
                cand &= ~no_inundar
            Fg = binary_propagation(ancho, mask=cand | ancho)
            sg = max(1.0, 20.0 / dx)
            lvS = np.where(Fg, _gf(np.where(Fg, lvW, 0.0), sg) / np.maximum(_gf(Fg.astype(np.float64), sg), 1e-6), lvW)
            fondo = lvS - np.minimum(np.maximum(2.0 * HW, 1.5), 0.25 + 0.35 * _edt(Fg) * dx)
            corte = np.where(Fg, np.maximum(corte, zb - fondo), corte).astype(np.float32)
            nivel = np.where(Fg, lvS, nivel).astype(np.float32)
            agua_rio = agua_rio | Fg
    nm_ = res.params.nivel_mar
    if not res.params.continental:                           # junto al mar el agua del río llega al nivel del mar
        nivel = np.where(np.isfinite(nivel), np.maximum(nivel, nm_ + 0.03), np.nan).astype(np.float32)
        corte = np.minimum(corte, np.maximum(0, zb - (nm_ - 0.3))).astype(np.float32)
    # elevar y aplanar: junto a un río ancho (8 m o más), el casco y la franja de sus calles que queden por debajo del
    # nivel del río más 0,8 m se rellenan hasta esa cota (una plataforma plana, hasta 3 m de relleno), como un malecón:
    # el agua del cauce (que en 3D sigue una línea suave y se corre unos metros en las curvas) ya no los cubre
    if urb_ is not None and urb_.any() and rio.any() and "ancho_cauce" in c:
        from scipy.ndimage import distance_transform_edt as _edt2, gaussian_filter as _gf2
        anchos = rio & (c["ancho_cauce"][big] >= 8.0)
        if anchos.any():
            dA, (ia, ja) = _edt2(~anchos, return_indices=True)
            lvA = res.z[big][ia, ja] - 0.3
            cerca = urb_ & (dA * dx < 300.0) & ~rio
            if dov_ is not None:                          # nunca dentro del cauce con su ancho real
                cerca &= dov_ >= 0.0
            falta = np.where(cerca, np.clip(lvA + 0.8 - res.z[big], 0.0, 3.0), 0.0)
            if falta.any():
                # bordes suaves (sin escalón en el límite del casco) y nunca menos que lo que falta adentro
                subir = (np.maximum(falta, _gf2(falta, 1.0)) * cerca).astype(np.float32)
                corte = (corte - subir).astype(np.float32)
    nivel = np.where(en_lago, zb + lago, nivel).astype(np.float32)
    nivel[c["oceano"][big]] = np.nan                         # en el mar el agua es la del mar (sin manchas de río)
    dz = (-corte)[rec].astype(np.float32)
    agua = (en_lago | agua_rio).astype(np.float32)
    if f <= 2:                                               # contorno del agua suave, no en escalera de celdas
        from scipy.ndimage import gaussian_filter
        agua = gaussian_filter(agua, 1.0)
    agua = agua[rec]
    orilla = orilla[rec]
    win = (slice(i0, i1), slice(j0, j1))
    sh = (i1 - i0, j1 - j0)
    if res.cobertura is not None:
        cob = res.cobertura[win]
        frio = res.temperatura[win] < res.params.T_bosque if res.temperatura is not None else np.zeros(sh, bool)
        capasA = [cob == 5, cob == 4, (cob == 3) & frio, cob == 6]
        if "bioma" in c:                                     # con biomas: páramo y superpáramo, manglar como humedal
            bi = c["bioma"][win]
            capasA = [(cob == 5) & (bi != 11), (cob == 4) & (bi != 11), np.isin(bi, (2, 3)) & (cob != 5),
                      (cob == 6) | (bi == 11)]
        capasB = [cob == 1, cob == 2, agua, orilla]   # el lecho mojado solo donde se dibuja agua
        if "bioma" in c:                                     # el matorral xerófilo deja ver la tierra seca
            capasB[0] = (cob == 1) | ((bi == 8) & (cob != 5))
    else:                                                    # sin vegetación: suelo desnudo
        capasA = [np.zeros(sh, bool)] * 4
        capasB = [~c["oceano"][win], np.zeros(sh, bool), agua, orilla]
    desnudoP = None
    cp = _partida_de_peticion(mid)
    if cp is not None:                                       # partida: sin monte donde hay fincas; roza, derrumbe y mina desnudos
        with cp.lock:
            usoP, cultP = cp.p.uso[win].copy(), cp.p.cult[win].copy()
            anuales = [q + 1 for q, k in enumerate(cp.p.E["cultivos"]) if not cp.p.E["cultivos"][k]["perenne"]]
        natural = np.isin(usoP, (0, 1, 6, 7)).astype(np.float32)
        capasA = [np.asarray(a, np.float32) * natural for a in capasA]
        capasA[1] = np.maximum(capasA[1], (usoP == 2).astype(np.float32))
        desnudoP = np.isin(usoP, (5, 8, 9, 10, 11)).astype(np.float32) + 0.5 * ((usoP == 3) & np.isin(cultP, anuales))
        with cp.lock:
            fincas = cp.p.texturas_fincas(win) if hasattr(cp.p, "texturas_fincas") else None
            # de cerca: los lotes como polígonos suavizados a 1/4 de celda (linderos sin escalera)
            sub_f = 1
            if f == 1 and hasattr(cp.p, "texturas_fincas_finas") and max(i1 - i0, j1 - j0) * territorio.T4.SUB_FINCAS <= 2048:
                sub_f = territorio.T4.SUB_FINCAS
                fincas_finas = cp.p.texturas_fincas_finas(win, sub_f)
        if fincas is not None:                                  # calles y plaza: tierra pisada
            desnudoP = np.maximum(desnudoP, fincas[0][..., 3])
        capasB[0] = np.maximum(np.asarray(capasB[0], np.float32), desnudoP)
    def bloque(lista):
        a = np.stack([np.asarray(x, np.float32) for x in lista], axis=-1)
        if f <= 2:                                           # bordes entre coberturas suaves, no en escalera de celdas
            from scipy.ndimage import gaussian_filter
            a = gaussian_filter(a, (1.0, 1.0, 0))
        a = np.flipud(_reducir(a, f))
        return np.clip(np.round(a * 255), 0, 255).astype(np.uint8)
    A, B = bloque(capasA), bloque(capasB)
    dzr = np.flipud(_reducir(dz, f)).astype(np.float32)
    nv = nivel[rec]
    hay = np.isfinite(nv)
    suma, cuenta = _reducir(np.where(hay, nv, 0).astype(np.float32), f), _reducir(hay.astype(np.float32), f)
    nvr = np.flipud(np.where(cuenta > 0, suma / np.maximum(cuenta, 1e-9), np.nan)).astype(np.float32)
    fz = int(np.clip(int(request.args.get("fz", 1)), 1, 4))
    fino = None
    if fz > 1 and f == 1:                                    # de cerca: cauces y agua en la malla fina del 3D
        from scipy.ndimage import map_coordinates
        dzF, nvF, agF, orF, nlF, cintas, abF, sdF, smF = _cauce_fino(tr, big, win, fz, no_inundar, subir)
        F2, C2 = dzF.shape
        yy, xx = np.meshgrid(np.arange(F2) / fz, np.arange(C2) / fz, indexing="ij")
        up = lambda m: map_coordinates(np.asarray(m, np.float32), [yy, xx], order=1)
        # en la malla fina, B.b y B.a llevan el medio ancho del río (m/8; lagos = 1) y su desplazamiento lateral con
        # signo (0,5 + m/24, ±12 m): el sombreador decide por píxel dónde está el lecho y la orilla húmeda (con valores
        # por vértice, la marca de un arroyo de 1 m se corría una celda fina entera a cada lado)
        # (los lagos no se marcan: su fondo se ve a través del agua, que ya se oscurece con la profundidad; marcado, el
        # color del fondo se corría un poco fuera del agua y dejaba un borde gris en la orilla)
        cod_semi = np.where(smF >= 49, 0.0, np.clip(smF / 8.0, 0, 0.98)).astype(np.float32)
        # (en las pozas y lagos, "lejos del río": si no, entre un vértice de poza y uno de río se pintaba lecho de río,
        # con piedras, sobre el borde seco de la poza)
        cod_lat = np.where(smF >= 49, 1.0, np.clip(0.5 + sdF / 24.0, 0, 1)).astype(np.float32)
        if res.cobertura is not None:
            cob = res.cobertura[win]
            fB = [np.maximum(up(cob == 1), abF), up(cob == 2), cod_semi, cod_lat]   # el abanico es sedimento desnudo
            if desnudoP is not None:
                fB[0] = np.maximum(fB[0], up(desnudoP))
        else:
            fB = [up(~c["oceano"][win]), np.zeros((F2, C2), np.float32), cod_semi, cod_lat]
        Bf = np.clip(np.round(np.flipud(np.stack(fB, axis=-1)) * 255), 0, 255).astype(np.uint8)
        fino = (Bf, np.flipud(dzF).astype(np.float32), np.flipud(nvF).astype(np.float32),
                np.flipud(nlF).astype(np.float32), cintas, np.flipud(sdF).astype(np.float32),
                np.flipud(smF).astype(np.float32))
    if fino:
        # tras A, B, dz y nivel: nivel solo de lagos (lo que se dibuja como malla), largos de las cintas (uint32) y
        # sus muestras (float32 × 6)
        # tras A, B, dz y nivel: la superficie de agua de dibujo (ríos y lagos), su distancia firmada a la orilla [m]
        # y el medio ancho del río [m]; luego los largos de las cintas (uint32) y sus muestras (float32 × 6)
        cuerpo = (A.tobytes() + fino[0].tobytes() + fino[1].tobytes() + fino[2].tobytes() + fino[3].tobytes()
                  + fino[5].tobytes() + fino[6].tobytes() + fino[4][0].tobytes() + fino[4][1].tobytes())
    else:
        cuerpo = A.tobytes() + B.tobytes() + dzr.tobytes() + nvr.tobytes()
    off_fincas = None
    if cp is not None and fincas is not None:               # al final: las texturas de las fincas (C y D, 4 bytes por celda)
        if sub_f > 1:
            Cr = np.clip(np.round(np.flipud(fincas_finas[0]) * 255), 0, 255).astype(np.uint8)
            Dr = np.flipud(fincas_finas[1])
            if Dr.shape[:2] == Cr.shape[:2] == (A.shape[0] * sub_f, A.shape[1] * sub_f):
                off_fincas = len(cuerpo)
                cuerpo = cuerpo + Cr.tobytes() + np.ascontiguousarray(Dr).tobytes()
        else:
            Cf = fincas[0]
            if f <= 2:
                from scipy.ndimage import gaussian_filter
                Cf = np.concatenate([gaussian_filter(Cf[..., :3], (0.6, 0.6, 0)), Cf[..., 3:]], axis=-1)
            Cr = np.clip(np.round(np.flipud(_reducir(Cf, f)) * 255), 0, 255).astype(np.uint8)
            Dr = np.flipud(fincas[1][f // 2::f, f // 2::f][:Cr.shape[0], :Cr.shape[1]])
            if Dr.shape[:2] == Cr.shape[:2] == A.shape[:2]:
                off_fincas = len(cuerpo)
                cuerpo = cuerpo + Cr.tobytes() + np.ascontiguousarray(Dr).tobytes()
    resp = send_file(io.BytesIO(cuerpo), mimetype="application/octet-stream", max_age=0)
    if fino:
        resp.headers["X-Fino"] = f"{fino[1].shape[0]},{fino[1].shape[1]}"
        resp.headers["X-Cintas"] = f"{fino[4][0].size},{fino[4][1].shape[0]}"
        resp.headers["X-Agua"] = "dibujo,orilla,semi"
    resp.headers["X-Filas"], resp.headers["X-Columnas"] = str(A.shape[0]), str(A.shape[1])
    resp.headers["X-Ventana"] = f"{j0},{j1},{i0},{i1}"
    if off_fincas is not None:
        resp.headers["X-Fincas"] = str(off_fincas)
        resp.headers["X-Fincas-Sub"] = str(sub_f)
    resp.headers["Access-Control-Expose-Headers"] = "X-Filas, X-Columnas, X-Ventana, X-Fino, X-Cintas, X-Agua, X-Fincas, X-Fincas-Sub"
    return resp


# ----------------------------------------------------------------------------
# Ruteo
# ----------------------------------------------------------------------------
@app.post("/api/ruta/<mid>")
def api_ruta(mid):
    tr, err = _abierto(mid)
    if err:
        return err
    d = request.get_json(force=True) or {}
    res, c = tr["res"], tr["capas"]
    dx = res.params.dx
    ny, nx = res.z.shape

    def celda(xy):
        x, y = float(xy[0]) * 1000 / dx, float(xy[1]) * 1000 / dx
        return int(np.clip(int(y), 0, ny - 1)) * nx + int(np.clip(int(x), 0, nx - 1))

    # un punto en el mar cerca de la costa se ajusta a la celda de tierra más cercana
    from scipy.ndimage import distance_transform_edt
    if "cerca_tierra" not in tr:
        tr["cerca_tierra"] = distance_transform_edt(c["oceano"], return_indices=True)
    dist_t, (ii, jj) = tr["cerca_tierra"]

    def a_tierra(k):
        i, j = divmod(k, nx)
        if not c["oceano"][i, j]:
            return k
        if dist_t[i, j] > max(3, 0.05 * max(ny, nx)):
            return None
        return int(ii[i, j]) * nx + int(jj[i, j])

    if "origen" not in d or "destino" not in d:
        return jsonify(error="Faltan el origen y el destino."), 400
    o, dd = a_tierra(celda(d["origen"])), a_tierra(celda(d["destino"]))
    if o is None or dd is None:
        return jsonify(error="El origen o el destino está mar adentro. Marca un punto en tierra."), 400
    if o == dd:
        return jsonify(error="El origen y el destino caen en la misma celda. Sepáralos más."), 400
    # caminos que ya existen (los manda la partida): el trazado nuevo los reusa y empalma con ellos en vez de ir paralelo
    if d.get("via_existente"):
        via = np.zeros((ny, nx), bool)
        for pl in d["via_existente"]:
            Q = np.asarray(pl, float) * 1000 / dx
            for (x0, y0), (x1, y1) in zip(Q[:-1], Q[1:]):
                n = max(1, int(np.ceil(np.hypot(x1 - x0, y1 - y0) * 2)))
                t = np.linspace(0, 1, n + 1)
                ii_ = np.clip((y0 + (y1 - y0) * t).astype(int), 0, ny - 1)
                jj_ = np.clip((x0 + (x1 - x0) * t).astype(int), 0, nx - 1)
                via[ii_, jj_] = True
        c = dict(c, via_existente=via)
    cv = og.CostoVia(pendiente_max=_f(d, "pendiente_max_pct", 12) / 100, puente_base=_f(d, "puente_base", 400),
                     factor_bosque=_f(d, "factor_bosque", 1.3), factor_humedal=_f(d, "factor_humedal", 2.5),
                     vecindad=_f(d, "vecindad", 32, int), paso_m=_f(d, "paso_m", 10.0),
                     tuneles=bool(d.get("tuneles", True)), costo_tunel=_f(d, "costo_tunel", 15.0),
                     viaductos=bool(d.get("tuneles", True)), costo_viaducto=_f(d, "costo_viaducto", 10.0),
                     factor_via=_f(d, "factor_via", 1.0))
    ancho, tol, radio = _f(d, "ancho_m", 6.0), _f(d, "tolerancia_m", 3.0), _f(d, "radio_min_m", 0.0)
    # en mapas grandes el grafo de ruteo (32 vecinos por celda) puede no caber en la memoria: entonces se rutea sobre
    # celdas agrupadas (tramos más largos), hasta 3 veces, en vez de fallar
    aviso_memoria = None
    for intento in range(4):
        try:
            b = og.benchmark_ruteo(c, dx, pares=[(o, dd)], cv=cv)
            break
        except MemoryError:
            import gc
            from dataclasses import replace as _rep
            gc.collect()
            if intento == 3:
                return jsonify(error="La ruta es demasiado larga para la memoria del equipo. Acerca el origen y el "
                                     "destino o usa un mapa con celdas más grandes."), 503
            cv = _rep(cv, paso_m=max(cv.paso_m, dx) * 2)
            aviso_memoria = (f"El mapa es grande para la memoria del equipo: la ruta se calculó con tramos de "
                             f"{cv.paso_m:g} m en vez de celda a celda.")
    # radio mínimo de curva: la óptima se rehace buscando sobre (celda, rumbo) en un corredor
    aviso_radio = None
    fo = next(f for f in b["filas"] if f["metodo"] == "optima")
    desvio = None
    if radio > 0 and fo["factible"] and radio >= dx:
        # la holgura de pendiente en curva es para curvas de herradura cerradas; con radios grandes (trenes,
        # autopistas) permitiría subir en espiral más empinado que la pendiente máxima
        for celda_rel in (0.5, 0.33, 0.22):            # si no encuentra, prueba con bloques más finos
            cam_r, c_r = og.ruta_con_radio(c, dx, o, dd, cv, radio, camino_base=b["rutas"][(0, "optima")],
                                           holgura_curva=1.0 if radio <= 60 else 0.0, celda_rel=celda_rel)
            if cam_r is not None or c_r <= dx * og._factor_paso(cv, dx):
                break
        if cam_r is None:
            aviso_radio = (f"No encontré un trazado con curvas de radio ≥ {radio:g} m y pendiente ≤ {cv.pendiente_max * 100:g} % "
                           "cerca de la ruta. Se muestra la ruta sin esa restricción y su radio más cerrado; baja el radio o sube la pendiente.")
            fo["radio_cumple"] = False
        else:
            b["rutas"][(0, "optima")] = cam_r
            ev = og.evaluar_ruta(cam_r, c, dx, cv)
            fo.update(ev, factible=not ev["cruza_mar"], radio_cumple=True)
            desvio = 0.3 * c_r
    zr = res.z.ravel()
    rutas = []
    for f in b["filas"]:
        cam = b["rutas"].get((0, f["metodo"]))
        item = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in f.items()
                if k not in ("origen", "destino", "par")}
        if cam is not None and f["metodo"] != "recta" and len(cam) > 1:
            # eje suavizado y rasante: la ruta de celdas se ve aserrada porque solo avanza en 8-32 direcciones
            pm = cv.pendiente_max if (f["metodo"] == "optima" and f.get("factible")) else None
            con_radio = f["metodo"] == "optima" and fo.get("radio_cumple")
            t = og.trazado_vial(cam, res.z, dx, c["oceano"], pm, tolerancia_m=tol, ancho_m=ancho,
                                radio_m=radio if con_radio else 0.0, rios=c["rios"], desvio_m=desvio if con_radio else None,
                                orden=c["strahler"], ancho_rio=c.get("ancho_cauce"), inund=c.get("inundacion_m"),
                                lago=c.get("lago_prof"), area_rio=c.get("area"))
            ii, jj = t["eje"][:, 0], t["eje"][:, 1]
            item["xy_km"] = np.round(np.c_[(jj + 0.5) * dx / 1000, (ii + 0.5) * dx / 1000], 4).tolist()
            item["perfil"] = {"d_km": np.round(t["d_m"] / 1000, 4).tolist(), "z": np.round(t["rasante"], 2).tolist(),
                              "z_terreno": np.round(t["terreno"], 2).tolist()}
            pend = np.abs(np.diff(t["rasante"])) / max(t["d_m"][1] - t["d_m"][0], 1e-9) if len(t["d_m"]) > 1 else np.zeros(1)
            for k in ("largo_km", "sinuosidad", "subida_m", "bajada_m", "pendiente_max_pct", "pendiente_media_pct",
                      "corte_max_m", "relleno_max_m", "movimiento_tierra_m3", "puentes", "largo_puentes_m"):
                item[k] = round(float(t[k]), 4)
            item["puentes"] = int(t["puentes"])
            item["radio_min_m"] = None if t["radio_min_m"] is None else round(t["radio_min_m"], 1)
            item["puentes_km"] = [[round(a / 1000, 4), round(b_ / 1000, 4)] for a, b_ in t["tramos_puente_m"]]
            item["estructuras"] = [{"tipo": e[0], "d0_km": round(e[1] / 1000, 4), "d1_km": round(e[2] / 1000, 4)} for e in t["estructuras"]]
            item["tuneles"], item["alcantarillas"] = int(t["tuneles"]), int(t["alcantarillas"])
            item["puentes_v"] = PUENTES_V
            # [inicio, fin (km), ancho, alto (m), dirección del río (este, norte), cota del cauce (m)]
            item["alcantarillas_km"] = [[round(a_ / 1000, 4), round(b_ / 1000, 4), round(w_, 2), round(h_, 2),
                                         round(ex_, 4), round(ny_, 4), round(zr_, 2)]
                                        for a_, b_, w_, h_, ex_, ny_, zr_ in t["alcantarillas_det"]]
            if f["metodo"] == "optima" and pm is not None and not t["rasante_ok"]:
                aviso_radio = ((aviso_radio + " ") if aviso_radio else "") + (
                    f"No encontré un perfil que cumpla la pendiente de {cv.pendiente_max * 100:g} % sobre este trazado ni con "
                    "túneles y viaductos (por ejemplo, el desnivel entre los extremos es demasiado para su largo). "
                    "El perfil mostrado sigue el terreno y no es construible así.")
                item["factible"] = False
            item["largo_tuneles_m"] = round(float(t["largo_tuneles_m"]), 1)
            item["tramo_sobre_pendiente_max_pct"] = round(float(np.mean(pend > cv.pendiente_max + 1e-9) * 100), 2)
            b.setdefault("ejes", {})[(0, f["metodo"])] = (ii, jj, t["rasante"], {
                k: item[k] for k in ("largo_km", "sinuosidad", "subida_m", "pendiente_max_pct", "corte_max_m",
                                     "relleno_max_m", "movimiento_tierra_m3", "tramo_sobre_pendiente_max_pct")} | {
                "tipo_via": str(d.get("tipo_via", "personalizada")), "ancho_m": ancho,
                "tuneles": int(t["tuneles"]), "largo_tuneles_m": float(t["largo_tuneles_m"]),
                "puentes": int(t["puentes"]), "largo_puentes_m": float(t["largo_puentes_m"]),
                "alcantarillas": int(t["alcantarillas"])}, t["d_m"], t["estructuras"])
        elif cam is not None:
            i, j = np.divmod(cam, nx)
            dist = np.r_[0, np.cumsum(np.hypot(np.diff(i), np.diff(j)) * dx)] / 1000
            item["xy_km"] = np.round(np.c_[(j + 0.5) * dx / 1000, (i + 0.5) * dx / 1000], 4).tolist()
            item["perfil"] = {"d_km": np.round(dist, 4).tolist(), "z": np.round(zr[cam], 2).tolist()}
        rutas.append(item)
    out = {"rutas": rutas, "tipo_via": str(d.get("tipo_via", "personalizada")), "ancho_m": ancho, "tolerancia_m": tol,
           "radio_min_m": radio, "aviso_radio": aviso_radio, "aviso_memoria": aviso_memoria}
    if not next(f for f in b["filas"] if f["metodo"] == "optima")["factible"]:
        pm = og.pendiente_minima_factible(c, dx, o, dd, cv)
        out["pendiente_minima_pct"] = None if pm is None else math.ceil(pm * 1000) / 10
    tr["rutas"] = [b]                                  # la descarga lleva la ruta vigente, no todas las probadas
    centro = lambda k: [round((k % nx + 0.5) * dx / 1000, 4), round((k // nx + 0.5) * dx / 1000, 4)]
    out.update(origen_km=centro(o), destino_km=centro(dd))
    return jsonify(out)


# ----------------------------------------------------------------------------
# Descargas
# ----------------------------------------------------------------------------
def _nombre_archivo(tr):
    base = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in tr["nombre"].lower())
    return f"{base.strip('_')[:60] or 'mapa'}_{tr['id']}"


@app.get("/api/descargar/<mid>")
def api_descargar(mid):
    """ZIP con los archivos del mapa (GeoTIFF multibanda, GeoJSON, resumen, parámetros) y las rutas trazadas."""
    tr, err = _abierto(mid)
    if err:
        return err
    c = tr["carpeta"]
    cre = tr.get("creciente")                           # si se recalculó la creciente, va la nueva
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nombre in sorted(os.listdir(c)):
            if nombre in ("estado.json", "registro.txt", "historia.npz") or nombre.endswith(".tmp"):
                continue
            if cre and nombre == "inundacion.geojson":
                continue
            zf.write(os.path.join(c, nombre), nombre)
        with tempfile.TemporaryDirectory() as tmp:
            if cre:
                cap, dx_ = tr["capas"], tr["res"].params.dx
                inund = (cap["inundacion_m"] > 0.05).astype(np.int32)
                if inund.any():
                    destino = os.path.join(tmp, "inundacion.geojson")
                    og.exportar_poligonos_geojson(inund, dx_, destino, lambda q: {"periodo_retorno_anios": cre["T"], "duracion_h": cre["h"]})
                    zf.write(destino, "inundacion.geojson")
                nom = f"creciente_{cre['T']:g}_anios"
                for ruta in og.exportar_geotiff({"inundacion_m": cap["inundacion_m"], "agua": cap["agua"].astype(np.float32)},
                                                tmp, dx_, prefijo=nom, multibanda=True):
                    zf.write(ruta, os.path.basename(ruta))
                zf.writestr("LEEME_creciente.txt",
                            f"La creciente se recalculó con periodo de retorno de {cre['T']:g} años y tormenta de {cre['h']:g} h. "
                            f"inundacion.geojson y {nom}.tif son de esa creciente; en mapa.tif las bandas de agua siguen siendo "
                            "las de la simulación original.\n")
            for k, b in enumerate(tr["rutas"]):
                destino = os.path.join(tmp, f"ruta_{k + 1:02d}.geojson")
                og.exportar_rutas_geojson(b, tr["capas"], tr["res"].params.dx, destino)
                zf.write(destino, os.path.basename(destino))
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=f"{_nombre_archivo(tr)}.zip")


@app.get("/api/imagenes/<mid>")
def api_imagenes(mid):
    """ZIP con una imagen por capa (PNG o JPG) a resolución completa (hasta 'lado' píxeles), cada una con su
    archivo de georreferencia (.pgw / .jgw) para abrirla en un SIG, y las leyendas en leyendas.json."""
    tr, err = _abierto(mid)
    if err:
        return err
    formato = "jpg" if request.args.get("formato") == "jpg" else "png"
    lado = int(np.clip(int(request.args.get("lado", 4096)), 512, 8192))
    res = tr["res"]
    ny, nx = res.z.shape
    f = max(1, math.ceil(max(ny, nx) / lado))
    win = (slice(0, ny), slice(0, nx))
    tam = _tam(win, f)
    px = res.params.dx * nx / tam[0]
    x0, y0 = og.ORIGEN_DEFECTO
    mundo = f"{px}\n0\n0\n{-res.params.dx * ny / tam[1]}\n{x0 + px / 2}\n{y0 + res.params.dx * ny - res.params.dx * ny / tam[1] / 2}\n"
    leyendas = {}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nombre in CAPAS_DISPONIBLES(tr):
            img, ley = _render(tr, nombre, None, f)
            leyendas[nombre] = ley
            b = io.BytesIO()
            if formato == "jpg":
                _imagen(img, tam).save(b, "JPEG", quality=92)
            else:
                _imagen(img, tam).save(b, "PNG")
            zf.writestr(f"{nombre}.{formato}", b.getvalue(), compress_type=zipfile.ZIP_STORED)
            zf.writestr(f"{nombre}.{'jgw' if formato == 'jpg' else 'pgw'}", mundo)
        zf.writestr("leyendas.json", json.dumps(leyendas, ensure_ascii=False, indent=2))
        zf.writestr("LEEME.txt", f"Imágenes de {tr['nombre']} ({nx} x {ny} celdas de {res.params.dx:g} m, "
                    f"{tam[0]} x {tam[1]} píxeles).\nCada imagen trae un archivo de georreferencia en {og.CRS_DEFECTO} "
                    f"(esquina suroeste en {x0:.0f}, {y0:.0f}). Las escalas de color están en leyendas.json.\n")
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True,
                     download_name=f"{_nombre_archivo(tr)}_imagenes_{formato}.zip")


@app.get("/")
def inicio():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/fauna")
def api_fauna():
    """Catálogo de la fauna: especies, hábitat, modo de vida, tamaño de grupo, abundancia y distancia de huida."""
    return jsonify(especies=fauna.catalogo())


@app.get("/favicon.ico")
def favicon():                                       # los navegadores lo piden aunque la página declare el SVG
    return send_from_directory(app.static_folder, "favicon.svg", mimetype="image/svg+xml")


def _vigilante():
    while True:
        try:
            mapas.planificar()
        except Exception as ex:  # noqa: BLE001
            print("planificador:", ex)
        time.sleep(3)



# ----------------------------------------------------------------------------
# Red de vías: se guarda por mapa (red.json) para volver a abrirla tal cual
def _corregir_tuneles(red):
    """Vías guardadas antes de og.limpiar_tuneles: sus túneles se ajustan a la montaña con el perfil guardado (rasante
    y terreno), sin volver a rutear. Lo que deja de ser túnel pasa a viaducto o a tierra; los puentes siguen siéndolo."""
    for v in red.get("vias", []):
        ancho = float((v.get("via") or {}).get("ancho") or 6.0)
        for ru in v.get("rutas") or []:
            p, est = ru.get("perfil") or {}, ru.get("estructuras")
            if not est or "z_terreno" not in p or len(p.get("d_km", [])) < 3:
                continue
            d = np.asarray(p["d_km"], float) * 1000
            ras, ter = np.asarray(p["z"], float), np.asarray(p["z_terreno"], float)
            if not (len(d) == len(ras) == len(ter)):
                continue
            ds = float(d[1] - d[0])
            obra = np.zeros(len(d), np.int64)
            puente = np.zeros(len(d), bool)
            for e in est:                            # un tramo (d0, d1] marca los puntos d0 < d <= d1 (como og._tramos_de)
                m = (d > e["d0_km"] * 1000 + 0.5) & (d <= e["d1_km"] * 1000 + 0.5)
                obra[m] = 2 if e["tipo"] == "tunel" else 1
                puente |= m & (e["tipo"] == "puente")
            nuevo = og.limpiar_tuneles(obra, ter, ras, d, ds, ancho)
            if np.array_equal(nuevo, obra):
                continue
            out = []
            for a_m, b_m in og._tramos_de(nuevo == 1, d, ds):
                sel = (d > a_m + 0.5) & (d <= b_m + 0.5)
                out.append({"tipo": "puente" if puente[sel].any() else "viaducto", "d0_km": round(a_m / 1000, 4), "d1_km": round(b_m / 1000, 4)})
            tun = og._tramos_de(nuevo == 2, d, ds)
            out += [{"tipo": "tunel", "d0_km": round(a / 1000, 4), "d1_km": round(b / 1000, 4)} for a, b in tun]
            ru["estructuras"] = sorted(out, key=lambda e: e["d0_km"])
            ru["tuneles"] = len(tun)
            ru["largo_tuneles_m"] = round(float(sum(b - a for a, b in tun)), 1)
    return red


PUENTES_V = 2      # versión de la regla de puentes (gálibo según el ancho del río, cajón solo para hilos de agua)


def _rehacer_puentes(red, tr):
    """Vías guardadas con la regla vieja de puentes (tablero a ras del agua, terraplenes con cajón sobre arroyos de
    varios metros): su perfil se rehace sobre el mismo eje en planta, con los extremos a la cota que tenían (así las
    uniones con otras vías siguen a su altura). Solo cambian las vías que cruzan agua. Devuelve cuántas cambiaron."""
    from scipy.ndimage import map_coordinates
    res, c = tr["res"], tr["capas"]
    dx = float(res.params.dx)
    cambios = 0
    for v in red.get("vias", []):
        j, vv = v.get("j") or {}, v.get("via") or {}
        for ru in v.get("rutas") or []:
            p = ru.get("perfil") or {}
            if ru.get("puentes_v", 1) >= PUENTES_V or "estructuras" not in ru or "z_terreno" not in p:
                continue
            xy, d = np.asarray(ru.get("xy_km") or [], float), np.asarray(p.get("d_km") or [], float) * 1000
            ras0 = np.asarray(p.get("z") or [], float)
            if len(xy) < 3 or not (len(xy) == len(d) == len(ras0)):
                continue
            ru["puentes_v"] = PUENTES_V
            if ru.get("metodo") != "optima" or ru.get("factible") is False:
                continue
            eje = np.c_[xy[:, 1] * 1000 / dx - 0.5, xy[:, 0] * 1000 / dx - 0.5]
            pm = float(j.get("pendiente_max_pct") or 12) / 100
            ancho = float(vv.get("ancho") or j.get("ancho_m") or 6.0)
            try:
                t = og.perfil_y_obras(eje, d, res.z, dx, pm, ancho, c["rios"], c["strahler"], None, c.get("ancho_cauce"),
                                      c.get("inundacion_m"), c.get("lago_prof"), c.get("area"), extremos=(ras0[0], ras0[-1]))
            except Exception as ex:                  # una vía que no se puede rehacer queda como estaba
                print("puentes: no pude rehacer", v.get("id"), ex)
                continue
            if not t["hay_agua"] or not t["rasante_ok"]:
                continue
            ras = np.asarray(t["rasante"], float)
            ras[0], ras[-1] = ras0[0], ras0[-1]
            p["z"] = np.round(ras, 2).tolist()
            p["z_terreno"] = np.round(t["terreno"], 2).tolist()
            for k in ("subida_m", "bajada_m", "pendiente_max_pct", "pendiente_media_pct", "corte_max_m", "relleno_max_m",
                      "movimiento_tierra_m3", "largo_puentes_m"):
                ru[k] = round(float(t[k]), 4)
            ru["puentes"], ru["tuneles"], ru["alcantarillas"] = int(t["puentes"]), int(t["tuneles"]), int(t["alcantarillas"])
            ru["largo_tuneles_m"] = round(float(t["largo_tuneles_m"]), 1)
            ru["puentes_km"] = [[round(a / 1000, 4), round(b / 1000, 4)] for a, b in t["tramos_puente_m"]]
            ru["estructuras"] = [{"tipo": e[0], "d0_km": round(e[1] / 1000, 4), "d1_km": round(e[2] / 1000, 4)}
                                 for e in t["estructuras"]]
            ru["alcantarillas_km"] = [[round(a / 1000, 4), round(b / 1000, 4), round(w, 2), round(h, 2), round(ex_, 4),
                                       round(ny_, 4), round(zr, 2)] for a, b, w, h, ex_, ny_, zr in t["alcantarillas_det"]]
            cambios += 1
    return cambios


def _terreno(tr):
    if "terreno_fn" not in tr:
        tr["terreno_fn"] = empalmes.terreno_de(tr["res"].z, tr["res"].params.dx)
    return tr["terreno_fn"]


@app.get("/api/red/<mid>")
def api_red(mid):
    tr, err = _abierto(mid)
    if err:
        return err
    ruta = os.path.join(tr["carpeta"], "red.json")
    red = _corregir_tuneles(mapas._leer(ruta, {"vias": [], "nodos": []}))
    # redes guardadas antes de los empalmes: sus uniones se rehacen una vez y se guardan (con copia de la anterior)
    if empalmes.empalmar(red, _terreno(tr)):
        resp = os.path.join(tr["carpeta"], "red_antes_empalmes.json")
        if os.path.exists(ruta) and not os.path.exists(resp):
            shutil.copyfile(ruta, resp)
        mapas._escribir(ruta, red)
    # y antes de la regla nueva de puentes: su perfil se rehace una vez (con copia)
    pendientes = any(ru.get("puentes_v", 1) < PUENTES_V and "estructuras" in ru
                     for v in red.get("vias", []) for ru in v.get("rutas") or [])
    if pendientes:
        resp = os.path.join(tr["carpeta"], "red_antes_puentes.json")
        if os.path.exists(ruta) and not os.path.exists(resp):
            shutil.copyfile(ruta, resp)
        _rehacer_puentes(red, tr)
        mapas._escribir(ruta, red)
    return jsonify(red)


@app.post("/api/empalmes/<mid>")
def api_empalmes(mid):
    """Empalma las uniones nuevas de la red que manda la página y la devuelve (no la guarda: la guarda la página)."""
    tr, err = _abierto(mid)
    if err:
        return err
    red = request.get_json(force=True) or {}
    if not isinstance(red.get("vias"), list) or not isinstance(red.get("nodos"), list):
        return jsonify(error="La red debe traer vías y nodos."), 400
    n = empalmes.empalmar(red, _terreno(tr))
    return jsonify(vias=red["vias"], nodos=red["nodos"], cambios=n)


@app.post("/api/red/<mid>")
def api_red_guardar(mid):
    tr, err = _abierto(mid)
    if err:
        return err
    d = request.get_json(force=True) or {}
    if not isinstance(d.get("vias"), list) or not isinstance(d.get("nodos"), list):
        return jsonify(error="La red debe traer vías y nodos."), 400
    mapas._escribir(os.path.join(tr["carpeta"], "red.json"), {"vias": d["vias"], "nodos": d["nodos"]})
    return jsonify(ok=True, vias=len(d["vias"]))


# ----------------------------------------------------------------------------
# Simulador de uso del territorio: partidas por mapa (mis_mapas/<mapa>/partidas/<partida>/)
PARTIDAS = {}                                        # (mapa, partida) -> territorio.Corredor
_CANDADO_P = threading.Lock()


def _carpeta_partida(mid, pid):
    if not pid or any(c in pid for c in "/\\.:"):
        raise ValueError("Identificador de partida inválido.")
    return os.path.join(mapas.carpeta(mid), "partidas", pid)


_CARGANDO = {}                                       # (mapa, partida) -> candado de su carga


def _corredor(mid, pid):
    """La partida en memoria o, si está guardada, la carga. Una partida grande puede tardar minutos en cargar: mientras
    tanto, las demás peticiones por la misma partida esperan esa carga en vez de empezar otra (dos cargas a la vez de
    una partida de cientos de MB llenan la memoria)."""
    with _CANDADO_P:
        c = PARTIDAS.get((mid, pid))
        if c is not None:
            return c, None
        candado = _CARGANDO.setdefault((mid, pid), threading.Lock())
    with candado:
        with _CANDADO_P:
            c = PARTIDAS.get((mid, pid))
            if c is not None:
                return c, None
        return _cargar_corredor(mid, pid)


def _cargar_corredor(mid, pid):
    carpeta = _carpeta_partida(mid, pid)
    if not territorio.descomprimir_partida(carpeta):
        return None, (jsonify(error="Esa partida no existe."), 404)
    p = territorio.cargar_partida(carpeta)
    p.pid = pid                                      # la carpeta manda (una copia de otra partida trae el id de la original)
    if not hasattr(p, "caminos"):                    # partida de la fase 1: se le agrega la fase 2
        tr, err = _abierto(mid)
        if err:
            return None, err
        p._migrar_fase2(tr)
    if not hasattr(p, "animales"):                   # y la fauna real de la fase 3
        tr, err = _abierto(mid)
        if err:
            return None, err
        p._migrar_fase3(tr)
    if not hasattr(p, "dist_orilla"):              # distancia a la orilla real de los ríos (fase 4)
        tr, err = _abierto(mid)
        if not err:
            p._preparar_orillas(tr)
    p._migrar_fase4()                                # plano urbano y árboles introducidos (fase 4)
    p._migrar_fase6()                                # crédito, flete variable, pesca de oficio (fase 6)
    p._migrar_fase8()                                # bancos y prestamistas (fase 8)
    p._migrar_fase7()                                # salidas, navegación y colonización desde la puerta (fase 7)
    p._migrar_fase10()                               # la sociedad: escuela, puestos, gobierno, tiendas (fase 10)
    p._planes_al_dia()                               # planos de pueblo de una versión anterior: se rehacen ya
    if hasattr(p, "_migrar_senderos_canoa"):
        p._migrar_senderos_canoa()                   # senderos que atravesaban ríos: llegan a la orilla y cruzan en canoa
    if hasattr(p, "_migrar_fase11"):
        p._migrar_fase11()                           # una sola red de caminos
    c = territorio.Corredor(p, carpeta)
    with _CANDADO_P:
        PARTIDAS.setdefault((mid, pid), c)
        return PARTIDAS[(mid, pid)], None


def _trabajador_trazados():
    """Traza con el ruteo de vías (el mismo de la pestaña Terreno) los caminos que piden las partidas abiertas, uno a
    la vez y sin frenar la simulación: la partida sigue y el camino aparece cuando queda trazado."""
    while True:
        trabajo = None
        with _CANDADO_P:
            items = list(PARTIDAS.items())
        for (mid, pid), c in items:
            with c.lock:
                pend = getattr(c.p, "trazos_pendientes", [])
                if pend:
                    trabajo = (mid, c, dict(pend[0]))
                    break
        if trabajo is None:
            time.sleep(2)
            continue
        mid, c, job = trabajo
        ruta = None
        try:
            from territorio2 import VIA_DE_NIVEL
            d = {"origen": job["origen"], "destino": job["destino"], **(job.get("via") or VIA_DE_NIVEL[job["nivel"]])}
            if job.get("tipo") != "tren":                # (el tren va por su propia banca: no sigue los caminos)
                with c.lock:                             # los caminos abiertos y en obra: se reusan, no se duplican
                    d["via_existente"] = [t["xy"] for t in getattr(c.p, "trazados", {}).values()
                                          if t.get("xy") and len(t["xy"]) >= 2 and t.get("estado") in (None, "abierto", "construyendo")]
                d["factor_via"] = 0.25
            with app.test_client() as cl:
                j = cl.post(f"/api/ruta/{mid}", json=d).get_json() or {}
                ruta = next((x for x in j.get("rutas", []) if x.get("metodo") == "optima" and x.get("xy_km")), None)
                # sin trazado posible con la pendiente del tipo de vía: se traza con la pendiente mínima que pide el relieve
                if ruta is None and j.get("pendiente_minima_pct"):
                    d["pendiente_max_pct"] = min(60.0, float(j["pendiente_minima_pct"]) * 1.05)
                    j = cl.post(f"/api/ruta/{mid}", json=d).get_json() or {}
                    ruta = next((x for x in j.get("rutas", []) if x.get("metodo") == "optima" and x.get("xy_km")), None)
                # sin ruta: la partida usa el camino de su red de carga (guardar_trazado); la "más corta" del trazador
                # sale casi recta, por encima de todo, y parecía un error
            if ruta is None:
                print("trazado de camino sin ruta:", job["nombre"], j.get("error"))
        except Exception as ex:  # noqa: BLE001
            print("trazado de camino falló:", ex)
        with c.lock:
            c.p.guardar_trazado(job, ruta)


threading.Thread(target=_trabajador_trazados, daemon=True).start()


def _partida_de_peticion(mid):
    """La partida pedida con ?partida= en una petición de la vista 3D (o None)."""
    pid = request.args.get("partida")
    if not pid:
        return None
    c, err = _corredor(mid, pid)
    return None if err else c


# pseudo-biomas de la vista 3D para los usos humanos (index.html los siembra con sus plantas)
_COD_CULTIVO = {"cafe": 40, "platano": 41, "cacao": 44, "cana": 45}


def _veg_partida(tipo, veg, uso, cult, vivos, claves):
    t = np.asarray(tipo).copy()
    v = np.asarray(veg, np.float32).copy()
    cu = uso == 3
    t[cu] = 42
    for q, k in enumerate(claves):
        t[cu & (cult == q + 1)] = _COD_CULTIVO.get(k, 42)
    t[uso == 4] = 43
    t[uso == 2] = 46
    t[uso == 5] = 47
    t[np.isin(uso, (8, 9, 10, 11))] = 0
    v = np.where(uso == 0, np.clip(vivos * 1.15, 0.05, 1.0), v)
    v = np.where(np.isin(uso, (2, 3, 4, 5)), 0.8, v)
    return t.astype(np.uint8), v.astype(np.float32)


@app.get("/api/territorio/<mid>/<pid>/cercas")
def api_ter_cercas(mid, pid):
    """Cercas de los linderos (polilíneas suavizadas) a menos de r km de (x, y): alambre de púas o seto."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    a = request.args
    x, y, r = float(a.get("x", 0)), float(a.get("y", 0)), float(np.clip(float(a.get("r", 0.5)), 0.1, 0.8))
    with c.lock:
        p = c.p
        if not hasattr(p, "cercas"):
            return jsonify(cercas=[])
        n = lambda v, m: int(np.clip(v * 1000 / p.dx, 0, m))
        win = (slice(n(y - r, p.ny), n(y + r, p.ny)), slice(n(x - r, p.nx), n(x + r, p.nx)))
        out = p.cercas(win)
    return jsonify(cercas=out, x=x, y=y, r=r)


@app.get("/api/territorio/<mid>/<pid>/vivo")
def api_ter_vivo(mid, pid):
    """Modo vivo: la semana de cada persona cerca del punto (x, y) en km, y las reses de los potreros cercanos."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    a = request.args
    with c.lock:
        out = c.p.agenda_vivo(float(a.get("x", 0)), float(a.get("y", 0)), float(np.clip(float(a.get("r", 1.2)), 0.2, 3.0)))
    return jsonify(out)


@app.get("/api/territorio/<mid>/<pid>/votos")
def api_ter_votos(mid, pid):
    """Los votos de una elección (?k=índice en el historial; sin k, la última) por casa y por pueblo, para el mapa."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    with c.lock:
        if not hasattr(c.p, "votos_mapa"):
            return jsonify({"elecciones": [], "casas": [], "pueblos": []})
        return jsonify(c.p.votos_mapa(request.args.get("k", -1)))


@app.get("/api/territorio/<mid>/<pid>/vista3d")
def api_ter_vista3d(mid, pid):
    """Lo que la vista 3D necesita de una partida: las casas y los caminos trazados (como vías de una red)."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    with c.lock:
        p = c.p
        casas = []
        for h in p.hogares.values():
            if h.vivo and h.casa >= 0:
                x, y, fr = p.pos_casa(h)
                a = p._asentamiento_cerca(h.casa, 0.35)
                # nivel: 0 rancho, 1 casa campesina, 2 casa grande; en el pueblo las casas son más sólidas
                nivel = 2 if (h.dinero > 220 or (a and h.dinero > 90)) else 1 if (h.dinero > 30 or a) else 0
                i_, j_ = divmod(h.casa, p.nx)
                # [x, y, nivel, id, en el casco, temperatura, frente hacia la calle (x, y) o null en el campo,
                #  fondo del patio [m] (null en el campo), gallinas, cerdos, tipo de lote (0 damero, 1 calle real, 2 ladera)]
                cu = getattr(p, "casa_urb", {}).get(h.id)
                prof = tipo_l = None
                if fr and cu and cu[0] in p.planes and "prof" in p.planes[cu[0]]:
                    prof = round(float(p.planes[cu[0]]["prof"][cu[1]]), 1)
                    tipo_l = int(p.planes[cu[0]]["tipo"][cu[1]])
                # clima de la casa (para su modelo): selva (caliente y húmeda), seco (caliente y seco), templado, frío
                Tc = float(p.T0[i_, j_] + p.dT)
                bn = p.BIOMAS[int(p.bioma[i_, j_])] if 0 <= int(p.bioma[i_, j_]) < len(p.BIOMAS) else ""
                if Tc >= 22.5:
                    clima = "seco" if bn in ("bosque seco", "matorral xerófilo", "sabana") else "selva"
                elif Tc >= 16.5:
                    clima = "templado"
                else:
                    clima = "frio"
                casas.append([round(x, 5), round(y, 5), nivel, h.id, 1 if (a or fr) else 0, round(Tc, 1),
                              round(fr[0], 4) if fr else None, round(fr[1], 4) if fr else None, prof,
                              int(getattr(h, "gallinas", 0) or 0), int(getattr(h, "cerdos", 0) or 0), tipo_l,
                              clima, cu[0] if (fr and cu) else None])
        # el casco de cada pueblo: edificios públicos en sus lotes, calles y plaza
        edificios, calles, plazas = [], [], []
        for aid, pl in getattr(p, "planes", {}).items():
            a = next((a_ for a_ in p.asentamientos if a_["id"] == aid and a_["vivo"]), None)
            if a is None:
                continue
            tipos, aulas_ = {}, None
            if a["nivel"] >= 1:
                tipos["templo"] = "iglesia" if a["nivel"] >= 2 else "capilla"
            for s_ in getattr(p, "servicios", []):
                g = territorio.T4.GRUPO_SERVICIO.get(s_["tipo"])
                if s_.get("asent") == aid and g and g != "templo":
                    tipos[g] = s_["tipo"]
                    if s_["tipo"] == "escuela" and s_.get("sede", 1) == 1:
                        aulas_ = int(s_.get("aulas", 3))
            for g, t_ in tipos.items():
                if g in pl["edif"]:
                    ex, ey, fx, fy = pl["edif"][g]
                    edificios.append({"tipo": t_, "x": round(ex / 1000, 5), "y": round(ey / 1000, 5), "fx": round(fx, 4),
                                      "fy": round(fy, 4), "asent": aid, **({"aulas": aulas_} if t_ == "escuela" and aulas_ else {})})
            for s_ in getattr(p, "servicios", []):         # sedes nuevas de la escuela (fase 10): fuera del plano
                if s_.get("asent") == aid and s_["tipo"] == "escuela" and s_.get("sede", 1) > 1:
                    edificios.append({"tipo": "escuela", "x": round((s_["j"] + 0.5) * p.dx / 1000, 5),
                                      "y": round((s_["i"] + 0.5) * p.dx / 1000, 5), "fx": 1.0, "fy": 0.0, "asent": aid,
                                      "sid": s_.get("sid"), "aulas": int(s_.get("aulas", 3))})
            for c_ in pl.get("calles", []):
                xm, ym = (c_[0] + c_[2]) / 2, (c_[1] + c_[3]) / 2
                im = int(np.clip(ym * 1000 / p.dx, 0, p.ny - 1))
                jm = int(np.clip(xm * 1000 / p.dx, 0, p.nx - 1))
                # [x0, y0, x1, y1, es la vía, nivel del pueblo, cruza agua (puente), temperatura, ancho [m], tipo]
                calles.append(c_[:4] + [bool(c_[4]), a["nivel"], bool(c_[5]) if len(c_) > 5 else False,
                                        round(float(p.T0[im, jm] + p.dT), 1), float(c_[6]) if len(c_) > 6 else 8.0,
                                        c_[7] if len(c_) > 7 else "damero"])
            if pl.get("plaza"):
                plazas.append({"asent": aid, "nivel": a["nivel"], "esquinas": pl["plaza"]})
        vias = []
        for k, (clave, t) in enumerate(getattr(p, "trazados", {}).items()):
            ru = t.get("ruta")
            if t.get("estado", "abierto") != "abierto" or not ru or not ru.get("perfil") or "z_terreno" not in ru["perfil"]:
                continue
            v_ = t["via"]
            # dentro del casco de un pueblo el camino es una calle más: solo se dibujan los pedazos de afuera
            # (fase 11: el camino ya termina en la calle; antes se escondía el pedazo dentro del casco)
            piezas = p.rutas_fuera_del_casco(ru) if (hasattr(p, "rutas_fuera_del_casco") and not p._es_tren(t)
                                                     and not getattr(p, "red11_v", 0)) else [ru]
            for q_, ru_ in enumerate(piezas):
                vias.append({"id": 90000 + k * 64 + q_, "nodos": [], "via": {"tipo": v_["tipo_via"], "ancho": v_["ancho_m"], "ap": v_["apariencia"]},
                             "rutas": [{"metodo": "optima", **ru_}], "j": {}, "empalme": [True, True], "nombre": t.get("nombre")})
        obras = p.obras_vista() if hasattr(p, "obras_vista") else []
        bancos = p.bancos_vista() if hasattr(p, "bancos_vista") else []
        sedes = {b["casa"] for b in bancos if b.get("casa") is not None}
        if sedes:                                    # la casa donde funciona el banco se dibuja como el banco
            casas = [c_ for c_ in casas if c_[3] not in sedes]
        servicios = [{"tipo": s["tipo"], "x": (s["j"] + 0.5) * p.dx / 1000, "y": (s["i"] + 0.5) * p.dx / 1000, "asent": s["asent"], "k": k}
                     for k, s in enumerate(getattr(p, "servicios", []))]
        pueblos = [{"id": a["id"], "x": (a["j"] + 0.5) * p.dx / 1000, "y": (a["i"] + 0.5) * p.dx / 1000, "nivel": a["nivel"],
                    "nombre": a["nombre"]} for a in p.asentamientos if a["vivo"]]
        f3 = p.vista_fase3()
        reses = p.ganado_vista() if hasattr(p, "ganado_vista") else []
        # tramos canalizados del río: las celdas de agua con muros (el dibujo los pone en las orillas del agua de verdad)
        canales = [{"aid": c_["aid"], "celdas": [[round((q % p.nx + 0.5) * p.dx / 1000, 5), round((q // p.nx + 0.5) * p.dx / 1000, 5)]
                                                 for q in c_["celdas"]]} for c_ in getattr(p, "canales", [])]
        out = {"casas": casas, "vias": vias, "servicios": servicios, "pueblos": pueblos, "nombre": p.nombre, "anio": p.semana // 52,
               "edificios": edificios, "calles": calles, "plazas": plazas, "reses": reses, "canales": canales,
               "obras": obras, "bancos": bancos, "tiendas": p.tiendas_vista() if hasattr(p, "tiendas_vista") else [],
               "senderos": p.senderos_vista() if hasattr(p, "senderos_vista") else [],
               "canoas": p.senderos_canoa() if hasattr(p, "senderos_canoa") else [],
               "semana": p.semana, "animales": f3["animales"], "especies": list(f3.get("nombres", {}).keys())}
    return jsonify(out)


@app.get("/api/territorio/<mid>/partidas")
def api_ter_partidas(mid):
    base = os.path.join(mapas.carpeta(mid), "partidas")
    out = []
    if os.path.isdir(base):
        for pid in sorted(os.listdir(base)):
            meta = mapas._leer(os.path.join(base, pid, "meta.json"), None)
            if meta:
                c = PARTIDAS.get((mid, pid))
                if c:
                    meta.update(semana=c.p.semana, corriendo=c.corriendo,
                                poblacion=c.p.series["poblacion"][-1] if c.p.series["poblacion"] else 0)
                out.append(meta)
    return jsonify(partidas=out)


DEMO_MAX_CORRIENDO = 2
DEMO_MAX_PARTIDAS = 8


@app.get("/api/demo")
def api_demo():
    """¿Es una demostración? (la página muestra un aviso con sus límites)."""
    return jsonify(demo=mapas.DEMO, max_celdas=mapas.DEMO_MAX_CELDAS if mapas.DEMO else None,
                   libre_mb=round(mapas.libre_mb()), admin=_es_admin())


@app.post("/api/territorio/<mid>/partidas")
def api_ter_nueva(mid):
    tr, err = _abierto(mid)
    if err:
        return err
    if mapas.DEMO:
        carp = os.path.join(mapas.carpeta(mid), "partidas")
        if os.path.isdir(carp) and len(os.listdir(carp)) >= DEMO_MAX_PARTIDAS:
            return jsonify(error=f"En la demostración cada mapa admite hasta {DEMO_MAX_PARTIDAS} partidas."), 403
        ny_, nx_ = tr["res"].z.shape
        ok, nec, libre = mapas.hay_espacio(ny_ * nx_, mapas.BYTES_PARTIDA_CELDA)
        if not ok:
            return jsonify(error=f"El disco del servidor no tiene espacio para otra partida en este mapa (necesita unos "
                                 f"{nec:,.0f} MB y quedan {libre:,.0f} MB).".replace(",", ".")), 507
    d = request.get_json(force=True) or {}
    pid = time.strftime("%Y%m%d-%H%M%S") + f"-{np.random.randint(1000, 9999)}"
    form = {"nombre": str(d.get("nombre") or "Partida")[:80], "semilla": int(d.get("semilla") or np.random.randint(1, 10**6)),
            "colonos_iniciales": int(np.clip(int(d.get("colonos_iniciales") or 8), 1, 200)),
            "precios": d.get("precios") if d.get("precios") in ("estable", "volatil") else "volatil",
            "cambio_climatico": float(np.clip(float(d.get("cambio_climatico", 1.0)), 0, 2)),
            "tipo_puerta": d.get("tipo_puerta") if d.get("tipo_puerta") in ("auto", "puerto", "parada", "terminal", "estacion") else "auto"}
    if d.get("puerta_x") is not None and d.get("puerta_y") is not None:
        form["puerta_x"], form["puerta_y"] = float(d["puerta_x"]), float(d["puerta_y"])
    try:
        p = territorio.Partida(tr, pid, form)
    except MemoryError:
        return jsonify(error="No hay memoria para esta partida. Cierra otras partidas o usa un mapa más pequeño."), 507
    c = territorio.Corredor(p, _carpeta_partida(mid, pid))
    _guardar_seguro(c)                                # si falla, el guardado automático lo reintenta
    with _CANDADO_P:
        PARTIDAS[(mid, pid)] = c
    return jsonify(pid=pid, nombre=p.nombre)


@app.delete("/api/territorio/<mid>/<pid>")
def api_ter_borrar(mid, pid):
    if mapas.DEMO and not _es_admin():
        return jsonify(error="En la demostración no se borran partidas."), 403
    with _CANDADO_P:
        c = PARTIDAS.pop((mid, pid), None)
    if c:
        c.pausa()
    shutil.rmtree(_carpeta_partida(mid, pid), ignore_errors=True)
    return jsonify(ok=True)


@app.post("/api/territorio/<mid>/<pid>/control")
def api_ter_control(mid, pid):
    c, err = _corredor(mid, pid)
    if err:
        return err
    d = request.get_json(force=True) or {}
    acc = d.get("accion")
    error = None
    if acc == "play":
        if mapas.DEMO and not c.corriendo:
            with _CANDADO_P:
                corriendo = sum(1 for x in PARTIDAS.values() if x.corriendo)
            if corriendo >= DEMO_MAX_CORRIENDO:
                return jsonify(ok=False, error=f"En la demostración pueden correr {DEMO_MAX_CORRIENDO} partidas a la vez. "
                                               "Pausa otra y vuelve a intentar.", corriendo=False, velocidad=c.velocidad)
        c.play(d.get("velocidad"))
    elif acc == "pausa":
        c.pausa()
        error = _guardar_seguro(c)
    elif acc == "velocidad" and d.get("velocidad") in territorio.VELOCIDADES:
        c.velocidad = d["velocidad"]
    elif acc == "guardar":
        error = _guardar_seguro(c)
    elif acc == "renombrar" and str(d.get("nombre") or "").strip():
        with c.lock:
            c.p.nombre = str(d["nombre"]).strip()[:80]
        error = _guardar_seguro(c)
    elif acc == "paso":
        with c.lock:
            for _ in range(int(np.clip(int(d.get("semanas", 1)), 1, 520))):
                c.p.paso()
    if error:
        return jsonify(ok=False, error=f"No se pudo guardar la partida: {error}", corriendo=c.corriendo, velocidad=c.velocidad)
    return jsonify(ok=True, corriendo=c.corriendo, velocidad=c.velocidad, guardada=c.guardada)


def _guardar_seguro(c):
    """Guarda y devuelve None, o el texto del error (el guardado ya reintenta solo)."""
    try:
        c.guardar()
        return None
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        return f"{type(ex).__name__}: {ex}"


@app.get("/api/territorio/<mid>/<pid>/estado")
def api_ter_estado(mid, pid):
    c, err = _corredor(mid, pid)
    if err:
        return err
    desde = int(request.args.get("noticias_desde", 0))
    with c.lock:
        p = c.p
        out = {"nombre": p.nombre, "resumen": p.resumen(), "pueblos": p.pueblos(), "ver_mapa": p.ver_mapa,
               "noticias": p.noticias[desde:][-300:], "n_noticias": len(p.noticias), "corriendo": c.corriendo,
               "velocidad": c.velocidad, "ms_paso": round(c.ms_paso, 1), "error": c.error,
               "error_guardado": getattr(c, "error_guardado", None), "guardada": getattr(c, "guardada", None),
               "Lx": p.Lx, "Ly": p.Ly, "form": p.form, "f2": p.vista_fase2(), "f3": p.vista_fase3()}
    return jsonify(out)


@app.get("/api/territorio/<mid>/<pid>/riesgo")
def api_ter_riesgo(mid, pid):
    c, err = _corredor(mid, pid)
    if err:
        return err
    with c.lock:
        return jsonify(c.p.riesgo())


@app.get("/api/territorio/<mid>/<pid>/leyenda")
def api_ter_leyenda(mid, pid):
    c, err = _corredor(mid, pid)
    if err:
        return err
    with c.lock:
        return jsonify(c.p.leyenda_uso())


@app.get("/api/territorio/<mid>/<pid>/uso.png")
def api_ter_uso(mid, pid):
    c, err = _corredor(mid, pid)
    if err:
        return err
    n = int(np.clip(int(request.args.get("n", 1000)), 100, 4000))
    with c.lock:
        f = max(1, math.ceil(max(c.p.ny, c.p.nx) / n))
        rgba = c.p.imagen_uso(f)
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgba), "RGBA").save(buf, "PNG", compress_level=1)
    buf.seek(0)
    return send_file(buf, mimetype="image/png", max_age=0)


@app.get("/api/territorio/<mid>/<pid>/series")
def api_ter_series(mid, pid):
    """Catálogo de series; con ?ids=a,b,c además sus valores (por semana)."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    ids = [x for x in (request.args.get("ids") or "").split(",") if x]
    with c.lock:
        out = {"catalogo": c.p.catalogo}
        if ids:
            out["semana"] = list(c.p.series["semana"])
            out["valores"] = {k: list(c.p.series[k]) for k in ids if k in c.p.series}
    return jsonify(out)


def _anual(meta, sem, val):
    """Una serie semanal resumida por año: suma si es un flujo por semana, promedio si no."""
    suma = "/semana" in (meta.get("unidad") or "")
    acc = {}
    for s_, v in zip(sem, val):
        a = s_ // 52
        t = acc.setdefault(a, [0.0, 0])
        t[0] += v
        t[1] += 1
    return {a: (t[0] if suma else t[0] / max(1, t[1])) for a, t in acc.items()}, ("suma del año" if suma else "promedio del año")


@app.get("/api/territorio/<mid>/<pid>/series_todas")
def api_ter_series_todas(mid, pid):
    """Todas las series a la vez para el explorador: por año (por defecto) o por mes (?paso=mes)."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    paso = request.args.get("paso", "anio")
    with c.lock:
        sem = list(c.p.series["semana"])
        cat = list(c.p.catalogo)
        vals = {m["id"]: list(c.p.series.get(m["id"], [])) for m in cat}
    n = len(sem)
    # la unidad según el paso: un flujo por semana sumado por mes o por año
    orig = {m["id"]: m.get("unidad") or "" for m in cat}
    cat = [{**m, "unidad": orig[m["id"]].replace("/semana", "/mes" if paso == "mes" else "/año")} for m in cat]
    out = {"catalogo": cat, "paso": paso, "valores": {}}
    if paso == "mes":
        idx = list(range(0, n, 4))
        out["t"] = [round(sem[k] / 52, 3) for k in idx]
        for m in cat:
            v = vals[m["id"]]
            v = [0.0] * (n - len(v)) + v if len(v) < n else v
            suma = "/semana" in orig[m["id"]]
            out["valores"][m["id"]] = [round(sum(v[k:k + 4]) if suma else sum(v[k:k + 4]) / len(v[k:k + 4]), 4) for k in idx]
    else:
        cuenta = {}
        for s_ in sem:
            cuenta[s_ // 52] = cuenta.get(s_ // 52, 0) + 1
        anios = sorted(a for a, k in cuenta.items() if k >= 52) or sorted(cuenta)      # sin el año a medias
        out["t"] = anios
        out["nota"] = "Solo años completos." if len(anios) < len(cuenta) else ""
        for m in cat:
            v = vals[m["id"]]
            v = [0.0] * (n - len(v)) + v if len(v) < n else v
            a, _ = _anual({"unidad": orig[m["id"]]}, sem, v)
            out["valores"][m["id"]] = [round(a.get(y, 0.0), 4) for y in anios]
    return jsonify(out)


@app.get("/api/territorio/<mid>/<pid>/asentamientos_series")
def api_ter_asent_series(mid, pid):
    """Series mensuales por asentamiento (desde que se empezaron a registrar). ?aid= para los valores de uno."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    aid = request.args.get("aid")
    with c.lock:
        if not hasattr(c.p, "asentamientos_series"):
            return jsonify(catalogo=[], asentamientos=[], desde=None)
        return jsonify(c.p.asentamientos_series(int(aid) if aid not in (None, "") else None))


@app.get("/api/territorio/<mid>/<pid>/tablero")
def api_ter_tablero(mid, pid):
    """La foto de hoy para el tablero (?aid= para un asentamiento)."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    aid = request.args.get("aid")
    with c.lock:
        if not hasattr(c.p, "tablero_foto"):
            return jsonify(error="Esta partida no tiene tablero.")
        return jsonify(c.p.tablero_foto(int(aid) if aid not in (None, "", "territorio") else None))


@app.get("/api/territorio/<mid>/<pid>/compendio.zip")
def api_ter_compendio(mid, pid):
    """Todo en un ZIP: series semanales y anuales (una columna por serie), sus metadatos, las series por asentamiento,
    los asentamientos, los eventos y las noticias."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    import csv
    with c.lock:
        p = c.p
        sem = list(p.series["semana"])
        cat = list(p.catalogo)
        vals = {m["id"]: list(p.series.get(m["id"], [])) for m in cat}
        asent = p.asentamientos_series() if hasattr(p, "asentamientos_series") else {"catalogo": [], "asentamientos": []}
        R = getattr(p, "series_asent", {"asent": {}})
        por_asent = {k: {kk: list(vv) for kk, vv in S.items()} for k, S in R.get("asent", {}).items()}
        nombres = {str(a["id"]): a["nombre"] for a in p.asentamientos}
        nombres["-1"] = "Resto del territorio (disperso)"
        lista_a = [{k: (v if not isinstance(v, (list, dict)) else None) for k, v in a.items() if k != "historia"} for a in p.asentamientos]
        hist_a = [(a["nombre"], s_, t) for a in p.asentamientos for s_, t in a.get("historia", [])]
        noticias = [dict(n_) for n_ in getattr(p, "noticias", [])] if isinstance(getattr(p, "noticias", None), list) else []
        eventos = [dict(e) for e in getattr(p, "eventos", [])] if isinstance(getattr(p, "eventos", None), list) else []
        meta_p = {"partida": p.nombre, "partida_id": pid, "mapa_id": mid, "semilla": p.semilla, "formulario": p.form,
                  "semana_final": p.semana, "anios": p.semana / 52}
    n = len(sem)

    def tabla(filas, cab):
        s = io.StringIO()
        w = csv.writer(s, lineterminator="\n")
        w.writerow(cab)
        w.writerows(filas)
        return s.getvalue().encode("utf-8-sig")
    ids = [m["id"] for m in cat]
    col = {k: ([0.0] * (n - len(v)) + v if len(v) < n else v) for k, v in vals.items()}
    sem_f = [[s_, s_ // 52] + [col[k][q] for k in ids] for q, s_ in enumerate(sem)]
    anuales, como = {}, {}
    for m in cat:
        anuales[m["id"]], como[m["id"]] = _anual(m, sem, col[m["id"]])
    anios = sorted({s_ // 52 for s_ in sem})
    an_f = [[y] + [round(anuales[k].get(y, 0.0), 4) for k in ids] for y in anios]
    cat_a = [m["id"] for m in asent.get("catalogo", [])]
    as_f = []
    for k, S in por_asent.items():
        for q, s_ in enumerate(S["semana"]):
            as_f.append([k, nombres.get(k, k), s_, s_ // 52] + [S[v][q] for v in cat_a])
    meta = {"partida": meta_p, "tiempo": "semana 0 = inicio de la partida; año = semana // 52",
            "series": [{**m, "resumen_anual": como[m["id"]]} for m in cat],
            "series_por_asentamiento": {"frecuencia": "mensual (cada 4 semanas)", "variables": asent.get("catalogo", []),
                                        "nota": "Se registran desde que existe esta función; antes no hay datos por asentamiento."}}
    leeme = ("Compendio de la partida «%s» (%.1f años).\n\n"
             "series_semanales.csv  una fila por semana y una columna por serie.\n"
             "series_anuales.csv    una fila por año: suma del año para los flujos por semana, promedio para lo demás.\n"
             "metadatos.json        nombre, unidad, grupo y definición de cada serie, y cómo se resume por año.\n"
             "asentamientos_series.csv  cifras mensuales de cada asentamiento (y del resto disperso).\n"
             "asentamientos.csv     cada asentamiento: dónde, cuándo se fundó, población, categoría.\n"
             "historia_asentamientos.csv, noticias.csv, eventos.csv  lo que fue pasando.\n") % (meta_p["partida"], meta_p["anios"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("LEEME.txt", leeme.encode("utf-8"))
        zf.writestr("series_semanales.csv", tabla(sem_f, ["semana", "anio"] + ids))
        zf.writestr("series_anuales.csv", tabla(an_f, ["anio"] + ids))
        zf.writestr("metadatos.json", json.dumps(meta, ensure_ascii=False, indent=2, default=str))
        zf.writestr("asentamientos_series.csv", tabla(as_f, ["asentamiento_id", "asentamiento", "semana", "anio"] + cat_a))
        if lista_a:
            cab = sorted({k for a in lista_a for k in a})
            zf.writestr("asentamientos.csv", tabla([[a.get(k) for k in cab] for a in lista_a], cab))
        zf.writestr("historia_asentamientos.csv", tabla([[a, s_, s_ // 52, t] for a, s_, t in hist_a], ["asentamiento", "semana", "anio", "texto"]))
        for nombre, filas in (("noticias.csv", noticias), ("eventos.csv", eventos)):
            if filas:
                cab = sorted({k for f_ in filas for k in f_})
                zf.writestr(nombre, tabla([[json.dumps(f_.get(k), ensure_ascii=False, default=str) if isinstance(f_.get(k), (list, dict))
                                            else f_.get(k) for k in cab] for f_ in filas], cab))
    buf.seek(0)
    nom = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in meta_p["partida"])[:60] or "partida"
    return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=f"compendio_{nom}.zip")


@app.get("/api/territorio/<mid>/<pid>/serie/<sid>.<fmt>")
def api_ter_serie_descarga(mid, pid, sid, fmt):
    """Una serie para descargar: .csv (semana, año, valor) o .json (metadatos)."""
    c, err = _corredor(mid, pid)
    if err:
        return err
    with c.lock:
        meta = next((m for m in c.p.catalogo if m["id"] == sid), None)
        if meta is None:
            return jsonify(error="Serie desconocida."), 404
        sem, val = list(c.p.series["semana"]), list(c.p.series[sid])
        info = {**meta, "partida": c.p.nombre, "partida_id": pid, "mapa_id": mid, "semilla": c.p.semilla,
                "formulario": c.p.form, "n_valores": len(val), "semana_inicial": sem[0] if sem else None,
                "semana_final": sem[-1] if sem else None, "tiempo": "semana 0 = inicio de la partida; año = semana // 52",
                "modelo": "territorio.py fase 1 (ver docs/territorio_diseno.md)"}
    if fmt == "json":
        buf = io.BytesIO(json.dumps(info, ensure_ascii=False, indent=2).encode("utf-8"))
        return send_file(buf, mimetype="application/json", as_attachment=True, download_name=f"{sid}_metadatos.json")
    if fmt == "csv":
        lineas = [f"semana,anio,{sid}"] + [f"{s_},{s_ // 52},{v}" for s_, v in zip(sem, val)]
        buf = io.BytesIO(("\n".join(lineas) + "\n").encode("utf-8"))
        return send_file(buf, mimetype="text/csv", as_attachment=True, download_name=f"{sid}.csv")
    return jsonify(error="Formato desconocido (csv o json)."), 400


@app.get("/api/territorio/<mid>/<pid>/ficha")
def api_ter_ficha(mid, pid):
    c, err = _corredor(mid, pid)
    if err:
        return err
    a = request.args
    with c.lock:
        f = c.p.ficha(a.get("tipo", "celda"), a.get("id"), a.get("x"), a.get("y"))
    if f is None:
        return jsonify(error="No encontré eso."), 404
    return jsonify(f)


@app.get("/api/territorio/<mid>/<pid>/familias")
def api_ter_familias(mid, pid):
    c, err = _corredor(mid, pid)
    if err:
        return err
    with c.lock:
        filas = c.p.familias() if hasattr(c.p, "familias") else []
        sem = c.p.semana
    return jsonify({"semana": sem, "familias": filas})


if __name__ == "__main__":
    # en un servidor (Railway, Render...) el puerto llega en PORT y hay que escuchar en todas las interfaces
    puerto = int(os.environ.get("PORT") or os.environ.get("PUERTO") or 5050)
    host = os.environ.get("HOST") or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    for a in sys.argv[1:]:
        if a.startswith("--puerto="):
            puerto = int(a.split("=", 1)[1])
        if a.startswith("--host="):
            host = a.split("=", 1)[1]
    if "--demo" in sys.argv:                          # lo mismo que ORO_DEMO=1
        mapas.DEMO = True
        mapas.MAX_PARALELO = 1
    n = mapas.sembrar_demo()
    if n:
        print(f"Mapas de muestra copiados: {n}")
    if mapas.DEMO:
        print(f"Modo demostración: mapas de hasta {mapas.DEMO_MAX_CELDAS:,} celdas, una simulación a la vez, sin borrar.")
    print("Compilando el motor (solo la primera vez tarda)...")
    og.simular(og.terreno_inicial(32, semilla=1), og.Parametros(tiempo_total=2e4), verbose=False)
    og.hidrologia(og.terreno_inicial(32, semilla=1), 100.0, 1.0)
    threading.Thread(target=_vigilante, daemon=True).start()
    url = f"http://127.0.0.1:{puerto}"
    print(f"Listo: {url}  (escucha en {host}; Ctrl+C para detener; las simulaciones en curso siguen en segundo plano)")
    if "--sin-navegador" not in sys.argv and not os.environ.get("PORT"):
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=puerto, threaded=True, debug=False)
