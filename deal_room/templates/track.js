(function () {
  if (navigator.webdriver) return;
  var url = document.body.dataset.track, key = document.body.dataset.key;
  var ratio = {}, sections = {}, documents = [], active = 0, seen = 0, human = false, started = false, last = Date.now();
  var touch = matchMedia("(pointer: coarse)").matches ? "1" : "0";

  var observer = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      // Bolumun yarisi gorunurse ya da bolum ekranin yarisini kapliyorsa bakiliyor sayilir.
      ratio[e.target.dataset.s] = e.intersectionRatio >= 0.5 || e.intersectionRect.height >= innerHeight / 2;
    });
  }, { threshold: [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1] });
  document.querySelectorAll("[data-s]").forEach(function (el) { observer.observe(el); });

  ["scroll", "pointerdown", "pointermove", "keydown", "touchstart"].forEach(function (name) {
    addEventListener(name, function (e) {
      // Tarayici, sayfa yuklenince fare oynamadan da pointermove gonderir; o sayilmaz.
      if (name === "pointermove" && !e.movementX && !e.movementY) return;
      human = true; last = Date.now();
    }, { passive: true });
  });
  document.querySelectorAll("[data-doc]").forEach(function (el) {
    el.addEventListener("click", function () { human = true; last = Date.now(); documents.push(el.dataset.doc); send(); });
  });

  function id() {
    return Array.from(crypto.getRandomValues(new Uint8Array(12)), function (b) { return b.toString(16).padStart(2, "0"); }).join("");
  }
  function send() {
    if (!active && !documents.length) return;
    var body = new URLSearchParams({
      form_key: key, batch: id(), active: active, touch: touch,
      sections: JSON.stringify(sections), documents: JSON.stringify(documents)
    });
    active = 0; sections = {}; documents = []; started = true;
    navigator.sendBeacon(url, body);
  }
  setInterval(function () {
    if (document.visibilityState !== "visible" || Date.now() - last > 60000) return;
    active++; seen++;
    Object.keys(ratio).forEach(function (s) { if (ratio[s]) sections[s] = (sections[s] || 0) + 1; });
    // Ilk gonderim icin gercek bir hareket ya da 10 saniye beklenir: link tarayicilari ziyaret sayilmaz.
    if (!started ? (human && seen >= 3) || seen >= 10 : active >= 15) send();
  }, 1000);
  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden" && started) send();
  });
})();
