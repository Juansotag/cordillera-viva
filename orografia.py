"""
orografia.py
============
Motor sencillo de evolución de paisaje (Landscape Evolution Model) para generar
orografías sintéticas con redes hidrográficas fractales.

Modelo físico (por celda de una malla N x N, espaciado dx):

    dz/dt = U  -  K (P·A)^m S^n  +  D ∇²z

    U   : levantamiento tectónico [m/año]            (0 = solo erosión)
    K   : erodibilidad del suelo (densidad/resistencia constante)
    P   : precipitación uniforme [m/año]  ->  caudal Q = P·A
    A   : área de drenaje aguas arriba [m²]
    S   : pendiente hacia la celda receptora (D8, máxima pendiente)
    m,n : exponentes de la ley de potencia de corriente (stream power)
    D   : difusividad de laderas [m²/año] (reptación / deslizamientos suaves)

Condiciones de frontera: en una isla los bordes del dominio son un "sifón" (nivel
base fijo = nivel del mar). Toda celda con z <= nivel del mar se trata como océano:
recibe agua y sedimento pero no se erosiona. En un mapa continental el borde es
abierto (borde_abierto): el agua sale por él, pero su cota sigue la pendiente que
trae el terreno de adentro, así sube con la tectónica como el resto y no queda un
despeñadero alrededor del mapa.

Numérica: esquema implícito O(N) de Braun & Willett (2013) para la erosión
fluvial (incondicionalmente estable), relleno de depresiones Priority-Flood
(Barnes et al. 2014) para enrutar el agua, difusión explícita con sub-pasos.
"""
from __future__ import annotations

import csv
import heapq
import json
import math
import os
import time
from dataclasses import asdict, dataclass, field, replace

import numba as nb
import numpy as np

# ----------------------------------------------------------------------------
# Vecindad D8
# ----------------------------------------------------------------------------
_DI = np.array([-1, -1, -1, 0, 0, 1, 1, 1], dtype=np.int64)
_DJ = np.array([-1, 0, 1, -1, 1, -1, 0, 1], dtype=np.int64)
_DL = np.array([math.sqrt(2), 1.0, math.sqrt(2), 1.0, 1.0, math.sqrt(2), 1.0, math.sqrt(2)])


# ----------------------------------------------------------------------------
# Núcleos numéricos (numba)
# ----------------------------------------------------------------------------
@nb.njit(cache=True)
def _priority_flood(z, base, eps):
    """Rellena depresiones: devuelve una superficie por la que todo drena a 'base'."""
    ny, nx = z.shape
    zf = z.copy()
    visto = np.zeros((ny, nx), dtype=np.bool_)
    heap = [(0.0, np.int64(0))]
    heap.pop()
    for i in range(ny):
        for j in range(nx):
            if base[i, j]:
                visto[i, j] = True
                heapq.heappush(heap, (zf[i, j], np.int64(i * nx + j)))
    while len(heap) > 0:
        zc, k = heapq.heappop(heap)
        i = k // nx
        j = k - i * nx
        for d in range(8):
            ii = i + _DI[d]
            jj = j + _DJ[d]
            if ii < 0 or ii >= ny or jj < 0 or jj >= nx:
                continue
            if visto[ii, jj]:
                continue
            visto[ii, jj] = True
            if zf[ii, jj] < zc + eps:
                zf[ii, jj] = zc + eps
            heapq.heappush(heap, (zf[ii, jj], np.int64(ii * nx + jj)))
    return zf


@nb.njit(cache=True)
def _receptores(zf, base, dx):
    """Receptor D8 (máxima pendiente) y distancia al receptor, en índices planos."""
    ny, nx = zf.shape
    n = ny * nx
    rec = np.arange(n)
    dist = np.full(n, dx)
    for i in range(ny):
        for j in range(nx):
            if base[i, j]:
                continue
            k = i * nx + j
            mejor = 0.0
            bk = k
            bd = dx
            for d in range(8):
                ii = i + _DI[d]
                jj = j + _DJ[d]
                if ii < 0 or ii >= ny or jj < 0 or jj >= nx:
                    continue
                L = dx * _DL[d]
                s = (zf[i, j] - zf[ii, jj]) / L
                if s > mejor:
                    mejor = s
                    bk = ii * nx + jj
                    bd = L
            rec[k] = bk
            dist[k] = bd
    return rec, dist


@nb.njit(cache=True)
def _acumular(stack, rec, peso):
    """Acumula 'peso' aguas abajo (de las cabeceras hacia la salida)."""
    a = peso.copy()
    for idx in range(stack.size - 1, -1, -1):
        k = stack[idx]
        r = rec[k]
        if r != k:
            a[r] += a[k]
    return a


@nb.njit(cache=True)
def _erosion_fluvial(zf, stack, rec, dist, Q, K, m, n, dt, nivel_mar):
    """Paso implícito de Braun & Willett (2013). Modifica zf (plano) in situ.
    Los ríos no excavan por debajo del nivel del mar (su nivel base)."""
    for idx in range(stack.size):
        k = stack[idx]
        r = rec[k]
        if r == k:
            continue
        zo = zf[k]
        if zo <= nivel_mar:
            continue
        zr = max(zf[r], nivel_mar)
        if zo <= zr:
            continue
        f = K[k] * dt * Q[k] ** m / dist[k] ** n
        if n == 1.0:
            zn = (zo + f * zr) / (1.0 + f)
        else:
            # Newton sobre g(x) = x - zo + f (x - zr)^n
            x = zo
            for _ in range(50):
                h = x - zr
                g = x - zo + f * h ** n
                dg = 1.0 + n * f * h ** (n - 1.0)
                xn = x - g / dg
                if xn <= zr:
                    xn = 0.5 * (x + zr)
                if abs(xn - x) < 1e-9:
                    x = xn
                    break
                x = xn
            zn = x
        zf[k] = zn


@nb.njit(cache=True)
def _sedimentos(z, zf, z_pre, erosion, stack, rec, dist, A, G, dx, nx, nivel_mar, h_delta, L_mar, dep_paso, entra, qs_entra):
    """
    Balance de sedimento (de las cabeceras hacia la salida). Modifica z (plano) in situ.

    Cada celda recibe el sedimento de aguas arriba más lo que ella misma erosionó, y:
      - en tierra (cauce/ladera): deposita una fracción G·dx²/A del flujo (modelo ξ–q,
        Davy & Lague 2009) -> llanuras aluviales, conos;
      - en un lago (depresión cuyo rebose está sobre el nivel del mar): lo rellena hasta su
        rebose. Las fosas del fondo marino conectadas al mar no se rellenan de golpe;
      - en el mar: el penacho de sedimento se reparte en abanico hacia todas las celdas
        más profundas (flujo multidireccional) y en cada celda se asienta una fracción
        dx/L_mar, sin superar h_delta metros sobre el nivel del mar -> deltas.
    Lo que no se deposita sigue aguas abajo. Devuelve el volumen que sale del dominio [m³].
    entra[r] acumula el volumen que pasa de una celda fuera de un lago a la celda r dentro de él (las bocas).
    """
    n = stack.size
    ny = n // nx
    ac = dx * dx
    qs = qs_entra.copy()                     # sedimento que entra desde afuera del mapa (ríos de paso) [m³]
    perdido = 0.0
    lam = min(1.0, dx / L_mar) if L_mar > 0 else 1.0
    pesos = np.zeros(8)
    for idx in range(n - 1, -1, -1):
        k = stack[idx]
        if erosion[k] > 0.0:
            qs[k] += erosion[k] * ac
        v = qs[k]
        if v <= 0.0:
            continue
        r = rec[k]
        if r == k:
            perdido += v
            continue
        zk = z[k]
        # 1) depresiones (lagos en tierra o fosas en el fondo marino): se rellenan primero
        if zf[k] > z_pre[k] + 1e-6 and zf[k] > zk and zf[k] > nivel_mar:
            dep = min(v, (zf[k] - zk) * ac)
            zk += dep / ac
            v -= dep
            dep_paso[k] += dep / ac
        marino = zk <= nivel_mar and zf[k] <= nivel_mar
        # 2) depósito fluvial o marino
        if v > 0.0:
            if marino:
                dep = min(v * lam, max(nivel_mar + h_delta - zk, 0.0) * ac)
            elif zf[k] <= z_pre[k] + 1e-6:
                dep = min(v, G * v * ac / A[k])
            else:
                dep = 0.0
            if dep > 0.0:
                zk += dep / ac
                v -= dep
                dep_paso[k] += dep / ac
        z[k] = zk
        if v <= 0.0:
            continue
        # 3) reparto aguas abajo: D8 en tierra, multidireccional (abanico) en el mar
        if marino:
            i = k // nx
            j = k - i * nx
            tot = 0.0
            for d in range(8):
                pesos[d] = 0.0
                ii = i + _DI[d]
                jj = j + _DJ[d]
                if ii < 0 or ii >= ny or jj < 0 or jj >= nx:
                    continue
                dz = zf[k] - zf[ii * nx + jj]
                if dz > 0.0:
                    pesos[d] = dz / _DL[d]
                    tot += pesos[d]
            if tot > 0.0:
                for d in range(8):
                    if pesos[d] > 0.0:
                        qs[(i + _DI[d]) * nx + (j + _DJ[d])] += v * pesos[d] / tot
                continue
        if zf[r] > z_pre[r] + 1e-6 and zf[r] > nivel_mar and not (zf[k] > z_pre[k] + 1e-6 and zf[k] > nivel_mar):
            entra[r] += v
        qs[r] += v
    return perdido


# fracción gruesa (arena y grava) del sedimento que entra a un lago: se queda en un delta en la boca del río; el resto,
# fino (limo y arcilla), se asienta parejo en todo el fondo
FRACCION_DELTA_LAGO = 0.5
PROF_DELTA_LAGO = 0.4        # el techo del delta queda esta profundidad bajo el nivel del lago [m]


def _sedimentar_lagos(z, dep, zf, z_pre, nivel_mar, ny, nx, entra=None):
    """Reparte el sedimento que cayó en cada lago este paso, conservando su volumen (lo que rebosó ya siguió aguas
    abajo). Modifica z y dep (planos) in situ.

    _sedimentos lo deja celda por celda siguiendo las direcciones D8 del lago relleno, que en lo plano son líneas
    rectas a 0°, 45° y 90°: eso dibujaba surcos y lomos rectos en el fondo. Aquí se reparte como en un lago real:
      - delta: la fracción gruesa del aporte de cada boca importante se deposita alrededor de la boca, de cerca a
        lejos (por distancia, con un poco de irregularidad en el frente), hasta PROF_DELTA_LAGO bajo el nivel del
        agua. El delta crece como un abanico que avanza hacia el lago;
      - fondo: el resto se asienta parejo desde lo más hondo hasta el nivel de rebose (llanura lacustre).
    La erosión fluvial sigue actuando dentro del lago (probado: quitarla deja hoyos someros del terreno inicial sin
    atravesar y la red de drenaje no se integra); los surcos que excava se rellenan primero, por ser lo más hondo."""
    from scipy.ndimage import label
    lago = (zf > z_pre + 1e-6) & (zf > nivel_mar)
    if not lago.any():
        return
    et, n = label(lago.reshape(ny, nx), structure=np.ones((3, 3), bool))
    et = et.ravel()
    k = np.nonzero(et)[0]
    e = et[k]
    lecho0 = z[k] - dep[k]                               # fondo antes del depósito de este paso
    tope = np.maximum(zf[k], lecho0)                     # nivel de rebose
    vol = np.bincount(e, weights=dep[k], minlength=n + 1)
    if not (vol > 0).any():
        return
    lecho = lecho0.copy()
    fino = vol.copy()
    # ---- deltas en las bocas
    if entra is not None and FRACCION_DELTA_LAGO > 0:
        ent = entra[k]
        orden = np.argsort(e, kind="stable")             # celdas agrupadas por lago
        cortes = np.searchsorted(e[orden], np.arange(1, n + 2))
        ii, jj = k // nx, k % nx
        for lg in np.nonzero(vol > 0)[0]:
            if lg == 0:
                continue
            sel = orden[cortes[lg - 1]:cortes[lg]]
            el = ent[sel]
            tot = el.sum()
            if tot <= 0 or sel.size < 4:
                continue
            # bocas importantes: las que traen al menos el 5 % del aporte del lago (máximo 8)
            bocas = sel[np.argsort(-el)[:8]]
            bocas = bocas[ent[bocas] >= 0.05 * tot]
            if bocas.size == 0:
                continue
            v_grueso = FRACCION_DELTA_LAGO * vol[lg] * ent[bocas].sum() / tot
            techo = tope[sel] - PROF_DELTA_LAGO
            for b in bocas:
                vb = v_grueso * ent[b] / ent[bocas].sum()
                # de cerca a lejos desde la boca; el ruido fijo por celda (±0,4 celdas) hace lóbulos en el frente
                ruido = (np.sin(ii[sel] * 12.9898 + jj[sel] * 78.233) * 43758.5453) % 1.0
                d = np.hypot(ii[sel] - ii[b], jj[sel] - jj[b]) + 0.8 * (ruido - 0.5)
                o = np.argsort(d, kind="stable")
                cabe = np.maximum(techo[o] - lecho[sel[o]], 0.0)
                acum = np.cumsum(cabe)
                m = int(np.searchsorted(acum, vb))
                pone = cabe.copy()
                if m < pone.size:
                    pone[m] = vb - (acum[m - 1] if m > 0 else 0.0)
                    pone[m + 1:] = 0.0
                lecho[sel[o]] += pone
                fino[lg] -= pone.sum()
        fino = np.maximum(fino, 0.0)
    # ---- el resto, parejo desde lo más hondo hasta el rebose
    nuevo = np.zeros_like(lecho)
    if (fino > 0).any():
        lo = np.full(n + 1, np.inf); np.minimum.at(lo, e, lecho)
        hi = np.full(n + 1, -np.inf); np.maximum.at(hi, e, tope)
        lo[~np.isfinite(lo)] = 0.0; hi[~np.isfinite(hi)] = 0.0
        hueco = np.maximum(tope - lecho, 0.0)
        for _ in range(48):                              # bisección del nivel de relleno de todos los lagos a la vez
            h = 0.5 * (lo + hi)
            v = np.bincount(e, weights=np.clip(h[e] - lecho, 0.0, hueco), minlength=n + 1)
            mayor = v > fino
            hi = np.where(mayor, h, hi)
            lo = np.where(mayor, lo, h)
        h = 0.5 * (lo + hi)
        nuevo = np.clip(h[e] - lecho, 0.0, hueco)
        v = np.bincount(e, weights=nuevo, minlength=n + 1)   # corrige el error de la bisección: volumen exacto
        nuevo *= np.where(v > 0, fino / np.maximum(v, 1e-12), 0.0)[e]
    z[k] = lecho + nuevo
    dep[k] = z[k] - lecho0


@nb.njit(cache=True)
def _thomas(a, b, c, d, n, x):
    """Resuelve un sistema tridiagonal (a: sub, b: diag, c: super) de tamaño n."""
    cp = np.empty(n)
    dp = np.empty(n)
    cp[0] = c[0] / b[0]
    dp[0] = d[0] / b[0]
    for k in range(1, n):
        m = b[k] - a[k] * cp[k - 1]
        cp[k] = c[k] / m
        dp[k] = (d[k] - a[k] * dp[k - 1]) / m
    x[n - 1] = dp[n - 1]
    for k in range(n - 2, -1, -1):
        x[k] = dp[k] - cp[k] * x[k + 1]


@nb.njit(cache=True)
def _difusion_implicita(z, fijo, Dcel, mar, D_mar, dt, dx):
    """
    Difusión implícita (Euler hacia atrás, por direcciones alternadas x luego y).
    Incondicionalmente estable y sin oscilaciones: sirve para celdas de pocos metros
    con pasos de miles de años. Conserva masa (forma de flujos). In situ.

    Dcel : difusividad de laderas por celda [m²/año] (puede variar, p. ej. por vegetación)
    En una cara entre dos celdas de mar se usa D_mar; en las demás, la media de Dcel.
    Las celdas 'fijo' (bordes) no cambian.
    """
    ny, nx = z.shape
    r = dt / (dx * dx)
    n = max(ny, nx)
    a = np.empty(n)
    b = np.empty(n)
    c = np.empty(n)
    d = np.empty(n)
    x = np.empty(n)
    for i in range(ny):                          # barrido en x
        for j in range(nx):
            if fijo[i, j] or j == 0 or j == nx - 1:
                a[j] = 0.0
                b[j] = 1.0
                c[j] = 0.0
            else:
                cw = D_mar if (mar[i, j] and mar[i, j - 1]) else 0.5 * (Dcel[i, j] + Dcel[i, j - 1])
                ce = D_mar if (mar[i, j] and mar[i, j + 1]) else 0.5 * (Dcel[i, j] + Dcel[i, j + 1])
                a[j] = -r * cw
                c[j] = -r * ce
                b[j] = 1.0 + r * (cw + ce)
            d[j] = z[i, j]
        _thomas(a, b, c, d, nx, x)
        for j in range(nx):
            z[i, j] = x[j]
    for j in range(nx):                          # barrido en y
        for i in range(ny):
            if fijo[i, j] or i == 0 or i == ny - 1:
                a[i] = 0.0
                b[i] = 1.0
                c[i] = 0.0
            else:
                cs = D_mar if (mar[i, j] and mar[i - 1, j]) else 0.5 * (Dcel[i, j] + Dcel[i - 1, j])
                cn = D_mar if (mar[i, j] and mar[i + 1, j]) else 0.5 * (Dcel[i, j] + Dcel[i + 1, j])
                a[i] = -r * cs
                c[i] = -r * cn
                b[i] = 1.0 + r * (cs + cn)
            d[i] = z[i, j]
        _thomas(a, b, c, d, ny, x)
        for i in range(ny):
            z[i, j] = x[i]


@nb.njit(cache=True)
def _strahler(stack, rec, canal):
    n = stack.size
    orden = np.zeros(n, dtype=np.int64)
    maxo = np.zeros(n, dtype=np.int64)
    cnt = np.zeros(n, dtype=np.int64)
    for idx in range(n - 1, -1, -1):
        k = stack[idx]
        if not canal[k]:
            continue
        if maxo[k] == 0:
            o = 1
        elif cnt[k] >= 2:
            o = maxo[k] + 1
        else:
            o = maxo[k]
        orden[k] = o
        r = rec[k]
        if r != k and canal[r]:
            if o > maxo[r]:
                maxo[r] = o
                cnt[r] = 1
            elif o == maxo[r]:
                cnt[r] += 1
    return orden


@nb.njit(cache=True)
def _longitud_flujo(stack, rec, dist):
    """Longitud del cauce más largo aguas arriba de cada celda (ley de Hack)."""
    n = stack.size
    L = np.zeros(n)
    for idx in range(n - 1, -1, -1):
        k = stack[idx]
        r = rec[k]
        if r != k:
            v = L[k] + dist[k]
            if v > L[r]:
                L[r] = v
    return L


@nb.njit(cache=True)
def _z_drenaje(stack, rec, z, canal):
    """Cota del cauce al que drena cada celda (para HAND)."""
    n = stack.size
    zd = np.zeros(n)
    for idx in range(n):
        k = stack[idx]
        r = rec[k]
        if canal[k] or r == k:
            zd[k] = z[k]
        else:
            zd[k] = zd[r]
    return zd


# ----------------------------------------------------------------------------
# Terreno inicial
# ----------------------------------------------------------------------------
def ruido_fractal(N: int, beta: float = 2.5, semilla=None, nx: int | None = None,
                  corte: float | None = None) -> np.ndarray:
    """Ruido 1/f^beta por síntesis espectral (beta alto = más suave). Media 0, std 1.
    Malla N x N, o N filas x nx columnas. corte (ciclos/celda) elimina las escalas más
    grandes que 1/corte celdas (ruido 'de detalle')."""
    ny, nx = N, (nx or N)
    rng = np.random.default_rng(semilla)
    k = np.sqrt(np.fft.fftfreq(ny)[:, None] ** 2 + np.fft.rfftfreq(nx)[None, :] ** 2)
    k[0, 0] = np.inf
    filtro = k ** (-beta / 2)
    if corte:
        filtro = filtro * (1 - np.exp(-(k / corte) ** 2))
    del k
    campo = np.fft.irfft2(np.fft.rfft2(rng.standard_normal((ny, nx))) * filtro, s=(ny, nx))
    campo -= campo.mean()
    return campo / max(float(campo.std()), 1e-12)


