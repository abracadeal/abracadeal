/* 12/11/2026 (Claude, Anthony : « voir d'où viennent les visites ») — provenance d'une visite, partagée par
   l'accueil (index-main.js) et les showrooms (pro.html).
   - Les fiches indexées par Google (/annonce/…/, /annonces/…) renvoient le visiteur vers le site : elles gardent
     l'adresse d'origine dans sessionStorage « abraca_entry_ref » (sinon la visite comptait « Direct »).
   - Sources : google, bing (autres moteurs), ia (ChatGPT, Perplexity…), facebook, instagram, prospection
     (lien d'un mail aux pros), email, partage (lien partagé par un vendeur), seo (fiche référencée, origine
     inconnue), autre_site, direct. host = site d'origine, pour la liste « quels sites ». */
(function () {
  'use strict';
  function hostOf(u) { try { return u ? new URL(u).hostname.replace(/^www\./, '').toLowerCase() : ''; } catch (_) { return ''; } }
  /* Robots et navigateurs automatisés (Google qui affiche la page, outils de test de Claude/ChatGPT…) :
     jamais comptés comme visiteurs. */
  window.abracaIsRobot = function () {
    try {
      if (navigator.webdriver) return true;
      return /bot|crawl|spider|slurp|headless|lighthouse|pagespeed|preview|facebookexternalhit|bingpreview|google-inspectiontool|chrome-lighthouse|phantomjs|puppeteer|playwright|selenium/i.test(navigator.userAgent || '');
    } catch (_) { return false; }
  };
  /* 07/12/2026 (Anthony : « à chaque post Facebook, toujours le même nombre de visites, c'est bizarre ») :
     juste après chaque publication, 6 à 8 « vues » arrivaient en 2 secondes, même sur des posts encore en attente
     de validation (personne ne les voyait) : ce sont les robots de Facebook qui ouvrent le lien avec un vrai
     navigateur. Une vue / visite n'est comptée qu'à la 1re action humaine (doigt, souris, molette, clavier,
     défilement) ou après 15 s passées sur la page visible. */
  window.abracaWhenHuman = function (cb) {
    var done = false, t0 = null, visMs = 0, timer = null;
    var evs = ['pointerdown', 'touchstart', 'wheel', 'keydown', 'scroll', 'mousemove'];
    function fire() { if (done) return; done = true; cleanup(); try { cb(); } catch (_) {} }
    function cleanup() { evs.forEach(function (e) { window.removeEventListener(e, onEv, true); }); document.removeEventListener('visibilitychange', onVis); if (timer) clearInterval(timer); }
    var lastXY = null;
    function onEv(e) {
      if (e.type === 'mousemove') { var xy = e.clientX + ',' + e.clientY; if (lastXY === null) { lastXY = xy; return; } if (xy === lastXY) return; }
      if (e.type === 'scroll' && !(window.scrollY > 40)) return;
      fire();
    }
    function onVis() { if (document.visibilityState === 'visible') t0 = Date.now(); else if (t0) { visMs += Date.now() - t0; t0 = null; } }
    evs.forEach(function (e) { window.addEventListener(e, onEv, { capture: true, passive: true }); });
    document.addEventListener('visibilitychange', onVis);
    if (document.visibilityState === 'visible') t0 = Date.now();
    timer = setInterval(function () { var ms = visMs + (t0 ? Date.now() - t0 : 0); if (ms >= 15000) fire(); }, 1000);
  };
  window.abracaVisitOrigin = function () {
    try {
      var q = new URLSearchParams(location.search);
      if (/^[a-z0-9]{8}$/.test(q.get('r') || '')) return { source: 'prospection', host: '' };
      var utm = (q.get('utm_medium') || '') + ' ' + (q.get('utm_source') || '');
      if (/prospect/i.test(utm)) return { source: 'prospection', host: '' };
      if (/mail/i.test(utm)) return { source: 'email', host: '' };
      if (q.get('via') === 'partage') {
        try { q.delete('via'); history.replaceState(history.state, '', location.pathname + (q.toString() ? '?' + q : '') + location.hash); } catch (_) {}
        return { source: 'partage', host: '' };
      }
      var ref = document.referrer || '', own = /(^|\.)abracadeal\.(fr|com)$/;
      var h = hostOf(ref), entry = null;
      try { entry = sessionStorage.getItem('abraca_entry_ref'); } catch (_) {}
      if ((!h || own.test(h)) && entry != null) {
        try { sessionStorage.removeItem('abraca_entry_ref'); } catch (_) {}
        var eh = hostOf(entry);
        if (eh && !own.test(eh)) { ref = entry; h = eh; }
        else return { source: 'seo', host: '' };
      }
      if (h && own.test(h)) {
        var path = '';
        try { path = new URL(ref).pathname; } catch (_) {}
        if (/^\/(annonce|annonces|auto|immo|garage)\//.test(path)) return { source: 'seo', host: '' };
        return { source: 'direct', host: '' };
      }
      if (!h) return { source: 'direct', host: '' };
      if (/(^|\.)google\./.test(h)) return { source: 'google', host: h };
      if (/chatgpt\.com|openai\.com|perplexity\.ai|claude\.ai|gemini\.google|copilot\.microsoft|mistral\.ai|you\.com/.test(h)) return { source: 'ia', host: h };
      if (/bing\.|duckduckgo|qwant|ecosia|yahoo|brave\.com|startpage|lilo/.test(h)) return { source: 'bing', host: h };
      if (/facebook|(^|\.)fb\.|messenger/.test(h)) return { source: 'facebook', host: h };
      if (/instagram/.test(h)) return { source: 'instagram', host: h };
      if (/mail\.|outlook\.|webmail|zimbra/.test(h)) return { source: 'email', host: h };
      return { source: 'autre_site', host: h };
    } catch (_) { return { source: 'direct', host: '' }; }
  };
})();
