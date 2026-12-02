"""
Mapas guardados y simulaciones en segundo plano.

Cada mapa vive en su carpeta dentro de mis_mapas/:

    parametros.json   lo que pidió el formulario (incluida la semilla)
    estado.json       estado, avance y etapa (lo escribe el proceso que simula)
    mapa.tif          GeoTIFF multibanda con todas las capas (fila 0 = norte)
    rios.geojson      red de drenaje con orden, caudal, ancho, profundidad y régimen
    lagos.geojson     lagos con área, profundidad máxima y volumen
    inundacion.geojson  mancha de la creciente de diseño
    historia.npz      capturas del relieve para la barra de evolución
    resumen.json      tamaño, métricas, agua, cobertura y series de tiempo
    miniatura.png

Cada simulación corre en su propio proceso (python app/mapas.py <carpeta>): sigue aunque
cierres el navegador o detengas el servidor. Si el equipo se suspende, se pausa y continúa
al despertar.
"""
from __future__ import annotations

import datetime
import json
import threading
import math
import os
import shutil
import subprocess
import sys
import time
import traceback
import uuid

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)
import orografia as og  # noqa: E402

CARPETA = os.environ.get("ORO_MAPAS") or os.path.join(RAIZ, "mis_mapas")
# modo demostración (para mostrarlo en un servidor público, p. ej. Railway): mapas chicos, una simulación a la vez y
# nada se borra. Se activa con la variable de entorno ORO_DEMO=1.
DEMO = os.environ.get("ORO_DEMO", "").strip().lower() in ("1", "true", "si", "sí", "yes")
DEMO_MAX_CELDAS = int(os.environ.get("ORO_DEMO_MAX_CELDAS", 1_000_000))
DEMO_MAX_COLA = 3
MAX_PARALELO = 1 if DEMO else 2        # simulaciones a la vez (el resto espera en cola)
DEMO_DATOS = os.path.join(RAIZ, "demo", "mis_mapas")
# en un servidor con volumen (p. ej. Railway), quien tenga esta clave puede borrar mapas y partidas aun en la demostración
CLAVE_ADMIN = os.environ.get("ORO_ADMIN_CLAVE", "").strip()
BYTES_MAPA_CELDA = 48                  # disco de un mapa guardado (GeoTIFF multibanda, capas, historia)
BYTES_PARTIDA_CELDA = 110              # disco de una partida guardada


def libre_mb():
    """Espacio libre en el disco (o volumen) de los mapas, en MB."""
    os.makedirs(CARPETA, exist_ok=True)
    return shutil.disk_usage(CARPETA).free / 1e6


def hay_espacio(celdas, por_celda, margen_mb=500):
    """(¿cabe?, MB que necesita, MB libres) para guardar algo de 'celdas' celdas."""
    necesita = celdas * por_celda / 1e6
    libre = libre_mb()
    return libre >= necesita + margen_mb, necesita, libre
ACTIVOS = ("iniciando", "simulando", "analizando", "guardando")
FINALES = ("listo", "error", "cancelado", "interrumpido")
_CANDADO_PLAN = threading.Lock()       # planificar() se llama desde varios hilos del servidor
CAPAS_AGUA = ("caudal_m3s", "ancho_cauce", "prof_cauce", "regimen", "lago_prof", "freatico_prof",
              "escorrentia_mm", "caudal_pico_m3s", "inundacion_m", "agua")


# ----------------------------------------------------------------------------
# Formulario -> parámetros del motor
# ----------------------------------------------------------------------------
def _f(d, k, defecto, tipo=float):
    v = d.get(k, defecto)
    if v is None or v == "":
        v = defecto
    if tipo is bool:
        return bool(v)
    return tipo(v)


