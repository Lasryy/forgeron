# Faire un hook qui bloque vraiment

À lire quand la bonne forme est un hook : une chose à empêcher, ou à lancer à chaque fois. Ne crée pas de skill en plus pour la même règle. Un hook mal déclaré ne se voit pas : il ne dit rien et laisse tout passer. Choisis l'endroit, pars d'un modèle, puis prouve le refus.

## Sommaire
1. Choisir l'endroit
2. Un hook de git
3. Un hook de l'agent
4. Prouver qu'il bloque
5. Ce que tu dis à l'utilisateur

## 1. Choisir l'endroit

Du plus sûr au moins sûr. Prends le premier qui couvre la règle. Pour un « jamais », ajoute le suivant.

| Endroit | Arrête | Laisse passer |
|---|---|---|
| Serveur : protection de branche, droits du compte | tout le monde, quel que soit l'outil | les administrateurs, sauf si « Do not allow bypassing the above settings » est cochée. Seul un administrateur la règle, et GitHub la réserve aux dépôts publics avec l'offre gratuite ([règles](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)) |
| Git : `pre-push`, `pre-commit`, `commit-msg` | tous les agents et toutes les personnes de ce clone | `--no-verify`, et un clone où il n'est pas activé |
| Agent : hook avant l'outil | la commande, avant qu'elle parte | une commande cachée dans un script, un autre agent, un terminal |
| Agent : refus dans ses permissions | la commande écrite comme d'habitude | ses autres écritures : `Bash(git push *)` n'arrête pas `git -C . push` ([limites](https://code.claude.com/docs/en/permissions)) |

Pour **lancer** un outil à chaque fois (formateur, tests) : `pre-commit` ou l'intégration continue si des personnes modifient aussi les fichiers ; sinon le hook de l'agent après l'outil (`PostToolUse` et `Edit|Write` dans Claude Code).

## 2. Un hook de git

Git donne au hook la vraie branche visée ([documentation](https://git-scm.com/docs/githooks)) : aucune commande à deviner, quel que soit l'agent.

1. Regarde ce qui existe : `git config core.hooksPath`, `.husky/`, `lefthook.yml`, `.pre-commit-config.yaml`, et `.git/hooks/` sans les `.sample`. Il y a déjà un système : ajoutes-y la règle, car changer `core.hooksPath` débrancherait ses hooks.
2. Copie `assets/hooks/pre-push` dans `.githooks/pre-push`. Écris les branches protégées (un motif comme `release/*` marche aussi) et le message.
3. Rends-le exécutable, sinon git l'ignore : `chmod +x .githooks/pre-push`. Pour que les autres postes l'aient aussi : `git add --chmod=+x .githooks/pre-push`.
4. Une fois par clone : `git config core.hooksPath .githooks`. Ce réglage touche le dépôt de l'utilisateur : demande avant de le lancer.

Pour qu'un agent ne contourne pas ce hook, ajoute celui de la section 3 : son modèle refuse `--no-verify`.

## 3. Un hook de l'agent

Copie `assets/hooks/refuse-command.py` dans le dossier de hooks du projet et remplace `RULES` par la règle demandée. Il lit l'appel des six agents ci-dessous, et refuse aussi ce qu'il ne comprend pas.

**Le nom de Python.** `python3` sous macOS et Linux. Sous Windows, `python3` ouvre souvent le Microsoft Store et rend une erreur : écris `python`, ou le chemin que donne `relevance.py --idea`.

| Agent | Fichier du projet | Si le hook échoue |
|---|---|---|
| [Claude Code](https://code.claude.com/docs/en/hooks) | `.claude/settings.json` | la commande part, sauf avec `"onFailure": "block"` (2.1.295 ou plus récent) |
| [Codex](https://learn.chatgpt.com/docs/hooks) | `.codex/hooks.json` | la commande peut partir. Un hook nouveau ou modifié est ignoré tant que l'utilisateur ne l'a pas approuvé avec `/hooks` |
| [Cursor, Grok Build](https://docs.grok.com/build/agents-window/hooks) | `.cursor/hooks.json` | la commande part, sauf avec `"failClosed": true`. Dans le [terminal de Grok Build](https://docs.grok.com/build/features/hooks), les hooks d'un projet sont ignorés tant que l'utilisateur n'a pas lancé `/hooks-trust` |
| [Gemini CLI](https://geminicli.com/docs/hooks/) | `.gemini/settings.json` | la commande part, avec un avertissement |
| [GitHub Copilot](https://docs.github.com/en/copilot/reference/hooks-configuration) | `.github/hooks/<nom>.json` | la commande est refusée, sauf si le hook dépasse son délai |
| [Antigravity](https://antigravity.google/docs/hooks/) | `.agents/hooks.json` | la commande part. Il n'obéit pas au code 2 : garde `--json`. Son application ignore le hook tant que l'utilisateur n'a pas approuvé chaque dossier du projet |

Claude Code. `Bash` seul laisse passer PowerShell, que Claude préfère sous Windows :

```json
{"hooks": {"PreToolUse": [{"matcher": "Bash|PowerShell", "hooks": [
  {"type": "command", "command": "python3", "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/refuse-command.py"], "onFailure": "block"}]}]}}
```

Codex, qui part du dossier de la session. Sous Windows, écris le chemin complet si on l'ouvre dans un sous-dossier :

```json
{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
  {"type": "command", "command": "python3 \"$(git rev-parse --show-toplevel)/.codex/hooks/refuse-command.py\"", "commandWindows": "python .codex\\hooks\\refuse-command.py"}]}]}}
```

Cursor et Grok Build :

```json
{"version": 1, "hooks": {"beforeShellExecution": [{"command": "python3 .cursor/hooks/refuse-command.py", "failClosed": true}]}}
```

Gemini CLI :

```json
{"hooks": {"BeforeTool": [{"matcher": "run_shell_command", "hooks": [{"type": "command", "command": "python3 .gemini/hooks/refuse-command.py"}]}]}}
```

GitHub Copilot :

```json
{"version": 1, "hooks": {"PreToolUse": [{"type": "command", "matcher": "Bash", "bash": "python3 .github/hooks/refuse-command.py", "powershell": "python .github/hooks/refuse-command.py"}]}}
```

Antigravity, qui part du dossier `.agents/` :

```json
{"refuse-command": {"PreToolUse": [{"matcher": "run_command", "hooks": [{"type": "command", "command": "python3 ./hooks/refuse-command.py --json"}]}]}}
```

Le fichier existe déjà : ajoute ton entrée à côté des autres, sans rien remplacer.

## 4. Prouver qu'il bloque

Lance la commande **telle qu'elle est écrite dans le réglage**, sur cette machine, depuis le dossier du projet (`.agents/` pour Antigravity). Dans PowerShell, écris `$LASTEXITCODE` à la place de `$?` :

```bash
echo '{"tool_input": {"command": "<commande>"}}' | python3 .claude/hooks/refuse-command.py; echo "code $?"
```

1. Une commande interdite : code 2 et la raison ; avec `--json`, code 0 et `"decision": "deny"`. Tout autre résultat, code 49 ou 127 par exemple, veut dire que rien n'est bloqué.
2. Une commande permise : code 0 et `{}`, rien d'autre. Garde cette réponse : avec `failClosed`, Cursor bloque la commande quand le hook ne répond rien.
3. L'interdite écrite autrement : une option placée avant (`git -C . push …`), la forme courte de l'option, après `cd x &&`, sur deux lignes.
4. Dans l'agent, en vrai, une fois le hook approuvé s'il faut l'approuver : demande à l'utilisateur de faire essayer l'interdite sur une branche d'essai. Écris ensuite `python-absent` à la place de `python3` dans le réglage et demande `ls` : si la commande passe, le hook n'arrêtera rien le jour où il cassera. Remets le réglage.
5. Dans Cursor, fais essayer aussi une commande que la personne doit d'habitude approuver : sa documentation ne dit pas si `{}` vaut accord.

Le hook de git se prouve sans rien envoyer. Ceci doit afficher « Envoi vers main refusé » :

```bash
git push --dry-run origin "$(git commit-tree -p origin/main -m essai 'origin/main^{tree}'):refs/heads/main"
```

`HEAD:main` ne prouve rien : à jour, l'envoi passe sans que le hook ait rien à lire ; en retard, il échoue sans lui. `git push --dry-run origin HEAD:essai` doit passer.

## 5. Ce que tu dis à l'utilisateur

- Ce qui est refusé, par quel fichier, et ce que tu as essayé avec son résultat.
- Ce qui passe encore, d'après le tableau de la section 1. Le modèle cherche des mots : il refuse aussi un message de commit qui cite la commande.
- Seule la protection du serveur peut arrêter tout le monde, administrateurs compris si leur case est cochée : qui peut la régler, et si son offre la permet.
- Un hook lance du code avec ses droits : il doit relire le script et le réglage avant de les activer.
