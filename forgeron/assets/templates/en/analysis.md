---
name: {{name}}
description: >-
  [TO COMPLETE: what the skill does, third-person verbs, named objects and formats.]
  Use when [TO COMPLETE: what the user really asks, in their own words, in every language they use].
  Not for [TO COMPLETE: the need of the neighbouring skill] (see [TO COMPLETE: its name]).
{{license}}metadata:
  version: "0.1.0"
{{extra_frontmatter}}---

# {{title}}

Analyses [TO COMPLETE: data or documents] to answer [TO COMPLETE: typical question].

## Steps
1. Check the inputs (format, columns, period); say what to fix if they are invalid.
2. [TO COMPLETE: calculations or criteria; in a script when the calculation does not change]
3. Check consistency: [TO COMPLETE: totals, bounds, duplicates]
4. Write the report in the format below.

Run [TO COMPLETE: the scripts of the skill; delete this line if it has none] with `python3`, by their full path (they are in this skill's folder, not in the project); try `python`, then `py -3`, if `python3 --version` fails.

## Report format
```markdown
**Conclusion**: [one sentence]

### Findings
- [finding, with its evidence]

### Limits of the data
- [what they cannot tell]

### Recommendations
- [action, with the finding that supports it]
```

## Pitfalls
- [TO COMPLETE: calculation or check to do, then the error or bias it avoids]

## Example
**Input**: [TO COMPLETE: realistic request; delete this section if the format above is enough]
**Output**: [TO COMPLETE: conclusion and first finding, with its evidence]