def tamano(d):
    L_km, dx = _f(d, "L_km", 25.6), _f(d, "dx", 100.0)
    L_km_y = _f(d, "L_km_y", L_km)
    if dx <= 0 or L_km <= 0 or L_km_y <= 0:
        raise ValueError("Los lados del dominio y el tamaño de celda deben ser positivos.")
    e = og.escala(L_km, dx, L_km_y)
    if min(e["ny"], e["nx"]) < 32:
        raise ValueError(f"{L_km:g} × {L_km_y:g} km con celdas de {dx:g} m son solo {e['nx']} × {e['ny']} celdas; "
                         "usa celdas más pequeñas.")
    return e


# caudales medios de referencia de los tamaños del río de paso [m³/s] (None = el que escriba el usuario)
TAMANOS_RIO = {"quebrada": 20.0, "sinu": 400.0, "cauca": 2000.0, "magdalena": 7000.0, "otro": None}


def construir(d: dict) -> dict:
    """Devuelve {'terreno': kwargs de terreno_inicial, 'params': Parametros, 'plan': plan multiescala o None,
    'ny', 'nx'} a partir de los valores del formulario."""
    e = tamano(d)
    plan = og.plan_multiescala(e["ny"], e["nx"])
    ny, nx = (plan["ny"], plan["nx"]) if plan else (e["ny"], e["nx"])
    dx = e["dx"]
    h_ref = e["terreno"]["altura"]
    # la altura llega en metros (altura_m); los mapas guardados antes la traían como múltiplo de la referencia
    h = _f(d, "altura_m", 0.0) or _f(d, "altura_rel", 1.0) * h_ref
    continental = _f(d, "continental", False, bool)
    semilla = _f(d, "semilla", 7, int)
    terreno = dict(N=plan["ny_base"] if plan else ny, nx=plan["nx_base"] if plan else nx,
                   forma=d.get("forma", "domo"), altura=h, rugosidad=_f(d, "rugosidad", 0.10),
                   beta=_f(d, "beta", 3.0), semilla=semilla, continental=continental)
    pr = dict(e["params"])
    Lmax = max(nx, ny) * dx
    Lg = math.sqrt(nx * ny) * dx
    # tasas tectónicas relativas a la escala: 1 = levantar en 1 Ma el relieve típico del dominio
    mm = h_ref / 1000.0
    rng = np.random.default_rng(semilla + 17)
    pr.update(
        tiempo_total=_f(d, "tiempo_Ma", 1.0) * 1e6, dt=1e4, continental=continental,
        K=_f(d, "K", 5e-6), m=_f(d, "m", 0.5), n=_f(d, "n", 1.0),
        D=_f(d, "D_rel", 1.0) * e["params"]["D"], U=_f(d, "U_rel", 0.0) * mm / 1e3,
        sedimentos=_f(d, "sedimentos", True, bool), G=_f(d, "G", 1.0),
        lluvia=d.get("lluvia", "uniforme"), P=_f(d, "P", 1.0), viento_hacia=_f(d, "viento_hacia", 0.0),
        litologia=d.get("litologia", "uniforme"), contraste_K=_f(d, "contraste_K", 5.0),
        espesor_capa=_f(d, "espesor_capa_rel", 0.15) * h, buzamiento=_f(d, "buzamiento", 0.0),
        dir_buzamiento=_f(d, "dir_buzamiento", 30.0),
        falla=_f(d, "falla", False, bool), falla_U=_f(d, "falla_U_rel", 1.0) * mm / 1e3,
        falla_rumbo=_f(d, "falla_rumbo", 30.0), falla_n=_f(d, "falla_n", 1, int),
        falla_patron=d.get("falla_patron", "escalones"), falla_curvatura=_f(d, "falla_curvatura", 0.6),
        falla_separacion=_f(d, "falla_sep_rel", 0.08) * Lg, falla_semilla=semilla,
        falla_x=float(rng.uniform(0.38, 0.62)), falla_y=float(rng.uniform(0.38, 0.62)),
        pliegue=_f(d, "pliegue", False, bool), pliegue_U=_f(d, "pliegue_U_rel", 0.6) * mm / 1e3,
        pliegue_longitud=_f(d, "pliegue_long_rel", 0.25) * Lmax, pliegue_rumbo=_f(d, "pliegue_rumbo", 60.0),
        pliegue_curvatura=_f(d, "pliegue_curvatura", 0.6),
        vegetacion=_f(d, "vegetacion", True, bool), T_mar=_f(d, "T_mar", 28.0), gradiente_termico=_f(d, "gradiente", 5.5),
        cota_agua=_f(d, "cota_agua", 0.0), agua_dulce=_f(d, "agua_dulce", False, bool),
        ciclos_clima=_f(d, "ciclos_clima", False, bool), periodo_clima=_f(d, "periodo_clima_ka", 100.0) * 1e3,
        amplitud_lluvia=_f(d, "amplitud_lluvia", 0.35), variacion_mar=_f(d, "variacion_mar", 0.0),
        semilla_clima=semilla, estacionalidad=_f(d, "estacionalidad", 0.3),
        semilla_litologia=semilla,
    )
    if pr["pliegue"] and pr["litologia"] == "capas":
        pr["pliegue_amplitud_capas"] = 0.2 * h
    # río de paso (solo continental): entra por un borde con el agua de una cuenca que queda fuera del mapa
    if continental and _f(d, "rio_paso", False, bool):
        Q = TAMANOS_RIO.get(d.get("rio_paso_tamano", "sinu"))
        if Q is None:
            Q = _f(d, "rio_paso_Q", 400.0)
        entra, sale = d.get("rio_paso_entra", "norte"), d.get("rio_paso_sale", "sur")
        if entra in og.BORDES and sale in og.BORDES and entra != sale:
            pr["rios_paso"] = ((entra, _f(d, "rio_paso_pos", 50.0) / 100.0, sale, float(np.clip(Q, 1.0, 50000.0)),
                                d.get("rio_paso_sedimento", "medio")),)
    return {"terreno": terreno, "params": og.Parametros(**pr), "plan": plan, "ny": ny, "nx": nx, "dx": dx,
            "refinamiento": _f(d, "refinamiento", 0.1)}


