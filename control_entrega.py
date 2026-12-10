"""Control del envío digital de un ciclo: que cada recibo digital llegue, a tiempo y con evidencia.

Lee solo datos/ (nunca prueba/). Reglas, de la Res. 139-2018-OS/CD y la Res. 115-2017-OS/CD:
1. Sin envío: afiliado activo sin ningún registro de envío (conciliación).
2. Fuera de plazo: el recibo se puso a disposición con menos de 7 días antes del vencimiento.
3. Rebote sin respaldo: falló el canal principal y no hubo entrega por el complementario ni respaldo físico.
4. Sin evidencia: afiliado sin la evidencia de su aceptación expresa (se guarda al menos 4 años).
5. Desafiliado con envío: se desafilió y se le siguió enviando en digital (debió volver al físico).
6. Rebote recurrente: falla dura del canal principal dos ciclos seguidos → actualizar el contacto.
7. Alerta de cobranza (señal, no incumplimiento): entregado, sin abrir a 5 días y con deuda.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

AQUI = Path(__file__).parent
DATOS = AQUI / "datos"

REGLAS = {
    "sin_envio": ("Sin envío", "Afiliado activo sin ningún registro de envío en el ciclo.",
                  "Enviar hoy; si no llega, respaldo físico antes del límite."),
    "fuera_de_plazo": ("Fuera de plazo", "El envío salió con menos de 7 días calendario antes del vencimiento.",
                       "Revisar el lote que salió tarde y alertar al cliente del vencimiento."),
    "rebote_sin_respaldo": ("Rebote sin respaldo", "Falló el canal principal, el complementario no entregó y no hay respaldo físico.",
                            "Imprimir y repartir hoy; llamar si no hay tiempo."),
    "sin_evidencia": ("Sin evidencia de aceptación", "Recibe en digital, pero no está la evidencia de su aceptación expresa.",
                      "Pedir que reconfirme la afiliación; si no, vuelve al físico."),
    "desafiliado_con_envio": ("Desafiliado con envío", "Se desafilió antes del ciclo y se le envió en digital.",
                              "Repartir el físico y corregir el padrón de afiliados."),
    "rebote_recurrente": ("Rebote dos ciclos seguidos", "El canal principal falló en octubre y otra vez en noviembre.",
                          "Actualizar el correo o celular con el cliente."),
}
SENAL = ("Alerta de cobranza", "Entregado, sin abrir a 5 días del envío y con deuda vencida.",
         "Enviar un SMS con el importe y el vencimiento (art. 6.3).")
ERRORES = list(REGLAS)


def cargar() -> dict:
    par = json.loads((DATOS / "parametros.json").read_text(encoding="utf-8"))
    cli = pd.read_csv(DATOS / "clientes.csv", dtype={"evidencia_id": str, "desafiliado_el": str,
                                                    "canal_principal": str, "canal_complementario": str},
                      keep_default_na=False)
    env = pd.read_csv(DATOS / "envios_nov.csv", parse_dates=["fecha_hora"])
    aper = pd.read_csv(DATOS / "aperturas_nov.csv", parse_dates=["fecha_hora_apertura"])
    resp = pd.read_csv(DATOS / "respaldo_fisico_nov.csv", parse_dates=["fecha_impresion", "fecha_entrega_fisica"])
    hist = pd.read_csv(DATOS / "rebotes_por_ciclo.csv")
    return dict(par=par, cli=cli, env=env, aper=aper, resp=resp, hist=hist)


def controlar(d: dict | None = None, plazo_minimo_dias: int | None = None) -> dict:
    d = d or cargar()
    par, cli, env, aper, resp, hist = d["par"], d["cli"], d["env"], d["aper"], d["resp"], d["hist"]
    plazo = par["plazo_minimo_dias"] if plazo_minimo_dias is None else plazo_minimo_dias
    venc = pd.Timestamp(par["fecha_vencimiento"])
    limite = venc - pd.Timedelta(days=plazo)                      # último día para ponerlo a disposición

    afil = cli[cli["afiliado"]].copy()
    afil["activo"] = afil["desafiliado_el"] == ""
    activos = afil[afil["activo"]]

    # Lo que pasó con cada suministro en el ciclo.
    ok = env[env["resultado"] == "entregado"]
    prim = env[env["intento"] == "principal"]
    por = pd.DataFrame(index=pd.Index(env["suministro"].unique(), name="suministro"))
    por["primer_envio"] = env.groupby("suministro")["fecha_hora"].min()
    por["entregado_digital"] = por.index.isin(ok["suministro"])
    por["entregado_el"] = ok.groupby("suministro")["fecha_hora"].min()
    fallo = prim[prim["resultado"].isin(["rebote_duro", "fallido"])]
    por["fallo_principal"] = por.index.isin(fallo["suministro"])
    por["respaldo_fisico"] = por.index.isin(resp["suministro"])
    por["abierto_el"] = aper.groupby("suministro")["fecha_hora_apertura"].min()
    por = por.reset_index()

    casos = {}
    casos["sin_envio"] = activos[~activos["suministro"].isin(env["suministro"])]
    # Fuera de plazo: la puesta a disposición cuenta desde el primer envío (o el físico, si fue respaldo).
    t = por.copy()
    t["dias_antes_venc"] = (venc.normalize() - t["primer_envio"].dt.normalize()).dt.days
    casos["fuera_de_plazo"] = t[t["primer_envio"].dt.normalize() > limite]
    casos["rebote_sin_respaldo"] = por[por["fallo_principal"] & ~por["entregado_digital"] & ~por["respaldo_fisico"]]
    recibe = cli[cli["suministro"].isin(env["suministro"])]
    casos["sin_evidencia"] = recibe[recibe["evidencia_id"] == ""]
    desaf = afil[~afil["activo"]]
    casos["desafiliado_con_envio"] = desaf[desaf["suministro"].isin(env["suministro"])]
    h = hist.sort_values(["suministro", "ciclo"]).copy()
    h["ciclo_anterior"] = h.groupby("suministro")["ciclo"].shift()
    casos["rebote_recurrente"] = h[(h["ciclo"] == "2026-11") & (h["ciclo_anterior"] == "2026-10")]

    # Señal para cobranza.
    lim_aper = por["primer_envio"] + pd.Timedelta(days=par["dias_sin_abrir_alerta"])
    canal_p = prim.drop_duplicates("suministro", keep="last").set_index("suministro")["canal"]
    s = por.assign(canal=por["suministro"].map(canal_p)).merge(cli[["suministro", "meses_deuda", "importe_soles", "distrito"]],
                                                                on="suministro")
    sin_abrir = s["abierto_el"].isna() | (s["abierto_el"] > lim_aper)
    alertas = s[s["entregado_digital"] & s["canal"].isin(["Correo", "App"]) & sin_abrir & (s["meses_deuda"] >= 1)]

    # Entrega digital efectiva: activo, a tiempo, entregado (digital o respaldo físico) y con evidencia.
    a = activos.merge(por, on="suministro", how="left")
    a_tiempo = a["primer_envio"].dt.normalize() <= limite
    llego = a["entregado_digital"].fillna(False).astype(bool) | a["respaldo_fisico"].fillna(False).astype(bool)
    con_evid = a["evidencia_id"] != ""
    efectivos = int((a_tiempo & llego & con_evid).sum())

    marcados = set().union(*[set(c["suministro"]) for c in casos.values()])
    resumen_reglas = pd.DataFrame([(REGLAS[k][0], REGLAS[k][1], len(casos[k]), REGLAS[k][2]) for k in ERRORES]
                                  + [(SENAL[0], SENAL[1], len(alertas), SENAL[2])],
                                  columns=["regla", "qué revisa", "casos", "acción"])
    kpis = dict(
        clientes=len(cli), afiliados=len(afil), activos=len(activos), desafiliados=int((~afil["activo"]).sum()),
        pct_afiliados=round(100 * len(activos) / len(cli), 1),
        enviados=int(env["suministro"].nunique()),
        entregados_digital=int(por["entregado_digital"].sum()),
        fallos_principal=int(por["fallo_principal"].sum()),
        resueltos_complementario=int((por["fallo_principal"] & por["entregado_digital"]).sum()),
        respaldos_fisicos=int(por["respaldo_fisico"].sum()),
        efectivos=efectivos, pct_efectivo=round(100 * efectivos / len(activos), 1),
        casos=len(marcados), alertas=len(alertas), limite=str(limite.date()),
    )
    return dict(par=par, kpis=kpis, casos=casos, alertas=alertas, por=por, resumen_reglas=resumen_reglas,
                marcados=marcados, cli=cli, env=env, aper=aper, resp=resp, hist=hist, limite=limite)


def trazabilidad(res: dict, suministro: str) -> list[dict]:
    """La línea de tiempo de un suministro: aceptación → envíos → entrega → apertura → respaldo."""
    cli = res["cli"].set_index("suministro")
    if suministro not in cli.index:
        return []
    c = cli.loc[suministro]
    ev = []
    if c["afiliado"]:
        ev.append(dict(fecha=c["fecha_aceptacion"], tipo="aceptacion",
                       texto=f"Aceptó el recibo digital por {c['canal_aceptacion']}",
                       detalle=(f"Evidencia {c['evidencia_id']}" if c["evidencia_id"] else "Sin evidencia guardada"),
                       ok=bool(c["evidencia_id"])))
    if c["desafiliado_el"]:
        ev.append(dict(fecha=c["desafiliado_el"], tipo="desafiliacion", texto="Pidió volver al recibo físico",
                       detalle="Desde este ciclo le corresponde el físico", ok=True))
    h = res["hist"]
    for _, r in h[(h["suministro"] == suministro) & (h["ciclo"] != res["par"]["ciclo"])].iterrows():
        ev.append(dict(fecha=r["ciclo"], tipo="envio", texto=f"Ciclo {r['ciclo']}: rebote duro del canal principal",
                       detalle="Había que actualizar el contacto", ok=False))
    for _, e in res["env"][res["env"]["suministro"] == suministro].sort_values("fecha_hora").iterrows():
        nombres = {"entregado": "entregado", "rebote_duro": "rebote duro (la dirección no existe)",
                   "rebote_blando": "rebote blando (se reintenta)", "fallido": "no se pudo entregar"}
        a_tiempo = e["fecha_hora"].normalize() <= res["limite"]
        tras_baja = bool(c["desafiliado_el"]) and e["fecha_hora"] >= pd.Timestamp(c["desafiliado_el"])
        ev.append(dict(fecha=f"{e['fecha_hora']:%Y-%m-%d %H:%M}", tipo="envio",
                       texto=f"Envío {e['intento']} por {e['canal']}: {nombres[e['resultado']]}",
                       detalle=("Se envió en digital después de la desafiliación" if tras_baja
                                else "A tiempo" if a_tiempo else "Fuera de plazo"),
                       ok=e["resultado"] in ("entregado", "rebote_blando") and a_tiempo and not tras_baja))
    for _, a in res["aper"][res["aper"]["suministro"] == suministro].iterrows():
        ev.append(dict(fecha=f"{a['fecha_hora_apertura']:%Y-%m-%d %H:%M}", tipo="apertura", texto="Abrió el recibo",
                       detalle="Señal de lectura (no es prueba de entrega)", ok=True))
    for _, r in res["resp"][res["resp"]["suministro"] == suministro].iterrows():
        ev.append(dict(fecha=f"{r['fecha_entrega_fisica']:%Y-%m-%d %H:%M}", tipo="respaldo",
                       texto="Respaldo físico entregado en el predio",
                       detalle=f"Impreso el {r['fecha_impresion']:%d/%m}", ok=True))
    return sorted(ev, key=lambda x: x["fecha"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    r = controlar()
    k = r["kpis"]
    print(f"{k['activos']:,} afiliados activos ({k['pct_afiliados']} %) · entrega digital efectiva {k['pct_efectivo']} %")
    print(r["resumen_reglas"][["regla", "casos"]].to_string(index=False))
