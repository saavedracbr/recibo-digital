"""Genera las salidas del prototipo con datos FICTICIOS:
- sitio/datos.js: los datos que lee la página (sitio/index.html).
- sitio/recibo-digital.xlsx: el Excel para revisar con calma.
- salida/hoja.html y salida/hoja.pdf: la hoja de 1 página, con el QR al sitio.

Uso: python reporte.py [--url https://…]   (el QR apunta a esa dirección)
"""
from __future__ import annotations

import argparse
import contextlib
import html
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

import control_entrega as ce
import migracion as mg
import verificar

AQUI = Path(__file__).parent
SITIO, SALIDA = AQUI / "sitio", AQUI / "salida"
EDGE = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
URL_POR_DEFECTO = "https://saavedracbr.com/recibo-digital/"
REPO = "https://github.com/saavedracbr/recibo-digital"
CANAL_CASO = {"sin_envio", "fuera_de_plazo", "rebote_sin_respaldo", "sin_evidencia", "desafiliado_con_envio", "rebote_recurrente"}


def n(x, d=0) -> str:
    return f"{x:,.{d}f}"


def detalle(clave: str, f: dict) -> str:
    if clave == "sin_envio":
        return f"Canal principal: {f['canal_principal']}. No hay ningún envío registrado en el ciclo."
    if clave == "fuera_de_plazo":
        return f"Salió el {f['primer_envio']:%d/%m %H:%M}: {int(f['dias_antes_venc'])} días antes del vencimiento."
    if clave == "rebote_sin_respaldo":
        comp = f["canal_complementario"] or "sin canal complementario"
        return f"Falló el {f['canal_principal'].lower()}; complementario: {comp.lower()}. Sin respaldo físico."
    if clave == "sin_evidencia":
        return f"Afiliado el {f['fecha_aceptacion']} por {f['canal_aceptacion'].lower()}; no hay evidencia guardada."
    if clave == "desafiliado_con_envio":
        return f"Se desafilió el {f['desafiliado_el']} y en noviembre se le envió en digital."
    if clave == "rebote_recurrente":
        return f"Rebote duro en octubre y otra vez en noviembre ({f['canal_principal'].lower()})."
    return (f"Entregado por {f['canal'].lower()}, sin abrir a 5 días; {int(f['meses_deuda'])} mes(es) de deuda, "
            f"S/ {f['importe_soles']:.2f}.")


