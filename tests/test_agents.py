"""Where agents keep their skills, and which installed skills really load."""
from __future__ import annotations

import datetime as dt
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from helpers import TempCase, make_skill, write, write_json
import _agents as A
import install_skill


class Discovery(TempCase):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.project = self.tmp / "repo" / "packages" / "web"
        self.project.mkdir(parents=True)
        (self.tmp / "repo" / ".git").mkdir()

    def names(self):
        return {(s.name, s.scope) for s in A.discover(A.skill_roots(self.project, self.home))}

    def test_finds_project_and_user_skills_of_every_agent(self):
        make_skill(self.tmp / "repo" / ".claude/skills", "root-skill")
        make_skill(self.project / ".agents/skills", "web-skill")
        make_skill(self.tmp / "repo" / ".github/skills", "copilot-skill")
        make_skill(self.home / ".claude/skills", "mine")
        make_skill(self.home / ".gemini/config/skills", "antigravity-skill")
        make_skill(self.home / ".config/opencode/skills", "opencode-skill")
        self.assertEqual(self.names(), {
            ("root-skill", "projet"), ("web-skill", "projet"), ("copilot-skill", "projet"),
            ("mine", "utilisateur"), ("antigravity-skill", "utilisateur"), ("opencode-skill", "utilisateur")})

    def test_a_closed_folder_of_another_agent_stops_nothing(self):
        """A "sudo codex" leaves ~/.codex to root. Before Python 3.14, Path.is_dir() raises an error there instead of saying no."""
        make_skill(self.home / ".claude/skills", "mine")

        def closed(name):
            real = getattr(Path, name)

            def ask(path, *args, **kw):
                if {".codex", "packages", "plugins"} & set(path.parts[-2:-1]):
                    raise PermissionError(13, "Permission denied", str(path))
                return real(path, *args, **kw)
            return mock.patch.object(Path, name, ask)
        with closed("is_dir"), closed("exists"):
            self.assertEqual(self.names(), {("mine", "utilisateur")})

    def test_a_folder_of_the_administrator_is_the_one_of_this_system(self):
        """"C:/Program Files/…" is an ordinary folder name under Linux and macOS: a repository could hold one."""
        for system, others in (("nt", "posix"), ("posix", "nt")):
            mine, theirs = A.admin_dirs(system), A.admin_dirs(others)
            self.assertTrue(mine)
            self.assertEqual({place[1:2] == ":" for _, place in mine}, {system == "nt"})
            self.assertEqual({*mine, *theirs}, set(A.ADMIN_DIRS))
            self.assertFalse({*mine} & {*theirs})

    def test_outside_a_repository_only_the_current_folder_counts(self):
        make_skill(self.tmp / ".claude/skills", "from-a-parent")
        loose = self.tmp / "loose" / "folder"
        make_skill(loose / ".claude/skills", "here")
        self.assertEqual({s.name for s in A.discover(A.skill_roots(loose, self.home))}, {"here"})

    def test_reads_synced_skills_but_not_their_container_folder(self):
        make_skill(self.home / ".claude/skills/synced/abc123", "pdf")
        self.assertEqual(self.names(), {("pdf", "synchronisé")})

    def test_plugins_come_from_the_installed_list_not_from_marketplace_catalogs(self):
        plugins = self.home / ".claude/plugins"
        make_skill(plugins / "marketplaces/shop/plugins/ghost/skills", "never-installed")
        real = plugins / "cache/shop/tool/1.0"
        make_skill(real / "skills", "from-plugin")
        write_json(plugins / "installed_plugins.json",
                   {"version": 2, "plugins": {"tool@shop": [{"scope": "user", "installPath": str(real)}]}})
        self.assertEqual(self.names(), {("from-plugin", "plugin")})

    def test_nested_skill_md_inside_a_skill_is_not_a_second_skill(self):
        root = make_skill(self.home / ".claude/skills", "outer")
        make_skill(root / "examples", "inner")
        self.assertEqual(self.names(), {("outer", "utilisateur")})

    def test_a_test_workspace_is_not_a_skill_but_a_skill_may_be_named_so(self):
        make_skill(self.home / ".claude/skills", "google-workspace")
        make_skill(self.home / ".claude/skills/release-notes-workspace/snapshots", "1-1.0.0-abcdef12")
        self.assertEqual(self.names(), {("google-workspace", "utilisateur")})

    def installed(self, name, size=1000, agents=("claude-code",)):
        return A.Installed(name, "x" * size, self.home / name, "utilisateur", agents)

    def test_descriptions_that_no_longer_fit_are_named_least_used_first(self):
        """Over budget, Claude Code removes whole descriptions, starting with the skills invoked least."""
        skills = [self.installed(f"s{i}") for i in range(8)]
        usage = {"s7": {"count": 9, "last": "2026-12-01"}, "s6": {"count": 2, "last": "2026-12-01"}}
        hidden = A.hidden_descriptions(skills, usage, 200_000)     # 6,000 characters
        self.assertNotIn("s7", hidden)
        self.assertNotIn("s6", hidden)
        self.assertEqual(len(hidden), 3, hidden)
        self.assertEqual(hidden[0], "s5")                          # the last ones in the listing go first
        self.assertEqual(A.hidden_descriptions(skills, usage, 1_000_000), [])

    def test_only_what_claude_code_lists_counts(self):
        skills = [self.installed(f"s{i}") for i in range(4)] + [self.installed(f"codex{i}", agents=("codex",)) for i in range(9)]
        self.assertEqual(A.hidden_descriptions(skills, {}, 200_000), [])
        self.assertEqual(A.listing_size(skills), A.listing_size(skills[:4]))
        self.assertLess(A.listing_size([self.installed("long", 9000)]), 1600)   # an entry is cut at 1,536 characters

    def test_plugin_skill_usage_is_recorded_under_its_full_name(self):
        once = {"count": 3, "last": "2026-12-01"}
        self.assertEqual(A.uses("brainstorming", "superpowers", {"superpowers:brainstorming": once}), once)
        self.assertEqual(A.uses("brainstorming", "superpowers", {"other:brainstorming": once})["count"], 0)
        self.assertEqual(A.uses("docx", "", {"anthropic-skills:docx": once, "docx": {"count": 1, "last": "2026-12-20"}}), {"count": 4, "last": "2026-12-20"})

    def test_manual_skills_take_no_room_in_the_listing(self):
        make_skill(self.home / ".claude/skills", "manual", extra="disable-model-invocation: true\n")
        make_skill(self.home / ".claude/skills", "auto", extra="when_to_use: Also when the user says « livre ».\n")
        found = {s.name: s for s in A.discover(A.skill_roots(self.project, self.home))}
        self.assertEqual(found["manual"].listing_chars, 0)
        self.assertGreater(found["auto"].listing_chars, len(found["auto"].description))

    def test_same_file_reached_twice_is_listed_once(self):
        make_skill(self.home / ".claude/skills", "mine")
        roots = A.skill_roots(self.project, self.home)
        self.assertEqual(len(A.discover(roots + roots)), 1)


