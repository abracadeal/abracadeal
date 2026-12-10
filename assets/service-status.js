/* 10/12/2026 (quota Supabase dépassé : API coupée jusqu'au 12/12) — bandeau d'information.
   Si la base répond « 402 » (service restreint), on prévient les visiteurs que le dépôt d'annonce, la connexion
   et la messagerie sont momentanément indisponibles, au lieu de les laisser croire que le site est cassé.
   Se masque tout seul dès que la base répond de nouveau (vérification gardée 5 min par visiteur). */
(function () {
  try {
    var KEY = 'abraca_service_down', now = Date.now(), cached = null;
    try { cached = JSON.parse(sessionStorage.getItem(KEY) || 'null'); } catch (_) {}
    function show() {
      if (document.getElementById('abraca-service-banner')) return;
      var b = document.createElement('div');
      b.id = 'abraca-service-banner';
      b.setAttribute('role', 'status');
      b.style.cssText = 'position:relative;z-index:9999;background:#fff4d6;color:#4a3500;border-bottom:1px solid #e8c36a;' +
        'padding:10px 16px;font:14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;text-align:center';
      b.textContent = 'Maintenance en cours : le dépôt d’annonce, la connexion et la messagerie sont momentanément indisponibles ' +
        '(retour prévu le 12 décembre). Les annonces restent consultables.';
      document.body.insertBefore(b, document.body.firstChild);
    }
    function check() {
      if (cached && now - cached.at < 300000) { if (cached.down) show(); return; }
      fetch('https://jplzvxmpbpjssyinozap.supabase.co/rest/v1/listings?select=id&limit=1', {
        headers: { apikey: 'sb_publishable_lUCkpzyw0kQCs9AWraNjzw_2CoT0JeF' }
      }).then(function (r) {
        var down = r.status === 402 || r.status === 503;
        try { sessionStorage.setItem(KEY, JSON.stringify({ at: Date.now(), down: down })); } catch (_) {}
        if (down) show();
      }).catch(function () {});
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', check); else check();
  } catch (_) {}
})();
