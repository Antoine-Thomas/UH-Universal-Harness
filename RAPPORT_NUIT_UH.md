# Rapport de nuit — UH / UHB (12 → 13 décembre 2026)

Machine de mesure : RTX 3070 Ti, 8 Go de VRAM, 63,9 Go de RAM, Windows 11,
Ollama local sur `127.0.0.1:11434`, `llama.cpp` sur `127.0.0.1:8000`.

Ce rapport ne contient que des chiffres produits sur cette machine, par les
commandes citées. Ce qui n'a pas été fait est dans la dernière section, pas
sous-entendu.

---

## 1. Pourquoi les modèles locaux paraissaient « bloqués »

Trois causes distinctes, mesurées, dont deux n'étaient pas celles qu'on croyait.

### 1.1 Le contexte, pas le modèle (cause principale)

`qwen2.5:7b` interrogé directement par `/api/generate` :

| cas | total | détail |
| --- | --- | --- |
| « salut », modèle déchargé | **5,77 s** | chargement 5,22 s · prompt 31 tok · 101 tok/s |
| prompt de 20 829 tokens | **44,97 s** | lecture du contexte 44,55 s = **468 tok/s** · génération 8 tok en 0,28 s |

Un tour dans une session de 22 000 tokens paie donc **~47 s avant le premier mot**,
à chaque tour. Ce n'était ni un timeout, ni un spillover CPU, ni la VRAM : c'était
la relecture du contexte. La génération, elle, tient 59,2 tok/s (105 tokens en 1,77 s).

**Conséquence produit** : le compteur de contexte annonce désormais son propre coût
au-delà de 12 000 tokens (« contexte ~N tok · ~S s avant le 1er mot »), avec l'action
qui le remet à zéro (nouvelle discussion).

### 1.2 La réflexion silencieuse (qwen3, qwen3.5)

`/api/show` sur cette machine :

```
qwen3:8b    -> ['completion', 'tools', 'thinking']
qwen3.5:9b  -> ['completion', 'vision', 'tools', 'thinking']
qwen2.5:7b  -> ['completion', 'tools']
```

Ollama active la réflexion par défaut sur les modèles qui la déclarent : ils
produisent des tokens internes invisibles avant le premier mot. C'est exactement le
symptôme « qwen3 est excellent mais il n'avance pas ».

**Correctif** : `think: false` est envoyé pour un modèle qui déclare `thinking`,
**rien** quand la capacité est inconnue (on n'envoie pas un champ qu'un Ollama plus
ancien refuserait), et `true` quand les paramètres du tour le demandent.

### 1.3 L'attente empilait quatre bulles

10 s, 30 s, 60 s, 120 s : quatre messages système pour un seul tour, dans un fil
déjà coûteux. Le serveur renvoie maintenant le même `id` (`wait-<tour>`) à chaque
palier ; l'interface met à jour **un** indicateur (point pulsé, italique discret) et
le retire au premier token.

---

## 2. Ce qui a changé dans l'interface

| avant | après |
| --- | --- |
| pavé jaune listant 18 noms d'outils (`mcp__atelier__…`) | une phrase : « Écriture et exécution sont désactivées ce tour (18 outils) » + bouton **Passer en mode dev** ; les noms en infobulle |
| même carte répétée à chaque tour | affichée une fois, réarmée quand la cause change (mode ou outils) |
| « Aucun modèle du catalogue ne tient sur cette machine » juste au-dessus de « carte libérée : qwen2.5:7b tiendrait » | « Rien ne tient dans la mémoire libre à cet instant », puis les projections |
| quatre bulles d'attente | un indicateur qui se met à jour et disparaît au premier token |
| « le modèle local charge ou réfléchit » sans chiffre | sous 1,5 Go libres : « la carte affiche 0,6 Go libres sur 8 : Libérer la VRAM décharge Ollama » |
| `uh` ouvrait un onglet | `uh app` : fenêtre 1600×1000 centrée (mesuré : zone 2560×1392 → position 480,196) |

---

## 3. Ce qui a changé côté moteur local