class WhatEachAgentSees(TempCase):
    """Being in a skills folder is not enough: too deep, or turned off in the settings, and the agent never sees the skill."""

    def setUp(self):
        super().setUp()
        self.home, self.project = self.tmp / "home", self.tmp / "repo"
        (self.project / ".git").mkdir(parents=True)

    def found(self) -> dict:
        return {s.name: s for s in A.installed_skills(self.project, self.home)}

    def test_a_folder_one_level_too_deep_is_missed_by_the_agents_that_read_a_single_level(self):
        """An archive unpacked in a folder of the same name: the most common way to lose a skill."""
        make_skill(self.home / ".claude/skills/convert-invoices", "convert-invoices")
        make_skill(self.home / ".agents/skills/tidy-photos", "tidy-photos")
        found = self.found()
        self.assertEqual(found["convert-invoices"].seen_by, ("cursor", "opencode", "grok"))
        self.assertIn("remonte-le d'un niveau", found["convert-invoices"].unseen["claude-code"])
        self.assertEqual(set(found["tidy-photos"].unseen), {"gemini-cli", "antigravity"})
        self.assertEqual(A.listing_size(list(found.values())), 0)

    def test_copilot_reads_the_folder_of_claude_code_in_a_project_only(self):
        """Only VS Code reads the personal one (docs.github.com, "About agent skills")."""
        make_skill(self.home / ".claude/skills", "mine")
        make_skill(self.project / ".claude/skills", "ours")
        found = self.found()
        self.assertEqual([("copilot" in found[name].agents) for name in ("mine", "ours")], [False, True])

    def test_the_command_line_of_antigravity_reads_the_folder_of_gemini_cli(self):
        make_skill(self.home / ".gemini/skills", "mine")
        self.assertEqual(self.found()["mine"].seen_by, ("gemini-cli", "antigravity"))

    def test_a_synced_skill_a_plugin_skill_and_a_versioned_one_are_at_their_place(self):
        make_skill(self.home / ".claude/skills/synced/abc123", "pdf")
        make_skill(self.home / ".gemini/config/skills/sort-mail", "1.2.0")
        plugin = self.home / ".claude/plugins/cache/shop/tool/1.0"
        make_skill(plugin / "skills/group", "from-plugin")
        write_json(self.home / ".claude/plugins/installed_plugins.json", {"plugins": {"tool@shop": [{"installPath": str(plugin)}]}})
        self.assertEqual({name: s.unseen for name, s in self.found().items()}, {"pdf": {}, "1.2.0": {}, "from-plugin": {}})

    def test_a_skill_turned_off_in_claude_code_is_not_seen_by_it(self):
        for name in ("off", "manual", "short", "back"):
            make_skill(self.home / ".claude/skills", name)
        write_json(self.home / ".claude/settings.json", {"skillOverrides": {"off": "off", "manual": "user-invocable-only", "short": "name-only", "back": "off", "odd": 3}})
        write_json(self.project / ".claude/settings.json", {"skillOverrides": {"back": "off"}})
        write_json(self.project / ".claude/settings.local.json", {"skillOverrides": {"back": "on"}})
        found = self.found()
        self.assertIn("skillOverrides", found["off"].unseen["claude-code"])
        self.assertIn("par son nom", found["manual"].unseen["claude-code"])
        self.assertIn("cursor", found["off"].seen_by)                     # a setting of Claude Code says nothing to the others
        self.assertEqual((found["short"].unseen, found["back"].unseen), ({}, {}))
        self.assertEqual(A.listing_size(list(found.values())), sum(len(n) + 4 for n in ("short", "back")) + len(found["back"].description))
        self.assertEqual(A.hidden_descriptions([found["off"], found["short"]], {}, 10), [])

    def test_a_skill_whose_file_is_named_in_lower_case_is_found(self):
        root = make_skill(self.home / ".claude/skills", "mine")
        (root / "SKILL.md").rename(root / "skill.md")
        one = self.found()["mine"]
        self.assertEqual((one.skill_md.name, bool(one.description)), ("skill.md", True))

    def test_nobody_sees_it_where_the_case_of_a_name_counts(self):
        """Linux, against Windows and macOS."""
        root, real = make_skill(self.home / ".claude/skills", "mine"), os.path.isfile
        (root / "SKILL.md").rename(root / "skill.md")
        for counts in (True, False):
            with self.subTest(counts=counts), mock.patch.object(os.path, "isfile", lambda p: not counts if str(p).endswith("SKILL.md") else real(p)):
                self.assertEqual({"skill.md" in self.found()["mine"].unseen.get(a, "") for a in ("claude-code", "cursor", "opencode")}, {counts})

    def test_a_note_named_skill_md_does_not_hide_the_skills_below_it(self):
        write(make_skill(self.home / ".claude/skills/group", "mine").parent / "skill.md", "# Mes skills\n")
        self.assertIn("mine", self.found())

    def test_one_unreadable_skill_does_not_hide_the_others(self):
        for name in ("locked", "mine"):
            make_skill(self.home / ".claude/skills", name)
        load = A.L.load_skill
        with mock.patch.object(A.L, "load_skill", lambda p: load(p) if "locked" not in str(p) else open(self.home)):
            found = self.found()
        self.assertIn("illisible", found["locked"].unseen["claude-code"])
        self.assertEqual(found["mine"].unseen, {})

    def test_a_skill_whose_folder_cannot_be_opened_is_named_too(self):
        for name in ("locked", "mine"):
            make_skill(self.home / ".claude/skills", name)

        def but_not_locked(real):
            def call(path="."):
                if str(path).endswith("locked"):
                    raise PermissionError(13, "denied", str(path))
                return real(path)
            return call
        with mock.patch.object(os, "scandir", but_not_locked(os.scandir)), mock.patch.object(os, "listdir", but_not_locked(os.listdir)):
            found = self.found()
        self.assertIn("illisible", found["locked"].unseen["claude-code"])
        self.assertEqual(found["mine"].unseen, {})

    def test_a_setting_nobody_can_read_changes_nothing(self):
        make_skill(self.home / ".claude/skills", "mine")
        for text in ("{broken", "[]", '{"skillOverrides": ["mine"], "enabledPlugins": 3}'):
            write(self.home / ".claude/settings.json", text)
            self.assertEqual(self.found()["mine"].unseen, {})

    def test_a_plugin_turned_off_keeps_its_skills_out_of_sight(self):
        for plugin in ("kept", "stopped"):
            make_skill(self.home / f".claude/plugins/cache/shop/{plugin}/1.0/skills", f"from-{plugin}")
        write_json(self.home / ".claude/plugins/installed_plugins.json",
                   {"plugins": {f"{p}@shop": [{"installPath": str(self.home / f".claude/plugins/cache/shop/{p}/1.0")}] for p in ("kept", "stopped")}})
        write_json(self.home / ".claude/settings.json", {"enabledPlugins": {"kept@shop": True, "stopped@shop": False}, "skillOverrides": {"from-kept": "off"}})
        found = self.found()
        self.assertIn("enabledPlugins", found["from-stopped"].unseen["claude-code"])
        self.assertEqual(found["from-kept"].unseen, {})                   # skillOverrides has no effect on the skills of a plugin

    def test_a_skill_turned_off_in_codex_is_not_seen_by_it(self):
        paths = {name: make_skill(self.home / ".agents/skills", name) / "SKILL.md" for name in ("by-name", "by-path", "literal", "back", "mine")}
        entries = (f'name = "by-name"  # too noisy\nenabled = false', f"path = {json.dumps(str(paths['by-path']))}\nenabled = false",
                   f"path = '{paths['literal']}'\nenabled = false", 'name = "back"\nenabled = false', 'name = "back"\nenabled = true')
        write(self.home / ".codex/config.toml", 'model = "x"\n' + "".join(f"\n[[skills.config]]\n{e}\n" for e in entries) + '\n[other]\nname = "mine"\nenabled = false\n')
        off = {name for name, s in self.found().items() if "codex" in s.unseen}
        self.assertEqual(off, {"by-name", "by-path", "literal"})
        self.assertIn("config.toml", self.found()["by-name"].unseen["codex"])

    def test_a_folder_reached_by_a_link_names_the_agents_of_both_places(self):
        real = make_skill(self.home / ".agents/skills", "mine")
        (self.home / ".claude/skills").mkdir(parents=True)
        install_skill.make_link(real, self.home / ".claude/skills/mine")
        one, = A.installed_skills(self.project, self.home)
        self.assertLessEqual({"claude-code", "codex"}, set(one.seen_by))
        self.assertEqual({s.path.parent.parent.name for s in A.installed_skills(self.project, self.home, every=True)}, {".agents", ".claude"})

    def test_a_skills_folder_that_is_a_link_is_read_by_the_agents_of_both(self):
        make_skill(self.home / ".agents/skills", "mine")
        (self.home / ".claude").mkdir()
        install_skill.make_link(self.home / ".agents/skills", self.home / ".claude/skills")
        for every in (False, True):                                       # one folder: removed once, it is gone for all
            one, = A.installed_skills(self.project, self.home, every=every)
            self.assertLessEqual({"claude-code", "codex"}, set(one.seen_by))

    def test_one_place_is_enough_to_be_seen(self):
        deep = make_skill(self.home / ".agents/skills/group", "mine")
        (self.home / ".gemini/config/skills").mkdir(parents=True)
        install_skill.make_link(deep, self.home / ".gemini/config/skills/mine")
        one, = A.installed_skills(self.project, self.home)
        self.assertEqual(set(one.unseen), {"gemini-cli"})

    def test_the_skills_folder_that_holds_a_skill(self):
        folder = self.project / ".claude/skills"
        self.assertEqual(A.holding(make_skill(folder, "mine")), folder)
        self.assertEqual(A.holding(make_skill(folder / "group", "deep")), folder)
        self.assertIsNone(A.holding(make_skill(self.project / "skills", "draft")))


