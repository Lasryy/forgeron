---
name: {{name}}
description: >-
  [À COMPLÉTER : ce que fait le skill, verbes à la 3e personne, objets et formats nommés.]
  À utiliser quand [À COMPLÉTER : demandes réelles de l'utilisateur, avec ses mots, dans chaque langue qu'il emploie].
  Pas pour [À COMPLÉTER : le besoin du skill voisin] (voir [À COMPLÉTER : son nom]).
{{license}}metadata:
  version: "0.1.0"
{{extra_frontmatter}}---

# {{title}}

Analyse [À COMPLÉTER : données ou documents] pour répondre à [À COMPLÉTER : question type].

## Étapes
1. Vérifie les entrées (format, colonnes, période) ; dis quoi corriger si elles sont invalides.
2. [À COMPLÉTER : calculs ou critères ; dans un script quand le calcul ne change pas]
3. Contrôle la cohérence : [À COMPLÉTER : totaux, bornes, doublons]
4. Rédige le rapport au format ci-dessous.

Lance [À COMPLÉTER : les scripts du skill ; supprime cette ligne s'il n'en a pas] avec `python3`, par leur chemin complet (ils sont dans le dossier de ce skill, pas dans le projet) ; essaie `python`, puis `py -3`, si `python3 --version` échoue.

## Format du rapport
```markdown
**Conclusion** : [une phrase]

### Constats
- [constat, avec sa preuve]

### Limites des données
- [ce qu'elles ne permettent pas de dire]

### Recommandations
- [action, avec le constat qui la justifie]
```

## Pièges
- [À COMPLÉTER : calcul ou contrôle à faire, puis l'erreur ou le biais qu'il évite]

## Exemple
**Entrée** : [À COMPLÉTER : demande réaliste ; supprime cette section si le format ci-dessus suffit]
**Sortie** : [À COMPLÉTER : conclusion et premier constat, avec sa preuve]
