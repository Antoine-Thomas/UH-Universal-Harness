# Rétro-ingénierie fonctionnelle complète — UH / UHB (G26)

Audit en lecture seule, 01/12/2026.
Périmètre : `UH-Universal-Harness` (uh 1.9.2, branche `docs/reddit-feedback-roadmap`,
HEAD `7f853ee`, code = `03eca33`) et `UHB-Universal-Harness-Backend` (`main`,
`b1a2bf0`). Aucun code produit, aucune configuration, aucune donnée utilisateur
modifiés. Écritures : ce document, ses trois matrices CSV et
`boutons-sans-action.md`, uniquement.

## Méthode

1. **Inventaire généré** (pas raconté) : `index.html` (ids, boutons, formulaires),
   `uh/web/static/*.js` (écoutes, alias, appels `api()`), `uh/web/app.py` (routes
   FastAPI) — croisement automatique, puis vérification manuelle des cas ambigus.
2. **Exécution réelle** : batteries pytest ciblées, un e2e Chromium, deux sondes
   Python hors dépôt (`cache/scratch`). Réseau limité à `127.0.0.1`.
3. **Statuts** : VERIFIED (test exécuté, échoue sans le câblage), IMPLEMENTED_UNVERIFIED,
   BROKEN (reproduction fournie), MISSING, BLOCKED (décision ou accès absent).
   Un HTTP 200 ne vaut jamais preuve.

Limites assumées : l'extraction statique ne résout ni la délégation par sélecteur
de classe, ni les ids construits à l'exécution, ni les gestionnaires ajoutés dans
une promesse. Les chiffres sont donc des **bornes basses**, vérifiées par
échantillon. Aucun appel payant, aucun modèle téléchargé, aucun service externe
sollicité.

## 1. Chiffres mesurés

| Mesure | Valeur | Commande |
| --- | --- | --- |
| ids dans `index.html` | **202** | `a2_inventory.py` |
| boutons | **69** | idem |
| boutons avec gestionnaire résolu | **62** | idem |
| boutons sans gestionnaire (après résolution alias/formulaire/template) | **0** | `boutons-sans-action.md` |
| ids jamais mentionnés dans un module JS | 28 (conteneurs) | idem |
| routes HTTP (`uh/web/app.py`) | **127** | idem |
| routes appelées directement par `api()`/`fetch()` | 85 | idem |
| routes référencées hors JS (tests, CLI, scripts) | 36 | croisement `rg` |
| routes sans référence trouvée | 6, dont **5 expliquées** (voir §2) | idem |
| `addEventListener` dans les modules | 283 | `rg -c` |
| endpoints distincts vus côté JS | 95 | idem |
| outils UH exposés (env. courant) | 10 (file 4, terminal 1, memory 2, web 2) + 9 MCP `atelier` | `build_toolsets(workspace=…)` |
| outils UHB (`catalog.TOOLS`) | 7 | `python -c` sur UHB |
| fichiers de tests / cas | 251 / 2 500 | `ls`, `rg -c '^def test_'` |

Constat : **aucun bouton mort**. Les 7 candidats sont deux `<button type="submit">`
(`send` → `#composer` `app.js:7346`, `task-create` → `#tasks-form` `app.js:5719`) et
les cinq onglets de groupe, dont l'id est construit `` $(`group-${key}`) ``
(`app.js:5312`, `:5692`).

## 2. A2 — interface

| Élément | Statut | Preuve |
| --- | --- | --- |
| Inventaire id/bouton/handler/route | VERIFIED | `matrice-ui.csv` (202 lignes), `matrice-routes.csv` (127) |
| Boutons sans action | VERIFIED (0) | `boutons-sans-action.md` |
| Effet réel de chaque bouton | IMPLEMENTED_UNVERIFIED | seule une partie est couverte (voir §7) |
| Routes sans consommateur | 1 candidat | `/api/models/vision` (`app.py`) : aucune mention dans `static/*.js` |
| `/api/artifacts/trash[/empty]` | VERIFIED (appel indirect) | `app.js:788` `artifactAction(… action:"trash")` |
| `/api/dreams/{stamp}/archive|fulfill` | VERIFIED (appel indirect) | `dreams.js:183` `` dreamsApi(`/api/dreams/${dream.stamp}/fulfill`) `` |
| `GET /` | VERIFIED (page) | chargée par le navigateur, pas par `api()` |

Le panneau `/tools` sous le chat : rendu par `renderToolCards`/`fillToolCard`
(`app.js`), alimenté par les frames `tool_call`/`tool_result`. Couvert par
`tests/e2e/test_media_cards.py` (8 passed) et `tests/e2e/test_tool_card_result.py`
(1 passed).

## 3. A3 — chaîne complète des outils

