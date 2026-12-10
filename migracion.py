"""Migración al recibo digital: a quién invitar primero, por qué canal, qué tan rápido y cuánto ahorra.

Reglas explicables, no una caja negra:
- Ola 1, Listos: pagan por canales digitales y tienen correo.
- Ola 2, Con contacto: tienen correo o celular, pero no son "listos".
- Ola 3, Necesitan ayuda: sin correo ni celular. QR en el recibo físico y afiliación en oficina o call center.
- Dentro de cada ola van primero los predios con 2+ devoluciones o un reclamo por no recibir el recibo.
- No se invita a quien se desafilió hace poco: es su decisión (Res. 139-2018-OS/CD, art. 6.1).

El piloto (sorteado) dice qué canal convence más en cada ola, con su intervalo de confianza.
La proyección 2027 usa esas tasas; los costos y el tamaño de la distribuidora son SUPUESTOS ficticios.
La misma fórmula está en sitio/proyeccion.js; verificar.py comprueba que ambas dan lo mismo.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

AQUI = Path(__file__).parent
DATOS = AQUI / "datos"

OLAS = {
    1: ("Listos", "Pagan por canales digitales y tienen correo registrado."),
    2: ("Con contacto", "Tienen correo o celular, pero aún no pagan en digital o no tienen correo."),
    3: ("Necesitan ayuda", "Sin correo ni celular: QR en el recibo físico y afiliación en oficina o call center."),
}
MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Set", "Oct", "Nov", "Dic"]
SUPUESTOS = dict(
    clientes=1_000_000,        # tamaño de la distribuidora (supuesto)
    meses_por_ola=4,           # cuánto dura la invitación de cada ola
    invitaciones=2,            # invitación + recordatorio un mes después
    factor_aceptacion=1.0,     # 1.0 = la misma tasa que en el piloto
    costo_fisico=0.50,         # S/ por recibo físico: impresión + reparto (ficticio)
    costo_digital=0.02,        # S/ por recibo digital: envío y plataforma (ficticio)
    meta=35,                   # % digital a diciembre de 2027
)


def asignar_olas(cli: pd.DataFrame, piloto: pd.DataFrame) -> pd.DataFrame:
    c = cli.copy()
    acepto_piloto = set(piloto.loc[piloto["acepto"], "suministro"])
    activo = c["afiliado"] & (c["desafiliado_el"] == "")
    c["estado"] = np.select(
        [activo, c["afiliado"], c["suministro"].isin(acepto_piloto)],
        ["Ya en digital", "Se desafilió (no se invita)", "Aceptó en el piloto"], "Por invitar")
    listos = c["paga_digital"] & c["correo_registrado"]
    contacto = c["correo_registrado"] | c["celular_registrado"]
    c["ola"] = np.where(c["estado"] != "Por invitar", 0, np.where(listos, 1, np.where(contacto, 2, 3)))
    c["prioridad"] = (c["devoluciones_12m"] >= 2) | c["reclamo_no_recibio_12m"]
    return c


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    margen = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centro - margen), min(1.0, centro + margen))


def piloto_por_ola(c: pd.DataFrame, piloto: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    listos = c["paga_digital"] & c["correo_registrado"]
    contacto = c["correo_registrado"] | c["celular_registrado"]
    ola_teorica = pd.Series(np.where(listos, 1, np.where(contacto, 2, 3)), index=c["suministro"])
    p = piloto.assign(ola=piloto["suministro"].map(ola_teorica),
                      prioridad=piloto["suministro"].map(c.set_index("suministro")["prioridad"]))
    filas = []
    for (ola, brazo), g in p.groupby(["ola", "brazo"]):
        k, n = int(g["acepto"].sum()), len(g)
        li, ls = wilson(k, n)
        filas.append(dict(ola=int(ola), canal=brazo, invitados=n, aceptaron=k,
                          tasa=round(100 * k / n, 1), ic_inf=round(100 * li, 1), ic_sup=round(100 * ls, 1)))
    tabla = pd.DataFrame(filas)
    mejor = {}
    for ola, g in tabla[tabla["invitados"] >= 30].groupby("ola"):
        f = g.sort_values(["tasa", "invitados"], ascending=False).iloc[0]
        mejor[int(ola)] = dict(canal=f["canal"], tasa=float(f["tasa"]), ic_inf=float(f["ic_inf"]), ic_sup=float(f["ic_sup"]))
    pri = p.groupby("prioridad")["acepto"].mean().mul(100).round(1).to_dict()
    mejor["prioridad"] = dict(con=pri.get(True, 0.0), sin=pri.get(False, 0.0))
    return tabla, mejor


def proyectar(base: dict, sup: dict) -> dict:
    """Mes a mes de 2027. Cada ola se invita repartida en sus meses; cada cohorte recibe `invitaciones`
    mensajes, uno por mes, y cada uno convence a la tasa p de los que aún faltan."""
    L, K = int(sup["meses_por_ola"]), int(sup["invitaciones"])
    nuevos = [0.0] * 13
    for k in (1, 2, 3):
        p = min(1.0, base["tasa"][str(k)] / 100 * sup["factor_aceptacion"])
        cohorte = base["participacion"][str(k)] / L
        ini = (k - 1) * L + 1
        for m0 in range(ini, ini + L):
            for j in range(K):
                m = m0 + j
                if m <= 12:
                    nuevos[m] += cohorte * (1 - p) ** j * p
    a0, n = base["digital_hoy"], sup["clientes"]
    margen = (sup["costo_fisico"] - sup["costo_digital"]) - base["tasa_respaldo"] * sup["costo_fisico"]
    pct, evitados, ahorro, acum = [], [], [], a0
    for m in range(1, 13):
        acum += nuevos[m]
        pct.append(100 * acum)
        evitados.append((acum - a0) * n)
        ahorro.append((acum - a0) * n * margen)
    meta_mes = next((MESES[i] for i, v in enumerate(pct) if v >= sup["meta"]), None)
    return dict(pct=pct, evitados=evitados, ahorro=ahorro, total_evitados=sum(evitados),
                total_ahorro=sum(ahorro), pct_dic=pct[-1], meta_mes=meta_mes)


def calcular(cli: pd.DataFrame | None = None, piloto: pd.DataFrame | None = None, tasa_respaldo: float | None = None) -> dict:
    if cli is None:
        cli = pd.read_csv(DATOS / "clientes.csv", keep_default_na=False,
                          dtype={"evidencia_id": str, "desafiliado_el": str})
    if piloto is None:
        piloto = pd.read_csv(DATOS / "piloto_invitaciones.csv")
    if tasa_respaldo is None:
        resp = pd.read_csv(DATOS / "respaldo_fisico_nov.csv")
        env = pd.read_csv(DATOS / "envios_nov.csv")
        tasa_respaldo = resp["suministro"].nunique() / env["suministro"].nunique()
    c = asignar_olas(cli, piloto)
    tabla, mejor = piloto_por_ola(c, piloto)
    n = len(c)
    olas = []
    for k, (nombre, regla) in OLAS.items():
        g = c[c["ola"] == k]
        olas.append(dict(ola=k, nombre=nombre, regla=regla, clientes=len(g), pct=round(100 * len(g) / n, 1),
                         prioridad=int(g["prioridad"].sum()), canal=mejor[k]["canal"], tasa=mejor[k]["tasa"],
                         ic_inf=mejor[k]["ic_inf"], ic_sup=mejor[k]["ic_sup"]))
    estados = c["estado"].value_counts().to_dict()
    digital_hoy = (estados.get("Ya en digital", 0) + estados.get("Aceptó en el piloto", 0)) / n
    base = dict(digital_hoy=digital_hoy,
                participacion={str(k): float((c["ola"] == k).mean()) for k in OLAS},
                tasa={str(k): mejor[k]["tasa"] for k in OLAS},
                tasa_respaldo=round(tasa_respaldo, 4))
    proy = proyectar(base, SUPUESTOS)
    por_distrito = (c.assign(digital=c["estado"].isin(["Ya en digital", "Aceptó en el piloto"]))
                    .groupby("distrito").agg(clientes=("suministro", "size"), digital=("digital", "mean"),
                                             ola1=("ola", lambda s: (s == 1).mean()), ola3=("ola", lambda s: (s == 3).mean()),
                                             devoluciones=("devoluciones_12m", "mean"))
                    .reset_index())
    for col in ("digital", "ola1", "ola3"):
        por_distrito[col] = (100 * por_distrito[col]).round(1)
    por_distrito["devoluciones"] = por_distrito["devoluciones"].round(2)
    return dict(clientes=c, olas=olas, piloto=tabla, mejor=mejor, estados=estados, base=base,
                supuestos=dict(SUPUESTOS), proyeccion=proy, por_distrito=por_distrito.sort_values("digital"))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    r = calcular()
    print(f"Digital hoy {100 * r['base']['digital_hoy']:.1f} % · respaldo físico {100 * r['base']['tasa_respaldo']:.2f} %")
    for o in r["olas"]:
        print(f"Ola {o['ola']} {o['nombre']}: {o['clientes']:,} ({o['pct']} %), prioridad {o['prioridad']}, "
              f"mejor canal {o['canal']} {o['tasa']} % [{o['ic_inf']}–{o['ic_sup']}]")
    print(r["piloto"].to_string(index=False))
    print("Prioridad acepta:", r["mejor"]["prioridad"])
    p = r["proyeccion"]
    print(f"Dic 2027: {p['pct_dic']:.1f} % digital · meta {SUPUESTOS['meta']} % en {p['meta_mes']} · "
          f"{p['total_evitados']:,.0f} físicos evitados · S/ {p['total_ahorro']:,.0f}")