def armar(res: dict, mig: dict, pruebas: list, url: str) -> dict:
    cli = res["cli"]
    info = cli.set_index("suministro")
    reglas = []
    for clave in ce.ERRORES + ["alerta_cobranza"]:
        df = res["alertas"] if clave == "alerta_cobranza" else res["casos"][clave]
        nombre, que, accion = ce.SENAL if clave == "alerta_cobranza" else ce.REGLAS[clave]
        filas = []
        for _, f in df.sort_values("suministro").iterrows():
            f = {**info.loc[f["suministro"]].to_dict(), **f.to_dict()}
            filas.append([f["suministro"], f["distrito"], detalle(clave, f)])
        reglas.append(dict(clave=clave, nombre=nombre, que=que, accion=accion, casos=len(df), filas=filas,
                           tipo="senal" if clave == "alerta_cobranza" else "incumplimiento"))

    # El embudo del ciclo, solo afiliados activos.
    k = res["kpis"]
    activos = set(cli.loc[cli["afiliado"] & (cli["desafiliado_el"] == ""), "suministro"])
    por = res["por"][res["por"]["suministro"].isin(activos)]
    embudo = [
        ("Afiliados activos", k["activos"]),
        ("Con envío en el ciclo", len(por)),
        ("Entregado por el canal principal", int((por["entregado_digital"] & ~por["fallo_principal"]).sum())),
        ("Falló el principal y lo resolvió el complementario", int((por["fallo_principal"] & por["entregado_digital"]).sum())),
        ("Falló el digital y se repartió el físico", int(por["respaldo_fisico"].sum())),
        ("Falló y quedó sin respaldo", int((por["fallo_principal"] & ~por["entregado_digital"] & ~por["respaldo_fisico"]).sum())),
    ]

    # Trazabilidad: todos los casos, más ejemplos de lo que salió bien.
    rng = np.random.default_rng(7)
    rescatados = sorted(set(por.loc[por["fallo_principal"] & por["entregado_digital"], "suministro"]))
    con_respaldo = sorted(set(por.loc[por["respaldo_fisico"], "suministro"]))
    marcados = res["marcados"] | set(res["alertas"]["suministro"])
    sanos = sorted(set(por.loc[por["entregado_digital"] & ~por["fallo_principal"], "suministro"]) - marcados)
    desaf_ok = sorted(set(cli.loc[cli["desafiliado_el"] != "", "suministro"]) - marcados)
    muestra = sorted(marcados | set(rescatados) | set(con_respaldo) | set(desaf_ok)
                     | set(rng.choice(sanos, 40, replace=False).tolist()))
    traza = {s: [[e["fecha"], e["tipo"], e["texto"], e["detalle"], bool(e["ok"])] for e in ce.trazabilidad(res, s)]
             for s in muestra}
    ejemplos = [("Entregado sin problemas", sanos[0]), ("Lo salvó el canal complementario", rescatados[0]),
                ("Respaldo físico", con_respaldo[0])]
    ejemplos += [(r["nombre"], r["filas"][0][0]) for r in reglas]

    clave_s = pd.read_csv(verificar.PRUEBA / "errores_sembrados.csv")
    det = verificar.deteccion(res, clave_s)
    sembrados = [dict(regla=ce.REGLAS[t][0], sembrados=a, encontrados=b, falsas=c) for t, (a, b, c) in det.items()]
    proy = mig["proyeccion"]
    return dict(
        generado="10 dic. 2026", url=url, repo=REPO, ciclo=res["par"], kpis=k, embudo=embudo, reglas=reglas,
        olas=mig["olas"], piloto=mig["piloto"].to_dict("records"), prioridad=mig["mejor"]["prioridad"],
        estados=mig["estados"], base=mig["base"], supuestos=mig["supuestos"],
        proyeccion=dict(pct_dic=proy["pct_dic"], meta_mes=proy["meta_mes"], total_ahorro=proy["total_ahorro"],
                        total_evitados=proy["total_evitados"]),
        distritos=mig["por_distrito"].sort_values("ola1", ascending=False).to_dict("records"),
        traza=traza, ejemplos=ejemplos, pruebas=pruebas, sembrados=sembrados,
        sql=verificar.consultas(),
    )


