# Maintenance : améliorer, fusionner, découper, versionner

## Sommaire
1. Améliorer sans régresser
2. Fusionner ou découper
3. Conflits de déclenchement
4. Versionnage et CHANGELOG
5. Retirer un skill

## 1. Améliorer sans régresser

```bash
cp -r <skill> <skill>-workspace/skill-snapshot          # ligne de base figée
python3 "$FORGERON/scripts/validate_skill.py" <skill>
python3 "$FORGERON/scripts/lint_quality.py" <skill>
python3 "$FORGERON/scripts/security_audit.py" <skill> --honor-suppressions
python3 "$FORGERON/scripts/find_conflicts.py" --skill <skill>
```

Présente les problèmes ainsi, du plus grave au moins grave :
```markdown
| # | Gravité | Problème | Preuve | Action proposée |
|---|---|---|---|---|
| 1 | bloquant | description sans « quand » | lint : Déclenchement 4/10 | réécrire via l'atelier |
```

Puis :
1. Propose les modifications et montre le **diff** (`diff -ru <skill>-workspace/skill-snapshot <skill>`) avant d'écrire ; attends l'accord sur les changements de fond.
2. Applique, valide, relance les evals dans `iteration-N/` avec `old_skill` (l'instantané) comme ligne de base.
3. **Non-régression** : toute eval qui passait avec l'ancienne version doit passer avec la nouvelle. Une régression bloque la livraison, sauf accord explicite.
4. Version (§4).

Règles :
- Garde `name` et le nom du dossier, sauf demande explicite (sinon les invocations `/nom` et les références cassent).
- Skill installé en lecture seule (plugin, dossier système) : copie-le dans un dossier modifiable, travaille sur la copie, indique où installer le résultat.
- Une amélioration qui allonge le skill doit le justifier par une eval ; essaie aussi de **retirer** des consignes.

## 2. Fusionner ou découper

**Signaux pour découper**
- La description énumère plusieurs domaines sans lien (« PDF, Excel et e-mails »).
- Les evals d'une partie échouent quand une autre partie est chargée (consignes contradictoires).
- SKILL.md dépasse 500 lignes malgré la divulgation progressive.

**Signaux pour fusionner**
- Deux skills se déclenchent ensemble sur la plupart des requêtes.
- `find_conflicts.py` signale une similarité de description élevée.
- L'utilisateur ne sait pas lequel invoquer.

**Procédure**
```
- [ ] 1. Instantané de chaque skill concerné
- [ ] 2. Regrouper toutes leurs evals dans un seul jeu
- [ ] 3. Mesurer la ligne de base : chaque skill d'origine sur ses propres evals
- [ ] 4. Concevoir la nouvelle découpe (une unité de travail cohérente par skill)
- [ ] 5. Réécrire descriptions, en marquant la frontière (« Not for… »)
- [ ] 6. Relancer toutes les evals + tests de déclenchement croisés
- [ ] 7. Garder la nouvelle découpe seulement si elle égale ou dépasse la ligne de base
- [ ] 8. Désinstaller les anciens skills ; noter la migration dans le CHANGELOG
```

## 3. Conflits de déclenchement

```bash
python3 "$FORGERON/scripts/find_conflicts.py"                         # tous les dossiers connus
python3 "$FORGERON/scripts/find_conflicts.py" --skill <skill>         # un skill contre les autres
python3 "$FORGERON/scripts/find_conflicts.py" --roots <dossier> --threshold 0.30
```
Le script signale : même `name` dans deux dossiers (lequel gagne dépend de l'agent) ; descriptions dont la similarité TF-IDF dépasse le seuil ; mots déclencheurs partagés. C'est un indice : confirme par un test de déclenchement réel avec les deux skills installés.

Remèdes, du plus léger au plus lourd : préciser chaque description et marquer la frontière ; limiter un des skills à certains fichiers (`paths`, Claude Code et Cursor) ; le passer en invocation manuelle ; fusionner.

## 4. Versionnage et CHANGELOG

Version semver dans `metadata.version` (le seul emplacement accepté partout) :
| Changement | Version |
|---|---|
| Correction, reformulation sans changement de comportement | patch (1.0.0 → 1.0.1) |
| Nouvelle capacité, nouveau déclencheur, nouvelle référence | minor (1.0.1 → 1.1.0) |
| Comportement modifié, sortie différente, renommage, champ retiré | major (1.1.0 → 2.0.0) |

```bash
python3 "$FORGERON/scripts/bump_version.py" <skill> patch -m "Corrige le déclenchement sur les demandes en français"
python3 "$FORGERON/scripts/bump_version.py" <skill> minor -m "Ajoute la génération de PDF" --dry-run
```
Le script met à jour `metadata.version` et ajoute une entrée datée en tête de `CHANGELOG.md` (format Keep a Changelog). Le CHANGELOG n'est jamais lié depuis SKILL.md : il ne coûte aucun token.

## 5. Retirer un skill
Retire-le quand ses evals passent aussi bien sans lui (le modèle a absorbé son apport), quand un autre skill le couvre, ou quand il nuit à d'autres skills. Avant de supprimer : archive le dossier et note la raison dans le CHANGELOG du skill qui le remplace.
