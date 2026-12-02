# G48-0 — Rescan architectural avant la galerie dans les messages

Lecture seule, 02/12/2026. Aucune modification de code. Ce rapport existe pour que
G48 **réutilise** ce qui est déjà là : le rendu des images dans un message est en
grande partie écrit, en trois morceaux qui ne se parlent pas.

## 1. État Git réel des trois arbres

| Arbre | Branche | HEAD | Modifications | Non suivis |
| --- | --- | --- | --- | --- |
| `UH-Universal-Harness` | `docs/reddit-feedback-roadmap` | `7f853ee` | `M docs/ROADMAP_UH_V2.md` (+76) | `docs/audits/` |
| `UH-p1` (worktree) | `fix/p1-skills-and-drops` | `03eca33` | 8 fichiers (A-1, A-2) | 3 fichiers de tests |
| `UHB-Universal-Harness-Backend` | `main` | `b1a2bf0` | aucune | aucun |

A-1/A-2 vivent dans `C:\Users\searc\UH-p1`, **pas** dans l'arbre principal : G48 ne
doit pas y être développé sans décision explicite (il touche `app.js`, que A-1
modifie déjà pour l'avertissement Skills — deux lots sur le même fichier). Le
rapport de roadmap vit dans l'arbre principal. Aucune de ces modifications ne doit
être écrasée.

## 2. Contrats réels (vérifiés dans le code, pas déduits des noms)

### 2.1 UHB — `execute_code`

`uhb/tools/execute.py:150-215` :

    ImageArtifact{ path, relative, mime, size, data_url|None }
    to_dict() -> {"path", "relative", "mime", "bytes", "data_url"}
    ExecutionResult -> {..., "images": [...], "notes": [...]}

- `data_url` n'est rempli que si `include_base64=True` **et** `size <=
  MAX_INLINE_BYTES` (1 500 000, `:85`, `:593-594`) ; au-delà, `data_url: null` et
  la raison est dans `notes[]`.
- Aucune provenance (auteur, licence, source) : une image **produite** n'en a pas.
  Ne jamais en inventer une.

### 2.2 UH — images d'outil → artefacts du message

`tests/test_tool_images.py` (13 tests) décrit le pont existant : seules les images
d'un `execute_code` **de ce tour**, avec un `data_url` `data:image/...;base64,`,
deviennent `message["artifacts"]` et un événement SSE `{"type":"artifacts"}`.
`test_a_path_without_a_data_url_is_not_read` : un chemin seul n'est jamais lu.
C'est une frontière de sécurité **existante** ; G48 ne la déplace pas.

### 2.3 UH — résultats d'images web

`uh/toolsets/web_search.py:538-554` : `{title, url (page), image, thumbnail,
licence, author, domain, provider}`.
`uh/web/static/cards.js:152-193` (`cardsFromToolResult`) traduit en
`{kind:"images", results:[{title, thumb, page, domain, licence, author, provider}]}`.
`cards.js:69-108` (`imageGallery`) rend déjà : vignette via `/api/media/thumb`,
titre, **« licence : … — auteur : … »** avec `inconnue`/`inconnu` quand le champ
manque, lien « page source », domaine, fournisseur, et un état `unavailable` quand
la vignette échoue.

### 2.4 Les trois chemins de rendu (le vrai constat)

| Déclencheur | Fonction | Conteneur | Statut |
| --- | --- | --- | --- |
| `/web images …` | `drawCards(assistant, …)` `app.js:2769-2772` | **message assistant** | déjà conforme |
| `execute_code` | `drawArtifacts(assistant, …)` `app.js:2774-2790` | **message assistant** | déjà conforme |
| `web_image_search` en chat | `drawToolCards(card, …)` appelé dans `fillToolCard` `app.js:948-954` | **carte d'outil** (`<details>`), ajoutée à `#messages` (`app.js:585`) | **le trou G48** |

Conséquence mesurée (C2, C5) : la galerie arrive dans un bloc séparé **après** la
bulle de réponse, et se replie au rechargement. Le modèle, lui, ne reçoit que le
JSON et recopie des liens.

## 3. Matrice de réutilisation

| Besoin G48 | Fonction existante | Dépôt | Réutilisable | Adaptation |
| --- | --- | --- | --- | --- |
| Galerie de vignettes | `imageGallery` `cards.js:69` | UH | **oui, telle quelle** | aucune |
| Traduction outil → cartes | `cardsFromToolResult` `cards.js:152` | UH | **oui** | aucune |
| Vignette par le proxy (CSP `'self'`) | `thubMedia` `cards.js:21` | UH | **oui** | aucune |
| Validation MIME/URL des vignettes | `/api/media/thumb` → `media_proxy.fetch` (`:182`, hôtes autorisés `:162`, 6 s, `images.MAX_BYTES` 2 Mio, `ALLOWED_MIME` png/jpeg/gif/webp `images.py:35`) | UH | **oui** | aucune |
| Images `execute_code` dans le message | `drawArtifacts` `app.js:666` + pont `test_tool_images.py` | UH | **oui** | aucune |
| État « indisponible » | `figure.unavailable` (`cards.js:81`) | UH | oui | ajouter l'état « chargement » |
| Aperçu agrandi | `artifactOpen` (`app.js`, artefacts) | UH | **partiel** | extraire un `openImage(url)` commun, ne pas dupliquer |
| Provenance licence/auteur/source | `imageGallery` `:84-101` | UH | **oui** | aucune (affiche « inconnue ») |
| Ordre causal (galerie avant la carte) | — | UH | **non** | insérer la galerie dans la bulle assistant |
| JSON replié | `<details>` de `toolCard` `:570` | UH | oui | ne plus l'ouvrir pour les images |
| Contrat d'artefact G34 | — | UHB | non (lot futur) | ne pas anticiper : `images[]` + `data_url` restent la source |

**À ne surtout pas dupliquer** : `imageGallery`, `cardsFromToolResult`,
`thubMedia`, le proxy média, la validation MIME, `drawArtifacts`. Aucune seconde
architecture d'artefacts : G48 consomme `images[]`/`results[]` tels quels, et
G34 remplacera plus tard la *source*, pas le rendu.

## 4. Architecture recommandée (chemin minimal)

    UHB images[]/results[]  →  tool_result (JSON, inchangé)
                            →  cardsFromToolResult(name, content)   [existant]
                            →  drawCards(bulle assistant)            [existant, déjà utilisé par /web]
                            →  imageGallery → /api/media/thumb        [existant]
    la carte d'outil reste, fermée, avec le JSON complet              [existant, changement d'état]

