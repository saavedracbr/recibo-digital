"""Datos FICTICIOS para el prototipo "Del papel al recibo digital".

Una distribuidora eléctrica de Lima, inventada: 20,000 clientes de muestra en 10 distritos.
- Quién tiene correo o celular registrado, quién paga por canales digitales, quién ya está
  afiliado al recibo digital (con la evidencia de su aceptación) y quién se desafilió.
- Un piloto de invitaciones (correo, SMS o un QR en el recibo físico), sorteado entre 3,000 clientes.
- El envío digital del ciclo de noviembre de 2026: envíos, entregas, rebotes, aperturas,
  el canal complementario y el respaldo físico.

Los errores se siembran a propósito y la clave queda en prueba/errores_sembrados.csv.
El control nunca la lee: solo verificar.py la usa para comprobar que los encuentra todos.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SEMILLA = 20261211
N_CLIENTES = 20_000
N_PILOTO = 3_000
AQUI = Path(__file__).parent
DATOS, PRUEBA = AQUI / "datos", AQUI / "prueba"

# (distrito, peso en la muestra, índice digital 0–1, devoluciones del recibo físico al año)
DISTRITOS = [
    ("Miraflores", 0.09, 0.78, 0.10), ("San Borja", 0.08, 0.72, 0.10), ("La Molina", 0.09, 0.72, 0.12),
    ("Santiago de Surco", 0.13, 0.66, 0.15), ("Barranco", 0.05, 0.60, 0.18), ("Surquillo", 0.07, 0.52, 0.20),
    ("Chorrillos", 0.11, 0.45, 0.25), ("Ate", 0.13, 0.38, 0.40), ("San Juan de Miraflores", 0.12, 0.34, 0.45),
    ("Villa El Salvador", 0.13, 0.32, 0.60),
]

EMISION = pd.Timestamp("2026-11-04 08:00")
VENCIMIENTO = pd.Timestamp("2026-11-17")
PARAMETROS = {
    "ficticio": True,
    "ciclo": "2026-11",
    "fecha_emision": str(EMISION.date()),
    "fecha_vencimiento": str(VENCIMIENTO.date()),
    "plazo_minimo_dias": 7,            # Res. 115-2017-OS/CD, art. 3 d): al menos 7 días calendario antes del vencimiento
    "dias_sin_abrir_alerta": 5,         # señal para cobranza: entregado y sin abrir a 5 días del envío
    "meses_evidencia": 48,              # Res. 139-2018-OS/CD: la aceptación se guarda al menos 4 años
}

# Cuántos errores de cada tipo se siembran.
SEMBRADOS = {
    "sin_envio": 25,                # afiliado activo sin ningún registro de envío
    "fuera_de_plazo": 30,           # el lote salió tarde: menos de 7 días antes del vencimiento
    "rebote_sin_respaldo": 20,      # rebotó y nadie activó el canal complementario ni el respaldo físico
    "sin_evidencia": 40,            # afiliado sin la evidencia de su aceptación expresa
    "desafiliado_con_envio": 25,    # se desafilió y se le siguió enviando en digital
    "rebote_recurrente": 30,        # rebote duro en octubre y otra vez en noviembre
}


def generar() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rng = np.random.default_rng(SEMILLA)
    DATOS.mkdir(exist_ok=True)
    PRUEBA.mkdir(exist_ok=True)

    # --- Clientes ---------------------------------------------------------------------------
    nombres = [d[0] for d in DISTRITOS]
    pesos = np.array([d[1] for d in DISTRITOS]) / sum(d[1] for d in DISTRITOS)
    i_dist = rng.choice(len(DISTRITOS), size=N_CLIENTES, p=pesos)
    idx = np.clip(np.array([d[2] for d in DISTRITOS])[i_dist] + rng.normal(0, 0.12, N_CLIENTES), 0, 1)
    lam_dev = np.array([d[3] for d in DISTRITOS])[i_dist]

    correo = rng.random(N_CLIENTES) < np.clip(0.20 + 0.55 * idx, 0, 0.95)
    correo_valido = correo & (rng.random(N_CLIENTES) > 0.05)          # 5 % de los correos ya no existe
    celular = rng.random(N_CLIENTES) < np.clip(0.62 + 0.30 * idx, 0, 0.97)
    celular_valido = celular & (rng.random(N_CLIENTES) > 0.04)
    pago_digital = rng.random(N_CLIENTES) < np.clip(0.10 + 0.55 * idx + 0.10 * correo, 0, 0.95)
    usa_app = pago_digital & (rng.random(N_CLIENTES) < 0.30)
    devoluciones = rng.poisson(lam_dev)
    reclamo = rng.random(N_CLIENTES) < (0.008 + 0.04 * (devoluciones >= 2))
    deuda = rng.choice([0, 1, 2], size=N_CLIENTES, p=[0.88, 0.09, 0.03])
    importe = np.round(np.exp(rng.normal(4.35, 0.55, N_CLIENTES)), 2)

    p_afil = 0.02 + 0.36 * (pago_digital & correo) + 0.06 * usa_app
    afiliado = (rng.random(N_CLIENTES) < p_afil) & (correo | celular)

    cli = pd.DataFrame({
        "suministro": [f"S{n:07d}" for n in rng.choice(np.arange(1_000_000, 9_999_999), N_CLIENTES, replace=False)],
        "distrito": np.array(nombres)[i_dist],
        "tipo": np.where(rng.random(N_CLIENTES) < 0.92, "Residencial", "Comercial"),
        "importe_soles": importe,
        "correo_registrado": correo, "celular_registrado": celular,
        "paga_digital": pago_digital, "usa_app": usa_app,
        "devoluciones_12m": devoluciones, "reclamo_no_recibio_12m": reclamo,
        "meses_deuda": deuda, "afiliado": afiliado,
    })
    # --- Afiliación: canales y evidencia de la aceptación expresa ------------------------------
    af = cli.index[cli["afiliado"]]
    principal = np.where(cli["usa_app"] & (rng.random(N_CLIENTES) < 0.6), "App",
                np.where(cli["correo_registrado"] & ((rng.random(N_CLIENTES) < 0.85) | ~cli["celular_registrado"]),
                         "Correo", "SMS"))
    principal = np.where(~cli["correo_registrado"] & (principal == "Correo"), "SMS", principal)
    complementario = np.where(principal == "SMS", np.where(cli["correo_registrado"], "Correo", ""),
                              np.where(cli["celular_registrado"], "SMS", ""))
    dias = rng.integers(0, (pd.Timestamp("2026-10-20") - pd.Timestamp("2019-01-15")).days, N_CLIENTES)
    cli["canal_principal"] = np.where(cli["afiliado"], principal, "")
    cli["canal_complementario"] = np.where(cli["afiliado"], complementario, "")
    cli["fecha_aceptacion"] = np.where(cli["afiliado"], (pd.Timestamp("2019-01-15") + pd.to_timedelta(dias, "D")).strftime("%Y-%m-%d"), "")
    cli["canal_aceptacion"] = np.where(cli["afiliado"], rng.choice(["Web", "App", "Call center", "Oficina"], N_CLIENTES,
                                                                    p=[0.55, 0.22, 0.13, 0.10]), "")
    cli["evidencia_id"] = np.where(cli["afiliado"], [f"EV-{rng.integers(16**7, 16**8):08X}" for _ in range(N_CLIENTES)], "")
    cli["desafiliado_el"] = ""

    # Los que se desafiliaron en octubre (legítimo: desde este ciclo vuelven al recibo físico).
    desaf = rng.choice(af, 40, replace=False)
    cli.loc[desaf, "desafiliado_el"] = [str((pd.Timestamp("2026-10-01") + pd.Timedelta(days=int(d))).date())
                                        for d in rng.integers(0, 33, len(desaf))]
    activos = np.setdiff1d(af, desaf)

    # --- Siembra: a quién le toca cada error (conjuntos disjuntos) -------------------------------
    clave = []
    libres = set(activos.tolist())

    def tomar(cands, n, tipo, detalle):
        cands = [c for c in cands if c in libres]
        elegidos = rng.choice(cands, n, replace=False)
        for c in elegidos:
            libres.discard(c)
            clave.append((cli.at[c, "suministro"], tipo, detalle))
        return set(elegidos.tolist())

    ok_contacto = [c for c in activos if (cli.at[c, "canal_principal"] == "Correo" and correo_valido[c])
                   or (cli.at[c, "canal_principal"] == "SMS" and celular_valido[c])]
    rebota = [c for c in activos if cli.at[c, "canal_principal"] == "Correo" and not correo_valido[c]]
    s_sin_envio = tomar(ok_contacto, SEMBRADOS["sin_envio"], "sin_envio", "afiliado activo sin registro de envío")
    s_tarde = tomar(ok_contacto, SEMBRADOS["fuera_de_plazo"], "fuera_de_plazo", "lote reprocesado el 11–12 nov.")
    s_evid = tomar(ok_contacto, SEMBRADOS["sin_evidencia"], "sin_evidencia", "sin evidencia de la aceptación")
    # Para el rebote sin respaldo hacen falta más correos inválidos: se invalidan a propósito.
    cand_sin_resp = [c for c in activos if cli.at[c, "canal_principal"] == "Correo" and c in libres and c not in rebota]
    s_sin_resp = tomar(cand_sin_resp, SEMBRADOS["rebote_sin_respaldo"], "rebote_sin_respaldo",
                       "rebote duro sin canal complementario ni respaldo físico")
    for c in s_sin_resp:
        correo_valido[c] = False
    s_recur = tomar(rebota, SEMBRADOS["rebote_recurrente"], "rebote_recurrente", "rebote duro en oct. y nov.")
    s_desaf = set(rng.choice(desaf, SEMBRADOS["desafiliado_con_envio"], replace=False).tolist())
    for c in s_desaf:
        clave.append((cli.at[c, "suministro"], "desafiliado_con_envio", "se le envió en digital tras desafiliarse"))
    cli.loc[list(s_evid), "evidencia_id"] = ""

    # --- El envío digital del ciclo ---------------------------------------------------------------
    eventos = []   # suministro, intento, canal, fecha_hora, resultado
    aperturas = []
    respaldo = []

    def resultado(c, canal):
        if canal == "Correo":
            return "entregado" if correo_valido[c] else "rebote_duro"
        if canal == "SMS":
            return "entregado" if celular_valido[c] else "fallido"
        return "entregado" if rng.random() > 0.02 else "fallido"          # App: token vencido

    a_enviar = [c for c in activos if c not in s_sin_envio] + sorted(s_desaf)
    limite = (VENCIMIENTO - pd.Timedelta(days=PARAMETROS["plazo_minimo_dias"])).normalize() + pd.Timedelta(hours=18)
    for c in a_enviar:
        canal = cli.at[c, "canal_principal"]
        if c in s_tarde:
            t = pd.Timestamp("2026-11-11 09:00") + pd.Timedelta(minutes=int(rng.integers(0, 30 * 60)))
        else:
            t = EMISION + pd.Timedelta(minutes=int(rng.integers(0, 20 * 60)))
        res = resultado(c, canal)
        if res == "entregado" and canal == "Correo" and rng.random() < 0.03:     # rebote blando y reintento
            eventos.append((cli.at[c, "suministro"], "principal", canal, t, "rebote_blando"))
            t = t + pd.Timedelta(hours=4)
        eventos.append((cli.at[c, "suministro"], "principal", canal, t, res))
        if res == "entregado" and canal in ("Correo", "App") and rng.random() < (0.58 if canal == "Correo" else 0.75):
            aperturas.append((cli.at[c, "suministro"], t + pd.Timedelta(hours=float(rng.exponential(30)))))
        if res != "entregado" and c not in s_sin_resp:
            comp = cli.at[c, "canal_complementario"]
            ok = False
            if comp:
                t2 = t + pd.Timedelta(hours=float(rng.uniform(12, 30)))
                r2 = resultado(c, comp)
                eventos.append((cli.at[c, "suministro"], "complementario", comp, t2, r2))
                ok = r2 == "entregado"
                t = t2
            if not ok:
                imp = (t + pd.Timedelta(days=1)).normalize() + pd.Timedelta(hours=7)
                ent = min(imp.normalize() + pd.Timedelta(days=int(rng.integers(1, 3)), hours=float(rng.uniform(8, 17))),
                          limite)
                respaldo.append((cli.at[c, "suministro"], str(imp), str(ent)))

    env = pd.DataFrame(eventos, columns=["suministro", "intento", "canal", "fecha_hora", "resultado"])
    aper = pd.DataFrame(aperturas, columns=["suministro", "fecha_hora_apertura"])
    resp = pd.DataFrame(respaldo, columns=["suministro", "fecha_impresion", "fecha_entrega_fisica"])
    fmt = "%Y-%m-%d %H:%M"
    env["fecha_hora"] = pd.to_datetime(env["fecha_hora"]).dt.strftime(fmt)
    aper["fecha_hora_apertura"] = pd.to_datetime(aper["fecha_hora_apertura"]).dt.strftime(fmt)
    for col in ("fecha_impresion", "fecha_entrega_fisica"):
        resp[col] = pd.to_datetime(resp[col]).dt.strftime(fmt)

    # Rebotes duros de octubre: los 30 recurrentes y 60 que ya corrigieron su correo (trampa).
    nov_ = env.loc[env["resultado"].isin(["rebote_duro", "fallido"]) & (env["intento"] == "principal"),
                   ["suministro", "resultado"]].assign(ciclo="2026-11")
    fallaron_nov = set(nov_["suministro"])
    corregidos = [cli.at[c, "suministro"] for c in rng.permutation(activos)
                  if cli.at[c, "suministro"] not in fallaron_nov][:60]
    oct_ = pd.DataFrame({"suministro": [cli.at[c, "suministro"] for c in sorted(s_recur)] + corregidos})
    oct_["ciclo"] = "2026-10"
    oct_["resultado"] = "rebote_duro"
    hist = pd.concat([oct_, nov_[["suministro", "ciclo", "resultado"]]], ignore_index=True)

    # --- El piloto de invitaciones -----------------------------------------------------------------
    no_af = cli.index[~cli["afiliado"]]
    pil = rng.choice(no_af, N_PILOTO, replace=False)
    brazo = rng.choice(["Correo", "SMS", "QR en el recibo"], N_PILOTO)
    p = cli.loc[pil]
    llega = np.where(brazo == "Correo", p["correo_registrado"], np.where(brazo == "SMS", p["celular_registrado"], True))
    pd_ = p["paga_digital"].to_numpy()
    base = np.select([brazo == "Correo", brazo == "SMS"], [np.where(pd_, 0.30, 0.10), np.where(pd_, 0.21, 0.14)],
                     np.where(pd_, 0.12, 0.06))
    sin_contacto = ~(p["correo_registrado"] | p["celular_registrado"]).to_numpy()
    base = np.where(sin_contacto, base * 0.4, base)       # sin correo ni celular, aceptar exige registrar uno
    prior = (p["devoluciones_12m"].to_numpy() >= 2) | p["reclamo_no_recibio_12m"].to_numpy()
    acepta = llega & (rng.random(N_PILOTO) < base + 0.04 * prior)
    piloto = pd.DataFrame({"suministro": p["suministro"].to_numpy(), "brazo": brazo,
                           "invitado_el": "2026-11-20", "acepto": acepta})

    # --- Guardar ---------------------------------------------------------------------------------------
    cli.to_csv(DATOS / "clientes.csv", index=False)
    env.to_csv(DATOS / "envios_nov.csv", index=False)
    aper.to_csv(DATOS / "aperturas_nov.csv", index=False)
    resp.to_csv(DATOS / "respaldo_fisico_nov.csv", index=False)
    hist.to_csv(DATOS / "rebotes_por_ciclo.csv", index=False)
    piloto.to_csv(DATOS / "piloto_invitaciones.csv", index=False)
    (DATOS / "parametros.json").write_text(json.dumps(PARAMETROS, ensure_ascii=False, indent=2), encoding="utf-8")
    # La validez del dato de contacto no la conoce el sistema: solo se descubre al enviar.
    pd.DataFrame({"suministro": cli["suministro"], "correo_valido": correo_valido.copy(),
                  "celular_valido": celular_valido.copy()}).to_csv(PRUEBA / "validez_contacto.csv", index=False)
    pd.DataFrame(clave, columns=["suministro", "tipo", "detalle"]).to_csv(PRUEBA / "errores_sembrados.csv", index=False)

    print(f"{len(cli):,} clientes · {cli['afiliado'].mean():.1%} afiliados · {len(desaf)} desafiliados en oct.")
    print(f"{len(env):,} eventos de envío · {len(aper):,} aperturas · {len(resp)} respaldos físicos · piloto {N_PILOTO:,}")
    print("Sembrados:", ", ".join(f"{k} {v}" for k, v in SEMBRADOS.items()))


if __name__ == "__main__":
    generar()