| Maillon | Statut | Preuve |
| --- | --- | --- |
| registre → catalogue (`build_toolsets`) | VERIFIED | exécuté : file 4, terminal 1, memory 2, web_search 2 ; `uhb` **absent** quand UHB ne répond pas (sonde 1 s) |
| sélection / mode (`mode_gate.offered_names`) | VERIFIED | `tests/test_mode_gate.py`, `tests/test_web_app_mode.py` (inclus dans 119 passed) |
| `request.tools` → `request_messages` (filtre des appels non déclarés) | VERIFIED | `tests/test_tool_calls_payload.py`, `tests/test_tool_call_shape.py` |
| `tool_call` → autorisation UHB | VERIFIED | `tests/test_uhb_toolset.py`, `tests/test_uhb_mode_guard.py` |
| exécution (catalogue + `execute_code`) | VERIFIED (UHB) | `uhb/tests/test_tools_execute.py`, `test_tools_catalog.py` : **65 passed** |
| résultat → carte / SSE | VERIFIED | e2e `test_tool_card_result.py` (1), `test_media_cards.py` (8) |
| persistance | VERIFIED | base : session `20261130-2037-dc37`, 64 messages, 38 884 o + 70 325 o de `tool_calls` |
| idempotence (clé de rejeu) | **MISSING** | aucune clé `turn_id`+`call_index` ni hash d'effet ; nonce UHB à usage unique seulement |
| timeout d'outil | PARTIELLE | tue l'arbre (`uhb/tools/execute.py`), rend `{kind:"timeout"}`, pas de vérification d'effet |
| file « appels retirés » entre tours | **BROKEN** | voir anomalie A-2 |

Défauts de la chaîne (demandés par le brief) : outils enregistrés mais
inaccessibles — **aucun trouvé** (10 outils UH + 7 UHB joignables) ; outils annoncés
inexistants — **aucun** ; appels MCP fantômes — **aucun** dans les tests ; appels
sans `tool_call_id` — corrigés à la frontière (`request_messages`) ; erreurs
masquées — **une famille trouvée** (carte « ✓ terminé » sur échec, corrigée par
`28f6277`, hors audit).

## 4. A4 — Skills

| Étape | Statut | Preuve |
| --- | --- | --- |
| découverte / listing (user + native) | VERIFIED | `tests/test_skills.py` |
| écriture, mise à jour, suppression, duplication | VERIFIED | `tests/test_skill_files.py` |
| refus des noms dangereux (`../`, absolu) | VERIFIED | `test_update_rejects_an_invalid_name_before_touching_any_path`, `test_a_name_that_could_escape_the_folder_is_refused` |
| tolérance de format (sans titre, sans section) | VERIFIED | `test_a_hand_written_file_without_headings_is_still_a_skill` |
| **isolation d'un fichier illisible** | **BROKEN** | sonde : un `.md` non UTF-8 lève `UnicodeDecodeError` hors de `list_skills` → `/api/skills` en 500 |
| sélection contextuelle (le « bon » Skill pour un prompt) | IMPLEMENTED_UNVERIFIED | aucune heuristique testée ; l'intention ne choisit pas de Skill aujourd'hui |
| installation (dossier natif) | IMPLEMENTED_UNVERIFIED | `skills.native_dir()` lu, aucun test d'installation |

Total exécuté : **78 passed** sur 6 fichiers (`test_skills`, `test_skill_files`,
`test_skill_capabilities`, `test_skills_native`, `test_skill_prefs`, `test_web_skill`).

## 5. A5 — connexions

