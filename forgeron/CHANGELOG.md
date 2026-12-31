# Changelog

Format : [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) ; versions : [SemVer](https://semver.org/lang/fr/).

## [2.0.0] - 2026-12-31

La 1.0 écrivait déjà de bons skills. La 2.0 cherche leurs sources, prouve ce qu'elle avance, et marche aussi sous Windows.

### Ajouts
- **Sources** (`sources.py`) : inventaire d'un projet, version, licence et avis de sécurité lus dans neuf registres publics, registre `sources.json` qui relie chaque fait à sa source et à une courte citation. `read` donne le texte exact d'une page et les limites qu'elle annonce, là où un outil web résume. Contrôle des affirmations sans source, des citations absentes de leur page ou coupées avant une exception, des versions dépassées et des paquets qui n'existent pas. Avec des notes de version, liste des passages touchés, et à part ce qui est annoncé pour plus tard.
- **Fusion et découpage** (`merge_skills.py`) : avis fusionner, remplacer, garder séparés, ou à toi de décider ; fichiers, tests, sources et licences réunis ; règles du même sujet côte à côte pour trouver les contradictions ; un seul exemple, neuf. `verify` retrouve chaque règle d'origine, signale celle que le résultat semble inverser, ou demande où elle est passée. Une interdiction ne disparaît qu'avec l'accord de l'utilisateur, même quand elle n'est écrite que dans un titre (« À ne pas faire »).
- **Pertinence** (`relevance.py`) : garder, améliorer, fusionner, mesurer d'abord ou retirer, avec une note, sa fourchette, et la preuve de chaque critère. Marche pour un skill, pour tout ce qui est installé, ou pour une simple idée, même dite en trois mots : il dit alors si un hook, un connecteur ou une règle permanente conviendrait mieux.
- **Hooks** : deux modèles prêts, un hook git `pre-push` et un refus de commande lu par six agents, avec le réglage de chacun et la façon de prouver qu'il bloque. Essayé dans Claude Code ; pour les autres agents, seul leur réglage a été lancé, hors de l'agent.
- **Essais avec et sans le skill** (`eval_kit.py`, `report_html.py`) : dossiers d'essai prêts, comparaison avec l'ancienne version, cas mis de côté pour la mesure finale, jugement à l'aveugle, page de relecture, conversion vers `claude plugin eval`.
- **Installation** (`install_skill.py`) pour huit agents : audit avant copie, simulation, retrait avec copie gardée, contrôle de l'empreinte auditée. `add` prévient quand un agent lit encore une autre version. `list` montre les copies modifiées depuis leur installation, et dit pourquoi un agent ne voit pas un skill.
- **Import** (`import_rules.py`) : trouve ce qui mérite un skill dans les règles Cursor, les commandes, `AGENTS.md` et `CLAUDE.md`.
- Gabarits en anglais. Guides : sources, fusion, pertinence, agents d'évaluation.
- Tests du code, intégration continue sous Linux, Windows et macOS, page de documentation en français et en anglais, installation comme plugin Claude Code.

### Changements
- `benchmark.py` rend un verdict (gain, probable, non concluant…) à partir du nombre de cas **différents**, et sépare « déjà acquis » de « échec des deux côtés ». La 1.0 conseillait de retirer le skill dans les deux cas. Un essai en panne est écarté, et le verdict dit combien de cas le skill doit encore gagner.
- Une mesure vaut pour le texte testé : toute retouche la périme, sauf celles du numéro de version et du journal. Un gain reste « probable » tant que rien ne prouve que ses cas étaient gardés pour la fin.
- `lint_quality.py` : la réponse commence par « À corriger d'abord ». Barème recalé sur de vrais skills, et une lettre de A à D qui dit s'il existe une preuve que le skill aide.
- `security_audit.py` lit aussi les archives, les notebooks, les commandes rangées dans les fichiers de réglages (hooks, workflows, conteneurs, services), les fichiers cachés et ceux qui ne sont pas en UTF-8. Chaque fichier est lu dans la langue de ce qui le lance, quel que soit son nom. Il suit un texte téléchargé ou décodé à travers les tuyaux, les variables et les fichiers, jusqu'à ce qui le lance. Il repère aussi ce qui quitte la machine : `.env`, identifiants, dossiers personnels, projet entier, accès donné à un autre site. Il dit ce qu'il n'a pas pu lire. Un commentaire ou un message affiché pèse moins que ce qu'un script fait. Ses codes de sortie distinguent moyen (3), élevé (1) et critique (4).
- `package_skill.py` laisse hors de l'archive les fichiers `.env` et les liens, et les nomme. Une mention « forgeron-audit: ignore » ne suffit plus à faire taire l'audit : il faut `--accept-risks`.
- `trigger_eval.py` et `find_conflicts.py` comparent avec les skills vraiment installés. Le premier nomme toutes les causes visibles d'un skill qui ne part pas : langue, mots absents, pas de « quand ». Le second prépare la phrase qui sépare deux voisins : « Pas pour … (voir <voisin>) ».
- Consignes plus courtes et plus calmes, adaptées aux modèles récents. Codex ne montre par défaut que les noms : le choix du nom passe en premier.
- Description réécrite d'après de vrais essais : elle dit de charger Forgeron avant de fouiller les fichiers. Mesure dans Claude Code, au milieu de 34 autres skills, sur 48 demandes écrites sans voir la description : avec Sonnet 5.6, il part 46 fois quand il le faut (25 avec la 1.0) ; avec Haiku 5.5, 24 fois (4 avec la 1.0), car un petit modèle oublie vite les skills quand il y en a beaucoup. Jamais à tort sur 30 demandes voisines.

### Corrections
- Linux et macOS : archives faites par Windows PowerShell, noms dont l'accent est rangé à part de sa lettre, skills livrés avec un conteneur, dossier d'un autre agent fermé à l'utilisateur. Un `| head` n'arrête plus un script et ne change plus son code de sortie.
- Windows : `python3` peut être un raccourci vide du Microsoft Store, le skill dit quoi utiliser à la place. Fins de ligne et accents gardés tels quels. Voisins trouvés. Tests de déclenchement qui se lancent. L'audit dit quand l'antivirus bloque ou retire un fichier.
- Audit : alertes critiques à tort sur des skills officiels, numéros de ligne faux dans le Markdown, scripts qui passaient inaperçus dans un dossier caché, sous une extension inattendue ou à cause d'un seul caractère mal encodé.
- YAML valide refusé, blocs de code mal découpés, avertissements à tort sur la description.
- Tests de déclenchement réels : une erreur ne compte plus comme « non déclenché », le nom du skill est comparé en entier, chaque essai a une durée et un coût maximaux.
- `init_skill.py --force` complète un dossier sans rien remplacer. Avant, il écrasait ton `SKILL.md`.
- Un fichier nommé `skill.md`, ou un lien aux mauvaises majuscules, est une erreur : Windows et macOS le trouvent, Linux et claude.ai non.
- Les scripts résistent à un skill piégé : texte fait pour les bloquer, chemin qui sort du dossier, adresse d'une autre machine. Un fichier est écrit en entier, ou pas du tout.
- Un guide disait de lancer le script d'un skill depuis le dossier du skill : il ne voyait alors pas le projet. C'est depuis le dossier du projet, avec le chemin complet du script.
- Archives identiques d'une machine à l'autre.
- Un skill de 3 500 fichiers est validé et audité plusieurs fois plus vite.

## [1.0.0] - 2026-12-09
### Ajouts
- Première version : parcours créer, améliorer, auditer, fusionner/découper, diagnostiquer.
- 10 références, 4 exemples complets, 7 gabarits par type.
- Scripts stdlib : init, validate, lint_quality, security_audit, find_conflicts, trigger_eval, benchmark, bump_version, package.
