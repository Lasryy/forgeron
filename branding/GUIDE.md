# forgeron — guide d'usage du logo

## 1. Le logo
- **Idée** : l'enclume porte le coin plié d'un fichier ; c'est là qu'on forge les SKILL.md.
- **Versions** : horizontale (principale) · empilée · symbole seul · mot seul · tuile d'icône.
- **Fond clair** : fichiers sans suffixe. **Fond sombre** : fichiers `-on-dark`.

| Fichier | Usage |
|---|---|
| `forgeron-horizontal.svg` / `-on-dark.svg` | En-tête de README, site, documentation |
| `forgeron-stacked.svg` / `-on-dark.svg` | Formats carrés, affiches, diapositives de titre |
| `forgeron-symbol.svg` / `-on-dark.svg` | Symbole seul, à partir de 32 px |
| `forgeron-symbol-small.svg` / `-on-dark.svg` | Coupe simplifiée pour 16–32 px (pli agrandi, taille épaissie) |
| `forgeron-icon-tile.svg` | Avatar GitHub, icône sociale, source du favicon |
| `forgeron-wordmark.svg` / `-on-dark.svg` | Mot seul, quand le symbole est déjà présent à côté |
| `icons/` | favicon.ico, favicon.svg, PNG 16→512, apple-touch, maskable, `site.webmanifest`, `head-snippet.html` |
| `social-preview.png` | Image d'aperçu GitHub (1280×640), à déposer dans *Settings → General → Social preview* |
| `variants/` | Horizontale en noir, blanc et braise (SVG + PNG 1200 px) |

## 2. Zone de protection
Autour du logo, laisser un vide égal à **1 × la hauteur du coin plié** (le triangle braise), de tous les côtés.
La zone suit la taille du logo.

## 3. Tailles minimales
| Version | Écran | Impression |
|---|---|---|
| Horizontale | 120 px de large | 30 mm |
| Symbole | 32 px ; en dessous, la coupe `-small` ou la tuile | 8 mm |
| Tuile d'icône | 16 px | — |

## 4. Couleurs
| Nom | HEX | RVB | CMJN (approx.) | Rôle |
|---|---|---|---|---|
| Fer | `#1D1B18` | 29 27 24 | 0 7 17 89 | Enclume et mot, fond des tuiles |
| Braise | `#E8590C` | 232 89 12 | 0 62 95 9 | Le coin plié, seul accent |
| Craie | `#F3EEE7` | 243 238 231 | 0 2 5 5 | Enclume et mot sur fond sombre |

Contrastes : Fer sur blanc 17,2:1 · Craie sur `#0D1117` (GitHub sombre) 16,4:1 · Braise sur blanc 3,6:1,
sur Fer 4,8:1. La braise sert uniquement au coin plié, jamais au texte courant.
Les valeurs CMJN sont une conversion directe : à valider avec l'imprimeur, aucune référence Pantone n'est fixée.

**Couples approuvés** : Fer + Braise sur blanc ou clair · Craie + Braise sur Fer ou fond sombre · tout noir ·
tout blanc · tout braise (fichiers `variants/`).

## 5. Typographie
Le mot « forgeron » est dessiné à la main (géométrique, hauteur d'x 112, fût 24 sur une grille de 256) :
aucune police n'est nécessaire, aucune licence n'est en jeu. Ne pas le retaper dans une police.
Pour le texte d'accompagnement, la pile système suffit (`-apple-system, Segoe UI, Inter, sans-serif`).

## 6. À ne pas faire
Étirer ou écraser · tourner · changer les couleurs hors palette · mettre la braise ailleurs que sur le coin ·
ajouter ombre, contour, dégradé ou effet · déplacer le symbole par rapport au mot · placer la version Fer
sur un fond sombre.

## 7. Sources
- Toute la géométrie se régénère avec `python3 branding/source/build_logo.py branding` (Python 3, sans dépendance).
- Variantes et icônes produites avec les scripts du skill
  [logo-design](https://github.com/kaankiziltug/logo-design-skill) (`export_variants.py`, `presentation_board.py`).
- Pistes écartées et planche du tour 1 : `concepts/`. Planche finale avec mockups : `presentation.html`.
- Aucune recherche d'antériorité de marque n'a été faite : à prévoir avant un usage commercial.
