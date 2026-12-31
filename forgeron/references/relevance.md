# Juger la pertinence d'un skill

Un skill coûte à chaque conversation (sa description est lue même quand il ne sert pas) et peut détourner l'agent. Il doit donc apporter quelque chose que l'agent n'a pas, assez souvent, sans gêner les autres. Sur un sujet que le modèle maîtrise déjà, il fait plutôt baisser les résultats : −1,3 à −4,2 points pour 31 skills publics de développement web ([étude](https://arxiv.org/html/2608.23067v1)).

## Sommaire
1. Choisir la bonne forme
2. Évaluer une idée
3. Évaluer un skill : le barème
4. Lire l'avis
5. Ce que l'outil ne voit pas
6. Faire le tri dans ses skills

## 1. Choisir la bonne forme

Deux questions tranchent : **qui décide que ça s'exécute**, et **quelle garantie faut-il** ?

| Mécanisme | Qui décide | Garantie | Choisis-le quand… |
|---|---|---|---|
| Consigne dans la conversation | l'utilisateur, une fois | aucune réutilisation | le besoin ne reviendra pas |
| `AGENTS.md`, `CLAUDE.md` | toujours présent | lu, pas garanti | règle courte, vraie dans tout le projet |
| **Skill** | le modèle, ou l'utilisateur par son nom | lu, pas garanti | méthode ou savoir métier, avec fichiers, utile dans certaines tâches |
| Skill manuel | l'utilisateur, par son nom | part quand il l'appelle | action à effet de bord : déploiement, envoi |
| Sous-agent | le modèle ou l'utilisateur | contexte séparé | travail long ou bruyant à tenir hors de la conversation |
| Connecteur MCP | le modèle, en appelant l'outil | accès réel | lire ou agir dans un service externe |
| Hook | le programme, à chaque événement | certaine, peut bloquer | cela doit arriver **à chaque fois**, ou être **empêché** |
| Plugin | l'utilisateur l'installe | distribution | livrer ensemble skills, hooks et connecteurs |

- « À chaque commit », « jamais », « bloquer » : c'est un hook. Un skill, même en majuscules, peut être sauté. Pars des modèles de [hooks.md](hooks.md) : un hook mal déclaré ne bloque rien, sans le dire. À l'inverse, « toujours dans le même format » décrit un bon skill.
- Il manque un accès : c'est un connecteur, avec parfois un skill qui enseigne à bien s'en servir.
- Une à trois lignes toujours vraies : `AGENTS.md`. Claude Code le lit s'il n'y a pas de `CLAUDE.md` (depuis la 2.1.277) ; s'il y en a un, écris-y `@AGENTS.md`.
- Ces formes se combinent quand chacune fait autre chose : le skill enseigne la méthode, le hook contrôle à la fin. Pour une seule règle, une seule forme.

Annonce-le simplement : « Pour que ce soit fait à chaque fois, un hook est plus sûr qu'un skill, que l'agent peut oublier. Je vous le prépare ? »

## 2. Évaluer une idée

`relevance.py --idea "<l'idée, avec les mots de l'utilisateur>"` cherche ce qui existe déjà et propose :

| Avis | Suite |
|---|---|
| **CRÉER** | continue le parcours A |
| **COMPARER D'ABORD** | ouvre le skill proche : le compléter coûte moins cher qu'en ajouter un |
| **AMÉLIORER L'EXISTANT** | parcours B sur ce skill. Lis aussi la « forme conseillée » : si c'est un hook, le skill seul ne garantit rien |
| **AUTRE FORME** | section 1 |

L'outil compare des mots. Il nomme sans les comparer les skills écrits dans une autre langue, ou dans une langue qu'il ne reconnaît pas : relance avec l'idée écrite dans leur langue, ou lis leur description toi-même.

