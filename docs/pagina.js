"use strict";
/* ---------- descarga y contador, desde los datos publicos de GitHub ---------- */
(function () {
  // En usuario.github.io/proyecto se deduce solo. Con dominio propio, escribe aqui "usuario/proyecto".
  let repo = "";
  if (!repo && location.hostname.endsWith(".github.io")) {
    const proyecto = location.pathname.split("/")[1];
    if (proyecto) repo = location.hostname.split(".")[0] + "/" + proyecto;
  }
  const boton = document.getElementById("descargar"), cuenta = document.getElementById("contador");
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo)) { cuenta.textContent = "La descarga estará disponible pronto."; return; }
  fetch("https://api.github.com/repos/" + repo + "/releases?per_page=100")
    .then(r => { if (!r.ok) throw 0; return r.json(); })
    .then(lista => {
      const listas = lista.filter(v => !v.draft && !v.prerelease);
      const exe = v => v.assets.find(a => a.name.toLowerCase().endsWith(".exe"));
      const ultima = listas.find(exe);
      if (!ultima) { cuenta.textContent = "La descarga estará disponible pronto."; return; }
      const archivo = exe(ultima);
      boton.href = archivo.browser_download_url;
      const total = lista.reduce((s, v) => s + v.assets.filter(a => a.name.toLowerCase().endsWith(".exe"))
        .reduce((x, a) => x + a.download_count, 0), 0);
      cuenta.textContent = "Versión " + ultima.tag_name.replace(/^v/, "") + ", " +
        Math.round(archivo.size / 1048576) + " MB. " +
        (total === 1 ? "1 descarga" : total.toLocaleString("es-CL") + " descargas") + " hasta ahora.";
      if (archivo.digest) document.getElementById("huella").textContent =
        "Para comprobar el archivo, su huella es " + archivo.digest.replace("sha256:", "SHA-256 ") ;
      document.getElementById("huella").style.overflowWrap = "anywhere";
    })
    .catch(() => { boton.href = "https://github.com/" + repo + "/releases/latest"; });
})();

/* ---------- teclado de muestra ---------- */
(function () {
  const filas = [
    [["Esc"], ..."1234567890".split("").map(x => [x]), ["-"], ["="], ["Back", 2]],
    [["Tab", 1.5], ..."QWERTYUIOP".split("").map(x => [x]), ["["], ["]"], ["\\", 1.5]],
    [["Caps", 1.75], ..."ASDFGHJKL".split("").map(x => [x]), [";"], ["'"], ["Enter", 2.25]],
    [["Shift", 2.25], ..."ZXCVBNM".split("").map(x => [x]), [","], ["."], ["/"], ["Shift ", 2.75]],
    [["Ctrl", 1.25], ["Win", 1.25], ["Alt", 1.25], [" ", 6.25], ["Alt ", 1.25], ["Fn", 1.25], ["Menú", 1.25], ["Ctrl ", 1.25]]];
  const caja = document.getElementById("teclado"), teclas = [];
  filas.forEach((f, y) => {
    const div = document.createElement("div"); div.className = "fila"; let x = 0;
    f.forEach(([n, a = 1]) => {
      const t = document.createElement("div"); t.className = "t"; t.style.flex = a + " 1 0"; t.textContent = n.trim();
      div.append(t); teclas.push({ n, x: x + a / 2, y, el: t }); x += a;
    });
    caja.append(div);
  });
  const vidaT = "67890-=".split(""), manaT = "YUIOP[]".split(""), nivelT = "ZXCVBNM".split("");
  const e = { vida: 1, mana: .8, nivel: 3 }, ver = { vida: 1, mana: .8, nivel: 3 };
  let efecto = null, inicio = 0;
  const mezcla = (a, b, k) => a.map((v, i) => v + (b[i] - v) * k);
  function color(t, ahora) {
    let c = [58, 26, 120];
    const barra = (lista, v, lleno, vacio) => {
      const i = lista.indexOf(t.n); if (i < 0) return;
      c = mezcla(vacio, lleno, Math.min(1, Math.max(0, v * lista.length - i)));
    };
    barra(vidaT, ver.vida, ver.vida > .5 ? [20, 230, 90] : ver.vida > .25 ? [255, 170, 0] : [255, 30, 40], [40, 8, 18]);
    barra(manaT, ver.mana, [20, 90, 255], [8, 14, 48]);
    barra(nivelT, ver.nivel / 18, [170, 40, 255], [32, 12, 56]);
    if ("123".includes(t.n)) c = [0, 235, 190];
    if (t.n === "4") c = e.nivel >= 6 ? [255, 40, 180] : [110, 0, 20];
    if ("DF".includes(t.n)) c = [255, 210, 40];
    if (efecto) {
      const s = (ahora - inicio) / 1000, d = Math.hypot(t.x - 7.5, (t.y - 2) * 1.2);
      if (efecto === "dano") c = mezcla(c, [255, 0, 25], Math.max(0, .85 - s * 1.7));
      if (efecto === "nivel") c = mezcla(c, [255, 225, 90], Math.max(0, 1 - Math.abs(d - s * 9) / 2));
      if (efecto === "farmear" && t.y === 4) c = mezcla(c, [255, 200, 30], Math.max(0, 1 - s * 2.2));
      if (efecto === "kill") c = mezcla(c, [255, 60, 30], Math.max(0, 1 - Math.abs(t.x - s * 16) / 3));
      if (efecto === "encontrada") c = mezcla([10, 40, 60], [40, 240, 255], (1 + Math.cos(s * 6 - d * .5)) / 2);
      if (s > 1.8) efecto = null;
    }
    return c;
  }
  let previo = 0, quieto = false;
  function cuadro(ahora) {
    const k = Math.min(1, (ahora - previo) / 180); previo = ahora;
    for (const n in ver) ver[n] += (e[n] - ver[n]) * k;
    for (const t of teclas) t.el.style.background = "rgb(" + color(t, ahora).map(Math.round) + ")";
    const falta = Object.keys(ver).some(n => Math.abs(ver[n] - e[n]) > .003);
    if (efecto || falta) requestAnimationFrame(cuadro); else quieto = true;
  }
  function animar() { if (quieto) { quieto = false; previo = performance.now(); requestAnimationFrame(cuadro); } }
  const calma = matchMedia("(prefers-reduced-motion: reduce)");
  document.querySelector(".mandos").addEventListener("click", ev => {
    const q = ev.target.dataset.e; if (!q) return;
    if (q === "dano") e.vida = e.vida < .3 ? 1 : e.vida - .24;
    if (q === "nivel") { e.nivel = e.nivel >= 18 ? 1 : e.nivel + 1; e.vida = Math.min(1, e.vida + .1); }
    if (q === "kill") e.mana = e.mana < .3 ? 1 : e.mana - .2;
    if (!calma.matches) { efecto = q; inicio = performance.now(); }
    animar();
  });
  requestAnimationFrame(t => { previo = t; cuadro(t); });
})();
