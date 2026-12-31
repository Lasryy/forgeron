#!/usr/bin/env python3
"""Hook that refuses a shell command before the agent runs it.

Edit RULES, then declare this file to the agent: it receives each command on its standard input, as JSON.
Exit code 2 refuses the command, and the agent reads the reason on the error output. 0 and "{}" let it go on.
With --json the refusal is written as data, for Antigravity, which does not obey exit codes.
"""
import json
import re
import sys

# (what to look for in the command, what the agent reads when it is refused). Write the reasons in the user's language.
RULES = (
    (r"\bgit\b[^\n;&|]*\bpush\b[^\n;&|]*\s['\"]?(?:--force|-\w*f\w*|\+\S)", "Envoi forcé refusé : il efface le travail des autres. Demande à la personne de décider."),
    (r"\bgit\b[^\n;&|]*\s(?:--no-verify\b|commit\b[^\n;&|]*\s-[aepqsv]*n)|\bunset\S*\s[^\n;&|]*\bcore\.hookspath\b"
     r"|\bcore\.hookspath(?:\s*=|\s+(?=[^\s;&|>\d]))(?!['\"]?\.githooks\b)", "Les contrôles de git ne se contournent pas : corrige ce qu'ils signalent, ou demande à la personne."),
)


def commands(call):
    """Every command found in a call. The name of the field changes from one agent to the other."""
    if isinstance(call, dict):
        for key, value in call.items():
            if key.lower() in ("command", "commandline"):
                yield " ".join(value) if isinstance(value, list) else value
            else:
                yield from commands(json.loads(value) if key == "toolArgs" and isinstance(value, str) else value)
    elif isinstance(call, list):
        for value in call:
            yield from commands(value)


def refusal(raw):
    """The reason to refuse this call, or nothing."""
    found = [c for c in commands(json.loads(raw.decode("utf-8-sig", "replace"))) if c]
    if not found:
        raise ValueError("aucune commande dans l'appel reçu, vérifie la déclaration du hook")
    text = re.sub(r"[\\`]\r?\n", " ", "\n".join(found))   # a command written over several lines
    return next((why for pattern, why in RULES if re.search(pattern, text, re.I)), "")


def main():
    try:
        why = refusal(sys.stdin.buffer.read())
    except Exception as error:   # with most agents, a hook that crashes lets the command through
        why = f"Hook en panne, commande refusée par prudence : {error}"
    if not why:
        print("{}")   # nothing to object: Cursor blocks a command when its hook answers nothing
    elif "--json" in sys.argv:
        print(json.dumps({"decision": "deny", "reason": why}))
    else:
        sys.stderr.buffer.write(f"{why}\n".encode("utf-8", "replace"))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