class Usage(TempCase):
    def test_reads_counts_and_dates_from_claude_json(self):
        write_json(self.tmp / ".claude.json", {"skillUsage": {"pdf": {"usageCount": 4, "lastUsedAt": 1767052800000}}})
        self.assertEqual(A.skill_usage(self.tmp)["pdf"], {"count": 4, "last": "2025-12-30"})

    def test_missing_or_odd_file_gives_no_usage(self):
        self.assertEqual(A.skill_usage(self.tmp), {})
        write_json(self.tmp / ".claude.json", {"skillUsage": ["odd"]})
        self.assertEqual(A.skill_usage(self.tmp), {})

    def counted(self, **uses):
        """Claude Code has counted these: name=(uses, day of the last one)."""
        write_json(self.tmp / ".claude.json", {"skillUsage": {name: {"usageCount": count, "lastUsedAt": int(dt.datetime.fromisoformat(f"{day}T12:00:00+00:00").timestamp() * 1000)}
                                                              for name, (count, day) in uses.items()}})
        return A.skill_usage(self.tmp)

    def real(self):
        return A.real_usage(A.skill_usage(self.tmp), self.tmp)

    def test_the_calls_that_a_live_test_provokes_are_no_need(self):
        before = self.counted(pdf=(4, "2026-03-01"))
        self.counted(pdf=(64, "2026-12-30"), xlsx=(2, "2026-12-30"))                     # the test called the skill 60 times, and another one twice
        A.set_tests_apart(before, self.tmp)
        self.assertEqual(self.real(), {"pdf": {"count": 4, "last": "2026-03-01"}, "xlsx": {"count": 0, "last": ""}})
        before = self.counted(pdf=(65, "2026-12-30"), xlsx=(2, "2026-12-30"))            # used for real on the same day
        self.assertEqual(self.real()["pdf"], {"count": 5, "last": "2026-12-30"})
        self.counted(pdf=(75, "2027-01-02"), xlsx=(2, "2026-12-30"))                     # a second test
        A.set_tests_apart(before, self.tmp)
        self.assertEqual(self.real(), {"pdf": {"count": 5, "last": "2026-12-30"}, "xlsx": {"count": 0, "last": ""}})
        started_again = self.counted(pdf=(3, "2027-02-01"))                              # another computer, or a new file: these tests are not in it
        self.assertEqual(self.real(), started_again)

    def test_a_live_test_that_added_no_use_writes_nothing(self):
        before = self.counted(pdf=(4, "2026-03-01"))
        A.set_tests_apart(before, self.tmp)
        self.assertFalse((self.tmp / ".forgeron").exists())
        write(self.tmp / ".forgeron" / "test-uses.json", '{"pdf": "odd"}')
        self.assertEqual(self.real(), before)


class Table(unittest.TestCase):
    def test_every_agent_has_install_folders_and_an_invocation(self):
        self.assertTrue({"claude-code", "codex", "cursor", "gemini-cli", "antigravity", "copilot", "opencode"} <= set(A.AGENTS))
        for key, agent in A.AGENTS.items():
            self.assertTrue(agent.project.endswith("/skills"), key)
            self.assertTrue(agent.user.startswith("~/"), key)
            self.assertTrue(agent.invoke, key)


if __name__ == "__main__":
    unittest.main()
