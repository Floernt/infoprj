# CLAUDE.md — infoprj

Notes de contexte pour Claude. À mettre à jour quand le projet évolue.

## Projet

Site documentaire **La réorganisation judiciaire en Belgique** (infoprj.be), site frère d'[infofaillite.be](https://infofaillite.be/), basé sur le Livre XX du Code de droit économique tel que réformé au 1er septembre 2023. Public visé : dirigeants d'entreprises en difficulté, créanciers, professionnels du chiffre (experts-comptables, réviseurs).

- Stack : **Zensical** (statique, dérivé de MkDocs Material). Config dans [zensical.toml](zensical.toml).
- Sources Markdown : [docs/](docs/).
- Dépendances Python : [requirements.txt](requirements.txt), venv local dans `.venv/`.
- **Branches** (méthode identique à infofaillite) : `main` est la branche **publiée**, déployée automatiquement par GitHub Actions ([deploy.yml](.github/workflows/deploy.yml)) sur GitHub Pages à chaque push. **On travaille en local sur `gh-pages`**, on pousse `gh-pages` sur GitHub, puis Florian publie par une pull request `gh-pages` → `main`. Ne jamais commiter ni pousser directement sur `main`. Dépôt : `Floernt/infoprj`. Domaine : [docs/CNAME](docs/CNAME).
- L'architecture technique est reprise d'infofaillite (préfixe CSS `ifa-` conservé à dessein, pour pouvoir porter les améliorations d'un site à l'autre). La copie de travail d'infofaillite est un projet distinct, à côté de celui-ci (`C:\Users\FlorianErnotteavroya\infofaillite`) : ne pas la modifier depuis ce projet.

## Dossiers hors publication (ignorés par Git)

