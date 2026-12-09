---
name: writing-meeting-minutes
description: >-
  Rédige des comptes rendus de réunion au format maison à partir de notes
  brutes ou d'une transcription : décisions, actions avec responsable et
  échéance, points ouverts, en Markdown. À utiliser quand l'utilisateur colle
  des notes de réunion, une transcription ou un enregistrement retranscrit, ou
  demande un CR, un compte rendu, un récapitulatif de réunion ou la liste des
  actions décidées. Also for English requests: meeting minutes, meeting notes
  summary, action items. Pas pour les ordres du jour à préparer.
license: MIT
metadata:
  version: "1.0.0"
---

# Comptes rendus de réunion

Produit un compte rendu court, lisible en 2 minutes, où chaque action est assignée et datée.

## Workflow
```
- [ ] 1. Lire les notes ; repérer date, participants, sujet
- [ ] 2. Extraire décisions, actions, points ouverts (règles ci-dessous)
- [ ] 3. Remplir une copie de assets/minutes-template.md
- [ ] 4. Vérifier : python3 scripts/check_minutes.py <fichier-produit>
- [ ] 5. Si la vérification échoue : corriger, puis revérifier
- [ ] 6. Lister à l'utilisateur ce qui manquait dans les notes (responsable, échéance)
```

## Extraire (étape 2)
- **Décision** : ce qui a été tranché (« on part sur… », « validé »). Une phrase, au passé composé.
- **Action** : quelqu'un doit faire quelque chose. Format exact : `- [ ] <verbe à l'infinitif> … — @Responsable — échéance AAAA-MM-JJ`.
- **Point ouvert** : question posée sans réponse, ou désaccord non tranché.
- Ignore les apartés, les blagues et le bavardage technique sans conclusion.
- Date relative (« vendredi prochain ») : convertis-la en date réelle à partir de la date de la réunion.
- Responsable ou échéance absents des notes : écris `@À-définir` ou `échéance à définir` (le script l'accepte) et signale-le dans ta réponse. N'invente jamais un nom ni une date.

## Format de sortie (strict)
Copie `assets/minutes-template.md` ; garde l'ordre et les titres des sections. Le fichier s'appelle `AAAA-MM-JJ-<sujet-court>.md`.

## Pièges
- Une action sans verbe (« budget Q3 ») n'est pas actionnable : reformule (« Chiffrer le budget Q3 »).
- Ne recopie pas la discussion : le CR garde les conclusions, pas le cheminement.
- Les noms s'écrivent comme dans la liste des participants (pas de surnoms).
- Notes en anglais : rédige en français sauf demande contraire, garde les termes métier tels quels.

## Exemple
**Entrée** :
```
réu produit 12/03 - Léa, Karim, Sofia
- on garde la date de lancement au 4 avril, ok pour tout le monde
- Karim relance le fournisseur pour les visuels, idéalement avant vendredi
- question prix early bird pas tranchée, Sofia veut des chiffres
```
**Sortie** :
```markdown
# Réunion produit — 2026-03-12
**Participants** : Léa, Karim, Sofia

## Décisions
- La date de lancement est maintenue au 2026-04-04.

## Actions
- [ ] Relancer le fournisseur pour les visuels — @Karim — échéance 2026-03-13

## Points ouverts
- Prix early bird : à trancher, Sofia demande des chiffres.
```

**Entrée** : « Turn these into minutes: 2026-05-04, Ana and Tom. Decided to drop the beta. Tom to update the roadmap by Friday. Still unsure about pricing. »
**Sortie** : CR en français ; décision « La bêta est abandonnée. » ; action `- [ ] Mettre à jour la roadmap — @Tom — échéance 2026-05-08` ; point ouvert sur le pricing (terme métier conservé).
