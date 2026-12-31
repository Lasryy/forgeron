# Fusionner ou découper sans rien perdre

Une fusion ratée ne se voit pas : le nouveau skill a l'air complet, et une règle a disparu. D'où la méthode : l'outil fait la partie mécanique et la preuve, toi le sens, l'utilisateur les choix.

Ne pas fusionner a aussi un coût. Avec deux skills qui font le même travail, un agent en suit surtout un et oublie en silence une bonne partie des règles de l'autre ; écrire « suis A avant B » n'y change presque rien ([étude](https://arxiv.org/abs/2610.25064)).

## Sommaire
1. Faut-il fusionner ?
2. Procédure de fusion
3. Écrire le skill commun
4. Trancher les contradictions
5. Lire `verify`
6. Comparer aux originaux
7. Après la fusion
8. Découper un skill

## 1. Faut-il fusionner ?

`merge_skills.py compare A B…`, le skill principal en premier.

| Avis | Signification | Suite |
|---|---|---|
| **FUSIONNER** | même besoin, demandé avec les mêmes mots | section 2 |
| **REMPLACER** | l'un contient presque tout l'autre | ajoute au plus complet le peu qui manque, retire l'autre |
| **À DÉCIDER** | besoins voisins, une partie du groupe seulement, ou deux langues différentes | demande à l'utilisateur : « les demandez-vous avec les mêmes mots ? » Deux langues : l'outil ne compare que les mots, lis toi-même les deux descriptions |
| **GARDER SÉPARÉS** | besoins différents | marque la frontière dans chaque description (« Pas pour … (voir <l'autre>) ») |

La comparaison est lexicale : elle repère, tu juges. Un seul motif suffit pour garder deux skills séparés :
- ils ne servent jamais dans la même tâche ;
- leurs règles s'opposent, et le contexte ne permet pas de savoir laquelle appliquer ;
- l'un est privé ou sous une licence que l'autre ne peut pas prendre ;
- ensemble, ils chargeraient à chaque usage beaucoup de texte inutile.

Deux skills d'équipes différentes : l'accord des deux équipes passe avant le reste. Un skill tiers : audite-le d'abord ([security.md](security.md)).

## 2. Procédure de fusion

```
Fusion :
- [ ] 1. compare : avis montré à l'utilisateur, accord pour fusionner
- [ ] 2. prepare dans un nouveau dossier
- [ ] 3. Paires du même sujet étiquetées, contradictions tranchées avec l'utilisateur
- [ ] 4. SKILL.md écrit, description comprise
- [ ] 5. verify : 0 erreur, chaque question a sa réponse, chaque abandon sa raison
- [ ] 6. validate_skill, lint_quality, security_audit
- [ ] 7. Tests des originaux passés par le nouveau skill
- [ ] 8. Accord, installation du nouveau, retrait des anciens
```

`merge_skills.py prepare A B --name <nouveau> --out <dossier>` ne touche pas aux originaux. Il crée :
- `<nouveau>/` : fichiers réunis (noms en collision renommés, chemins mis à jour dans le texte), tests et demandes de déclenchement, `sources.json`, licence combinée (les deux textes restent : n'en choisis pas un à la place de l'utilisateur), et un `SKILL.md` à écrire ;
- `<nouveau>-workspace/merge.md` : la fiche de travail. Contradictions repérées, paires du même sujet à comparer, doublons, exemples à remplacer, blocs de code, règles à recopier mot pour mot, fichiers renommés, liens laissés de côté, demandes à relire ;
- `<nouveau>-workspace/merge.json` : toutes les consignes d'origine, tes étiquettes (`labels`) et tes réponses (`decisions`).

Garde le nom de l'un des deux si l'utilisateur l'appelle par son nom : ses habitudes et ses raccourcis continuent de marcher. La version majeure augmente.

Un original n'a pas de dossier `evals/` : dis-le, et écris deux cas pour ses règles les plus chères avant de le retirer. Sans eux, rien ne prouve que le nouveau fait aussi bien.

## 3. Écrire le skill commun

Un bon skill fusionné n'est pas la somme des deux textes.

1. **Règles communes** d'abord, écrites une seule fois. Entre deux versions d'une même règle, garde la plus précise et sa raison. Une règle qui n'en touche aucune autre se recopie mot pour mot : la réécrire ne fait que perdre du sens.
   - **Une règle venue d'un seul skill garde sa condition.** Dans une étape commune, elle s'imposerait à tous les cas : écris « pour une astreinte : … ».
   - **Un titre change le sens.** « Relancer le service sans prévenir » sous « À ne pas faire » devient une consigne sous « Étapes » : écris l'interdiction dans la phrase.
2. **Un tableau d'aiguillage** si les cas diffèrent :

   | Situation | Suis |
   |---|---|
   | le projet a un `CHANGELOG.md` | [section Journal] |
   | l'annonce est destinée aux clients | `references/annonce.md` |

3. **Un exemple neuf, un seul**, qui respecte toutes les règles gardées. Ne recopie pas les anciens : un agent imite l'exemple plus qu'il ne suit les règles, et chacun ne montre que celles de son skill. Deux gabarits à garder demandent deux exemples, un par gabarit : aucun texte ne peut suivre les deux.
4. **Un fichier de référence par cas** quand un cas dépasse environ 50 lignes : chaque usage ne charge que le sien.
5. **Pièges** : réunis-les tous. Ce sont les règles les plus chères à retrouver.
6. **Description** : les mots déclencheurs de tous les originaux, la frontière avec les voisins restants.

## 4. Trancher les contradictions

| Cas | Exemple | Solution |
|---|---|---|
| L'une est périmée | branche `master` / branche `main` | vérifie à la source, garde la vraie |
| Contextes différents | tutoiement interne / vouvoiement client | garde les deux, chacune avec sa condition |
| Préférence d'équipe | guillemets simples / guillemets doubles | demande à l'utilisateur, note son choix |
| Sécurité | confirmer / ne pas confirmer | garde la plus prudente, dis-le |

Présente-les ensemble, une ligne chacune, avec ta recommandation. Garder les deux sans condition laisse l'agent en suivre une seule, sans le dire, et laquelle ne dépend pas de la demande : `verify` le refuse. L'outil ne repère qu'une partie des contradictions. Les autres se trouvent en comparant les règles qui parlent de la même chose : `merge.md` les met côte à côte, même quand elles n'ont aucun mot en commun (« dates en ISO » et « écris 30/12/2026 »).

Donne une étiquette à chaque paire, dans `merge.json`, champ `labels` :

| Étiquette | Sens | Effet dans `verify` |
|---|---|---|
| `contradiction` | on ne peut pas suivre les deux | les garder toutes les deux sans raison est une erreur (M004) ; celle que tu retires demande aussi sa raison |
| `à combiner` | elles se complètent | les deux doivent rester |
| `identique` | même règle, autres mots | l'une peut remplacer l'autre, ses valeurs et ses interdictions restent contrôlées |
| `sans rapport` | simple ressemblance | aucun |

Ajoute les paires que tu trouves toi-même. Plus bas dans la fiche, `≈` signale une règle dont un autre skill parle aussi : relis-les ensemble avant de la recopier.

## 5. Lire `verify`

`merge_skills.py verify <nouveau> --from A B` compare chaque consigne, valeur, fichier, test et mot déclencheur d'origine au résultat. Il signale aussi une consigne que le résultat semble inverser, et réclame la raison du côté que tu écartes dans une contradiction. Il compare les mots, pas le sens : une nuance changée peut lui échapper.

Une interdiction écrite dans un titre (« Jamais », « À ne pas faire ») compte pour chaque ligne de la liste qui suit. Un sommaire ou un historique de version ne pose pas de question : `verify` le montre seulement.

| Code | Perte | Correction |
|---|---|---|
| M017 | **interdiction absente ou inversée** | la remettre. Seul l'utilisateur peut y renoncer |
| M001, M003 | consigne absente ou inversée, valeur perdue | la remettre, ou décider |
| M002 | consigne incertaine : présente, affaiblie, inversée ou absente ? | répondre, en citant la phrase |
| M004 | deux règles opposées gardées | trancher (section 4) |
| M005 | fichier absent ou vidé, lien laissé de côté | le reprendre, ou décider. Pour un lien : recopier ce qu'il désigne si le skill en a besoin |
| M006, M007 | tests ou demandes perdus (la même demande avec d'autres fichiers d'entrée est un autre test) | les reprendre |
| M008 | licence ou avis perdu, dans le résultat ou dans une des parties | les remettre : obligation légale le plus souvent |
| M009 | mots de la description perdus | les remettre s'ils servent à demander le skill |
| M011 | original modifié depuis `prepare` | relire ses changements |
| M012 | ancien nom encore cité | le remplacer |
| M013 | langue différente | la comparaison des phrases ne marche plus : relis règle par règle |
| M014 | consigne répétée dans plusieurs parties, hors interdictions | n'en garder qu'une |
| M015, M016 | aucun exemple, ou anciens exemples recopiés | en écrire un seul, neuf (section 3) |
| M018 | paires sans étiquette | les étiqueter (section 4) |
| M019 | découpage : interdictions présentes dans une seule partie | les recopier dans chaque partie qui peut les enfreindre, ou écrire pourquoi aucune autre ne le peut |

Pour chaque question, `verify` montre la phrase la plus proche dans le résultat, ou celle qui semble dire le contraire. Lis-la, puis réponds dans `merge.json`, champ `decisions`, sous la clé affichée :

```json
{
  "decisions": {
    "release-notes:12": "présent : « Regroupe les entrées par type de changement »",
    "changelog-writer:24": "absent : remplacée par la règle des 72 caractères, choix de l'utilisateur",
    "changelog-writer:31": "accord de l'utilisateur : le dépôt n'a plus de fichier .env",
    "file:changelog-writer/scripts/old_format.py": "ne sert plus depuis la version 3 du format"
  }
}
```

- `présent : « … »` : la phrase citée doit se trouver mot pour mot dans le résultat. Elle est refusée si elle semble dire le contraire. Pour une interdiction ou une demande d'accord, elle doit aussi interdire, ou demander un accord. Compare le sens **et** la raison, pas seulement les mots : le rapport montre les deux phrases côte à côte.
- `affaibli : …`, `absent : …`, ou une raison seule : c'est voulu, et tu dis pourquoi. Une raison vague (« inutile ») est refusée.
- `accord de l'utilisateur : …` : la seule façon de retirer une interdiction, une demande d'accord ou leur valeur. Écris-le seulement s'il a répondu.

Ne réponds jamais pour faire taire l'outil : si tu ne sais pas pourquoi une règle disparaît, remets-la. À la fin, relis la liste « Phrases sans consigne apparente » : une règle s'y cache parfois.

Montre à l'utilisateur la liste des abandons et leurs raisons, pas seulement leur nombre. Ajoute ce que tu as écrit de toi-même : une règle, une valeur ou un exemple qu'aucun des originaux ne contenait.

## 6. Comparer aux originaux

Le nouveau skill doit faire au moins aussi bien que **chaque** original sur ses propres cas :

```bash
python3 "$FORGERON/scripts/eval_kit.py" prepare <nouveau> --baseline old_skill --old <A> --case <cas venus de A>
python3 "$FORGERON/scripts/eval_kit.py" prepare <nouveau> --baseline old_skill --old <B> --case <cas venus de B>
```

Vérifie aussi le déclenchement avec les demandes réunies : `trigger_eval.py <nouveau> <nouveau>/evals/trigger_queries.json`. Relis les demandes négatives signalées dans `merge.md` : ce que A refusait parce que c'était le travail de B est maintenant une demande positive.

Un cas moins bon qu'avant bloque la fusion : corrige, ou garde les skills séparés.

## 7. Après la fusion

- Cherche l'ancien nom partout où il peut être cité : autres skills, `AGENTS.md`, `CLAUDE.md`, règles, hooks, documentation, scripts.
- Avec l'accord de l'utilisateur : `install_skill.py add <nouveau> --agent …`, puis `install_skill.py remove <ancien> --all`, qui garde une copie. `install_skill.py restore <ancien> --all` revient en arrière.
- Ne laisse pas les anciens installés à côté du nouveau : ils prendraient ses demandes.
- Garde `<nouveau>-workspace/` : il explique dans six mois pourquoi une règle a disparu.

## 8. Découper un skill

**Quand** : la description énumère des besoins sans lien ; une partie gêne les tests d'une autre ; `SKILL.md` reste trop long alors que les détails sont déjà dans `references/`. Avant de découper, essaie une référence par cas : un seul skill suffit souvent.

1. `eval_kit.py snapshot <skill>`.
2. Liste les besoins, un par partie. Chaque partie doit se comprendre seule.
3. `init_skill.py` pour chaque partie, puis répartis règles, fichiers, tests et sources.
4. Les règles communes : dans la partie qui s'en sert le plus, ou dans `AGENTS.md` si elles sont courtes et toujours vraies. **Exception** : recopie chaque interdiction et chaque demande d'accord dans toutes les parties qui peuvent l'enfreindre. `verify` nomme celles qui ne sont que dans une seule.
5. Marque la frontière dans chaque description, avec le nom de l'autre partie.
6. `merge_skills.py verify <partie-1> <partie-2> --from <original>` : rien de perdu. Sans `prepare`, il n'y a pas de `merge.json` : crée-le à l'endroit que `verify` affiche, avec tes réponses.
7. `trigger_eval.py` sur chaque partie : une demande ne doit en déclencher qu'une.
