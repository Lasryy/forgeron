# Grille de qualité (/100)

`lint_quality.py` calcule automatiquement la note : 10 critères notés sur 10. Les contrôles sont déterministes, donc reproductibles. Ils restent des **indices** : la revue humaine du §3 est obligatoire avant de partager un skill.

## Sommaire
1. Seuils et conditions bloquantes
2. Les 10 critères et leurs points
3. Revue de jugement (non automatisable)
4. Lire le rapport et remonter la note

## 1. Seuils et conditions bloquantes

| Note | Verdict | Action |
|---|---|---|
| < 70 | À reprendre | revoir conception et rédaction |
| 70–79 | À corriger | traiter les suggestions avant livraison |
| **80–89** | **Livrable** | seuil minimal pour livrer |
| ≥ 90 | Référence | seuil pour un skill partagé à une équipe ou publié |

**Bloquant quelle que soit la note** : une erreur de `validate_skill.py` ; un constat de sécurité **critique**, ou **élevé** non justifié ; un « non » à une question marquée ★ de la revue de jugement.

```bash
python3 "$FORGERON/scripts/lint_quality.py" <skill> --min 80          # code 1 si la note est sous le seuil
python3 "$FORGERON/scripts/lint_quality.py" <skill> --json            # détail machine
```

## 2. Les 10 critères et leurs points

**1. Déclenchement (description)**
| Pts | Contrôle |
|---|---|
| 2 | longueur 100–1 024 caractères (1 pt si 50–99) |
| 2 | ni 1re ni 2e personne |
| 3 | clause « quand » (Use when, À utiliser quand, Lorsque…) |
| 1 | première phrase ≤ 250 caractères et porteuse (≥ 5 mots de contenu) |
| 1 | vocabulaire riche (≥ 15 mots de contenu distincts) |
| 1 | commence par un verbe à la 3e personne (Creates, Génère…) |

**2. Clarté**
| Pts | Contrôle |
|---|---|
| 3 | au moins 3 sections `##` (1 pt par section) |
| 2 | aucun marqueur laissé (`[À COMPLÉTER`, `TODO`, `TBD`, `FIXME`, `{{…}}`) |
| 2 | au moins une liste numérotée ou une checklist |
| 3 | aucune formule vague (« de manière appropriée », « bonnes pratiques », « as needed »…) ; 1 pt si 1–2 |

**3. Concision**
| Pts | Contrôle |
|---|---|
| 4 | corps ≤ 300 lignes (2 pts si ≤ 500) |
| 3 | ≤ 3 000 tokens estimés (1 pt si ≤ 5 000) |
| 2 | aucun paragraphe de prose de plus de 6 lignes (1 pt si un seul) |
| 1 | aucune formule de remplissage (« comme vous le savez », « il est important de noter »…) |

**4. Structure**
| Pts | Contrôle |
|---|---|
| 2 | aucun lien cassé |
| 2 | références à un seul niveau (aucune chaîne) |
| 2 | sommaire dans les références de plus de 100 lignes |
| 2 | aucun fichier orphelin |
| 2 | liens vers les références accompagnés du moment où les lire (≥ 60 % ; 1 pt si ≥ 30 %) |

**5. Exemples**
| Pts | Contrôle |
|---|---|
| 4 | au moins un exemple identifiable (section Exemple ou paire Entrée/Sortie) |
| 3 | au moins deux exemples |
| 3 | au moins un bloc de code ou de gabarit |

**6. Robustesse**
| Pts | Contrôle |
|---|---|
| 3 | boucle de rétroaction (valider, vérifier, relancer, jusqu'à…) |
| 3 | section Pièges / Gotchas / Cas limites |
| 2 | checklist `- [ ]` ou liste d'au moins 3 étapes numérotées |
| 2 | traitement des échecs (« si … échoue », « en cas d'erreur », « if … fails ») |

**7. Sécurité** — 10 − 10 × critiques − 5 × élevés − 1 × moyens (minimum 0), d'après `security_audit.py`. Les suppressions déclarées sont honorées pour ton propre skill.

**8. Portabilité**
| Pts | Contrôle |
|---|---|
| 3 | frontmatter limité aux 6 champs du standard (1 pt avec le profil `claude-code`) |
| 2 | aucun chemin avec `\` |
| 2 | aucun chemin absolu propre à une machine |
| 2 | aucune syntaxe propre à Claude Code dans le corps (sauf profil `claude-code`) |
| 1 | scripts appelés via leur interpréteur |

**9. Testabilité**
| Pts | Contrôle |
|---|---|
| 4 | `evals/evals.json` avec ≥ 3 cas (2 pts si ≥ 1) |
| 2 | assertions présentes |
| 3 | requêtes de déclenchement : ≥ 5 positives et ≥ 5 négatives (1 pt si le fichier existe) |
| 1 | prompts réalistes (longueur moyenne ≥ 60 caractères) |

**10. Maintenabilité**
| Pts | Contrôle |
|---|---|
| 3 | `metadata.version` en semver |
| 2 | `CHANGELOG.md` présent |
| 1 | `license` renseignée |
| 2 | noms de fichiers descriptifs (pas de `doc1`, `untitled`, `new`, `temp`) |
| 2 | chaque script Python a une docstring et un `--help` (argparse) ; 2 pts d'office sans script |

## 3. Revue de jugement (non automatisable)

À faire par l'agent puis par l'utilisateur. Chaque « non » se corrige ou se justifie ; un « non » à une question ★ bloque la livraison.

- ★ Le skill comble un **manque observé** chez l'agent (evals sans skill) plutôt qu'un manque imaginé ?
- ★ Chaque action du skill est cohérente avec sa description (aucune surprise) ?
- ★ La description déclenche sur les requêtes positives et pas sur les quasi-pièges (`trigger_eval.py`) ?
- Le contenu vient d'une expertise réelle (exemples, corrections, documents) ?
- Chaque phrase passerait le test « l'agent se tromperait-il sans elle ? » ?
- Le degré de liberté de chaque partie correspond à sa fragilité ?
- Les pièges les plus coûteux sont en haut ou dans la section Pièges ?
- Les exemples sont réalistes, et non des cas d'école ?
- Les evals avec skill battent la ligne de base sur la qualité, à un coût raisonnable ?
- Un nouveau venu comprendrait le skill en le lisant une fois ?

## 4. Lire le rapport et remonter la note

Le rapport donne, pour chaque critère, les points obtenus, la raison de chaque point perdu et une suggestion. Traite d'abord les critères bloquants (validation, sécurité), puis les plus gros écarts.

Remonter la note **ne doit jamais** dégrader le skill : n'ajoute pas un faux exemple pour gagner 3 points. Si un contrôle ne s'applique pas (un skill de style sans script, par exemple), justifie l'écart et passe à la suite.
