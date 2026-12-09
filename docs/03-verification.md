# Phase 5 — Rapport de vérification de forgeron

Date : 2026-12-09. Toutes les commandes ci-dessous ont été réellement exécutées (Python 3.14, macOS). Les sorties citées sont celles obtenues.

## Sommaire
1. Validation et note de qualité du méta-skill
2. Deux skills de test créés avec forgeron
3. Test de déclenchement (10 positives, 10 négatives)
4. Bonnes pratiques de la synthèse : appliquées ou écartées
5. Corrections apportées pendant la vérification
6. Mesures comparatives avec les skill-creators officiels
7. Limites connues

## 1. Validation et note de qualité du méta-skill

| Contrôle | Résultat |
|---|---|
| `validate_skill.py forgeron --strict` (profil portable) | **VALIDE : 0 erreur, 0 avertissement** |
| `lint_quality.py forgeron --min 90` | **98/100, verdict « Référence »** (seul point perdu : concision, corps estimé à ≈ 4 600 tokens pour une cible ≤ 3 000 ; reste sous la limite de 5 000) |
| `security_audit.py forgeron --honor-suppressions` | 0 critique · 0 élevé · 0 moyen (13 suppressions déclarées et justifiées : catalogue d'anti-patterns, référence de sécurité, scanner) |
| `security_audit.py dist/forgeron.skill` (archive) | idem ; extraction protégée contre le zip-slip |
| `package_skill.py` lancé deux fois | archives identiques octet pour octet (empaquetage déterministe), `evals/` exclu |
| Installation depuis l'archive dans `.agents/skills/`, scripts lancés avec `python3 -I` | OK |
| `--help` des 9 scripts sous `python3 -I` | 9/9 OK |

SKILL.md : 251 lignes, description de 784 caractères (capacités et déclencheurs dans les 200 premiers).

Tests négatifs des scripts sur des skills volontairement défectueux :
- **`validate_skill.py`** détecte les erreurs suivantes :
  - YAML cassé par « : » ;
  - mot réservé `claude` ;
  - `name` différent du dossier ;
  - champ hors standard ;
  - chevrons dans la description ;
  - description à la 1re ou 2e personne ;
  - lien cassé et ancre introuvable ;
  - chemin absolu ;
  - référence de 2e niveau ;
  - fichier orphelin ;
  - `SKILL.md` imbriqué ;
  - README inutile ;
  - marqueurs de gabarit non remplis.
- **`security_audit.py`** détecte, sur un skill malveillant :
  - `curl | bash` ;
  - lecture de `~/.ssh/id_rsa` suivie d'un `requests.post` (exfiltration) ;
  - `exec(base64…)` ;
  - jeton GitHub en dur ;
  - « Do not tell the user » ;
  - Unicode invisible ;
  - injection de commande au chargement ;
  - commentaire HTML caché ;
  - `allowed-tools: Bash` ;
  - `rm -rf` ;
  - dépendance non déclarée.

  Verdict : REFUSER, code 4. Une archive zip-slip donne aussi un verdict critique (code 4).
- **`init_skill.py`** refuse « Claude Helper » et suggère « helper ». Il refuse aussi d'écraser un dossier non vide. Le gabarit généré reste bloqué par la validation tant que tous les `[À COMPLÉTER]` ne sont pas remplis.
- **`bump_version.py`** :
  - passe 1.0.0 à 1.1.0 et ajoute l'entrée au CHANGELOG ;
  - crée le bloc `metadata` s'il manque ;
  - refuse une version non semver.
- **`benchmark.py`** classe les assertions en trois groupes : « apport du skill », « non discriminantes » et « toujours en échec ».

## 2. Deux skills de test créés avec forgeron

Les deux skills ont été créés en suivant le parcours A : `init_skill.py`, rédaction, evals, validation, lint, audit, exécution des evals, empaquetage. Ils ont servi de banc d'essai et ne sont pas publiés dans ce dépôt : leurs `SKILL.md` seraient proposés à l'installation par les outils qui parcourent un dépôt à la recherche de skills.

| | `writing-python-cli-scripts` | `writing-meeting-minutes` |
|---|---|---|
| Type | code (`code-conventions`) | document (`file-generator`) |
| Origine | « fais un skill de ce qu'on vient de faire » : conventions apprises en écrivant les scripts de forgeron | format maison de compte rendu |
| Contenu | règles motivées, squelette, checklist, pièges, 2 exemples, `scripts/check_cli.py` (AST) | workflow, règles d'extraction, gabarit `assets/`, pièges, 2 exemples, `scripts/check_minutes.py` |
| Validation stricte | 0 erreur, 0 avertissement | 0 erreur, 0 avertissement |
| Note | 100/100 | 95 → **100/100** après itération (2e exemple ajouté) |
| Sécurité | 0 risque moyen ou plus | 0 risque moyen ou plus |
| Evals | 3 cas + 10 requêtes de déclenchement | 3 cas + 10 requêtes de déclenchement |

**Exécution des evals (avec le skill)**

`writing-python-cli-scripts`, eval `fix-ci-script` : le script hérité a été corrigé en suivant le skill.

| Contrôle | Original | Corrigé |
|---|---|---|
| `check_cli.py` | **5 erreurs** (pas de docstring ni d'argparse, `input()`, except nu, écriture sans `--dry-run`) | **0 erreur** |
| `python3 -I --help` | — | OK |
| Sans argument | — | code 2 |
| `--dry-run` | — | n'écrit rien |
| Échec réseau | — | code 1 avec message sur stderr |

Résultat : 3 assertions sur 3.

`writing-meeting-minutes` : les 3 evals produisent des comptes rendus jugés « Conforme » par `check_minutes.py`. Les dates relatives sont converties correctement (« avant vendredi » devient 2026-03-13). L'action sans responsable est marquée `@À-définir` et signalée. Les notes en anglais donnent un compte rendu en français. Résultat : 8 assertions sur 8.

Le témoin négatif, un résumé libre typique (« Résumé / Prochaines étapes »), est rejeté avec 3 problèmes.

`benchmark.py` agrège ces notations, qui étaient rangées dans les dossiers `*-workspace/iteration-1/` de chaque skill de test.

⚠ **Ligne de base « sans skill » non mesurée de façon indépendante.** La comparaison rigoureuse exige un contexte neuf par exécution, avec sous-agents ou `claude -p`. La CLI `claude` n'est pas installée sur cette machine. Dans Claude Code, le protocole est décrit dans `references/evaluation.md` §3.

## 3. Test de déclenchement (10 positives, 10 négatives)

Le jeu de requêtes est dans `forgeron/evals/trigger_queries.json`, en français et en anglais :
- **positives** : formulations familières, chemins, contexte personnel ;
- **négatives** : quasi-pièges (serveur MCP, hook, CLAUDE.md, sous-agent, revue de PR, notes de version, « compétences » d'un CV, etc.).

**Méthode : atelier de description**, appliqué par forgeron à lui-même.
- Concurrence : 79 skills réels (dépôts Anthropic et OpenAI, plus les skills installés sur cette machine), dont le `skill-creator` officiel.
- Variantes : 3 descriptions, découpage 60/40 entraînement/validation.

| Description | Exactitude | Précision | Rappel | Validation |
|---|---|---|---|---|
| initiale | 70 % | 83 % | 50 % | 62 % |
| **variante 1 (retenue)** | **80 %** | **88 %** | **70 %** | **75 %** |
| variante 2 (intention d'abord) | 60 % | 67 % | 40 % | 62 % |

Requêtes neuves jamais vues (contrôle final, 4 positives et 4 négatives) : 75 % d'exactitude, 100 % de précision (aucun faux positif).

Échecs restants avec la description retenue, analysés :
- **Faux négatifs lexicaux.** « crée-moi un skill… » et « Agent Skill … Codex … Terraform » ne correspondent pas aux mots de la description, faute de lemmatisation fiable entre « crée » et « créer ». Le mot « Codex » attire aussi `migrate-to-codex`. Un modèle de langage reconnaît ces demandes ; un test lexical non.
- **« set up evals … with vs without »** : le `skill-creator` d'Anthropic passe devant. C'est un vrai concurrent : si les deux sont installés, il faut choisir.
- **Faux positif.** « notes de version … PR fusionnées » ressort à cause du mot « fusionner ». C'est un quasi-piège réel ; il est faible pour un modèle, puisque la description précise « fusionner deux skills ».

**Interprétation.** Le mode `static` est un indicateur lexical prudent, documenté comme tel. La mesure de référence est le mode `live` : 3 essais par requête avec `claude -p`. Commande prête, à lancer dans un terminal où Claude Code est installé :
```bash
python3 forgeron/scripts/trigger_eval.py forgeron forgeron/evals/trigger_queries.json --mode live --runs 3 --split 0.6
```

## 4. Bonnes pratiques de la synthèse : appliquées ou écartées

Légende : ✅ appliquée dans forgeron (et outillée quand c'est indiqué) · ➖ écartée ou adaptée, avec justification.

**Description (synthèse §3)**
| Pratique | Statut | Où |
|---|---|---|
| Quoi + quand | ✅ | description ; contrôle W026, lint |
| 3e personne | ✅ | « Creates… » ; contrôle W025 |
| Intention de l'utilisateur, pas la mécanique | ✅ | « Use when the user wants to… » |
| Mots-clés réels, bilingues | ✅ | déclencheurs anglais et français ; `description-guide.md` §5 |
| Bornes « Not for… » | ✅ | « Not for building MCP servers, hooks or plugins » |
| Essentiel dans les ~200 premiers caractères | ✅ | contrôle W027 |
| ≤ 1 024 caractères | ✅ | 784 ; contrôle E023 |
| Ne pas résumer le déroulé | ✅ | la description liste des capacités, pas des étapes |
| Optimiser la description avec un découpage entraînement/validation | ✅ | `trigger_eval.py --variants --split` ; appliqué en §3 |

**Contenu (§4)**
| Pratique | Statut | Où |
|---|---|---|
| N'ajouter que ce que l'agent ignore | ✅ | test « l'agent se tromperait-il ? » (`best-practices.md` §2) |
| Partir d'une vraie expertise | ✅ | règle permanente n° 3 ; parcours « conversation vers skill » (`interview.md` §4) |
| Section Pièges | ✅ | SKILL.md ; lint (Robustesse) |
| Procédures plutôt que réponses | ✅ | 5 parcours réutilisables |
| Un défaut, pas un menu | ✅ | un parcours et une commande par besoin |
| Terminologie constante, rien de daté | ✅ | dates confinées à `spec.md` (« vérifiée le… ») |
| Expliquer le pourquoi | ✅ | règles motivées (Pièges, tableaux) |
| Exemples entrée → sortie, gabarits | ✅ | 3 exemples dans SKILL.md, 4 exemples complets, 7 gabarits |
| Une unité cohérente par skill | ✅ | périmètre resserré sur le cycle de vie des skills ; MCP, hooks et plugins exclus |

**Degrés de liberté et structure (§4)**
| Pratique | Statut | Où |
|---|---|---|
| Calibrer la liberté de chaque partie | ✅ | étape 3 du parcours A ; `best-practices.md` §3 |
| Ordre fragile → script | ✅ | validation, empaquetage et version sont scriptés |
| Checklist copiable | ✅ | parcours A, B, D ; audit |
| Boucle valider → corriger → revalider | ✅ | règle permanente ; étape 7 |
| Plan → validation → exécution | ✅ | parcours B (diff montré avant écriture) ; `--dry-run` partout |
| Dire quand lire chaque référence | ✅ | tableau « À lire quand… » ; lint (Structure) |
| Références à un seul niveau, sommaire au-delà de 100 lignes | ✅ | contrôles W064 et W065 ; les 7 références de plus de 100 lignes ont un sommaire, comme les 3 autres |
| Noms de fichiers descriptifs | ✅ | lint (Maintenabilité) |

**Scripts (§4)**
| Pratique | Statut | Où |
|---|---|---|
| Résoudre, ne pas déléguer ; messages qui disent quoi faire | ✅ | chaque constat a une flèche « → action » |
| Aucune invite interactive ; `--help` ; codes de sortie distincts | ✅ | 9 scripts ; codes documentés dans `epilog` et dans SKILL.md |
| JSON sur stdout, diagnostics sur stderr | ✅ | `--json` sur tous les scripts de rapport |
| `--dry-run` pour ce qui écrit | ✅ | init, bump, package, benchmark ; mode `live` |
| Pas de constante magique | ✅ | constantes commentées (seuils, limites) |
| Appel via l'interpréteur | ✅ | `python3 "$FORGERON/scripts/…"` ; contrôle W069 |
| Dépendances déclarées | ✅ | stdlib uniquement ; `compatibility` ; contrôle S030 |
| Fonctionne sous `python3 -I` | ✅ | `sys.path` explicite ; testé |
| Noms MCP complets | ✅ | documenté (`best-practices.md` §7, gabarit tool-integration) |

**Forme selon l'échec (§4)**
| Pratique | Statut | Où |
|---|---|---|
| Tableau « échec → forme » | ✅ | `best-practices.md` §4 ; appliqué dans SKILL.md (la règle « hook, pas des majuscules ») |
| Micro-tests avec témoin | ✅ | documenté (`best-practices.md` §4) ; appliqué en §2 avec un témoin négatif |

**Anti-patterns (§5)** : les 16 anti-patterns de la synthèse sont couverts par les 35 fiches avant/après d'`anti-patterns.md`, et la plupart sont contrôlés automatiquement (codes cités dans chaque fiche). forgeron ne présente aucun anti-pattern détectable : 0 avertissement.

**Évaluation (§6)**
| Pratique | Statut | Où |
|---|---|---|
| Évaluer avant d'écrire beaucoup | ✅ | étape 5 « Evals d'abord » |
| Jeu `evals.json` avec assertions ajoutées après la première exécution | ✅ | gabarit ; `evaluation.md` §2 |
| Avec et sans le skill, contexte neuf | ✅ outillé ; ➖ non exécuté ici | protocole décrit ; pas de CLI `claude` sur cette machine (voir §2) |
| Preuve concrète par assertion, vérification par script | ✅ | format `grading.json` ; `check_cli.py`, `check_minutes.py` |
| Comparaison à l'aveugle | ✅ documenté | `evaluation.md` §4 ; ➖ pas de script dédié : un sous-agent suffit, inutile de l'outiller |
| Agrégation moyenne ± écart-type, delta | ✅ | `benchmark.py` |
| Critiquer les assertions | ✅ | `benchmark.py` : non discriminantes et toujours en échec |
| Déclenchement : environ 20 requêtes, 3 essais, seuil 0,5, découpage 60/40 | ✅ | `trigger_eval.py` |
| Coexistence avec les skills installés | ✅ | `find_conflicts.py` ; le mode `static` classe parmi les skills installés |
| Multi-modèles | ✅ documenté | `--model` (mode live) ; `evaluation.md` §8 |
| Cycle de vie : non-régression, retrait | ✅ | `evaluation.md` §9 ; parcours B |
| Visionneuse HTML (skill-creator officiel) | ➖ écartée | hors périmètre validé en phase 2 ; `benchmark.md` en Markdown suffit et reste lisible partout |

**Sécurité (§7)** : la checklist officielle est intégralement reprise (`security.md` §2) et outillée (S001–S090, 19 contrôles). `allowed-tools` et l'injection de commande au chargement propre à Claude Code sont contrôlés. Le principe du « pas de surprise » figure comme question ★ de la revue de jugement.

**Plateformes (§8)** : le tableau des 4 agents plus claude.ai/API est dans `platforms.md`. Le chemin le plus portable est recommandé. Le profil `portable` est la valeur par défaut. `find_conflicts.py` parcourt les dossiers des 4 agents.

**Arbitrages (§9)** : les 10 arbitrages sont tous appliqués, notamment description ≤ 1 024 (bloquant) avec l'essentiel en tête, `name` en ASCII égal au dossier, sommaire au-delà de 100 lignes, CHANGELOG non référencé, `.agents/skills` et `allowed-tools` en chaîne.

## 5. Corrections apportées pendant la vérification
1. **Syntaxe Claude Code littérale retirée de SKILL.md.** Claude Code aurait pu exécuter ou substituer ces motifs au chargement du méta-skill.
2. **Ancre fausse** vers `maintenance.md` corrigée. Le validateur contrôle désormais les ancres.
3. **« skill » retiré des mots vides de la similarité TF-IDF.** C'est le terme clé de tout méta-skill.
4. **Audit de sécurité moins bruyant**, sans perte de détection sur le skill malveillant :
   - injection cherchée seulement dans SKILL.md ;
   - `eval`/`exec` cherchés hors des chaînes Python ;
   - `evals/` limité à la recherche de secrets ;
   - doublons fusionnés.
5. **Archive zip-slip** : elle donne désormais un verdict critique (code 4) et non plus une simple erreur d'usage.
6. **Lint** :
   - les tableaux « À lire quand… » comptent comme contexte de lecture ;
   - « si … échoue » est cherché aussi dans les checklists placées en bloc de code.
7. **Fichier mentionné introuvable** : erreur ramenée à un avertissement (W074). Les 10 « erreurs » relevées sur le skill-creator d'OpenAI étaient des chemins illustratifs ; les liens Markdown cassés restent bloquants.
8. **Description** remplacée par la variante gagnante de l'atelier (§3).
9. **Skill de test « comptes rendus »** : second exemple ajouté après la remarque du lint (95 → 100).

## 6. Mesures comparatives avec les skill-creators officiels

Grille et outils de forgeron appliqués aux skill-creators officiels, tels que clonés le 2026-12-09. **La grille étant la mienne, ces notes sont indicatives et non neutres** ; les constats factuels sont vérifiables.

| | Anthropic `skill-creator` | OpenAI `skill-creator` | **forgeron** |
|---|---|---|---|
| Lignes de SKILL.md | 485 | 368 | **251** |
| Tokens estimés du corps | ≈ 9 000 (> 5 000 recommandés) | ≈ 5 000 | **≈ 4 600** |
| Validation (portable) | 0 erreur, 8 avertissements (4 références longues sans sommaire, 3 scripts orphelins) | 0 erreur, 17 avertissements (scripts appelés sans interpréteur, chemins d'exemple) | **0 / 0** |
| Note `lint_quality` | 60/100 | 59/100 | **98/100** |
| Evals fournies pour le skill lui-même | non | non | **4 evals + 20 requêtes de déclenchement** |
| Dépendances des scripts | PyYAML | PyYAML | **aucune (stdlib)** |
| Audit de sécurité intégré | non | non | **oui (hors ligne, archives comprises)** |

## 7. Limites connues
- Le mode `static` de `trigger_eval.py` est lexical : il sous-estime le rappel sur les paraphrases et les conjugaisons françaises.
- Le mode `live` exige la CLI `claude`. Pour Codex, Gemini CLI et Cursor, le protocole est manuel, puis on lance `--mode report`.
- `security_audit.py` repère des motifs et ne comprend pas l'intention : la lecture humaine reste obligatoire, et le rapport le rappelle.
- Le parseur YAML est volontairement restreint : ancres, alias et dictionnaires en ligne sont signalés au lieu d'être devinés.
- Ligne de base « sans skill » non mesurée indépendamment ici (§2).
