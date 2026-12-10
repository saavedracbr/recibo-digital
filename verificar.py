"""¿Cómo se sabe que funciona? Cada comprobación imprime ✓ o ✗; si alguna falla, sale con código 1.

- El control encuentra cada error sembrado (prueba/errores_sembrados.csv) y no da falsas alarmas.
- La proyección cuadra con el cálculo a mano, y la página (sitio/proyeccion.js) calcula igual que Python.
- Las consultas SQL dan lo mismo que pandas.
- Las olas no se cruzan y suman el total de clientes.
- El sitio público no nombra a la empresa ni usa términos prohibidos.
- Prueba de sabotaje: si se mueve el umbral del plazo, la verificación lo detecta.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pandas as pd

import control_entrega as ce
import migracion as mg

AQUI = Path(__file__).parent
PRUEBA = AQUI / "prueba"
SITIO = AQUI / "sitio"
resultados: list[tuple[bool, str]] = []
HUELLAS = {"e76c842eec933a106bd41d5c2c6fb24bbce7ed41aacc412ac818a14e546fedbf"}


def check(ok: bool, texto: str) -> bool:
    resultados.append((bool(ok), texto))
    print(("✓ " if ok else "✗ ") + texto)
    return bool(ok)


def deteccion(res: dict, clave: pd.DataFrame) -> dict:
    out = {}
    for t in ce.ERRORES:
        enc, sem = set(res["casos"][t]["suministro"]), set(clave.loc[clave["tipo"] == t, "suministro"])
        out[t] = (len(sem), len(sem & enc), len(enc - sem))
    return out


def cargar_sqlite(d: dict, piloto: pd.DataFrame) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    d["cli"].to_sql("clientes", con, index=False)
    d["env"].to_sql("envios", con, index=False)
    d["hist"].to_sql("rebotes", con, index=False)
    piloto.to_sql("piloto", con, index=False)
    return con


def consultas() -> dict[str, str]:
    bloques, nombre = {}, None
    for linea in (AQUI / "consultas.sql").read_text(encoding="utf-8").splitlines():
        if linea.startswith("-- @"):
            nombre = linea[4:].strip()
            bloques[nombre] = ""
        elif nombre:
            bloques[nombre] += linea + "\n"
    return bloques


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    clave = pd.read_csv(PRUEBA / "errores_sembrados.csv")
    d = ce.cargar()
    res = ce.controlar(d)

    print("— El control del ciclo —")
    for t, (sem, hall, extra) in deteccion(res, clave).items():
        check(hall == sem and extra == 0, f"{ce.REGLAS[t][0]}: encuentra {hall} de {sem} sembrados, {extra} falsas alarmas")
    a = res["alertas"]
    check(len(a) > 0 and (a["meses_deuda"] >= 1).all() and a["entregado_digital"].all(),
          f"Alerta de cobranza: {len(a)} casos, todos entregados y con deuda")
    suministro = clave.loc[clave["tipo"] == "desafiliado_con_envio", "suministro"].iloc[0]
    linea = ce.trazabilidad(res, suministro)
    tipos = [e["tipo"] for e in linea]
    check("desafiliacion" in tipos and "envio" in tipos and tipos.index("desafiliacion") < tipos.index("envio"),
          "La trazabilidad de un desafiliado muestra la desafiliación antes del envío")
    s_ev = clave.loc[clave["tipo"] == "sin_evidencia", "suministro"].iloc[0]
    check(any(e["tipo"] == "aceptacion" and not e["ok"] for e in ce.trazabilidad(res, s_ev)),
          "La trazabilidad de un afiliado sin evidencia lo marca en rojo")

    print("— La migración —")
    mig = mg.calcular(d["cli"], pd.read_csv(ce.DATOS / "piloto_invitaciones.csv"))
    c = mig["clientes"]
    n_olas = sum(o["clientes"] for o in mig["olas"])
    otros = sum(v for k, v in mig["estados"].items() if k != "Por invitar")
    check(n_olas + otros == len(c) and c.loc[c["estado"] != "Por invitar", "ola"].eq(0).all(),
          f"Las olas ({n_olas:,}) más los que no se invitan ({otros:,}) suman los {len(c):,} clientes, sin cruces")
    b, sup, p = mig["base"], mig["supuestos"], mig["proyeccion"]
    q = {k: 1 - b["tasa"][k] / 100 for k in ("1", "2", "3")}
    s = b["participacion"]
    # A mano, con los supuestos por defecto (4 meses por ola, invitación + recordatorio): la última cohorte
    # de la ola 3 (diciembre) solo alcanza la primera invitación en 2027.
    a_mano = 100 * (b["digital_hoy"] + s["1"] * (1 - q["1"] ** 2) + s["2"] * (1 - q["2"] ** 2)
                    + s["3"] * (0.75 * (1 - q["3"] ** 2) + 0.25 * (1 - q["3"])))
    check(sup["meses_por_ola"] == 4 and sup["invitaciones"] == 2 and abs(p["pct_dic"] - a_mano) < 1e-9,
          f"% digital a dic. 2027: {p['pct_dic']:.2f} % = cálculo a mano {a_mano:.2f} %")
    margen = (sup["costo_fisico"] - sup["costo_digital"]) - b["tasa_respaldo"] * sup["costo_fisico"]
    check(abs(p["total_ahorro"] - p["total_evitados"] * margen) < 1e-3,
          f"Ahorro 2027 = físicos evitados × margen por recibo (S/ {p['total_ahorro']:,.0f})")

    node = shutil.which("node")
    if check(node is not None, "Node está disponible para probar la página"):
        casos = [dict(sup), dict(sup, meses_por_ola=3, invitaciones=3, factor_aceptacion=1.3, meta=50),
                 dict(sup, meses_por_ola=5, invitaciones=1, factor_aceptacion=0.6, costo_fisico=0.8, clientes=250_000)]
        # Se evalúa el archivo tal cual lo carga el navegador (sin depender de cómo Node trate los módulos).
        js = ("const fs=require('fs');const m={exports:{}};new Function('module','exports',fs.readFileSync(process.argv[1],'utf8'))(m,m.exports);"
              "const e=JSON.parse(fs.readFileSync(0,'utf8'));"
              "process.stdout.write(JSON.stringify(e.casos.map(s=>m.exports.proyectar(e.base,s))));")
        out = subprocess.run([node, "-e", js, str((SITIO / "proyeccion.js").resolve())], input=json.dumps(dict(base=b, casos=casos)),
                             capture_output=True, text=True, timeout=60)
        if check(out.returncode == 0, "La página corre la proyección sin errores"):
            iguales = all(abs(r["pct_dic"] - mg.proyectar(b, s_)["pct_dic"]) < 1e-9
                          and abs(r["total_ahorro"] - mg.proyectar(b, s_)["total_ahorro"]) < 1e-6
                          and r["meta_mes"] == mg.proyectar(b, s_)["meta_mes"]
                          for r, s_ in zip(json.loads(out.stdout), casos))
            check(iguales, f"La página y Python dan lo mismo en {len(casos)} escenarios")

    print("— SQL = pandas —")
    piloto = pd.read_csv(ce.DATOS / "piloto_invitaciones.csv")
    con, q_ = cargar_sqlite(d, piloto), consultas()
    sql1 = pd.read_sql(q_["conciliacion"], con)
    check(set(sql1["suministro"]) == set(res["casos"]["sin_envio"]["suministro"]),
          f"Conciliación (LEFT JOIN … IS NULL): {len(sql1)} = pandas")
    sql2 = pd.read_sql(q_["rebote_recurrente"], con)
    check(set(sql2["suministro"]) == set(res["casos"]["rebote_recurrente"]["suministro"]),
          f"Rebote dos ciclos (LAG): {len(sql2)} = pandas")
    sql3 = pd.read_sql(q_["aceptacion_piloto"], con).sort_values(["ola", "canal"]).reset_index(drop=True)
    pdt = mig["piloto"].sort_values(["ola", "canal"]).reset_index(drop=True)
    check(sql3[["ola", "canal", "invitados", "aceptaron"]].astype(str).equals(pdt[["ola", "canal", "invitados", "aceptaron"]].astype(str))
          and (sql3["tasa"].round(1) == pdt["tasa"]).all(), "Aceptación del piloto por ola y canal (GROUP BY) = pandas")

    print("— El sitio público —")
    if (SITIO / "index.html").exists():
        textos = "\n".join(f.read_text(encoding="utf-8", errors="ignore").lower()
                           for f in SITIO.rglob("*") if f.suffix in (".html", ".js", ".json", ".css"))
        prohibidos = ["ingeniero", "ingeniera"]
        archivo = AQUI.parent / "terminos-prohibidos.txt"      # lista privada, fuera del repositorio
        if archivo.exists():
            prohibidos += [t.strip().lower() for t in archivo.read_text(encoding="utf-8").splitlines()
                           if t.strip() and not t.startswith("#")]
        encontrados = [t for t in prohibidos if t in textos]
        # Nombres que el sitio no debe decir, guardados como huella (sha256) para no escribirlos aquí.
        palabras = re.findall(r"[a-záéíóúñü]+", textos)
        frases = {" ".join(palabras[i:i + L]) for L in (1, 2, 3, 4) for i in range(len(palabras) - L + 1)}
        nombrados = [f for f in frases if hashlib.sha256(f.encode()).hexdigest() in HUELLAS]
        check(not encontrados and not nombrados,
              f"Sin términos prohibidos ni nombres de empresas ({len(prohibidos) + len(HUELLAS)} revisados)")
        check("noindex" in textos and "ficticio" in textos, "Dice que los datos son ficticios y pide no indexarse")
    else:
        print("· El sitio aún no está generado (python reporte.py)")

    print("— Prueba de sabotaje —")
    mal = ce.controlar(d, plazo_minimo_dias=13)
    _, _, extra = deteccion(mal, clave)["fuera_de_plazo"]
    check(extra > 0, f"Si el plazo se moviera de 7 a 13 días, aparecerían {extra:,} falsas alarmas: se detecta")
    sin_resp = dict(d, resp=d["resp"].iloc[0:0])
    _, _, extra = deteccion(ce.controlar(sin_resp), clave)["rebote_sin_respaldo"]
    check(extra > 0, f"Si el control no mirara el respaldo físico, acusaría {extra} casos ya resueltos: se detecta")

    fallas = [t for ok, t in resultados if not ok]
    print(f"\n{len(resultados) - len(fallas)}/{len(resultados)} comprobaciones pasan.")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
