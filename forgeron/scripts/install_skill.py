#!/usr/bin/env python3
"""Install, list, remove or bring back skills, in the right folder for each agent.

  add      validate, audit, then copy (or link) a skill for the chosen agents
  list     every skill of this machine: which agents see it, which ones miss it
           and why, where it comes from, whether it changed since then, and
           copies that differ
  remove   take a skill away, by its name or by one of its folders; a copy goes
           to ~/.forgeron/backups/
  restore  put back the last copy set aside

One folder often serves several agents: as few copies as possible are made. A
skill that is replaced or removed is always kept in ~/.forgeron/backups/, and a
receipt of each installation in ~/.forgeron/installed.json. What other tools
wrote (skills-lock.json, the metadata of "gh skill") is read, never changed.
Nothing is downloaded, and no script of the skill is run. With --expect, the
content must be the one that was audited; a link can change afterwards.

What calls for a decision comes first: under "ATTENTION" in the text, in
"warnings" in the JSON, and then on stderr as well. A folder that fails does not
stop the others: what was done is reported, what failed goes to stderr and to
"failed" in the JSON, and the exit code is 2.

Exit codes: 0 done, 1 refused (invalid, dangerous or changed), 2 usage, or a
file that cannot be read or moved, 3 nothing found.

Examples:
  python3 install_skill.py add path/to/my-skill --agent claude-code codex
  python3 install_skill.py add my-skill.skill --agent all --scope project
  python3 install_skill.py add path/to/my-skill --agent claude-code --link
  python3 install_skill.py remove my-skill --all
  python3 install_skill.py restore my-skill --all
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import errno
import hashlib
import itertools
import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # never litter the skill folder with __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _agents as A  # noqa: E402
import _skilllib as L  # noqa: E402
import package_skill  # noqa: E402
import security_audit  # noqa: E402
import validate_skill  # noqa: E402

SCOPES = {"user": "utilisateur", "project": "projet"}
NPX_IGNORES = {"metadata.json", ".git", "__pycache__", "__pypackages__"}   # left out of the hash of "npx skills"
MANAGED = {"synchronisé": "retire-le dans claude.ai → Plugins (ancien menu : Personnaliser → Compétences)",
           "plugin": "désactive ou désinstalle son plugin", "administrateur": "demande à l'administrateur"}
SHELL = set("$`\"%!")       # a shell acts on these even between quotes: a folder named with one never goes in a command to copy


# --------------------------------------------------------------------------
# files and links
# --------------------------------------------------------------------------

def real_place(path: Path) -> Path:
    """Where a skill is once the links to its skills folder are followed, but not the skill itself, which may be a link.

    It gives one name to each place, and some Windows machines cannot create a folder through a link.
    """
    return Path(os.path.realpath(path.parent)) / path.name


def make_link(source: Path, target: Path) -> None:
    try:
        os.symlink(source, target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi   # a junction needs no special right on Windows
        _winapi.CreateJunction(str(source), str(target))


def drop_link(path: Path) -> None:
    """Remove the link itself, never what it points to."""
    try:
        os.unlink(path)
    except OSError:
        if os.name != "nt":
            raise
        os.rmdir(path)          # a junction


class Torn(OSError):
    """A move that stopped half way: only the copy is whole."""


def _delete_copied(source: Path, target: Path) -> None:
    """Delete a folder just copied to `target`, when nothing else is possible. Stopped half way, it takes back from the copy what it has lost."""
    try:
        for folder, _, _ in L.walk(source):
            if not os.access(folder, os.W_OK):
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(folder))
        shutil.rmtree(source)
    except BaseException as exc:            # Ctrl+C too
        try:
            for rel, path in L.iter_skill_files(target, include_ignored=True):
                if not os.path.lexists(source / rel):
                    (source / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, source / rel, follow_symlinks=False)
        except BaseException:
            raise Torn(f"{L.trouble(exc) if isinstance(exc, OSError) else 'Commande interrompue.'}\nIl manque des fichiers dans {source}. La copie complète est dans {target}") from None
        shutil.rmtree(target, ignore_errors=True)
        raise


def _move(source: Path, target: Path) -> None:
    """Move a folder, all or nothing. shutil.move would delete it file by file, and leave half a skill when one of them is in use."""
    if os.path.lexists(target):
        raise FileExistsError(f"{target} existe déjà")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        L.move(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        old, movable = source.with_name(f".{source.name}.{time.time_ns()}"), True   # another drive: copy, then delete once nothing holds the folder
        try:
            shutil.copytree(source, target, symlinks=True)
            try:
                L.move(source, old)
            except OSError as again:
                if again.errno != errno.EXDEV:
                    raise
                movable = False
        except BaseException:           # Ctrl+C too
            if os.path.lexists(old):
                L.move(old, source)
            shutil.rmtree(target, ignore_errors=True)
            raise
        if movable:
            shutil.rmtree(old, ignore_errors=True)
        else:           # it came with the image of a container: such a folder can be copied and deleted, never renamed
            _delete_copied(source, target)


def delivered(root: Path) -> dict:
    """{relative path: bytes} an agent gets from a skill folder: what an archive would hold, no tests, no caches."""
    return package_skill.read_kept(package_skill.select_files(root)[0])


def write_copy(contents: dict, folder: Path) -> None:
    """Write the files, with the scripts ready to run."""
    for rel, data in contents.items():
        out = folder / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        if data.startswith(L.STARTS_ALONE):
            out.chmod(0o755)


def fingerprint_of(path: Path) -> str:
    """Fingerprint of what gets delivered: packages that an installed skill adds for itself are not a change. "" when something cannot be read."""
    try:
        return L.digest(delivered(path))
    except OSError:
        return ""


# --------------------------------------------------------------------------
# backups and receipts
# --------------------------------------------------------------------------

def backups() -> Path:
    return Path.home() / ".forgeron" / "backups"


def receipts_file() -> Path:
    return backups().with_name("installed.json")


def receipts() -> dict:
    """{place: receipt} of what this script installed, to see later what changed."""
    data = L.read_json(receipts_file())
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def damaged_receipts() -> bool:
    return os.path.isfile(receipts_file()) and not isinstance(L.read_json(receipts_file()), dict)


def rescue_receipts() -> list:
    """Rename a file of receipts that makes no sense, to start a new one. [what to say about it], once."""
    kept = receipts_file().with_name("installed.json.abime")
    if damaged_receipts():
        with contextlib.suppress(OSError), L.alone(receipts_file()):
            receipts_file().read_bytes()      # an error here: another program holds it, and nothing is wrong with it
            if damaged_receipts():
                L.move(receipts_file(), kept, replace=True)
                return [f"La liste des installations était illisible. Elle est gardée dans {kept}. « list » ne sait plus si les skills installés avant ont changé : "
                        "installe-les de nouveau pour qu'il le dise."]
    return []


def set_receipt(path: Path, receipt: dict | None) -> bool:
    """Replace the receipt of a place, or drop it. False when it cannot be written: that never stops an installation."""
    place = str(real_place(path))
    if receipt or place in receipts():
        try:
            with L.alone(receipts_file()):
                if damaged_receipts():      # writing now would erase the others
                    return False
                _write_json(receipts_file(), {k: v for k, v in {**receipts(), place: receipt}.items() if v})
        except (OSError, UnicodeError):       # Linux takes any bytes in the name of a folder, text or not
            return False
    return True


def _write_json(path: Path, data: dict) -> None:
    L.replace_text(path, json.dumps(data, indent=2) + "\n")          # in plain ASCII: under Linux, the name of a folder may be no text


def set_aside(path: Path, name: str, reason: str) -> Path | None:
    """Move a skill to the backups, with its receipt. A link is only removed: its source is still there."""
    if L.is_link(path):
        drop_link(path)
        set_receipt(path, None)
        return None
    safe, stamp = L.folder_name(name), dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backups().mkdir(parents=True, exist_ok=True)
    for n in itertools.count(1):      # never the folder of another command that saves the same skill at the same second
        folder = backups() / (f"{safe}-{stamp}" + f"-{n}" * (n > 1))
        with contextlib.suppress(FileExistsError):
            folder.mkdir()
            break
    try:
        _write_json(folder / "origin.json", {"name": name, "path": str(path), "reason": reason, "fingerprint": fingerprint_of(path),
                                             "saved": time.time(), "receipt": receipts().get(str(real_place(path)))})
        _move(path, folder / safe)
        set_receipt(path, None)
    except Torn:
        raise
    except BaseException:           # Ctrl+C too: the skill is in one of the two places, whole
        if os.path.lexists(path):
            shutil.rmtree(folder, ignore_errors=True)
        else:
            bring_back(folder)
        raise
    return folder


def skill_in(folder: Path) -> Path | None:
    """The skill that a backup holds, beside its origin.json."""
    return next((p for p in folder.iterdir() if p.is_dir()), None)


def bring_back(folder: Path) -> None:
    """Undo set_aside: the skill goes back where it was, with its receipt."""
    origin = L.read_json(folder / "origin.json")
    target = real_place(Path(origin["path"]))
    _move(skill_in(folder), target)
    set_receipt(target, origin.get("receipt"))
    shutil.rmtree(folder, ignore_errors=True)


def replace(target: Path, name: str, reason: str, put) -> Path | None:
    """Set aside what is there, then call `put`. If that fails or is interrupted, what was there comes back, or the error says where it is."""
    source, receipt = os.path.realpath(target) if L.is_link(target) else "", receipts().get(str(real_place(target)))
    saved = None
    try:
        saved = set_aside(target, name, reason) if source or target.exists() else None
        put()
    except BaseException as exc:
        failed, empty = isinstance(exc, OSError), not os.path.lexists(target)
        try:
            if saved:
                bring_back(saved)
            elif source and empty:
                make_link(Path(source), real_place(target))
                set_receipt(target, receipt)
        except OSError:
            if failed or empty:         # else interrupted too late: the new version is there, complete
                raise OSError(f"{L.trouble(exc) if failed else 'Commande interrompue.'}\nCe qui était dans {target} n'a pas pu y revenir. "
                              f"Tu le trouveras dans {saved or source}") from None
        raise
    return saved


def saved_copies(name: str) -> list:
    """[(origin, folder)] of the copies of a skill, most recent first."""
    found = [(L.read_json(f), f.parent) for f in backups().glob("*/origin.json")] if backups().is_dir() else []
    mine = [(data, folder) for data, folder in found if isinstance(data, dict) and data.get("name") == name and skill_in(folder)]
    return sorted(mine, key=lambda f: (-f[0].get("saved", 0), f[1].name))


# --------------------------------------------------------------------------
# installed copies
# --------------------------------------------------------------------------

def version_of(sk: L.Skill) -> str:
    """metadata.version, or the field of the same name that Claude Code also accepts."""
    meta = sk.frontmatter.get("metadata")
    return str((meta.get("version") if isinstance(meta, dict) else "") or sk.frontmatter.get("version") or "")


def npx_hash(contents: dict) -> str:
    """The computedHash of skills-lock.json, version 2 (README of github.com/vercel-labs/skills, "Lock File Content Hash")."""
    h = hashlib.sha256()
    for rel, data in contents.items():   # sorted by path, as there
        if not NPX_IGNORES & set(rel.split("/")):
            data = data if b"\0" in data else data.replace(b"\r\n", b"\n")
            h.update(b"%s\0%d\0%s" % (os.fsencode(rel), len(data), data))
    return h.hexdigest()


def all_files(path: Path) -> dict | None:
    """{relative path: bytes} of a folder, None when a link, or something unreadable, leaves it incomplete."""
    try:
        files = L.iter_skill_files(path, include_ignored=True)
    except OSError:
        return None
    contents = L.read_files(files)
    return contents if len(contents) == len(files) and None not in contents.values() else None


def origin_of(path: Path, sk: L.Skill, contents: dict | None = None) -> tuple:
    """(origin, differs) of a skill followed by another tool, else (None, None). Reads the files of that tool, never writes them.

    `differs` compares what is in the folder, or `contents`, with what the tool installed there: None when that cannot be told.
    """
    lock = L.read_json(path.parent.parent.parent / "skills-lock.json")
    skills = lock.get("skills") if isinstance(lock, dict) else None
    entry = (skills.get(sk.name) or skills.get(path.name)) if isinstance(skills, dict) else None
    if isinstance(entry, dict):
        expected = entry.get("computedHash") if lock.get("version") == 2 else None   # version 1 used another formula
        found = (contents or all_files(path)) if expected else None
        return ({"tool": "npx skills", "source": str(entry.get("source") or "source inconnue"), "ref": str(entry.get("ref") or "")},
                npx_hash(found) != expected if found else None)
    meta = sk.frontmatter.get("metadata")
    if isinstance(meta, dict) and any(str(k).startswith("github-") for k in meta):
        return {"tool": "gh skill", "source": str(meta.get("github-repo") or "GitHub"), "ref": str(meta.get("github-ref") or "")}, None
    return None, None


def update_risk(origin: dict) -> str:
    return (f"une mise à jour ou une réinstallation par « {origin['tool']} » remettrait la version de {origin['source']} "
            "et effacerait les changements faits ici : garde-en une copie ailleurs")


def state_of(path: Path, known: dict, twin: bool = False) -> dict:
    """What "list" says of an installed copy. `modified` is None when nobody recorded what was installed. A `twin` elsewhere needs the fingerprint too."""
    receipt = known.get(str(real_place(path))) or known.get(os.path.realpath(path))
    sk, mark, unreadable = L.Skill(path, path / "SKILL.md"), "", ""
    try:
        sk = L.load_skill(path)
        if sk.headless:
            unreadable = "l'en-tête de SKILL.md. validate_skill.py dit quoi corriger"
        L.iter_skill_files(path)
        mark = L.digest(delivered(path)) if receipt or twin else ""
    except OSError as exc:
        unreadable = L.trouble(exc.__cause__ or exc).removeprefix("fichier illisible : ")
    modified = mark != receipt.get("fingerprint") if receipt else None        # what cannot be read counts as a change
    origin, differs = origin_of(path, sk)
    if modified and differs is False:   # the other tool has put its own version back since
        receipt, modified = None, False
    at_risk = modified if differs is None else differs
    return {"version": version_of(sk), "fingerprint": mark, "receipt": receipt, "modified": differs if modified is None else modified,
            "unreadable": unreadable, "origin": origin, "warning": update_risk(origin) if origin and at_risk else ""}


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def each(places, act) -> tuple:
    """(rows, failures) of `act` on every place: one that fails does not hide what was done in the others. An ordinary error when nothing was done."""
    rows, failed = [], []
    for path, *more in places:
        try:
            rows.append(act(Path(path), *more))
        except OSError as exc:
            failed.append({"path": str(path), "error": L.trouble(exc)})
    if failed and not rows:
        raise OSError("\n".join(f["error"] for f in failed))
    return rows, failed


def destinations(agents: list, scope: str, project: Path) -> list:
    """[(skills folder, agents that will read it)], with as few copies as possible."""
    user = scope == "user"
    own = {k: A.AGENTS[k].user if user else A.AGENTS[k].project for k in agents}
    reads = {k: {own[k], *(f for f in A.AGENTS[k].also if f.startswith("~/") == user)} for k in agents}
    chosen: dict = {}
    for k in sorted(agents, key=lambda k: len(reads[k])):   # those with a single folder decide first
        place = next((f for f in chosen if f in reads[k]), own[k])
        chosen.setdefault(place, []).append(k)
    return [(A.expand(f, project=project), tuple(sorted(who))) for f, who in chosen.items()]


def no_skill_here(given: Path, root: Path, args) -> str:
    """Why a folder or an archive cannot be installed. A repository keeps its skills lower: they are named, with the command that installs one."""
    if root == given.parent:            # nobody asked for what lies beside that file
        return f"{given} n'est ni un dossier, ni une archive .skill ou .zip"
    found = []
    for folder, folders, names in L.walk(root):
        rel = folder.relative_to(root)
        skill = "SKILL.md" in names and L.find_skill_md(folder)
        found += [rel.as_posix()] * bool(skill)
        deeper = not skill and len(rel.parts) < 5 and not rel.name.endswith("-workspace")      # as low as repo-main/plugins/media/skills/photos, not in test runs
        folders[:] = [d for d in folders if deeper and d not in L.IGNORED_DIRS and not L.is_link(folder / d)]
    if not found:
        return f"SKILL.md introuvable dans {given}"
    found.sort()
    unpacked = given.with_suffix("")            # an archive was only opened in a temporary folder
    place, first = (root, "Installe") if root == given else (unpacked, f'Décompresse cette archive dans "{unpacked}", puis installe')
    one = next((rel for rel in found if not (SHELL | {"\\"}) & set(rel) and L.plain(rel) == rel), "<dossier du skill>")
    options = " ".join(args.agent) + f" --scope {args.scope}" * bool(args.scope) + f' --project "{args.project}"' * bool(args.project) + " --link" * args.link
    return (f"SKILL.md introuvable dans {given}. Skills trouvés dans ses sous-dossiers ({len(found)}) : {L.plain(', '.join(found[:30]))}{'…' if len(found) > 30 else '.'}\n"
            f'{first} celui que tu veux, par exemple :\n  install_skill.py add "{place / one}" --agent {options}'
            + "\nAvec --expect, donne l'empreinte de ce dossier-là : relève-la avec security_audit.py." * bool(args.expect))


def check(given: Path, agents: list, args) -> tuple:
    """(skill, fingerprint, why it is refused, findings). An archive is opened here, once: what is checked is what gets installed."""
    sk, findings = validate_skill.validate(given, "claude-code" if set(agents) == {"claude-code"} else "portable")
    if not sk.skill_md.exists():
        raise ValueError(no_skill_here(given, sk.root, args))
    mark = L.fingerprint(sk.root)
    known = [k for k in sk.frontmatter if all(k in validate_skill.READ_BY.get(a, ()) for a in agents if a != "claude-code")]      # Claude Code ignores the fields of others
    errors = [f for f in findings if f.severity == "error" and (args.link or f.code != "E014")      # a copy takes the name of the skill, a link keeps the one of its folder
              and not (f.code == "E034" and any(f"« {k} »" in f.message for k in known))]
    for f in errors:
        f.hint = f.hint.replace(" (--profile claude-code)", "")      # an option of validate_skill.py
    if errors:
        return sk, mark, f"{len(errors)} erreur(s) de validation", errors
    if args.expect and args.expect != mark:
        return sk, mark, f"le contenu n'est pas celui qui a été audité (attendu {args.expect[:19]}…, trouvé {mark[:19]}…)", []
    risks = [f for f in security_audit.audit(sk.root).findings if f.severity in ("critical", "high")]
    if risks and not args.accept_risks:
        return sk, mark, (f"{len(risks)} risque(s) élevé(s) ou critique(s). Skill d'un autre : n'insiste pas. Le tien : corrige. "
                          "Sinon, explique chaque constat à l'utilisateur et, avec son accord, relance avec --accept-risks"), risks
    return sk, mark, "", []


def restore_command(name: str, rows: list) -> str:
    """Command that puts back what was replaced or removed."""
    return "install_skill.py restore " + (name if L.NAME_RE.match(name) else f'"{name}"') + (" --all" if len(rows) > 1 else "")


def add(sk: L.Skill, source: str, places: list, link: bool, dry_run: bool) -> tuple:
    """(rows, warnings, failures). The new version is complete beside the target before the current one is touched."""
    root, warnings = sk.root, []
    files, left_out = ([], []) if link else package_skill.select_files(root)
    contents, mark = package_skill.read_kept(files), fingerprint_of(root)

    def put(target: Path, agents: tuple) -> dict:
        place, linked = real_place(target), L.is_link(target)
        there = linked or target.exists()
        # the disk of macOS ignores capitals, and realpath leaves them as they were typed
        itself = os.path.realpath(target) == os.path.realpath(root) or there and not linked and os.path.samefile(target, root)
        if link and itself and not linked:
            raise FileExistsError(f"le skill est déjà dans {target} : rien à installer")
        same = there and linked == link and (itself or not link and fingerprint_of(target) == mark)
        row = {"path": str(target), "agents": list(agents), "mode": "lien" if link else "copie", "action": "déjà à jour" if same else "remplacé" if there else "installé"}
        if there and not same and not linked:
            row["modified"] = state_of(target, receipts())["modified"]
        if not same and not dry_run:
            draft = place.with_name(f".{os.getpid()}.new")      # never the draft of another command that installs it here too
            shutil.rmtree(draft, ignore_errors=True)
            draft.parent.mkdir(parents=True, exist_ok=True)
            try:
                write_copy(contents, draft)
                saved = replace(target, sk.name, "remplacé", lambda: make_link(root, place) if link else _move(draft, place))
            finally:
                shutil.rmtree(draft, ignore_errors=True)
            row["backup"] = str(saved) if saved else None
        if not dry_run and (link or linked or not itself):   # a copy that is its own source keeps its receipt, and what it says of later changes
            receipt = {"name": sk.name, "source": source, "version": version_of(sk), "fingerprint": mark, "date": dt.date.today().isoformat()}
            up_to_date = same and receipts().get(str(place), {}).get("fingerprint") == mark   # nothing was installed: the date stays
            if not up_to_date and not set_receipt(target, receipt):
                warnings.append(f"Le reçu de l'installation n'a pas pu être écrit dans {backups().parent} : « list » ne dira pas si cette copie change par la suite.")
        origin, differs = (None, None) if link else origin_of(target, sk, contents)
        if differs:
            warnings.append(f"Dans {target}, {update_risk(origin)}.")
        return row
    rows, failed = each([(folder / sk.name, agents) for folder, agents in places], put)
    replaced = [r for r in rows if r.get("backup")]
    changed = [f"La copie placée dans {r['path']} a été modifiée depuis son installation : elle serait remplacée, après une sauvegarde. "
               "Reporte d'abord dans la nouvelle version les changements à garder." if dry_run else
               f"La copie placée dans {r['path']} avait été modifiée depuis son installation : ces changements ne sont pas dans la nouvelle version. "
               f"Ils sont gardés dans {r['backup']} ; pour les remettre : {restore_command(sk.name, replaced)}" for r in rows if r.get("modified")]
    missing = [name for name in left_out if name != "evals/"]
    if missing and any(real_place(Path(r["path"])) != root for r in rows):      # nothing is missing from a copy that is its own source
        changed.append(f"Pas copié : {', '.join(missing)}. Si le skill en a besoin : pour un lien, mets à sa place les fichiers qu'il montre, puis relance ; pour des paquets, réinstalle-les dans la copie.")
    return rows, changed + warnings, failed


def link_warning(root: Path) -> str:
    return (f"--expect vient de vérifier le contenu, mais avec --link l'agent lira toujours l'état présent de {root} : tout changement fait ensuite sera "
            "suivi sans nouveau contrôle. Choisis : relance sans --link pour figer le contenu vérifié, ou garde le lien si ce dossier est à l'utilisateur et que "
            "personne d'autre ne le modifie. « install_skill.py list » dira si le contenu a changé.")


def other_versions(sk: L.Skill, command: str, rows: list, served: list, project: Path) -> list:
    """Each other version of the skill that a served agent reads too, and what puts an end to it. `command` installs this one."""
    new, out = {real_place(Path(r["path"])) for r in rows}, []
    for i in A.installed_skills(project, every=True):
        readers, place = [a for a in served if a in i.seen_by], real_place(i.path)
        if (not readers or sk.name not in (i.name, i.path.name) or i.scope in ("plugin", "synchronisé")        # Claude Code gives these another name
                or {place, Path(os.path.realpath(place))} & new or fingerprint_of(i.path) == fingerprint_of(sk.root)):
            continue
        user, base = i.scope == SCOPES["user"], i.path.parents[2]            # the project, when the skill is in one
        owner = next((k for k, a in A.AGENTS.items() if real_place(A.expand(a.user if user else a.project, project=base) / sk.name) == place), "")
        if i.scope in MANAGED:
            advice = MANAGED[i.scope]
        elif owner:
            advice = f"pour la remplacer par celle-ci : {command} --agent {owner}" + ("" if user else f' --project "{base}"')
        else:                 # "add" never writes there
            advice = f'pour la retirer : install_skill.py remove "{"<ce dossier>" if SHELL & set(str(i.path)) else i.path}"'
        out.append(f"Une autre version de « {sk.name} » est aussi lue par {_labels(readers)}, dans {i.path}. Selon l'agent, c'est l'une ou l'autre qui sert ; {advice}")
    return out


def visibility_warning(sk: L.Skill, project: Path) -> str:
    """Why Claude Code may not show the description of a skill, "" when there is room for it. A dry run counts it as installed."""
    skills = A.installed_skills(project)
    if not any(i.name == sk.name and "claude-code" in i.agents for i in skills):
        skills.append(A.Installed(sk.name, f"{sk.description}{sk.frontmatter.get('when_to_use') or ''}", sk.root, "", ("claude-code",),
                                  manual=sk.frontmatter.get("disable-model-invocation") is True))
    if sk.name not in A.hidden_descriptions(skills, A.skill_usage(), A.WINDOW):
        return ""
    return (f"La description de « {sk.name} » risque de ne pas être visible dans Claude Code (estimation) : la liste des skills est pleine, et les moins utilisés perdent leur "
            "description en premier, donc un nouveau skill. Il ne se déclencherait presque plus seul. Avec l'accord de l'utilisateur, passe ceux qui servent peu en « name-only » "
            "(réglage skillOverrides, menu /skills ; sans effet sur ceux des plugins), ou retire ceux qui ne servent pas. « relevance.py --installed » aide à choisir.")


def candidates(name: str, agents: list, scope: str, project: Path) -> tuple:
    """(places where a skill can be removed, the other places where it is). One of these places can be given instead of its name."""
    places: dict = {}
    skills = A.installed_skills(project, every=True)      # a link and the folder it leads to are two places
    given = real_place(Path(name)) if os.path.isabs(name) else None
    name = next((i.name for i in skills if real_place(i.path) == given), name)
    for i in skills:
        if name in (i.name, i.path.name):
            places.setdefault(real_place(i.path), i).also_at(i)
    found = places.values()
    mine = [i for i in ([places[given]] if given in places else found)
            if i.scope in SCOPES.values() and (not scope or i.scope == SCOPES[scope]) and (not agents or set(agents) & set(i.agents))]
    return mine, [i for i in found if i not in mine]


def restore(name: str, everything: bool, dry_run: bool) -> tuple:
    """(rows, failures, empty places whose copy comes next if the same command is run again)"""
    latest: dict = {}
    for origin, folder in saved_copies(name):
        latest.setdefault(origin["path"], folder)
    chosen = dict(list(latest.items())[:None if everything else 1])

    def put(target: Path, folder: Path) -> dict:
        saved = None if dry_run else replace(target, name, "remplacé par une restauration", lambda: bring_back(folder))
        return {"path": str(target), "backup": str(saved) if saved else None}
    rows, failed = each(chosen.items(), put)
    left = dict.fromkeys(origin["path"] for origin, folder in saved_copies(name) if folder not in chosen.values())
    return rows, failed, list(itertools.takewhile(lambda path: path not in chosen and not os.path.lexists(path), left))


def listing(project: Path) -> dict:
    found, known = A.installed_skills(project), receipts()
    names = [i.name for i in found]
    rows = [{"name": i.name, "scope": i.scope, "agents": list(i.agents), "seen_by": list(i.seen_by), "unseen": i.unseen, "manual": i.manual, "name_only": i.name_only,
             "plugin": i.plugin, "path": str(i.path), "file": i.file, "link": L.is_link(i.path), **state_of(i.path, known, names.count(i.name) > 1)} for i in found]
    different = sorted({n for n in names if len({r["fingerprint"] for r in rows if r["name"] == n} - {""}) > 1})
    return {"skills": rows, "different_copies": different}


# --------------------------------------------------------------------------
# command line
# --------------------------------------------------------------------------

def _labels(agents) -> str:
    return ", ".join(A.AGENTS[a].label for a in agents)


def notes(row: dict) -> list:
    """What "list" adds under a skill: who misses it and why, then where it comes from when somebody recorded it."""
    receipt, origin, unseen = row["receipt"], row["origin"], row["unseen"]
    out = [f"illisible : {row['unreadable']}"] if row["unreadable"] else []
    out += [f"pas vu par {_labels(a for a in unseen if unseen[a] == why)} : {why}" for why in dict.fromkeys(unseen.values()) if "illisible" not in why]
    if row["file"] != "SKILL.md" and row["seen_by"]:
        out.append(f"son fichier s'appelle {row['file']}, renomme-le SKILL.md : des agents ne le voient pas")
    if row["manual"]:
        out.append(f"ne part pas seul dans {validate_skill.readers('disable-model-invocation')} : appelle-le par son nom (disable-model-invocation)")
    if row["name_only"]:
        out.append("part rarement seul dans Claude Code, qui n'en montre que le nom (réglage skillOverrides, « name-only »)")
    if receipt:
        version = f"version {receipt['version']}, " if receipt.get("version") else ""
        out.append(("modifié depuis l'installation du" if row["modified"] else "installé le") + f" {receipt.get('date')} ({version}depuis {receipt.get('source')})")
    if origin:
        out.append(("modifié depuis son installation ; " if row["modified"] and not receipt else "")
                   + f"origine : {origin['source']}{', ' if origin['ref'] else ''}{origin['ref']} (« {origin['tool']} »)")
    return out + ([f"ATTENTION : {row['warning']}"] if row["warning"] else [])


def announce(warnings: list, out) -> None:
    """Before anything else: these lines call for a decision."""
    if warnings:
        print("ATTENTION", *(f"  · {L.plain(w)}" for w in warnings), "", sep="\n", file=out)


def finish(failed: list) -> int:
    """Exit code, once what could not be done is said."""
    for f in failed:
        print(f"Erreur : {f['error']}", file=sys.stderr)
    return 2 if failed else 0


def main() -> int:
    L.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="Installe, liste, retire ou restaure des skills, dans le bon dossier de chaque agent.",
                                 epilog="Codes : 0 fait · 1 refusé (invalide, dangereux ou modifié) · 2 usage, ou fichier impossible à lire ou à déplacer · 3 rien trouvé.")
    sub = ap.add_subparsers(dest="command", required=True)
    for command, text in (("add", "valide, audite puis installe un skill"), ("list", "liste les skills de cette machine, et les agents qui les voient"),
                          ("remove", "retire un skill, en gardant une copie"), ("restore", "remet en place la dernière copie gardée")):
        p = sub.add_parser(command, help=text, description=text[:1].upper() + text[1:] + ".")
        if command != "list":
            p.add_argument("skill", help={"add": "dossier du skill, .skill ou .zip", "remove": "nom du skill, ou un des dossiers où il est installé"}.get(command, "nom du skill"))
        if command in ("add", "remove"):
            p.add_argument("--agent", nargs="+", choices=(*A.AGENTS, "all"), required=command == "add", default=[], help="agent(s) concerné(s), ou all")
            p.add_argument("--scope", choices=tuple(SCOPES), default="", help="pour tous les projets (user) ou pour un seul (project)")
        if command == "add":
            p.add_argument("--link", action="store_true", help="crée un lien vers le dossier au lieu d'une copie : pratique pendant la mise au point")
            p.add_argument("--expect", default="", help="empreinte relevée lors de l'audit : refuse tout contenu différent (à utiliser sans --link)")
            p.add_argument("--accept-risks", action="store_true", help="installe malgré un risque élevé, déjà relu et expliqué à l'utilisateur")
        if command in ("remove", "restore"):
            p.add_argument("--all", action="store_true", help="agit sur tous les emplacements")
        if command != "restore":
            p.add_argument("--project", help="dossier du projet (défaut : le dossier courant)" + (". Sans --scope, veut dire --scope project" if command != "list" else ""))
        if command != "list":
            p.add_argument("--dry-run", action="store_true", help="montre ce qui serait fait, sans rien changer")
        p.add_argument("--json", action="store_true", help="sortie JSON")
    try:
        return run(ap.parse_args())
    except (ValueError, OSError) as exc:
        L.die(L.trouble(exc) if isinstance(exc, OSError) else str(exc))


def run(args) -> int:
    named, dry_run = getattr(args, "project", None), getattr(args, "dry_run", False)
    project, scope = L.user_path(named or Path.cwd()).resolve(), getattr(args, "scope", "") or ("project" if named else "")
    planned = " (essai : rien n'a été changé)" if dry_run else ""
    if not dry_run:
        announce(rescue_receipts(), sys.stderr)

    if args.command == "add":
        agents = list(A.AGENTS) if "all" in args.agent else list(dict.fromkeys(args.agent))
        given = L.user_path(args.skill).resolve()
        archive = given.is_file() and given.suffix.lower() in (".skill", ".zip")
        if args.link and archive:
            L.die("une archive ne peut pas être liée : décompresse-la d'abord")
        sk, mark, refused, findings = check(given, agents, args)
        if refused:
            if args.json:
                L.print_json({"refused": refused, "findings": [f.to_dict() for f in findings]})
            else:
                print(L.format_findings(findings), f"\nRefusé : {refused}.", sep="\n" if findings else "", file=sys.stderr)
            return 1
        rows, warnings, failed = add(sk, str(given if archive else sk.root), destinations(agents, scope or "user", project), args.link, dry_run)
        served = [a for a in agents if any(a in r["agents"] for r in rows)]
        command = f'install_skill.py add "{given if archive else sk.root}"' + " --link" * args.link + " --accept-risks" * args.accept_risks
        warnings += other_versions(sk, command, rows, served, project)
        if args.link and args.expect:
            warnings.insert(0, link_warning(sk.root))
        hidden = visibility_warning(sk, project) if "claude-code" in served else ""
        if hidden:
            warnings.append(hidden)
        announce(warnings, sys.stderr if args.json else sys.stdout)
        if args.json:
            L.print_json({"warnings": warnings, "name": sk.name, "fingerprint": mark, "installed": rows, "failed": failed})
            return finish(failed)
        print(f"« {sk.name} »{planned} :")
        for r in rows:
            print(f"  {r['action']} ({r['mode']}) : {r['path']}\n      pour {_labels(r['agents'])}" + (f"\n      ancienne version : {r['backup']}" if r.get("backup") else ""))
        replaced = [r for r in rows if r.get("backup")]
        if replaced:
            print(f"\nPour revenir à l'ancienne version : {restore_command(sk.name, replaced)}")
        print("\nPour l'utiliser : décris ton besoin, ou appelle-le par son nom.")
        for a in served:
            print(f"  {A.AGENTS[a].label:<22} {A.AGENTS[a].invoke.format(name=sk.name):<24} {A.AGENTS[a].reload}")
        if "codex" in served:
            print(f"Dans Codex, appelle-le par ${sk.name} : par défaut, il ne voit que le nom des skills.")
        print(f"\nEmpreinte du contenu : {mark}")
        return finish(failed)

    if args.command == "list":
        res = listing(project)
        if args.json:
            L.print_json(res)
            return 0
        for where in dict.fromkeys(r["scope"] for r in res["skills"]):
            print(f"\n{where[:1].upper() + where[1:]} :")
            for r in (r for r in res["skills"] if r["scope"] == where):
                first = f"  {r['name']:<34} {r['version'] or '—':<8} {r['plugin'] or _labels(r['seen_by']) or 'aucun agent'}{' (lien)' if r['link'] else ''}"
                print(*map(L.plain, (first, r["path"], *notes(r))), sep="\n      ")
        changed = sorted({r["name"] for r in res["skills"] if r["modified"]})
        print("\n" + L.plain(f"{len(res['skills'])} skill(s)." + (f" Copies différentes : {', '.join(res['different_copies'])}." if res["different_copies"] else "")
                      + (f" Modifiés depuis leur installation : {', '.join(changed)}." if changed else "")))
        return 0

    if args.command == "remove":
        agents = list(A.AGENTS) if "all" in args.agent else args.agent
        mine, others = candidates(args.skill, agents, scope, project)
        if not mine:
            managed = [i for i in others if i.scope in MANAGED]
            print("\n".join(L.plain(f"« {args.skill} » est {m.scope} ({m.path}) : {MANAGED[m.scope]}.") for m in managed) or f"« {args.skill} » n'est pas installé ici.", file=sys.stderr)
            return 3
        if len(mine) > 1 and not args.all:
            L.die("plusieurs emplacements, précise --agent, --scope ou --all, ou donne un de ces dossiers à la place du nom :\n" + "\n".join(L.plain(f"  {i.path} ({i.scope} : {_labels(i.agents)})") for i in mine))
        source = {str(i.path): os.path.realpath(i.path) for i in (*mine, *others)}
        name, asked = (mine[0].path.name, agents) if os.path.isabs(args.skill) else (args.skill, agents or A.AGENTS)

        def take(path: Path) -> dict:
            link = L.is_link(path)
            saved = None if dry_run else set_aside(path, name, "retiré")
            return {"path": str(path), "link": link, "backup": str(saved) if saved else None}
        rows, failed = each([(i.path,) for i in mine], take)
        kept = [r for r in rows if not r["link"]]
        gone = [source[r["path"]] for r in kept]
        broken = [i for i in others if source[str(i.path)] in gone]
        left = [i for i in (*mine, *others) if i not in broken and str(i.path) not in [r["path"] for r in rows]]
        lost = [a for a in A.AGENTS if any(a in i.seen_by for i in (*mine, *broken)) and not any(a in i.seen_by for i in left) and a not in asked]
        if args.json:
            L.print_json({"removed": rows, "broken_links": [str(i.path) for i in broken], "also_lost_by": lost, "failed": failed})
        else:
            print(f"Retiré{planned} :")
            for r in rows:
                link = "« restore » ne le remettra pas" if source[r["path"]] in gone else "le dossier du skill reste où il est"
                print(f"  {L.plain(r['path'])}" + (f"\n      copie gardée : {r['backup']}" if r["backup"] else f"\n      simple lien : {link}" if r["link"] else ""))
            for i in broken:
                print(L.plain(f"  {i.path} ne marche plus : c'est un lien vers ce dossier ({_labels(i.agents)})"))
            if lost:
                print(f"Agents qui perdent {'aussi ' if agents else ''}ce skill : {_labels(lost)}")
            if kept:
                print(f"Pour revenir en arrière : {restore_command(name, kept)}")
        return finish(failed)

    rows, failed, waiting = restore(args.skill, args.all, dry_run)
    if not rows:
        print(f"Aucune copie de « {args.skill} » dans {backups()}.", file=sys.stderr)
        return 3
    if args.json:
        L.print_json({"restored": rows, "waiting": waiting, "failed": failed})
    else:
        print(f"Remis en place{planned} :")
        for r in rows:
            print(f"  {L.plain(r['path'])}" + (f"\n      version remplacée, gardée ici : {r['backup']}" if r["backup"] else ""))
        if waiting:
            print("Une copie attend encore pour :", *(f"  {L.plain(path)}" for path in waiting),
                  "Relance la même commande pour la remettre aussi (avec --all dès le départ, tout revient d'un coup).", sep="\n")
    return finish(failed)


if __name__ == "__main__":
    L.run(main)