def escribir_excel(d: dict, mig: dict, ruta: Path) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    k, p, sup = d["kpis"], mig["proyeccion"], d["supuestos"]
    resumen = pd.DataFrame([
        ("Datos", "FICTICIOS. Una distribuidora eléctrica de Lima inventada; 20,000 clientes de muestra."),
        ("Clientes de la muestra", k["clientes"]),
        ("Afiliados activos al recibo digital (nov. 2026)", k["activos"]),
        ("Digital hoy, con los que aceptaron en el piloto", f"{100 * d['base']['digital_hoy']:.1f} %"),
        ("Entrega digital efectiva (a tiempo, entregada y con evidencia)", f"{k['pct_efectivo']} %"),
        ("Casos a corregir del ciclo", k["casos"]),
        ("Alertas de cobranza", k["alertas"]),
        ("Proyección a dic. 2027 (supuestos por defecto)", f"{p['pct_dic']:.1f} %"),
        (f"Mes en que se llega a la meta de {sup['meta']} %", p["meta_mes"] or "No se llega en 2027"),
        ("Recibos físicos evitados en 2027 (con 1 M de clientes)", round(p["total_evitados"])),
        ("Ahorro 2027 (S/, costos ficticios)", round(p["total_ahorro"])),
        ("Comprobaciones de verificar.py", f"{sum(ok for ok, _ in d['pruebas'])}/{len(d['pruebas'])}"),
    ], columns=["Indicador", "Valor"])
    olas = pd.DataFrame(d["olas"]).rename(columns={"ola": "Ola", "nombre": "Nombre", "regla": "Regla", "clientes": "Clientes",
                                                   "pct": "% de la muestra", "prioridad": "Con prioridad",
                                                   "canal": "Mejor canal", "tasa": "Aceptación %", "ic_inf": "IC 95 % inf.",
                                                   "ic_sup": "IC 95 % sup."})
    proy = pd.DataFrame({"Mes": [f"{m} 2027" for m in mg.MESES], "% digital": np.round(p["pct"], 2),
                         "Físicos evitados": np.round(p["evitados"]).astype(int), "Ahorro S/": np.round(p["ahorro"]).astype(int)})
    casos = pd.DataFrame([(r["nombre"], *f) for r in d["reglas"] for f in r["filas"]],
                         columns=["Regla", "Suministro", "Distrito", "Detalle"])
    reglas = pd.DataFrame([(r["nombre"], "Señal" if r["tipo"] == "senal" else "Incumplimiento", r["que"], r["casos"], r["accion"])
                           for r in d["reglas"]], columns=["Regla", "Tipo", "Qué revisa", "Casos", "Acción"])
    supuestos = pd.DataFrame([
        ("Clientes de la distribuidora", f"{sup['clientes']:,}", "Supuesto, para escalar la muestra."),
        ("Meses de invitación por ola", sup["meses_por_ola"], "Ola 1 de enero a abril, ola 2 de mayo a agosto, ola 3 de setiembre a diciembre."),
        ("Mensajes por cliente", sup["invitaciones"], "Invitación + recordatorio al mes siguiente; cada uno convence a la tasa del piloto."),
        ("Aceptación frente al piloto", "100 %", "Se usa la tasa del mejor canal de cada ola."),
        ("Costo del recibo físico", f"S/ {sup['costo_fisico']:.2f}", "FICTICIO: impresión + reparto."),
        ("Costo del recibo digital", f"S/ {sup['costo_digital']:.2f}", "FICTICIO: envío y plataforma."),
        ("Respaldo físico", f"{100 * d['base']['tasa_respaldo']:.2f} %", "De los envíos digitales que terminan en reparto físico (ciclo de nov.)."),
        ("Norma: aceptación expresa", "Res. 139-2018-OS/CD, art. 4.1", "El recibo digital solo con la aceptación del usuario; evidencia ≥ 4 años."),
        ("Norma: plazo", "Res. 115-2017-OS/CD, art. 3 d)", "Al menos 7 días calendario antes del vencimiento."),
        ("Norma: canales", "Res. 139-2018-OS/CD, art. 6", "App, correo o SMS; un principal y otros complementarios; alertas de deuda."),
    ], columns=["Supuesto o norma", "Valor", "Nota"])
    hojas = {"Resumen": resumen, "Olas": olas, "Piloto": mig["piloto"], "Proyección 2027": proy,
             "Distritos": mig["por_distrito"], "Reglas del ciclo": reglas, "Casos": casos, "Supuestos y normas": supuestos}
    with pd.ExcelWriter(ruta, engine="openpyxl") as w:
        for nombre, df in hojas.items():
            df.to_excel(w, sheet_name=nombre, index=False)
            ws = w.sheets[nombre]
            for celda in ws[1]:
                celda.font = Font(bold=True, color="FFFFFF")
                celda.fill = PatternFill("solid", fgColor="1F5F8B")
                celda.alignment = Alignment(vertical="center", wrap_text=True)
            for i, col in enumerate(df.columns, start=1):
                largo = max([len(str(col))] + [len(str(v)) for v in df[col].head(300)])
                ws.column_dimensions[get_column_letter(i)].width = min(max(10, largo + 2), 80)
            ws.freeze_panes = "A2"
            if nombre in ("Casos", "Distritos", "Piloto"):
                ws.auto_filter.ref = ws.dimensions


def qr_svg(url: str) -> str | None:
    node = shutil.which("node")
    for carpeta in (AQUI.parents[1] / "node_modules", Path("C:/Dev/Personal Branding/node_modules")):
        if node and (carpeta / "qrcode").exists():
            js = ("require(process.argv[1]).toString(process.argv[2],{type:'svg',margin:0,errorCorrectionLevel:'M',"
                  "color:{dark:'#111111',light:'#ffffff'}},(e,s)=>{if(e)throw e;process.stdout.write(s)})")
            out = subprocess.run([node, "-e", js, str(carpeta / "qrcode"), url], capture_output=True, text=True, timeout=60)
            if out.returncode == 0:
                return out.stdout
    return None


