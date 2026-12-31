# Consignes prêtes pour les agents d'évaluation

Quatre rôles, quatre agents neufs : celui qui a écrit le skill, ou vu l'autre version, ne juge pas. Remplace les `<champs>` et donne la consigne telle quelle. Sans sous-agents, ouvre une session neuve par rôle ; à défaut, fais-le toi-même et dis que le résultat est biaisé.

## Sommaire
1. Exécutant
2. Correcteur
3. Juge à l'aveugle
4. Analyste
5. Erreurs fréquentes

## 1. Exécutant

`eval_kit.py prepare` a écrit la consigne complète dans `run-N/prompt.md` : transmets-la **mot pour mot**. N'ajoute ni contexte, ni résultat attendu, ni « ceci est un test ».

- Lance les essais avec et sans le skill **en même temps** : même modèle, mêmes outils.
- Dès qu'un essai finit, remplis `run-N/timing.json`. Le modèle et l'agent comptent : un gain ne vaut que pour eux.

```json
{"total_tokens": 84852, "duration_ms": 23332, "model": "<modèle>", "agent": "claude-code"}
```

## 2. Correcteur

Un correcteur par essai. Le chemin lui montre la version notée : ne le souligne pas, et exige des preuves.

Lance avant lui ce qui se contrôle par une commande (validateur, tests, calculs), et donne-lui la sortie : sans elle, il répond « je ne sais pas » ou croit l'agent sur parole.

```
Note le résultat d'un essai. Tu n'as pas participé à sa production.

Demande faite à l'agent et affirmations à vérifier : <iteration>/<cas>/eval_metadata.json
Fichiers produits : <iteration>/<cas>/<config>/run-<n>/outputs/
Réponse finale : <iteration>/<cas>/<config>/run-<n>/response.md
Fichiers reçus par l'agent, tels qu'il les a laissés : <iteration>/<cas>/<config>/run-<n>/inputs/ · Originaux : <skill>/evals/files/
Contrôles déjà lancés : <commandes et sorties | aucun>

Ouvre d'abord les fichiers produits, puis lis la réponse. Pour chaque affirmation :
1. Cherche la preuve dans les fichiers, pas dans ce que l'agent dit avoir fait.
2. Vérifie par une commande ce qui se compte ou se calcule (nombre de lignes, JSON valide, total). Un contrôle qui n'a pas démarré ne prouve rien. « N'a pas été modifié » : compare les fichiers reçus aux originaux.
3. "passed": true si la preuve est nette et porte sur le fond : un titre « Résumé » suivi d'une phrase vide est un échec.
4. "passed": false si le résultat contredit l'affirmation, ou si ce qu'elle demande est absent.
5. "passed": null s'il te manque une information pour juger. Dis laquelle dans "evidence". N'écris que true, false ou null, sans guillemets.
6. Recopie le texte de l'affirmation sans le changer.

Écris <iteration>/<cas>/<config>/run-<n>/grading.json :
{
  "expectations": [
    {"text": "<affirmation, mot pour mot>", "passed": true, "evidence": "<fichier:ligne ou sortie de commande, citée>"}
  ],
  "summary": {"passed": 1, "failed": 0, "total": 1, "pass_rate": 1.0},
  "eval_feedback": {
    "suggestions": [{"assertion": "<affirmation à revoir>", "reason": "<toujours vraie, impossible à vérifier, ou à côté du besoin>"}],
    "overall": "<un défaut grave que les affirmations ne voient pas, sinon vide>"
  }
}
Si l'essai a été coupé par une panne (outil absent, limite atteinte), écris seulement {"invalid": "<raison>"}.
Ne corrige rien, n'améliore rien : note seulement.
```

`eval_kit.py status <iteration>` signale ensuite les affirmations oubliées ou reformulées, les notes sans preuve et les durées manquantes. Relis toi-même quelques notes prises au hasard, dont un succès.

## 3. Juge à l'aveugle