def _memoria_libre_mb():
    try:
        import psutil
        return psutil.virtual_memory().available / 1e6
    except ImportError:
        return float("inf")


def _memoria_total_mb():
    try:
        import psutil
        return psutil.virtual_memory().total / 1e6
    except ImportError:
        return float("inf")


def estimar(d: dict) -> dict:
    """Tiempo [s] y memoria [MB] aproximados, y si cabe en la memoria libre."""
    e = tamano(d)
    t_total = _f(d, "tiempo_Ma", 1.0) * 1e6
    lluvia, veg = d.get("lluvia", "uniforme"), _f(d, "vegetacion", True, bool)
    plan = og.plan_multiescala(e["ny"], e["nx"])
    if plan:
        ny, nx = plan["ny"], plan["nx"]
        base = og.estimar_costo(plan["ny_base"], t_total, 1e4, lluvia, veg, plan["nx_base"])
        pasos_ref = max(3, math.ceil(_f(d, "refinamiento", 0.1) * t_total / 1e4))
        fino = ny * nx
        seg = base["segundos"] + 0.75e-6 * fino * 1.35 * pasos_ref * (1.15 if veg else 1) + 2.2e-6 * fino
        mem = max(base["memoria_mb"], fino * og.BYTES_CELDA_FINO / 1e6 + 1100 ** 2 * og.BYTES_CELDA_DIRECTO / 1e6)
        out = {"segundos": seg, "memoria_mb": mem, "pasos": base["pasos"],
               "multiescala": {**plan, "dx_base": e["dx"] * plan["factor"], "pasos_refinamiento": pasos_ref}}
    else:
        ny, nx = e["ny"], e["nx"]
        c = og.estimar_costo(ny, t_total, 1e4, lluvia, veg, nx)
        out = {"segundos": c["segundos"] + 1.5e-6 * ny * nx, "memoria_mb": ny * nx * og.BYTES_CELDA_DIRECTO / 1e6,
               "pasos": c["pasos"], "multiescala": None}
    libre, total = _memoria_libre_mb(), _memoria_total_mb()
    out.update(ny=ny, nx=nx, dx=e["dx"], L_km=nx * e["dx"] / 1000, L_km_y=ny * e["dx"] / 1000,
               memoria_libre_mb=libre if math.isfinite(libre) else None,
               memoria_total_mb=total if math.isfinite(total) else None,
               cabe=bool(out["memoria_mb"] < 0.7 * total))
    if out["cabe"] and out["memoria_mb"] > libre:
        out["aviso_memoria"] = (f"Necesita unos {out['memoria_mb'] / 1000:.1f} GB y ahora hay {libre / 1000:.1f} GB libres: "
                                "cierra otros programas o la simulación usará el disco y tardará más.")
    # relieve esperado frente al tamaño del terreno: avisa si saldrán acantilados
    t_ma = _f(d, "tiempo_Ma", 1.0)
    ref = e["terreno"]["altura"]
    tect = (_f(d, "U_rel", 0.0) + (max(_f(d, "falla_U_rel", 1.0), 0) if _f(d, "falla", False, bool) else 0)
            + (_f(d, "pliegue_U_rel", 0.6) if _f(d, "pliegue", False, bool) else 0)) * t_ma * ref
    relieve = (_f(d, "altura_m", 0.0) or _f(d, "altura_rel", 1.0) * ref) + tect
    Lc = min(nx, ny) * e["dx"]
    pend = relieve / (0.25 * Lc) * 100
    pend_ref = ref / (0.25 * Lc) * 100
    if pend > max(40, 2.2 * pend_ref):
        out["aviso_relieve"] = (f"Con estos valores el relieve puede llegar a unos {f'{relieve:,.0f}'.replace(',', '.')} m "
                                f"(pendientes medias de ~{pend:.0f} %): saldrán acantilados y casi no habrá trazados para vías. "
                                "Baja la altura o las tasas tectónicas, o acorta el tiempo.")
    if not out["cabe"]:
        out["aviso"] = (f"Necesita unos {out['memoria_mb'] / 1000:.1f} GB de memoria y el equipo tiene {total / 1000:.1f} GB. "
                        "Usa celdas más grandes o un dominio más pequeño.")
    return out


