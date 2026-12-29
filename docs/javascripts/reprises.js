/**
 * Entreprises à reprendre (docs/reprises/, scripts/build_reprises.py).
 * - Temps restant : recalculé au jour belge du lecteur, sur la liste, les fiches et l'encart de la page Racheter.
 *   Une construction en retard n'affiche donc jamais « en cours » après l'échéance.
 * - Liste : recherche, filtres et tri construits à partir des attributs data-* des lignes ; l'état se lit et
 *   s'écrit dans l'adresse (#secteur=Commerce&tri=echeance).
 * Les données viennent de sources extérieures : elles ne passent que par textContent et setAttribute.
 * Sans JavaScript, la liste entière reste lisible, avec des durées datées du jour de construction.
 */
(function () {
  var JOUR = 864e5, CLE = "ifa-rep-liste";
  var MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];

  function utc(iso) { return Date.parse(iso + "T00:00:00Z"); }

  function dateFr(iso) {
    var p = iso.split("-").map(Number);
    return (p[2] === 1 ? "1er" : p[2]) + " " + MOIS[p[1] - 1] + " " + p[0];
  }

  // Jour en Belgique, au format AAAA-MM-JJ.
  function aujourdhui() {
    var p = {};
    new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Brussels", year: "numeric", month: "2-digit", day: "2-digit" })
      .formatToParts(new Date()).forEach(function (x) { p[x.type] = x.value; });
    return p.year + "-" + p.month + "-" + p.day;
  }

  // --- Temps restant --------------------------------------------------------

  function rafraichir(el, jour) {
    var d = el.dataset;
    if (!d.echeance) return;
    // Une horloge en retard ne ramène jamais un dossier en arrière.
    if (jour < d.jour) jour = d.jour;
    var j = Math.round((utc(d.echeance) - utc(jour)) / JOUR), echu = j < 0;
    // Date illisible : le texte et l'état écrits à la construction restent.
    if (isNaN(j)) return;
    var total = (utc(d.echeance) - utc(d.debut)) / JOUR;
    d.etat = echu ? "echeance_depassee" : "en_cours";
    d.jours = j;
    el.classList.toggle("ifa-rep-late", echu);
    el.classList.toggle("ifa-rep-soon", !echu && j <= 21);
    el.querySelector("b").textContent = echu ? "Échéance dépassée" : j ? "Encore " + j + " jour" + (j > 1 ? "s" : "") : "Dernier jour";
    el.querySelector("small").textContent = echu ? "depuis le " + dateFr(d.echeance) + ", à vérifier" : "sursis jusqu'au " + dateFr(d.echeance);
    var barre = el.querySelector(".ifa-rep-jauge i");
    if (barre && echu) barre.remove();
    else if (barre) barre.style.width = (total > 0 ? Math.max(4, Math.min(100, 100 * j / total)) : 100) + "%";
  }

  function frise(el, jour) {
    var d = el.dataset, axe = el.querySelector(".ifa-rep-axe i"), auj = el.querySelector(".ifa-rep-auj");
    if (!axe || !auj) return;
    if (isNaN(utc(d.debut)) || isNaN(utc(d.echeance))) return;
    var pos = Math.max(0, Math.min(100, 100 * (utc(jour) - utc(d.debut)) / (utc(d.echeance) - utc(d.debut))));
    axe.style.width = auj.style.left = pos + "%";
    el.classList.toggle("ifa-rep-frise--g", pos < 15);
    el.classList.toggle("ifa-rep-frise--d", pos > 85);
  }

  // Liens vers l'inscription à l'alerte : les secteurs et provinces filtrés y arrivent cochés.
  function versAlerte(filtres) {
    var p = new URLSearchParams(filtres.replace(/^#/, "")), choix = new URLSearchParams();
    ["secteur", "province"].forEach(function (g) { p.getAll(g).forEach(function (v) { choix.append(g, v); }); });
    document.querySelectorAll("a[data-rep-alerte]").forEach(function (a) { a.hash = choix.toString(); });
  }

  // --- Fiche ----------------------------------------------------------------

  function fiche(racine) {
    var reste = racine.querySelector(".ifa-rep-cote > .ifa-rep-reste");
    var echue = racine.querySelector("[data-rep-echue]");
    if (reste && echue) echue.hidden = reste.dataset.etat !== "echeance_depassee";
    var retour = document.querySelector("[data-rep-retour]");
    try {
      var filtres = sessionStorage.getItem(CLE);
      if (retour && filtres) retour.setAttribute("href", "../" + filtres);
      if (filtres) versAlerte(filtres);
    } catch (e) { /* stockage refusé : retour à la liste sans filtres */ }
    var imprimer = racine.querySelector("[data-rep-imprimer]");
    if (imprimer) imprimer.addEventListener("click", function () { window.print(); });
    // Liens vers le formulaire : la navigation instantanée rechargerait la page et effacerait la saisie.
    // Elle récrit aussi les href en adresses complètes, d'où la sélection par a.hash.
    var section = document.getElementById("contact-cabinet"), message = section && section.querySelector("[name=message]");
    if (!message) return;
    section.tabIndex = -1;
    document.querySelectorAll(".ifa-rep-fiche a, .ifa-rep-barre a").forEach(function (a) {
      if (a.hash !== "#contact-cabinet") return;
      a.addEventListener("click", function (ev) {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
        ev.preventDefault();
        ev.stopPropagation();
        var erreur = a.dataset.repMessage;
        if (erreur) {
          message.value = erreur + " ";
          section.querySelectorAll("[name=aide]").forEach(function (c) { c.checked = false; });
        }
        section.scrollIntoView();
        (erreur ? message : section).focus({ preventScroll: true });
      });
    });
  }

  // --- Liste ----------------------------------------------------------------

  var INCONNU = "inconnu", NC = "Non communiqué";
  var TAILLES = { petite: ["Moins de 10", function (v) { return v < 10; }], moyenne: ["De 10 à 49", function (v) { return v >= 10 && v < 50; }], grande: ["50 et plus", function (v) { return v >= 50; }] };
  var BILANS = { petit: ["Moins de 1 M€", function (v) { return v < 1e6; }], moyen: ["De 1 à 5 M€", function (v) { return v >= 1e6 && v <= 5e6; }], grand: ["Plus de 5 M€", function (v) { return v > 5e6; }] };
  var ETATS = { cours: "En cours", verifier: "Échéance dépassée ou à vérifier", clos: "Vente autorisée ou procédure terminée" };
  var TRANCHE_ETAT = { en_cours: "cours", echeance_depassee: "verifier", echeance_inconnue: "verifier", vente_autorisee: "clos", terminee: "clos" };
  var TRIS = { recent: "Plus récents", echeance: "Échéance la plus proche", taille: "Plus de travailleurs", bilan: "Plus grand bilan" };
  var GROUPES = ["secteur", "division", "province", "taille", "bilan", "etat"];

  function norm(s) { return (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase(); }
  function el(balise, classe, texte) {
    var e = document.createElement(balise);
    if (classe) e.className = classe;
    if (texte !== undefined) e.textContent = texte;
    return e;
  }
  function tranche(table, valeur) {
    if (valeur === null) return INCONNU;
    return Object.keys(table).filter(function (k) { return table[k][1](valeur); })[0];
  }
  function nombre(v) { return v === undefined || v === "" ? null : Number(v); }

  function liste(racine, jour) {
    var ul = racine.querySelector(".ifa-rep-rows");
    if (racine.dataset.pret || !ul) return;
    racine.dataset.pret = "1";

    var dossiers = Array.prototype.map.call(ul.children, function (li, i) {
      var d = li.dataset, reste = li.querySelector(".ifa-rep-reste").dataset;
      var etp = nombre(d.etp), bilan = nombre(d.bilan), neuf = li.querySelector(".ifa-rep-neuf");
      var age = (utc(jour) - utc(d.publie)) / JOUR;
      if (neuf && (reste.etat !== "en_cours" || age > 7)) neuf.remove();
      return {
        li: li, rang: i, texte: norm(d.texte), publie: d.publie, etp: etp, valeurBilan: bilan, libelle: d.libelle,
        jours: reste.etat === "en_cours" && reste.jours ? Number(reste.jours) : null,
        secteur: d.secteur || INCONNU, division: d.division || "", province: d.province || INCONNU,
        taille: tranche(TAILLES, etp), bilan: tranche(BILANS, bilan), etat: TRANCHE_ETAT[reste.etat]
      };
    });

    function vierge() {
      var f = { q: "", tri: "recent" };
      GROUPES.forEach(function (g) { f[g] = []; });
      f.etat = ["cours"];
      return f;
    }
    var F = vierge();

    // Options présentes dans les données, l'inconnu en dernier.
    function valeurs(groupe) {
      var vues = {};
      dossiers.forEach(function (d) { vues[d[groupe]] = true; });
      return Object.keys(vues).sort(function (a, b) { return (a === INCONNU) - (b === INCONNU) || a.localeCompare(b, "fr"); })
        .map(function (v) { return [v, v === INCONNU ? NC : v]; });
    }
    function divisions(secteur) {
      var vues = {};
      dossiers.forEach(function (d) { if (d.secteur === secteur && d.division) vues[d.division] = d.libelle; });
      return Object.keys(vues).sort().map(function (c) { return [c, vues[c] + " (NACE " + c + ")"]; });
    }
    function tranches(table, groupe) {
      var o = Object.keys(table).map(function (k) { return [k, table[k][0]]; });
      return dossiers.some(function (d) { return d[groupe] === INCONNU; }) ? o.concat([[INCONNU, NC]]) : o;
    }
    var OPTIONS = {
      secteur: valeurs("secteur"), province: valeurs("province"), taille: tranches(TAILLES, "taille"), bilan: tranches(BILANS, "bilan"),
      etat: Object.keys(ETATS).map(function (k) { return [k, ETATS[k]]; }), division: []
    };
    OPTIONS.secteur.forEach(function (o) { OPTIONS.division = OPTIONS.division.concat(divisions(o[0])); });

    // --- Adresse
    function lire() {
      var brut = location.hash.replace(/^#/, "");
      if (brut.indexOf("=") < 0) return;
      var p = new URLSearchParams(brut);
      F = vierge();
      F.q = p.get("q") || "";
      if (Object.prototype.hasOwnProperty.call(TRIS, p.get("tri")) && utile(p.get("tri"))) F.tri = p.get("tri");
      GROUPES.forEach(function (g) {
        if (!p.has(g)) return;
        F[g] = p.getAll(g).filter(function (v) { return OPTIONS[g].some(function (o) { return o[0] === v; }); });
      });
    }
    function parDefaut() { return F.etat.length === 1 && F.etat[0] === "cours"; }
    function ecrire() {
      var p = new URLSearchParams();
      if (F.q.trim()) p.set("q", F.q.trim());
      GROUPES.forEach(function (g) {
        if (g === "etat" && parDefaut()) return;
        F[g].forEach(function (v) { p.append(g, v); });
        if (g === "etat" && !F.etat.length) p.set("etat", "tous");
      });
      if (F.tri !== "recent") p.set("tri", F.tri);
      var filtres = p.toString() ? "#" + p.toString() : "";
      history.replaceState(history.state, "", location.pathname + location.search + filtres);
      versAlerte(filtres);
      try { sessionStorage.setItem(CLE, filtres); } catch (e) { /* stockage refusé */ }
    }

    // --- Sélection
    function retenu(d, sauf) {
      var mots = norm(F.q).split(/\s+/).filter(Boolean);
      return mots.every(function (m) { return d.texte.indexOf(m) >= 0; }) && GROUPES.every(function (g) {
        if (g === sauf || (g === "division" && sauf === "secteur") || !F[g].length) return true;
        if (g !== "division") return F[g].indexOf(d[g]) >= 0;
        // Une division ne restreint que son propre secteur.
        var choisies = divisions(d.secteur).filter(function (o) { return F.division.indexOf(o[0]) >= 0; });
        return !choisies.length || F.division.indexOf(d.division) >= 0;
      });
    }
    // Valeurs inconnues toujours en fin de tri ; à égalité, l'ordre de la page.
    function comparer(cle, sens) {
      return function (a, b) {
        return (a[cle] === null) - (b[cle] === null) || (a[cle] === null ? 0 : sens * (a[cle] - b[cle])) || a.rang - b.rang;
      };
    }
    var ORDRES = {
      recent: function (a, b) { return a.publie < b.publie ? 1 : a.publie > b.publie ? -1 : a.rang - b.rang; },
      echeance: comparer("jours", 1), taille: comparer("etp", -1), bilan: comparer("valeurBilan", -1)
    };

    // Sans aucun compte annuel, ni filtre ni tri sur la taille ou le bilan.
    function utile(groupe) {
      return (groupe !== "taille" && groupe !== "bilan") || dossiers.some(function (d) { return d[groupe] !== INCONNU; });
    }

    // --- Interface
    var cote = el("div", "ifa-rep-filtres");
    cote.setAttribute("role", "search");
    cote.setAttribute("aria-label", "Filtrer les dossiers");
    var recherche = el("input", "ifa-rep-search");
    recherche.type = "search";
    recherche.placeholder = "Nom, activité, commune";
    recherche.setAttribute("aria-label", "Rechercher un dossier");
    recherche.setAttribute("autocomplete", "off");
    var ouvre = el("button", "ifa-rep-btn ifa-rep-btn--line ifa-rep-ouvre", "Filtrer");
    ouvre.type = "button";
    ouvre.setAttribute("aria-expanded", "false");
    ouvre.setAttribute("aria-controls", "ifa-rep-panneau");
    var panneau = el("div", "ifa-rep-panneau");
    panneau.id = "ifa-rep-panneau";
    cote.append(recherche, ouvre, panneau);

    var cases = [];
    function option(groupe, o, parent) {
      var l = el("label", "ifa-rep-opt" + (parent ? " ifa-rep-opt--sub" : "")), c = el("input"), n = el("span", "ifa-rep-n");
      c.type = "checkbox"; c.name = "ifa-rep-" + groupe; c.value = o[0];
      l.append(c, el("span", "", o[1]), n);
      c.addEventListener("change", function () { basculer(groupe, o[0], c.checked); });
      cases.push({ groupe: groupe, valeur: o[0], parent: parent, label: l, case: c, n: n });
      return l;
    }
    [["secteur", "Secteur"], ["province", "Province"], ["taille", "Travailleurs (équivalents temps plein)"], ["bilan", "Total du bilan"], ["etat", "État du dossier"]].forEach(function (g) {
      if (!utile(g[0])) return;
      var f = el("fieldset"), corps = el("div");
      f.append(el("legend", "", g[1]), corps);
      OPTIONS[g[0]].forEach(function (o) {
        corps.append(option(g[0], o));
        if (g[0] === "secteur") divisions(o[0]).forEach(function (s) { corps.append(option("division", s, o[0])); });
      });
      panneau.append(f);
    });

    var outils = el("div", "ifa-rep-outilsliste"), compte = el("strong"), tri = el("select"), libelleTri = el("label", "", "Trier par ");
    compte.setAttribute("role", "status");
    Object.keys(TRIS).filter(utile).forEach(function (k) { var o = el("option", "", TRIS[k]); o.value = k; tri.append(o); });
    libelleTri.append(tri);
    outils.append(compte, libelleTri);
    var puces = el("div", "ifa-rep-puces"), vide = el("div", "ifa-rep-vide"), cols = racine.querySelector(".ifa-rep-cols");
    vide.append(el("h2", "", "Aucun dossier ne correspond"), el("p", "", "Retirez un filtre ou changez votre recherche."));
    var tout = el("button", "ifa-rep-btn", "Réinitialiser les filtres");
    tout.type = "button";
    tout.addEventListener("click", reinitialiser);
    vide.append(tout);
    var corps = el("div");
    corps.append(outils, puces, cols, ul, vide);
    racine.append(cote, corps);
    racine.classList.add("is-pret");

    function basculer(groupe, valeur, actif) {
      F[groupe] = F[groupe].filter(function (v) { return v !== valeur; });
      if (actif) F[groupe].push(valeur);
      // Un secteur retiré emporte ses divisions.
      if (groupe === "secteur" && !actif) divisions(valeur).forEach(function (s) { basculer("division", s[0], false); });
      afficher(true);
    }
    function reinitialiser() {
      var t = F.tri;
      F = vierge(); F.tri = t;
      afficher(true);
      recherche.focus();
    }
    function nomPuce(groupe, valeur) {
      if (groupe === "division") return "NACE " + valeur;
      var nom = OPTIONS[groupe].filter(function (o) { return o[0] === valeur; })[0][1];
      if (valeur === INCONNU) return { secteur: "Secteur", province: "Province", taille: "Travailleurs", bilan: "Bilan" }[groupe] + " : non communiqué";
      return groupe === "taille" ? nom + " travailleurs" : groupe === "bilan" ? "Bilan : " + nom.charAt(0).toLowerCase() + nom.slice(1) : nom;
    }
    function puce(texte, aria, retirer) {
      var b = el("button", "ifa-rep-puce", texte + " "), x = el("span", "", "×");
      b.type = "button";
      b.setAttribute("aria-label", aria);
      x.setAttribute("aria-hidden", "true");
      b.append(x);
      b.addEventListener("click", function () { retirer(); recherche.focus(); });
      return b;
    }

    function afficher(memoriser) {
      if (recherche.value !== F.q) recherche.value = F.q;
      tri.value = F.tri;
      cases.forEach(function (c) {
        var n = dossiers.filter(function (d) { return d[c.groupe] === c.valeur && retenu(d, c.parent ? "secteur" : c.groupe); }).length;
        c.case.checked = F[c.groupe].indexOf(c.valeur) >= 0;
        c.n.textContent = n;
        c.n.setAttribute("aria-label", n + (n > 1 ? " dossiers" : " dossier"));
        c.label.classList.toggle("ifa-rep-opt--zero", !n);
        if (c.parent) c.label.hidden = F.secteur.indexOf(c.parent) < 0;
      });

      var visibles = dossiers.filter(function (d) { return retenu(d); }).sort(ORDRES[F.tri]);
      dossiers.forEach(function (d) { d.li.hidden = visibles.indexOf(d) < 0; });
      visibles.forEach(function (d) { ul.append(d.li); });
      compte.textContent = visibles.length + (visibles.length > 1 ? " dossiers" : " dossier");
      cols.hidden = ul.hidden = !visibles.length;
      vide.hidden = !!visibles.length;

      puces.textContent = "";
      if (F.q.trim()) puces.append(puce("« " + F.q.trim() + " »", "Effacer la recherche", function () { F.q = ""; afficher(true); }));
      GROUPES.forEach(function (g) {
        F[g].forEach(function (v) {
          var nom = nomPuce(g, v);
          puces.append(puce(nom, "Retirer le filtre " + nom, function () { basculer(g, v, false); }));
        });
      });
      var actifs = puces.children.length - (parDefaut() ? 1 : 0);
      if (actifs || !F.etat.length) {
        var r = el("button", "ifa-rep-lien", "Réinitialiser");
        r.type = "button";
        r.addEventListener("click", reinitialiser);
        puces.append(r);
      }
      ouvre.textContent = actifs ? "Filtrer (" + actifs + " actif" + (actifs > 1 ? "s" : "") + ")" : "Filtrer";
      if (memoriser) ecrire();
    }

    recherche.addEventListener("input", function () { F.q = recherche.value; afficher(true); });
    tri.addEventListener("change", function () { F.tri = tri.value; afficher(true); });
    ouvre.addEventListener("click", function () {
      ouvre.setAttribute("aria-expanded", String(panneau.classList.toggle("is-on")));
    });
    lire();
    afficher(true);
  }

  function init() {
    var jour = aujourdhui();
    document.querySelectorAll(".ifa-rep-reste").forEach(function (e) { rafraichir(e, jour); });
    document.querySelectorAll(".ifa-rep-frise").forEach(function (e) { frise(e, jour); });
    var f = document.querySelector(".ifa-rep-fiche"), l = document.querySelector("[data-rep-liste]");
    if (f) fiche(f);
    if (l) liste(l, jour);
  }

  if (window.document$ && typeof window.document$.subscribe === "function") {
    window.document$.subscribe(init);
  } else if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
