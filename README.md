# Del papel al recibo digital

Prototipo con **datos ficticios** para planificar el paso al recibo digital de una distribuidora eléctrica de Lima y controlar que cada envío llegue **a tiempo y con evidencia**.

Bruno Saavedra Carbajal · estudiante de Ingeniería Industrial, Universidad de Lima · [saavedracbr.com](https://saavedracbr.com)

## Qué resuelve

El recibo digital ahorra impresión y reparto, pero no se puede "activar": la norma exige la **aceptación expresa** de cada cliente (Osinergmin, Res. N.° 139-2018-OS/CD). El prototipo responde tres preguntas:

1. **A quién invitar primero y por qué canal.** Tres olas con reglas explicables. El canal de cada ola sale de un piloto sorteado, con intervalo de confianza.
2. **Qué tan rápido se avanza y cuánto se ahorra.** Una proyección mes a mes de 2027, con los supuestos a la vista y editables en la página.
3. **Cómo saber, ciclo a ciclo, que cada recibo digital llegó.** Siete reglas de control y la línea de tiempo de cada suministro como evidencia si el cliente reclama.

## Los archivos

| Archivo | Qué hace |
|---|---|
| `generar_datos.py` | 20,000 clientes ficticios en 10 distritos, el piloto de 3,000 y el envío de noviembre de 2026. Siembra errores y guarda la clave en `prueba/`. |
| `control_entrega.py` | Las 7 reglas del ciclo y la trazabilidad por suministro. Nunca lee `prueba/`. |
| `migracion.py` | Las olas, el piloto por ola y canal, y la proyección 2027. |
| `consultas.sql` | La conciliación (`LEFT JOIN … IS NULL`), los rebotes repetidos (`LAG`) y la aceptación por ola y canal (`GROUP BY`). |
| `verificar.py` | Las comprobaciones, con ✓/✗. Sale con código 1 si alguna falla. |
| `reporte.py` | Genera `sitio/datos.js`, el Excel y la hoja de 1 página (`salida/hoja.pdf`) con su QR. |
| `sitio/` | La página estática: `index.html`, `proyeccion.js` (la misma fórmula que Python) y los datos. |

## Cómo correrlo

```powershell
python -m pip install pandas numpy openpyxl pypdf
python generar_datos.py
python verificar.py
python reporte.py --url https://saavedracbr.com/recibo-digital/
python -m http.server 4402 --bind 127.0.0.1 --directory sitio
```

`reporte.py` usa Microsoft Edge para imprimir el PDF y Node con el paquete `qrcode` para el QR. Sin ellos, igual genera el sitio y el Excel.

## Las reglas del control

| Regla | Tipo | Qué revisa |
|---|---|---|
| Sin envío | Incumplimiento | Afiliado activo sin ningún registro de envío en el ciclo. |
| Fuera de plazo | Incumplimiento | El envío salió con menos de 7 días calendario antes del vencimiento (Res. 115-2017-OS/CD, art. 3 d). |
| Rebote sin respaldo | Incumplimiento | Falló el canal principal, el complementario no entregó y no hubo respaldo físico. |
| Sin evidencia de aceptación | Incumplimiento | Recibe en digital, pero no está la evidencia de su aceptación (se guarda al menos 4 años). |
| Desafiliado con envío | Incumplimiento | Se desafilió antes del ciclo y se le envió en digital. |
| Rebote dos ciclos seguidos | Incumplimiento | El canal principal falló en octubre y otra vez en noviembre. |
| Alerta de cobranza | Señal | Entregado, sin abrir a 5 días del envío y con deuda (art. 6.3 de la directiva). |

## Cómo se sabe que funciona

- **Los errores sembrados:** 170, de 6 tipos. El control encuentra los 170, con 0 falsas alarmas.
- **La proyección:** cuadra con el cálculo a mano.
- **La página y Python:** calculan lo mismo, en 3 escenarios distintos.
- **SQL y pandas:** dan lo mismo en las 3 consultas.
- **Las olas:** no se cruzan y suman el total de clientes.
- **El sitio:** dice que los datos son ficticios, pide no indexarse y no nombra a ninguna empresa.
- **Prueba de sabotaje:** si se mueve el plazo de 7 a 13 días, o si el control deja de mirar el respaldo físico, aparecen falsas alarmas y la verificación lo detecta.

## Supuestos y límites

- **Los datos son ficticios.** Los distritos son reales; todo lo demás es inventado.
- **Los costos son ficticios y editables:** S/ 0.50 por recibo físico (impresión + reparto) y S/ 0.02 por recibo digital. Escalar a 1 millón de clientes también es un supuesto.
- **La aceptación** de cada ola es la de su mejor canal en el piloto. Cada mensaje convence a esa tasa de los que aún faltan.
- **WhatsApp** no figura entre los canales de la directiva. Por eso se usan app, correo y SMS.
- **Lo que no hace:** no se conecta a ningún sistema, no envía mensajes ni guarda datos de nadie. Con datos reales, las reglas y la verificación se mantienen; los números cambian.

## Normas públicas

- **Osinergmin, Res. N.° 139-2018-OS/CD:** la directiva de medios electrónicos y el recibo digital.
- **Osinergmin, Res. N.° 115-2017-OS/CD, art. 3 d):** el plazo de entrega del recibo.
- **Osinergmin, Res. N.° 174-2025-OS/CD:** los términos de referencia del VAD.
- **SUNAT, RS 206-2019/SUNAT:** el recibo electrónico de servicios públicos.