def curva_fractal(n: int, beta: float = 2.6, semilla=None) -> np.ndarray:
    """Perfil 1D 1/f^beta (no periódico) de n puntos, media 0 y desviación 1. Sirve para
    trazas de fallas, ejes de pliegues y crestas: curvas irregulares, no senos."""
    rng = np.random.default_rng(semilla)
    m = 2 * n
    f = np.fft.rfftfreq(m)
    f[0] = np.inf
    c = np.fft.irfft(np.fft.rfft(rng.standard_normal(m)) * f ** (-beta / 2), n=m)[n // 2:n // 2 + n]
    c -= c.mean()
    return c / max(float(c.std()), 1e-12)


FORMAS = ("domo", "isla_irregular", "meseta", "cresta", "archipielago", "plano")

# ----------------------------------------------------------------------------
# Ríos de paso: un tramo de un río grande cuya cuenca queda fuera del mapa
# ----------------------------------------------------------------------------
BORDES = ("norte", "sur", "este", "oeste")
# sedimento que trae por cada m³ de agua (concentración media en volumen): bajo, río de aguas claras y encajonado;
# alto, río de llanura con playones (el Magdalena lleva ~2-3·10⁻⁴)
CONC_SEDIMENTO = {"bajo": 2e-5, "medio": 1e-4, "alto": 3e-4}


def geometria_rio(Q_m3s: float) -> dict:
    """Ancho y profundidad de un cauce con caudal medio Q (las mismas relaciones de la hidrología) y la pendiente
    típica del valle de un río de ese tamaño (los ríos grandes son casi planos)."""
    Q = max(float(Q_m3s), 0.01)
    return {"ancho_m": 5.0 * Q ** 0.5, "prof_m": 0.3 * Q ** 0.4,
            "pendiente": float(np.clip(0.003 * (Q / 50.0) ** -0.35, 2e-4, 4e-3))}


def _punto_borde(borde, pos, ny, nx, adentro=1):
    """Celda (fila, columna) junto al borde dado, a la fracción pos de su largo. Fila 0 = sur."""
    pos = float(np.clip(pos, 0.03, 0.97))
    if borde == "norte":
        return ny - 1 - adentro, int(round(pos * (nx - 1)))
    if borde == "sur":
        return adentro, int(round(pos * (nx - 1)))
    if borde == "este":
        return int(round(pos * (ny - 1))), nx - 1 - adentro
    return int(round(pos * (ny - 1))), adentro                       # oeste


def _salida_rio(r, k, p):
    """Fracción del borde de salida por donde sale el río k (enfrente de la entrada, corrida un poco al azar)."""
    borde_e, pos_e, borde_s = r[0], float(r[1]), r[2]
    rng = np.random.default_rng((int(p.falla_semilla) * 7919 + k * 104729) % (2 ** 32))
    opuesto = {"norte": "sur", "sur": "norte", "este": "oeste", "oeste": "este"}
    base = pos_e if opuesto.get(borde_e) == borde_s else 0.5
    return float(np.clip(base + rng.uniform(-0.2, 0.2), 0.15, 0.85))


def rios_de_paso(shape, p) -> list:
    """Entradas de los ríos de paso: [{k (índice plano), i, j, Q_anual [m³/año], Qs_anual [m³/año], Q_m3s, ...}].
    La entrada es la primera celda adentro del borde (las del borde son salidas del agua)."""
    if not getattr(p, "continental", False) or not getattr(p, "rios_paso", ()):
        return []
    ny, nx = shape
    out = []
    for k, r in enumerate(p.rios_paso):
        borde, pos, sale, Q, sed = r[0], float(r[1]), r[2], float(r[3]), r[4] if len(r) > 4 else "medio"
        i, j = _punto_borde(borde, pos, ny, nx, 1)
        Qa = Q * _SEG_ANIO
        out.append({"k": i * nx + j, "i": i, "j": j, "Q_m3s": Q, "Q_anual": Qa,
                    "Qs_anual": Qa * CONC_SEDIMENTO.get(sed, 1e-4), "borde": borde, "sale": sale,
                    "pos_sale": _salida_rio(r, k, p), **geometria_rio(Q)})
    return out


def _aporte_entradas(ent, n):
    ap = np.zeros(n)
    for e in ent:
        ap[e["k"]] += e["Q_anual"]
    return ap


def aporte_rios_paso(shape, p):
    """Caudal que entra por los ríos de paso [m³/año] por celda (plano), o None si no hay."""
    ent = rios_de_paso(shape, p)
    if not ent:
        return None
    ap = np.zeros(shape[0] * shape[1])
    for e in ent:
        ap[e["k"]] += e["Q_anual"]
    return ap


def valle_rios_paso(z, p):
    """Terreno inicial con el valle regional de cada río de paso: una curva suave e irregular de la entrada a la salida
    cuyo fondo baja con la pendiente típica de un río de ese tamaño y queda bajo el terreno de alrededor; sus laderas
    se funden con el relieve. El río no queda trazado: la erosión, con todo el caudal que trae, decide su cauce y su
    llanura dentro de ese valle (así un río grande cruza el mapa en vez de salir por el borde más cercano)."""
    ny, nx = z.shape
    dx = p.dx
    z = z.copy()
    yy, xx = np.mgrid[0:ny, 0:nx]
    for k, e in enumerate(rios_de_paso((ny, nx), p)):
        (ie, je) = _punto_borde(e["borde"], p.rios_paso[k][1], ny, nx, 0)
        (is_, js) = _punto_borde(e["sale"], e["pos_sale"], ny, nx, 0)
        L = math.hypot(is_ - ie, js - je) * dx
        n = max(64, int(L / dx * 2))
        t = np.linspace(0, 1, n)
        # eje: recta de la entrada a la salida con un desvío lateral fractal (nulo en los extremos)
        c = curva_fractal(n, beta=2.8, semilla=(int(p.falla_semilla) + 31 * k) % (2 ** 32))
        desvio = 0.12 * L / dx * c * np.sin(np.pi * t)
        ux, uy = (js - je) * dx / max(L, 1e-9), (is_ - ie) * dx / max(L, 1e-9)
        pi_ = ie + (is_ - ie) * t + desvio * ux
        pj_ = je + (js - je) * t - desvio * uy
        pi_, pj_ = np.clip(pi_, 0, ny - 1), np.clip(pj_, 0, nx - 1)
        # distancia de cada celda al eje y fracción del recorrido (t) de su punto más cercano
        from scipy.spatial import cKDTree
        arbol = cKDTree(np.c_[pi_, pj_])
        d, q = arbol.query(np.c_[yy.ravel(), xx.ravel()])
        d = d.reshape(ny, nx) * dx
        tq = t[q].reshape(ny, nx)
        # fondo: arranca bajo el terreno de la salida y sube hacia la entrada con la pendiente del valle
        zs = float(np.min(z[max(0, is_ - 2):is_ + 3, max(0, js - 2):js + 3]))
        z_bajo = min(float(np.percentile(z, 3)), zs)
        fondo = z_bajo + e["pendiente"] * L * (1.0 - tq)
        semi_fondo = max(3.0 * e["ancho_m"], 4.0 * dx)                 # fondo del valle (llanura aluvial)
        transicion = max(10.0 * e["ancho_m"], 0.12 * max(ny, nx) * dx)  # laderas que se funden con el relieve
        # la llanura no es un plano: lleva un surco que serpentea (el cauce que el río ya traía), con la geometría de los
        # meandros de un río de ese ancho: longitud de onda ~11 anchos y amplitud ~2,5 anchos, irregulares. El surco
        # baja siempre aguas abajo (sigue la pendiente del valle), así que no forma charcos; el resto del piso queda
        # liso. Sobre un plano inclinado el cauce corría en tramos rectos, y el agua y los humedales quedaban con bordes
        # rectos a un solo lado del río. El surco se apaga cerca de la entrada y la salida (el agua llega por el eje)
        Wm = e["ancho_m"]
        rng_m = (int(p.falla_semilla) * 13 + 977 * k) % (2 ** 32)
        s_m = t * L                                                    # distancia a lo largo del eje [m]
        lam = 11.0 * Wm * (1.0 + 0.25 * curva_fractal(n, beta=2.2, semilla=rng_m + 1))
        fase = 2 * np.pi * np.cumsum(np.r_[0.0, np.diff(s_m)] / lam) + 2 * np.pi * (rng_m % 1000) / 1000.0
        amp = 2.5 * Wm * np.clip(1.0 + 0.3 * curva_fractal(n, beta=2.2, semilla=rng_m + 2), 0.4, 1.6)
        semi_surco = max(1.5 * Wm, 3.0 * dx)
        amp = np.minimum(amp, max(semi_fondo - semi_surco, 0.0))        # el surco no se sale del fondo del valle
        fin_m = np.clip(np.minimum(s_m, L - s_m) / max(6.0 * Wm, 30.0 * dx), 0.0, 1.0)
        off = amp * np.sin(fase) * fin_m * fin_m * (3 - 2 * fin_m) / dx      # desvío lateral [celdas]
        ti, tj = np.gradient(pi_), np.gradient(pj_)
        nrm = np.hypot(ti, tj) + 1e-12
        mi, mj = pi_ + off * (-tj / nrm), pj_ + off * (ti / nrm)
        mi, mj = np.clip(mi, 0, ny - 1), np.clip(mj, 0, nx - 1)
        dm = cKDTree(np.c_[mi, mj]).query(np.c_[yy.ravel(), xx.ravel()])[0].reshape(ny, nx) * dx
        u_ = np.clip(dm / semi_surco, 0.0, 1.0)
        fondo = fondo - 0.6 * e["prof_m"] * (1.0 - u_ * u_)
        s_ = np.clip((d - semi_fondo) / transicion, 0.0, 1.0)
        w = s_ * s_ * (3 - 2 * s_)
        z = np.minimum(z, fondo + (z - fondo) * w)
    return z



def _coords(ny, nx):
    """Coordenadas normalizadas: el lado corto va de -1 a 1 (x al este, y al norte)."""
    s = (min(ny, nx) - 1) / 2
    y, x = np.mgrid[0:ny, 0:nx].astype(np.float64)
    return (x - (nx - 1) / 2) / s, (y - (ny - 1) / 2) / s


def _contorno(x, y, rng, wx, wy, centro, radio, elong, ang, irregular=1.0, armonicos=8):
    """Distancia normalizada rho (0 en el centro, 1 en la orilla) de una forma irregular:
    contorno de radio variable r(φ) = R·(1 + Σ a_k cos(kφ + φ_k)), con a_k ~ k^-0.9 al azar,
    estirado 'elong' veces en la dirección 'ang' y con el plano deformado por ruido (wx, wy)."""
    u0, v0 = x - centro[0] + wx, y - centro[1] + wy
    ca, sa = math.cos(ang), math.sin(ang)
    e = math.sqrt(elong)
    u = (u0 * ca + v0 * sa) / e
    v = (-u0 * sa + v0 * ca) * e
    phi = np.arctan2(v, u)
    r = np.ones_like(phi)
    for k in range(2, armonicos + 1):
        r += irregular * rng.uniform(0.03, 0.17) * k ** -0.9 * np.cos(k * phi + rng.uniform(0, 2 * np.pi))
    return np.hypot(u, v) / (radio * np.maximum(r, 0.3))


def _geometria_forma(ny, nx, rng):
    """Centro, orientación y alargamiento al azar, coherentes con la forma del dominio:
    en un dominio alargado la isla se alarga en el mismo sentido."""
    ex, ey = (nx - 1) / (min(ny, nx) - 1), (ny - 1) / (min(ny, nx) - 1)
    ar = max(ex, ey)
    if ar > 1.25:
        ang = (0.0 if ex > ey else np.pi / 2) + rng.uniform(-0.25, 0.25)
        elong = ar * rng.uniform(0.85, 1.25)
    else:
        ang = rng.uniform(0, np.pi)
        elong = rng.uniform(1.0, 2.3)
    centro = (rng.uniform(-0.18, 0.18) * ex, rng.uniform(-0.18, 0.18) * ey)
    return ex, ey, ang, elong, centro


def _distancia_a_curva(x, y, rng, ex, ey, ang, amplitud, beta=3.3, n=1025):
    """Distancia (con signo, aproximada) a una curva irregular que cruza el dominio en la
    dirección ang. Devuelve (t, s): t = distancia perpendicular, s = posición a lo largo."""
    ca, sa = math.cos(ang), math.sin(ang)
    s = x * ca + y * sa
    t = -x * sa + y * ca
    smax = math.hypot(ex, ey)
    sg = np.linspace(-smax, smax, n)
    curva = curva_fractal(n, beta, rng) * amplitud
    t = (t - np.interp(s, sg, curva)) / np.sqrt(1 + np.interp(s, sg, _pendiente_suave(curva, sg)) ** 2)
    return t, s


def _pendiente_suave(curva, sg, ventana=61):
    """Pendiente de una curva 1D suavizada (para pasar de distancia vertical a perpendicular
    sin saltos lejos de la curva)."""
    k = np.exp(-0.5 * (np.arange(ventana) - ventana // 2) ** 2 / (ventana / 5) ** 2)
    k /= k.sum()
    c = np.convolve(np.pad(curva, ventana // 2, mode="edge"), k, mode="valid")
    return np.gradient(c, sg)


def terreno_inicial(N=256, forma="domo", altura=1000.0, rugosidad=0.10, beta=3.0,
                    costa=0.15, nivel_mar=0.0, semilla=None, continental: bool = False,
                    nx: int | None = None) -> np.ndarray:
    """
    Masa de tierra inicial emergiendo del océano (o, con continental=True, un trozo de
    continente sin mar: todo queda sobre el nivel del mar y los ríos salen por los bordes).
    Malla de N filas x nx columnas (nx = N si no se da).

    forma      : 'domo'           cerro ancho de contorno irregular
                 'isla_irregular' isla alargada con bahías y penínsulas; la cumbre sigue el
                                  eje de la isla (lo más lejano a la costa)
                 'meseta'         altiplano de borde irregular (uno o varios lóbulos) con escarpe
                 'cresta'         cordillera curva de ancho y altura variables
                 'archipielago'   arco de islas de tamaños muy distintos
                 'plano'          llanura casi al nivel del mar
    altura     : altura máxima aproximada de la forma base [m]
    rugosidad  : amplitud del ruido fractal como fracción de 'altura'
    beta       : exponente espectral del ruido (2 = muy rugoso, 3.5 = muy suave)
    costa      : fracción de 'altura' que queda bajo el mar (define la línea de costa)
    """
    ny, nx = N, (nx or N)
    rng = np.random.default_rng(semilla)
    x, y = _coords(ny, nx)
    ex, ey, ang, elong, centro = _geometria_forma(ny, nx, rng)
    # deformación suave del plano: bahías y penínsulas en vez de contornos perfectos
    w = 0.16
    wx = w * ruido_fractal(ny, 3.2, rng, nx)
    wy = w * ruido_fractal(ny, 3.2, rng, nx)
    # radio que cabe en el dominio una vez estirada la forma
    lim = min(abs(ex / max(abs(math.cos(ang)), 1e-3)), abs(ey / max(abs(math.sin(ang)), 1e-3)))
    radio_max = 0.72 * min(lim / math.sqrt(elong), min(ex, ey) * math.sqrt(elong))

    if forma == "domo":
        rho = _contorno(x, y, rng, 0.6 * wx, 0.6 * wy, centro, radio_max * rng.uniform(0.8, 1.0),
                        min(elong, 1.6), ang, irregular=0.6)
        s = np.exp(-1.7 * rho ** 2)
    elif forma == "isla_irregular":
        from scipy.ndimage import distance_transform_edt
        lobulos = [(rng.uniform(-0.8, 0.8), rng.uniform(-0.35, 0.35), rng.uniform(0.3, 0.55),
                    rng.uniform(1.0, 2.5), ang + rng.uniform(-1.2, 1.2), int(rng.integers(0, 2**31)))
                   for _ in range(rng.integers(1, 4))]
        sem_c = int(rng.integers(0, 2**31))
        margen = 0.12 * min(ex, ey)
        dentro = (np.abs(x) < ex - margen) & (np.abs(y) < ey - margen)
        escala_f = 0.85
        for _ in range(6):                             # se encoge hasta que la isla quede rodeada de mar
            r0 = radio_max * escala_f
            rho = _contorno(x, y, np.random.default_rng(sem_c), 1.4 * wx, 1.4 * wy, centro, r0, elong, ang,
                            irregular=1.4)
            ca, sn = math.cos(ang), math.sin(ang)
            for (u, v, rr, el, a2, sm) in lobulos:     # lóbulos: penínsulas y cabos
                du, dv = u * r0 * math.sqrt(elong), v * r0 / math.sqrt(elong) * 2.2
                c2 = (centro[0] + du * ca - dv * sn, centro[1] + du * sn + dv * ca)
                rho = np.minimum(rho, _contorno(x, y, np.random.default_rng(sm), 1.4 * wx, 1.4 * wy, c2, r0 * rr,
                                                el, a2, irregular=1.4))
            tierra = rho < 1.0
            if not (tierra & ~dentro).any():
                break
            escala_f *= 0.85
        tierra &= dentro
        d_in = distance_transform_edt(tierra)
        d_out = distance_transform_edt(~tierra)
        ref = max(float(d_in.max()), 1.0)
        s = np.where(tierra, costa + (1 - costa) * (d_in / ref) ** 0.65,
                     costa - 0.6 * np.clip(d_out / ref, 0, 1) ** 0.7)
    elif forma == "meseta":
        rho = _contorno(x, y, rng, 1.1 * wx, 1.1 * wy, centro, radio_max * rng.uniform(0.55, 0.72),
                        min(elong, 2.0), ang, irregular=1.6, armonicos=5)
        for _ in range(rng.integers(0, 3)):            # lóbulos del altiplano
            a2 = rng.uniform(0, 2 * np.pi)
            d = radio_max * rng.uniform(0.3, 0.6)
            c2 = (centro[0] + d * math.cos(a2), centro[1] + d * math.sin(a2))
            rho = np.minimum(rho, _contorno(x, y, rng, 1.1 * wx, 1.1 * wy, c2, radio_max * rng.uniform(0.25, 0.42),
                                            rng.uniform(1.0, 2.0), rng.uniform(0, np.pi), irregular=1.6,
                                            armonicos=5))
        t = np.clip((1.0 - rho) / 0.22, 0, 1)
        s = t * t * (3 - 2 * t)
        # el tope no es una mesa perfecta: leve inclinación y un pedimento al pie del escarpe
        inc = rng.uniform(0.04, 0.12)
        a3 = rng.uniform(0, 2 * np.pi)
        s = s * (1 - inc * (x * math.cos(a3) + y * math.sin(a3)) / max(ex, ey))
        s = np.maximum(s, 0.35 * np.exp(-2.5 * np.maximum(rho - 1.0, 0)) * (rho > 0.9))
    elif forma == "cresta":
        t, sa = _distancia_a_curva(x, y, rng, ex, ey, ang, 0.18 * min(ex, ey))
        largo = 0.75 * lim
        sg = np.linspace(-math.hypot(ex, ey), math.hypot(ex, ey), 513)
        ancho = 0.22 * (1 + 0.45 * np.interp(sa, sg, curva_fractal(513, 3.2, rng)))
        cima = 0.8 + 0.2 * np.interp(sa, sg, curva_fractal(513, 3.0, rng))
        s = cima * np.exp(-(t / np.maximum(ancho, 0.06)) ** 2) * np.exp(-(sa / max(largo, 0.3)) ** 6)
    elif forma == "archipielago":
        t, sa = _distancia_a_curva(x, y, rng, ex, ey, ang, 0.25 * min(ex, ey))
        s = np.zeros((ny, nx))
        smax = 0.75 * lim
        n_islas = int(rng.integers(4, 10))
        sg = np.linspace(-math.hypot(ex, ey), math.hypot(ex, ey), 1025)
        ca, sn = math.cos(ang), math.sin(ang)
        for _ in range(n_islas):
            pos = rng.uniform(-smax, smax)
            lat = rng.normal(0, 0.08)
            cx, cy = pos * ca - lat * sn, pos * sn + lat * ca
            r = radio_max * 0.45 * rng.pareto(2.5) ** 0.5 + 0.05      # pocas grandes, muchas pequeñas
            r = float(np.clip(r, 0.05, 0.4 * radio_max * math.sqrt(elong)))
            rho = _contorno(x, y, rng, 0.8 * wx, 0.8 * wy, (cx, cy), r, rng.uniform(1.0, 2.2),
                            rng.uniform(0, np.pi), irregular=1.2)
            s = np.maximum(s, rng.uniform(0.45, 1.0) * np.exp(-1.6 * rho ** 2))
    elif forma == "plano":
        s = np.full((ny, nx), costa + 0.05)
    else:
        raise ValueError(f"forma debe ser una de {FORMAS}")
    if not continental and forma != "plano":
        # isla: el mar rodea siempre la forma (cerca del borde el relieve baja suave hasta el fondo)
        d_borde = np.minimum(np.minimum(x + ex, ex - x), np.minimum(y + ey, ey - y))
        t = np.clip(d_borde / (0.14 * min(ex, ey)), 0, 1)
        t = t * t * (3 - 2 * t)
        s = s * t + (costa - 0.35) * (1 - t)
    del x, y, wx, wy
    ruido = altura * rugosidad * ruido_fractal(ny, beta, rng, nx)
    if continental:
        # sin mar: la forma se apoya sobre un zócalo; el punto más bajo queda a 2 % de la altura
        z = altura * s + ruido
        z = z - z.min() + 0.02 * altura + nivel_mar
        return z
    z = altura * (s - costa) + ruido
    z += nivel_mar
    # Bordes = sifón: nunca por encima del nivel del mar
    borde = _mascara_borde(ny, nx)
    z[borde] = np.minimum(z[borde], nivel_mar)
    return z


def _mascara_borde(ny, nx):
    b = np.zeros((ny, nx), dtype=bool)
    b[0, :] = b[-1, :] = b[:, 0] = b[:, -1] = True
    return b


def _borde_abierto(z, lados, salida, dx, piso=None, s_min=0.002, s_max=0.6):
    """Condición de borde abierto (gradiente constante): la cota de cada celda del borde continúa la pendiente de las
    dos celdas de adentro, z_b = 2·z1 − z2. Donde el agua sale (salida), el borde queda al menos s_min·dx por debajo
    de z1 y a lo sumo s_max·dx; donde entra un río de paso queda por encima, para que el agua entre. 'lados' =
    (sur, norte, oeste, este) dice qué lados son borde del dominio (en un bloque de la malla fina, los lados que dan a
    otro bloque siguen fijos). 'piso': cota mínima de cada celda (malla completa, o un número): la cota inicial del
    borde, para que el borde suba con el terreno pero nunca baje de su nivel base (si no, el río más grande cava su
    salida sin fin, porque siempre le queda la pendiente mínima)."""
    ny, nx = z.shape
    if ny < 4 or nx < 4:
        return
    lo, hi = s_min * dx, s_max * dx

    P = np.broadcast_to(np.asarray(-np.inf if piso is None else piso, np.float64), z.shape)

    def poner(sl, z1, z2):
        d = z2 - z1
        sale = z1 - np.clip(d, lo, hi)
        entra = z1 + np.clip(-d, lo, hi)
        z[sl] = np.maximum(np.where(salida[sl], sale, entra), P[sl])
    if lados[0]:
        poner((0, slice(1, -1)), z[1, 1:-1], z[2, 1:-1])
    if lados[1]:
        poner((-1, slice(1, -1)), z[-2, 1:-1], z[-3, 1:-1])
    if lados[2]:
        poner((slice(1, -1), 0), z[1:-1, 1], z[1:-1, 2])
    if lados[3]:
        poner((slice(1, -1), -1), z[1:-1, -2], z[1:-1, -3])
    # esquinas: la más baja de sus dos vecinas del borde (si alguno de sus lados es abierto)
    for (i, j), (a, b) in (((0, 0), (0, 2)), ((0, -1), (0, 3)), ((-1, 0), (1, 2)), ((-1, -1), (1, 3))):
        if lados[a] or lados[b]:
            ii = 1 if i == 0 else -2
            jj = 1 if j == 0 else -2
            z[i, j] = min(z[i, jj], z[ii, j])


def _salidas(borde, aporte, dx):
    """Bordes por donde el agua sale del mapa: todos, menos los que quedan cerca de donde entra un río de paso (a
    menos de 3 anchos de su cauce, mínimo 2 celdas). Si no, cuando el río deposita en su entrada y la levanta sobre el
    borde vecino (que conserva su cota), todo el caudal que llega vuelve a salir por ese mismo borde y el río no
    cruza el mapa. Esas celdas del borde siguen fijas para la difusión; solo dejan de ser desagüe."""
    if aporte is None:
        return borde
    a = np.asarray(aporte, np.float64).ravel()
    ks = np.nonzero(a > 0)[0]
    if ks.size == 0:
        return borde
    ny, nx = borde.shape
    out = borde.copy()
    for k in ks:
        i, j = divmod(int(k), nx)
        W = 5.0 * (a[k] / _SEG_ANIO) ** 0.5
        r = max(2, int(math.ceil(3.0 * W / dx)))
        out[max(0, i - r):i + r + 1, max(0, j - r):j + r + 1] = False
    return out & borde


# ----------------------------------------------------------------------------
# Simulación
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# Clima: precipitación variable
# ----------------------------------------------------------------------------
LLUVIAS = ("uniforme", "gradiente", "orografica")
LITOLOGIAS = ("uniforme", "capas", "bloques")
_SEG_ANIO = 3600 * 24 * 365.25


def _lluvia_smith_barstad(h, dx, u, v, Nm=0.005, Hw=2500.0, tau=600.0, Cw=0.001):
    """
    Precipitación orográfica por la teoría lineal de Smith & Barstad (2004) [m/año].
    El aire húmedo que choca contra una ladera asciende, se enfría y llueve
    (barlovento); al bajar por el otro lado se calienta y seca (sombra de lluvia).

    h      : topografía [m] (el mar cuenta como 0)
    u, v   : viento [m/s] en x (este) e y (norte)
    Nm     : frecuencia de Brunt–Väisälä húmeda [1/s]
    Hw     : altura de escala del vapor de agua [m]
    tau    : tiempo de conversión/caída de las gotas [s]
    Cw     : coeficiente termodinámico de la tasa de condensación [kg/m³]
    """
    ny, nx = h.shape
    pad = max(ny, nx) // 2
    hp = np.pad(np.maximum(h, 0.0), pad)
    kx = 2 * np.pi * np.fft.fftfreq(hp.shape[1], dx)
    ky = 2 * np.pi * np.fft.fftfreq(hp.shape[0], dx)
    KX, KY = np.meshgrid(kx, ky)
    sigma = u * KX + v * KY
    s2 = np.maximum(sigma ** 2, 1e-18)
    msq = (Nm ** 2 - s2) / s2 * (KX ** 2 + KY ** 2)
    m = np.where(msq >= 0, np.sign(sigma) * np.sqrt(np.abs(msq)), 1j * np.sqrt(np.abs(msq)))
    Phat = Cw * 1j * sigma * np.fft.fft2(hp) / ((1 - 1j * m * Hw) * (1 + 1j * sigma * tau) ** 2)
    P = np.real(np.fft.ifft2(Phat))[pad:pad + ny, pad:pad + nx]
    return P * _SEG_ANIO / 1000.0  # kg/m²/s = mm/s -> m/año


def precipitacion(z, p) -> np.ndarray:
    """Mapa de lluvia [m/año] según p.lluvia: 'uniforme', 'gradiente' u 'orografica'."""
    ny, nx = z.shape
    if p.P_mapa is not None:
        return np.broadcast_to(np.asarray(p.P_mapa, dtype=float), z.shape).copy()
    if p.lluvia == "uniforme":
        return np.full(z.shape, p.P)
    a = np.radians(p.viento_hacia)
    if p.lluvia == "gradiente":
        y, x = np.mgrid[0:ny, 0:nx] / (max(ny, nx) - 1) * 2 - 1
        s = x * np.cos(a) + y * np.sin(a)            # -1 barlovento ... +1 sotavento
        P = p.P * (1 - p.gradiente_lluvia * s)
    elif p.lluvia == "orografica":
        u, v = p.viento_vel * np.cos(a), p.viento_vel * np.sin(a)
        P = p.P + p.factor_orografico * _lluvia_smith_barstad(z - p.nivel_mar, p.dx, u, v)
        # el relieve reparte la lluvia (barlovento húmedo, sombra seca) pero la media del mapa es la que se pidió: antes
        # el término orográfico se sumaba y en relieves altos la media se multiplicaba (0,9 m/año daba 3,8)
        P = np.maximum(P, p.P_min)
        P = P * (p.P / max(float(P.mean()), 1e-9))
    else:
        raise ValueError(f"lluvia debe ser una de {LLUVIAS}")
    return np.maximum(P, p.P_min)


# ----------------------------------------------------------------------------
# Tectónica: levantamiento variable, fallas y pliegues
# ----------------------------------------------------------------------------
PATRONES_FALLA = ("escalones", "fosa", "pilar")


def tectonica(shape, p, i0: int = 0, j0: int = 0, total=None):
    """
    Devuelve un dict con la geometría tectónica (se calcula una vez):
      U         : mapa de levantamiento [m/año] (negativo = subsidencia)
      d_falla   : distancia a la falla más cercana [m] (o None)
      cos_plg   : fase del plegamiento (o None); 1 = charnela anticlinal

    Fallas : un sistema de p.falla_n fallas casi paralelas separadas p.falla_separacion [m].
             Cada traza cruza todo el dominio con rumbo general p.falla_rumbo [°] pasando cerca
             de (falla_x, falla_y), y se curva según una curva fractal 1D (p.falla_curvatura:
             0 = recta, 1 = muy sinuosa); cada falla tiene además su propia irregularidad.
             p.falla_patron: 'escalones' (cada bloque más alto que el anterior),
             'fosa' (el bloque central se hunde: graben) o 'pilar' (sube: horst).
             p.falla_U es el salto total [m/año]; p.falla_ancho suaviza cada escalón.
    Pliegue: anticlinales y sinclinales de longitud de onda p.pliegue_longitud [m] con ejes
             de rumbo p.pliegue_rumbo [°], curvados (p.pliegue_curvatura) y cuya amplitud
             crece y decrece a lo largo del eje (pliegues que se hunden y reaparecen).

    i0, j0, total: para calcular solo un bloque (fila, columna inicial) de un dominio de
    'total' = (filas, columnas) celdas, con la misma geometría que el dominio completo.
    """
    ny, nx = shape
    NY, NX = total or shape
    y, x = np.mgrid[i0:i0 + ny, j0:j0 + nx].astype(np.float64) * p.dx
    L = max(NY, NX) * p.dx
    U = np.full(shape, float(p.U))
    if p.U_mapa is not None:
        U = U + np.broadcast_to(np.asarray(p.U_mapa, float), shape)
    smax = math.hypot(NX, NY) * p.dx
    sg = np.linspace(-smax, smax, 2049)
    d_falla = None
    if p.falla:
        rng = np.random.default_rng(p.falla_semilla)
        a = np.radians(p.falla_rumbo)
        xc, yc = p.falla_x * NX * p.dx, p.falla_y * NY * p.dx
        s = (x - xc) * np.cos(a) + (y - yc) * np.sin(a)        # a lo largo del rumbo
        t = -(x - xc) * np.sin(a) + (y - yc) * np.cos(a)       # perpendicular (+ = bloque izquierdo)
        del x, y
        comun = curva_fractal(2049, 2.6, rng) * p.falla_curvatura * 0.08 * L
        n = max(1, int(p.falla_n))
        w = rng.uniform(0.7, 1.3, n)
        lados, d_falla = [], np.full(shape, np.inf)
        for k in range(n):
            propia = curva_fractal(2049, 2.4, rng) * p.falla_curvatura * 0.012 * L
            traza = comun + propia + (k - (n - 1) / 2) * p.falla_separacion
            pend = _pendiente_suave(traza, sg)
            d = (t - np.interp(s, sg, traza)) / np.sqrt(1 + np.interp(s, sg, pend) ** 2)
            lados.append(0.5 * (1 + np.tanh(d / max(p.falla_ancho, 1e-6))))
            np.minimum(d_falla, np.abs(d), out=d_falla)
            del d
        patron = p.falla_patron if n > 1 else "escalones"
        if patron == "escalones":
            g = sum(w[k] * lados[k] for k in range(n)) / w.sum()
        else:
            h = n // 2
            g = -(sum(w[k] * lados[k] for k in range(h)) / w[:h].sum()
                  - sum(w[k] * lados[k] for k in range(h, n)) / w[h:].sum())
            if patron == "pilar":
                g = -g
        U = U + p.falla_U * g
        y, x = np.mgrid[i0:i0 + ny, j0:j0 + nx].astype(np.float64) * p.dx
    cos_plg = None
    if p.pliegue:
        rng = np.random.default_rng(p.falla_semilla + 7919)
        a = np.radians(p.pliegue_rumbo)
        x0, y0 = x - NX * p.dx / 2, y - NY * p.dx / 2
        s = x0 * np.cos(a) + y0 * np.sin(a)
        t = -x0 * np.sin(a) + y0 * np.cos(a)
        eje = curva_fractal(2049, 2.6, rng) * p.pliegue_curvatura * 0.6 * p.pliegue_longitud
        amp = np.clip(1 + 0.45 * p.pliegue_curvatura * curva_fractal(2049, 2.2, rng), 0.15, 1.9)
        cos_plg = (np.cos(2 * np.pi * (t - np.interp(s, sg, eje)) / p.pliegue_longitud + np.radians(p.pliegue_fase))
                   * np.interp(s, sg, amp))
        U = U + p.pliegue_U * cos_plg
    return {"U": U, "d_falla": d_falla, "cos_plg": cos_plg, "i0": i0, "j0": j0}


# ----------------------------------------------------------------------------
# Litología: erodibilidad variable
# ----------------------------------------------------------------------------
CLASES_LITO = ("roca blanda", "roca dura", "sedimento", "zona de falla")


def litologia(z, p, levantado=0.0, espesor_sed=None, bloques=None, geo=None):
    """
    Devuelve (K, clase) para la superficie actual.
      clase 0 = roca blanda, 1 = roca dura, 2 = sedimento, 3 = zona de falla (roca fracturada)
    'capas'  : estratos de espesor p.espesor_capa que alternan duro/blando, con
               buzamiento p.buzamiento [°] hacia p.dir_buzamiento [°], plegados con amplitud
               p.pliegue_amplitud_capas. Las capas están fijas en la roca: el levantamiento
               acumulado ('levantado', mapa o número) las sube, las pliega y las corta en la falla.
    'bloques': dominios de roca dura con forma irregular (ruido fractal), fracción p.fraccion_dura.
    """
    ny, nx = z.shape
    geo = geo or {}
    dura = np.zeros(z.shape, dtype=bool)
    if p.litologia == "capas":
        i0, j0 = geo.get("i0", 0), geo.get("j0", 0)
        y, x = np.mgrid[i0:i0 + ny, j0:j0 + nx] * p.dx
        d = np.radians(p.dir_buzamiento)
        s = (z - levantado) + np.tan(np.radians(p.buzamiento)) * (x * np.cos(d) + y * np.sin(d))
        if geo.get("cos_plg") is not None:
            s = s - p.pliegue_amplitud_capas * geo["cos_plg"]
        dura = (np.floor(s / p.espesor_capa).astype(np.int64) % 2) == 0
    elif p.litologia == "bloques":
        dura = bloques
    elif p.litologia != "uniforme":
        raise ValueError(f"litologia debe ser una de {LITOLOGIAS}")
    K = np.where(dura, p.K / p.contraste_K, p.K)
    clase = dura.astype(np.int8)
    if geo.get("d_falla") is not None and p.falla_zona > 0:
        rota = np.abs(geo["d_falla"]) < p.falla_zona / 2
        K = np.where(rota, K * p.falla_debilidad, K)
        clase[rota] = 3
    if espesor_sed is not None:
        sed = espesor_sed.reshape(z.shape) > p.umbral_sed
        K = np.where(sed, p.K * p.K_sed, K)
        clase[sed] = 2
    return K, clase


def mascara_bloques(N, fraccion=0.4, beta=3.2, semilla=None, nx=None):
    r = ruido_fractal(N, beta, semilla, nx)
    return r > np.quantile(r, 1 - fraccion)


@dataclass
class Parametros:
    dx: float = 100.0              # tamaño de celda [m]
    tiempo_total: float = 1.0e6    # [años]
    dt: float = 1.0e4              # paso de tiempo [años]
    K: float = 5.0e-6              # erodibilidad [m^(1-3m)/año^(1-m)]
    m: float = 0.5                 # exponente de caudal
    n: float = 1.0                 # exponente de pendiente
    D: float = 0.01                # difusividad de laderas [m²/año]
    P: float = 1.0                 # precipitación uniforme [m/año]
    U: float = 0.0                 # levantamiento [m/año]
    nivel_mar: float = 0.0         # [m]
    continental: bool = False      # sin mar: los bordes son salidas de agua a su propia cota
    borde_abierto: bool = True     # (continental) la cota del borde sigue la pendiente de adentro en cada paso: el
                                   # agua sale igual, pero el borde sube con el resto (con False queda fijo a su cota
                                   # inicial y, al levantarse el interior, el borde se vuelve un despeñadero)
    rellenar_lagos: bool = True    # (solo sin sedimentos) los lagos se colmatan al instante
    # --- Sedimentos ---
    sedimentos: bool = True        # transporte y depósito de sedimento (llanuras, lagos, deltas)
    G: float = 1.0                 # coef. de depósito fluvial (0 = todo llega al mar)
    h_delta: float = 1.0           # altura de la llanura deltaica sobre el nivel del mar [m]
    L_mar: float = 1500.0          # distancia típica que viaja el sedimento en el mar [m]
    D_mar: float = 0.5             # difusividad marina: reparte el sedimento y forma el frente deltaico [m²/año]
    # --- Lluvia ---
    lluvia: str = "uniforme"       # 'uniforme' | 'gradiente' | 'orografica'
    viento_hacia: float = 0.0      # hacia dónde sopla [°]: 0 = al este (viene del oeste), 90 = al norte
    gradiente_lluvia: float = 0.6  # ('gradiente') lado de barlovento = P·(1+g), sotavento = P·(1-g)
    viento_vel: float = 10.0       # ('orografica') velocidad del viento [m/s]
    factor_orografico: float = 1.0 # ('orografica') multiplica la lluvia generada por el relieve
    P_min: float = 0.05            # lluvia mínima [m/año] (zonas de sombra)
    cada_lluvia: int = 5           # recalcular la lluvia orográfica cada tantos pasos
    P_mapa: np.ndarray | None = None  # mapa de lluvia propio (anula lo anterior)
    # --- Litología ---
    litologia: str = "uniforme"    # 'uniforme' | 'capas' | 'bloques'
    contraste_K: float = 5.0       # cuántas veces más resistente es la roca dura
    espesor_capa: float = 150.0    # ('capas') espesor de cada estrato [m]
    buzamiento: float = 0.0        # ('capas') inclinación de los estratos [°]
    dir_buzamiento: float = 0.0    # ('capas') hacia dónde se hunden [°]
    fraccion_dura: float = 0.4     # ('bloques') fracción del área en roca dura
    semilla_litologia: int = 0     # ('bloques') semilla del patrón
    K_sed: float = 2.0             # erodibilidad del sedimento suelto, relativa a K
    umbral_sed: float = 5.0        # espesor a partir del cual la superficie se considera sedimento [m]
    # --- Tectónica (se suma a U) ---
    U_mapa: np.ndarray | None = None  # levantamiento adicional propio [m/año]
    falla: bool = False
    falla_U: float = 1e-3          # velocidad de salto: el bloque izquierdo sube esto [m/año] (<0 hunde)
    falla_rumbo: float = 30.0      # dirección de la traza [°] (0 = este, 90 = norte)
    falla_x: float = 0.5           # punto por donde pasa la traza (fracción del dominio)
    falla_y: float = 0.5
    falla_ancho: float = 100.0     # suavizado del escalón [m]
    falla_zona: float = 300.0      # ancho de la zona de roca fracturada [m]
    falla_debilidad: float = 3.0   # cuánto más erodible es la roca fracturada
    falla_n: int = 1               # número de fallas casi paralelas del sistema
    falla_separacion: float = 1500.0  # distancia entre fallas vecinas [m]
    falla_curvatura: float = 0.6   # 0 = traza recta; 1 = muy sinuosa (curva fractal)
    falla_patron: str = "escalones"   # 'escalones' | 'fosa' (graben) | 'pilar' (horst)
    falla_semilla: int = 0         # semilla de la forma de las trazas y los pliegues
    pliegue: bool = False
    pliegue_U: float = 5e-4        # los anticlinales suben (y los sinclinales bajan) esto [m/año]
    pliegue_longitud: float = 6000.0  # distancia entre anticlinales [m]
    pliegue_rumbo: float = 60.0    # dirección de los ejes de los pliegues [°]
    pliegue_fase: float = 0.0      # desplaza los pliegues [°]
    pliegue_amplitud_capas: float = 0.0  # plegamiento previo de los estratos [m] (litologia='capas')
    pliegue_curvatura: float = 0.6 # 0 = ejes rectos y amplitud constante; 1 = ejes curvos que se hunden
    # --- Clima variable ---
    ciclos_clima: bool = False     # ciclos glaciales: lluvia y nivel del mar cambian en el tiempo
    periodo_clima: float = 1.0e5   # duración de un ciclo glacial [años]
    amplitud_lluvia: float = 0.35  # en el máximo glacial llueve (1 - amplitud) veces lo normal
    variacion_mar: float = 0.0     # cuánto baja el mar en el máximo glacial [m] (~120 en la Tierra)
    semilla_clima: int = 0
    estacionalidad: float = 0.3    # fracción del caudal que se pierde en la estación seca (0 = sin estaciones)
    # --- Vegetación ---
    vegetacion: bool = True        # cobertura vegetal dinámica acoplada a la erosión
    T_mar: float = 28.0            # temperatura media al nivel del mar [°C] (costa tropical colombiana: 27-29 °C)
    gradiente_termico: float = 5.5 # enfriamiento con la altura [°C/km] (Andes tropicales: 5,5-6)
    cota_agua: float = 0.0         # altitud sobre el nivel del mar del agua que rodea el mapa (isla en un lago de
                                   # montaña) o de su base (mapa continental) [m]: sube todo el clima a esa altura
    agua_dulce: bool = False       # el agua que rodea la isla es un lago (sin manglares ni playas de mar)
    T_min_veg: float = 0.0         # bajo esta temperatura no crecen plantas [°C]
    T_opt_veg: float = 15.0        # desde esta temperatura la temperatura deja de limitar [°C]
    T_bosque: float = 10.5         # límite de los árboles: más frío que esto no hay bosque [°C] (~3.200-3.500 m)
    P_media_veg: float = 0.5       # humedad que da la mitad de la cobertura máxima [m/año]
    S_sin_veg: float = 1.0         # pendiente (m/m) a partir de la cual el suelo queda desnudo
    E_crit_veg: float = 1e-2       # tasa de erosión que reduce la cobertura a 1/e [m/año]
    efecto_veg_K: float = 1.5      # K_eff = K·exp(-efecto·(V-0.5)): bosque protege, suelo desnudo se erosiona más
    efecto_veg_D: float = 0.5      # D_eff = D·(1+efecto·(V-0.5)): bioturbación (raíces, árboles caídos)
    twi_humedal: float = 11.0      # humedad topográfica mínima de un humedal
    humedal_altura: float = 3.0    # los humedales están a menos de esto sobre el nivel del mar [m]
    # --- Ríos de paso (solo continental) ---
    # ríos que entran por un borde con el agua de una cuenca que queda fuera del mapa: cada uno es
    # (borde de entrada, posición 0-1 a lo largo del borde, borde de salida, caudal medio [m³/s], sedimento)
    # con bordes 'norte' | 'sur' | 'este' | 'oeste' y sedimento 'bajo' | 'medio' | 'alto'
    rios_paso: tuple = ()


@dataclass
class Resultado:
    z: np.ndarray
    z0: np.ndarray
    params: Parametros
    tiempos: np.ndarray            # tiempos de las capturas
    historia: np.ndarray           # [n_capturas, N, N]
    serie: dict = field(default_factory=dict)  # series temporales (relieve, erosión...)
    sedimento: np.ndarray | None = None        # espesor actual de la cobertura de sedimento [m]
    precipitacion: np.ndarray | None = None    # lluvia final [m/año]
    litologia: np.ndarray | None = None        # superficie final: 0 blanda, 1 dura, 2 sedimento, 3 falla
    levantamiento: np.ndarray | None = None    # mapa de levantamiento tectónico [m/año]
    vegetacion: np.ndarray | None = None       # cobertura vegetal final, 0-1
    cobertura: np.ndarray | None = None        # clase de cobertura (índices de COBERTURAS)
    temperatura: np.ndarray | None = None      # temperatura media [°C]
    segundos: float = 0.0
    levantado: np.ndarray | None = None        # levantamiento acumulado [m]
    info: dict = field(default_factory=dict)   # datos extra (multiescala, etc.)


# ----------------------------------------------------------------------------
# Escala: tamaño del dominio y resolución
# ----------------------------------------------------------------------------
def relieve_referencia(L_km: float) -> float:
    """Altura típica de la masa inicial para un dominio de L_km de lado [m].
    25.6 km -> 1000 m; 2 km -> ~170 m; 50 km -> ~1600 m (relieve ~ L^0.7)."""
    return 1000.0 * (L_km / 25.6) ** 0.7


def umbral_rios_m2(dx: float) -> float:
    """Área de drenaje a partir de la cual una celda se considera río [m²]:
    0.05 km² (cabeceras típicas), pero nunca menos de 20 celdas."""
    return max(5e4, 20 * dx * dx)


def escala(L_km: float = 25.6, dx: float = 100.0, L_km_y: float | None = None) -> dict:
    """
    Valores por defecto coherentes para un dominio de L_km (este-oeste) x L_km_y (norte-sur)
    con celdas de dx metros (L_km_y = L_km si no se da).
    Devuelve {'N' (= filas), 'nx', 'dx', 'L_km', 'L_km_y', 'terreno': kwargs de terreno_inicial,
    'params': kwargs de Parametros}.
    Ejemplos: escala(2, 5) -> 400x400 celdas;  escala(12.8, 25) -> 512x512;  escala(40, 20, 15) -> 1000x2000.
    """
    nx = int(round(L_km * 1000 / dx))
    ny = int(round((L_km_y if L_km_y else L_km) * 1000 / dx))
    Lx, Ly = nx * dx, ny * dx
    L = max(Lx, Ly)
    Lg = math.sqrt(Lx * Ly)                 # tamaño "equivalente" (igual a L si es cuadrado)
    h = relieve_referencia(Lg / 1000)
    return {
        "N": ny, "ny": ny, "nx": nx, "dx": dx, "L_km": Lx / 1000, "L_km_y": Ly / 1000,
        "terreno": {"N": ny, "nx": nx, "altura": h},
        "params": {
            "dx": dx,
            # D/K fija la separación entre valles; escalar D con L mantiene el mismo grado de
            # disección a cualquier tamaño (25.6 km -> 0.01 m²/año; 2 km -> 0.0008 m²/año)
            "D": 0.01 * Lg / 25600,
            "D_mar": 0.5 * Lg / 25600,
            "L_mar": 0.06 * Lg,
            "pliegue_longitud": 0.25 * L,
            "espesor_capa": 0.15 * h,
            "falla_ancho": max(2 * dx, 0.004 * Lg),
            "falla_zona": max(3 * dx, 0.012 * Lg),
            "falla_separacion": 0.08 * Lg,
        },
    }


def estimar_costo(N: int, tiempo_total: float = 1e6, dt: float = 1e4, lluvia: str = "uniforme",
                  vegetacion: bool = True, nx: int | None = None) -> dict:
    """Estimación aproximada de tiempo [s] y memoria [MB] de una simulación N x nx
    (calibrada en un portátil de 4 núcleos; cambia según el equipo)."""
    pasos = max(1, math.ceil(tiempo_total / dt))
    celdas = N * (nx or N)
    seg = 0.75e-6 * celdas * pasos * (1.15 if vegetacion else 1.0)
    if lluvia == "orografica":
        seg *= 1.1
    mem = celdas * 8 * 45 / 1e6
    return {"N": N, "pasos": pasos, "segundos": seg, "memoria_mb": mem}


def configurar(L_km: float = 25.6, dx: float = 100.0, forma: str = "domo", semilla=None,
               terreno: dict | None = None, **params):
    """Atajo: terreno inicial + Parametros a la escala pedida. Devuelve (z0, Parametros).
    'terreno' sobreescribe argumentos de terreno_inicial; el resto va a Parametros."""
    e = escala(L_km, dx, params.pop("L_km_y", None))
    cont = bool(params.get("continental", False))
    z0 = terreno_inicial(forma=forma, semilla=semilla, continental=cont, **{**e["terreno"], **(terreno or {})})
    return z0, Parametros(**{**e["params"], **params})


# ----------------------------------------------------------------------------
# Vegetación y cobertura del suelo
# ----------------------------------------------------------------------------
COBERTURAS = ("agua", "roca / suelo desnudo", "nieve", "pastizal / páramo", "matorral", "bosque", "humedal")
COLORES_COBERTURA = ("#5b8fc7", "#b9a68f", "#f4f4f4", "#d6d68a", "#9cbf6a", "#2f6b34", "#58a89a")


# hondura mínima de una depresión para contarla como lago (sin plantas): la misma de la hidrología. Con 1 mm, los
# charcos de centímetros que deja la sedimentación en una llanura aluvial la volvían entera arena sin vegetación
LAGO_MIN_VEG = 0.1


def vegetacion_mapa(z, P, A, S, E, clase, mar, lago, p):
    """
    Cobertura vegetal V en [0, 1] (fracción del suelo cubierta), en equilibrio con el clima,
    el relieve y la perturbación:

        V = f_agua · f_temperatura · f_pendiente · f_suelo · exp(-E / E_crit)

      f_agua        : humedad = lluvia modulada por el índice topográfico de humedad (TWI):
                      valles y laderas cóncavas más húmedos que crestas; saturación tipo Michaelis–Menten
      f_temperatura : la temperatura baja gradiente_termico °C/km con la altura; sin plantas bajo T_min_veg
      f_pendiente   : los acantilados (S > S_sin_veg) quedan desnudos
      f_suelo       : la roca dura aflorante sostiene menos vegetación
      exp(-E/E_crit): donde la erosión es intensa (cauces activos, escarpes) la vegetación no se establece
    Devuelve (V, T [°C], TWI).
    """
    T = temperatura_media(z, p)
    twi = np.log((A / p.dx) / np.maximum(S, 1e-4))
    tierra = ~(mar | lago)
    ref = np.median(twi[tierra]) if tierra.any() else 0.0
    hum = P * np.clip(np.exp(0.15 * (twi - ref)), 0.3, 3.0)
    f_agua = hum / (hum + p.P_media_veg)
    f_temp = np.clip((T - p.T_min_veg) / (p.T_opt_veg - p.T_min_veg), 0.0, 1.0)
    f_pend = np.clip((p.S_sin_veg - S) / (0.5 * p.S_sin_veg), 0.0, 1.0)
    f_suelo = np.where(clase == 1, 0.7, 1.0)
    V = f_agua * f_temp * f_pend * f_suelo * np.exp(-E / p.E_crit_veg)
    V[~tierra] = 0.0
    return V, T, twi


def temperatura_media(z, p):
    """Temperatura media anual [°C]: la del nivel del mar menos gradiente_termico por km de altitud ABSOLUTA (la cota del
    agua que rodea el mapa más la altura sobre ella)."""
    return p.T_mar - p.gradiente_termico * (np.maximum(z - p.nivel_mar, 0.0) + max(p.cota_agua, 0.0)) / 1000.0


# Biomas de Colombia: piso térmico (temperatura) × lluvia × humedad del suelo × cercanía al mar
BIOMAS = ("agua", "nival", "superpáramo", "páramo", "bosque andino", "bosque subandino", "selva húmeda", "bosque seco",
          "matorral xerófilo", "sabana", "sabana inundable", "manglar", "playa", "humedal", "bosque de galería",
          "roca y suelo desnudo", "matorral de montaña", "selva inundable")
COLORES_BIOMAS = ("#3f78b5", "#f2f4f7", "#b9b9a6", "#c9c08a", "#3f6b3a", "#5f8f3e", "#1f5a2a", "#a7a75a", "#d2b98a",
                  "#d9cf7c", "#9fc29a", "#4f7d6a", "#e9dcae", "#6fb3a2", "#2f7a4a", "#a89a88", "#8fa065", "#2b6b4f")
# pisos térmicos (°C): cálido ≥ 22,5 (< 1.000 m), templado 17-22,5, frío 11,5-17, páramo 6-11,5, superpáramo 3-6, nival
PISOS_T = (22.5, 17.0, 11.5, 6.0, 3.0)


def biomas(T, P, twi, V, z, S, mar, lago, rios, area, dx, p):
    """Bioma de cada celda (índice de BIOMAS).
    Piso cálido según la lluvia: < 700 mm matorral xerófilo, < 1.600 mm bosque seco, más húmedo selva; en llano y con
    lluvia media, sabana, e inundable si el suelo se encharca. Templado y frío: bosque subandino y andino (matorral de
    montaña si la cobertura es rala). Páramo, superpáramo y nival por temperatura. Encima: manglares y playas en la
    costa de mar, humedales donde el agua se estanca, bosques de galería a lo largo de los ríos grandes de las tierras
    secas y abiertas, y roca donde casi no hay plantas."""
    from scipy.ndimage import distance_transform_edt, binary_dilation
    Pmm = np.asarray(P, np.float64) * 1000.0 * np.ones(z.shape)
    T = np.asarray(T, np.float64)
    c1, c2, c3, c4, c5 = PISOS_T
    b = np.full(z.shape, 3, np.uint8)
    calido = T >= c1
    b[(T >= c2) & ~calido] = 5
    b[(T >= c3) & (T < c2)] = 4
    b[((T >= c2) | (T >= c3)) & (T < c1) & (V < 0.4)] = 16                 # matorral de montaña: cobertura rala
    b[(T < c3) & (T >= c4)] = 3
    b[(T < c4) & (T >= c5)] = 2
    b[T < c5] = 1
    llano = S < 0.035
    b[calido] = 6
    b[calido & (Pmm < 1600)] = 7
    b[calido & (Pmm < 700)] = 8
    # sabana: llanuras con lluvia media, y toda tierra caliente de cobertura rala (abierta) que no sea desierto
    sab = (calido & llano & (Pmm >= 900) & (Pmm < 2600) & (V < 0.8)) | (calido & (V < 0.4) & (Pmm >= 700))
    b[sab] = 9
    b[sab & (twi >= p.twi_humedal - 1.0)] = 10
    # humedales: el agua se estanca (TWI alto y terreno plano), en cualquier piso con plantas
    hum = (twi >= p.twi_humedal + 0.5) & (S < 0.02) & (T >= c4) & (V >= 0.25)
    b[hum] = 13
    # bosque de galería: a lo largo de los ríos grandes (> 2 km²) en las tierras cálidas secas o abiertas
    grandes = rios & (area > 2e6)
    if grandes.any():
        cerca = binary_dilation(grandes, iterations=max(1, int(round(25.0 / dx))))
        b[cerca & np.isin(b, (7, 8, 9, 10))] = 14
    # selva inundable: la llanura aluvial de los ríos grandes (> 20 km² de cuenca) en tierra caliente y húmeda, hasta
    # 3 m sobre el río y 1,5 km de él, llana y con plantas. Es bosque (várzea): el humedal (ciénaga) queda solo en los
    # bajos, donde el terreno está más de 25 cm bajo su entorno (~60 m). Antes toda la llanura salía como humedal, con
    # el borde recto del fondo del valle
    rios_ll = rios & (area > 2e7)
    if rios_ll.any():
        from scipy.ndimage import gaussian_filter
        d_r, (ir, jr) = distance_transform_edt(~rios_ll, return_indices=True)
        llanura = (calido & (d_r * dx < 1500.0) & (z - z[ir, jr] < 3.0) & (S < 0.02) & (V >= 0.4) &
                   np.isin(b, (6, 13)))
        del d_r, ir, jr
        # bajo: un hueco cerrado (lo que rellena un cierre morfológico de ~60 m), no el pie de una ladera: comparar con
        # el promedio de alrededor marcaba como bajo todo el borde del fondo del valle (franjas de humedal)
        from scipy.ndimage import grey_closing
        k_ = max(3, int(round(60.0 / dx)) | 1)
        bajo = (grey_closing(np.asarray(z, np.float64), size=(k_, k_)) - z) > 0.25
        b[llanura] = 17
        b[llanura & bajo] = 13
    # roca: casi sin plantas (salvo el matorral xerófilo, que es ralo por naturaleza, y la alta montaña)
    b[(V < 0.12) & ~np.isin(b, (1, 2, 8))] = 15
    # costa de mar: manglar en lo bajo y húmedo, playa en la franja de arena
    if not p.continental and not p.agua_dulce and mar.any():
        dm = distance_transform_edt(~mar) * dx
        alto = z - p.nivel_mar
        costa = calido & ~mar & (alto < 3.0) & (dm < 400.0)
        b[costa & (twi >= p.twi_humedal - 2.0) & (V >= 0.25) & (S < 0.03)] = 11
        b[~mar & (alto < 2.0) & (dm < 60.0) & (S < 0.08) & (b != 11) & (T >= c3)] = 12
    b[mar | lago] = 0
    return b


def cobertura(V, T, twi, z, mar, lago, p):
    """Clase de cobertura (índices de COBERTURAS) a partir de V, temperatura y humedad."""
    c = np.full(z.shape, 3, dtype=np.uint8)                       # pastizal / páramo
    c[V >= 0.4] = 4                                               # matorral
    c[(V >= 0.65) & (T >= p.T_bosque)] = 5                        # bosque (bajo el límite de árboles)
    c[V < 0.15] = 1                                               # roca / suelo desnudo
    c[T < 0.0] = 2                                                # nieve
    bajo = (z - p.nivel_mar < p.humedal_altura) if not p.continental else (twi >= p.twi_humedal + 1.5)
    hum = bajo & (twi >= p.twi_humedal) & (V >= 0.3)
    c[hum] = 6                                                    # humedal / manglar
    c[mar | lago] = 0                                             # agua
    return c


def _pendiente_receptor(zf, rec, dist):
    zr = zf.ravel()
    return np.where(rec != np.arange(zr.size), (zr - zr[rec]) / dist, 0.0)


def _vegetacion_final(z, P, E, espesor, p, levantado, bloques, geo, borde):
    """Vegetación, cobertura y temperatura sobre el relieve final."""
    if not p.vegetacion:
        return {}
    ny, nx = z.shape
    base = borde if p.sedimentos else borde | (z <= p.nivel_mar)
    zf = _priority_flood(z, base, 1e-6)
    rec, dist = _receptores(zf, base, p.dx)
    stack = np.argsort(zf.ravel(), kind="stable")
    A = _acumular(stack, rec, np.full(ny * nx, p.dx * p.dx)).reshape(ny, nx)
    S = _pendiente_receptor(zf, rec, dist).reshape(ny, nx)
    clase = litologia(z, p, levantado, espesor if p.sedimentos else None, bloques, geo)[1]
    mar, lago = z <= p.nivel_mar, zf > z + LAGO_MIN_VEG
    V, T, twi = vegetacion_mapa(z, P, A, S, E, clase, mar, lago, p)
    return {"vegetacion": V, "cobertura": cobertura(V, T, twi, z, mar, lago, p), "temperatura": T}


def indice_glacial(t, p) -> float:
    """Índice glacial g(t) en [0, 1] (0 = interglacial como hoy, 1 = máximo glacial).
    Diente de sierra como los ciclos del Cuaternario: enfriamiento lento durante el 90 % del
    ciclo y deshielo rápido en el 10 % final; la intensidad de cada ciclo varía al azar.
    El final de la simulación cae siempre en un interglacial."""
    if not p.ciclos_clima or p.periodo_clima <= 0:
        return 0.0
    antes = (p.tiempo_total - t) / p.periodo_clima          # ciclos antes del final
    ciclo = int(math.floor(antes))
    q = 1.0 - (antes - ciclo)                                 # fase dentro del ciclo, 0..1
    g = q / 0.9 if q < 0.9 else (1.0 - q) / 0.1
    fuerza = 0.6 + 0.4 * np.random.default_rng(p.semilla_clima * 1000 + ciclo).random()
    return float(np.clip(g * fuerza, 0.0, 1.0))


def simular(z0: np.ndarray, p: Parametros | None = None, n_capturas: int = 12,
            verbose: bool = True, progreso=None, *, fijar_bordes: bool = False, geo=None, bloques=None,
            espesor0=None, levantado0=None, aporte_Q=None, bordes_abiertos=None) -> Resultado:
    """Evoluciona el terreno z0 según los parámetros p.
    progreso: función opcional f(paso, pasos) llamada en cada paso (barras de avance, apps).

    Opciones para simular un bloque de un dominio mayor (simular_multiescala):
      fijar_bordes : los bordes quedan a su cota inicial (no se vuelven mar)
      geo, bloques : geometría tectónica y máscara de roca dura ya calculadas
      espesor0     : espesor inicial de sedimento [m];  levantado0: levantamiento ya acumulado [m]
      aporte_Q     : caudal que entra al bloque desde afuera [m³/año] por celda (plano)
      bordes_abiertos: (sur, norte, oeste, este) lados con borde abierto; por defecto los cuatro en un mapa
                     continental con p.borde_abierto (y ninguno en una isla o con fijar_bordes)
    """
    p = p or Parametros()
    t0 = time.time()
    z = np.ascontiguousarray(z0, dtype=np.float64).copy()
    ny, nx = z.shape
    borde = _mascara_borde(ny, nx)
    if not p.continental and not fijar_bordes:   # isla: los bordes son mar; continente: su cota inicial
        z[borde] = np.minimum(z[borde], p.nivel_mar)
    aporte_qs = None
    salida = borde
    if p.continental and p.rios_paso and not fijar_bordes:
        # ríos de paso: el valle regional por donde cruzan y el agua y el sedimento que traen de afuera
        z = valle_rios_paso(z, p)
        ent = rios_de_paso((ny, nx), p)
        if ent:
            ap = np.zeros(ny * nx) if aporte_Q is None else np.asarray(aporte_Q, np.float64).ravel().copy()
            aporte_qs = np.zeros(ny * nx)
            for e in ent:
                ap[e["k"]] += e["Q_anual"]
                aporte_qs[e["k"]] += e["Qs_anual"]
            aporte_Q = ap
            salida = _salidas(borde, _aporte_entradas(ent, ny * nx), p.dx)
    interior = ~borde
    if bordes_abiertos is None:
        bordes_abiertos = (True,) * 4 if (p.continental and p.borde_abierto and not fijar_bordes) else (False,) * 4
    abierto = any(bordes_abiertos)
    piso_borde = np.maximum(z, p.nivel_mar + 0.05) if abierto else None     # el borde no baja de su cota inicial
    pasos = max(1, int(math.ceil(p.tiempo_total / p.dt)))
    dt = p.tiempo_total / pasos
    peso = np.full(ny * nx, p.dx * p.dx)
    captura_en = set(np.unique(np.linspace(0, pasos, n_capturas).round().astype(int)).tolist())

    tiempos, historia = [], []
    serie = {"t": [], "z_media": [], "z_max": [], "area_emergida": [], "tasa_erosion": [],
             "vol_erosionado": [], "vol_depositado": [], "vol_exportado": [], "nivel_mar": [], "factor_lluvia": []}
    espesor = np.zeros(ny * nx) if espesor0 is None else np.asarray(espesor0, np.float64).ravel().copy()
    clima = {"nm": p.nivel_mar, "fP": 1.0}
    acum = {"ero": 0.0, "dep": 0.0, "exp": 0.0}

    def registrar(paso, z, tasa):
        tierra = z > p.nivel_mar
        serie["t"].append(paso * dt)
        serie["z_media"].append(float(z[tierra].mean()) if tierra.any() else 0.0)
        serie["z_max"].append(float(z.max()))
        serie["area_emergida"].append(float(tierra.sum() * p.dx * p.dx / 1e6))
        serie["tasa_erosion"].append(tasa)
        serie["vol_erosionado"].append(acum["ero"] / 1e9)
        serie["vol_depositado"].append(acum["dep"] / 1e9)
        serie["vol_exportado"].append(acum["exp"] / 1e9)
        serie["nivel_mar"].append(clima["nm"])
        serie["factor_lluvia"].append(clima["fP"])
        if paso in captura_en:
            tiempos.append(paso * dt)
            historia.append(z.astype(np.float32))

    if bloques is None and p.litologia == "bloques":
        bloques = mascara_bloques(ny, p.fraccion_dura, semilla=p.semilla_litologia, nx=nx)
    Pmapa = precipitacion(z, p)
    geo = geo if geo is not None else tectonica(z.shape, p)
    Udt = geo["U"] * dt * interior            # los bordes (sifón) no se levantan
    hay_U = bool(np.any(Udt != 0))
    levantado = np.zeros(z.shape) if levantado0 is None else np.asarray(levantado0, np.float64).copy()
    aporte = None if aporte_Q is None else np.asarray(aporte_Q, np.float64).ravel()
    E_celda = np.zeros(z.shape)                # tasa de erosión fluvial del paso anterior [m/año]
    V = np.zeros(z.shape)
    registrar(0, z, 0.0)
    for paso in range(1, pasos + 1):
        z_antes = z.copy()
        g = indice_glacial((paso - 0.5) * dt, p)
        nm = p.nivel_mar - p.variacion_mar * g          # nivel del mar de este paso
        fP = 1.0 - p.amplitud_lluvia * g                # en los glaciales llueve menos
        clima.update(nm=nm, fP=fP)
        if p.lluvia == "orografica" and p.P_mapa is None and paso % max(1, p.cada_lluvia) == 0:
            Pmapa = precipitacion(z, p)
        Kmapa, clase = litologia(z, p, levantado, espesor if p.sedimentos else None, bloques, geo)
        Dmapa = np.full(z.shape, p.D)
        if hay_U:
            z += Udt
            levantado += Udt
        if abierto:                                   # el borde sube con el interior antes de erosionar y difundir
            _borde_abierto(z, bordes_abiertos, salida, p.dx, piso=piso_borde)
        if p.sedimentos:
            base = salida                     # el agua y el sedimento viajan también por el mar
        else:
            base = salida | (z <= nm)
        zf = _priority_flood(z, base, 1e-6)
        if p.rellenar_lagos and not p.sedimentos:
            z = zf
        rec, dist = _receptores(zf, base, p.dx)
        stack = np.argsort(zf.ravel(), kind="stable")
        w_agua = peso * Pmapa.ravel() * fP
        if aporte is not None:
            w_agua = w_agua + aporte * fP
        Q = _acumular(stack, rec, w_agua)
        del w_agua
        Pmed = float(Pmapa.mean()) * fP
        if p.vegetacion:
            A_cel = _acumular(stack, rec, peso).reshape(ny, nx)
            S_cel = _pendiente_receptor(zf, rec, dist).reshape(ny, nx)
            V, Tmapa, twi = vegetacion_mapa(z, Pmapa * fP, A_cel, S_cel, E_celda, clase, z <= nm,
                                            zf > z + 1e-3, p)   # en la dinámica, igual que siempre: los charcos
                                            # sin plantas se erosionan más y se drenan (con 0,1 m quedaban lagos)
            Kmapa = Kmapa * np.exp(-p.efecto_veg_K * (V - 0.5))
            Dmapa = p.D * np.maximum(1.0 + p.efecto_veg_D * (V - 0.5), 0.0)
        zplano = z.ravel().copy()
        z_pre = zplano.copy()
        _erosion_fluvial(zplano, stack, rec, dist, Q, Kmapa.ravel(), p.m, p.n, dt, nm)
        E_celda = (np.maximum(z_pre - zplano, 0.0) / dt).reshape(ny, nx)
        if p.sedimentos:
            erosion = z_pre - zplano
            acum["ero"] += float(erosion.sum()) * p.dx * p.dx
            dep_paso = np.zeros(ny * nx)
            entra = np.zeros(ny * nx)
            qs_entra = np.zeros(ny * nx) if aporte_qs is None else aporte_qs * dt
            acum["exp"] += _sedimentos(zplano, zf.ravel(), z_pre, erosion, stack, rec, dist, Q / Pmed,
                                       p.G, p.dx, nx, nm, p.h_delta, p.L_mar, dep_paso, entra, qs_entra)
            _sedimentar_lagos(zplano, dep_paso, zf.ravel(), z_pre, nm, ny, nx, entra)
            acum["dep"] += float(dep_paso.sum()) * p.dx * p.dx
            # la erosión retira primero la cobertura de sedimento, luego la roca
            espesor = np.maximum(espesor + dep_paso - np.maximum(erosion, 0.0), 0.0)
            z = zplano.reshape(ny, nx)
            z_pre_dif = z.copy()
            _difusion_implicita(z, borde, Dmapa, z <= nm, p.D_mar, dt, p.dx)
            # lo que la difusión trae es sedimento; lo que se lleva sale primero de la cobertura
            espesor = np.maximum(espesor + (z - z_pre_dif).ravel(), 0.0)
        else:
            z = zplano.reshape(ny, nx)
            _difusion_implicita(z, base, Dmapa, base, 0.0, dt, p.dx)
        if abierto:                                   # el borde sigue al terreno de adentro (sin despeñadero)
            _borde_abierto(z, bordes_abiertos, salida, p.dx, piso=piso_borde)
        tasa = float(np.mean(np.maximum(z_antes + Udt - z, 0.0)) / dt)
        registrar(paso, z, tasa)
        if progreso is not None:
            progreso(paso, pasos)
        if verbose and (paso % max(1, pasos // 10) == 0 or paso == pasos):
            print(f"\r  paso {paso}/{pasos}  t={paso*dt/1e3:,.0f} ka  z_max={z.max():.0f} m", end="")
    if verbose:
        print(f"\n  listo en {time.time()-t0:.1f} s")
    return Resultado(z=z, z0=z0.copy(), params=p, tiempos=np.array(tiempos),
                     historia=np.array(historia), serie={k: np.array(v) for k, v in serie.items()},
                     segundos=time.time() - t0,
                     sedimento=espesor.reshape(ny, nx) if p.sedimentos else None,
                     precipitacion=Pmapa,
                     litologia=litologia(z, p, levantado, espesor if p.sedimentos else None, bloques, geo)[1],
                     levantamiento=geo["U"], levantado=levantado,
                     **_vegetacion_final(z, Pmapa, E_celda, espesor, p, levantado, bloques, geo, salida))


# ----------------------------------------------------------------------------
# Multirresolución: dominios más grandes que la memoria de una sola pasada
# ----------------------------------------------------------------------------
LIMITE_DIRECTO = 2_500_000      # celdas: por encima se simula por multirresolución
CELDAS_BASE = 1_200_000         # tamaño de la malla gruesa de la primera etapa
BYTES_CELDA_DIRECTO = 360       # memoria por celda de una simulación directa
BYTES_CELDA_FINO = 170          # memoria por celda (malla fina) en la etapa de refinamiento y análisis


def plan_multiescala(ny: int, nx: int, celdas_base: int = CELDAS_BASE) -> dict | None:
    """Decide si hace falta multirresolución y con qué factor. None = simulación directa."""
    if ny * nx <= LIMITE_DIRECTO:
        return None
    f = max(2, math.ceil(math.sqrt(ny * nx / celdas_base)))
    nyc, nxc = math.ceil(ny / f), math.ceil(nx / f)
    return {"factor": f, "ny_base": nyc, "nx_base": nxc, "ny": nyc * f, "nx": nxc * f}


def _ampliar(a, f, orden=1):
    """Interpola una malla gruesa a una f veces más fina (centros de celda alineados)."""
    from scipy.ndimage import zoom
    return zoom(np.asarray(a, np.float64), f, order=orden, mode="nearest", grid_mode=True)


def _rampa_bloque(alto, ancho, margen, toca):
    """Peso para mezclar bloques: 1 en el núcleo y baja a 0 en la mitad exterior del margen
    (los bordes del bloque, que quedan fijos, no se usan). 'toca' = (sur, norte, oeste, este)
    indica qué lados son borde del dominio (allí no hay margen)."""
    def eje(n, a_ini, a_fin):
        d = np.arange(n, dtype=np.float32)
        w = np.ones(n, np.float32)
        h = margen / 2
        if not a_ini:
            w = np.minimum(w, np.clip((d - h) / max(h, 1), 0, 1))
        if not a_fin:
            w = np.minimum(w, np.clip((n - 1 - d - h) / max(h, 1), 0, 1))
        return w
    return eje(alto, toca[0], toca[1])[:, None] * eje(ancho, toca[2], toca[3])[None, :]


def simular_multiescala(terreno: dict, p: Parametros, factor: int, refinamiento: float = 0.1,
                        bloque: int = 1024, margen: int | None = None, detalle: float = 0.35,
                        n_capturas: int = 12, progreso=None, verbose: bool = False) -> Resultado:
    """
    Simulación en dos etapas para dominios grandes:

      1) Toda la isla con celdas 'factor' veces más grandes (p.dx·factor) durante p.tiempo_total.
         Aquí se forman la red de drenaje principal, los valles y las cuencas.
      2) El relieve se interpola a la malla fina y se le suma detalle fractal de escala menor que
         una celda gruesa, con amplitud proporcional al desnivel local (las llanuras siguen planas).
         Después evoluciona 'refinamiento'·tiempo_total más con celdas de p.dx, por bloques de
         'bloque' celdas con 'margen' celdas de solape. Por los bordes de cada bloque entra el
         caudal que la red gruesa trae desde afuera, así los ríos grandes no se cortan entre
         bloques. Los bloques se mezclan con pesos que bajan en el solape.

    terreno: argumentos de terreno_inicial para la malla gruesa (N, nx, forma, altura, semilla...).
    progreso(f): f de 0 a 1.
    """
    t0 = time.time()
    f = int(factor)
    aviso = progreso or (lambda x, texto=None: None)
    pc = replace(p, dx=p.dx * f)
    z0c = terreno_inicial(**terreno)
    nyc, nxc = z0c.shape
    NY, NX = nyc * f, nxc * f
    resc = simular(z0c, pc, n_capturas=n_capturas, verbose=verbose,
                   progreso=lambda a, b: aviso(0.45 * a / b, "Etapa 1: red de drenaje en malla gruesa"))

    # red gruesa: caudal que entra a cada bloque desde afuera
    bc = _mascara_borde(nyc, nxc) | (resc.z <= p.nivel_mar)
    zfc = _priority_flood(resc.z, bc, 1e-6)
    recc, _ = _receptores(zfc, bc, pc.dx)
    stc = np.argsort(zfc.ravel(), kind="stable")
    wc = pc.dx ** 2 * np.asarray(resc.precipitacion, float).ravel()
    for e in rios_de_paso((nyc, nxc), pc):                # el río de paso también entra a los bloques finos
        wc[e["k"]] += e["Q_anual"]
    Qc = _acumular(stc, recc, wc)
    del zfc, stc

    # malla fina inicial: relieve interpolado + detalle fractal
    aviso(0.46, "Interpolando a la malla fina")
    z_ini = _ampliar(resc.z, f, 3)
    gy, gx = np.gradient(resc.z, pc.dx)
    desnivel = _ampliar(np.hypot(gx, gy) * pc.dx, f, 1)          # desnivel típico dentro de una celda gruesa
    del gy, gx
    z_ini += detalle * desnivel * ruido_fractal(NY, 2.3, p.semilla_litologia + 101, NX, corte=1.0 / (2 * f))
    del desnivel
    tierra0 = _ampliar(resc.z > p.nivel_mar, f, 0) > 0.5
    z_ini = np.where(tierra0, np.maximum(z_ini, p.nivel_mar + 0.05), np.minimum(z_ini, p.nivel_mar - 0.05))
    del tierra0
    P_fino = _ampliar(resc.precipitacion, f, 1).astype(np.float32)
    esp_fino = _ampliar(resc.sedimento, f, 1).astype(np.float32) if resc.sedimento is not None else None
    lev_fino = _ampliar(resc.levantado, f, 1).astype(np.float32) if resc.levantado is not None else None
    bloques = None
    if p.litologia == "bloques":
        r = _ampliar(ruido_fractal(nyc, 3.2, p.semilla_litologia, nxc), f, 1)
        r += 0.15 * ruido_fractal(NY, 2.6, p.semilla_litologia + 3, NX, corte=1.0 / (2 * f))
        bloques = r > np.quantile(r[::7, ::7], 1 - p.fraccion_dura)
        del r

    # acumuladores de la mezcla
    z_suma = np.zeros((NY, NX), np.float64)
    w_suma = np.zeros((NY, NX), np.float32)
    w_mejor = np.zeros((NY, NX), np.float32)
    suma = {k: np.zeros((NY, NX), np.float32) for k in ("sedimento", "vegetacion", "temperatura", "levantamiento",
                                                         "levantado")}
    clase = {"litologia": np.zeros((NY, NX), np.int8), "cobertura": np.zeros((NY, NX), np.uint8)}
    hay = {}

    margen = margen or max(64, 3 * f)
    margen = int(math.ceil(margen / f) * f)
    bloque = max(int(math.ceil(bloque / f) * f), 4 * f)
    pt = replace(p, tiempo_total=max(refinamiento * p.tiempo_total, 3 * p.dt), ciclos_clima=False,
                 lluvia="uniforme")
    filas = list(range(0, NY, bloque))
    cols = list(range(0, NX, bloque))
    total, hechos = len(filas) * len(cols), 0
    for i0 in filas:
        for j0 in cols:
            a0, a1 = max(0, i0 - margen), min(NY, i0 + bloque + margen)
            b0, b1 = max(0, j0 - margen), min(NX, j0 + bloque + margen)
            sl = (slice(a0, a1), slice(b0, b1))
            h, w = a1 - a0, b1 - b0
            # caudal que entra por los bordes: celdas gruesas de afuera que drenan hacia adentro
            ci0, ci1, cj0, cj1 = a0 // f, a1 // f, b0 // f, b1 // f
            aporte = np.zeros(h * w)
            zt = z_ini[sl]
            interior = ~_mascara_borde(h, w)
            ii, jj = np.divmod(np.arange(nyc * nxc), nxc)
            dentro = (ii >= ci0) & (ii < ci1) & (jj >= cj0) & (jj < cj1)
            donantes = np.nonzero(~dentro & dentro[recc] & (recc != np.arange(nyc * nxc)))[0]
            for c in donantes:
                r = recc[c]
                ri, rj = divmod(int(r), nxc)
                bi, bj = ri * f - a0, rj * f - b0
                sub = zt[bi:bi + f, bj:bj + f]
                msk = interior[bi:bi + f, bj:bj + f]
                if not msk.any():
                    continue
                cand = np.where(msk, sub, np.inf)
                k = np.unravel_index(int(np.argmin(cand)), cand.shape)
                aporte[(bi + k[0]) * w + bj + k[1]] += Qc[c]
            del ii, jj, dentro
            geo = tectonica((h, w), p, a0, b0, (NY, NX))
            pb = replace(pt, P_mapa=P_fino[sl].astype(np.float64))
            abiertos = (a0 == 0, a1 == NY, b0 == 0, b1 == NX) if (p.continental and p.borde_abierto) else None
            rb = simular(zt, pb, n_capturas=2, verbose=False, fijar_bordes=True, geo=geo, bordes_abiertos=abiertos,
                         bloques=None if bloques is None else bloques[sl],
                         espesor0=None if esp_fino is None else esp_fino[sl],
                         levantado0=None if lev_fino is None else lev_fino[sl], aporte_Q=aporte,
                         progreso=lambda a, b: aviso(0.47 + 0.43 * (hechos + a / b) / total,
                                                     f"Etapa 2: refinando bloque {hechos + 1} de {total}"))
            peso = _rampa_bloque(h, w, margen, (a0 == 0, a1 == NY, b0 == 0, b1 == NX))
            z_suma[sl] += rb.z * peso
            w_suma[sl] += peso
            for k in suma:
                v = getattr(rb, k)
                if v is not None:
                    hay[k] = True
                    suma[k][sl] += (v * peso).astype(np.float32)
            mejor = peso > w_mejor[sl]
            for k in clase:
                v = getattr(rb, k)
                if v is not None:
                    hay[k] = True
                    clase[k][sl][mejor] = v[mejor]
            w_mejor[sl] = np.maximum(w_mejor[sl], peso)
            hechos += 1
            del rb, geo, pb, aporte
    w_suma = np.maximum(w_suma, 1e-6)
    z = z_suma / w_suma
    del z_suma
    out = {k: (suma[k] / w_suma) if hay.get(k) else None for k in suma}
    del suma
    # capturas: las de la malla gruesa y el resultado fino reducido a esa malla
    fin = z[:nyc * f, :nxc * f].reshape(nyc, f, nxc, f).mean(axis=(1, 3)).astype(np.float32)
    historia = np.concatenate([resc.historia[:-1], fin[None]], axis=0)
    tiempos = np.r_[resc.tiempos[:-1], p.tiempo_total + pt.tiempo_total]
    res = Resultado(z=z, z0=_ampliar(z0c, f, 3), params=replace(p, tiempo_total=p.tiempo_total + pt.tiempo_total),
                    tiempos=tiempos, historia=historia, serie=resc.serie, segundos=time.time() - t0,
                    sedimento=out["sedimento"], precipitacion=P_fino, litologia=clase["litologia"] if hay.get("litologia") else None,
                    levantamiento=out["levantamiento"], vegetacion=out["vegetacion"],
                    cobertura=clase["cobertura"] if hay.get("cobertura") else None,
                    temperatura=out["temperatura"], levantado=out["levantado"],
                    info={"multiescala": {"factor": f, "dx_base": pc.dx, "malla_base": [nyc, nxc],
                                          "bloques": total, "bloque": bloque, "margen": margen,
                                          "refinamiento_anios": pt.tiempo_total}})
    aviso(0.9, "Simulación terminada")
    return res


# ----------------------------------------------------------------------------
# Hidrología: cauces con ancho y profundidad, lagos, nivel freático, regímenes y crecientes
# ----------------------------------------------------------------------------
CN_COBERTURA = (100, 88, 90, 74, 68, 60, 85)   # número de curva SCS por clase de COBERTURAS
REGIMENES = ("sin cauce", "efímero", "intermitente", "perenne")
CLASES_AGUA = ("tierra", "mar", "lago", "río", "humedal / suelo saturado", "inundable")
COLORES_AGUA = ("#00000000", "#5b8fc7", "#3f7fd0", "#1f4fbf", "#58a89a", "#e8a33d")


@nb.njit(cache=True)
def _celda_drenaje(stack, rec, canal):
    """Índice de la celda de cauce a la que drena cada celda (la propia si es cauce)."""
    n = stack.size
    dren = np.empty(n, dtype=np.int64)
    for idx in range(n):
        k = stack[idx]
        r = rec[k]
        if canal[k] or r == k:
            dren[k] = k
        else:
            dren[k] = dren[r]
    return dren


@nb.njit(cache=True)
def _max_aguas_arriba(stack, rec, z):
    """Cota máxima de la cuenca aguas arriba de cada celda."""
    n = stack.size
    zm = z.copy()
    for idx in range(n - 1, -1, -1):
        k = stack[idx]
        r = rec[k]
        if r != k and zm[k] > zm[r]:
            zm[r] = zm[k]
    return zm


@nb.njit(cache=True)
def _pendiente_tramo(rec, z, dist, pasos):
    """Pendiente media de los siguientes 'pasos' tramos aguas abajo (suaviza la pendiente del cauce)."""
    n = z.size
    S = np.zeros(n)
    for k in range(n):
        c = k
        L = 0.0
        for _ in range(pasos):
            r = rec[c]
            if r == c:
                break
            L += dist[c]
            c = r
        if L > 0:
            S[k] = (z[k] - z[c]) / L
    return S


def hidrologia(z, dx: float, P, nivel_mar: float = 0.0, continental: bool = False, cobertura=None,
               litologia=None, periodo_retorno: float = 100.0, duracion_h: float = 6.0,
               estacionalidad: float = 0.3, n_manning: float = 0.035, umbral_m2: float | None = None,
               aporte_Q=None) -> dict:
    """
    Capas de agua sobre el relieve final (ver la ayuda de la app para las ecuaciones):

      caudal_m3s       caudal medio anual Q [m³/s]
      ancho_cauce      W = 5·Q^0.5 [m]        (geometría hidráulica, Leopold y Maddock 1953)
      prof_cauce       H = 0.3·Q^0.4 [m]
      regimen          0 sin cauce, 1 efímero, 2 intermitente, 3 perenne
      lago_prof        profundidad del agua en depresiones cerradas [m]
      freatico_prof    profundidad del nivel freático [m] (TOPMODEL en estado estacionario)
      lluvia_tormenta  lluvia de diseño del periodo de retorno pedido [mm]
      escorrentia_mm   lluvia que escurre (número de curva SCS) [mm]
      caudal_pico_m3s  caudal pico de la creciente en los cauces [m³/s]
      inundacion_m     profundidad del agua en la creciente [m] (método HAND)
      agua             clase: 0 tierra, 1 mar, 2 lago, 3 río, 4 humedal, 5 inundable
    Más 'resumen' con cifras globales y 'lagos' (máscara etiquetada).
    """
    from scipy.ndimage import distance_transform_edt, label

    z = np.ascontiguousarray(z, dtype=np.float64)
    ny, nx = z.shape
    n = ny * nx
    Pm = np.broadcast_to(np.asarray(P, float), z.shape)
    nm = float(z.min()) - 0.01 if continental else nivel_mar
    mar = z <= nm
    borde = _salidas(_mascara_borde(ny, nx), aporte_Q, dx)
    base = borde | mar
    zf = _priority_flood(z, base, 1e-6)
    rec, dist = _receptores(zf, base, dx)
    stack = np.argsort(zf.ravel(), kind="stable")
    extra = np.zeros(n) if aporte_Q is None else np.asarray(aporte_Q, float).ravel()   # ríos de paso [m³/año]
    A = _acumular(stack, rec, np.full(n, dx * dx) + extra / max(float(np.mean(Pm)), 1e-6))
    Q = _acumular(stack, rec, (dx * dx * Pm).ravel().copy() + extra) / _SEG_ANIO
    zr = zf.ravel()
    S = np.where(rec != np.arange(n), (zr - zr[rec]) / dist, 0.0)
    canal = (A >= (umbral_m2 or umbral_rios_m2(dx))) & ~base.ravel()
    out = {"caudal_m3s": Q.reshape(ny, nx).astype(np.float32)}

    # --- cauces ---------------------------------------------------------------
    W = np.where(canal, 5.0 * Q ** 0.5, 0.0)
    H = np.where(canal, 0.3 * Q ** 0.4, 0.0)
    out["ancho_cauce"] = W.reshape(ny, nx).astype(np.float32)
    out["prof_cauce"] = H.reshape(ny, nx).astype(np.float32)

    # --- lagos -----------------------------------------------------------------
    lago = (zf - z) > 0.1
    lago &= ~mar
    out["lago_prof"] = np.where(lago, zf - z, 0.0).astype(np.float32)
    etiquetas, n_lagos = label(lago)

    # --- nivel freático (TOPMODEL estacionario) ----------------------------------
    # déficit de saturación local: D_i = m·ln(T0·tanβ_i / (R·a_i));  profundidad = D_i / θ
    zdren = _z_drenaje(stack, rec, zr, canal)
    hand = (zr - zdren).reshape(ny, nx)
    a = A / dx
    tanb = np.maximum(S, 1e-4)
    R = 0.25 * Pm.ravel()                    # recarga: un cuarto de la lluvia se infiltra hasta el acuífero
    m_t, theta, T0 = 2.0, 0.15, 5000.0       # [m], porosidad drenable, transmisividad saturada [m²/año]
    deficit = m_t * np.log(np.maximum(T0 * tanb, 1e-9) / np.maximum(R * a, 1e-9))
    wt = np.clip(deficit / theta, 0.0, None).reshape(ny, nx)
    wt = np.minimum(wt, np.maximum(hand, 0.0))
    wt[mar | lago] = 0.0
    out["freatico_prof"] = wt.astype(np.float32)

    # --- régimen de los cauces ---------------------------------------------------
    Qmin = 0.005                             # m³/s (5 L/s): por debajo un cauce no sostiene flujo visible
    reg = np.zeros(n, np.uint8)
    reg[canal] = 1
    reg[canal & (Q >= Qmin)] = 2
    seco = Q * (1 - estacionalidad)
    reg[canal & (seco >= Qmin) & (wt.ravel() <= np.maximum(H, 0.3))] = 3
    out["regimen"] = reg.reshape(ny, nx)

    # --- creciente de diseño ------------------------------------------------------
    # lluvia máxima diaria media ~ 4.5 % de la lluvia anual; Gumbel con Cv = 0.35
    P24 = 0.045 * float(np.mean(Pm[~mar])) * 1000 if (~mar).any() else 45.0
    KT = -math.sqrt(6) / math.pi * (0.5772 + math.log(math.log(periodo_retorno / (periodo_retorno - 1))))
    Pd = P24 * (1 + KT * 0.35) * (duracion_h / 24) ** 0.3       # mm, curva IDF simplificada
    if cobertura is not None:
        CN = np.asarray(CN_COBERTURA, float)[np.asarray(cobertura, int)]
    else:
        CN = np.full(z.shape, 75.0)
    if litologia is not None:
        CN = CN + np.choose(np.clip(np.asarray(litologia, int), 0, 3), [0.0, 5.0, -6.0, -3.0])
    CN = np.clip(CN, 30, 100)
    Smax = 25400.0 / CN - 254.0
    Ia = 0.2 * Smax
    esc = np.where(Pd > Ia, (Pd - Ia) ** 2 / np.maximum(Pd - Ia + Smax, 1e-9), 0.0)
    esc[mar | lago] = Pd
    out["escorrentia_mm"] = esc.astype(np.float32)
    V = _acumular(stack, rec, (esc / 1000.0 * dx * dx).ravel().copy())       # volumen escurrido [m³]
    Lf = _longitud_flujo(stack, rec, dist)
    zmax = _max_aguas_arriba(stack, rec, zr)
    Sm = np.maximum((zmax - zr) / np.maximum(Lf, dx), 0.002)
    tc = 0.0195 * np.maximum(Lf, dx) ** 0.77 * Sm ** -0.385 / 60.0          # Kirpich [h]
    tp = duracion_h / 2 + 0.6 * tc                                         # tiempo al pico (SCS) [h]
    Qp = 0.749 * V / (tp * 3600.0)                                         # hidrograma triangular [m³/s]
    out["caudal_pico_m3s"] = np.where(canal, Qp, 0.0).reshape(ny, nx).astype(np.float32)
    Sc = np.maximum(_pendiente_tramo(rec, zr, dist, 8), 1e-4)
    Wf = np.maximum(W * np.maximum(Qp / np.maximum(Q, 1e-3), 1.0) ** 0.25, 1.0)
    h_cr = np.where(canal, (n_manning * Qp / (Wf * np.sqrt(Sc))) ** 0.6, 0.0)  # Manning, cauce ancho
    dren = _celda_drenaje(stack, rec, canal)
    prof = np.maximum(h_cr[dren] - (zr - zr[dren]), 0.0).reshape(ny, nx)
    prof[mar] = 0.0
    out["inundacion_m"] = prof.astype(np.float32)

    # --- clase de agua (para el mapa) -----------------------------------------------
    d_canal, (ic, jc) = distance_transform_edt(~canal.reshape(ny, nx), return_indices=True)
    superficie = (d_canal * dx <= 0.5 * W.reshape(ny, nx)[ic, jc]) & ~mar
    del d_canal, ic, jc
    agua = np.zeros(z.shape, np.uint8)
    agua[prof > 0.05] = 5
    agua[(wt < 0.25) & ~mar] = 4
    agua[superficie | canal.reshape(ny, nx)] = 3
    agua[lago] = 2
    agua[mar] = 1
    out["agua"] = agua
    tierra = ~mar
    km2 = dx * dx / 1e6
    out["resumen"] = {
        "periodo_retorno_anios": periodo_retorno, "duracion_h": duracion_h,
        "lluvia_tormenta_mm": round(Pd, 1), "lagos": int(n_lagos),
        "area_lagos_km2": round(float(lago.sum()) * km2, 3),
        "volumen_lagos_hm3": round(float(out["lago_prof"].sum()) * dx * dx / 1e6, 3),
        "area_inundable_km2": round(float((prof > 0.05).sum()) * km2, 3),
        "area_saturada_pct": round(100 * float(((wt < 0.25) & tierra).sum()) / max(int(tierra.sum()), 1), 1),
        "freatico_medio_m": round(float(wt[tierra].mean()) if tierra.any() else 0.0, 1),
        "caudal_max_m3s": round(float(Q[canal].max()) if canal.any() else 0.0, 2),
        "caudal_pico_max_m3s": round(float(Qp[canal].max()) if canal.any() else 0.0, 1),
        "km_cauces": {REGIMENES[k]: round(float((reg == k).sum()) * dx / 1000, 1) for k in (1, 2, 3)},
    }
    out["etiquetas_lagos"] = etiquetas
    return out


# ----------------------------------------------------------------------------
# Análisis: red hidrográfica, métricas fractales y capas derivadas
# ----------------------------------------------------------------------------
def analizar(z: np.ndarray, dx: float = 100.0, P=1.0, nivel_mar: float = 0.0,
             umbral_celdas: int | None = None, aporte_Q=None) -> dict:
    """
    Calcula capas derivadas útiles para ciencia de datos y métricas de la red.
    P puede ser un número o un mapa de lluvia [m/año] (p. ej. res.precipitacion).

    Capas (2D): area [m²], caudal [m³/año], pendiente [m/m], rios (bool),
                strahler (int), hand [m], twi, longitud_flujo [m], oceano (bool)
    Métricas  : relaciones de Horton, exponente de Hack, concavidad, dimensión fractal...
    """
    ny, nx = z.shape
    z = np.ascontiguousarray(z, dtype=np.float64)
    borde = _mascara_borde(ny, nx)
    oceano = z <= nivel_mar
    base = _salidas(borde, aporte_Q, dx) | oceano
    zf = _priority_flood(z, base, 1e-6)
    rec, dist = _receptores(zf, base, dx)
    stack = np.argsort(zf.ravel(), kind="stable")
    # ríos de paso (aporte_Q [m³/año] por celda): su cuenca de afuera cuenta como área equivalente
    Pmed_a = float(np.mean(np.broadcast_to(np.asarray(P, float), (ny, nx)))) or 1.0
    extra = np.zeros(ny * nx) if aporte_Q is None else np.asarray(aporte_Q, float).ravel()
    A = _acumular(stack, rec, np.full(ny * nx, dx * dx) + extra / Pmed_a)
    zr = zf.ravel()
    S = np.where(rec != np.arange(ny * nx), (zr - zr[rec]) / dist, 0.0)
    if umbral_celdas is None:            # umbral físico (área), independiente de la resolución
        umbral_celdas = umbral_rios_m2(dx) / (dx * dx)
    canal = (A >= umbral_celdas * dx * dx) & ~base.ravel()
    orden = _strahler(stack, rec, canal)
    L = _longitud_flujo(stack, rec, dist)
    hand = zr - _z_drenaje(stack, rec, zr, canal)
    twi = np.log((A / dx) / np.maximum(S, 1e-4))
    twi[base.ravel()] = np.nan

    capas = {
        "z": z,
        "area": A.reshape(ny, nx),
        "caudal": _acumular(stack, rec, dx * dx * np.broadcast_to(np.asarray(P, float), (ny, nx)).ravel().copy() + extra).reshape(ny, nx),
        "pendiente": S.reshape(ny, nx),
        "rios": canal.reshape(ny, nx),
        "strahler": orden.reshape(ny, nx),
        "hand": hand.reshape(ny, nx),
        "twi": twi.reshape(ny, nx),
        "longitud_flujo": L.reshape(ny, nx),
        "oceano": oceano,
        "receptor": rec.reshape(ny, nx),
    }

    # --- Horton: número de segmentos por orden ---
    ordenes, conteos = [], []
    fin_segmento = canal & ((rec == np.arange(ny * nx)) | ~canal[rec] | (orden[rec] != orden))
    for w in range(1, orden.max() + 1):
        c = int(np.sum(fin_segmento & (orden == w)))
        if c > 0:
            ordenes.append(w)
            conteos.append(c)
    Rb = float(10 ** -np.polyfit(ordenes, np.log10(conteos), 1)[0]) if len(ordenes) >= 3 else np.nan

    # --- Hack: L ~ A^h y concavidad: S ~ A^-theta (sobre celdas de canal) ---
    sel = canal & (L > 0)
    h = float(np.polyfit(np.log10(A[sel]), np.log10(L[sel]), 1)[0]) if sel.sum() > 10 else np.nan
    sel2 = canal & (S > 1e-5)
    theta = float(-np.polyfit(np.log10(A[sel2]), np.log10(S[sel2]), 1)[0]) if sel2.sum() > 10 else np.nan

    tierra = ~oceano
    zt = z[tierra]
    metricas = {
        "orden_max_strahler": int(orden.max()),
        "segmentos_por_orden": dict(zip(ordenes, conteos)),
        "razon_bifurcacion_Rb": Rb,
        "exponente_hack_h": h,
        "concavidad_theta": theta,
        "dimension_fractal_red": dimension_fractal(capas["rios"]),
        "densidad_drenaje_km_km2": float(canal.sum() * dx / 1e3 / max(tierra.sum() * dx * dx / 1e6, 1e-9)),
        "relieve_m": float(zt.max() - zt.min()) if zt.size else 0.0,
        "integral_hipsometrica": float((zt.mean() - zt.min()) / max(zt.max() - zt.min(), 1e-9)) if zt.size else 0.0,
        "area_emergida_km2": float(tierra.sum() * dx * dx / 1e6),
    }
    return {"capas": capas, "metricas": metricas, "umbral_celdas": umbral_celdas, "dx": dx}


def dimension_fractal(mascara: np.ndarray) -> float:
    """Dimensión de conteo de cajas (box-counting) de una máscara binaria."""
    N = min(mascara.shape)
    if mascara.sum() == 0:
        return float("nan")
    tam = 2 ** np.arange(1, int(np.log2(N)) - 1)
    cuentas = []
    for s in tam:
        M = (N // s) * s
        b = mascara[:M, :M].reshape(M // s, s, M // s, s).any(axis=(1, 3))
        cuentas.append(b.sum())
    return float(np.polyfit(np.log(1 / tam), np.log(cuentas), 1)[0])


# ----------------------------------------------------------------------------
# Visualización
# ----------------------------------------------------------------------------
def sombreado(z, dx=100.0, nivel_mar=0.0, exageracion=2.0, zmax=None):
    """Imagen RGB con relieve sombreado, tierra en colores hipsométricos y mar en azul."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import LightSource, LinearSegmentedColormap

    zmax = zmax or max(float(z.max()), nivel_mar + 1)
    cmap = LinearSegmentedColormap.from_list(
        "tierra", ["#5a8f4e", "#a3b86c", "#e3d79a", "#c49a6c", "#8c6a4f", "#f2efe9"])
    ls = LightSource(azdeg=315, altdeg=40)
    rgb = ls.shade(np.clip(z, nivel_mar, None), cmap=cmap, vert_exag=exageracion, dx=dx, dy=dx,
                   blend_mode="soft", vmin=nivel_mar, vmax=zmax)[..., :3]
    mar = z <= nivel_mar
    prof = np.clip((nivel_mar - z) / max(1.0, float(np.ptp(z)) * 0.3), 0, 1)
    agua = np.stack([0.42 - 0.25 * prof, 0.62 - 0.30 * prof, 0.80 - 0.25 * prof], -1)
    rgb[mar] = agua[mar]
    return rgb


def mostrar_terreno(ax, z, dx=100.0, rios=None, area=None, titulo="", nivel_mar=0.0, zmax=None):
    """Dibuja un mapa sombreado; opcionalmente superpone los ríos con grosor ~ log(área)."""
    ny, nx = z.shape
    ext = [0, nx * dx / 1e3, 0, ny * dx / 1e3]
    ax.imshow(sombreado(z, dx, nivel_mar, zmax=zmax), extent=ext, origin="lower")
    if rios is not None:
        alfa = np.zeros(z.shape)
        if area is not None:
            la = np.log10(np.where(rios, area, 1.0))
            lo, hi = la[rios].min() if rios.any() else 0, la.max()
            alfa[rios] = 0.35 + 0.65 * (la[rios] - lo) / max(hi - lo, 1e-9)
        else:
            alfa[rios] = 1.0
        capa = np.zeros(z.shape + (4,))
        capa[..., :3] = (0.08, 0.30, 0.75)
        capa[..., 3] = alfa
        ax.imshow(capa, extent=ext, origin="lower", interpolation="nearest")
    ax.set_title(titulo, fontsize=10)
    ax.set_xlabel("km")
    ax.set_ylabel("km")
    return ax


def vista_3d(ax, z, dx=100.0, nivel_mar=0.0, exageracion=2.0, paso=None, elev=45, azim=-60):
    """Superficie 3D con colores sombreados."""
    ny, nx = z.shape
    paso = paso or max(1, max(ny, nx) // 96)
    zz = z[::paso, ::paso]
    y, x = np.mgrid[0:ny:paso, 0:nx:paso] * dx / 1e3
    rgb = sombreado(z, dx, nivel_mar)[::paso, ::paso]
    ax.plot_surface(x, y, np.maximum(zz, nivel_mar) * exageracion / 1e3, facecolors=rgb,
                    rstride=1, cstride=1, linewidth=0, antialiased=False, shade=False)
    ax.set_box_aspect((nx / max(ny, nx), ny / max(ny, nx), 0.25))
    ax.view_init(elev=elev, azim=azim)
    ax.set_axis_off()
    return ax


# ----------------------------------------------------------------------------
# Exportación a GeoTIFF / GeoJSON (QGIS, ArcGIS, GDAL, rasterio, osmnx...)
# ----------------------------------------------------------------------------
CRS_DEFECTO = "EPSG:32618"             # WGS 84 / UTM 18N (cualquier CRS métrico sirve)
ORIGEN_DEFECTO = (500000.0, 500000.0)  # esquina suroeste del terreno en el CRS [m]
_ENTEROS = {"rios": "uint8", "oceano": "uint8", "strahler": "uint8", "litologia": "uint8", "cobertura": "uint8"}
_NODATA = -9999.0


def capas_exportables(res: Resultado, an: dict | None = None) -> dict:
    """Arma {nombre: array 2D} con todas las capas de un resultado (fila 0 = sur)."""
    p = res.params
    an = an or analizar(res.z, p.dx, res.precipitacion if res.precipitacion is not None else p.P, p.nivel_mar)
    c = an["capas"]
    d = {
        "elevacion": res.z,
        "elevacion_inicial": res.z0,
        "pendiente_grados": np.degrees(np.arctan(c["pendiente"])),
        "area_drenaje": c["area"],
        "caudal": c["caudal"],
        "rios": c["rios"],
        "strahler": c["strahler"],
        "hand": c["hand"],
        "twi": c["twi"],
        "oceano": c["oceano"],
    }
    for nombre in ("sedimento", "precipitacion", "litologia", "levantamiento", "vegetacion", "cobertura",
                   "temperatura"):
        v = getattr(res, nombre)
        if v is not None:
            d[nombre] = v
    return d


def exportar_geotiff(capas: dict, carpeta: str, dx: float, prefijo: str = "terreno",
                     crs: str = CRS_DEFECTO, origen=ORIGEN_DEFECTO, multibanda: bool = False,
                     metadatos: dict | None = None) -> list[str]:
    """
    Escribe las capas como GeoTIFF georreferenciados (comprimidos, con NoData).

    multibanda=False -> un archivo por capa: <prefijo>_<capa>.tif  (cómodo en QGIS)
    multibanda=True  -> un solo <prefijo>.tif float32, una banda por capa con su nombre
                        como descripción (cómodo para entrenar modelos).
    origen = esquina suroeste (x, y) en el CRS. El terreno es sintético: el CRS solo
    le da coordenadas métricas para que las herramientas SIG lo acepten.
    """
    import rasterio
    from rasterio.transform import from_origin

    os.makedirs(carpeta, exist_ok=True)
    nombres = list(capas)
    ny, nx = np.asarray(capas[nombres[0]]).shape
    base = dict(driver="GTiff", height=ny, width=nx, crs=crs, compress="deflate",
                transform=from_origin(origen[0], origen[1] + ny * dx, dx, dx))
    # bloques de 256 x 256 y bandas separadas: cada banda se comprime por su cuenta. Con bandas
    # intercaladas por píxel GDAL tendría que reescribir cada bloque una vez por banda y en mapas
    # grandes (más que su caché) el archivo puede quedar corrupto.
    if nx >= 256 and ny >= 256:
        base.update(tiled=True, blockxsize=256, blockysize=256)
    tags = {"ORIGEN": "terreno sintético - orografia.py", "DX_M": str(dx)}
    if metadatos:
        tags["PARAMETROS"] = json.dumps(metadatos, ensure_ascii=False, default=str)

    def preparar(a, dtype):
        a = np.flipud(np.asarray(a))           # GeoTIFF: fila 0 = norte
        if dtype.startswith("float"):
            a = np.where(np.isfinite(a), a, _NODATA)
        return a.astype(dtype)

    rutas = []
    if multibanda:
        ruta = os.path.join(carpeta, f"{prefijo}.tif")
        with rasterio.open(ruta, "w", count=len(nombres), dtype="float32", nodata=_NODATA, interleave="band",
                           BIGTIFF="IF_SAFER", **base) as dst:
            for b, nombre in enumerate(nombres, 1):
                dst.write(preparar(capas[nombre], "float32"), b)
                dst.set_band_description(b, nombre)
            dst.update_tags(**tags, BANDAS=",".join(nombres))
        rutas.append(ruta)
    else:
        for nombre in nombres:
            dtype = _ENTEROS.get(nombre, "float32")
            nodata = 255 if dtype == "uint8" else _NODATA
            ruta = os.path.join(carpeta, f"{prefijo}_{nombre}.tif")
            with rasterio.open(ruta, "w", count=1, dtype=dtype, nodata=nodata, **base) as dst:
                dst.write(preparar(capas[nombre], dtype), 1)
                dst.set_band_description(1, nombre)
                dst.update_tags(**tags, CAPA=nombre)
            rutas.append(ruta)
    return rutas


def exportar_rios_geojson(an: dict, ruta: str, crs: str = CRS_DEFECTO, origen=ORIGEN_DEFECTO,
                          hidro: dict | None = None) -> int:
    """
    Exporta la red de drenaje como GeoJSON (líneas en WGS84, RFC 7946): un tramo por
    enlace entre nacimientos/confluencias, con orden de Strahler, área drenada y longitud.
    Útil como capa de obstáculos/cruces para algoritmos de ruteo. Devuelve el nº de tramos.
    """
    from pyproj import Transformer

    c = an["capas"]
    dx = an["dx"]
    ny, nx = c["rios"].shape
    rec = c["receptor"].ravel()
    canal = c["rios"].ravel()
    orden = c["strahler"].ravel()
    area = c["area"].ravel()
    n = ny * nx
    donantes = np.zeros(n, dtype=np.int64)
    idx = np.nonzero(canal & (rec != np.arange(n)))[0]
    np.add.at(donantes, rec[idx][canal[rec[idx]]], 1)
    inicios = np.nonzero(canal & ((donantes == 0) | (donantes >= 2)))[0]

    tr = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)

    def coord(k):
        i, j = divmod(int(k), nx)
        return origen[0] + (j + 0.5) * dx, origen[1] + (i + 0.5) * dx

    feats = []
    for s in inicios:
        camino = [s]
        k = s
        while True:
            r = rec[k]
            if r == k:
                break
            camino.append(r)
            if not canal[r] or donantes[r] >= 2:
                break
            k = r
        if len(camino) < 2:
            continue
        xs, ys = zip(*(coord(k) for k in camino))
        lon, lat = tr.transform(xs, ys)
        largo = float(np.sum(np.hypot(np.diff(xs), np.diff(ys))))
        props = {"strahler": int(orden[s]), "area_drenaje_km2": round(float(area[camino[-2]]) / 1e6, 4),
                 "longitud_m": round(largo, 1)}
        if hidro is not None:
            k = camino[-2]
            props.update(caudal_m3s=round(float(hidro["caudal_m3s"].ravel()[k]), 4),
                         ancho_m=round(float(hidro["ancho_cauce"].ravel()[k]), 2),
                         profundidad_m=round(float(hidro["prof_cauce"].ravel()[k]), 2),
                         regimen=REGIMENES[int(hidro["regimen"].ravel()[k])])
        feats.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[round(a, 7), round(b, 7)] for a, b in zip(lon, lat)]},
            "properties": props,
        })
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f)
    return len(feats)


def exportar_poligonos_geojson(etiquetas: np.ndarray, dx: float, ruta: str, propiedades=None,
                               crs: str = CRS_DEFECTO, origen=ORIGEN_DEFECTO) -> int:
    """Polígonos (WGS84) de las regiones de una malla etiquetada (0 = fondo; fila 0 = sur).
    propiedades(k) -> dict con los atributos de la región k. Devuelve el número de polígonos."""
    import rasterio.features
    from pyproj import Transformer
    from rasterio.transform import from_origin

    ny, nx = etiquetas.shape
    tr = from_origin(origen[0], origen[1] + ny * dx, dx, dx)
    a_wgs = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    et = np.flipud(etiquetas).astype(np.int32)
    feats = []
    for geom, k in rasterio.features.shapes(et, mask=et > 0, transform=tr):
        anillos = []
        for anillo in geom["coordinates"]:
            xs, ys = zip(*anillo)
            lon, lat = a_wgs.transform(xs, ys)
            anillos.append([[round(a, 7), round(b, 7)] for a, b in zip(lon, lat)])
        feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": anillos},
                      "properties": {"id": int(k), **(propiedades(int(k)) if propiedades else {})}})
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f)
    return len(feats)


def exportar(res: Resultado, carpeta: str, prefijo: str = "terreno", crs: str = CRS_DEFECTO,
             origen=ORIGEN_DEFECTO, multibanda: bool = False, umbral_celdas: int | None = None) -> list[str]:
    """Exporta un resultado completo: GeoTIFFs de todas las capas + ríos en GeoJSON + parámetros."""
    p = res.params
    an = analizar(res.z, p.dx, res.precipitacion if res.precipitacion is not None else p.P, p.nivel_mar, umbral_celdas)
    meta = {k: v for k, v in asdict(p).items() if not isinstance(v, np.ndarray)}
    rutas = exportar_geotiff(capas_exportables(res, an), carpeta, p.dx, prefijo, crs, origen, multibanda, meta)
    ruta_rios = os.path.join(carpeta, f"{prefijo}_rios.geojson")
    exportar_rios_geojson(an, ruta_rios, crs, origen)
    ruta_meta = os.path.join(carpeta, f"{prefijo}_parametros.json")
    with open(ruta_meta, "w", encoding="utf-8") as f:
        json.dump({"parametros": meta, "metricas": an["metricas"], "crs": crs, "origen_suroeste": list(origen)},
                  f, ensure_ascii=False, indent=2, default=str)
    return rutas + [ruta_rios, ruta_meta]


# ----------------------------------------------------------------------------
# Ruteo de vías: benchmark de trazado óptimo sobre el terreno
# ----------------------------------------------------------------------------
_VEC8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
_VEC16 = _VEC8 + [(-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1)]
_VEC32 = _VEC16 + [(a * sa, b * sb) for a, b in ((1, 3), (3, 1), (2, 3), (3, 2)) for sa in (-1, 1) for sb in (-1, 1)]
_VECINDADES = {8: _VEC8, 16: _VEC16, 32: _VEC32}
_INTER_CACHE: dict = {}


def _muestras_tramo(di: int, dj: int) -> list:
    """Puntos interiores del tramo (0,0)->(di,dj) a cada celda de avance, como interpolación
    lineal entre dos celdas vecinas: [(fila, col_a, col_b, peso_b), ...] o con filas/columnas
    intercambiadas. Sirve para medir la pendiente SOBRE la recta del tramo (detecta crestas)."""
    K = max(abs(di), abs(dj))
    out = []
    for k in range(1, K):
        if abs(di) == K:
            x = di * k // K
            y = dj * k / K
            y0 = math.floor(y)
            out.append(((x, y0), (x, y0 + 1), y - y0))
        else:
            y = dj * k // K
            x = di * k / K
            x0 = math.floor(x)
            out.append(((x0, y), (x0 + 1, y), x - x0))
    return out


def _intermedias(di: int, dj: int) -> list:
    """Celdas que cruza el segmento entre los centros de (0,0) y (di,dj), sin los extremos,
    ordenadas a lo largo del tramo. Las diagonales simples (1,1) no cruzan ninguna."""
    clave = (di, dj)
    if clave not in _INTER_CACHE:
        if abs(di) <= 1 and abs(dj) <= 1:
            _INTER_CACHE[clave] = []
        else:
            M = 16 * max(abs(di), abs(dj))
            t = (np.arange(M) + 0.5) / M
            celdas = set(zip(np.floor(di * t + 0.5).astype(int).tolist(), np.floor(dj * t + 0.5).astype(int).tolist()))
            celdas -= {(0, 0), (di, dj)}
            _INTER_CACHE[clave] = sorted(celdas, key=lambda c: c[0] * di + c[1] * dj)
    return _INTER_CACHE[clave]
METODOS_RUTA = ("optima", "mas_corta", "recta")


@dataclass
class CostoVia:
    """
    Modelo de costo de una vía (en 'metros equivalentes' de vía plana):

        costo de un tramo = L · (1 + (p / pendiente_ref)²) · [factor_inundable si HAND < hand_inundable]
                          + puente_base · (orden de Strahler)^puente_exponente   por cada río que cruza

    y los tramos con pendiente p > pendiente_max están prohibidos (restricción de diseño),
    igual que el mar. Con vecindad 16 el trazado puede hacer zigzags (curvas de herradura).
    """
    pendiente_max: float = 0.12      # 12 %: máximo típico de una vía de montaña
    pendiente_ref: float = 0.06      # a esta pendiente, cada metro cuesta el doble que en plano
    puente_base: float = 400.0       # costo de un puente sobre un río de orden 1 [m equivalentes]
    puente_exponente: float = 1.5    # los ríos de orden mayor exigen puentes más largos
    hand_inundable: float = 3.0      # celdas a menos de esto sobre el cauce se consideran inundables [m]
    factor_inundable: float = 1.5    # sobrecosto por terraplén / obras de drenaje
    factor_bosque: float = 1.3       # sobrecosto por desmonte (si las capas traen 'cobertura')
    factor_humedal: float = 2.5      # sobrecosto por pedraplén / viaducto en humedales
    vecindad: int = 32               # 8, 16 o 32 direcciones (más direcciones = zigzags más finos)
    paso_m: float = 10.0             # longitud mínima de un tramo [m]: en mallas más finas el ruteo trabaja
                                     # sobre el terreno agregado a esta resolución (una vía no sigue cada metro)
    tuneles: bool = True             # el buscador puede usar túneles rectos bajo el terreno
    costo_tunel: float = 15.0        # costo de 1 m de túnel en metros de vía plana
    portal_tunel: float = 300.0      # costo fijo de un túnel (sus dos bocas) [m equivalentes]
    tunel_min_m: float = 80.0
    tunel_max_m: float = 3000.0
    cobertura_tunel: float = 12.0    # el túnel debe pasar al menos esto bajo el terreno en algún punto [m]
    tunel_portales_m: float = 50.0   # separación de las bocas candidatas (en celdas más finas que esto no se prueban todas)
    viaductos: bool = True           # el buscador puede cruzar valles en viaductos rectos
    costo_viaducto: float = 10.0     # costo de 1 m de viaducto en metros de vía plana
    estribos_viaducto: float = 150.0 # costo fijo de un viaducto (sus dos estribos)
    viaducto_min_m: float = 40.0
    viaducto_max_m: float = 1500.0
    altura_viaducto: float = 8.0     # el viaducto debe ir al menos esto sobre el terreno en algún punto [m]
    factor_via: float = 1.0          # multiplicador del costo por metro sobre una vía que ya existe (capa
                                     # 'via_existente'): < 1 hace que el trazado nuevo empalme y la reuse en vez
                                     # de correr en paralelo; en esas celdas el puente ya está hecho


def _desplazar(a, i0, i1, j0, j1, di, dj):
    return a[i0 + di:i1 + di, j0 + dj:j1 + dj]


def _factor_superficie(capas: dict, cv: CostoVia) -> np.ndarray:
    """Multiplicador del costo por metro según la superficie: zona inundable, bosque, humedal."""
    rios, mar, hand = capas["rios"], capas["oceano"], capas["hand"]
    f = np.where((hand < cv.hand_inundable) & ~rios & ~mar, cv.factor_inundable, 1.0)
    if "cobertura" in capas:
        f = np.where(capas["cobertura"] == 5, f * cv.factor_bosque, f)
        f = np.where(capas["cobertura"] == 6, np.maximum(f, cv.factor_humedal), f)
    if "via_existente" in capas and cv.factor_via != 1.0:
        f = np.where(capas["via_existente"], cv.factor_via, f)
    return f


def capas_completas(res: "Resultado", an: dict | None = None) -> dict:
    """Capas del análisis + las del resultado (sedimento, vegetación, cobertura...) en un dict,
    listo para grafo_vial / benchmark_ruteo."""
    p = res.params
    an = an or analizar(res.z, p.dx, res.precipitacion if res.precipitacion is not None else p.P, p.nivel_mar)
    c = dict(an["capas"])
    for k in ("sedimento", "precipitacion", "litologia", "levantamiento", "vegetacion", "cobertura", "temperatura"):
        if getattr(res, k) is not None:
            c[k] = getattr(res, k)
    return c


def _tramos(capas, dx, cv, di, dj, puente, inund, solo_distancia=False, peso_pendiente=False, devolver_p=False):
    """Aristas de la dirección (di, dj): (S, T, ok, peso) con S/T las ventanas de origen y destino."""
    z, rios, mar = capas["z"], capas["rios"], capas["oceano"]
    ny, nx = z.shape
    i0, i1 = max(0, -di), ny - max(0, di)
    j0, j1 = max(0, -dj), nx - max(0, dj)
    S = (slice(i0, i1), slice(j0, j1))
    T = (slice(i0 + di, i1 + di), slice(j0 + dj, j1 + dj))
    L = dx * math.hypot(di, dj)
    ok = ~mar[S] & ~mar[T]
    inter = _intermedias(di, dj)
    # pendiente del tramo medida sobre su recta, con la elevación interpolada a cada celda de
    # avance: un tramo largo no puede "pasar por debajo" de una cresta
    K = max(abs(di), abs(dj))
    previo = z[S]
    p = np.zeros(ok.shape)
    for (ca, cb, wb) in _muestras_tramo(di, dj):
        zk = (1 - wb) * _desplazar(z, i0, i1, j0, j1, *ca) + (wb * _desplazar(z, i0, i1, j0, j1, *cb) if wb > 0 else 0)
        p = np.maximum(p, np.abs(zk - previo) / (L / K))
        previo = zk
    p = np.maximum(p, np.abs(z[T] - previo) / (L / K))
    if peso_pendiente:
        peso = p + 1e-12
    elif solo_distancia:
        peso = np.full(ok.shape, L)
    else:
        ok &= p <= cv.pendiente_max
        peso = L * (1 + (p / cv.pendiente_ref) ** 2) * 0.5 * (inund[S] + inund[T]) + puente[T]
    # celdas que el tramo atraviesa sin pisar: no puede ser mar, y cada río cruzado paga su puente
    if inter:
        for a, b in inter:
            ok &= ~_desplazar(mar, i0, i1, j0, j1, a, b)
            if not (solo_distancia or peso_pendiente):
                peso = peso + _desplazar(puente, i0, i1, j0, j1, a, b)
    elif di != 0 and dj != 0:
        # no se puede cruzar en diagonal un estrecho de agua que solo se toca por las esquinas
        ok &= ~(_desplazar(mar, i0, i1, j0, j1, di, 0) & _desplazar(mar, i0, i1, j0, j1, 0, dj))
        r1 = _desplazar(rios, i0, i1, j0, j1, di, 0)
        r2 = _desplazar(rios, i0, i1, j0, j1, 0, dj)
        if not (solo_distancia or peso_pendiente):   # río que corre en diagonal entre las dos esquinas
            cruce = r1 & r2 & ~rios[T]
            pz = np.maximum(_desplazar(puente, i0, i1, j0, j1, di, 0), _desplazar(puente, i0, i1, j0, j1, 0, dj))
            peso = peso + np.where(cruce, pz, 0.0)
    if devolver_p:
        return S, T, ok, peso, p
    return S, T, ok, peso


# largos de los túneles candidatos, en pasos del rumbo (cada uno ~1,4 veces el anterior)
_LARGOS_TUNEL = np.array([2, 3, 4, 5, 6, 8, 10, 13, 16, 20, 25, 32, 40, 50, 63, 80, 100, 125, 160, 200], np.int64)


@nb.njit(cache=True)
def _aristas_tunel(z, mar, paso, dirs, largos, dx, pmax, cob, lmin, lmax, holgura, signo=1.0):
    """
    Túneles candidatos: tramos rectos entre dos bocas (celdas de tierra en una retícula cada `paso` celdas)
    por cada rumbo de `dirs` y cada largo de `largos`. Un tramo es túnel si (1) su pendiente |zB - zA|/L
    no pasa de pmax, (2) la recta entre las bocas nunca queda más de `holgura` m sobre el terreno (eso sería
    un viaducto) ni pasa bajo el mar, y (3) en algún punto va al menos `cob` m bajo el terreno.
    Con signo = -1 sirve para viaductos: la recta no corta el terreno más de `holgura` m y en algún punto
    va al menos `cob` m sobre él (puede cruzar ríos y lagos, no el mar).
    Devuelve (origen, destino, índice de rumbo, largo en m).
    """
    ny, nx = z.shape
    cap = 1 << 16
    A = np.empty(cap, np.int64)
    B = np.empty(cap, np.int64)
    K = np.empty(cap, np.int64)
    Lm = np.empty(cap, np.float64)
    n = 0
    for i in range(0, ny, paso):
        for j in range(0, nx, paso):
            if mar[i, j]:
                continue
            za = z[i, j]
            for kd in range(dirs.shape[0]):
                di, dj = dirs[kd, 0], dirs[kd, 1]
                for q in range(largos.shape[0]):
                    pasos = largos[q] * paso
                    ib = i + di * pasos
                    jb = j + dj * pasos
                    if ib < 0 or jb < 0 or ib >= ny or jb >= nx:
                        break
                    L = dx * pasos * math.hypot(di, dj)
                    if L < lmin:
                        continue
                    if L > lmax:
                        break
                    if mar[ib, jb]:
                        continue
                    zb = z[ib, jb]
                    if abs(zb - za) > pmax * L:
                        continue
                    ns = max(4, min(60, int(L / (2.0 * dx))))
                    malo = False
                    cmax = 0.0
                    for t_ in range(1, ns):
                        f = t_ / ns
                        ii = int(i + (ib - i) * f + 0.5)
                        jj = int(j + (jb - j) * f + 0.5)
                        if mar[ii, jj]:
                            malo = True
                            break
                        r = za + (zb - za) * f
                        h = (z[ii, jj] - r) * signo
                        if h < -holgura:
                            malo = True
                            break
                        if h > cmax:
                            cmax = h
                    if malo or cmax < cob:
                        continue
                    if n == cap:
                        cap *= 2
                        A2 = np.empty(cap, np.int64); A2[:n] = A[:n]; A = A2
                        B2 = np.empty(cap, np.int64); B2[:n] = B[:n]; B = B2
                        K2 = np.empty(cap, np.int64); K2[:n] = K[:n]; K = K2
                        L2 = np.empty(cap, np.float64); L2[:n] = Lm[:n]; Lm = L2
                    A[n] = i * nx + j
                    B[n] = ib * nx + jb
                    K[n] = kd
                    Lm[n] = L
                    n += 1
    return A[:n], B[:n], K[:n], Lm[:n]


def aristas_tunel(capas: dict, dx: float, cv: CostoVia, dirs=None, paso: int | None = None, max_bocas: int = 200_000,
                  viaducto: bool = False):
    """Túneles candidatos sobre una malla (ver _aristas_tunel). dirs: rumbos (fila, col); por defecto los 8
    rumbos de medio círculo de _RUMBOS16 (el sentido contrario lo agrega quien arma el grafo)."""
    z, mar = capas["z"], capas["oceano"]
    ny, nx = z.shape
    if paso is None:
        paso = max(1, int(round(cv.tunel_portales_m / dx)), int(math.ceil(math.sqrt(ny * nx / max_bocas))))
    d = np.array(_RUMBOS16[:8] if dirs is None else dirs, np.int64)
    if viaducto:
        return _aristas_tunel(np.ascontiguousarray(z, dtype=np.float64), np.ascontiguousarray(mar), int(paso), d, _LARGOS_TUNEL,
                              float(dx), float(cv.pendiente_max), float(cv.altura_viaducto), float(cv.viaducto_min_m),
                              float(cv.viaducto_max_m), 2.0, -1.0)
    return _aristas_tunel(np.ascontiguousarray(z, dtype=np.float64), np.ascontiguousarray(mar), int(paso), d, _LARGOS_TUNEL,
                          float(dx), float(cv.pendiente_max), float(cv.cobertura_tunel), float(cv.tunel_min_m),
                          float(cv.tunel_max_m), 2.0, 1.0)


def aristas_obras(capas: dict, dx: float, cv: CostoVia, dirs=None, paso: int | None = None):
    """Túneles y viaductos candidatos juntos: (origen, destino, rumbo, costo)."""
    partes = []
    if cv.tuneles:
        a, b, k, L = aristas_tunel(capas, dx, cv, dirs=dirs, paso=paso)
        partes.append((a, b, k, L * cv.costo_tunel + cv.portal_tunel))
    if cv.viaductos:
        a, b, k, L = aristas_tunel(capas, dx, cv, dirs=dirs, paso=paso, viaducto=True)
        partes.append((a, b, k, L * cv.costo_viaducto + cv.estribos_viaducto))
    if not partes:
        e = np.zeros(0, np.int64)
        return e, e, e, np.zeros(0)
    return tuple(np.concatenate([p_[i] for p_ in partes]) for i in range(4))


def grafo_vial(capas: dict, dx: float, cv: CostoVia | None = None, solo_distancia: bool = False,
               peso_pendiente: bool = False):
    """
    Grafo dirigido disperso (scipy CSR) cuyos nodos son celdas de tierra y cuyas aristas
    van a los 8/16 vecinos con el costo de CostoVia. solo_distancia=True da el grafo de la
    ruta más corta que solo evita el mar (línea base sin ingeniería).
    """
    from scipy.sparse import csr_matrix

    cv = cv or CostoVia()
    z, rios, orden = capas["z"], capas["rios"], capas["strahler"]
    mar, hand = capas["oceano"], capas["hand"]
    ny, nx = z.shape
    ids = np.arange(ny * nx).reshape(ny, nx)
    puente = np.where(rios, cv.puente_base * np.maximum(orden, 1).astype(float) ** cv.puente_exponente, 0.0)
    # lagos: cada celda de lago que se pisa es puente (como un río de orden 2 por cada 10 m de agua). Sin esto un lago
    # bajo, sin celdas de río en el medio, se cruzaba gratis, como si fuera tierra
    if "lago_prof" in capas:
        puente = puente + np.where(capas["lago_prof"] > 0.05, cv.puente_base * 2.0 ** cv.puente_exponente * dx / 10.0, 0.0)
    if "via_existente" in capas and cv.factor_via != 1.0:
        puente = np.where(capas["via_existente"], 0.0, puente)       # por la vía existente el puente ya está hecho
    inund = _factor_superficie(capas, cv)
    src, dst, w = [], [], []
    for di, dj in _VECINDADES.get(int(cv.vecindad), _VEC32):
        S, T, ok, peso = _tramos(capas, dx, cv, di, dj, puente, inund, solo_distancia, peso_pendiente)
        src.append(ids[S][ok])
        dst.append(ids[T][ok])
        w.append(peso[ok])
    if (cv.tuneles or cv.viaductos) and not (solo_distancia or peso_pendiente):
        a, b, _, c_t = aristas_obras(capas, dx, cv)
        src += [a, b]; dst += [b, a]; w += [c_t, c_t]
    n = ny * nx
    return csr_matrix((np.concatenate(w), (np.concatenate(src), np.concatenate(dst))), shape=(n, n))


def _camino(pred, o, d):
    if pred[d] < 0 and d != o:
        return None
    c = [d]
    while c[-1] != o:
        c.append(pred[c[-1]])
    return np.array(c[::-1], dtype=np.int64)


def _densificar(camino, nx, rios=None):
    """Celdas que atraviesa la ruta, con la MISMA regla que grafo_vial: en los saltos largos,
    las celdas intermedias; en una diagonal, ninguna esquina, salvo que ambas sean río
    (entonces cuenta como cruce de ese río). Sin repetir celdas seguidas."""
    i, j = np.divmod(np.asarray(camino), nx)
    seq = [int(camino[0])]
    for k in range(1, len(camino)):
        a, b = int(i[k - 1]), int(j[k - 1])
        di, dj = int(i[k]) - a, int(j[k]) - b
        inter = _intermedias(di, dj)
        if inter:
            seq += [(a + x) * nx + (b + y) for x, y in inter]
        elif di != 0 and dj != 0 and rios is not None:
            c1, c2 = (a + di) * nx + b, a * nx + (b + dj)
            if rios[c1] and rios[c2]:
                seq.append(c1)
        seq.append(int(camino[k]))
    c = np.array(seq, dtype=np.int64)
    return c[np.r_[True, c[1:] != c[:-1]]]


@dataclass
class CostosObra:
    """
    Costos por metro de vía, en m³ equivalentes de movimiento de tierra (1 m³ de corte o relleno = 1).
    Con a = ancho de la vía y h = rasante - terreno:
      relleno (h > 0):   h·(a + talud_relleno·h)          terraplén con taludes 1,5 H : 1 V
      corte   (h < 0):   |h|·(a + talud_corte·|h|)        taludes 0,5 H : 1 V (roca)
      viaducto:          a·(viaducto_base + viaducto_altura·h)   + a·estribos al empezar
      túnel:             a·tunel                            + a·portales al empezar
    Los valores por defecto hacen que un relleno de más de ~15 m salga más caro que un viaducto y un
    corte de más de ~50 m más caro que un túnel, órdenes de magnitud habituales en carreteras.
    """
    talud_relleno: float = 1.5
    talud_corte: float = 0.5
    viaducto_base: float = 60.0
    viaducto_altura: float = 2.0
    viaducto_h_min: float = 3.0      # un viaducto va al menos a esta altura sobre el terreno (salvo sobre un río)
    estribos: float = 800.0
    tunel: float = 250.0
    portales: float = 15000.0
    cobertura_min: float = 8.0       # roca mínima sobre la clave del túnel [m]
    alcantarilla: float = 400.0      # por cruce de un arroyo pequeño bajo un terraplén (alcantarilla de cajón)
    orden_alcantarilla: int = 2      # ríos de este orden de Strahler o menor se pueden cruzar con alcantarilla
    alto_min_alcantarilla: float = 1.2   # relleno mínimo sobre el cauce para que quepa el cajón [m]
    ancho_max_alcantarilla: float = 3.0  # solo un hilo de agua (hasta este ancho) va en cajón; uno más ancho, en puente [m]
    galibo: tuple = (3.0, 5.0, 8.0)  # altura libre sobre el cauce si no hay creciente calculada: orden <= 2, 3, >= 4 [m]
    galibo_libre: float = 2.5        # con creciente: la rasante va esto sobre el agua de la creciente de diseño [m]
    galibo_por_ancho: float = 0.08   # y además esto por cada metro de ancho del agua (un río grande lleva un puente alto) [m/m]
    galibo_min: float = 3.5          # la rasante de un puente nunca va menos de esto sobre el cauce [m]
    margen_orilla: float = 3.0       # el puente sigue esto más allá de cada orilla del agua [m]


_INF = 1e30


@nb.njit(cache=True)
def _dp_rasante(t, paso, K, orden, lecho, z0, dz, L, ancho, par, gal_a, ini):
    """
    Programación dinámica (Viterbi) de la rasante. Estados por punto: nivel l (cota z0 + l·dz) y obra
    s (0 tierra, 1 viaducto, 2 túnel). Entre puntos la cota cambia a lo sumo K[i] niveles (pendiente
    máxima). Los extremos quedan a nivel del terreno. Devuelve (niveles, obras) o niveles = -1 si no hay
    solución.
    """
    tr, tc, ub, ua, hmin, est, tun, por, cob, alc, oalc, halc = (par[0], par[1], par[2], par[3], par[4], par[5],
                                                                 par[6], par[7], par[8], par[9], par[10], par[11])
    n = t.shape[0]
    cur = np.full((L, 3), _INF)
    nue = np.full((L, 3), _INF)
    bdl = np.zeros((n, L, 3), np.int16)
    bsp = np.zeros((n, L, 3), np.int8)
    l0 = int(round((t[0] - z0) / dz))
    if l0 < 0 or l0 >= L:
        return np.full(n, -1, np.int64), np.zeros(n, np.int64)
    cur[l0, 0] = 0.0
    wmin = np.empty((L, 3))
    warg = np.empty((L, 3), np.int64)
    for i in range(1, n):
        k = K[i]
        for sp in range(3):                                   # mínimo en la ventana [l-k, l+k] de cada obra previa
            for l in range(L):
                b = _INF
                ba = 0
                for d in range(-k, k + 1):
                    q = l + d
                    if 0 <= q < L and cur[q, sp] < b:
                        b = cur[q, sp]
                        ba = d
                wmin[l, sp] = b
                warg[l, sp] = ba
        ultimo = i == n - 1
        lt = int(round((t[i] - z0) / dz))
        for l in range(L):
            for s in range(3):
                nue[l, s] = _INF
            if ultimo and l != lt:
                continue
            r = z0 + l * dz
            h = r - t[i]
            o = orden[i]
            # costo de cada obra en este punto (por metro)
            ct = _INF
            cvd = _INF
            ctn = _INF
            if o > 0 and not ultimo:
                # punto sobre el agua: puente (sobre el gálibo), alcantarilla bajo terraplén (arroyos pequeños,
                # pagada una vez por cruce) o túnel por debajo
                if r >= lecho[i] + gal_a[i]:
                    cvd = ancho * (ub + ua * max(h, 0.0))
                if o <= oalc and h >= halc:
                    ct = h * (ancho + tr * h) + (alc / paso[i] if ini[i] else 0.0)
                if r <= lecho[i] - cob:
                    ctn = ancho * tun
            else:
                ct = h * (ancho + tr * h) if h >= 0 else (-h) * (ancho + tc * (-h))
                if h >= hmin and not ultimo:
                    cvd = ancho * (ub + ua * h)
                if h <= -cob and not ultimo:
                    ctn = ancho * tun
            cs = (ct, cvd, ctn)
            for s in range(3):
                if cs[s] >= _INF:
                    continue
                mejor = _INF
                msp = 0
                for sp in range(3):
                    if (s == 1 and sp == 2) or (s == 2 and sp == 1):
                        continue                              # entre viaducto y túnel hay que tocar tierra
                    v = wmin[l, sp]
                    if v >= _INF:
                        continue
                    if s == 1 and sp == 0:
                        v += ancho * est
                    elif s == 2 and sp == 0:
                        v += ancho * por
                    if v < mejor:
                        mejor = v
                        msp = sp
                if mejor < _INF:
                    nue[l, s] = mejor + cs[s] * paso[i]
                    bdl[i, l, s] = warg[l, msp]
                    bsp[i, l, s] = msp
        for l in range(L):
            for s in range(3):
                cur[l, s] = nue[l, s]
    lt = int(round((t[n - 1] - z0) / dz))
    niv = np.full(n, -1, np.int64)
    obra = np.zeros(n, np.int64)
    if lt < 0 or lt >= L or cur[lt, 0] >= _INF:
        return niv, obra
    l = lt
    s = 0
    for i in range(n - 1, -1, -1):
        niv[i] = l
        obra[i] = s
        if i > 0:
            d = bdl[i, l, s]
            sp = bsp[i, l, s]
            l = l + d
            s = sp
    return niv, obra


def cruces_de_rios(eje, rios, orden=None, z=None):
    """Para cada punto del eje (fila, col), el mayor orden de río cruzado desde el punto anterior y la cota
    más baja de su cauce. Recorre cada tramo a 1/5 de celda, así no se escapa un río que corre en
    diagonal entre dos celdas."""
    ny, nx = rios.shape
    m = len(eje)
    o_out = np.zeros(m, np.int64)
    lecho = np.full(m, np.inf)
    for f in (0.0, 0.2, 0.4, 0.6, 0.8):
        if m < 2:
            break
        P = eje[:-1] + (eje[1:] - eje[:-1]) * f if f > 0 else eje[:-1]
        ii = np.clip(np.rint(P[:, 0]).astype(int), 0, ny - 1)
        jj = np.clip(np.rint(P[:, 1]).astype(int), 0, nx - 1)
        hay = rios[ii, jj]
        if not hay.any():
            continue
        oo = orden[ii, jj].astype(np.int64) if orden is not None else np.ones(len(ii), np.int64)
        oo = np.where(hay, np.maximum(oo, 1), 0)
        o_out[1:] = np.maximum(o_out[1:], oo)
        if z is not None:
            lecho[1:] = np.where(hay, np.minimum(lecho[1:], z[ii, jj]), lecho[1:])
    return o_out, lecho


def muestras_de_rios(zb, rio, W, H, area, por_celda=4, pasadas=5, red=False, receptor=None):
    """Línea de los ríos de una ventana como muestras densas (fila, col en celdas de la ventana) con ancho W,
    profundidad H, cota del cauce Z y área A interpolados. La usan la vista 3D (cauce y agua) y el trazado de vías
    (puentes y alcantarillas), así los dos ven el río en el mismo lugar.
    Cada celda de río se une con su vecina de río más baja. La red D8 alterna direcciones y deja escalones: la
    posición de cada punto se suaviza con sus vecinos aguas arriba (afluente principal, el de mayor área) y aguas
    abajo en varias pasadas, y luego cada celda aporta una curva de Bézier cuadrática que pasa por los puntos medios
    con su afluente principal y con su receptor. Los afluentes secundarios se empalman con un tramo recto.
    Con red=True devuelve además la red: {"rec": receptor de cada celda de río (índice en np.nonzero(rio), -1 si no
    tiene), "donante": su afluente principal (-1 en un nacimiento), "sec"/"kr": afluentes secundarios y su receptor,
    en el orden de sus empalmes}. Las muestras van en bloques: 4·por_celda+1 por celda, en el orden de np.nonzero(rio),
    de aguas arriba a aguas abajo; luego 2·por_celda+1 por empalme."""
    ii, jj = np.nonzero(rio)
    vacio = np.zeros(0)
    if ii.size == 0:
        return vacio, vacio, vacio, vacio, vacio, vacio
    zp = np.pad(zb, 1, constant_values=np.inf)
    rp = np.pad(rio, 1, constant_values=False)
    # receptor: la vecina de río aguas abajo. El área drenada crece estrictamente aguas abajo (al menos una celda), así que
    # se busca entre las vecinas con más área la más baja; la cota sola fallaba en llanos (vecinas a la misma cota) y en
    # hoyos (la vecina más baja era el hoyo de aguas arriba y el río quedaba cortado)
    ap_ = np.pad(np.asarray(area, np.float64), 1, constant_values=-np.inf)
    a_k = ap_[ii + 1, jj + 1]
    mejor = np.full(ii.size, np.inf)
    ri, rj = ii.copy(), jj.copy()
    for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        zn, an = zp[ii + 1 + di, jj + 1 + dj], ap_[ii + 1 + di, jj + 1 + dj]
        ok = rp[ii + 1 + di, jj + 1 + dj] & (an > a_k + 1.0) & (zn < mejor)
        mejor = np.where(ok, zn, mejor)
        ri = np.where(ok, ii + di, ri)
        rj = np.where(ok, jj + dj, rj)
    mejor = np.where((ri == ii) & (rj == jj), zb[ii, jj], mejor)      # sin vecina con más área: la más baja, como antes
    for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        zn = zp[ii + 1 + di, jj + 1 + dj]
        ok = (ri == ii) & (rj == jj) & rp[ii + 1 + di, jj + 1 + dj] & (zn < mejor) & (ap_[ii + 1 + di, jj + 1 + dj] >= a_k)
        mejor = np.where(ok, zn, mejor)
        ri = np.where(ok, ii + di, ri)
        rj = np.where(ok, jj + dj, rj)
    # en un llano ninguna vecina es más baja y cada celda quedaba sola (el río salía como puntos sueltos): ahí se usa
    # el receptor del flujo (receptor = (filas, columnas) locales de la celda a la que drena cada celda), si es de río
    if receptor is not None:
        qi, qj = receptor
        si = (ri == ii) & (rj == jj)
        if si.any():
            ti, tj = qi[ii, jj], qj[ii, jj]
            ok = si & (ti >= 0) & (tj >= 0) & (ti < zb.shape[0]) & (tj < zb.shape[1]) & (np.abs(ti - ii) <= 1) & (np.abs(tj - jj) <= 1)                 & ((ti != ii) | (tj != jj))
            ok &= rio[np.clip(ti, 0, zb.shape[0] - 1), np.clip(tj, 0, zb.shape[1] - 1)]
            ok &= zb[np.clip(ti, 0, zb.shape[0] - 1), np.clip(tj, 0, zb.shape[1] - 1)] <= zb[ii, jj] + 1e-6
            ri = np.where(ok, ti, ri); rj = np.where(ok, tj, rj)
    n_r = ii.size
    idx = -np.ones(zb.shape, np.int64)
    idx[ii, jj] = np.arange(n_r)
    rec_k = np.where((ri != ii) | (rj != jj), idx[ri, rj], -1)
    ar = area[ii, jj]
    donante = -np.ones(n_r, np.int64)
    t_ = np.nonzero(rec_k >= 0)[0]
    orden_a = t_[np.argsort(ar[t_], kind="stable")]
    donante[rec_k[orden_a]] = orden_a                     # el último (mayor área) queda como principal
    Pk = np.c_[ii, jj].astype(np.float64)
    for _ in range(pasadas):
        arriba = np.where((donante >= 0)[:, None], Pk[np.maximum(donante, 0)], Pk)
        abajo = np.where((rec_k >= 0)[:, None], Pk[np.maximum(rec_k, 0)], Pk)
        Pk = (arriba + 2 * Pk + abajo) / 4
    A_ = np.where((donante >= 0)[:, None], (Pk + Pk[np.maximum(donante, 0)]) / 2, Pk)
    B_ = np.where((rec_k >= 0)[:, None], (Pk + Pk[np.maximum(rec_k, 0)]) / 2, Pk)
    vals = {}
    for nombre, v in (("W", W), ("H", H), ("Z", zb), ("A", area)):
        vk = np.asarray(v, np.float64)[ii, jj]
        vals[nombre] = (np.where(donante >= 0, (vk + vk[np.maximum(donante, 0)]) / 2, vk), vk,
                        np.where(rec_k >= 0, (vk + vk[np.maximum(rec_k, 0)]) / 2, vk))
    t = np.linspace(0, 1, 4 * por_celda + 1)
    w0, w1, w2 = (1 - t) ** 2, 2 * (1 - t) * t, t ** 2
    curva = lambda a, k, b: (a[:, None] * w0 + k[:, None] * w1 + b[:, None] * w2).ravel()
    Pi = curva(A_[:, 0], Pk[:, 0], B_[:, 0])
    Pj = curva(A_[:, 1], Pk[:, 1], B_[:, 1])
    derivada = lambda a, k, b: (2 * (1 - t) * (k - a)[:, None] + 2 * t * (b - k)[:, None]).ravel()
    Ti = derivada(A_[:, 0], Pk[:, 0], B_[:, 0])
    Tj = derivada(A_[:, 1], Pk[:, 1], B_[:, 1])
    V = {nombre: curva(*vals[nombre]) for nombre in vals}
    sec = np.nonzero((rec_k >= 0) & (donante[np.maximum(rec_k, 0)] != np.arange(n_r)))[0]
    if sec.size:
        kr = rec_k[sec]
        M = 0.25 * A_[kr] + 0.5 * Pk[kr] + 0.25 * B_[kr]
        te = np.linspace(0, 1, 2 * por_celda + 1)
        Pi = np.r_[Pi, (B_[sec, 0][:, None] * (1 - te) + M[:, 0][:, None] * te).ravel()]
        Pj = np.r_[Pj, (B_[sec, 1][:, None] * (1 - te) + M[:, 1][:, None] * te).ravel()]
        Ti = np.r_[Ti, np.repeat(M[:, 0] - B_[sec, 0], te.size)]
        Tj = np.r_[Tj, np.repeat(M[:, 1] - B_[sec, 1], te.size)]
        for nombre in V:
            vk = vals[nombre][1]
            V[nombre] = np.r_[V[nombre], (((vk[sec] + vk[kr]) / 2)[:, None] * (1 - te) + vk[kr][:, None] * te).ravel()]
    # la línea suavizada pasa algo al costado de los centros de celda: en un cauce empinado o en la ladera de un valle
    # la cota interpolada de las celdas puede quedar sobre el terreno real de ese punto. El agua va a la más baja de
    # las dos (si no, quedaba enterrada bajo la ladera)
    from scipy.ndimage import map_coordinates
    zt = map_coordinates(np.asarray(zb, np.float64), [Pi, Pj], order=1, mode="nearest")
    if red:
        return (Pi, Pj, V["W"], V["H"], np.minimum(V["Z"], zt), V["A"], Ti, Tj,
                {"rec": rec_k, "donante": donante, "sec": sec, "kr": rec_k[sec] if sec.size else sec})
    return Pi, Pj, V["W"], V["H"], np.minimum(V["Z"], zt), V["A"], Ti, Tj


def franja_de_rios(eje, rios, orden, z, ancho_rio, dx, margen_m=3.0, inund=None, galibo_libre=2.5, lago=None,
                   area_rio=None, galibo_por_ancho=0.08, galibo_min=3.5, galibo_orden=(3.0, 5.0, 8.0)):
    """Para cada punto del eje (fila, col): si cae sobre el agua de un río o lago, con su ancho real.
    Un río se dibuja (vista 3D) como segmentos entre los centros de sus celdas, de cada una a su vecina de río más baja,
    con agua de ancho W = ancho_cauce. Aquí se mide la distancia de cada punto del eje a esos mismos segmentos
    (muestreados cada 1/4 de celda): el punto está sobre el río si la distancia es <= max(W/2, 1,5 m) + margen.
    Así el puente va de orilla a orilla del agua, según el ángulo de cruce. Los lagos también son agua (con su
    extensión): se cruzan con puente, nunca con alcantarilla.
    Devuelve (orden, cota del lecho, gálibo [m sobre el lecho], ancho del agua [m], profundidad de creciente [m])."""
    from scipy.ndimage import distance_transform_edt, map_coordinates
    from scipy.spatial import cKDTree
    ny, nx = rios.shape
    m = len(eje)
    o = np.zeros(m, np.int64)
    lecho = np.full(m, np.inf)
    gal = np.zeros(m)
    w = np.zeros(m)
    hc = np.zeros(m)
    tang = np.zeros((m, 2))
    en_lago_g = (lago > 0.05) if lago is not None else np.zeros(rios.shape, bool)
    wmax = float(np.nanmax(ancho_rio[rios])) if rios.any() else 0.0
    pad = int(math.ceil((wmax / 2 + margen_m) / dx)) + 3
    i0, i1 = max(0, int(eje[:, 0].min()) - pad), min(ny, int(math.ceil(eje[:, 0].max())) + pad + 1)
    j0, j1 = max(0, int(eje[:, 1].min()) - pad), min(nx, int(math.ceil(eje[:, 1].max())) + pad + 1)
    zb = z[i0:i1, j0:j1]
    lg = en_lago_g[i0:i1, j0:j1]
    rio = rios[i0:i1, j0:j1] & ~lg
    d_rio = np.full(m, np.inf)
    pi, pj = eje[:, 0] - i0, eje[:, 1] - j0
    if rio.any():
        Hl = inund[i0:i1, j0:j1] if inund is not None else np.zeros(zb.shape)
        Pi, Pj, Ws, Hs, Zs, _, Ti, Tj = muestras_de_rios(zb, rio, ancho_rio[i0:i1, j0:j1], Hl, area_rio[i0:i1, j0:j1]
                                                        if area_rio is not None else np.ones(zb.shape), 4)
        Ol = np.maximum(orden[i0:i1, j0:j1], 1).astype(np.float64)
        Os = np.rint(muestras_de_rios(zb, rio, Ol, Ol, area_rio[i0:i1, j0:j1] if area_rio is not None
                                      else np.ones(zb.shape), 4)[2]).astype(np.int64)
        dd, kk = cKDTree(np.c_[Pi, Pj]).query(np.c_[pi, pj])
        d_rio = dd * dx
        dentro_r = d_rio <= np.maximum(Ws[kk] / 2, 1.5) + margen_m
        o = np.where(dentro_r, Os[kk], 0).astype(np.int64)
        lecho = np.where(dentro_r, Zs[kk], np.inf)
        w = np.where(dentro_r, Ws[kk], 0.0)
        hc = np.where(dentro_r, np.maximum(Hs[kk], 0.0), 0.0)
        nt_ = np.hypot(Ti[kk], Tj[kk]) + 1e-12
        tang = np.where(dentro_r[:, None], np.c_[Ti[kk] / nt_, Tj[kk] / nt_], 0.0)
    if lg.any():                                          # lagos: un lago no se cruza con alcantarilla (orden 99)
        dl, (li, lj) = distance_transform_edt(~lg, return_indices=True)
        d_l = map_coordinates(dl, np.vstack([pi, pj]), order=1, mode="nearest") * dx
        ci = np.clip(np.rint(pi).astype(int), 0, lg.shape[0] - 1)
        cj = np.clip(np.rint(pj).astype(int), 0, lg.shape[1] - 1)
        Li, Lj = li[ci, cj], lj[ci, cj]
        dentro_l = d_l <= 0.5 * dx + margen_m
        o = np.where(dentro_l, 99, o)
        lecho = np.where(dentro_l, np.minimum(lecho, zb[Li, Lj]), lecho)
        hc = np.where(dentro_l, np.maximum(hc, lago[i0:i1, j0:j1][Li, Lj]), hc)
    # gálibo: sobre la creciente, más un poco por cada metro de ancho (un río ancho lleva un puente alto, no un tablero a
    # ras del agua); un lago, como un río de 40 m
    extra = galibo_por_ancho * np.minimum(np.where(o == 99, 40.0, w), 125.0)
    if inund is not None or lg.any():
        gal = np.where(o > 0, np.maximum(galibo_min, hc + galibo_libre + extra), 0.0)
    else:
        g1, g2, g3 = galibo_orden
        gal = np.where(o > 0, np.maximum(np.where(o <= 2, g1, np.where(o == 3, g2, g3)), galibo_min + extra), 0.0)
    return o, lecho, gal, w, hc, tang


def rasante_con_obras(ter, d_m, pendiente_max, ancho_m, orden_rio, lecho_rio, costos: CostosObra | None = None,
                      celdas_max: int = 5_000_000, galibo_rio=None):
    """
    Rasante óptima y obras (0 tierra, 1 viaducto/puente, 2 túnel) a lo largo del eje, por programación
    dinámica: minimiza el costo total de CostosObra con pendiente <= pendiente_max, extremos a nivel del
    terreno y cada río cruzado por encima de su gálibo (o por debajo, en túnel). Devuelve (rasante, obra)
    en los puntos del eje, o (None, None) si no hay solución.
    """
    k = costos or CostosObra()
    n = len(ter)
    if n < 3:
        return ter.copy(), np.zeros(n, np.int64)
    ds = float(d_m[-1]) / (n - 1)
    lecho = np.where(np.isfinite(lecho_rio), lecho_rio, ter)
    g_max = float(np.max(galibo_rio)) if galibo_rio is not None and len(galibo_rio) else 0.0
    margen = max(max(k.galibo), g_max) + k.cobertura_min + 5.0
    zlo, zhi = float(min(ter.min(), lecho.min()) - margen), float(ter.max() + margen)
    # resolución: con ~20 niveles de cambio por paso a la pendiente máxima. Como el cambio permitido por paso
    # se redondea hacia abajo a niveles enteros, con pocos niveles se perdería pendiente (con 4, hasta un 25 %)
    paso_dp = ds
    for _ in range(6):
        n_dp = int(math.ceil((n - 1) * ds / paso_dp)) + 1
        L = int(min(20000, max(200, celdas_max // max(n_dp, 1))))
        dzv = max(0.02, (zhi - zlo) / L)
        necesario = 20 * dzv / max(pendiente_max, 1e-4)
        if necesario <= paso_dp * 1.0001:
            break
        paso_dp = necesario
    m_ = max(1, int(round(paso_dp / ds)))
    idx = np.r_[np.arange(0, n - 1, m_), n - 1]
    agua = orden_rio > 0
    if agua.any():                                       # junto a los ríos, punto a punto: el puente va de orilla a orilla
        cerca = np.convolve(agua.astype(np.int64), np.ones(5, np.int64), mode="same") > 0
        idx = np.unique(np.r_[idx, np.nonzero(cerca)[0]])
    nd = len(idx)
    L = int(min(20000, max(200, celdas_max // nd)))
    dzv = max(0.02, (zhi - zlo) / L)
    L = int(math.ceil((zhi - zlo) / dzv)) + 1
    dd = np.diff(d_m[idx])
    paso = np.r_[0.0, dd]
    K = np.r_[0, np.floor(pendiente_max * dd / dzv + 1e-9).astype(np.int64)]
    # los extremos se fijan después a la cota exacta del terreno (hasta medio nivel de diferencia):
    # el primer y el último paso dejan ese margen para no pasarse de la pendiente
    for q in (1, nd - 1):
        K[q] = max(0, int(np.floor((pendiente_max * dd[q - 1] - 0.5 * dzv) / dzv + 1e-9)))
    # ríos de cada tramo entre puntos del DP
    o_dp = np.zeros(nd, np.int64)
    l_dp = np.full(nd, np.inf)
    g_dp = np.zeros(nd)
    if galibo_rio is None:
        galibo_rio = np.where(orden_rio <= 2, k.galibo[0], np.where(orden_rio == 3, k.galibo[1], k.galibo[2]))
    for q in range(1, nd):
        a, b = idx[q - 1] + 1, idx[q] + 1
        if orden_rio[a:b].any():
            o_dp[q] = int(orden_rio[a:b].max())
            l_dp[q] = float(np.min(lecho[a:b]))
            g_dp[q] = float(np.max(galibo_rio[a:b]))
    o_dp[0] = o_dp[-1] = 0                                # los extremos van en tierra
    l_dp = np.where(np.isfinite(l_dp), l_dp, ter[idx])
    ini = (o_dp > 0) & (np.r_[0, o_dp[:-1]] == 0)         # primer punto de cada cruce: ahí se paga la alcantarilla
    par = np.array([k.talud_relleno, k.talud_corte, k.viaducto_base, k.viaducto_altura, k.viaducto_h_min, k.estribos,
                    k.tunel, k.portales, k.cobertura_min, k.alcantarilla, k.orden_alcantarilla,
                    k.alto_min_alcantarilla], dtype=np.float64)
    niv, obra = _dp_rasante(ter[idx].astype(np.float64), paso, K, o_dp, l_dp, zlo, dzv, L, float(ancho_m), par,
                            g_dp, ini)
    if niv[0] < 0:
        return None, None
    r_dp = zlo + niv * dzv
    r_dp[0], r_dp[-1] = ter[0], ter[-1]
    ras = np.interp(d_m, d_m[idx], r_dp)
    # obra de cada punto fino: la del tramo del DP que lo contiene (la del punto de llegada)
    pos = np.clip(np.searchsorted(d_m[idx], d_m, side="left"), 0, nd - 1)
    ob = obra[pos]
    return ras, ob


def _corridas_b(v):
    """Corridas de valores verdaderos: [(primero, último), ...]."""
    b_ = np.diff(np.r_[0, np.asarray(v).astype(int), 0])
    return list(zip(np.nonzero(b_ == 1)[0], np.nonzero(b_ == -1)[0] - 1))


def limpiar_tuneles(obra, ter, ras, sm, ds, ancho_m):
    """Ajusta los túneles a la montaña. obra por punto del eje: 0 tierra, 1 viaducto, 2 túnel.
      1. Un túnel solo va donde hay montaña sobre la bóveda (1 m de roca sobre su clave, con el radio de la vista 3D):
         donde no la hay (en las bocas o en una cañada a mitad de camino) el tramo pasa a viaducto si el terreno queda
         más de 6 m bajo la rasante, o a tierra (corte o terraplén bajo) si no. Antes el tubo salía al aire en las
         bocas y asomaba por encima del terreno en las cañadas.
      2. Dos túneles separados por menos de 300 m con la bóveda cubierta en todo el tramo son uno solo (antes quedaban
         trincheras de 100 m con cortes de 70 m entre dos túneles), o por un corte de menos de 60 m.
      3. Un túnel de menos de 40 m es en realidad un corte profundo (o un viaducto, si va en el aire)."""
    obra = np.asarray(obra).copy()
    ter = np.asarray(ter, float)
    ras = np.asarray(ras, float)
    h = ras - ter
    rm = max(4.0, ancho_m / 2 + 1.5)
    cubre = ter >= ras + rm + 1.0
    for a1, b1 in _corridas_b(obra == 2):
        idx = np.arange(a1, b1 + 1)
        sin = idx[~cubre[idx]]
        obra[sin] = np.where(h[sin] > 6.0, 1, 0)
    tt = _corridas_b(obra == 2)
    for (a1, b1), (a2, b2) in zip(tt[:-1], tt[1:]):
        hueco = sm[a2] - sm[b1]
        if (hueco < 300.0 and np.all(cubre[b1:a2 + 1])) or (hueco < 60.0 and np.all(h[b1:a2 + 1] <= 0)):
            obra[b1:a2 + 1] = 2
    for a1, b1 in _corridas_b(obra == 2):
        if sm[b1] - sm[a1] + ds < 40.0:
            obra[a1:b1 + 1] = 0 if np.all(h[a1:b1 + 1] <= 0.5) else 1
    return obra


def _tramos_de(mascara, d_m, ds):
    out = []
    if mascara.any():
        bordes = np.diff(np.r_[0, mascara.astype(int), 0])
        for a, b in zip(np.nonzero(bordes == 1)[0], np.nonzero(bordes == -1)[0] - 1):
            out.append((float(d_m[max(a - 1, 0)]), float(d_m[b])))
    return out


def _mod2pi(a):
    return a % (2 * math.pi)


def _dubins(p0, t0, p1, t1, R, paso=0.5, con_giro=False):
    """Camino de Dubins (curvatura <= 1/R) de la pose (p0, t0) a (p1, t1); p = (fila, col), t = rumbo
    atan2(dfila, dcol). Devuelve puntos (fila, col) cada ~paso. Fórmulas de Shkel y Lumelsky (2001)."""
    x0, y0, x1, y1 = p0[1], p0[0], p1[1], p1[0]
    dxp, dyp = x1 - x0, y1 - y0
    D = math.hypot(dxp, dyp)
    if D < 1e-9:
        return np.array([p0, p1])
    d = D / R
    tht = math.atan2(dyp, dxp)
    a, b = _mod2pi(t0 - tht), _mod2pi(t1 - tht)
    sa, sb, ca, cb, cab = math.sin(a), math.sin(b), math.cos(a), math.cos(b), math.cos(a - b)
    cand = []
    q = 2 + d * d - 2 * cab + 2 * d * (sa - sb)                                  # LSL
    if q >= 0:
        t_ = math.atan2(cb - ca, d + sa - sb)
        cand.append(("LSL", _mod2pi(t_ - a), math.sqrt(q), _mod2pi(b - t_)))
    q = 2 + d * d - 2 * cab + 2 * d * (sb - sa)                                  # RSR
    if q >= 0:
        t_ = math.atan2(ca - cb, d - sa + sb)
        cand.append(("RSR", _mod2pi(a - t_), math.sqrt(q), _mod2pi(t_ - b)))
    q = -2 + d * d + 2 * cab + 2 * d * (sa + sb)                                 # LSR
    if q >= 0:
        pp = math.sqrt(q)
        t_ = math.atan2(-ca - cb, d + sa + sb) - math.atan2(-2.0, pp)
        cand.append(("LSR", _mod2pi(t_ - a), pp, _mod2pi(t_ - b)))
    q = -2 + d * d + 2 * cab - 2 * d * (sa + sb)                                 # RSL
    if q >= 0:
        pp = math.sqrt(q)
        t_ = math.atan2(ca + cb, d - sa - sb) - math.atan2(2.0, pp)
        cand.append(("RSL", _mod2pi(a - t_), pp, _mod2pi(b - t_)))
    q = (6 - d * d + 2 * cab + 2 * d * (sa - sb)) / 8                            # RLR
    if abs(q) <= 1:
        pp = _mod2pi(2 * math.pi - math.acos(q))
        t_ = _mod2pi(a - math.atan2(ca - cb, d - sa + sb) + pp / 2)
        cand.append(("RLR", t_, pp, _mod2pi(a - b - t_ + pp)))
    q = (6 - d * d + 2 * cab + 2 * d * (sb - sa)) / 8                            # LRL
    if abs(q) <= 1:
        pp = _mod2pi(2 * math.pi - math.acos(q))
        t_ = _mod2pi(-a - math.atan2(ca - cb, d + sa - sb) + pp / 2)
        cand.append(("LRL", t_, pp, _mod2pi(b - a - t_ + pp)))
    if not cand:
        return (np.array([p0, p1]), 0.0) if con_giro else np.array([p0, p1])
    tipo, *largos = min(cand, key=lambda c: sum(c[1:]))
    giro_total = sum(L for letra, L in zip(tipo, largos) if letra != "S")
    x, y, th = x0, y0, t0
    pts = [(y, x)]
    for letra, L in zip(tipo, largos):
        n = max(1, int(math.ceil(L * R / paso)))
        for _ in range(n):
            f = L / n
            if letra == "S":
                x += R * f * math.cos(th); y += R * f * math.sin(th)
            elif letra == "L":
                x += R * (math.sin(th + f) - math.sin(th)); y += R * (-math.cos(th + f) + math.cos(th)); th += f
            else:
                x += R * (-math.sin(th - f) + math.sin(th)); y += R * (math.cos(th - f) - math.cos(th)); th -= f
            pts.append((y, x))
    pts[-1] = (y1, x1)
    return (np.array(pts), giro_total) if con_giro else np.array(pts)


def trazado_vial(camino, z, dx: float, mar=None, pendiente_max: float | None = 0.12,
                 tolerancia_m: float = 3.0, ancho_m: float = 6.0, paso_m: float | None = None,
                 radio_m: float = 0.0, rios=None, desvio_m: float | None = None, orden=None,
                 costos: CostosObra | None = None, ancho_rio=None, inund=None, lago=None, area_rio=None) -> dict:
    """
    Convierte la ruta de celdas (que avanza en 8-32 direcciones y por eso se ve aserrada) en un
    trazado de vía: eje en planta suavizado y rasante (perfil de la vía) con pendiente acotada.

    1. Enderezado ("tirar de la cuerda"): desde cada vértice se salta al vértice más lejano de la
       ruta tal que la recta entre ambos no pisa el mar y admite una rasante recta con pendiente
       <= pendiente_max sin cortar ni rellenar más de tolerancia_m sobre el terreno.
    2. Curvas: con radio_m > 0 cada quiebre se reemplaza por un arco circular de radio R tangente a
       ambos tramos... en general: el eje se arma con caminos de Dubins de radio R entre poses en el
       medio de cada tramo, así ninguna curva baja de R (una curva de herradura demasiado cerrada se
       abre en "globo"). Sin radio, dos pasadas de Chaikin redondean los quiebres.
    3. Rasante: con U = envolvente superior <= terreno y L = envolvente inferior >= terreno, ambas con
       |dr/ds| <= pendiente_max, la rasante r = (U + L)/2 también cumple la pendiente y reparte
       cortes y rellenos. Un promedio móvil de ~30 m la alisa sin violar la pendiente.
    Devuelve coordenadas (fila, columna) del eje cada ~paso, distancia, terreno, rasante y métricas.
    """
    from scipy.ndimage import map_coordinates

    ny, nx = z.shape
    i, j = np.divmod(np.asarray(camino, dtype=np.int64), nx)
    P = np.c_[i, j].astype(float)
    n = len(P)
    paso = paso_m or dx

    def recta(a, b):
        k = max(2, int(math.ceil(math.hypot(*(b - a)) * 2)) + 1)
        t = np.linspace(0, 1, k)
        return a + (b - a) * t[:, None], t

    def factible(a, b):
        pts, t = recta(P[a], P[b])
        if mar is not None:
            ii = np.clip(np.rint(pts[:, 0]).astype(int), 0, ny - 1)
            jj = np.clip(np.rint(pts[:, 1]).astype(int), 0, nx - 1)
            if mar[ii, jj].any():
                return False
        if pendiente_max is None:
            return True
        zt = map_coordinates(z, pts.T, order=1, mode="nearest")
        L = math.hypot(*(P[b] - P[a])) * dx
        if abs(zt[-1] - zt[0]) > pendiente_max * L:
            return False
        if float(np.abs(zt - (zt[0] + (zt[-1] - zt[0]) * t)).max()) > tolerancia_m:
            return False
        if desvio_m is not None and b - a > 1:         # conservar las curvas ya trazadas con radio
            u = P[b] - P[a]
            lu = math.hypot(*u) or 1e-9
            dev = np.abs((P[a + 1:b, 0] - P[a, 0]) * u[1] - (P[a + 1:b, 1] - P[a, 1]) * u[0]) / lu
            if float(dev.max()) * dx > desvio_m:
                return False
        return True

    # 1. enderezado
    if n > 2:
        vert, k = [0], 0
        while k < n - 1:
            mejor, fallos = k + 1, 0
            for m in range(k + 2, min(n, k + 600)):
                if factible(k, m):
                    mejor, fallos = m, 0
                else:
                    fallos += 1
                    if fallos > 15:
                        break
            vert.append(mejor)
            k = mejor
        Q = P[vert]
    else:
        Q = P
    # 2. curvas
    radios = []
    if radio_m > 0 and len(Q) >= 2:
        # poses (punto, rumbo) en el medio de cada tramo y en los extremos, unidas por el camino de
        # Dubins de radio R: la curva más corta con curvatura <= 1/R entre dos poses
        R = radio_m / dx
        u = np.diff(Q, axis=0)
        th = np.arctan2(u[:, 0], u[:, 1])                      # rumbo en (fila, columna)
        poses = [(Q[0], th[0])] + [((Q[k] + Q[k + 1]) / 2, th[k]) for k in range(len(Q) - 1)] + [(Q[-1], th[-1])]
        out = [Q[0]]
        i_ = 0
        while i_ < len(poses) - 1:
            # si unir con la pose siguiente obliga a dar una vuelta (rulo), se salta esa pose
            mejor = None
            for j_ in range(i_ + 1, min(len(poses), i_ + 12)):
                (pa, ta), (pb, tb) = poses[i_], poses[j_]
                seg, giro = _dubins(pa, ta, pb, tb, R, paso=max(0.25, R / 6), con_giro=True)
                necesario = abs((tb - ta + math.pi) % (2 * math.pi) - math.pi)
                if giro <= necesario + 1.2 or j_ == len(poses) - 1:
                    mejor = (j_, seg)
                    break
                if mejor is None:
                    mejor = (j_, seg)
            j_, seg = mejor
            out.extend(seg[1:])
            i_ = j_
        Q = np.array(out)
        radios.append(radio_m)
    for _ in range(0 if radio_m > 0 else 2):
        if len(Q) < 3:
            break
        a, b = Q[:-1], Q[1:]
        medio = np.empty((2 * len(a), 2))
        medio[0::2] = 0.75 * a + 0.25 * b
        medio[1::2] = 0.25 * a + 0.75 * b
        Q = np.vstack([Q[:1], medio[1:-1], Q[-1:]])
    if not radios and len(Q) >= 3:                    # radio logrado (círculo por tres vértices seguidos)
        A, B, C = Q[:-2], Q[1:-1], Q[2:]
        ab, bc, ca = np.hypot(*(B - A).T), np.hypot(*(C - B).T), np.hypot(*(A - C).T)
        area2 = np.abs((B[:, 0] - A[:, 0]) * (C[:, 1] - A[:, 1]) - (B[:, 1] - A[:, 1]) * (C[:, 0] - A[:, 0]))
        rr = ab * bc * ca / np.maximum(2 * area2, 1e-12) * dx
        giro = area2 > 1e-9
        if giro.any():
            radios.append(float(rr[giro].min()))
    # remuestreo a ~paso
    seg = np.hypot(*np.diff(Q, axis=0).T) * dx
    s = np.r_[0, np.cumsum(seg)]
    largo = float(s[-1])
    m = int(min(20000, max(2, math.ceil(largo / paso) + 1)))
    sm = np.linspace(0, largo, m)
    eje = np.c_[np.interp(sm, s, Q[:, 0]), np.interp(sm, s, Q[:, 1])]
    recta_m = math.hypot(*(P[-1] - P[0])) * dx
    out = perfil_y_obras(eje, sm, z, dx, pendiente_max, ancho_m, rios, orden, costos, ancho_rio, inund, lago, area_rio)
    out.update({
        "largo_km": largo / 1e3,
        "sinuosidad": largo / max(recta_m, 1e-9),
        "vertices": int(len(Q)),
        "radio_min_m": float(min(radios)) if radios else None,
    })
    return out


def perfil_y_obras(eje, sm, z, dx, pendiente_max, ancho_m, rios=None, orden=None, costos: CostosObra | None = None,
                   ancho_rio=None, inund=None, lago=None, area_rio=None, extremos=None) -> dict:
    """Rasante y obras (puentes, viaductos, túneles, alcantarillas) de un eje en planta ya trazado: eje (fila, col) en
    los puntos sm [m]. Con extremos = (z0, z1) la rasante arranca y termina en esas cotas en vez de en el terreno (una
    vía que llega a otra a su altura). Lo usa trazado_vial y sirve para rehacer el perfil de una vía guardada."""
    from scipy.ndimage import map_coordinates
    m = len(sm)
    largo = float(sm[-1]) if m else 0.0
    ter = map_coordinates(z, eje.T, order=1, mode="nearest")
    ds = largo / max(m - 1, 1)
    # 3. rasante y obras
    k = costos or CostosObra()
    gal_rio = w_rio = hc_rio = tang_rio = None
    if rios is not None and ancho_rio is not None:       # franja de agua con el ancho real del río
        orden_rio, lecho_rio, gal_rio, w_rio, hc_rio, tang_rio = franja_de_rios(
            eje, rios, orden if orden is not None else rios.astype(np.int64), z, ancho_rio, dx, k.margen_orilla,
            inund, k.galibo_libre, lago, area_rio, k.galibo_por_ancho, k.galibo_min, k.galibo)
    elif rios is not None:
        orden_rio, lecho_rio = cruces_de_rios(eje, rios, orden, z)
    else:
        orden_rio, lecho_rio = np.zeros(m, np.int64), np.full(m, np.inf)
    # un río más ancho que un hilo de agua no se tapa con un terraplén y un cajón: va en puente (para el perfil cuenta
    # como un río de orden mayor que el de las alcantarillas)
    orden_dp = orden_rio
    if w_rio is not None:
        orden_dp = np.where((orden_rio > 0) & (w_rio > k.ancho_max_alcantarilla),
                            np.maximum(orden_rio, k.orden_alcantarilla + 1), orden_rio)
    ter_dp = ter
    if extremos is not None and m > 2:
        ter_dp = ter.copy()
        ter_dp[0], ter_dp[-1] = float(extremos[0]), float(extremos[1])
    obra = np.zeros(m, np.int64)
    ras = None
    rasante_ok = pendiente_max is None
    if pendiente_max is not None and m > 2:
        ras, ob = rasante_con_obras(ter_dp, sm, pendiente_max, ancho_m, orden_dp, lecho_rio, k, galibo_rio=gal_rio)
        if ras is not None:
            obra = ob
            rasante_ok = True
    if ras is None:                                   # sin pendiente (o sin solución): terreno alisado
        w = max(1, int(round(30.0 / max(ds, 1e-9))))
        ras = (np.convolve(np.pad(ter, w, mode="edge"), np.ones(2 * w + 1) / (2 * w + 1), mode="valid")
               if m > 2 else ter.copy())
    dz = np.diff(ras)
    h = ras - ter
    pend = np.abs(dz) / max(ds, 1e-9) if m > 1 else np.zeros(1)
    # limpieza de los túneles: solo donde hay montaña sobre la bóveda, unidos si los separa poco, ninguno de menos de
    # 40 m (la rasante no cambia, solo la obra de cada tramo)
    _corridas = _corridas_b
    obra = limpiar_tuneles(obra, ter, ras, sm, ds, ancho_m)
    tierra = obra == 0
    viad = obra == 1
    tun = obra == 2
    # un viaducto que cruza un río se llama puente
    tramos_via = []
    for a_m, b_m in _tramos_de(viad, sm, ds):
        sel = (sm >= a_m) & (sm <= b_m)
        tramos_via.append(("puente" if orden_rio[sel].any() else "viaducto", a_m, b_m))
    tramos_tun = [("tunel", a_m, b_m) for a_m, b_m in _tramos_de(tun, sm, ds)]
    # alcantarillas de cajón: cada tramo seguido de tierra sobre el agua de un río es un cruce bajo terraplén
    det_alc = []
    for a_, b_ in _corridas(tierra & (orden_rio > 0)):
        Wc = float(w_rio[a_:b_ + 1].max()) if w_rio is not None else 2.0
        hcc = float(hc_rio[a_:b_ + 1].max()) if hc_rio is not None else 0.5
        cm = (a_ + b_) // 2
        # dirección del río en el cruce (fila, col: hacia aguas abajo) y cota de su cauce: el cajón va alineado con el
        # río y con el piso a la altura del agua
        ti, tj = (float(tang_rio[cm, 0]), float(tang_rio[cm, 1])) if tang_rio is not None else (0.0, 0.0)
        zr = float(lecho_rio[cm]) if np.isfinite(lecho_rio[cm]) else float(ter[cm])
        # a la medida del arroyo: ancho 1,3·W + 0,3 m y alto según la creciente, desde 0,6 × 0,5 m (un tubo de cajón
        # para un hilo de agua; antes el mínimo era 1,2 × 1 m y en llano el cajón no cabía bajo un terraplén bajo)
        det_alc.append((float(sm[a_]), float(sm[b_]), float(np.clip(1.3 * Wc + 0.3, 0.6, 6.0)),
                        float(np.clip(0.4 + 0.6 * hcc, 0.5, 3.0)), tj, ti, zr))
    alcantarillas = len(det_alc)
    hh = np.where(tierra, h, 0.0)
    vol = float(np.sum(np.where(hh >= 0, hh * (ancho_m + k.talud_relleno * hh), -hh * (ancho_m - k.talud_corte * hh))) * ds)
    estructuras = sorted(tramos_via + tramos_tun, key=lambda e: e[1])
    return {
        "eje": eje, "d_m": sm, "terreno": ter, "rasante": ras, "obra": obra, "rasante_ok": bool(rasante_ok),
        "hay_agua": bool(np.any(orden_rio > 0)),
        "subida_m": float(dz[dz > 0].sum()),
        "bajada_m": float(-dz[dz < 0].sum()),
        "pendiente_max_pct": float(pend.max() * 100) if pend.size else 0.0,
        "pendiente_media_pct": float(np.mean(pend) * 100) if pend.size else 0.0,
        "corte_max_m": float(max(0.0, -hh.min())),
        "relleno_max_m": float(max(0.0, hh.max())),
        "movimiento_tierra_m3": vol,
        "puentes": len(tramos_via),
        "largo_puentes_m": float(sum(b - a for _, a, b in tramos_via)),
        "tramos_puente_m": [(a, b) for _, a, b in tramos_via],
        "tuneles": len(tramos_tun),
        "largo_tuneles_m": float(sum(b - a for _, a, b in tramos_tun)),
        "alcantarillas": alcantarillas,
        "alcantarillas_det": det_alc,
        "estructuras": estructuras,
    }


def evaluar_ruta(camino, capas: dict, dx: float, cv: CostoVia | None = None) -> dict:
    """Métricas de ingeniería de una ruta (lista de índices planos de celdas)."""
    cv = cv or CostoVia()
    z, rios, orden, mar, hand = (capas[k].ravel() for k in ("z", "rios", "strahler", "oceano", "hand"))
    nx = capas["z"].shape[1]
    i, j = np.divmod(camino, nx)
    L = dx * np.hypot(np.diff(i), np.diff(j))
    dz = np.diff(z[camino])
    p = np.abs(dz) / L
    z2 = capas["z"]
    for k in range(len(camino) - 1):                 # en saltos largos, pendiente sobre la recta del tramo
        di, dj = int(i[k + 1] - i[k]), int(j[k + 1] - j[k])
        K = max(abs(di), abs(dj))
        if K > 1:
            a0, b0 = int(i[k]), int(j[k])
            zz = [z2[a0, b0]]
            for (ca, cb, wb) in _muestras_tramo(di, dj):
                v = (1 - wb) * z2[a0 + ca[0], b0 + ca[1]]
                if wb > 0:
                    v += wb * z2[a0 + cb[0], b0 + cb[1]]
                zz.append(v)
            zz.append(z2[a0 + di, b0 + dj])
            p[k] = max(abs(zz[q + 1] - zz[q]) for q in range(K)) / (L[k] / K)
    tocadas = _densificar(camino, nx, rios)
    entra = rios[tocadas] & ~np.r_[False, rios[tocadas][:-1]]
    ordenes_puente = []
    for k in np.nonzero(entra)[0]:
        m = k
        o = 0
        while m < len(tocadas) and rios[tocadas[m]]:
            o = max(o, int(orden[tocadas[m]]))
            m += 1
        ordenes_puente.append(o)
    inund = (hand[tocadas] < cv.hand_inundable) & ~rios[tocadas] & ~mar[tocadas]
    f = _factor_superficie(capas, cv).ravel()
    costo = float(np.sum(L * (1 + (p / cv.pendiente_ref) ** 2) * 0.5 * (f[camino[:-1]] + f[camino[1:]]))
                  + sum(cv.puente_base * max(o, 1) ** cv.puente_exponente for o in ordenes_puente))
    largo = float(L.sum())
    recta = dx * math.hypot(i[-1] - i[0], j[-1] - j[0])
    return {
        "largo_km": largo / 1e3,
        "sinuosidad": largo / max(recta, 1e-9),
        "subida_m": float(dz[dz > 0].sum()),
        "bajada_m": float(-dz[dz < 0].sum()),
        "pendiente_max_pct": float(p.max() * 100) if p.size else 0.0,
        "pendiente_media_pct": float(np.sum(p * L) / max(largo, 1e-9) * 100),
        "tramo_sobre_pendiente_max_pct": float(L[p > cv.pendiente_max].sum() / max(largo, 1e-9) * 100),
        "puentes": len(ordenes_puente),
        "orden_max_puente": max(ordenes_puente, default=0),
        "pct_inundable": float(inund.mean() * 100),
        "cruza_mar": bool(mar[tocadas].any()),
        "costo": costo,
        **({"pct_bosque": float(np.mean(capas["cobertura"].ravel()[tocadas] == 5) * 100),
            "pct_humedal": float(np.mean(capas["cobertura"].ravel()[tocadas] == 6) * 100)}
           if "cobertura" in capas else {}),
    }


def pares_od(capas: dict, n: int, dx: float, dist_min_km: float = 8.0, semilla=None) -> list:
    """Sortea n pares origen-destino en tierra firme (fuera de ríos y bordes), separados al menos dist_min_km."""
    rng = np.random.default_rng(semilla)
    ny, nx = capas["z"].shape
    valido = ~capas["oceano"] & ~capas["rios"]
    valido[:2, :] = valido[-2:, :] = valido[:, :2] = valido[:, -2:] = False
    cand = np.flatnonzero(valido)
    pares = []
    for _ in range(50 * n):
        if len(pares) == n or cand.size < 2:
            break
        o, d = rng.choice(cand, 2, replace=False)
        (io, jo), (id_, jd) = divmod(int(o), nx), divmod(int(d), nx)
        if dx * math.hypot(io - id_, jo - jd) / 1e3 >= dist_min_km:
            pares.append((int(o), int(d)))
    return pares


def _linea_recta(o, d, nx):
    (io, jo), (id_, jd) = divmod(o, nx), divmod(d, nx)
    m = int(max(abs(id_ - io), abs(jd - jo))) * 2 + 1
    t = np.linspace(0, 1, m)
    c = np.rint(io + t * (id_ - io)).astype(np.int64) * nx + np.rint(jo + t * (jd - jo)).astype(np.int64)
    return c[np.r_[True, c[1:] != c[:-1]]]


UMBRAL_GRAFO_COMPLETO = 300_000     # celdas: por debajo, el grafo se arma una vez para todo el dominio
MAX_CELDAS_VENTANA = 4_000_000      # tamaño máximo de una ventana de ruteo


def _recortar(capas: dict, i0, i1, j0, j1) -> dict:
    forma = capas["z"].shape
    return {k: v[i0:i1, j0:j1] for k, v in capas.items()
            if isinstance(v, np.ndarray) and v.shape == forma}


def resolver_ruta(capas: dict, dx: float, o: int, d: int, cv: CostoVia | None = None,
                  solo_distancia: bool = False, margen_rel: float = 0.5):
    """
    Ruta de mínimo costo entre las celdas o y d. En dominios grandes busca dentro de una
    ventana alrededor de ambos puntos (margen = margen_rel x la separación, mínimo 48 celdas)
    y la agranda si no encuentra camino; así el ruteo funciona en mallas de millones de celdas.
    Devuelve el arreglo de celdas (índices planos del dominio completo) o None.
    """
    from scipy.sparse.csgraph import dijkstra

    cv = cv or CostoVia()
    ny, nx = capas["z"].shape
    (io, jo), (id_, jd) = divmod(int(o), nx), divmod(int(d), nx)
    m = max(48, int(margen_rel * max(abs(io - id_), abs(jo - jd))))
    if ny * nx <= UMBRAL_GRAFO_COMPLETO:
        m = max(ny, nx)
    while True:
        i0, i1 = max(0, min(io, id_) - m), min(ny, max(io, id_) + m + 1)
        j0, j1 = max(0, min(jo, jd) - m), min(nx, max(jo, jd) + m + 1)
        w = j1 - j0
        G = grafo_vial(_recortar(capas, i0, i1, j0, j1), dx, cv, solo_distancia)
        so, sd = (io - i0) * w + (jo - j0), (id_ - i0) * w + (jd - j0)
        _, pred = dijkstra(G, indices=so, return_predecessors=True)
        cam = _camino(pred, so, sd)
        if cam is not None:
            ci, cj = np.divmod(cam, w)
            return (ci + i0) * nx + (cj + j0)
        completo = i0 == 0 and j0 == 0 and i1 == ny and j1 == nx
        m *= 2
        siguiente = (min(ny, max(io, id_) + m + 1) - max(0, min(io, id_) - m)) * \
                    (min(nx, max(jo, jd) + m + 1) - max(0, min(jo, jd) - m))
        if completo or siguiente > MAX_CELDAS_VENTANA:
            return None


# 16 rumbos en orden angular (fila, columna)
_RUMBOS16 = [(0, 1), (1, 2), (1, 1), (2, 1), (1, 0), (2, -1), (1, -1), (1, -2),
             (0, -1), (-1, -2), (-1, -1), (-2, -1), (-1, 0), (-2, 1), (-1, 1), (-1, 2)]


def ruta_con_radio(capas: dict, dx: float, o: int, d: int, cv: CostoVia, radio_m: float,
                   camino_base=None, max_celdas: int = 90_000, holgura_curva: float = 1.0,
                   castigo_curva: float = 60.0, celda_rel: float = 0.5):
    """
    Ruta óptima con radio mínimo de curva R: Dijkstra sobre estados (celda, rumbo) con 16 rumbos.
    Un paso de largo L puede girar respecto al anterior a lo sumo L/R radianes (curvatura <= 1/R).
    En los pasos que siguen girando hacia el mismo lado (una curva, no un zigzag), la pendiente del terreno puede pasar de la máxima hasta
    en holgura_curva, pagando castigo_curva · L · exceso: es la plataforma (corte y relleno) donde
    se construye una curva de herradura; la rasante final la convierte en movimiento de tierra.
    La búsqueda se hace en un corredor alrededor de camino_base, de ancho ~max(3R, 400 m).
    Devuelve (celdas de la malla original, tamaño de celda usado en m) o (None, c).
    """
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra
    from scipy.ndimage import distance_transform_edt
    from dataclasses import replace as _rep

    ny, nx = capas["z"].shape
    f = max(1, _factor_paso(cv, dx), int(round(celda_rel * radio_m / dx)))   # celda ~R/2: todo paso puede girar al rumbo vecino
    if f > 1:
        cg, (og_, dg) = _grueso_con_extremos(capas, f, (o, d))
        # aquí un bloque grueso es mar si tiene CUALQUIER celda de mar: si no, la ruta recorta la costa por el agua
        Mi, Mj = cg["z"].shape[0] * f, cg["z"].shape[1] * f
        cg["oceano"] = capas["oceano"][:Mi, :Mj].reshape(Mi // f, f, Mj // f, f).any(axis=(1, 3))
        cg["oceano"].flat[og_] = cg["oceano"].flat[dg] = False
        # los bloques del origen y del destino llevan la cota real de esos puntos (el promedio del bloque bajaría
        # una cumbre o subiría un fondo de valle, y la ruta saldría demasiado corta para la pendiente)
        cg["z"] = cg["z"].copy()
        cg["z"].flat[og_], cg["z"].flat[dg] = capas["z"].flat[int(o)], capas["z"].flat[int(d)]
    else:
        cg, og_, dg = capas, int(o), int(d)
    c = dx * f
    nyg, nxg = cg["z"].shape
    base = np.zeros((nyg, nxg), bool)
    if camino_base is not None:
        bi, bj = np.divmod(np.asarray(camino_base), nx)
        base[np.minimum(bi // f, nyg - 1), np.minimum(bj // f, nxg - 1)] = True
    else:
        for k in _linea_recta(og_, dg, nxg):
            base.flat[k] = True
    base.flat[og_] = base.flat[dg] = True
    dist = distance_transform_edt(~base)
    ang = np.array([math.atan2(di, dj) for di, dj in _RUMBOS16])
    largo = np.array([c * math.hypot(di, dj) for di, dj in _RUMBOS16])
    cv_r = _rep(cv, pendiente_max=cv.pendiente_max + holgura_curva)

    def resolver(ancho_celdas):
        M = (dist <= ancho_celdas) & ~cg["oceano"]
        M.flat[og_] = M.flat[dg] = True
        ii, jj = np.nonzero(M)
        i0, i1, j0, j1 = ii.min(), ii.max() + 1, jj.min(), jj.max() + 1
        sub = _recortar(cg, i0, i1, j0, j1)
        Ms = M[i0:i1, j0:j1]
        h, w = Ms.shape
        lin = np.full(h * w, -1, np.int64)
        nc = int(Ms.sum())
        lin[Ms.ravel()] = np.arange(nc)
        ids = np.arange(h * w).reshape(h, w)
        puente = np.where(sub["rios"], cv.puente_base * np.maximum(sub["strahler"], 1).astype(float) ** cv.puente_exponente, 0.0)
        inund = _factor_superficie(sub, cv)
        # estado = (celda, rumbo, sentido del último giro: 0 recto, 1 izquierda, 2 derecha) -> 48 por celda
        E = 48
        src, dst, pes = [], [], []
        for k2, (di, dj) in enumerate(_RUMBOS16):
            S, T, ok, peso, p = _tramos(sub, c, cv_r, di, dj, puente, inund, devolver_p=True)
            ok &= Ms[S] & Ms[T]
            u, v = lin[ids[S][ok]].astype(np.int32), lin[ids[T][ok]].astype(np.int32)
            pp, pw = p[ok], peso[ok]
            estricto = pp <= cv.pendiente_max
            pw = (pw + castigo_curva * largo[k2] * np.maximum(pp - cv.pendiente_max, 0.0)).astype(np.float64)
            for k1 in range(16):
                dg_ = (ang[k2] - ang[k1] + math.pi) % (2 * math.pi) - math.pi
                giro = abs(dg_)
                if giro > largo[k2] / radio_m + 1e-9:
                    continue
                s_new = 0 if giro < 1e-6 else (1 if dg_ > 0 else 2)
                for s_prev in range(3):
                    # la holgura de pendiente solo vale si se sigue girando hacia el mismo lado (curva real)
                    sel = slice(None) if (s_new and s_new == s_prev) else estricto
                    src.append(u[sel] * E + k1 * 3 + s_prev)
                    dst.append(v[sel] * E + k2 * 3 + s_new)
                    pes.append(pw[sel])
        if cv.tuneles or cv.viaductos:                   # túneles y viaductos: tramos rectos largos en uno de los 16 rumbos
            a, b, kt, ct = aristas_obras(sub, c, cv, dirs=_RUMBOS16, paso=max(1, int(math.ceil(math.sqrt(h * w / 40_000)))))
            ua, ub = lin[a], lin[b]
            ok = (ua >= 0) & (ub >= 0)
            ua, ub, kt, ct = ua[ok], ub[ok], kt[ok], ct[ok]
            for k2 in range(16):
                selk = kt == k2
                if not selk.any():
                    continue
                for k1 in range(16):
                    giro = abs((ang[k2] - ang[k1] + math.pi) % (2 * math.pi) - math.pi)
                    if giro > largo[k2] / radio_m + 1e-9:
                        continue
                    for s_prev in range(3):
                        src.append(ua[selk] * E + k1 * 3 + s_prev)
                        dst.append(ub[selk] * E + k2 * 3)
                        pes.append(ct[selk])
        n = nc * E
        G = csr_matrix((np.concatenate(pes), (np.concatenate(src), np.concatenate(dst))), shape=(n, n))
        del src, dst, pes
        so = lin[(og_ // nxg - i0) * w + (og_ % nxg - j0)]
        sd = lin[(dg // nxg - i0) * w + (dg % nxg - j0)]
        dd, pred, _ = dijkstra(G, indices=[so * E + k for k in range(E)], min_only=True, return_predecessors=True)
        fin = sd * E + int(np.argmin(dd[sd * E: sd * E + E]))
        if not np.isfinite(dd[fin]):
            return None
        est = [fin]
        while pred[est[-1]] >= 0:
            est.append(pred[est[-1]])
        celdas_sub = np.nonzero(Ms.ravel())[0][np.array(est[::-1]) // E]
        ci, cj = np.divmod(celdas_sub, w)
        cam = (ci + i0) * nxg + (cj + j0)
        return cam[np.r_[True, cam[1:] != cam[:-1]]]

    ancho = max(3 * radio_m, 400.0) / c
    area = lambda a: int(((dist <= a) & ~cg["oceano"]).sum())
    while ancho > 2 and area(ancho) > max_celdas:
        ancho *= 0.8
    cam = resolver(ancho)
    if cam is None and area(ancho * 2.5) <= max_celdas * 1.5:
        cam = resolver(ancho * 2.5)
    if cam is None:
        return None, c
    return (_a_fino(cam, f, nx, nxg) if f > 1 else cam), c


@nb.njit(cache=True)
def _cuello_de_botella(src, dst, peso, orden, n, o, d):
    """Kruskal con unión-búsqueda: agrega aristas de menor a mayor peso hasta conectar o y d.
    Devuelve el peso de la arista que los conecta (el mínimo 'peor tramo' posible) o -1."""
    padre = np.arange(n)
    for k in orden:
        a = src[k]
        while padre[a] != a:
            padre[a] = padre[padre[a]]
            a = padre[a]
        b = dst[k]
        while padre[b] != b:
            padre[b] = padre[padre[b]]
            b = padre[b]
        if a != b:
            padre[a] = b
            ro = o
            while padre[ro] != ro:
                ro = padre[ro]
            rd = d
            while padre[rd] != rd:
                rd = padre[rd]
            if ro == rd:
                return peso[k]
    return -1.0


def _factor_paso(cv: "CostoVia", dx: float) -> int:
    """Cuántas celdas por lado agrupa el ruteo para que un tramo mida al menos cv.paso_m."""
    if not cv.paso_m or cv.paso_m <= 1.5 * dx:
        return 1
    return max(1, int(round(cv.paso_m / dx)))


def agregar_capas(capas: dict, f: int) -> dict:
    """Capas a una resolución f veces más gruesa (bloques de f x f celdas): elevación promedio
    (alisa la microtopografía), un bloque es mar solo si es todo mar, es río si contiene río."""
    forma = capas["z"].shape
    Mi, Mj = (forma[0] // f) * f, (forma[1] // f) * f
    out = {}
    for k, v in capas.items():
        if not (isinstance(v, np.ndarray) and v.shape == forma):
            continue
        b = v[:Mi, :Mj].reshape(Mi // f, f, Mj // f, f)
        if k == "oceano":
            out[k] = b.all(axis=(1, 3))
        elif k in ("strahler", "area", "longitud_flujo"):
            out[k] = b.max(axis=(1, 3))
        elif k == "hand":
            out[k] = b.min(axis=(1, 3))
        elif k in ("cobertura", "litologia", "receptor"):
            out[k] = b[:, f // 2, :, f // 2]
        elif v.dtype == bool:
            out[k] = b.any(axis=(1, 3))
        else:
            out[k] = b.mean(axis=(1, 3))
    return out


def _a_grueso(k, nx, f, forma_g):
    i, j = divmod(int(k), nx)
    return min(i // f, forma_g[0] - 1) * forma_g[1] + min(j // f, forma_g[1] - 1)


def _a_fino(cam, f, nx, nxg):
    i, j = np.divmod(np.asarray(cam), nxg)
    return (i * f + f // 2) * nx + (j * f + f // 2)


def _grueso_con_extremos(capas, f, puntos):
    cg = agregar_capas(capas, f)
    cg["oceano"] = cg["oceano"].copy()
    nx = capas["z"].shape[1]
    idx = [_a_grueso(k, nx, f, cg["z"].shape) for k in puntos]
    for k in idx:                                    # los extremos elegidos siempre son tierra
        cg["oceano"].flat[k] = False
    return cg, idx


def pendiente_minima_factible(capas: dict, dx: float, o: int, d: int, cv: CostoVia | None = None):
    """
    Menor pendiente máxima de diseño (m/m) con la que existe una ruta entre o y d: el camino
    cuyo tramo más empinado es el menos empinado posible (camino minimax, exacto). None si no
    hay camino por tierra (p. ej. islas distintas). En dominios grandes usa una ventana.
    """
    cv = cv or CostoVia()
    f = _factor_paso(cv, dx)
    if f > 1:                                        # tramos de al menos paso_m metros
        from dataclasses import replace as _rep
        cg, (og_, dg) = _grueso_con_extremos(capas, f, (o, d))
        return pendiente_minima_factible(cg, dx * f, og_, dg, _rep(cv, paso_m=0))
    ny, nx = capas["z"].shape
    (io, jo), (id_, jd) = divmod(int(o), nx), divmod(int(d), nx)
    m = max(48, int(0.5 * max(abs(io - id_), abs(jo - jd))))
    if ny * nx <= UMBRAL_GRAFO_COMPLETO:
        m = max(ny, nx)
    i0, i1 = max(0, min(io, id_) - m), min(ny, max(io, id_) + m + 1)
    j0, j1 = max(0, min(jo, jd) - m), min(nx, max(jo, jd) + m + 1)
    sub = _recortar(capas, i0, i1, j0, j1)
    G = grafo_vial(sub, dx, cv, peso_pendiente=True).tocoo()      # aristas por tierra con su pendiente
    p = G.data
    w = j1 - j0
    r = _cuello_de_botella(G.row.astype(np.int64), G.col.astype(np.int64), p, np.argsort(p, kind="stable"),
                           sub["z"].size, (io - i0) * w + (jo - j0), (id_ - i0) * w + (jd - j0))
    return None if r < 0 else float(r)


def benchmark_ruteo(capas: dict, dx: float, pares: list | None = None, n_pares: int = 20,
                    cv: CostoVia | None = None, dist_min_km: float = 8.0, semilla=0,
                    metodos=METODOS_RUTA) -> dict:
    """
    Resuelve cada par O-D con:
      'optima'    : mínimo costo con restricciones (Dijkstra sobre grafo_vial)  -> la etiqueta
      'mas_corta' : camino más corto que solo evita el mar (sin ingeniería)
      'recta'     : línea recta (referencia; puede cruzar el mar)
    y evalúa todas con las mismas métricas. Devuelve {'filas', 'rutas', 'pares', 'cv'}.
    """
    from scipy.sparse.csgraph import dijkstra

    cv = cv or CostoVia()
    ny, nx = capas["z"].shape
    pares = pares if pares is not None else pares_od(capas, n_pares, dx, dist_min_km, semilla)
    f = _factor_paso(cv, dx)
    if f > 1:
        # malla más fina que el tramo mínimo: se rutea sobre el terreno agregado y las rutas se
        # devuelven en celdas de la malla original (centro de cada bloque)
        from dataclasses import replace as _rep
        planos = [k for par in pares for k in par]
        cg, idx = _grueso_con_extremos(capas, f, planos)
        pg = list(zip(idx[0::2], idx[1::2]))
        b = benchmark_ruteo(cg, dx * f, pares=pg, cv=_rep(cv, paso_m=0), metodos=metodos)
        nxg = cg["z"].shape[1]
        b["rutas"] = {k: _a_fino(v, f, nx, nxg) for k, v in b["rutas"].items()}
        for fila in b["filas"]:
            fila["origen"], fila["destino"] = pares[fila["par"]]
        b.update(pares=pares, cv=cv, factor_paso=f, dx_ruteo=dx * f)
        return b
    grafos = {}
    if ny * nx <= UMBRAL_GRAFO_COMPLETO:          # dominio pequeño: un grafo para todos los pares
        if "optima" in metodos:
            grafos["optima"] = grafo_vial(capas, dx, cv)
        if "mas_corta" in metodos:
            grafos["mas_corta"] = grafo_vial(capas, dx, cv, solo_distancia=True)
    filas, rutas = [], {}
    for k, (o, d) in enumerate(pares):
        for metodo in metodos:
            if metodo == "recta":
                cam = _linea_recta(o, d, nx)
            elif metodo in grafos:
                _, pred = dijkstra(grafos[metodo], indices=o, return_predecessors=True)
                cam = _camino(pred, o, d)
            else:                                   # dominio grande: ventana alrededor del par
                cam = resolver_ruta(capas, dx, o, d, cv, solo_distancia=(metodo == "mas_corta"))
            fila = {"par": k, "metodo": metodo, "origen": o, "destino": d, "factible": cam is not None}
            if cam is not None:
                fila.update(evaluar_ruta(cam, capas, dx, cv))
                if metodo == "recta":
                    fila["factible"] = not fila["cruza_mar"] and fila["tramo_sobre_pendiente_max_pct"] == 0
                rutas[(k, metodo)] = cam
            filas.append(fila)
    return {"filas": filas, "rutas": rutas, "pares": pares, "cv": cv}


def mostrar_rutas(ax, capas, dx, bench, pares=None, metodos=("optima", "mas_corta", "recta")):
    estilos = {"optima": dict(c="#d62728", lw=2.0), "mas_corta": dict(c="#1f1f1f", lw=1.0, ls="--"),
               "recta": dict(c="#7f7f7f", lw=0.8, ls=":")}
    nx = capas["z"].shape[1]
    pares = range(len(bench["pares"])) if pares is None else pares
    ya = set()
    for k in pares:
        for m in metodos:
            cam = bench["rutas"].get((k, m))
            if cam is None:
                continue
            i, j = np.divmod(cam, nx)
            ax.plot((j + 0.5) * dx / 1e3, (i + 0.5) * dx / 1e3, label=None if m in ya else m, **estilos[m])
            ya.add(m)
        o, d = bench["pares"][k]
        for q, mk in ((o, "o"), (d, "s")):
            i, j = divmod(q, nx)
            ax.plot((j + 0.5) * dx / 1e3, (i + 0.5) * dx / 1e3, mk, c="white", mec="k", ms=6)
    ax.legend(loc="lower right", fontsize=8)


def exportar_rutas_geojson(bench: dict, capas: dict, dx: float, ruta: str, crs: str = CRS_DEFECTO,
                           origen=ORIGEN_DEFECTO) -> int:
    """Exporta las rutas del benchmark como líneas GeoJSON (WGS84) con sus métricas."""
    from pyproj import Transformer

    tr = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    nx = capas["z"].shape[1]
    feats = []
    for f in bench["filas"]:
        cam = bench["rutas"].get((f["par"], f["metodo"]))
        if cam is None:
            continue
        eje = bench.get("ejes", {}).get((f["par"], f["metodo"]))   # trazado suavizado, si lo hay
        props = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in f.items()}
        obras = []
        if eje is not None:
            i, j, zr, extra = eje[:4]
            props.update({k: (round(v, 4) if isinstance(v, float) else v) for k, v in extra.items()})
            if len(eje) > 5:                              # tramos de puente, viaducto y túnel como líneas aparte
                d_m, estructuras = eje[4], eje[5]
                for tipo, a_m, b_m in estructuras:
                    sel = (d_m >= a_m) & (d_m <= b_m)
                    if sel.sum() >= 2:
                        obras.append((tipo, a_m, b_m, np.asarray(i)[sel], np.asarray(j)[sel], np.asarray(zr)[sel]))
        else:
            i, j = np.divmod(cam, nx)
            zr = capas["z"].ravel()[cam]
        lon, lat = tr.transform(origen[0] + (np.asarray(j) + 0.5) * dx, origen[1] + (np.asarray(i) + 0.5) * dx)
        feats.append({"type": "Feature", "properties": props,
                      "geometry": {"type": "LineString",
                                   "coordinates": [[round(a, 7), round(b, 7), round(float(c), 2)] for a, b, c in zip(lon, lat, zr)]}})
        for tipo, a_m, b_m, oi, oj, oz in obras:
            lo2, la2 = tr.transform(origen[0] + (oj + 0.5) * dx, origen[1] + (oi + 0.5) * dx)
            feats.append({"type": "Feature",
                          "properties": {"metodo": f["metodo"], "obra": tipo, "desde_km": round(a_m / 1000, 4),
                                         "hasta_km": round(b_m / 1000, 4), "largo_m": round(b_m - a_m, 1)},
                          "geometry": {"type": "LineString",
                                       "coordinates": [[round(a, 7), round(b, 7), round(float(c), 2)] for a, b, c in zip(lo2, la2, oz)]}})
    with open(ruta, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": feats}, fh)
    return len(feats)


# ----------------------------------------------------------------------------
# Generación masiva de datasets
# ----------------------------------------------------------------------------
RANGOS_DEFECTO = {
    "forma": list(FORMAS[:4]),
    "altura_rel": (0.5, 2.0),          # x relieve_referencia(L)
    "rugosidad": (0.05, 0.20),
    "beta": (2.6, 3.4),
    "K": (2e-6, 1.5e-5),
    "m": (0.4, 0.6),
    "D_rel": (0.2, 3.0),               # x difusividad de referencia de la escala
    "U_rel": (0.0, 5e-4),              # tasas tectónicas a la escala de referencia (25.6 km);
                                       # se multiplican por relieve_referencia(L)/1000
    "G": (0.0, 1.5),
    "D_mar_rel": (0.4, 4.0),           # x difusividad marina de referencia de la escala
    "L_mar_rel": (0.02, 0.15),         # x L (lado del dominio)
    "lluvia": list(LLUVIAS),
    "viento_hacia": (0.0, 360.0),
    "litologia": list(LITOLOGIAS),
    "contraste_K": (2.0, 10.0),
    "espesor_capa_rel": (0.05, 0.3),   # x altura
    "buzamiento": (0.0, 25.0),
    "dir_buzamiento": (0.0, 360.0),
    "falla": [False, True],
    "falla_U_rel": (-5e-4, 1.5e-3),
    "falla_rumbo": (0.0, 180.0),
    "falla_x": (0.3, 0.7),
    "falla_y": (0.3, 0.7),
    "pliegue": [False, True],
    "pliegue_U_rel": (1e-4, 8e-4),
    "pliegue_longitud_rel": (0.12, 0.4),  # x L
    "pliegue_rumbo": (0.0, 180.0),
    "pliegue_amplitud_capas": (0.0, 300.0),
    "T_mar": (4.0, 28.0),              # clima: de frío (páramo, nieve) a tropical
    "continental": [False, True],      # isla con mar o trozo de continente sin mar
}


def nucleos_fisicos() -> int:
    """Núcleos físicos de la CPU. Más procesos que núcleos físicos no acelera esta carga
    (los hilos SMT compiten por las mismas unidades de cálculo)."""
    try:
        import psutil
        n = psutil.cpu_count(logical=False)
        if n:
            return n
    except ImportError:
        pass
    return max(1, (os.cpu_count() or 2) // 2)


def _rutas_de_muestra(t: dict, an: dict, sem: int, res: "Resultado") -> dict:
    """Benchmark de ruteo de una muestra: guarda rutas (npz/GeoJSON) y devuelve un resumen."""
    i, dx, carpeta = t["i"], t["dx"], t["carpeta"]
    c = capas_completas(res, an)
    b = benchmark_ruteo(c, dx, n_pares=t["pares_ruteo"], cv=t.get("costo_via"),
                        dist_min_km=t.get("dist_min_km", 0.3 * t["N"] * dx / 1e3), semilla=sem)
    guardar = {"od": np.array(b["pares"], dtype=np.int64).reshape(-1, 2)}
    claves = ["factible", "largo_km", "sinuosidad", "subida_m", "pendiente_max_pct", "puentes", "costo"]
    for m in METODOS_RUTA:
        fs = [f for f in b["filas"] if f["metodo"] == m]
        caminos = [b["rutas"].get((f["par"], m), np.zeros(0, np.int64)) for f in fs]
        guardar[f"{m}_ptr"] = np.cumsum([0] + [len(x) for x in caminos]).astype(np.int64)
        guardar[f"{m}_celdas"] = np.concatenate(caminos) if caminos else np.zeros(0, np.int64)
        for k in claves:
            guardar[f"{m}_{k}"] = np.array([f.get(k, np.nan) for f in fs], dtype=float)
    np.savez_compressed(os.path.join(carpeta, f"terreno_{i:05d}_rutas.npz"), **guardar)
    if t["formato"] in ("geotiff", "ambos"):
        exportar_rutas_geojson(b, c, dx, os.path.join(carpeta, f"terreno_{i:05d}_rutas.geojson"),
                               t["crs"], t["origen"])
    opt = [f for f in b["filas"] if f["metodo"] == "optima"]
    ok = [f for f in opt if f["factible"]]
    media = lambda k: float(np.mean([f[k] for f in ok])) if ok else float("nan")
    return {"rutas_pares": len(opt), "rutas_factibles_pct": 100.0 * len(ok) / max(len(opt), 1),
            "ruta_sinuosidad_media": media("sinuosidad"), "ruta_puentes_medios": media("puentes"),
            "ruta_costo_medio_km": media("costo") / 1e3}


def _generar_muestra(t: dict) -> dict:
    """Simula, analiza y guarda UNA muestra (corre en un proceso trabajador)."""
    i, sem, g, dx, carpeta, formato = t["i"], t["sem"], t["g"], t["dx"], t["carpeta"], t["formato"]
    nombre = f"terreno_{i:05d}.npz" if formato != "geotiff" else f"terreno_{i:05d}.tif"
    fila = {"indice": i, "archivo": nombre, "semilla": sem, "N": t["N"], "dx": dx,
            "tiempo_total": t["tiempo_total"], **g}
    try:
        t0 = time.time()
        e = escala(t["N"] * dx / 1000, dx)
        L = t["N"] * dx
        # rangos relativos -> valores absolutos a la escala del dominio
        g = dict(g)
        rel_h = g.pop("altura_rel", 1.0)
        if "altura" not in g:
            g["altura"] = rel_h * relieve_referencia(L / 1000)
        f_tect = relieve_referencia(L / 1000) / 1000.0
        for base, ref in (("L_mar", L), ("pliegue_longitud", L), ("espesor_capa", g["altura"]),
                          ("D", e["params"]["D"]), ("D_mar", e["params"]["D_mar"]),
                          ("U", f_tect), ("falla_U", f_tect), ("pliegue_U", f_tect)):
            if base + "_rel" in g:
                rel = g.pop(base + "_rel")
                if base not in g:            # un valor absoluto explícito tiene prioridad
                    g[base] = rel * ref
        fila.update(g)
        z0 = terreno_inicial(t["N"], forma=g["forma"], altura=g["altura"], rugosidad=g["rugosidad"],
                             beta=g["beta"], semilla=sem, continental=bool(g.get("continental", False)))
        campos = Parametros.__dataclass_fields__
        p = Parametros(**{**e["params"], "dx": dx, "tiempo_total": t["tiempo_total"], "dt": t["dt"],
                          "semilla_litologia": sem, **{k: v for k, v in g.items() if k in campos}})
        res = simular(z0, p, n_capturas=2, verbose=False)
        an = analizar(res.z, dx, res.precipitacion, p.nivel_mar, t["umbral_celdas"])
        c = an["capas"]
        if formato in ("npz", "ambos"):
            np.savez_compressed(os.path.join(carpeta, f"terreno_{i:05d}.npz"), z=res.z.astype(np.float32),
                                z0=z0.astype(np.float32),
                                area=c["area"].astype(np.float32), pendiente=c["pendiente"].astype(np.float32),
                                rios=c["rios"], strahler=c["strahler"].astype(np.int8),
                                hand=c["hand"].astype(np.float32), twi=c["twi"].astype(np.float32),
                                oceano=c["oceano"], sedimento=res.sedimento.astype(np.float32),
                                precipitacion=res.precipitacion.astype(np.float32), litologia=res.litologia,
                                levantamiento=res.levantamiento.astype(np.float32),
                                caudal=c["caudal"].astype(np.float32),
                                **({"vegetacion": res.vegetacion.astype(np.float32), "cobertura": res.cobertura,
                                    "temperatura": res.temperatura.astype(np.float32)}
                                   if res.vegetacion is not None else {}))
        if formato in ("geotiff", "ambos"):
            exportar_geotiff(capas_exportables(res, an), carpeta, dx, f"terreno_{i:05d}", t["crs"], t["origen"],
                             multibanda=True, metadatos={**g, "semilla": sem})
            exportar_rios_geojson(an, os.path.join(carpeta, f"terreno_{i:05d}_rios.geojson"), t["crs"], t["origen"])
        fila.update({k: v for k, v in an["metricas"].items() if k != "segmentos_por_orden"})
        if t.get("pares_ruteo", 0) > 0:
            fila.update(_rutas_de_muestra(t, an, sem, res))
        fila["segundos"] = round(time.time() - t0, 2)
    except Exception as e:  # una muestra fallida no tumba el lote
        fila["error"] = f"{type(e).__name__}: {e}"
    return fila


def generar_lote(n_muestras: int, carpeta: str, N: int = 128, dx: float = 100.0, L_km: float | None = None,
                 tiempo_total: float = 1.0e6, dt: float = 1.0e4, rangos: dict | None = None,
                 semilla: int = 0, umbral_celdas: int | None = None, verbose: bool = True,
                 formato: str = "geotiff", crs: str = CRS_DEFECTO, origen=ORIGEN_DEFECTO,
                 n_procesos: int | None = None, pares_ruteo: int = 0,
                 costo_via: CostoVia | None = None) -> list[dict]:
    """
    Genera n_muestras terrenos con parámetros aleatorios y los guarda en 'carpeta'.
    Tamaño: N x N celdas de dx metros, o L_km de lado (entonces N = L_km·1000/dx). Los
    rangos con sufijo _rel (altura, L_mar, pliegue_longitud, espesor_capa) se escalan al
    dominio, así que los mismos rangos sirven de 1 km a 50 km. Archivos:
      terreno_00000.npz  -> z, z0, area, caudal, pendiente, rios, strahler, hand, twi, oceano,
                            sedimento, precipitacion, litologia, levantamiento, vegetacion,
                            cobertura, temperatura
      terreno_00000.tif + terreno_00000_rios.geojson  (si formato = 'geotiff' o 'ambos';
                            GeoTIFF multibanda con una banda por capa)
      metadatos.csv / metadatos.jsonl -> parámetros + métricas de cada muestra

    pares_ruteo: si > 0, sortea esos pares origen-destino por terreno y guarda
    terreno_00000_rutas.npz con las rutas 'optima', 'mas_corta' y 'recta' (celdas de cada
    ruta en '<metodo>_celdas', cortadas por '<metodo>_ptr') y sus métricas (+ GeoJSON si
    formato incluye geotiff). Modelo de costo: costo_via (CostoVia).
    n_procesos: procesos en paralelo (por defecto, los núcleos físicos; 1 = secuencial). Cada muestra
    es independiente y su semilla se fija antes de repartir el trabajo, así que el dataset
    es reproducible y no depende de cuántos procesos se usen.
    """
    if L_km is not None:                 # tamaño del dominio en km -> N celdas de dx metros
        N = int(round(L_km * 1000 / dx))
    if formato not in ("npz", "geotiff", "ambos"):
        raise ValueError("formato debe ser 'npz', 'geotiff' o 'ambos'")
    rangos = {**RANGOS_DEFECTO, **(rangos or {})}
    rng = np.random.default_rng(semilla)
    os.makedirs(carpeta, exist_ok=True)

    def muestrear(clave):
        v = rangos[clave]
        if isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(t, (int, float)) and not isinstance(t, bool) for t in v):
            return float(rng.uniform(*v))
        if isinstance(v, (list, tuple)):
            return v[rng.integers(len(v))]
        return v

    # Los parámetros se sortean aquí, en orden: el resultado es idéntico con 1 o N procesos.
    tareas = []
    for i in range(n_muestras):
        sem = int(rng.integers(2 ** 31))
        g = {k: muestrear(k) for k in rangos}
        tareas.append(dict(i=i, sem=sem, g=g, N=N, dx=dx, tiempo_total=tiempo_total, dt=dt,
                           umbral_celdas=umbral_celdas, formato=formato, carpeta=carpeta, crs=crs, origen=origen,
                           pares_ruteo=pares_ruteo, costo_via=costo_via))

    if n_procesos is None:
        n_procesos = nucleos_fisicos()
    n_procesos = max(1, min(n_procesos, n_muestras))
    t0 = time.time()
    filas = [None] * n_muestras

    def avance(hechas):
        if verbose:
            seg = time.time() - t0
            resta = seg / hechas * (n_muestras - hechas)
            print(f"\r  {hechas}/{n_muestras}  ({seg:.0f} s, faltan ~{resta:.0f} s, {n_procesos} procesos)   ", end="")

    if n_procesos == 1:
        for k, t in enumerate(tareas, 1):
            filas[t["i"]] = _generar_muestra(t)
            avance(k)
    else:
        import concurrent.futures as cf
        import multiprocessing as mp
        with cf.ProcessPoolExecutor(max_workers=n_procesos, mp_context=mp.get_context("spawn")) as ex:
            futuros = [ex.submit(_generar_muestra, t) for t in tareas]
            for k, fu in enumerate(cf.as_completed(futuros), 1):
                fila = fu.result()
                filas[fila["indice"]] = fila
                avance(k)
    if verbose:
        errores = sum(1 for f in filas if f.get("error"))
        print(f"\n  listo: {n_muestras - errores} muestras en {time.time()-t0:.1f} s"
              + (f"  ({errores} con error, ver columna 'error')" if errores else ""))
    with open(os.path.join(carpeta, "metadatos.jsonl"), "w", encoding="utf-8") as f:
        for fila in filas:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")
    with open(os.path.join(carpeta, "metadatos.csv"), "w", newline="", encoding="utf-8") as f:
        claves = list(dict.fromkeys(k for fila in filas for k in fila))
        w = csv.DictWriter(f, fieldnames=claves)
        w.writeheader()
        w.writerows(filas)
    return filas