- `Ressources InfoPrj/` : supports de formation, présentations et textes de tiers servant de matière première. Ne jamais les commiter (droits d'auteur de tiers).
- `sources/brouillons/` : les cinq brouillons initiaux de Florian, redistribués dans les pages du site.

## Arborescence éditoriale

- [docs/README.md](docs/README.md) — accueil (`template: home.html`), entrée par profil.
- [docs/dirigeants/](docs/dirigeants/) — parcours du dirigeant : signaux d'alarme, choix de la voie, chambre des entreprises en difficulté, préparation, plan, après l'homologation, responsabilité, échec.
- [docs/creanciers/](docs/creanciers/) — parcours du créancier : débiteur en PRJ, créanciers sursitaires, vote, levée du sursis, initiative, classes, signaux.
- [docs/chiffre/](docs/chiffre/) — parcours du professionnel du chiffre : alerte XX.23 §3, continuité et procédure d'alarme du CSA, chambre, valorisation, plan d'affaires, comptabilité et fiscalité des abandons, check-list.
- [docs/comprendre/](docs/comprendre/) — règles de fond : définition, boîte à outils, réforme 2023, PRJ publique, sursis, PRJ privée, accords, grandes entreprises et classes, meilleur intérêt et cram-down, transfert et autres issues, acteurs.
- [docs/guides/](docs/guides/) — guides pas à pas : une procédure déroulée dans l'ordre où le lecteur la vit (premier guide : la PRJ privée en six étapes). Chaque nouveau guide entre dans le `nav` de la rubrique Guides et dans la grille de [docs/guides/README.md](docs/guides/README.md). **Un guide par mois, publication programmée** : clé `date: 'AAAA-MM-JJ'` obligatoire ; avant sa date, le build du matin le retire avec sa ligne de `nav` et ses tuiles ([scripts/build_guides.py](scripts/build_guides.py) `--drop-future`, spec dans [superpowers/specs/2026-11-12-guides-programmes.md](superpowers/specs/2026-11-12-guides-programmes.md)). Un guide programmé ne peut être visé que par une tuile `{ .ifa-subtile }` ou par un guide plus tardif : `python scripts/build_guides.py --check` le vérifie. Pas de références légales dans le corps des guides.
- [docs/faq/README.md](docs/faq/README.md) — FAQ unique, **hors menu** (accueil, pied de page, recherche) : blocs `<details class="ifa-faq" id="…" data-profils="dirigeant creancier chiffre" markdown>` sous des H2 de thème à ancre explicite ; filtres dans [docs/javascripts/faq.js](docs/javascripts/faq.js). JSON-LD `FAQPage` généré par [scripts/build_faq.py](scripts/build_faq.py).
- Front matter `public: [dirigeant, creancier, chiffre]` : affiché dans le bandeau (« Cette page concerne »), libellés dans [overrides/main.html](overrides/main.html).
- Pages hors menu (pied de page) : [glossaire](docs/glossaire.md), [délais](docs/delais.md), [chiffres](docs/chiffres.md), [ressources](docs/ressources.md), [à propos](docs/a-propos.md), [contact](docs/contact.md).
- [docs/actualites/](docs/actualites/) — notes d'actualité, une par fichier `AAAA-MM-JJ-slug.md`. `README.md` et `themes.md` générés entre marqueurs.
- [data/themes.yml](data/themes.yml) — taxonomie des thèmes et rattachement aux pages du guide (non publiée).
- [docs/stylesheets/extra.css](docs/stylesheets/extra.css) — identité visuelle : palette « Fresh Greens » Hunter Green `#386641` (structure), Blushed Brick `#bc4749` (accent), Sage `#6a994e` (liens, assombri `#4a7232` pour le texte), Yellow Green `#a7c957` (touches, jamais du texte), Champagne Mist `#f2e8cf` (fonds doux) ; police Albert Sans, **auto-hébergée** ([docs/assets/fonts/](docs/assets/fonts/), bloc `fonts` d'[overrides/main.html](overrides/main.html)) : ne pas réactiver Google Fonts. Variantes de tuiles : `ifa-tile--brick`, `--sage`, `--hunter`, `--lime`.
- [logo/](logo/) — logo info·prj généré par [logo/make_logo.py](logo/make_logo.py) (voir [logo/README.md](logo/README.md)).
- Statistiques : Clicky, site `101514196` (distinct d'infofaillite), **sans cookie** (`clicky_custom.cookies_disable`) dans [docs/javascripts/clicky.js](docs/javascripts/clicky.js) ; mention dans [docs/a-propos.md](docs/a-propos.md#statistiques). Pas de Google Analytics : il imposerait un bandeau de consentement. Search Console : propriété « Domaine » vérifiée par DNS TXT ; sitemap déclaré dans [docs/robots.txt](docs/robots.txt).

## Navigation

- Le menu est **explicite** : `nav` dans [zensical.toml](zensical.toml), six rubriques (Je dirige l'entreprise, Je suis créancier, Professionnel du chiffre, Comprendre la PRJ, Guides, Actualités). L'en-tête maison ([overrides/partials/header.html](overrides/partials/header.html)) n'a pas de sous-menus et ne tient pas plus de six libellés de cette longueur sur un écran de portable.
- **Toute nouvelle page de fond doit être ajoutée au `nav`**. [tests/test_nav.py](tests/test_nav.py) échoue sinon. Exceptions : l'accueil, la FAQ, les pages du pied de page et les notes d'actualité.
- Le **sitemap est statique**, généré par [scripts/build_sitemap.py](scripts/build_sitemap.py) dans [overrides/sitemap.xml](overrides/sitemap.xml), régénéré par `inject_git_dates.py`. Les pages `draft: true` en sont exclues.
- **`llms.txt` est généré** par [scripts/build_llms.py](scripts/build_llms.py) dans [overrides/llms.txt](overrides/llms.txt) (format llmstxt.org) : partie fixe dans [data/llms-intro.md](data/llms-intro.md), puis une section par rubrique du `nav` (libellé du menu + `description` du front matter), FAQ, pages du pied de page, notes d'actualité publiées. Régénéré par `inject_git_dates.py` et au déploiement ; ne pas l'éditer à la main, soigner plutôt la `description` des pages.
- Les pages d'entrée de rubrique ouvrent sur une grille `ifa-subtiles` : la tenir à jour quand une page est ajoutée.

## Dépôt : matière première des actualités

[depot/](depot/) reçoit les documents que Florian dépose pour une future note (mode d'emploi : [depot/README.md](depot/README.md)). Contenu ignoré par Git, seul le README est versionné. Un fichier à la racine de `depot/` est à traiter ; `depot/traite/AAAA-MM-JJ-slug/` contient les sources déjà exploitées, rangées sous le nom de la note produite.

Quand Florian demande de « traiter le dépôt » :

1. **Inventaire** des fichiers à la racine de `depot/` (hors `README.md` et `traite/`), avec les éventuelles consignes déposées à côté.
2. **Lecture** de chaque source (PDF : `pdftotext -layout -enc UTF-8 fichier.pdf -`) ; identifier le type de note (jurisprudence, législation, pratique).
3. **Croisement avec l'existant** : grep dans `docs/` sur la juridiction, la date, le numéro de rôle, les parties, les articles. Chercher une suite de procédure (appel, cassation d'une décision déjà commentée) ou une contradiction avec une page ou une note publiée. Une contradiction appelle une correction des pages concernées (avertissement « Mise à jour » sur une note publiée, réécriture des passages de fond), à signaler à Florian.
4. **Date** : par défaut le prochain jeudi libre du calendrier des notes. Proposer de sortir de ce rythme si la note corrige un contenu déjà en ligne.
5. **Sources** : règle des sources secondaires anonymes (voir Conventions éditoriales) ; références légales vérifiées dans Justel ; ce qui reste incertain va dans [superpowers/points-a-verifier.md](superpowers/points-a-verifier.md).
6. **Publication** : procédure ci-dessous (new_actualite, rédaction, build_actualites, commits, inject_git_dates).
7. **Rangement** : déplacer la source dans `depot/traite/<nom de la note sans .md>/` ; entrée dans [LOG.md](LOG.md).

## Actualités : publier une note

Procédure identique à infofaillite :

1. `python scripts/new_actualite.py "Titre" --type jurisprudence|doctrine|legislation|pratique --themes slug1,slug2 [--date AAAA-MM-JJ]` ; slugs dans [data/themes.yml](data/themes.yml).
2. Rédiger la note ; remplir ou supprimer les champs vides du front matter.
3. `python scripts/build_actualites.py` (`--check` pour vérifier sans écrire).
4. Commit éditorial, puis `inject_git_dates.py` et commit `lastmod`.

Règles : ne jamais éditer à la main le contenu entre `<!-- actualites:auto:start -->` et `<!-- actualites:auto:end -->` ; dates du front matter toujours entre guillemets, aucune valeur vide ; une note datée dans le futur n'apparaît nulle part avant sa date (le workflow reconstruit le site chaque matin à 05:00 UTC avec `--drop-future`).

## Entreprises à reprendre (service automatique)

Liste hebdomadaire des sociétés en transfert sous autorité de justice, sans relecture (décision de Florian). Spec et plan : `superpowers/specs/2026-12-28-entreprises-a-reprendre.md`, `superpowers/plans/2026-12-28-entreprises-a-reprendre-lot-2.md`.

- **Chaîne** : [reprises.yml](.github/workflows/reprises.yml) (samedi, 14:00 UTC) lance [scripts/maj_reprises.py](scripts/maj_reprises.py), qui lit les PDF du Moniteur, puis les comptes de la BNB, la Banque-Carrefour (BCE) et le web, et écrit un JSON par société dans la branche `donnees-reprises` (un seul commit, sans historique). [deploy.yml](.github/workflows/deploy.yml) la lit à chaque construction ; [scripts/build_reprises.py](scripts/build_reprises.py) en tire la liste, les fiches et l'encart de la page Racheter.
- **Recherche web** : tâche planifiée cloud (samedi soir, abonnement Claude, pas de clé API), qui suit [scripts/recherches_reprises.py](scripts/recherches_reprises.py) : `a-faire`, `ouvrir`, `controler`, `enregistrer`, `publier`. Elle écrit dans la branche `recherches-reprises` (un seul commit, sans historique), que `build_reprises.py` joint aux dossiers après un nouveau contrôle (`web.relire`). Une phrase n’est gardée que si elle apprend un fait précis que l’avis ne dit pas ; les sites écartés sont dans `web.EXCLUS`. **Rattachement** : la page doit porter le numéro d’entreprise, ou à la fois le nom complet, la commune et la rue avec son numéro ; sur le site de la société, une autre page ouverte (contact, mentions légales) peut l’établir. Une société cherchée ne l’est plus ensuite, sauf si les règles changent (augmenter `web.REGLES`). Sans résultat, la fiche dit « non communiquées ». `ANTHROPIC_API_KEY` reste une voie de secours, inutilisée.
- **Accès au Moniteur** : essais du 28/12/2026, irréguliers depuis GitHub (deux lectures réussies sur cinq essais, connexion coupée pour les autres), coupé au seul essai depuis le cloud Claude, normal depuis un poste ordinaire. Une semaine refusée n'est pas perdue : la lecture reprend au premier jour non lu.
- **BCE** : service web gratuit « Public Search » (3 000 requêtes par jour), secrets `BCE_UTILISATEUR` et `BCE_MOT_DE_PASSE` ; sans eux, l'étape est sautée. [scripts/reprises/bce.py](scripts/reprises/bce.py) ne garde que les activités, noms commerciaux, date de création, établissements et site web, **jamais** les dirigeants, courriels ou téléphones. Un nom différent de celui de l'avis : rien n'est repris. Les conditions d'utilisation imposent d'afficher la source et la date de situation.
- **Adresse du praticien** : lue dans l'avis, juste après son nom ; jamais celle du juge délégué, ni d'un praticien « domicilié ». Coupée en fin de ligne, elle peut perdre un trait d'union : elle n'est gardée que si une autre adresse du même avis confirme son domaine. Encodée dans la page, `contact.js` en fait un lien.
- **Liens de la fiche** : numéro d'entreprise vers BCE Public Search ; « Comptes annuels » vers la Centrale des bilans (`FICHE_BNB` dans `pages.py`), à revoir quand les chiffres seront repris.
- **Modules** : [scripts/reprises/](scripts/reprises/) (`avis` lecture des avis, `dossiers` statuts, `moniteur`, `bnb`, `bce`, `web`, `recap`, `pages`).
- **Ne jamais éditer ni commiter** les fiches produites dans `docs/reprises/`, ni le contenu entre marqueurs `reprises:auto`.
- **Alerte par courriel** : `build_reprises.py` écrit `docs/reprises/alerte.json` (dossiers en cours), que lit un relais hors de ce dépôt, `https://alerte.infoprj.be`. Inscription : [docs/alerte-reprises.md](docs/alerte-reprises.md), hors menu, et [docs/javascripts/alerte.js](docs/javascripts/alerte.js) ; servi en local, le script vise un relais au port 8791. Le vrai relais n'admet en développement que l'origine `http://localhost:8000` (`ALLOW_DEV_ORIGIN=1`, `PORT=8791`) : ouvrir l'aperçu à cette adresse, pas à `127.0.0.1`. Les cases doivent rester identiques à `SECTEURS`, à `PROVINCES` et aux listes du relais (`src/criteres.mjs`). Changer le texte du consentement impose une nouvelle version du texte dans le relais. Vie privée : section « Alerte par courriel » d'[À propos](docs/a-propos.md). [alerte-etat.yml](.github/workflows/alerte-etat.yml) interroge `https://alerte.infoprj.be/etat` les lundis et mardis à 12:00 UTC : si aucune de ses quatre machines n'obtient de réponse 200, il échoue et GitHub envoie un courriel (certaines machines de GitHub n'atteignent pas le serveur). Ordre de publication : `alerte.json` d'abord, la page d'inscription seulement quand le relais répond.
- **Règle de lecture** : au moindre doute, un avis devient un « écart » signalé dans le récapitulatif, jamais une fiche. Une rédaction nouvelle s'ajoute à `avis.py` avec un cas d'essai tiré du vrai texte, adresses électroniques remplacées et particuliers retirés.
- **Faillite rapportée** : un retrait n'annule que la faillite dont il cite la date ; une société peut être déclarée deux fois en faillite et une seule être rapportée. Les autres rédactions (arrêts) sont signalées pour les dossiers suivis.
- **Codes de sortie** de `maj_reprises.py` : 0 fait ; 1 erreur inattendue ; 2 rien d'écrit ; 3 écrit, mais une intervention est nécessaire.
- **Retirer une société** : ajouter son numéro au secret `REPRISES_EXCLUSIONS`, lancer `reprises.yml` à la main, puis `deploy.yml`. Le numéro ne s'écrit nulle part ailleurs.
- **Numéro du Moniteur illisible** : la lecture s'arrête au même jour chaque semaine (récapitulatif, « à relire »). Relancer `reprises.yml` avec `passer: AAAA-MM-JJ` (`--passer`), puis lire ce numéro à la main.
- **Aperçu local** : `build_reprises.py` écrit des noms de sociétés dans des pages versionnées. Lancer `python scripts/build_reprises.py --vider` avant tout commit. `build_sitemap.py` n'inclut les fiches qu'avec `--reprises`, réservé à `deploy.yml`.
- **Dépôt public** : ni nom de société, ni numéro exclu, ni clé dans les journaux. Les sociétés à exclure sont dans le secret `REPRISES_EXCLUSIONS`.
- L'en-tête du Moniteur change d'ordre selon l'année (français d'abord en 2025, néerlandais en 2026) : les deux sont lus.

## Styles et scripts numérotés

Au déploiement, [scripts/versionner.py](scripts/versionner.py) ajoute à chaque feuille de style et script du site une version tirée de son contenu (`extra.css?v=…`), pour qu'un visiteur ne garde pas l'ancien style en cache. Rien à faire à la main.

## Conventions éditoriales

- **Langue** : français de Belgique, clair et accessible ; ligne éditoriale dans [docs/a-propos.md](docs/a-propos.md).
- **Référencement légal** : Livre XX du CDE ; citer les articles précis. Toute référence doit être vérifiée dans le texte consolidé (Justel) ; les affirmations non tranchées par les sources sont consignées dans [superpowers/points-a-verifier.md](superpowers/points-a-verifier.md) jusqu'à arbitrage par Florian.
- **Sources secondaires anonymes** (règle de Florian) : aucune note ni page ne nomme l'article, l'exposé, la formation ou le commentaire dont elle s'inspire, ni son auteur, ni de façon indirecte (« un juge consulaire de… », « la présentation consultée »). Seules les sources primaires sont citées : textes légaux, décisions, statistiques officielles (Statbel, tribunaux). Pas de type `doctrine` avec champ `auteur` dans le front matter des actualités ; pas de nom d'auteur dans les slugs ni les `keywords`.
- **Liens internes** : relatifs en `.md`, pas d'URL absolues vers infoprj.be.
- **Ancres internes** : Zensical slugifie les titres en ASCII ; en cas de doute, ancre explicite `## Titre { #ancre }`.
- **Admonitions** : syntaxe MkDocs (`!!! danger`, `!!! note`, `!!! warning`).
- **Front matter YAML** : `description` + `keywords` en tête de chaque page ; `updated` est géré par script.
- **Pas d'emojis** dans les pages éditoriales.

## Workflow

- Commits courts et descriptifs en français.
- **Journaliser** les modifications de fond dans [LOG.md](LOG.md) avec le préfixe `## [YYYY-MM-DD] <type> | <titre>`.
- **Avant chaque build ou commit de contenu** : `python scripts/inject_git_dates.py` (mode `--check` pour CI).
- Tests : `.venv/Scripts/python.exe -m pytest`.

## Passes éditoriales (relecture / enrichissement)

Mêmes règles qu'infofaillite : pas de spec ni de plan pour une passe de relecture ; modifier directement les Markdown ; une question ciblée seulement si la demande est vraiment ambiguë ; un commit court par modification cohérente ; après une passe multi-fichiers, `inject_git_dates.py` puis entrée dans [LOG.md](LOG.md), commités ensemble. Specs et plans des chantiers techniques : [superpowers/specs/](superpowers/specs/) et [superpowers/plans/](superpowers/plans/), **jamais sous `docs/`**.

### Procédure de clôture de session de relecture

1. `git status` + `git diff --stat`.
2. `git diff <fichier>` pour chaque page modifiée hors session.
3. Commits éditoriaux (un par page ou groupe cohérent).
4. `.venv/Scripts/python.exe scripts/inject_git_dates.py`.
5. Entrée `## [YYYY-MM-DD] edit | <titre>` en tête de [LOG.md](LOG.md).
6. Commit final `log + lastmod : relecture du <date>`.
7. `git log --oneline -10` ; ne pas pousser sauf demande explicite (push sur `gh-pages` uniquement ; la publication passe par la PR `gh-pages` → `main`).