- Le bouton **Démarrer le moteur local** suit le modèle choisi : un tag Ollama
  démarre/charge Ollama (`keep_alive: 10m`), un `.gguf` démarre `llama-server`.
  Mesuré : `POST /api/engine/start` → 5,5 s, `{"kind":"ollama","model":"qwen2.5:7b"}`,
  `/api/ps` : 6,37 Go chargés.
- Un `.gguf` plus gros que la carte est étiqueté **modèle de démonstration**
  (mesuré : Qwen4, 32,7 Go pour 8 Go → `oversized: true`) au lieu de laisser croire
  à une panne.
- Un refus d'écriture de `config.toml` ne bloque plus l'enregistrement : la zone plate
  est réécrite, les tables (`[[mcp.servers]]`) reviennent octet pour octet (mesuré :
  34 320 → 34 320 octets, 962 CRLF conservés).

---

## 4. Ce que je n'ai **pas** fait, et pourquoi

- **Plafonner `num_ctx` à 4 096 par défaut sur 8 Go.** Refusé consciemment : la
  mesure ci-dessus montre qu'un contexte de 20 829 tokens **tourne sur le GPU** à
  468 tok/s. Plafonner aurait coupé du contexte utilisateur (Ollama tronque les
  messages les plus anciens sans le dire) pour gagner du temps sur un problème qui
  n'est pas là. La place est libre pour un réglage explicite ; pas pour un défaut
  silencieux.
- **Épurer le prompt système de la liste des outils retirés.** Vérifié : cette liste
  n'est **pas** injectée dans le prompt — elle n'existait que dans la bannière de
  l'interface, déjà corrigée. Aucun changement nécessaire ; l'affirmation était fausse.
- **Benchmark automatisé de tous les modèles installés** (`/api/tags` × prompt court
  × prompt avec outil). Non fait : c'est un outil de mesure à écrire, pas un réglage.
- **Refonte typographique complète** (bulles, cartes d'outils, harmonie des trois
  colonnes). Non fait : seules les pièces qui blessaient la lecture ont été traitées
  (bannière, attente, compteur, contradiction du panneau). Une refonte globale touche
  `style.css` en entier et mérite sa propre branche et sa propre revue visuelle.

---

## 5. État des branches

| branche | commits | contenu |
| --- | --- | --- |
| `fix/cloud-gateway-and-config-writes` | `b4e4d37` | un relais cloud n'est pas local · `config.toml` avec tables |
| `feat/engine-follows-the-model` | `5a6f38d`, `9046f2b`, `0597648`, `b727eca`, `fb6ed4b`, `51c441b` | moteur = modèle choisi · panneau honnête · mode dev souverain · `uh app` + modèle de démonstration · copie humaine · roadmap U6e |
| `fix/local-models-perf` | `b87fea6` + ce rapport | `think: false` par défaut · un seul indicateur d'attente · pas de répétition de la bannière |

Les branches sont **empilées** : `fix/local-models-perf` contient tout ce qui précède.
Aucune n'est poussée — le hook `pre-push` exige `UH_PUSH_OK=1` posé par l'opérateur,
et c'est la seule façon dont ce dépôt accepte un push.

## 6. Ce qu'il reste à décider (opérateur)

1. Pousser et merger les trois branches, dans l'ordre ci-dessus.
2. `approval_expired` : une carte d'autorisation expirée dit encore « le sandbox
   refuse ». Correction courte, honnête, non faite.
3. Installation d'un modèle en un clic (`ollama pull` en tâche de fond, progression
   dans l'interface) — le seul chemin qui évite un PowerShell à un débutant.
4. Empaquetage `UH-Setup.exe` (PyInstaller + Inno Setup) embarquant UH + UHB.

---

## 7. 13 décembre, midi — qui tenait vraiment la carte

Constat de l'opérateur : « Qwen4 bloque toute la VRAM ». Vérifié, et c'était faux.

