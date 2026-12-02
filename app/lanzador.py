"""Intermediario para lanzar una simulación desacoplada del servidor (lo usa mapas.lanzar).

Arranca `python mapas.py <carpeta>` sin padre vivo y fuera del árbol de procesos del servidor, escribe su pid
y termina enseguida. Así la simulación sigue aunque el servidor se cierre o se reinicie: al cerrar un programa,
Windows (y quien lo administre) suele cerrar también sus procesos hijos.
Es un script mínimo a propósito: no importa el motor, para que lanzar tarde décimas de segundo y no segundos.
"""
import os
import subprocess
import sys


def opciones(salir_del_job=True):
    """Opciones de Popen para un proceso que no depende de la consola ni de las señales del que lo lanza."""
    if os.name == "nt":
        f = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        if salir_del_job:
            f |= 0x01000000                                  # CREATE_BREAKAWAY_FROM_JOB
        return {"creationflags": f}
    return {"start_new_session": True}


def main(carpeta):
    aqui = os.path.dirname(os.path.abspath(__file__))
    raiz = os.path.dirname(aqui)
    with open(os.path.join(carpeta, "registro.txt"), "a", encoding="utf-8") as registro:
        for salir in (True, False):                          # salirse del job si el sistema lo permite
            try:
                proc = subprocess.Popen([sys.executable, os.path.join(aqui, "mapas.py"), carpeta], cwd=raiz,
                                        stdout=registro, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                        close_fds=True, **opciones(salir))
                break
            except OSError:
                if not salir:
                    raise
    print(proc.pid, flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
