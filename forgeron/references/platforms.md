# Installer un skill, et le rendre portable

Vérifié le 2026-12-31. Le format `SKILL.md` est commun à tous ; changent l'emplacement, la façon d'appeler le skill, et quelques champs.

## Sommaire
- [Où vont les skills](#où-vont-les-skills)
- [Installer avec le script](#installer-avec-le-script)
- [Claude Code](#claude-code)
- [Codex](#codex)
- [Cursor et Grok Build](#cursor-et-grok-build)
- [Gemini CLI et Antigravity](#gemini-cli-et-antigravity)
- [GitHub Copilot et OpenCode](#github-copilot-et-opencode)
- [claude.ai et API Claude](#claudeai-et-api-claude)
- [Partager un skill](#partager-un-skill)
- [Règles de portabilité](#règles-de-portabilité)

## Où vont les skills

| Agent | Dans un projet | Pour tous les projets | Lit aussi | Appel par le nom |
|---|---|---|---|---|
| Claude Code | `.claude/skills/` | `~/.claude/skills/` | — | `/nom` |
| Codex | `.agents/skills/` | `~/.agents/skills/` | `/etc/codex/skills` | `$nom` |
| Cursor, Grok Build | `.cursor/skills/` | `~/.cursor/skills/` | `.agents`, `.claude`, `.codex` | `/nom` |
| Grok Build (terminal) | `.grok/skills/` | `~/.grok/skills/` | `~/.agents/skills/`, `.claude` | `/nom` |
| Gemini CLI | `.gemini/skills/` | `~/.gemini/skills/` | `.agents`, qui l'emporte | demande explicite |
| Antigravity | `.agents/skills/` | `~/.gemini/config/skills/` | `~/.agents/skills/`, `.agent/skills/` ; dans le terminal, `~/.gemini/antigravity-cli/skills/` et `~/.gemini/skills/` | `/nom` |
| GitHub Copilot | `.github/skills/` | `~/.copilot/skills/` | `.agents` ; `.claude` dans un projet, et dans VS Code | `/nom` |
| OpenCode | `.opencode/skills/` | `~/.config/opencode/skills/` | `.agents`, `.claude` | `@nom` |

Pour tous tes projets sur cette machine, deux dossiers suffisent donc : `~/.claude/skills/` et `~/.agents/skills/`. Dans un seul projet, `.claude/skills/` et `.agents/skills/`.

**Un seul niveau.** Claude Code et Gemini CLI ne cherchent pas plus bas que `<dossier de skills>/<skill>/SKILL.md` ; Antigravity lit aussi `<skill>/<version>/SKILL.md`. Une archive décompressée dans un dossier du même nom place le skill un niveau trop bas : ils ne le voient pas. Codex, Cursor et OpenCode cherchent plus profond. `install_skill.py list` signale un skill trop profond, un fichier nommé `skill.md`, et un skill qu'un réglage désactive.

## Installer avec le script

```bash
python3 "$FORGERON/scripts/install_skill.py" add <skill> --agent claude-code codex cursor     # pour tous tes projets
python3 "$FORGERON/scripts/install_skill.py" add <skill> --agent all --scope project           # dans le projet courant
python3 "$FORGERON/scripts/install_skill.py" list                                              # ce que chaque agent voit, d'où ça vient, ce qui a changé
python3 "$FORGERON/scripts/install_skill.py" remove <nom> --all                                # copie gardée, « restore <nom> --all » la remet
```

- Il valide et audite avant de copier, choisit le moins de dossiers possible, et dit comment appeler le skill.
- `--dry-run` montre tout sans rien changer. Montre-le à l'utilisateur avant d'installer.
- Ce qui demande une décision arrive en premier, sous « ATTENTION » (clé `warnings` en JSON) : transmets-le à l'utilisateur. Par exemple : la copie remplacée avait été retouchée à la main, une autre version du skill reste active, un lien ou des paquets n'ont pas été copiés, ou la liste des skills est pleine.
- `--expect sha256:…` refuse un contenu différent de celui qui a été audité. Sans `--link` : un lien suit ensuite tous les changements du dossier, sans contrôle.
- `--link` crée un lien au lieu d'une copie : pratique pendant la mise au point, à éviter pour un skill partagé.
- `list` dit si une copie a été modifiée depuis son installation, et reconnaît celles de `npx skills` (dans un projet) et de `gh skill` : une mise à jour par ces outils effacerait les retouches.
- `remove <nom> --agent X` nomme les autres agents qui perdent aussi le skill : ils lisent souvent le même dossier. Un skill installé à plusieurs endroits : donne à `remove` le dossier complet de la copie à retirer, à la place du nom.
- « Un programme l'utilise » : ce dossier n'a pas changé. Le rapport dit ce qui a été fait dans les autres. Ferme l'agent ou l'éditeur qui le tient, puis relance.
- Projet partagé : `--scope project` pour le projet courant, ou `--project <dossier>` pour un autre, puis l'équipe versionne le dossier.
- Un champ hors standard (`paths`, `disable-model-invocation`…) passe si tous les agents visés le connaissent. Sinon, installe pour les autres une copie sans ce champ.

## Claude Code

- Priorité : entreprise, puis personnel, puis projet. Un skill de plugin s'appelle `/plugin:nom`.
- Un dossier de skills déjà présent est relu aussitôt ; s'il vient d'être créé, `/reload-skills` ou une nouvelle session.
- **Cowork et les sessions cloud ne lisent pas `~/.claude/skills/`** de ta machine : active le skill dans ton compte claude.ai. Pour une session cloud, tu peux aussi le ranger dans `.claude/skills/` du dépôt.
- Dépôt à plusieurs paquets : un `.claude/skills/` placé dans un sous-dossier sert quand l'agent travaille dans ce sous-dossier.
- **La liste des skills a une place limitée** : 1 % de la fenêtre de contexte. Au-delà, la description des skills les moins utilisés disparaît en entier, sans rien afficher (sauf avec `--debug` ou `/doctor`) : un skill tout juste installé est parmi les premiers touchés. `relevance.py --installed` l'estime ; `/skill-doctor` montre le coût et l'usage de chacun.
  - Avec un million de tokens, la liste s'arrête à 30 000 caractères, soit une centaine de descriptions de 200 caractères ([mesure](https://dev.to/rulestack/cutting-160-claude-code-skill-descriptions-to-130-characters-fit-all-of-them-on-21319-on-cle)).
  - Un modèle réglé par défaut sur 200 000 tokens, comme Opus 4.6, a cinq fois moins de place.
- Mettre un skill en sommeil sans le modifier : réglage `skillOverrides` (`name-only`, `user-invocable-only`, `off`). Le menu `/skills`, touche Espace puis Échap, l'écrit pour le projet ouvert seulement ; pour tous tes projets, écris-le dans `~/.claude/settings.json`. Sans effet sur les skills de plugins, à gérer par `/plugin`.
- Contrôler : `/skills` (liste), `/context` (place prise), `/doctor` (problèmes).
- Champs et variables qui lui sont propres : [spec.md](spec.md#4-champs-propres-à-certains-agents).

## Codex

- **Depuis la 0.176, la liste ne contient que les noms, sans les descriptions.** Codex ne choisit alors un skill que si son nom décrit la tâche : `write-release-notes`, pas `release`. Pour remettre les descriptions, dans `~/.codex/config.toml`, puis redémarrer :
  ```toml
  [features]
  omit_skill_descriptions = false
  ```
  Dans tous les cas, apprends à l'utilisateur à appeler le skill par `$nom`. `trigger_eval.py` (mode `static`) dit ce que vaut le nom seul ; changer un nom change aussi la commande par laquelle on appelle le skill.
- Liste de tous les skills : au plus 2 % du contexte, 8 000 caractères si la taille du contexte est inconnue.
- Fichier facultatif `agents/openai.yaml` dans le skill : nom affiché, icône, demande par défaut, dépendances, et `policy.allow_implicit_invocation: false` pour réserver le skill à l'appel par le nom.
- Désactiver, dans `~/.codex/config.toml` :
  ```toml
  [[skills.config]]
  path = "/chemin/vers/mon-skill/SKILL.md"
  enabled = false
  ```

## Cursor et Grok Build

- **Tout fichier `SKILL.md` trouvé sous un dossier de skills est chargé**, même dans `examples/`. N'en laisse qu'un par skill.
- `name` doit être égal au nom du dossier.
- Champs reconnus : `name`, `description`, `paths` (le skill reste hors de la liste tant qu'aucun fichier concerné n'est lu), `disable-model-invocation`, `icon`, `color`, `metadata`.
- Avec beaucoup de skills, les descriptions sont raccourcies puis retirées : l'essentiel va dans le nom et les premiers mots.

## Gemini CLI et Antigravity

- Depuis le 18 juin 2026, **Antigravity CLI** (`agy`) remplace Gemini CLI pour les comptes gratuits et Google One.
- Gemini CLI : `gemini skills install|list|uninstall`, et `/skills list|link|reload|enable|disable` dans la session. Chaque activation demande l'accord de l'utilisateur.
- Antigravity : chaque lecture s'arrête à 800 lignes ou 45 Kio, et la suite risque d'être oubliée : découpe une référence plus longue.

## GitHub Copilot et OpenCode

- Copilot : `name` égal au dossier. Marche dans VS Code, dans le terminal et avec l'agent en ligne.
- OpenCode : `disable-model-invocation: true` ou `metadata: {"opencode/autoinvoke": "false"}` réserve le skill à l'appel par le nom. Préfère le second pour un skill partagé : `metadata` fait partie du standard.

## claude.ai et API Claude

- **claude.ai** : Plugins → Ajouter → Télécharger un plugin, puis l'archive créée par `package_skill.py` (`--format zip` si `.skill` est refusé). Elle ne contient ni lien, ni `node_modules/`, ni fichier `.env` : le script nomme ce qu'il laisse dehors, et celui qui installe le skill crée son propre `.env`. Sans menu « Plugins » : Personnaliser → Compétences → + → Créer une compétence → Télécharger une compétence. L'exécution de code doit être activée dans Paramètres → Capacités. En-tête limité aux six champs du standard.
- **API** : envoi de la même archive, 30 Mo au plus une fois décompressée, 20 skills au plus par requête. Le conteneur n'a ni réseau ni installation de paquets : fournis tout dans le skill. Lis la documentation à jour avant de donner des noms d'en-têtes ou de points d'accès.
- Un skill activé dans claude.ai arrive seul dans Claude Code connecté au même compte (2.1.273 ou plus récent) : ne l'y installe pas en plus. Dans l'autre sens, et vers l'API, rien ne passe : importe-le.

## Partager un skill

| Public | Moyen |
|---|---|
| Une équipe, un dépôt | dossier de skills versionné dans le projet |
| Des utilisateurs de Claude Code | dépôt avec `.claude-plugin/marketplace.json`, installé par `/plugin marketplace add <propriétaire>/<dépôt>` |
| Tous les agents | dépôt GitHub public : `npx skills add <propriétaire>/<dépôt> -g` (`-g` : pour tous les projets, sinon le projet courant) ; `DISABLE_TELEMETRY=1` coupe l'envoi de statistiques |
| claude.ai | archive `.skill` |

Avant de publier : licence choisie, audit sans constat élevé, aucune donnée interne dans `sources.json`, version et journal à jour. Publier demande toujours l'accord de l'utilisateur.

L'archive ne contient ni les tests, ni les fichiers `.env` : `package_skill.py` nomme ceux qu'il laisse dehors. Si un script en a besoin, dis dans SKILL.md comment créer le sien.

## Règles de portabilité

- **En-tête** : les six champs du standard. Un besoin propre à un agent passe par son mécanisme (`agents/openai.yaml` pour Codex) ou par une variante du skill.
- **Corps** : aucune variable ni commande au chargement de Claude Code. Pour un script, écris « depuis le dossier du projet, lance `python3` avec le chemin complet de `scripts/x.py` (il est dans le dossier de ce skill) ».
- **Chemins** : écrits depuis le dossier du skill, avec `/`. Dis-le à l'agent : son dossier courant est souvent celui du projet.
- **Outils** : décris l'action (« lis le fichier »), pas l'outil d'un agent précis.
- **Scripts** : bibliothèque standard de Python ou shell POSIX, appelés par leur interpréteur. Sous Windows, `python3` peut manquer : prévois `python`, puis `py -3`.
- **Nom** : explicite. Certains agents ne montrent que lui.