# ----------------------------------------------------------------------------
# Carpetas y estado
# ----------------------------------------------------------------------------
def carpeta(mid: str) -> str:
    if not mid or any(c in mid for c in "/\\.:") :
        raise ValueError("Identificador de mapa inválido.")
    return os.path.join(CARPETA, mid)


def _leer(ruta, defecto=None):
    try:
        with open(ruta, encoding="utf-8") as f:
            return _limpio(json.load(f))
    except (OSError, ValueError):
        return defecto


def _limpio(o):
    """Convierte NaN e infinitos en None (JSON válido para el navegador)."""
    if isinstance(o, dict):
        return {k: _limpio(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_limpio(v) for v in o]
    if isinstance(o, (float, np.floating)):
        v = float(o)
        return v if math.isfinite(v) else None
    return o


def _escribir(ruta, datos):
    tmp = f"{ruta}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_limpio(datos), f, ensure_ascii=False, default=_json_default)
    for _ in range(20):                  # en Windows otro proceso puede tener el archivo abierto un instante
        try:
            os.replace(tmp, ruta)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, ruta)


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        v = float(o)
        return v if math.isfinite(v) else None
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, np.bool_):
        return bool(o)
    return str(o)


def leer_estado(mid):
    return _leer(os.path.join(carpeta(mid), "estado.json"), {})


