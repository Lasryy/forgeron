<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/forgeron-logo-dark.svg">
    <img src=".github/assets/forgeron-logo.svg" alt="forgeron" width="440">
  </picture>
</p>

<p align="center">
  <strong>Le skill qui forge les Agent Skills.</strong><br>
  Il trouve les sources, écrit, teste, fusionne, audite, installe et trie tes skills.
</p>

<p align="center">
  <img alt="Version 2.0.0" src="https://img.shields.io/badge/version-2.0.0-E8590C?style=flat-square">
  <a href="https://github.com/Lasryy/forgeron/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/Lasryy/forgeron/tests.yml?style=flat-square&label=tests&color=1D1B18"></a>
  <img alt="Python 3.9+, bibliothèque standard uniquement" src="https://img.shields.io/badge/python-3.9%2B%20%C2%B7%20stdlib%20seule-1D1B18?style=flat-square">
  <img alt="Licence MIT" src="https://img.shields.io/badge/licence-MIT-1D1B18?style=flat-square">
</p>

<p align="center">
  <a href="README.md">English</a> · <b>Français</b><br><br>
  <a href="https://lasryy.github.io/forgeron/fr/"><b>Documentation complète</b></a> ·
  <a href="#installer">Installer</a> ·
  <a href="#demande-simplement">Demander</a> ·
  <a href="#ce-qui-change-avec-forgeron">Ce qui change</a> ·
  <a href="#les-outils-que-forgeron-utilise-pour-toi">Outils</a> ·
  <a href="#ce-quil-ne-promet-pas">Limites</a> ·
  <a href="forgeron/CHANGELOG.md">Journal</a>
</p>

---

Un skill est un dossier de consignes que ton agent (Claude Code, Cursor…) ouvre tout seul quand ta demande s'y prête. Il peut échouer en silence : il ne part jamais, part sur tout, ou donne des consignes fausses, écrites de mémoire. **Forgeron** s'occupe de tes skills de la première idée à la dernière mise à jour, et montre ses preuves à chaque étape : d'où vient chaque fait, ce que le skill apporte vraiment, ce qu'une fusion a gardé, ce qu'un audit n'a pas pu lire.

Il marche avec Claude Code, Codex, Cursor, Gemini CLI, Antigravity, GitHub Copilot, OpenCode et Grok Build, et sur claude.ai par une archive. Ses consignes sont en français ; il répond aux demandes **en français et en anglais**, et écrit chaque skill dans la langue de ses utilisateurs.

## Installer

