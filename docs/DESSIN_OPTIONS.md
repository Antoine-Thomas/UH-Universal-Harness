# Dessiner : quatre voies, et ce qu'on peut en dire sans mentir

Note de conception, 01/12/2026. **Aucun code.** Les chiffres marqués « non mesuré »
n'ont pas été mesurés sur cette machine ; les autres portent leur source.

Machine de référence : RTX 3070 Ti, **8 Go** de VRAM, 64 Go de RAM.
`nvidia-smi` au 01/12 à 23:30 : 6 856 Mio libres, chat non chargé. Le plan vocal
théorique réserve 5 Go au chat (`uh/voice_plan.py:44`, palier `xl`) et annonce donc
« ~3 Go libres » : c'est une **estimation**, pas la mesure.

Constat C7 : le rendu procédural ressemble à un renard, le modèle annonce
« VRAM ~145 Mo » alors que le calcul est numpy sur CPU. Ce chiffre n'a été mesuré
nulle part : c'est une phrase de modèle, jamais une mesure.

## Les quatre voies

| Voie | Qualité | Temps | VRAM | Risque | Licence |
| --- | --- | --- | --- | --- | --- |
| 1. Stylisation/vectorisation locale d'après une référence (palette k-means, contours, vtracer/potrace) | **non mesuré** (`vtracer`, `potrace`, `skimage`, `cv2` absents du venv) | non mesuré | 0 (CPU) | ressemblance médiocre, dépend de la référence | celle de la référence : **dérivable seulement** (CC0, domaine public, BY, BY-SA) ; ND et NC exclus |
| 2. Cloudflare Workers AI (déjà dans UH, « gratuit, non configuré ») | **non mesuré** (aucune génération réelle faite) | non mesuré | 0 local | l'image et le prompt sortent de la machine ; panne du fournisseur ; quota | sortie du modèle : conditions Cloudflare (à lire avant monétisation) ; aucune référence copiée |
| 3. Diffusion locale (SD1.5 / SDXL-Turbo quantisé) | non mesuré (`torch`, `diffusers` absents) | non mesuré | SD1.5 ~2-3 Go fp16 ; SDXL-Turbo ~4-5 Go (**valeurs de fiche, non mesurées ici**) | sur 8 Go avec le chat chargé, ne tient pas ; installation = téléchargement de plusieurs Go | poids du modèle (licence à vérifier par modèle) |
| 4. Ne pas dessiner, et le dire | — | — | 0 | aucun | aucune |

### 1. Stylisation locale déterministe

Chaîne : référence libre → palette (k-means) → contours (seuillage/Sobel) →
vectorisation (`vtracer` ou `potrace`) → SVG/PNG. Déterministe, testable, aucun
modèle. Le résultat est une **stylisation d'après une référence**, jamais une photo.

Ce qu'il faut installer pour mesurer : `vtracer` (roue Python) ou le binaire
`potrace`. Aucun des deux n'est présent : la qualité annoncée serait une invention.

### 2. Cloudflare Workers AI

Faits de la documentation officielle (page *Pricing*, consultée le 01/12) :

- 10 000 Neurons par jour gratuits (plan Workers Free), puis 0,011 $ / 1 000
  Neurons ; remise à zéro à 00:00 UTC ;
- modèles d'image facturés à la tuile 512×512 et au pas : `flux-1-schnell`
  4,80 Neurons/tuile + 9,60 Neurons/pas ; `flux-2-klein-4b` 5,37 en entrée +
  26,05 en sortie ; `flux-2-klein-9b` 1 363,64 Neurons par premier mégapixel ;
  `lucid-origin` 636/tuile + 12/pas ; `phoenix-1.0` 530/tuile + 10/pas ;
- dépasser le quota **fait échouer la requête**, ce n'est pas une limitation douce.

Calcul (arithmétique officielle, pas une mesure) : 1024×1024 = 4 tuiles, 8 pas →
4 × 8 × 9,60 + 4 × 4,80 = **326,4 Neurons** par image, soit **~30 images/jour** sur
l'allocation gratuite. Une source secondaire (blog, 03/11) mesure 326,4 et signale
que `flux-1-schnell` n'accepte pas `seed` : **non vérifié sur la doc officielle**,
donc à confirmer avant de coder.

Le consentement cloud que UH demande déjà (`uh/router/policy.py`) couvre le départ
du prompt. Pour FLUX.1 schnell (`@cf/black-forest-labs/flux-1-schnell`), Cloudflare
documente une garantie Zero Data Retention : en inférence standard, sans
fonctionnalité avec état, les entrées et sorties ne sont pas conservées après la
réponse et ne servent pas à l'entraînement. Cette garantie ne couvre pas ce que l'on
active soi-même (logs, cache ou AI Gateway, stockage R2/KV/Durable Objects/Vectorize,
traitements asynchrones ou avec état), ni les exceptions légales et opérationnelles ;
des métadonnées de service sont conservées à part. UH doit donc distinguer la garantie
du fournisseur de la configuration effective des services utilisés.

### 3. Diffusion locale

Rien n'est installé. Toute promesse de qualité serait inventée. Si la voie est
retenue : le profil machine G19 décide (VRAM libre mesurée, pas la fiche), le
téléchargement est **demandé** (jamais silencieux), et un modèle qui ne tient pas
n'est pas proposé. Sur 8 Go avec un chat qui prend 2,5 à 5 Go, SDXL-Turbo est hors
portée ; SD1.5 quantifié est la seule candidate, qualité à mesurer.

### 4. Ne pas dessiner

La voie honnête quand aucune des trois autres n'est mesurée : le dire, proposer
« cherche une photo » (avec le sujet de l'utilisateur), et laisser le dessin
procédural comme ce qu'il est — une illustration de code, étiquetée comme telle.

## Règles (valables pour toutes les voies)

1. **Licences dérivables seulement** : CC0, domaine public, CC BY, CC BY-SA. ND et
   NC exclus par défaut (« recopier » une ND crée une œuvre dérivée).
2. **Attribution conservée dans le fichier produit** (auteur, licence, URL source),
   pas seulement dans l'interface.
3. **Image téléchargée = donnée non fiable** : aucune instruction exécutée depuis
   l'image ou ses métadonnées ; type décidé par les octets (PNG/JPEG/WebP, pas de
   SVG), plafond de taille, pas de cookie.
4. **Un modèle de vision n'est requis que si on prétend « voir »** ; sinon, on ne
   décrit pas l'image.
5. **Étiquette toujours honnête** : « stylisé d'après … », « généré par … », jamais
   « photo » quand ce n'en est pas une.

## Décision à prendre (Thomas)

Voie 1 seule (locale, déterministe), voie 2 (cloud, quota gratuit, consentement),
voie 3 (locale, lourde, après mesure), ou voie 4 (ne pas dessiner). Aucune ligne de
code avant ce choix.
