-- Consultas del prototipo "Del papel al recibo digital" (SQLite, datos ficticios).
-- verificar.py las corre sobre las mismas tablas y comprueba que dan lo mismo que pandas.
-- Tablas: clientes, envios, rebotes (rebotes_por_ciclo), piloto (piloto_invitaciones).

-- @conciliacion
-- 1. Conciliación: afiliados activos sin ningún envío en el ciclo.
SELECT c.suministro, c.distrito, c.canal_principal
FROM clientes AS c
LEFT JOIN (SELECT DISTINCT suministro FROM envios) AS e ON e.suministro = c.suministro
WHERE c.afiliado = 1
  AND c.desafiliado_el = ''
  AND e.suministro IS NULL
ORDER BY c.suministro;

-- @rebote_recurrente
-- 2. Rebote duro dos ciclos seguidos: el ciclo anterior de cada suministro, con LAG.
WITH h AS (
    SELECT suministro, ciclo,
           LAG(ciclo) OVER (PARTITION BY suministro ORDER BY ciclo) AS ciclo_anterior
    FROM rebotes
)
SELECT suministro
FROM h
WHERE ciclo = '2026-11' AND ciclo_anterior = '2026-10'
ORDER BY suministro;

-- @aceptacion_piloto
-- 3. Aceptación del piloto por ola y canal.
SELECT CASE WHEN c.paga_digital = 1 AND c.correo_registrado = 1 THEN 1
            WHEN c.correo_registrado = 1 OR c.celular_registrado = 1 THEN 2
            ELSE 3 END                                    AS ola,
       p.brazo                                            AS canal,
       COUNT(*)                                           AS invitados,
       SUM(p.acepto)                                      AS aceptaron,
       ROUND(100.0 * SUM(p.acepto) / COUNT(*), 1)         AS tasa
FROM piloto AS p
JOIN clientes AS c ON c.suministro = p.suministro
GROUP BY ola, canal
ORDER BY ola, canal;