| ce qui était cru | ce qui était mesuré |
| --- | --- |
| Qwen4-35B occupe la carte | `llama-server` ne tourne pas ; Qwen4 n'était qu'une ligne de `~/.uh/engine.json` |
| la carte est pleine à cause de Qwen4 | `/api/ps` : `qwen3:8b` résident, 5,9 Go (6 328 376 360 octets) |
| « les IA locales sont poussives » | `server.log` d'Ollama : `tg = 2.34 t/s` sur `qwen3:8b` — il déborde sur la RAM |
| | `qwen2.5:7b` sur la même carte : chargement 3,99 s, **56,3 tok/s** (13 tokens / 0,231 s) |

Déchargement mesuré, une fois la génération terminée :

```
POST /api/engine/free-vram {"confirm": true}
  unloaded: ["qwen3:8b"]   errors: []
  avant 7.2 Go utilisés  ->  après 1.4 Go
  nvidia-smi: 1374 MiB   /api/ps: []      (~6,8 Go libres)
```

Tant qu'une génération est en vol, Ollama répond `unloaded` **et garde le modèle** :
c'est ce qui faisait croire que le bouton ne marchait pas.

**Corrections livrées** (`fix/vram-holder`, `a824c94`, gate 3 024 passed) :

- `ollama_spawn.loaded()` lit `/api/ps` ; `engine.status()` expose `holder_note` :
  « Sur la carte : `qwen3:8b` (5,9 Go), tenu(s) par Ollama » ;
- la ligne `Modèle :` dit « (configuré, non chargé) » quand `llama-server` ne tourne
  pas — c'est elle qui a fait croire que Qwen4 occupait la carte ;
- `~/.uh/engine.json` ne déclare plus Qwen4 (sauvegarde `engine.json.bak-20261213`),
  le binaire reste.

**Reste à faire pour que ça ne se reproduise pas** : le filtrage du catalogue et
l'estimation de VRAM *avec le cache de contexte* sont calculés par **UHB** (dépôt
`UHB-Universal-Harness-Backend`). Un 8B Q4 sur 8 Go doit être annoncé « ~2 tok/s »
avant le clic. C'est le prochain chantier, avec sa propre branche et son gate.

---

## 8. Ce que le chantier UHB a livré (même jour)

`feat/vram-aware-routing` @ `d77599d`, `pytest uhb/tests -q` → **590 passed, 9 skipped**.

`uhb/core/memory_envelope.py` :

- `detect_free_vram_mb()` — `shutil.which("nvidia-smi")`, sans shell, borné à 1,5 s,
  `None` si absent (macOS, CI, poste sans NVIDIA) ;
- `estimate_required_vram_mb(poids, contexte=24 000, kv=65 536 o/token)` ;
- `envelope()`/`verdict()`/`audit()` — trois issues nommées (`gpu`, `offload`,
  `unknown`) avec un **débit mesuré** au lieu d'un adjectif ;
- `offload_annotation()` publie `vram_status` et `estimated_tps` sur chaque entrée
  rendue par `machine._public()`, donc avant tout appel au modèle.

Le catalogue ne contenait **pas** `qwen3:8b` : installé sur la machine, il échappait
de ce fait à tout filtrage. Ajouté avec `needs.vram_gb = 11.6`
(10,32 Go de poids + 0,44 Go de cache à 8 000 tokens + marge). La première valeur
essayée (6,7 Go) venait des 5,89 Go *entrés* en VRAM — c'est-à-dire de la trace d'un
débordement, pas d'un besoin ; trois tests préexistants l'ont refusée en le
re-désignant comme « le plus gros qui tient » sur une carte de 8 Go.

**Limite nommée** : UHB mesure la VRAM libre au moment du scan ; la fenêtre de
contexte réellement demandée par le tour ne lui est pas encore transmise. Un 7B à
24 000 tokens est donc annoncé en débordement alors qu'à 8 000 il tient.

## 9. Qwen4 : déplacé, vérifié

```
C:\Models\qwen4\*.gguf  ->  F:\Models\qwen4-archive\
  00001 : 13 386 391 840 octets  sha256 d7d93422…  identique
  00002 : 21 760 487 616 octets                    identique
  diff des deux listes sha256 : aucune différence
```

33,0 Go de modèles hors du disque système, `llama-server.exe` reste en place.
Les fichiers d'origine sont supprimés après vérification des empreintes.
