# Exemple 4 : `applying-brand-voice` (rédaction, haute liberté + paires avant/après)

Type `style-guide`. Montre : règles courtes et motivées, paires avant → après (plus efficaces qu'une description du ton), glossaire, evals jugées par relecture humaine.

Arborescence :
```
applying-brand-voice/
├── SKILL.md
├── references/
│   └── glossary.md             # termes imposés et interdits ; lu pour tout texte public
└── evals/evals.json
```

Contenu du fichier `SKILL.md` :

````markdown
---
name: applying-brand-voice
description: >-
  Rewrites and drafts customer-facing text in the Acme voice: plain, warm,
  direct, second person, no jargon. Use when the user writes or edits web
  copy, emails to customers, help-center articles, release announcements or
  in-app messages. Also for French requests: ton de la marque, reformuler
  pour les clients, rédiger un e-mail client. Not for internal docs or code
  comments.
license: MIT
metadata:
  version: "1.1.0"
---

# Voix de la marque Acme

## Principes
1. **Clair avant tout** : une idée par phrase, phrases de 20 mots au plus. Nos clients lisent sur mobile, entre deux tâches.
2. **Chaleureux, pas familier** : on vouvoie en français, on tutoie jamais ; pas d'emoji dans les e-mails.
3. **Direct** : commence par ce que le lecteur doit savoir ou faire.
4. **Concret** : chiffres, délais, noms d'écran plutôt qu'adjectifs.

Pour tout texte public, lis `references/glossary.md` et applique-le.

## Avant → après
| Avant | Après |
|---|---|
| « Nous avons le plaisir de vous informer que notre solution innovante permet désormais… » | « Vous pouvez maintenant exporter vos factures en PDF. » |
| « Une erreur est survenue. » | « Le paiement n'est pas passé : votre carte a expiré. Mettez-la à jour dans Compte > Paiement. » |
| « N'hésitez pas à nous contacter. » | « Une question ? Répondez à cet e-mail, on vous répond sous 24 h. » |

## Méthode
Rédige, puis relis chaque phrase en te demandant : le lecteur sait-il quoi faire ensuite ? Si non, réécris.

## Pièges
- « Solution », « innovant », « n'hésitez pas » : interdits (voir glossaire).
- Ne promets jamais un délai que le support ne tient pas : 24 h ouvrées est le seul engagement.
- Garde les noms d'écran exactement comme dans l'application (majuscules comprises).
````

Evals : 3 textes réels (e-mail d'incident, article d'aide, annonce produit), réécrits avec et sans skill, jugés à l'aveugle par l'équipe marketing sur 4 critères (clarté, ton, action suivante, respect du glossaire). Assertion automatique possible : aucun terme interdit du glossaire.

Pourquoi ce skill fonctionne : le ton s'apprend mieux par paires concrètes que par adjectifs ; les règles importantes disent pourquoi ; ce qui se vérifie (glossaire) est séparé de ce qui se juge (ton).
