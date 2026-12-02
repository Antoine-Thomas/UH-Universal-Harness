# Boutons sans action — inventaire et recommandation (G26 / A2)

Généré le 01/12/2026 sur `main` = `03eca33` (branche de travail
`docs/reddit-feedback-roadmap`, `7f853ee`, dont seuls les docs diffèrent).

## Résultat : aucun bouton décoratif

`index.html` déclare **69 boutons**. Le croisement `index.html` × `app.js`/modules
trouve un gestionnaire pour **62** d'entre eux. Les **7** restants sont expliqués
deux fois : le premier balayage (regex sur `$("id").addEventListener`) ne voyait
pas les alias ni les formulaires, le second les résout.

| id | forme réelle | preuve | recommandation |
| --- | --- | --- | --- |
| `send` | `<button type="submit">` dans `<form id="composer">` | `app.js:7346` `$("composer").addEventListener("submit", …)` | garder ; déjà couvert par `tests/e2e/test_p5_ui_autofill.py` |
| `task-create` | `<button type="submit">` dans `<form id="tasks-form">` | `app.js:5719` `$("tasks-form").addEventListener("submit", …)` | garder ; ajouter un e2e « créer une tâche » (absent) |
| `group-projects` | onglet de groupe, id construit | `app.js:5312` `` $(`group-${key}`) ``, `:5692` `` $(`group-${group}`) `` | garder ; un e2e paramétré pour les 5 onglets (absent) |
| `group-decision` | idem | idem | idem |
| `group-tools` | idem | idem | idem |
| `group-brain` | idem | idem | idem |
| `group-models` | idem | idem | idem |

**Conclusion** : rien à retirer, rien à désactiver. Le défaut n'est pas le bouton,
c'est la **couverture** : trois zones (envoi d'une tâche, onglets de groupe) ne
sont pas exercées par un test qui échouerait si le câblage disparaissait. Elles
passent en « tests manquants », pas en « bouton mort ».

## Champs du matrice-ui.csv

`tag, id, class, type, label, interactif, handlers, note, reference_js, tests`

- `handlers` : `fichier:événement:fonction` (alias résolu : `(alias bouton)`).
- `reference_js` : `oui` (mentionné dans un module), `handler` (seulement capturé
  comme cible d'écoute), `non` (aucune mention ; 28 cas, tous des conteneurs ou
  des cibles `aria-controls` — à vérifier un par un si un doute subsiste).
- `tests` : fichiers de test qui **nomment** l'id (pas nécessairement qui
  l'exercent) — première carte, pas une preuve de couverture.

## Limite de la méthode

L'extraction est statique (regex + spans de fonctions). Elle ne résout pas :
les gestionnaires attachés à un parent par délégation avec un sélecteur de
classe, les ids construits à l'exécution, ni les gestionnaires ajoutés dans une
promesse. Les 7 cas ci-dessus ont été vérifiés à la main ; pour le reste, un
bouton « avec handler » n'est pas encore un bouton « dont l'effet est vérifié ».
