"""
Genera un dataset de terrenos sintéticos en varias escalas.

    python generar_dataset.py                  # 1000 terrenos en tres escalas -> dataset/
    python generar_dataset.py --total 200 --salida prueba

Cada escala queda en su carpeta (GeoTIFF multibanda + ríos y rutas en GeoJSON + rutas en .npz +
metadatos). Al final escribe dataset/indice.csv con todas las muestras y dataset/RESUMEN.md.
Una escala ya completa (tiene metadatos.csv con todas sus muestras) se salta al relanzar.
"""
import argparse
import csv
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import orografia as og  # noqa: E402

ESCALAS = [  # (nombre, lado en km, celda en m, semilla)
    ("regional_12.8km_25m", 12.8, 25.0, 1001),
    ("cuenca_5km_10m", 5.0, 10.0, 2002),
    ("ladera_2km_5m", 2.0, 5.0, 3003),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--total", type=int, default=1000)
    ap.add_argument("--salida", default="dataset")
    ap.add_argument("--pares", type=int, default=10, help="pares origen-destino de ruteo por terreno")
    a = ap.parse_args()

    os.makedirs(a.salida, exist_ok=True)
    n_por = [a.total // len(ESCALAS) + (1 if k < a.total % len(ESCALAS) else 0) for k in range(len(ESCALAS))]
    t0 = time.time()
    filas_todas = []
    for (nombre, L, dx, sem), n in zip(ESCALAS, n_por):
        carpeta = os.path.join(a.salida, nombre)
        meta = os.path.join(carpeta, "metadatos.csv")
        if os.path.exists(meta) and sum(1 for _ in open(meta, encoding="utf-8")) - 1 >= n:
            print(f"[{nombre}] ya está completa, se salta", flush=True)
            filas = list(csv.DictReader(open(meta, encoding="utf-8")))
        else:
            print(f"[{nombre}] {n} terrenos de {L} km con celdas de {dx:g} m", flush=True)
            t = time.time()
            filas = og.generar_lote(n, carpeta, L_km=L, dx=dx, semilla=sem, pares_ruteo=a.pares,
                                    formato="geotiff", verbose=True)
            print(f"[{nombre}] listo en {(time.time() - t) / 60:.1f} min", flush=True)
        for f in filas:
            filas_todas.append({"escala": nombre, "carpeta": nombre, **f})

    claves = list(dict.fromkeys(k for f in filas_todas for k in f))
    with open(os.path.join(a.salida, "indice.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=claves)
        w.writeheader()
        w.writerows(filas_todas)

    errores = [f for f in filas_todas if f.get("error")]
    tam = sum(os.path.getsize(os.path.join(r, x)) for r, _, fs in os.walk(a.salida) for x in fs) / 1e9
    with open(os.path.join(a.salida, "RESUMEN.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# Dataset de terrenos sintéticos\n\n{len(filas_todas)} terrenos, {tam:.1f} GB, "
                 f"generado en {(time.time() - t0) / 3600:.1f} h. Errores: {len(errores)}.\n\n")
        fh.write("| Carpeta | Terrenos | Lado | Celda | Malla |\n|---|---|---|---|---|\n")
        for (nombre, L, dx, _), n in zip(ESCALAS, n_por):
            fh.write(f"| `{nombre}` | {n} | {L} km | {dx:g} m | {int(round(L * 1000 / dx))}² |\n")
        fh.write("\nPor terreno: `terreno_NNNNN.tif` (GeoTIFF multibanda; nombres de banda en la descripción "
                 "de cada banda), `terreno_NNNNN_rios.geojson`, `terreno_NNNNN_rutas.geojson` y "
                 "`terreno_NNNNN_rutas.npz` (pares O-D y celdas de las rutas óptima, más corta y recta). "
                 "`indice.csv` reúne parámetros y métricas de todas las muestras.\n")
    print(json.dumps({"terrenos": len(filas_todas), "errores": len(errores), "GB": round(tam, 2),
                      "horas": round((time.time() - t0) / 3600, 2)}), flush=True)


if __name__ == "__main__":
    main()
