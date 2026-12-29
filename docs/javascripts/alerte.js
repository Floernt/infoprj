/**
 * Inscription à l'alerte « entreprises à reprendre » (docs/alerte-reprises.md).
 * - Les secteurs et provinces filtrés sur la liste arrivent dans l'adresse (#secteur=…&province=…) : seules les
 *   cases qui existent sont cochées, le reste est ignoré.
 * - Antirobot : ALTCHA, servi par le site, chargé sur cette page seulement. La preuve de travail est calculée à
 *   l'envoi, sans rien demander au visiteur.
 * - Envoi au relais, qui répond toujours de la même façon, que l'adresse soit déjà connue ou non.
 * Le bouton reste inactif sans ce script : l'adresse saisie ne doit jamais finir dans celle de la page.
 */
(function () {
  // En développement, un faux relais sur ce poste. Dépend de l'hôte seul : aucun lien ne peut détourner un envoi.
  var RELAIS = /^(localhost|127\.0\.0\.1)$/.test(location.hostname) ? "http://127.0.0.1:8791" : "https://alerte.infoprj.be";
  var ALTCHA = new URL("../assets/altcha/altcha.min.js", document.currentScript.src).href;
  var MAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
  var DELAI = 30000; // au-delà, la vérification (chargement d'ALTCHA compris) ou l'envoi est tenu pour échoué
  var ECHEC = "L'inscription n'a pas fonctionné. Réessayez dans un moment.";
  var script = null, chargement = null, echecs = 0;

  function charger() {
    if (window.customElements.get("altcha-widget")) return Promise.resolve();
    chargement = chargement || new Promise(function (oui, non) {
      var s = script = document.createElement("script");
      s.src = ALTCHA + (echecs ? "?essai=" + echecs : "");
      s.onload = oui;
      s.onerror = function () { if (s === script) oublier(); non(new Error("altcha")); };
      document.head.append(s);
    });
    return chargement;
  }
  // Chargement échoué ou resté en suspens : l'essai suivant repart d'une nouvelle balise, à une
  // adresse différente, sans quoi le navigateur le ferait attendre derrière la requête suspendue.
  function oublier() {
    if (script) script.remove();
    script = chargement = null;
    echecs++;
  }

  // Un composant neuf à chaque envoi : une preuve ne sert qu'une fois et expire.
  function prouver(form) {
    return new Promise(function (oui, non) {
      var w = null, fini = false, minuteur = setTimeout(function () {
        if (!w) oublier();
        finir();
      }, DELAI);
      function finir(preuve) {
        fini = true;
        clearTimeout(minuteur);
        if (w) w.remove();
        if (preuve) oui(preuve); else non(new Error("preuve"));
      }
      charger().then(function () {
        if (fini) return;
        w = document.createElement("altcha-widget");
        w.hidden = true;
        w.setAttribute("challengeurl", RELAIS + "/altcha");
        w.setAttribute("auto", "onload");
        w.addEventListener("statechange", function (ev) {
          if (ev.detail.state === "verified") finir(ev.detail.payload);
          else if (ev.detail.state === "error" || ev.detail.state === "expired") finir();
        });
        form.append(w);
      }).catch(function () { finir(); });
    });
  }

  document.addEventListener("submit", function (ev) {
    var form = ev.target.closest && ev.target.closest("[data-ifa-alerte]");
    if (!form) return;
    ev.preventDefault();
    var bouton = form.querySelector("button[type=submit]"), err = form.querySelector(".ifa-contact__erreur");
    if (bouton.getAttribute("aria-disabled") === "true") return;
    var f = new FormData(form), email = (f.get("email") || "").trim();

    function montrer(texte, champ) {
      var c = champ && form.querySelector("[name=" + champ + "]");
      err.textContent = texte;
      err.hidden = false;
      if (c) { c.setAttribute("aria-invalid", "true"); c.focus({ preventScroll: true }); }
      err.scrollIntoView({ block: "center" });
    }
    err.hidden = true;
    form.querySelectorAll("[aria-invalid]").forEach(function (c) { c.removeAttribute("aria-invalid"); });
    if (!MAIL.test(email)) return montrer("Indiquez une adresse électronique valide, pour recevoir l'alerte.", "email");
    if (!f.get("consentement")) return montrer("Cochez la case pour accepter de recevoir l'alerte.", "consentement");

    // aria-disabled et non disabled : le bouton garde le curseur du clavier.
    var libelle = bouton.textContent;
    bouton.setAttribute("aria-disabled", "true");
    bouton.textContent = "Envoi…";
    prouver(form).then(function (preuve) {
      var arret = new AbortController(), minuteur = setTimeout(function () { arret.abort(); }, DELAI);
      return fetch(RELAIS + "/demande", {
        method: "POST", headers: { "Content-Type": "application/json" }, signal: arret.signal,
        body: JSON.stringify({
          email: email, secteurs: f.getAll("secteur"), provinces: f.getAll("province"), consentement: true,
          website: f.get("website") || "", altcha: preuve
        })
      }).finally(function () { clearTimeout(minuteur); });
    }).then(function (r) {
      if (r.status === 400) return montrer("L'inscription a été refusée. Vérifiez votre adresse électronique, puis réessayez.", "email");
      if (r.status === 429) return montrer("Trop de demandes sont parties de votre connexion. Réessayez plus tard.");
      if (!r.ok) return montrer(ECHEC);
      var ok = form.querySelector(".ifa-contact__ok");
      form.querySelector(".ifa-rep-champs").hidden = true;
      ok.hidden = false;
      ok.focus({ preventScroll: true });
      ok.scrollIntoView({ block: "center" });
    }).catch(function () { montrer(ECHEC); }).then(function () {
      bouton.removeAttribute("aria-disabled");
      bouton.textContent = libelle;
    });
  });

  // À chaque page de la navigation instantanée ; sans effet ailleurs.
  function init() {
    var form = document.querySelector("[data-ifa-alerte]");
    if (!form) return;
    var choix = new URLSearchParams(location.hash.replace(/^#/, ""));
    ["secteur", "province"].forEach(function (groupe) {
      var valeurs = choix.getAll(groupe);
      form.querySelectorAll("[name=" + groupe + "]").forEach(function (c) { if (valeurs.indexOf(c.value) >= 0) c.checked = true; });
    });
    form.querySelector("button[type=submit]").disabled = false;
    charger().catch(function () { /* nouvel essai à l'envoi */ });
  }

  if (window.document$ && typeof window.document$.subscribe === "function") window.document$.subscribe(init);
  else if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
