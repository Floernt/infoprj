/* Mesure d'audience (Umami, sur notre serveur) : rien n'est chargé ni envoyé avant un « Accepter ».
   Le choix reste dans ce navigateur, six mois au plus ; il se modifie par le bouton du pied de page.
   « Do Not Track » et « Global Privacy Control » valent refus : la question n'est pas posée.
   Toute modification ici demande de revoir la section « Statistiques » de la page À propos.
   umami.js est la copie du script d'Umami 3.5.1 : à remplacer si /script.js change lors d'une mise à jour. */
(function () {
  var CLE = "ifa-audience", MOIS = 6;
  var script = new URL("umami.js", document.currentScript.src).href;
  var apropos = new URL("../a-propos/#statistiques", document.currentScript.src).href;
  var signal = navigator.doNotTrack === "1" || navigator.globalPrivacyControl === true;
  var bandeau = null, retour = null;
  var memoire = null; // choix de la page en cours, si le navigateur refuse le stockage

  function lire() {
    try {
      var c = JSON.parse(localStorage.getItem(CLE));
      if (!c) return memoire;
      var limite = new Date(c.date);
      limite.setMonth(limite.getMonth() + MOIS);
      return limite > new Date() && (c.choix === "oui" || c.choix === "non") ? c.choix : null;
    } catch (e) { return memoire; }
  }

  // D'une adresse, seuls partent le chemin et les paramètres de campagne (utm_*) ; de la page d'origine, aucun paramètre.
  function propre(adresse, utm) {
    if (!adresse) return "";
    try {
      var u = new URL(adresse, location.origin);
      var q = utm ? u.search.slice(1).split("&").filter(function (x) { return /^utm_(source|medium|campaign|content|term)=/.test(x); }).join("&") : "";
      return (u.origin === location.origin ? "" : u.origin) + u.pathname + (q ? "?" + q : "");
    } catch (e) { return ""; }
  }

  // Appelée par le script d'Umami avant chaque envoi : un retrait vaut aussitôt, y compris dans les autres onglets.
  // La recherche change l'adresse sans changer de page : une même adresse n'est pas comptée deux fois de suite.
  var derniere = null;
  window.ifaAudience = function (type, donnees) {
    if (lire() !== "oui") return null;
    var url = propre(donnees.url, true);
    if (type === "event" && !donnees.name) {
      if (url === derniere) return null;
      derniere = url;
    }
    return Object.assign({}, donnees, { url: url, referrer: propre(donnees.referrer, false) });
  };

  function charger() {
    if (document.getElementById("ifa-umami")) return;
    var s = document.createElement("script");
    s.id = "ifa-umami";
    s.async = true;
    s.src = script;
    s.dataset.websiteId = "ef5027ef-a4ea-4425-9c49-e516ffab3987";
    s.dataset.hostUrl = "https://audience.infoprj.be";
    s.dataset.domains = "infoprj.be"; // l'aperçu local n'est pas mesuré
    s.dataset.excludeHash = "true";
    s.dataset.beforeSend = "ifaAudience";
    document.head.appendChild(s);
  }

  function choisir(choix) {
    memoire = choix;
    try { localStorage.setItem(CLE, JSON.stringify({ choix: choix, date: new Date().toISOString() })); } catch (e) {}
    bandeau.hidden = true;
    if (retour && retour.isConnected) retour.focus();
    retour = null;
    if (choix === "oui") charger();
  }

  function montrer() {
    if (!bandeau) {
      bandeau = document.createElement("section");
      bandeau.className = "ifa-consent";
      bandeau.setAttribute("aria-label", "Mesure d'audience");
      bandeau.innerHTML = '<p>Acceptez-vous que nous mesurions l\'audience de ce site, sans cookie ni publicité ? Sans votre accord, rien n\'est mesuré. <a>En savoir plus</a></p>' +
        '<div class="ifa-consent__choix"><button type="button" data-choix="non">Refuser</button><button type="button" data-choix="oui">Accepter</button></div>';
      bandeau.querySelector("a").href = apropos;
      bandeau.addEventListener("click", function (ev) {
        var b = ev.target.closest("[data-choix]");
        if (b) choisir(b.dataset.choix);
      });
      document.body.appendChild(bandeau);
    }
    var actuel = lire();
    Array.prototype.forEach.call(bandeau.querySelectorAll("[data-choix]"), function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.choix === actuel));
    });
    bandeau.hidden = false;
  }

  // Délégation : le pied de page est remplacé à chaque navigation instantanée.
  document.addEventListener("click", function (ev) {
    var b = ev.target.closest && ev.target.closest("[data-ifa-audience]");
    if (!b) return;
    montrer();
    retour = b;
    bandeau.querySelector("button").focus();
  });
  // Choix fait dans un autre onglet.
  addEventListener("storage", function (ev) {
    if (ev.key !== CLE) return;
    var choix = lire();
    if (choix && bandeau) bandeau.hidden = true;
    if (choix === "oui") charger();
  });

  var choix = lire();
  if (choix === "oui") charger();
  else if (!choix && !signal) montrer();
})();