Une seule méthode suffit. Sauf pour claude.ai, il faut aussi [Python 3.9 ou plus](https://www.python.org/downloads/) sur ta machine : ton agent s'en sert pour lancer les outils de Forgeron. Toi, tu n'as qu'à demander.

**Claude Code** 2.1.275 ou plus, dans une session :
```text
/plugin install forgeron --marketplace Lasryy/forgeron
```

**Tous les agents**, avec la commande `skills` de skills.sh et Node.js 22.20 ou plus :
```bash
npx skills add Lasryy/forgeron -g
```
Sans `-g`, l'installation ne vaut que pour le projet ouvert.

**À la main**, si les autres méthodes ne te conviennent pas :
```bash
git clone --depth 1 https://github.com/Lasryy/forgeron.git
cd forgeron
python3 forgeron/scripts/install_skill.py add forgeron --agent claude-code codex cursor
```
Sous Windows, si `python3` ne répond pas, écris `py -3`.

**claude.ai** : télécharge [`forgeron.skill`](https://github.com/Lasryy/forgeron/releases/latest/download/forgeron.skill), puis ouvre *Plugins → Ajouter → Télécharger un plugin* et choisis ce fichier. L'exécution de code doit être activée dans les réglages.

## Demande simplement

| Tu dis | Forgeron |
|---|---|
| *« Fais un skill de ce qu'on vient de faire »* | extrait les étapes, tes corrections et les formats de la conversation, puis ne demande que ce qui manque |
| *« Crée un skill pour déployer avec Terraform chez nous »* | lit ton projet et la documentation de **ta** version, note chaque source, puis écrit |
| *« Mon skill de notes de version part sur tout »* | mesure le déclenchement, trouve l'autre skill qui gêne, réécrit la description |
| *« Ces deux skills font la même chose, réunis-les »* | compare, liste les contradictions à trancher, puis cherche chaque règle d'origine dans le résultat |
| *« Ce skill trouvé en ligne est-il sûr ? »* | l'audite sans rien exécuter, et dit ce qu'il n'a pas pu lire |
| *« J'ai trente skills, lesquels garder ? »* | rend un avis par skill, avec la raison et ce qui manque pour en être sûr |
| *« Est-ce que mon skill sert à quelque chose ? »* | fait travailler l'agent avec et sans lui, note les deux, calcule si l'écart est dû au hasard |
| *« Transforme mes règles Cursor en skills »* | sépare ce qui mérite un skill de ce qui doit rester une règle |

Dans Codex, commence ta demande par `$forgeron`, ou par `$nom-du-skill` pour un autre skill : par défaut, il ne voit que le nom des skills.

**Pour un bon résultat, donne de la vraie matière** : deux ou trois exemples réussis, les erreurs que l'agent fait aujourd'hui, tes règles maison. Le plus simple est de faire la tâche une fois avec l'agent, de le corriger en chemin, puis de dire « fais-en un skill ».

## Ce qui change avec Forgeron

- **Rien n'est écrit de mémoire en douce.** Chaque valeur, commande ou limite renvoie à une source dans `sources.json`, ou porte « à vérifier » dans le skill lui-même. Forgeron lit le texte exact des pages, avec leurs limites et leurs conditions. Demande-lui de vérifier les sources d'un skill : il compare chaque citation à sa page, puis retrouve ce qui a vieilli : pages disparues ou réécrites, versions dépassées, paquets qui n'existent pas.
- **Il dit si un skill vaut la peine.** Besoin, gain, déclenchement, doublons, coût, fraîcheur : une note avec sa fourchette, où chaque critère est mesuré, déclaré, estimé ou inconnu. Quand un skill n'est pas la bonne forme, il propose autre chose : une commande lancée automatiquement (hook), avec deux modèles qu'il adapte à ton cas, un accès à un service (connecteur) ou une simple règle.
- **Il fusionne sans perte cachée.** Chaque règle, valeur, fichier et test d'origine est cherché dans le résultat. Une règle abandonnée a une raison écrite. Cette vérification compare les mots, pas le sens : Forgeron refait donc aussi les tests des deux originaux, avec ton accord.
- **Il mesure avant de conclure.** Un gain n'est annoncé qu'avec au moins 6 cas différents, gardés pour la fin et jamais utilisés pour corriger le skill, et moins de 5 % de chances d'être dû au hasard. Sinon, il écrit « gain probable », « déjà acquis » ou « non concluant ».
- **Il fait le tri dans tes skills installés**, y compris ceux dont Claude Code a retiré la description sans te prévenir.

## Forgeron, mesuré avec ses propres outils

Un skill qui ne part pas ne sert à rien. Forgeron a été installé au milieu de 34 autres skills, puis Claude Code a reçu 78 demandes neuves, une seule fois chacune : 48 qui le concernent, et 30 voisines qui ne le concernent pas.

| Ce qu'on compte | Forgeron 1.0 | Forgeron 2.0 |
|---|---|---|
| Il part quand il faut<br><sub>avec Sonnet 5.6</sub> | 25 sur 48 | **46 sur 48** |
| Il part quand il faut<br><sub>avec Haiku 5.5, un petit modèle</sub> | 4 sur 48 | **24 sur 48** |

Il n'est jamais parti à tort sur les 30 demandes voisines.

La qualité du travail rendu n'est pas encore prouvée. Un premier essai de 14 demandes, avec une version de travail de la 2.0, n'a pas montré de gain net avec Sonnet 5.6 : 108 vérifications réussies sur 113 avec Forgeron, et déjà 104 sur 112 sans aucun skill. La mesure sur des demandes neuves reste à faire.

## Les outils que Forgeron utilise pour toi

Tu n'as rien à lancer : demande, l'agent choisit l'outil et te répond en clair.

| Script | Rôle |
|---|---|
| `init_skill.py` | crée un skill depuis l'un des 7 gabarits, en français ou en anglais |
| `import_rules.py` | trouve ce qui mérite un skill dans tes règles, commandes et `AGENTS.md` |
| `sources.py` | cherche les sources, relie chaque fait à la sienne, repère ce qui a vieilli |
| `validate_skill.py` | vérifie le format, les limites, les liens, la compatibilité |
| `lint_quality.py` | note la rédaction sur 100 |
| `security_audit.py` | cherche les risques d'un dossier ou d'une archive, sans rien exécuter |
| `trigger_eval.py` | teste le déclenchement, gratuitement ou avec de vrais appels |
| `find_conflicts.py` | trouve les skills qui se disputent les mêmes demandes |
| `eval_kit.py` | prépare les essais avec et sans le skill, et le jugement à l'aveugle |
| `benchmark.py` | calcule le gain et dit s'il est prouvé |
| `report_html.py` | crée la page de relecture des résultats |
| `relevance.py` | juge une idée, un skill, ou tout ce qui est installé |
| `merge_skills.py` | compare, prépare et vérifie une fusion ou un découpage |
| `bump_version.py` | change la version et le journal |
| `package_skill.py` | crée l'archive `.skill` |
| `install_skill.py` | installe, liste, retire et remet, pour huit agents |

<details>
<summary>Pour les développeurs : les lancer soi-même, ou en intégration continue</summary>

Il leur faut Python 3.9 ou plus, et rien d'autre à installer. Chacun a un `--help`, et la plupart un `--json`. Toutes les commandes sont dans la [documentation](https://lasryy.github.io/forgeron/fr/#tools).

```bash
python3 forgeron/scripts/relevance.py --installed                # le tri dans tes skills
python3 forgeron/scripts/security_audit.py skill-telecharge.zip  # avant d'installer
python3 forgeron/scripts/merge_skills.py compare skill-a skill-b # faut-il les réunir ?
```

</details>

## Ce qu'il ne promet pas

- **L'audit ne prouve pas qu'un skill est sûr.** Il cherche des signes de danger connus, et liste ce qu'il n'a pas pu lire : tu dois encore lire le skill toi-même.
- **Une bonne note ne prouve pas qu'un skill aide.** Seule la comparaison avec et sans lui le montre, pour l'agent et le modèle testés.
- **Le test de déclenchement gratuit est une approximation.** Le vrai test lance Claude Code pour de bon, et consomme ton forfait ou ton crédit : Forgeron te demande ton accord avant.
- **Certaines étapes demandent un agent neuf**, qui n'a rien vu du travail : un sous-agent, ou une autre session. Sans lui, Forgeron le dit et note le résultat comme biaisé.

## Vérifier Forgeron lui-même

Seulement si tu modifies Forgeron, ou si tu veux le contrôler toi-même :

```bash
python3 tests/run.py                                          # tous les tests
python3 forgeron/scripts/validate_skill.py forgeron --strict
python3 forgeron/scripts/sources.py check forgeron
python3 forgeron/scripts/security_audit.py forgeron
```

Ses sources sont dans [`forgeron/sources.json`](forgeron/sources.json), et ses propres tests dans [`forgeron/evals/`](forgeron/evals/).

## Licence

[MIT](LICENSE)