def svg_proyeccion(base: dict, sup: dict, ancho=330, alto=150) -> str:
    p = mg.proyectar(base, sup)
    serie = [100 * base["digital_hoy"]] + p["pct"]
    tope = max(50, sup["meta"] + 10, max(serie) + 5)
    x0, x1, y0, y1 = 30, ancho - 8, 10, alto - 22
    X = lambda i: x0 + (x1 - x0) * i / 12
    Y = lambda v: y1 - (y1 - y0) * v / tope
    rejilla = "".join(f'<line x1="{x0}" x2="{x1}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#e6e6e6"/>'
                      f'<text x="{x0 - 4}" y="{Y(v) + 3:.1f}" text-anchor="end">{v} %</text>' for v in range(0, int(tope) + 1, 10))
    meses = "".join(f'<text x="{X(i):.1f}" y="{alto - 8}" text-anchor="middle">{m}</text>'
                    for i, m in enumerate(["Hoy"] + mg.MESES) if i % 2 == 0)
    puntos = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(serie))
    meta = (f'<line x1="{x0}" x2="{x1}" y1="{Y(sup["meta"]):.1f}" y2="{Y(sup["meta"]):.1f}" stroke="#666" stroke-dasharray="5 4"/>'
            f'<text x="{x0 + 4}" y="{Y(sup["meta"]) - 4:.1f}">meta {sup["meta"]} %</text>')
    fin = f'<text x="{X(12) - 2:.1f}" y="{Y(serie[-1]) - 7:.1f}" text-anchor="end" font-weight="700" fill="#191919">{serie[-1]:.0f} %</text>'
    return (f'<svg viewBox="0 0 {ancho} {alto}" width="100%" font-size="9" fill="#555" role="img" '
            f'aria-label="Porcentaje de clientes en digital, mes a mes en 2027">{rejilla}{meses}{meta}'
            f'<polyline points="{puntos}" fill="none" stroke="#257de0" stroke-width="2"/>'
            + "".join(f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="2.4" fill="#257de0"/>' for i, v in enumerate(serie)) + fin + "</svg>")


def escribir_hoja(d: dict, mig: dict, url: str, ruta: Path) -> None:
    e = html.escape
    k, p, sup = d["kpis"], mig["proyeccion"], d["supuestos"]
    qr = qr_svg(url) or "<div class=sinqr>QR no disponible</div>"
    olas = "".join(f"<tr><td><b>{o['ola']}. {e(o['nombre'])}</b><br><span class=s>{e(o['regla'])}</span></td>"
                   f"<td class=n>{o['pct']} %</td><td>{e(o['canal'])}</td><td class=n>{o['tasa']} %<br>"
                   f"<span class=s>{o['ic_inf']}–{o['ic_sup']}</span></td></tr>" for o in d["olas"])
    reglas = "".join(f"<tr><td>{'⚠' if r['tipo'] == 'senal' else '✗'} {e(r['nombre'])}</td><td class=n>{r['casos']}</td>"
                     f"<td>{e(r['accion'])}</td></tr>" for r in d["reglas"])
    ok = sum(1 for o, _ in d["pruebas"] if o)
    sem = sum(s["sembrados"] for s in d["sembrados"])
    enc = sum(s["encontrados"] for s in d["sembrados"])
    fal = sum(s["falsas"] for s in d["sembrados"])
    url_txt = url.replace("https://", "").rstrip("/")
    meta_mes = {"Ene": "enero", "Feb": "febrero", "Mar": "marzo", "Abr": "abril", "May": "mayo", "Jun": "junio", "Jul": "julio",
                "Ago": "agosto", "Set": "setiembre", "Oct": "octubre", "Nov": "noviembre", "Dic": "diciembre"}.get(p["meta_mes"], "—")
    doc = f"""<!doctype html><html lang=es><head><meta charset=utf-8><title>Del papel al recibo digital · hoja</title><style>
@page {{ size: A4; margin: 11mm 12mm; }}
* {{ box-sizing: border-box; }}
body {{ font: 9.6pt/1.35 "Segoe UI", system-ui, sans-serif; color: #191919; margin: 0; }}
h1 {{ font-size: 19pt; margin: 0; letter-spacing: -.01em; }}
h2 {{ font-size: 11pt; margin: 0 0 4px; color: #1b64be; }}
.top {{ display: grid; grid-template-columns: 1fr 104px; gap: 14px; align-items: start; border-bottom: 2px solid #257de0; padding-bottom: 8px; }}
.qr svg {{ width: 104px; height: 104px; display: block; }} .qr p {{ font-size: 7.4pt; margin: 3px 0 0; text-align: center; word-break: break-all; }}
.sub {{ color: #444; margin: 3px 0 0; }} .tag {{ display: inline-block; background: #fff3d6; border: 1px solid #f2a600; border-radius: 4px; padding: 0 5px; font-size: 8pt; font-weight: 600; }}
.ideas {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 9px 0; }}
.ideas div {{ background: #f1f6fd; border-radius: 6px; padding: 6px 8px; }} .ideas b {{ display: block; color: #1b64be; }}
.dos {{ display: grid; grid-template-columns: 1.15fr 1fr; gap: 12px; margin-top: 6px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 8.6pt; }} th, td {{ border-bottom: 1px solid #e3e5e8; padding: 3px 4px; text-align: left; vertical-align: top; }}
th {{ background: #f4f5f7; font-weight: 600; }} .n {{ text-align: right; white-space: nowrap; }} .s {{ color: #666; font-size: 7.6pt; }}
.kpis {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin: 4px 0; }}
.kpis div {{ border: 1px solid #e3e5e8; border-radius: 6px; padding: 4px 6px; }} .kpis b {{ font-size: 13pt; display: block; }}
.kpis span {{ font-size: 7.6pt; color: #555; }}
.sec {{ margin-top: 10px; }} .prueba {{ background: #eef8ef; border-radius: 6px; padding: 6px 8px; }}
.pie {{ margin-top: 9px; font-size: 7.6pt; color: #555; border-top: 1px solid #e3e5e8; padding-top: 5px; }}
</style></head><body>
<div class=top><div>
<h1>Del papel al recibo digital</h1>
<p class=sub>Un prototipo para planificar el paso al recibo digital de una distribuidora eléctrica de Lima y controlar que cada
envío llegue <b>a tiempo y con evidencia</b>. <span class=tag>Datos ficticios</span></p>
<p class=sub>Bruno Saavedra Carbajal · estudiante de Ingeniería Industrial, Universidad de Lima · saavedracbr.com</p>
</div><div class=qr>{qr}<p>{e(url_txt)}</p></div></div>

<div class=ideas>
<div><b>Es una campaña</b>El recibo digital solo va con la aceptación expresa de cada cliente. Hay que invitar por olas y medir.</div>
<div><b>Cada grupo, su canal</b>En el piloto, el correo convence a los "listos"; el SMS, a los que tienen celular; el resto necesita QR y oficina.</div>
<div><b>El digital también se controla</b>7 días antes del vencimiento, evidencia de la aceptación y respaldo físico si rebota.</div>
</div>

<div class=dos>
<div><h2>1. A quién invitar primero</h2>
<table><tr><th>Ola (de los que faltan)</th><th class=n>Muestra</th><th>Mejor canal</th><th class=n>Acepta</th></tr>{olas}</table>
<p class=s>Aceptación del piloto sorteado (3,000 clientes), con intervalo de confianza del 95 %. Dentro de cada ola van primero
los predios con devoluciones o reclamos: aceptan más ({d['prioridad']['con']} % frente a {d['prioridad']['sin']} %) y ahí el reparto físico falla más.</p></div>
<div><h2>Proyección 2027</h2>
{svg_proyeccion(d['base'], sup)}
<div class=kpis><div><b>{p['pct_dic']:.0f} %</b><span>en digital a dic. 2027 (hoy {100 * d['base']['digital_hoy']:.0f} %)</span></div>
<div><b>{meta_mes}</b><span>se llega a la meta de {sup['meta']} %</span></div>
<div><b>S/ {p['total_ahorro'] / 1e6:.2f} M</b><span>ahorro en 2027 con 1 M de clientes</span></div></div>
<p class=s>Invitación + recordatorio, 4 meses por ola. Costos ficticios: físico S/ {sup['costo_fisico']:.2f}, digital S/ {sup['costo_digital']:.2f}.
En el sitio se cambian los supuestos.</p></div>
</div>

<div class=sec><h2>2. Que cada recibo digital llegue: el control del ciclo de noviembre</h2>
<div class=dos><div><table><tr><th>Regla</th><th class=n>Casos</th><th>Acción</th></tr>{reglas}</table></div>
<div><p style="margin:0 0 6px">De {n(k['activos'])} afiliados activos, el <b>{k['pct_efectivo']} %</b> recibió su recibo a tiempo, entregado y con evidencia.
{d['embudo'][3][1]} rebotes los resolvió el canal complementario y {d['embudo'][4][1]} se repartieron en físico.</p>
<p class=s style="margin:0 0 6px">Para cada suministro, la línea de tiempo aceptación → envío → entrega → apertura queda como
evidencia si el cliente reclama: la distribuidora tiene que acreditar el envío oportuno.</p>
<div class=prueba><b>3. ¿Cómo se sabe que funciona?</b><br>Se sembraron {sem} errores de 6 tipos: el control encuentra
<b>{enc} de {sem}</b>, con <b>{fal} falsas alarmas</b>. Las consultas SQL dan lo mismo que pandas, la página calcula igual que Python y,
si se mueve un umbral, la prueba falla. <b>{ok}/{len(d['pruebas'])} comprobaciones pasan.</b></div></div></div></div>

<div class=pie>Normas públicas: Osinergmin Res. N.° 139-2018-OS/CD (recibo digital: aceptación expresa, canales, evidencia ≥ 4 años,
acreditar el envío) · Res. N.° 115-2017-OS/CD, art. 3 d) (al menos 7 días antes del vencimiento) · SUNAT RS 206-2019/SUNAT (recibo
electrónico de servicios públicos). Datos ficticios: no representan a ninguna empresa. Python (pandas), SQL (SQLite) y una página estática.</div>
</body></html>"""
    ruta.write_text(doc, encoding="utf-8")


def imprimir_pdf(html_: Path, pdf: Path) -> bool:
    if not EDGE.exists():
        return False
    pdf.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as perfil:
        subprocess.run([str(EDGE), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={perfil}",
                        f"--print-to-pdf={pdf}", html_.resolve().as_uri()], check=False, timeout=120, capture_output=True)
        for _ in range(30):                     # Edge puede terminar de escribir después de salir
            if pdf.exists() and pdf.stat().st_size > 0:
                break
            time.sleep(0.5)
    return pdf.exists()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=os.environ.get("RECIBO_URL", URL_POR_DEFECTO))
    url = ap.parse_args().url
    SALIDA.mkdir(exist_ok=True)

    verificar.resultados.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        verificar.main()
    pruebas = [[ok, t] for ok, t in verificar.resultados]

    res = ce.controlar()
    mig = mg.calcular(res["cli"])
    d = armar(res, mig, pruebas, url)
    (SITIO / "datos.js").write_text("// Datos FICTICIOS generados por reporte.py\nwindow.DATOS = "
                                    + json.dumps(d, ensure_ascii=False, default=str, separators=(",", ":")) + ";\n",
                                    encoding="utf-8")
    escribir_excel(d, mig, SITIO / "recibo-digital.xlsx")
    escribir_hoja(d, mig, url, SALIDA / "hoja.html")
    pdf = imprimir_pdf(SALIDA / "hoja.html", SALIDA / "hoja.pdf")
    paginas = "?"
    if pdf:
        from pypdf import PdfReader
        paginas = len(PdfReader(SALIDA / "hoja.pdf").pages)
    print(f"sitio/datos.js ({(SITIO / 'datos.js').stat().st_size / 1024:.0f} KB) · sitio/recibo-digital.xlsx · "
          f"salida/hoja.pdf ({paginas} pág.) · QR → {url}")
    print(f"Comprobaciones: {sum(ok for ok, _ in pruebas)}/{len(pruebas)}")


if __name__ == "__main__":
    main()