def escribir_estado(ruta_carpeta, **cambios):
    ruta = os.path.join(ruta_carpeta, "estado.json")
    est = _leer(ruta, {})
    est.update(cambios)
    _escribir(ruta, est)
    return est


def nombre_automatico(d, e):
    if d.get("continental"):                         # en un continente no hay islas: el nombre describe el relieve
        formas = {"domo": "Montaña", "isla_irregular": "Macizo irregular", "meseta": "Meseta", "cresta": "Cordillera",
                  "archipielago": "Cerros en arco", "plano": "Llanura"}
        f = formas.get(d.get("forma", "domo"), d.get("forma", "")) + " continental"
    else:
        formas = {"domo": "Isla en domo", "isla_irregular": "Isla irregular", "meseta": "Isla meseta",
                  "cresta": "Isla cordillera", "archipielago": "Archipiélago", "plano": "Costa llana"}
        f = formas.get(d.get("forma", "domo"), d.get("forma", ""))
    lx, ly = e["L_km"], e["L_km_y"]
    tam = f"{lx:g} km" if abs(lx - ly) < 1e-9 else f"{lx:g} × {ly:g} km"
    return f"{f}, {tam}".replace(".", ",")


def crear(d: dict) -> str:
    """Crea la carpeta del mapa y lo deja en cola. Devuelve su id."""
    est = estimar(d)
    if DEMO:
        if est["nx"] * est["ny"] > DEMO_MAX_CELDAS:
            raise ValueError(f"En la demostración los mapas nuevos pueden tener hasta {DEMO_MAX_CELDAS:,} celdas".replace(",", ".")
                             + " (por ejemplo, 10 × 10 km con celdas de 10 m). Este tendría "
                             + f"{est['nx'] * est['ny']:,}".replace(",", ".") + ".")
        ok, nec, libre = hay_espacio(est["nx"] * est["ny"], BYTES_MAPA_CELDA)
        if not ok:
            raise ValueError(f"El disco del servidor no tiene espacio para este mapa (necesita unos {nec:,.0f} MB y quedan "
                             f"{libre:,.0f} MB). Prueba uno más chico.".replace(",", "."))
        en_cola = sum(1 for m in listar() if m.get("estado") in ACTIVOS + ("en cola",))
        if en_cola >= DEMO_MAX_COLA:
            raise ValueError("En la demostración hay muchas simulaciones en cola. Espera a que terminen y vuelve a intentar.")
    os.makedirs(CARPETA, exist_ok=True)
    mid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    c = carpeta(mid)
    os.makedirs(c)
    nombre = (d.get("nombre") or "").strip() or nombre_automatico(d, est)
    _escribir(os.path.join(c, "parametros.json"), {**d, "nombre": nombre})
    _escribir(os.path.join(c, "estado.json"), {
        "id": mid, "nombre": nombre, "estado": "en cola", "progreso": 0.0, "etapa": "En cola",
        "creado": time.time(), "estimado_s": est["segundos"], "memoria_mb": est["memoria_mb"],
        "nx": est["nx"], "ny": est["ny"], "dx": est["dx"], "L_km": est["L_km"], "L_km_y": est["L_km_y"],
        "forma": d.get("forma"), "continental": bool(d.get("continental")), "semilla": d.get("semilla"),
        "multiescala": bool(est["multiescala"])})
    return mid


def _vivo(pid) -> bool:
    if not pid:
        return False
    try:
        import psutil
        if not psutil.pid_exists(int(pid)):
            return False
        p = psutil.Process(int(pid))
        return p.status() != psutil.STATUS_ZOMBIE and "python" in p.name().lower()
    except Exception:
        return False