| Connexion | Statut | Preuve |
| --- | --- | --- |
| fournisseurs : corps wire, résilience, clonage, badge | VERIFIED (unitaire) | 62 passed (`test_providers`, `test_provider_wire`, `test_provider_resilience`, `test_providers_clone`, `test_cloudflare_provider`, `test_web_provider_badge`) |
| fournisseur externe réel (clé, facturation) | **BLOCKED** | aucune clé utilisée, réseau externe non autorisé |
| MCP : poignée de main, outils, artefacts, refus hors racine, approbation | VERIFIED (boucle locale) | 117 passed, 1 skipped sur 8 fichiers, faux serveurs `127.0.0.1` |
| MCP externe réel (GenImagePro, S3) | **BLOCKED** | pas de consentement, pas de réseau sortant |
| UHB local (spawn de l'installation) | VERIFIED | `tests/test_uhb_spawn.py` : **34 passed** |
| reconnexion après erreur | PARTIEL | `test_mcp_http.py` couvre le backoff ; pas de test de redémarrage réel |

## 6. Anomalies (y compris hors périmètre)

| # | Gravité | Anomalie | Preuve | Propriétaire |
| --- | --- | --- | --- | --- |
| A-1 | **P1** | Un Skill non UTF-8 fait échouer **toute** la liste | `uh/skills.py:123-128` (`except OSError` seul) et `:176` ; sonde : `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff` ; route `app.py:3325` | UH |
| A-2 | **P1** | La file « appels retirés » (`record_drop`) survit au tour : une notice sur un appel d'une requête précédente s'affiche au tour suivant | `uh/providers/__init__.py:280-290` ; sonde : `notices=["appel d'outil retiré de l'historique : mcp__chart__render …"]` ; casse `test_agent_run_turn.py:212` après `test_tool_calls_payload.py` | UH |
| A-3 | P3 | `/api/models/vision` n'a aucun consommateur JS | `matrice-routes.csv` + `rg` (0 hit dans `static/`) | UH |
| A-4 | P3 | Hygiène dépôt : **30 worktrees**, 69 branches locales | `git worktree list | wc -l`, `git branch | wc -l` | UH |
| A-5 | P2 | Le venv UHB n'a pas pytest : ses tests ne tournent qu'avec le venv UH | `No module named pytest` ; contournement : `.venv/Scripts/python.exe` de UH depuis le dépôt UHB | UHB |
| A-6 | P2 | `#107` : fichier qui ne compile pas sur sa branche | `IndentationError` à la collecte, `tests/test_uhb_spawn.py:140` | UH |
| A-7 | P3 | 28 ids HTML jamais mentionnés en JS (conteneurs, `aria-controls`) | `matrice-ui.csv` colonne `reference_js=non` | UH |

A-1 et A-2 sont des défauts **produit**, pas seulement de test : A-1 vide le panneau
Skills (et l'outil mémoire de Skills) dès qu'un fichier est corrompu ; A-2 peut
afficher une notice qui concerne une autre requête.

## 7. Tests : ce qui existe, ce qui manque

Exécuté dans cet audit (sorties brutes) :

    A3  tests/test_tool_call_cycle.py … test_file_toolset.py   1 failed, 119 passed
        └─ échec isolé : test_tool_calls_payload.py::test_the_bytes_are_absent_from_a_real_provider_body
           → test_agent_run_turn.py::test_a_code_block_is_refused_once_and_the_tool_is_called
        └─ seul : tests/test_agent_run_turn.py                11 passed
        └─ sonde : notice « mcp__chart__render » après le test coupable
    UHB uhb/tests/test_tools_execute.py + test_tools_catalog.py  65 passed
    A4  tests/test_skills*.py, test_web_skill.py                 78 passed
    A5  tests/test_mcp*.py, test_web_mcp_*.py                    117 passed, 1 skipped
    A5  tests/test_providers*.py, test_cloudflare_provider.py    62 passed
    A5  tests/test_uhb_spawn.py                                  34 passed
    A3  tests/e2e/test_media_cards.py                            8 passed (46 s)
    A3  tests/e2e/test_tool_card_result.py                       1 passed

Tests manquants, par priorité :

1. **A-1** : `list_skills` ne doit pas lever sur un fichier non UTF-8 (et
   `read_skill` non plus). Test rouge avec un fichier `b"\xff\xfe…"`.
2. **A-2** : la file de drops doit être vidée par requête, pas par « prochain
   tour ». Test rouge : deux `request_messages` successifs, la notice ne doit
   apparaître qu'une fois et sur la bonne requête.
3. Bouton → effet : les 3 zones non couvertes (envoi d'une tâche, 5 onglets de
   groupe, bascule de thème).
4. Idempotence d'un outil à effet (`write_file`, `execute_code`) : rejeu après
   timeout, une seule écriture.
5. Fallback en cours de séquence : le modèle B ne doit pas hériter du transcript
   fautif de A (aucune troncature aujourd'hui).
6. `/api/models/vision` : consommateur ou suppression.
7. Un e2e par onglet du panneau (aujourd'hui : aucune couverture d'onglet).

## 8. Ce qui n'est pas vérifié, et pourquoi

- **Fournisseurs externes réels** (DeepSeek, Mistral, Cloudflare, OmniRouter) :
  BLOCKED — aucune clé lue, aucun appel sortant autorisé. Les tests couvrent le
  corps envoyé et la reprise sur erreur, pas la réponse du fournisseur.
- **MCP externes** (GenImagePro Prompts/Generation, S3) : BLOCKED — pas de
  consentement, pas de réseau sortant.
- **ComfyUI, Forge, LoRA, vidéo** : MISSING — rien n'est installé ; ce sont les
  lots G31-G42, hors de cet audit.
- **Voix / XTTS** : non mesuré (moteur absent, aucun téléchargement).
- **Distribution, serveur, multi-utilisateurs** : MISSING (G43-G45).

## 9. Reproduire

    cd C:\Users\searc\UH-Universal-Harness
    .venv\Scripts\python.exe C:\Users\searc\AppData\Local\hermes\cache\scratch\a2_inventory.py
    .venv\Scripts\python.exe -m pytest -q -o addopts="" tests\test_tool_calls_payload.py tests\test_agent_run_turn.py
    .venv\Scripts\python.exe C:\Users\searc\AppData\Local\hermes\cache\scratch\probe_leak.py
    .venv\Scripts\python.exe -m pytest -q -o addopts="" tests\e2e\test_media_cards.py
    cd C:\Users\searc\UHB-Universal-Harness-Backend
    C:\Users\searc\UH-Universal-Harness\.venv\Scripts\python.exe -m pytest -q uhb\tests\test_tools_execute.py uhb\tests\test_tools_catalog.py

Matrices : `matrice-ui.csv`, `matrice-routes.csv`, `matrice-outils.csv`.
Inventaire des boutons : `boutons-sans-action.md`.
