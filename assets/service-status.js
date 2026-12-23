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

/* 23/12/2026 (Anthony) — bandeau « Bonnes fêtes de fin d'année », affiché jusqu'au 3 janvier 2027 inclus, refermable (mémorisé par visiteur). */
(function () {
  try {
    if (Date.now() > Date.parse('2027-01-04T00:00:00+01:00')) return;
    var K = 'abraca_fetes_2026_ferme';
    try { if (localStorage.getItem(K)) return; } catch (_) {}
    function show() {
      if (document.getElementById('abraca-fetes-banner')) return;
      var b = document.createElement('div');
      b.id = 'abraca-fetes-banner';
      b.setAttribute('role', 'note');
      b.style.cssText = 'position:relative;z-index:9998;background:linear-gradient(90deg,#2a0f3a,#4b1f63,#2a0f3a);color:#f6e2a8;' +
        'padding:10px 44px 10px 16px;font:600 14px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;text-align:center;border-bottom:1px solid #c9a24a';
      b.innerHTML = '✨🎄 Toute l’équipe Abracadeal vous souhaite de belles fêtes de fin d’année ! 🎄✨' +
        '<button type="button" aria-label="Fermer" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);background:none;border:0;color:#f6e2a8;font-size:20px;line-height:1;cursor:pointer;padding:4px 8px">×</button>';
      b.querySelector('button').onclick = function () { b.remove(); try { localStorage.setItem(K, '1'); } catch (_) {} };
      document.body.insertBefore(b, document.body.firstChild);
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', show); else show();
  } catch (_) {}
})();