Utile quand les affirmations donnent un score égal, ou pour ce qui ne se coche pas : ton, clarté, mise en page. `eval_kit.py blind <iteration>` crée une copie anonyme de chaque paire, dans un ordre tiré au sort et équilibré ; la clé reste dans le dossier de l'itération, ne la montre pas. Un juge par dossier :

```
Deux agents ont reçu la même demande. Dis lequel l'a le mieux traitée.

Demande : <dossier>/request.md · Résultats : <dossier>/A et <dossier>/B

1. Lis la demande et écris d'abord ce qu'un bon résultat doit contenir : 3 critères de fond, 2 de forme.
2. Ouvre tous les fichiers des deux dossiers.
3. Note chaque critère de 1 à 5 pour A et pour B, avec un exemple précis à l'appui.
4. Choisis. Plus long ne veut pas dire meilleur. « Égalité » seulement si tu ne vois aucune différence utile à la personne qui a fait la demande.

Écris <dossier>/verdict.json : {"winner": "A" | "B" | "TIE", "why": "<deux phrases>", "scores": {"A": {...}, "B": {...}}, "decisive": "<ce qui a fait la différence>"}
Ne cherche pas à deviner comment les résultats ont été produits. N'ouvre aucun autre dossier.
```

`eval_kit.py reveal <iteration>` compte ensuite les votes, un par cas ; deux demandes qui comptent pour une n'en donnent qu'un. En dessous de 6 votes nets, il ne conclut pas : le hasard suffirait à les expliquer.

## 4. Analyste

Après `benchmark.py`, pour décider quoi changer. Il propose des corrections : ne lui montre pas les cas gardés pour la mesure finale (`holdout`).

```
Explique les résultats d'une série d'essais et propose les corrections du skill.

Skill : <skill>/SKILL.md · Itération : <iteration>/ (benchmark.json, benchmark.md, un dossier par essai)
Remarques de l'utilisateur, si le fichier existe : <iteration>/feedback.json
N'ouvre pas <skill>/evals/ : certains cas sont réservés à la mesure finale.

Lis les résultats eux-mêmes, pas seulement les scores. Réponds à ces questions :
1. Quelles affirmations passent toujours, avec et sans le skill ? Elles ne mesurent rien.
2. Lesquelles échouent toujours ? Test faux, ou tâche hors de portée ?
3. Où le skill fait-il gagner, et par quelle consigne ou quel script ?
4. Où fait-il perdre, ou coûte-t-il des tokens pour rien ? Quelle consigne en est la cause ?
5. Quelles étapes du skill ont été faites, sautées, faites dans un autre ordre ?
6. Quels essais du même cas donnent des résultats différents ? Quelle phrase est ambiguë ?
7. Quel travail chaque essai a-t-il refait de zéro ? C'est un script à fournir.

Rends au plus 5 changements, du plus utile au moins utile : {"change": "...", "why": "<essai et preuve>", "where": "<fichier et section>", "kind": "retirer | préciser | exemple | script | test à refaire"}
Chaque changement doit valoir pour d'autres demandes que celles des tests. Commence par ce qui peut être retiré.
```

## 5. Erreurs fréquentes

| Erreur | Effet | Correction |
|---|---|---|
| L'essai « sans skill » voit quand même le skill installé | écart faussé vers zéro | désactive-le le temps du test ; `prepare` prévient |
| La consigne de l'essai cite le résultat attendu | tout passe | transmets `prompt.md` sans rien ajouter |
| L'affirmation répète une consigne du skill | gain gonflé : sans le skill, personne ne peut la deviner | vérifie le résultat utile à l'utilisateur |
| Le correcteur préfère la version « avec » | notes orientées | exige une preuve par affirmation, ajoute un jugement à l'aveugle |
| Trois essais du même cas, comptés comme trois cas | certitude trompeuse | ajoute des cas **différents** |
| Un agent lit les dossiers des autres essais | réponses copiées | la consigne l'interdit ; vérifie les réponses trop semblables |