Il reste quatre questions, à poser seulement si la conversation n'y répond pas :
1. La tâche revient-elle souvent ? Une seule fois : pas de skill.
2. Que rate l'agent aujourd'hui sans aide ? Rien : pas de skill. Pas sûr : fais l'essai maintenant, sur un cas réel.
3. Qu'est-ce que vous savez et que l'agent ne peut pas deviner ?
4. Avez-vous un exemple réussi ?

## 3. Évaluer un skill : le barème

`relevance.py <skill>` note six critères sur 100 et dit **comment** il connaît chacun.

| Critère | Points | Mesuré par | Sinon |
|---|---|---|---|
| Besoin | 25 | usages enregistrés par Claude Code | déclaré : `--need daily\|weekly\|monthly\|rare\|once` |
| Gain | 30 | `benchmark.py`, avec et sans le skill | déclaré : `--knows no\|partly\|yes` ; estimé d'après le texte, 18 points au plus |
| Déclenchement | 20 | `trigger_eval.py --mode live`, avec au moins 5 demandes de chaque sorte | estimé d'après tes demandes de test, 16 points au plus, ou d'après la forme de la description, 14 au plus |
| Unicité | 10 | — | estimé d'après les mots communs avec les autres skills |
| Coût | 10 | taille du texte et de la description | — |
| Fraîcheur | 5 | âge des sources, `sources.py check` | estimé, s'il n'a pas de registre |

