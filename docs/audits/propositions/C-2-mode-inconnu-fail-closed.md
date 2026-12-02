# C-2 — mode inconnu : proposition fail-closed (à valider avant modification)

Statut : **PROPOSITION**. Aucun code produit modifié. Décision de l'opérateur
acquise sur le principe (fail-closed), pas sur le mécanisme.

## Constat (VERIFIED par lecture, 01/12)

1. Le mode d'un tour vient de **UHB**, pas de la requête HTTP : `app.py:2403-2411`
   lit `toolsets["uhb"].current_mode()`, un `/status` mis en cache. Si UHB ne
   répond pas, `mode = ""`.
2. `uh/mode_gate.py:39` : `READ_ONLY_MODES = frozenset({"chat"})` ; `:61-63`
   `is_read_only(mode)` → `""` n'est pas dans l'ensemble → **False**.
3. `console._mode_toolsets` (`:676-694`) ne filtre que si `is_read_only` est vrai :
   `mode=""` ⇒ **tous** les toolsets sont offerts.
4. Les outils d'écriture **locaux** ne consultent jamais le mode :
   `uh/toolsets/file.py` (write_file, patch) et `uh/toolsets/terminal.py` exécutent
   dès qu'ils sont appelés. Le gate de UHB ne couvre que les outils `uhb:`.
5. Conséquence : UHB injoignable ⇒ une session ouverte en « chat » peut écrire des
   fichiers, patcher et (si `--allow-terminal`) lancer des commandes. Le mode
   affiché reste « chat » dans l'interface.

Le commentaire du code assume ce choix (« an unknown mode must never break a
turn »). Il protège la disponibilité ; il ouvre l'écriture. C'est cet arbitrage que
la proposition tranche dans l'autre sens.

## Options (conséquences, sans choix imposé ici)

| # | Mécanisme | Effet en cas de panne UHB | Coût | Risque |
| --- | --- | --- | --- | --- |
| **1. Inconnu = lecture seule** | `is_read_only` renvoie vrai pour `""` et pour tout mode hors liste connue | Aucune écriture, même en `dev` | 2 lignes | un opérateur en `dev` perd l'écriture pendant la panne (et ne comprend pas pourquoi) |
| **2. Dernier mode connu, persisté** | le mode est écrit dans `~/.uh/mode.json` à chaque `/status` réussi ; la panne réutilise la dernière valeur ; jamais connue ⇒ `chat` | Comportement stable, `dev` reste `dev` | 20 lignes + 1 fichier | un mode `dev` périmé reste `dev` (mais il était déjà `dev`) |
| **3. Fail-closed à l'exécution** | `FileToolset`/`TerminalToolset` reçoivent `mode` ; `write_file`/`patch` refusent avec un refus typé si le mode est inconnu, sauf variable d'échappement explicite | L'outil est offert mais refuse à l'appel (un appel payant perdu) | 40 lignes + tests | l'offre et le droit divergent (deux vérités) |
| **4. 1 + 3** | offre filtrée **et** refus à l'exécution | Double ceinture | 45 lignes | le plus sûr, le plus verbeux |

## Recommandation (à valider)

**Option 2 + 3**, dans cet ordre :

1. persister le dernier mode connu de UHB ; `""` n'existe plus qu'au tout premier
   démarrage, et vaut alors `chat` (lecture seule) ;
2. garder le refus typé à l'exécution pour les outils d'écriture locaux : c'est la
   seule couche qui survit à un bug de filtrage. Le refus nomme la cause
   (« mode inconnu : UHB ne répond pas »), il n'est pas un silence.

L'option 2 seule suffit pour le cas « UHB tombe » ; l'option 3 seule laisse un
appel payant perdu ; l'option 1 punit un `dev` légitime. Le couple 2+3 coûte ~60
lignes et deux tests.

## Patch proposé (non appliqué)

    # uh/mode_gate.py
    def is_read_only(mode: str) -> bool:
        text = (mode or "").strip().lower()
        if not text:                     # inconnu = jamais writable par défaut
            return True
        return text in READ_ONLY_MODES

    # uh/console.py — persister le dernier mode vu
    def remember_mode(mode: str) -> None: ...      # ~/.uh/mode.json, mode + date

    # uh/toolsets/file.py — refus typé
    def _require_mode(self) -> None:
        if self.mode is None:            # outil construit sans mode : ancien comportement
            return
        if uh_mode_gate.is_read_only(self.mode):
            raise ToolRefused({"type": "mode_forbidden", "mode": self.mode,
                               "reason": "mode inconnu ou lecture seule"})

## Tests nécessaires (rouges aujourd'hui)

1. `test_an_unknown_mode_offers_no_write_tool` — `ChatSession(mode="")` ⇒
   `write_file`/`patch` absents de `last_offered` (aujourd'hui : offerts).
2. `test_a_write_is_refused_when_the_mode_is_unknown` — appel direct du toolset
   `file` avec `mode=""` ⇒ refus typé `mode_forbidden` (aujourd'hui : écrit).
3. `test_the_last_known_mode_survives_a_uhb_outage` — `dev` mémorisé, `/status`
   échoue ⇒ les outils d'écriture restent offerts (pas de régression `dev`).
4. `test_chat_still_refuses_writes` — non-régression du mode `chat`.
5. `test_a_missing_mode_file_means_read_only` — premier démarrage ⇒ `chat`.

## Risques de régression

- **`dev` en panne** : avec l'option 1, l'opérateur perd l'écriture ; avec
  l'option 2, non. C'est la raison de préférer 2.
- **Deux vérités** (offre vs exécution) : l'option 3 crée un refus que le modèle
  n'avait pas anticipé — d'où le refus typé, que `mode_refused_frame` sait déjà
  transformer en carte « Autoriser pour cette conversation ».
- **Fichier de mode corrompu** : même traitement que les Skills (A-1) — non
  lisible ⇒ `chat`, jamais une exception.
- **Tests existants** : `tests/test_mode_gate.py` et `tests/test_web_app_mode.py`
  supposent `""` non filtré ; ils devront être mis à jour **avec** le changement,
  pas avant.

## Décision demandée

Option 1, 2, 3 ou 2+3 (recommandé), et le nom de la variable d'échappement si
l'option 3 est retenue. Aucune ligne de produit ne bouge avant cette réponse.
