# Lire la note de qualité

`lint_quality.py` répond à deux questions séparées : **le texte est-il bien fait ?** (une note sur 100) et **quelque chose prouve-t-il qu'il aide ?** (une lettre de A à D). Un skill parfait sur la forme peut ne servir à rien : ne présente jamais la note comme une preuve d'efficacité.

## Sommaire
1. Seuils
2. Les huit critères
3. Les preuves, de A à D
4. Relecture que l'outil ne peut pas faire
5. Remonter la note sans abîmer le skill

## 1. Seuils

| Note | Avis | Suite |
|---|---|---|
| moins de 65 | à reprendre | revoir la conception, pas seulement les phrases |
| 65 à 79 | correct, à améliorer | traiter les cinq priorités affichées |
| **80 à 89** | **bon** | seuil pour livrer |
| 90 et plus | prêt à partager | seuil pour une équipe ou une publication |

**Bloquant quelle que soit la note** : une erreur de `validate_skill.py`, un risque élevé ou critique non expliqué, un « non » à une question ★ de la section 4.

Repère : sur les 54 skills installés sur la machine où le barème a été réglé, la note médiane est d'environ 85. Une note au-dessus de 80 est donc normale, pas exceptionnelle.

```bash
python3 "$FORGERON/scripts/lint_quality.py" <skill> --min 80     # code 1 sous le seuil
python3 "$FORGERON/scripts/lint_quality.py" <skill> --json       # détail complet
```

## 2. Les huit critères

| Critère | Points | Ce qui en fait perdre |
|---|---|---|
| **Déclenchement** | 20 | pas de « quand » (6), description trop courte ou trop longue (5), peu de mots utiles (4), 1re ou 2e personne (3), aucune frontière avec les voisins (2) |
| **Clarté** | 15 | texte à compléter (4), formules vagues (4), pas de sections (4), pas d'étapes ni de listes (3) |
| **Concision** | 15 | plus de 300 lignes (2 à 5), plus de 5 000 tokens (1,5 à 5), longs paragraphes (3), remplissage (2) |
| **Structure** | 15 | liens cassés (4), références atteintes par une autre référence (3), fichiers jamais cités (3), liens sans moment de lecture (3), longues références sans sommaire (2) |
| **Exemples** | 10 | aucun exemple (7, ou 3 s'il y a du code), aucun modèle de sortie ni commande exacte (1,5) |
| **Robustesse** | 10 | aucune vérification du résultat (4), aucun piège (3), rien sur les échecs (3) |
| **Portabilité** | 10 | champs hors standard (4), chemins avec `\` (2), chemins propres à une machine (2), syntaxe de Claude Code (2) |
| **Maintenabilité** | 5 | pas de version (2), scripts sans explication (2), noms de fichiers obscurs (1) |

Pour un skill réservé à Claude Code, ajoute `--profile claude-code` : ses champs propres ne coûtent plus de points. Pour le déclenchement, un skill manuel (`disable-model-invocation: true`) n'est jugé que sur la clarté de sa description. Un corps presque vide (moins de 25 mots) perd 30 points : 10 en clarté, 10 en concision, 10 en structure.

## 3. Les preuves, de A à D

| Lettre | Sens | Pour monter |
|---|---|---|
| **A** | gain mesuré sur la version actuelle, avec des cas gardés pour la fin | refaire la mesure après chaque changement de comportement |
| **B** | tests prêts, mais aucun gain prouvé : pas encore mesuré, seulement probable, ou une mesure qui dit autre chose (le rapport la cite) | lancer les cas gardés (`eval_kit.py prepare <skill> --final`), puis `benchmark.py` ; au moins 6 cas différents |
| **C** | tests partiels | au moins 3 cas avec affirmations, 5 demandes de chaque sorte |
| **D** | aucun test | écrire 3 cas : courant, variante, limite |
| **?** | copie installée dont l'outil ne retrouve pas les tests : preuves inconnues | juger plutôt le dossier où tu travailles sur ce skill |

Une mesure est liée au contenu du skill : dès qu'il change, elle ne compte plus, et la lettre redescend à B, C ou D selon les tests présents. Seuls le numéro de version et le journal peuvent changer sans l'annuler. Revenir au texte mesuré la fait compter à nouveau. Entre plusieurs mesures du même texte, la dernière qui conclut l'emporte : un essai de plus sur un seul cas ne l'efface pas.

## 4. Relecture que l'outil ne peut pas faire

Par toi, puis par l'utilisateur. Un « non » à une question ★ bloque la livraison.

- ★ Le skill corrige-t-il un échec **observé** sans lui, et non un manque imaginé ?
- ★ Chaque action correspond-elle à la description, sans surprise ?
- ★ Chaque fait important a-t-il une source, ou la mention « à vérifier » ?
- Peut-on retirer une phrase sans que l'agent se trompe ? Retire-la.
- Le degré de liberté correspond-il au risque de chaque partie ?
- Les pièges les plus coûteux sont-ils visibles sans ouvrir une référence ?
- Les exemples viennent-ils de cas réels ?
- Une personne qui découvre le sujet comprendrait-elle en une lecture ?

## 5. Remonter la note sans abîmer le skill

Corrige d'abord ce qui bloque, puis les priorités affichées, dans l'ordre. N'ajoute ni faux exemple, ni section vide pour gagner des points : si un critère ne s'applique pas, dis pourquoi et passe à la suite. Deux points perdus et assumés valent mieux qu'un texte gonflé.