- Un critère **inconnu** ne compte pas : la note porte sur le reste. Une note haute avec le besoin et le gain inconnus ne vaut pas grand-chose ; dis-le.
- Tant que le gain n'est pas mesuré, la note s'affiche avec une **fourchette** : « 62/100 (entre 41 et 78 selon le gain réel) ». Donne toujours la fourchette avec la note.
- La note de **déclenchement** suit la moyenne de deux taux : les demandes à prendre et celles à laisser. Un skill mesuré qui ne part jamais n'a donc aucun point, même s'il se tait vingt fois à raison. Avec moins de 5 demandes d'une sorte, l'essai ne compte pas comme une mesure : il peut seulement baisser l'estimation.
- L'estimation du gain compte ce qui se repère dans le texte : valeurs, formats, noms de fichiers, corrections d'une habitude. L'outil ne sait pas ce que l'agent devinerait seul, et une règle maison écrite en mots simples (« appelle Nadia d'abord ») lui échappe. C'est un indice, pas une preuve : dans une étude sur 62 skills, des notes de ce genre ne prédisaient pas le gain réel.
- Les usages viennent de `~/.claude.json`, un fichier non documenté de Claude Code, moins les appels provoqués par `trigger_eval.py --mode live`. Ils ignorent les autres agents : pour un skill que Claude Code ne voit pas, le besoin reste inconnu.

Preuves, de A à D : **A** gain mesuré sur la version actuelle ; **B** tests prêts, mais aucun gain prouvé ; **C** tests partiels ; **D** aucun test. Un skill installé par Forgeron n'emporte pas ses tests : l'outil lit ceux du dossier d'où il vient, tant que le texte est le même. Sinon, il écrit **?** : preuves inconnues.

## 4. Lire l'avis

| Avis | Quand | Action |
|---|---|---|
| **GARDER** | gain mesuré, ou pas de gros défaut dans le texte | rien si le gain est mesuré ; sinon, seul un essai avec et sans dira s'il sert |
| **AMÉLIORER** | mal déclenché, trop lourd, périmé, ou sans effet mesuré | parcours B, en commençant par le défaut cité |
| **FUSIONNER** | un autre skill plus fort répond à la même demande | trois questions : même demande ? même résultat attendu ? l'un remplacerait-il l'autre ? Trois « oui » : parcours D. Sinon, précise leur frontière (« Pas pour … (voir <voisin>) ») |
| **MESURER D'ABORD** | le texte n'apporte presque rien de visible | quelques cas avec et sans, puis décide |
| **RETIRER** | mesuré ou déclaré inutile, gênant, jamais utilisé alors qu'il est installé depuis 90 jours, ou besoin unique | section 6 |

Une mesure l'emporte sur le reste, mais « aucun gain » ne dit pas toujours la même chose :

| Le benchmark dit | Ce que ça signifie | Avis |
|---|---|---|
| déjà acquis | l'agent réussit aussi bien sans | retirer, après avoir vérifié que les cas testent les règles propres au skill |
| échec des deux côtés | 40 % de réussite au plus, avec et sans | revoir le skill ou les cas, jamais retirer |
| aucun gain | le skill ne change rien alors qu'il reste de la marge | vérifier qu'il est lu et suivi |
| régression | le skill gêne | retirer ; s'il sert souvent, le désactiver le temps de corriger |

Cet avis ne vaut que pour l'agent et le modèle mesurés : d'un modèle à l'autre, il s'inverse pour 14 à 23 % des skills ([étude](https://arxiv.org/html/2610.32322)).

## 5. Ce que l'outil ne voit pas

Ouvre le skill avant de suivre « RETIRER » ou « FUSIONNER ». Garde-le si l'une de ces raisons tient :
- il sert rarement, mais l'erreur coûte cher (incident, clôture annuelle, obligation légale) ;
- il sert dans un autre agent que Claude Code ;
- il est appelé par un autre skill, ou chargé par un hook au début de chaque session : Claude Code ne compte alors aucun usage (pour un skill manuel, l'outil le sait et dit le besoin inconnu) ;
- il contient des interdits ou des garde-fous qui n'existent nulle part ailleurs (l'outil les compte) ;
- il est récent : moins de 30 jours ne permettent pas de juger l'usage.

À l'inverse, méfie-toi d'un « GARDER » sur un skill que l'utilisateur ne reconnaît pas : demande-lui à quoi il sert.

## 6. Faire le tri dans ses skills

1. `relevance.py --installed` classe tout, les décisions à prendre en premier. Il nomme aussi les skills dont la description risque de ne plus être montrée : Claude Code réserve 1 % de sa fenêtre à la liste, puis retire en entier la description des moins utilisés. Un skill sans description visible ne part presque plus seul. Il signale enfin ceux dont la description demande plutôt un hook ou une règle permanente (« autre forme à envisager ») : l'avis ne change pas, propose l'autre forme à l'utilisateur.
2. Lis chaque skill à retirer, fusionner ou mesurer. Applique la section 5.
3. Demande la fréquence d'usage de ceux dont le besoin est inconnu, en une seule question.
4. Présente le tableau, sans rien changer :

   | Skill | Avis | Note | Pourquoi | Ce que je propose |
   |---|---|---|---|---|
   | `json-helper` | retirer | 22 | mesuré : l'agent réussit aussi bien sans lui | retrait, copie gardée |
   | `invoice-maker` | fusionner | 41 (entre 38 et 70) | même demande que `acme-invoices`, qui a le gabarit et la TVA ; lui seul gère les avoirs | fusion dans `acme-invoices`, avec la partie sur les avoirs |

   Pour deux skills à réunir ou à séparer, dis ce que **chacun** apporte : c'est ce que l'utilisateur doit savoir pour décider.

5. Après accord, une action à la fois, de la plus légère à la plus forte :
   - **en sommeil** (Claude Code) : `"skillOverrides": {"<nom>": "name-only"}` dans `~/.claude/settings.json` (le nom reste visible, la description ne coûte plus rien), ou `"off"`. Le menu `/skills`, touche Espace puis Échap, ne l'écrit que pour le projet ouvert. Rien n'est modifié dans le skill ;
   - **retiré** : `install_skill.py remove <nom> --all` garde une copie, `restore <nom> --all` la remet ;
   - **skill de plugin** : `/plugin` désactive le plugin entier, pas un seul de ses skills.
6. Termine par le résultat : skills en moins, caractères de description en moins à chaque message.
