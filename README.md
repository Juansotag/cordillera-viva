# Simulador de orografía

Genera terrenos sintéticos por evolución de paisaje (erosión fluvial, laderas, sedimentos y deltas, lluvia orográfica, ciclos glaciales, litología, sistemas de fallas curvas y pliegues, vegetación), con redes hidrográficas fractales y una capa de agua completa (cauces con ancho y profundidad, lagos, nivel freático, régimen de los ríos y creciente de diseño). Sirve para producir datos de entrenamiento para ruteo de vías, inundación, movimientos en masa y cobertura del suelo.

## Archivos

| Archivo | Para qué |
|---|---|
| `orografia.py` | el motor (numba). Todo lo demás lo usa |
| `simulador_orografia.ipynb` | notebook explicativo: cada fenómeno, métricas, laboratorio interactivo |
| `app/servidor.py` + `app/static/index.html` | herramienta web local: generar mapas, verlos en 2D y 3D, rutear con clics, descargar |
| `app/mapas.py` | mapas guardados en `mis_mapas/` y simulaciones en segundo plano (cada una en su propio proceso) |
| `generar_dataset.py` | generación masiva por línea de comandos |

## Herramienta web

```
python app/servidor.py
```

Abre `http://127.0.0.1:5050` en el navegador. Para otro puerto: `python app/servidor.py --puerto=8000`. Todo corre en tu computador; el servidor solo escucha en 127.0.0.1.

- **Generar:** cada mapa se simula en un proceso aparte y se guarda solo en `mis_mapas/<fecha-hora-código>/` (GeoTIFF multibanda, GeoJSON de ríos, lagos e inundación, parámetros con la semilla, resumen y miniatura). Puedes lanzar varios (dos corren a la vez, el resto espera), seguir usando la página o cerrarla: la simulación continúa. *Semilla nueva en cada mapa* sortea otra semilla en cada generación.
- **Tamaño:** dominios rectangulares (ancho × alto). Por encima de unos 2,5 millones de celdas se usa multirresolución: toda la isla en malla gruesa y luego refinada por bloques a la celda pedida, así caben mapas de decenas de km con celdas de 10 m en un portátil de 7 GB.
- **Mis mapas:** galería con filtros; abrir, borrar, cancelar, o *Usar estos parámetros* para repetir o variar un mapa.
- **Mapa:** rueda del mouse o botones +/− para acercar (la parte visible se pide a resolución completa), arrastrar para moverse. *Ver en 3D* muestra el relieve con la capa activa como textura (girar, volar con W A S D).
- **Agua:** capas de agua superficial, régimen de los cauces, creciente de diseño y nivel freático; la creciente se puede recalcular con otro periodo de retorno.
- **Ruteo:** marca origen y destino y presiona *Calcular ruta*. Si no existe trazado con la pendiente máxima elegida, la página calcula la mínima con la que sí lo hay.
- **Descargas:** imagen de la vista actual (PNG con leyenda, escala y norte), imágenes de todas las capas (PNG o JPG con archivo de georreferencia) y el paquete completo en ZIP.
- **Cómo funciona:** la pestaña de ayuda explica el modelo, con sus ecuaciones.

## Uso desde Python

```python
import orografia as og

# un terreno a la escala que quieras (lado en km, celda en m)
z0, p = og.configurar(L_km=8, L_km_y=4, dx=10, forma="isla_irregular", semilla=3, lluvia="orografica", T_mar=14)
# continental=True: sin mar, los ríos salen por los bordes
res = og.simular(z0, p)
og.exportar(res, "salida")                     # GeoTIFF por capa + ríos GeoJSON + parámetros
agua = og.hidrologia(res.z, p.dx, res.precipitacion, cobertura=res.cobertura, litologia=res.litologia,
                     periodo_retorno=100)    # cauces, lagos, freático, régimen, creciente

# rutas óptimas sobre ese terreno
capas = og.capas_completas(res)
bench = og.benchmark_ruteo(capas, p.dx, n_pares=20)

# dataset masivo en paralelo (en un script, dentro de if __name__ == "__main__":)
og.generar_lote(1000, "dataset", L_km=12.8, dx=25, pares_ruteo=10)   # GeoTIFF multibanda por defecto
```

Tiempos de referencia en un portátil de 4 núcleos: 256×256 ≈ 3–5 s, 512×512 ≈ 15 s por terreno (1 Ma). `generar_lote` reparte las muestras entre los núcleos físicos.

## Dependencias

numpy, numba, scipy, matplotlib, rasterio, pyproj, pandas, ipywidgets (notebook), flask y pillow (herramienta web); psutil es opcional.
