# Entretenir un skill

Fusionner ou découper : [merging.md](merging.md). Savoir s'il faut le garder : [relevance.md](relevance.md).

## Sommaire
1. Améliorer sans rien casser
2. Remettre à jour
3. Raccourcir
4. Séparer deux skills qui se gênent
5. Versions et journal
6. Retirer

## 1. Améliorer sans rien casser

```bash
python3 "$FORGERON/scripts/eval_kit.py" snapshot <skill>          # copie de la version actuelle, point de comparaison
python3 "$FORGERON/scripts/validate_skill.py" <skill>
python3 "$FORGERON/scripts/lint_quality.py" <skill>
python3 "$FORGERON/scripts/security_audit.py" <skill>
python3 "$FORGERON/scripts/sources.py" check <skill> --online
```

Présente les problèmes du plus grave au moins grave :

```markdown
| # | Gravité | Problème | Preuve | Action proposée |
|---|---|---|---|---|
| 1 | bloquant | la description ne dit pas quand l'utiliser | validate W026 | la réécrire |
```

1. Skill déjà installé : travaille sur une copie, **hors des dossiers de skills**, puis réinstalle-la. Sinon, Cursor chargerait aussi les copies faites pour comparer.
2. Montre les changements de fond avant de les écrire, et attends l'accord.
3. Change **peu de choses à la fois** : sinon, impossible de savoir laquelle a compté.
4. Compare avec l'ancienne version : `eval_kit.py prepare <skill> --baseline old_skill`. Un cas qui passait doit encore passer ; une régression bloque la livraison, sauf accord.
5. Augmente la version (section 5). Fais-le en dernier : après la mesure, seuls la version et le journal peuvent changer sans l'annuler.

- Garde le `name` et le dossier : `/nom` et les liens en dépendent.
- Skill en lecture seule (plugin, dossier système) : travaille sur une copie, et dis où l'installer.
- Un défaut signalé par un utilisateur devient d'abord un nouveau cas de test, ensuite une correction.
- Une règle ajoutée doit corriger un échec observé. Essaie aussi d'en **retirer**.

## 2. Remettre à jour

**Un outil a changé de version.** Récupère ses notes de version ou la différence entre les deux versions, puis :
```bash
python3 "$FORGERON/scripts/sources.py" check <skill> --changes notes-de-version.md
```
Le script liste chaque passage du skill, scripts et tests compris, qui cite un nom retiré ou modifié. Traite **toute** la liste, puis relis le reste : il ne connaît que les noms. Un cas gardé pour la fin y figure sans son texte : ne l'ouvre pas, fais-le corriger par un agent neuf.

Dis ensuite à l'utilisateur, en plus de ce que tu as corrigé :
- **ce qui est annoncé pour plus tard**, avec la version ou la date : le script le liste à part. N'applique rien aujourd'hui ;
- **le choix qu'une option retirée laisse ouvert** : deux remplaçants, ou une valeur par défaut qui change. Propose, il tranche ;
- **ce qui change sans changer de nom** : même commande, autre effet.

**Le modèle a changé.** Une règle utile à l'ancien peut gêner le nouveau.
1. Relance les cas sans le skill : ce qui réussit maintenant tout seul n'a plus besoin de consigne.
2. Relance avec le skill privé d'un bloc de consignes à la fois.
3. Garde la version la plus courte qui ne perd rien, et note le modèle et la date dans le journal.

## 3. Raccourcir

Supprime des phrases entières, sans reformuler celles qui restent, dans cet ordre : ce que le modèle sait déjà, les répétitions, les exemples en trop, les cas jamais rencontrés. Garde la procédure, la conduite en cas d'échec, les pièges et les interdits. Puis contrôle :
```bash
python3 "$FORGERON/scripts/merge_skills.py" verify <skill> --from <dossier affiché par snapshot>
```
Chaque règle disparue est nommée : remets-la, ou réponds dans le fichier que le rapport indique (à créer) ; les réponses possibles sont dans [merging.md](merging.md#5-lire-verify). Une interdiction ne part qu'avec l'accord de l'utilisateur.

## 4. Séparer deux skills qui se gênent

`find_conflicts.py --skill <skill>` nomme les voisins proches, les mots communs, ceux que chacun a en propre, et donne deux lignes à compléter pour la description. Garde le « (voir <voisin>) » : c'est à ce nom que l'outil reconnaît la frontière à coup sûr. Sans lui, le besoin doit reprendre les mots du nom du voisin. Ce n'est qu'un indice tiré des textes : confirme avec `trigger_eval.py --mode live --with-installed`.

Remèdes, du plus léger au plus lourd :
1. dire dans chaque description ce que l'un fait et que l'autre ne fait pas ;
2. limiter l'un des deux à certains fichiers (`paths`, Claude Code et Cursor) ;
3. en mettre un en sommeil ([relevance.md](relevance.md#6-faire-le-tri-dans-ses-skills)) ;
4. fusionner.

Deux skills du même nom : selon l'agent, un seul est chargé, ou les deux apparaissent. Renomme ou retire.

## 5. Versions et journal

La version vit dans `metadata.version`, seul emplacement accepté partout.

| Changement | Version |
|---|---|
| correction, reformulation sans effet sur le résultat | patch : 1.0.0 → 1.0.1 |
| nouvelle capacité, nouveau déclencheur | minor : 1.0.1 → 1.1.0 |
| résultat différent, renommage, champ ou option retirés | major : 1.1.0 → 2.0.0 |

```bash
python3 "$FORGERON/scripts/bump_version.py" <skill> minor -m "Ajoute les notes de version en anglais"
```
Le script change `metadata.version` et ajoute une entrée datée en tête de `CHANGELOG.md`. Une `version` écrite hors de `metadata` est refusée : déplace-la d'abord. Ce journal n'est jamais lié depuis `SKILL.md` : il ne coûte rien à l'usage.

## 6. Retirer

Suis la fin de [relevance.md](relevance.md#6-faire-le-tri-dans-ses-skills). `install_skill.py remove` garde une copie. Cherche ensuite le nom du skill dans les autres skills, `AGENTS.md`, `CLAUDE.md`, les hooks et les scripts : un appel vers un skill absent échoue sans bruit.
