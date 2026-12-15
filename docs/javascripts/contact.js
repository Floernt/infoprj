/* Formulaire de contact d'infoprj.be : prépare un courriel à l'avocat dans la messagerie de l'internaute.
   Délégation d'évènements : marche aussi après une navigation instantanée. Bouton flottant : visible après un défilement,
   caché quand le formulaire est à l'écran. */
(function () {
  var MAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

  document.addEventListener("submit", function (ev) {
    var form = ev.target.closest && ev.target.closest("[data-ifa-contact]");
    if (!form) return;
    ev.preventDefault();
    var err = form.querySelector(".ifa-contact__erreur"), ok = form.querySelector(".ifa-contact__ok"), btn = form.querySelector("button[type=submit]");
    var f = new FormData(form);
    var d = {
      nom: (f.get("nom") || "").trim(), courriel: (f.get("courriel") || "").trim(), telephone: (f.get("telephone") || "").trim(),
      profil: f.get("profil") || "", message: (f.get("message") || "").trim(), site_web: f.get("site_web") || "",
      consentement: f.get("consentement") === "on", page: location.href, page_titre: document.title
    };
    function montrer(t) { err.textContent = t; err.hidden = false; }
    err.hidden = true;
    if (!d.nom) return montrer("Indiquez votre nom.");
    if (!MAIL.test(d.courriel)) return montrer("Indiquez une adresse électronique valide, pour que l'avocat puisse vous répondre.");
    if (d.message.length < 10) return montrer("Décrivez votre question en quelques mots.");
    if (!d.consentement) return montrer("Sans votre accord, le cabinet ne peut pas utiliser ces informations pour vous répondre.");
    // Pas de service d'envoi pour ce site : la messagerie de l'internaute s'ouvre avec le message prêt à partir.
    var lien = document.querySelector("[data-ifa-mail]");
    var adresse = lien ? atob(lien.dataset.u) + "@" + atob(lien.dataset.d) : atob("Zmxvcmlhbg==") + "@" + atob("YXZyb3kuYmU=");
    var corps = "Bonjour,\n\n" + d.message + "\n\n" + d.nom + (d.telephone ? " · " + d.telephone : "") + "\n" + d.courriel + (d.profil ? "\nProfil : " + d.profil : "") + "\n\n(Message écrit depuis " + location.href + ")";
    location.href = "mailto:" + adresse + "?subject=" + encodeURIComponent("Question via infoprj.be") + "&body=" + encodeURIComponent(corps);
    ok.innerHTML = "<strong>Votre messagerie s'ouvre.</strong> Votre message est prêt : il ne reste qu'à l'envoyer à Florian Ernotte.";
    ok.hidden = false;
  });

  function flottant() {
    var b = document.querySelector("[data-ifa-floatcta]"), s = document.getElementById("contact-cabinet");
    if (!b || !s) return;
    var r = s.getBoundingClientRect(), vu = r.top < window.innerHeight && r.bottom > 0;
    b.classList.toggle("is-on", window.scrollY > 500 && !vu);
  }
  window.addEventListener("scroll", flottant, { passive: true });
  window.addEventListener("resize", flottant);
  document.addEventListener("DOMContentLoaded", flottant);
})();

/* Courriel du cabinet décodé côté navigateur (anti-collecte) */
(function () {
  document.querySelectorAll("[data-ifa-mail]").forEach(function (a) {
    try { a.href = "mailto:" + atob(a.dataset.u) + "@" + atob(a.dataset.d); } catch (e) {}
  });
})();