Deux modifications seulement :

1. `fillToolCard(card, content, {message})` : dessiner les cartes dans la **bulle
   assistant** du tour (celle qui précède la carte) et **ne plus** ouvrir la carte
   quand une galerie a été dessinée (`card.open = false`).
2. `renderHistory` : passer la même bulle assistant à `fillToolCard` (aujourd'hui
   la bulle est créée, puis la carte est un frère — la boucle doit retenir la
   dernière bulle assistant).

Ajout borné pour « aperçu agrandi » : un `openImage(url)` unique, utilisé par
`artifactOpen` **et** par la galerie (clic sur la vignette), avec `noopener` et
l'URL du proxy — jamais l'URL tierce.

Rien d'autre : pas de nouveau module, pas de seconde liste d'artefacts, pas de
champ de provenance inventé.

## 5. Fichiers qui devront être modifiés

| Fichier | Changement | Risque |
| --- | --- | --- |
| `uh/web/static/app.js` | `fillToolCard` (destination de la galerie, état de la carte), `renderHistory` (bulle courante), `openImage` partagé | moyen : `app.js` fait 11 000 lignes, et A-1 y touche déjà (worktree `UH-p1`) |
| `uh/web/static/cards.js` | état « chargement » sur les vignettes, clic → `openImage` | faible |
| `uh/web/static/style.css` | `.gallery-item.loading`, focus clavier sur la vignette | faible |
| `tests/e2e/test_tool_images_in_message.py` | nouveau | — |

Pas de changement serveur : le pont `images[] → artifacts` et les routes média
existent.

## 6. Tests existants à réutiliser

- `tests/e2e/test_media_cards.py` (8) : galerie, licence/auteur/source, proxy sans
  requête tierce, hôte refusé, cartes web, vidéo. **Ils testent `drawCards` dans un
  conteneur sonde**, donc ils ne verrouillent pas l'emplacement actuel (carte) et
  resteront verts.
- `tests/test_tool_images.py` (13) : pont `execute_code → artifacts`, refus d'un
  chemin sans `data_url`, pas de doublon sur un retry.
- `tests/e2e/test_tool_card_result.py` (1) : carte d'exécution (G47).

## 7. Tests manquants (à écrire avant le code)

1. quatre images dans un même message (le plafond `MAX_IMAGES = 4` est côté UH, la
   galerie doit en afficher quatre et pas cinq) ;
2. une seule image ;
3. aucune image (résultat sans `results`) : aucune galerie, aucune carte vide ;
4. URL invalide (`thumb` vide ou non-http) : entrée ignorée ou état indisponible,
   **jamais** une requête ;
5. MIME non autorisé : la vignette servie par le proxy est refusée → état
   `unavailable` visible ;
6. F5 : rechargement → la galerie est toujours **dans le message**, avec les mêmes
   licence/auteur/source ;
7. provenance absente : « licence : inconnue — auteur : inconnu », jamais inventée ;
8. non-régression : carte `execute_code` (G47) et cartes web (G11) inchangées ;
9. l'ordre : la galerie précède la carte d'outil et la carte reste fermée.

## 8. Risques et décisions nécessaires

- **D-1 (placement)** : galerie dans la bulle assistant + carte fermée
  (recommandé), ou galerie dans la carte mais carte ouverte par défaut (statu quo
  amélioré) ? Le premier change l'ordre visuel, le second garde le doublon
  visuel « réponse puis carte ».
- **D-2 (aperçu)** : `openImage` en nouvel onglet (proxy, `noopener`) ou overlay
  dans la page ? L'overlay coûte un composant et un test clavier.
- **D-3 (worktree)** : G48 dans `UH-p1` (il partage `app.js` avec A-1, un seul
  arbre à tester) ou dans un worktree neuf depuis `origin/main` (A-1 non commité
  ne serait pas dans la base) ? Recommandé : **UH-p1**, pour ne pas réécrire
  l'avertissement Skills, à condition que les deux P1 restent non commités.
- **D-4 (provenance)** : `execute_code` n'a ni auteur ni licence ; afficher
  « licence : inconnue » ou rien du tout pour une image produite ? Le brief dit
  « ne jamais inventer » ; il ne dit pas « toujours afficher le champ ».
- **Risque de régression** : déplacer la galerie hors de la carte retire un
  comportement que `test_an_image_search_in_a_turn_becomes_a_gallery` ne verrouille
  pas, mais qu'un utilisateur peut percevoir comme une perte si la carte ne
  contient plus que du JSON — d'où la carte fermée mais présente.

Aucune ligne de G48 n'est écrite. Le rapport est la seule sortie de cette phase.