def lanzar(mid):
    c = carpeta(mid)
    # La simulación debe seguir aunque el servidor se cierre o se reinicie. Al cerrar un programa, Windows (y quien
    # lo administre) suele cerrar también su árbol de procesos hijos. Por eso se lanza con un intermediario
    # (lanzador.py, sin el motor, tarda décimas de segundo): arranca la simulación ya desacoplada y termina enseguida;
    # la simulación queda sin padre vivo, fuera del árbol del servidor.
    import lanzador
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lanzador.py"), c],
                       cwd=RAIZ, capture_output=True, text=True, timeout=60, **lanzador.opciones(salir_del_job=False))
    try:
        pid = int(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError(f"No pude lanzar la simulación: {(r.stderr or r.stdout).strip()[-300:]}")
    escribir_estado(c, estado="iniciando", etapa="Iniciando", pid=pid, inicio=time.time())
    return pid


def listar() -> list[dict]:
    if not os.path.isdir(CARPETA):
        return []
    out = []
    for mid in sorted(os.listdir(CARPETA), reverse=True):
        c = os.path.join(CARPETA, mid)
        est = _leer(os.path.join(c, "estado.json"))
        if not est:
            continue
        est["id"] = mid
        if est.get("estado") == "listo":
            r = _leer(os.path.join(c, "resumen.json"), {})
            est["resumen"] = {k: r.get(k) for k in ("z_min", "z_max", "metricas", "agua", "cobertura")}
            est["miniatura"] = os.path.exists(os.path.join(c, "miniatura.png"))
        out.append(est)
    return out


def planificar():
    """Marca como interrumpidas las simulaciones cuyo proceso murió y lanza las que esperan en cola."""
    with _CANDADO_PLAN:
        _planificar()


def _planificar():
    mapas = listar()
    corriendo = 0
    for m in mapas:
        if m.get("estado") in ACTIVOS:
            if _vivo(m.get("pid")):
                corriendo += 1
            elif time.time() - (m.get("inicio") or 0) > 20:
                escribir_estado(carpeta(m["id"]), estado="interrumpido",
                                error="El proceso de la simulación se detuvo antes de terminar (¿se reinició el equipo?).")
    for m in sorted((m for m in mapas if m.get("estado") == "en cola"), key=lambda m: m.get("creado", 0)):
        if corriendo >= MAX_PARALELO:
            break
        lanzar(m["id"])
        corriendo += 1


def cancelar(mid):
    est = leer_estado(mid)
    if est.get("estado") in ACTIVOS and _vivo(est.get("pid")):
        import psutil
        try:
            psutil.Process(int(est["pid"])).kill()
        except Exception:
            pass
    if est.get("estado") not in FINALES:
        escribir_estado(carpeta(mid), estado="cancelado", etapa="Cancelado")


def sembrar_demo():
    """Si la carpeta de mapas está vacía y hay mapas de muestra en demo/mis_mapas, los copia (las partidas van
    comprimidas: partida.pkl.gz -> partida.pkl). Devuelve cuántos mapas copió."""
    import gzip
    if not os.path.isdir(DEMO_DATOS):
        return 0
    os.makedirs(CARPETA, exist_ok=True)
    if any(os.path.isdir(os.path.join(CARPETA, x)) for x in os.listdir(CARPETA)):
        return 0
    n = 0
    for mid in sorted(os.listdir(DEMO_DATOS)):
        src = os.path.join(DEMO_DATOS, mid)
        if not os.path.isdir(src):
            continue
        dst = os.path.join(CARPETA, mid)
        shutil.copytree(src, dst)
        for raiz, _, archivos in os.walk(dst):
            for a in archivos:
                if a == "partida.pkl.gz":
                    with gzip.open(os.path.join(raiz, a), "rb") as fi, open(os.path.join(raiz, "partida.pkl"), "wb") as fo:
                        shutil.copyfileobj(fi, fo, 1 << 20)
                    os.remove(os.path.join(raiz, a))
        n += 1
    return n


def borrar(mid):
    cancelar(mid)
    c = carpeta(mid)
    for _ in range(10):
        try:
            shutil.rmtree(c)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            time.sleep(0.3)
    shutil.rmtree(c, ignore_errors=True)


# ----------------------------------------------------------------------------
# Proceso que simula (corre aparte del servidor)
# ----------------------------------------------------------------------------
def _reducir(a, f):
    if f <= 1:
        return np.asarray(a, np.float32)
    ny, nx = a.shape
    a = np.pad(a, ((0, (-ny) % f), (0, (-nx) % f)), mode="edge")
    return a.reshape(a.shape[0] // f, f, a.shape[1] // f, f).mean(axis=(1, 3)).astype(np.float32)


def _miniatura(z, rios, area, dx, nivel, ruta, lado=360):
    from PIL import Image
    f = max(1, math.ceil(max(z.shape) / lado))
    zr = _reducir(z, f).astype(np.float64)
    sombra = og.sombreado(zr, dx * f, nivel, zmax=max(float(zr.max()), nivel + 1))
    if rios is not None and rios.any():
        ny, nx = rios.shape
        rr = np.pad(rios, ((0, (-ny) % f), (0, (-nx) % f)))
        rr = rr.reshape(rr.shape[0] // f, f, rr.shape[1] // f, f).any(axis=(1, 3))
        ar = np.pad(np.where(rios, area, 0), ((0, (-ny) % f), (0, (-nx) % f)))
        ar = ar.reshape(ar.shape[0] // f, f, ar.shape[1] // f, f).max(axis=(1, 3))
        grande = rr & (ar >= np.percentile(ar[rr], 70))
        sombra = np.where(grande[..., None], np.array([0.08, 0.30, 0.75]) * 0.8 + sombra * 0.2, sombra)
    Image.fromarray((np.flipud(np.clip(sombra, 0, 1)) * 255).astype(np.uint8)).save(ruta, "PNG")


def generar(c: str):
    """Simula, analiza y guarda el mapa de la carpeta c. Escribe el avance en estado.json."""
    d = _leer(os.path.join(c, "parametros.json"), {})
    t0 = time.time()
    escribir_estado(c, estado="simulando", progreso=0.0, etapa="Preparando el terreno", pid=os.getpid(), inicio=t0)
    ultimo = [0.0]

    def avance(x, texto=None):
        ahora = time.time()
        if ahora - ultimo[0] >= 1.0 or x >= 1:
            ultimo[0] = ahora
            escribir_estado(c, progreso=round(0.84 * x, 4), etapa=texto or "Simulando")

    try:
        k = construir(d)
        p = k["params"]
        if k["plan"]:
            res = og.simular_multiescala(k["terreno"], p, k["plan"]["factor"], refinamiento=k["refinamiento"],
                                         progreso=avance)
        else:
            z0 = og.terreno_inicial(**k["terreno"])
            res = og.simular(z0, p, n_capturas=11, verbose=False,
                             progreso=lambda a, b: avance(a / b, "Simulando la evolución del paisaje"))
        p = res.params
        escribir_estado(c, estado="analizando", progreso=0.85, etapa="Analizando la red de drenaje")
        ap = og.aporte_rios_paso(res.z.shape, p)                 # el agua de los ríos de paso
        an = og.analizar(res.z, p.dx, res.precipitacion, p.nivel_mar, aporte_Q=ap)
        escribir_estado(c, progreso=0.89, etapa="Agua: cauces, lagos, acuífero y creciente de diseño")
        hid = og.hidrologia(res.z, p.dx, res.precipitacion, p.nivel_mar, p.continental, res.cobertura, res.litologia,
                            periodo_retorno=_f(d, "periodo_retorno", 100.0), duracion_h=_f(d, "duracion_h", 6.0),
                            estacionalidad=p.estacionalidad, aporte_Q=ap)
        escribir_estado(c, estado="guardando", progreso=0.93, etapa="Guardando el GeoTIFF y los GeoJSON")
        guardar(c, res, an, hid, d, k)
        escribir_estado(c, estado="listo", progreso=1.0, etapa="Listo", fin=time.time(),
                        segundos=round(time.time() - t0, 1), pid=None)
    except MemoryError:
        escribir_estado(c, estado="error", pid=None,
                        error="Se acabó la memoria. Usa celdas más grandes, un dominio más pequeño o cierra otras simulaciones.")
    except Exception as ex:  # noqa: BLE001
        escribir_estado(c, estado="error", pid=None, error=f"{type(ex).__name__}: {ex}", traza=traceback.format_exc())


def guardar(c, res, an, hid, d, k):
    p = res.params
    ny, nx = res.z.shape
    meta = {kk: v for kk, v in og.asdict(p).items() if not isinstance(v, np.ndarray)}
    capas = og.capas_exportables(res, an)
    for nombre in CAPAS_AGUA:
        capas[nombre] = hid[nombre]
    og.exportar_geotiff(capas, c, p.dx, prefijo="mapa", multibanda=True, metadatos={**meta, "formulario": d})
    del capas
    og.exportar_rios_geojson(an, os.path.join(c, "rios.geojson"), hidro=hid)
    et = hid["etiquetas_lagos"]
    if et.max() > 0:
        prof = hid["lago_prof"]
        idx = np.arange(1, et.max() + 1)
        from scipy import ndimage
        area = ndimage.sum(np.ones_like(prof), et, idx) * p.dx * p.dx / 1e6
        pmax = ndimage.maximum(prof, et, idx)
        vol = ndimage.sum(prof, et, idx) * p.dx * p.dx / 1e6
        og.exportar_poligonos_geojson(et, p.dx, os.path.join(c, "lagos.geojson"),
                                      lambda q: {"area_km2": round(float(area[q - 1]), 4),
                                                 "prof_max_m": round(float(pmax[q - 1]), 2),
                                                 "volumen_hm3": round(float(vol[q - 1]), 4)})
    inund = (hid["inundacion_m"] > 0.05).astype(np.int32)
    if inund.any():
        og.exportar_poligonos_geojson(inund, p.dx, os.path.join(c, "inundacion.geojson"),
                                      lambda q: {"periodo_retorno_anios": hid["resumen"]["periodo_retorno_anios"]})
    # historia reducida para la barra de evolución
    f = max(1, math.ceil(max(res.historia.shape[1:]) / 1400))
    hist = np.stack([_reducir(h, f) for h in res.historia])
    np.savez_compressed(os.path.join(c, "historia.npz"), historia=hist, tiempos=np.asarray(res.tiempos, float))
    nivel = float(res.z.min()) - 0.01 if p.continental else p.nivel_mar
    _miniatura(res.z, an["capas"]["rios"], an["capas"]["area"], p.dx, nivel, os.path.join(c, "miniatura.png"))
    tierra = res.z > p.nivel_mar
    cob = {}
    if res.cobertura is not None and tierra.any():
        cob = {og.COBERTURAS[q]: round(100 * float(np.mean(res.cobertura[tierra] == q)), 1) for q in range(1, 7)}
    met = {kk: v for kk, v in an["metricas"].items() if kk != "segmentos_por_orden"}
    serie = {kk: np.asarray(v).tolist() for kk, v in res.serie.items()}
    _escribir(os.path.join(c, "resumen.json"), {
        "nx": nx, "ny": ny, "dx": p.dx, "L_km": nx * p.dx / 1000, "L_km_y": ny * p.dx / 1000,
        "continental": p.continental, "nivel_mar": p.nivel_mar, "z_min": float(res.z.min()), "z_max": float(res.z.max()),
        "tiempo_Ma": p.tiempo_total / 1e6, "tiempos": np.asarray(res.tiempos, float).tolist(),
        "metricas": met, "cobertura": cob, "agua": hid["resumen"], "serie": serie,
        "multiescala": res.info.get("multiescala"), "segundos_simulacion": res.segundos})


if __name__ == "__main__":
    generar(sys.argv[1])
