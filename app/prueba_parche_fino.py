import sys, os, time
sys.path.insert(0, r"C:\Users\juans\Downloads\orografía\app"); sys.path.insert(0, r"C:\Users\juans\Downloads\orografía")
os.chdir(r"C:\Users\juans\Downloads\orografía\app")
import servidor as S
cl = S.app.test_client()
fallas = 0
for mid in ["20261127-175603-3476", "20261127-160137-2f2b", "20261127-160133-4761", "20261127-160131-45e8"]:
    for (x, y) in [(4.48, 3.84), (4.3, 3.0), (4.9, 2.7), (4.7, 3.9), (5.2, 1.5), (4.0, 6.5), (2.0, 2.0)]:
        for fz in (2, 4):
            h = 1.9 if fz == 2 else 0.5
            u = f"/api/suelo3d/{mid}?n=900&x0={x-h}&x1={x+h}&y0={y-h}&y1={y+h}&fz={fz}"
            t = time.time(); r = cl.get(u)
            if r.status_code != 200:
                fallas += 1; print("FALLA", r.status_code, u, r.data[:200])
    print(mid, "ok hasta aquí")
print("fallas:", fallas)
