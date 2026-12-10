// La proyección 2027, igual que proyectar() en migracion.py. verificar.py comprueba que dan lo mismo.
(function (raiz) {
  "use strict";
  var MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Set", "Oct", "Nov", "Dic"];

  function proyectar(base, sup) {
    var L = Math.round(sup.meses_por_ola), K = Math.round(sup.invitaciones);
    var nuevos = new Array(13).fill(0);
    for (var k = 1; k <= 3; k++) {
      var p = Math.min(1, base.tasa[String(k)] / 100 * sup.factor_aceptacion);
      var cohorte = base.participacion[String(k)] / L;
      var ini = (k - 1) * L + 1;
      for (var m0 = ini; m0 < ini + L; m0++) {
        for (var j = 0; j < K; j++) {
          var m = m0 + j;
          if (m <= 12) nuevos[m] += cohorte * Math.pow(1 - p, j) * p;
        }
      }
    }
    var a0 = base.digital_hoy, n = sup.clientes;
    var margen = (sup.costo_fisico - sup.costo_digital) - base.tasa_respaldo * sup.costo_fisico;
    var pct = [], evitados = [], ahorro = [], acum = a0;
    for (var mes = 1; mes <= 12; mes++) {
      acum += nuevos[mes];
      pct.push(100 * acum);
      evitados.push((acum - a0) * n);
      ahorro.push((acum - a0) * n * margen);
    }
    var metaMes = null;
    for (var i = 0; i < 12; i++) { if (pct[i] >= sup.meta) { metaMes = MESES[i]; break; } }
    var suma = function (a) { return a.reduce(function (x, y) { return x + y; }, 0); };
    return { pct: pct, evitados: evitados, ahorro: ahorro, total_evitados: suma(evitados),
             total_ahorro: suma(ahorro), pct_dic: pct[11], meta_mes: metaMes };
  }

  if (typeof module !== "undefined" && module.exports) module.exports = { proyectar: proyectar, MESES: MESES };
  else { raiz.proyectar = proyectar; raiz.MESES = MESES; }
})(this);
