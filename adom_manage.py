#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["textual>=8,<9"]
# ///
"""ADOM save manager: backups, reloads and stat editing for ADOM 3.3.4.

Run with:  uv run adom_manage.py   (uv installs Textual on first run)
Mouse and keyboard both work. Save-file logic lives in adom_core.py.
"""
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (Button, DataTable, Footer, Header, Input, Label, SelectionList, Static,
                             TabbedContent, TabPane)
from textual.widgets.selection_list import Selection

import adom_core as core

ERRORS = (core.SaveError, OSError)
VALUE_WIDTH = 13       # room for "old → new" in the details tables


# ADOM's own item colours; hidden statuses are shown in italics
BLESSING_COLORS = {"blessed": "#55d655", "uncursed": "#2fb5b5", "cursed": "#c23b3b"}


def yes_no(flag):
    return "yes" if flag else Text("no", style="dim")


def plain(attack):
    """Hide attack values that are just the defaults every item has."""
    return "" if attack in ("(+0, 1d1)", "(+0, 1d2)", "(+0, )") else attack


def status(char):
    """(status text, (name, level, turn) or None) for the character list."""
    live = core.live_save(char)
    if live:
        return "in game", core.peek(live)
    if core.files_of(core.SAVEDG, char):
        return "no .svg (open in ADOM?)", None
    slots = core.backups(char)
    game = core.newest_game(slots[0]) if slots else None
    return "backups only", core.peek(game) if game else None


class ClickTable(DataTable):
    """A DataTable where one click selects (Textual's own needs a second click)."""

    def _on_click(self, event):
        # Textual also runs DataTable._on_click after this; check once it has moved the cursor.
        before = self.cursor_coordinate
        self.call_after_refresh(self._select_if_moved, before)

    def _select_if_moved(self, before):
        if self.cursor_coordinate != before:
            self.action_select_cursor()


# ---------------------------------------------------------------- dialogs

class Ask(ModalScreen):
    """Asks for text. Dismisses with the answer, or None when cancelled."""
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, question, value="", number=False):
        super().__init__()
        self.question, self.value, self.number = question, value, number

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.question)
            yield Input(self.value, type="integer" if self.number else "text")
            with Horizontal(classes="buttons"):
                yield Button("OK", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_input_submitted(self, event):
        self.dismiss(event.value)

    def on_button_pressed(self, event):
        self.dismiss(self.query_one(Input).value if event.button.id == "ok" else None)

    def action_cancel(self):
        self.dismiss(None)


class Confirm(ModalScreen):
    """Yes/no question. Dismisses with True or False."""
    BINDINGS = [("y", "answer(True)", "Yes"), ("n,escape", "answer(False)", "No")]

    def __init__(self, question):
        super().__init__()
        self.question = question

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.question)
            with Horizontal(classes="buttons"):
                yield Button("Yes", variant="error", id="yes")
                yield Button("No", id="no")

    def on_button_pressed(self, event):
        self.dismiss(event.button.id == "yes")

    def action_answer(self, yes):
        self.dismiss(yes)


# ---------------------------------------------------------------- screens

class Characters(Screen):
    BINDINGS = [("a", "autosave", "Autosave capture"), ("o", "open_folder", "Open save folder"),
                ("q", "app.quit", "Quit")]

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="info")
        yield ClickTable(cursor_type="row", id="characters")
        yield Footer()

    def on_mount(self):
        self.query_one(DataTable).add_columns("Character", "Status", "Level", "Turn")

    def on_screen_resume(self):
        self.refresh_list()

    def refresh_list(self):
        state = "ON" if self.app.autosave else "off"
        self.query_one("#info", Static).update(
            f"Save folder: {core.SAVEDG}\nBackups:     {core.SLOTS}\n"
            f"Autosave capture: {state}\n\nClick a character (or Enter) to open it.")
        table = self.query_one(DataTable)
        table.clear()
        for char in core.characters():
            text, info = status(char)
            table.add_row(char, text, info[1] if info else "", info[2] if info else "", key=char)

    def on_data_table_row_selected(self, event):
        self.app.push_screen(Character(event.row_key.value))

    def action_autosave(self):
        self.app.toggle_autosave()
        self.refresh_list()

    def action_open_folder(self):
        core.open_folder()


class Character(Screen):
    BINDINGS = [("d", "details", "Details"), ("b", "backup", "Backup"), ("r", "reload", "Reload"),
                ("n", "rename", "Rename"), ("x", "delete", "Delete"), ("escape", "back", "Back")]

    def __init__(self, char):
        super().__init__()
        self.char = char

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="info")
        with Horizontal(classes="buttons"):
            yield Button("Details", id="details", variant="primary")
            yield Button("Backup", id="backup")
            yield Button("Reload", id="reload")
            yield Button("Rename", id="rename")
            yield Button("Delete", id="delete", variant="error")
            yield Button("Back", id="back")
        yield Label("Backups, newest first. Click to tick. Details with nothing ticked shows the live save.")
        yield SelectionList(id="backups")
        yield Footer()

    def on_screen_resume(self):
        self.refresh_list()

    def refresh_list(self):
        text, info = status(self.char)
        live = core.live_save(self.char)
        lines = [f"{self.char}   {text}" + (f"   level {info[1]}, turn {info[2]}" if info else "")]
        if live:
            lines.append(f"Live save: {live.name}  ({core.stamp(live)})")
        self.query_one("#info", Static).update("\n".join(lines))
        backups = self.query_one(SelectionList)
        backups.clear_options()
        for slot in core.backups(self.char):
            game = core.newest_game(slot)
            info = core.peek(game) if game else None
            where = f"level {info[1]}, turn {info[2]}" if info else "(empty)"
            backups.add_option(Selection(f"{core.stamp(slot)}  {slot.name:<38} {where}", slot))

    def ticked(self):
        return self.query_one(SelectionList).selected

    def one_ticked(self, what):
        ticked = self.ticked()
        if len(ticked) != 1:
            self.notify(f"Tick exactly one backup to {what}.", severity="warning")
            return None
        return ticked[0]

    async def on_button_pressed(self, event):
        await self.run_action(event.button.id)

    def action_back(self):
        self.app.pop_screen()

    def action_details(self):
        ticked = self.ticked()
        try:
            if not ticked:
                live = core.live_save(self.char)
                if not live:
                    self.notify("No live save. Tick a backup to view it.", severity="warning")
                    return
                self.app.push_screen(Details(core.Save(live), editable=True))
            elif len(ticked) == 1:
                game = core.newest_game(ticked[0])
                if not game:
                    self.notify("That backup has no save file.", severity="warning")
                    return
                self.app.push_screen(Details(core.Save(game), editable=False))
            else:
                self.notify("Tick one backup to view, or none for the live save.", severity="warning")
        except ERRORS as e:
            self.notify(f"Cannot read the save: {e}", severity="error")

    @work
    async def action_backup(self):
        if not core.files_of(core.SAVEDG, self.char):
            self.notify("No game files for this character in the save folder.", severity="warning")
            return
        name = await self.app.push_screen_wait(Ask("Backup name", core.default_name()))
        name = core.clean(name or "")
        if not name:
            return
        if (core.SLOTS / self.char / name).exists():
            if not await self.app.push_screen_wait(Confirm(f"'{name}' exists. Overwrite it?")):
                return
        try:
            core.store(self.char, name)
            self.notify(f"Backed up: {name}")
        except ERRORS as e:
            self.notify(str(e), severity="error")
        self.refresh_list()

    def action_reload(self):
        if core.files_of(core.SAVEDG, self.char) and not core.live_save(self.char):
            self.notify("ADOM has this character open. Quit to the ADOM menu first.", severity="warning")
            return
        slot = self.one_ticked("reload")
        if not slot:
            return
        try:
            core.load(slot)
            self.notify(f"Reloaded: {slot.name}. Now restore the game in ADOM.")
        except ERRORS as e:
            self.notify(str(e), severity="error")
        self.refresh_list()

    @work
    async def action_rename(self):
        slot = self.one_ticked("rename")
        if not slot:
            return
        name = await self.app.push_screen_wait(Ask("New name", slot.name))
        if name is None:
            return
        try:
            dest = core.rename_backup(slot, name)
            self.notify(f"Renamed to: {dest.name}")
        except ERRORS as e:
            self.notify(str(e), severity="error")
        self.refresh_list()

    @work
    async def action_delete(self):
        ticked = self.ticked()
        if not ticked:
            self.notify("Tick the backups to delete.", severity="warning")
            return
        names = "\n".join(f"  {slot.name}" for slot in ticked)
        if not await self.app.push_screen_wait(Confirm(f"Delete these {len(ticked)}?\n{names}")):
            return
        try:
            for slot in ticked:
                core.shutil.rmtree(slot)
            self.notify(f"Deleted {len(ticked)}.")
        except ERRORS as e:
            self.notify(str(e), severity="error")
        self.refresh_list()


class Details(Screen):
    BINDINGS = [("s", "save", "Save"), ("d", "discard", "Discard"), ("escape", "back", "Back")]

    def __init__(self, save, editable):
        super().__init__()
        self.save, self.editable, self.changes = save, editable, {}
        self.skills, self.weapons, self.spells = core.skills(save), core.weapon_skills(save), core.spells(save)
        self.items = core.inventory(save)
        self.notes = core.load_notes(save.name)

    def compose(self) -> ComposeResult:
        s = self.save
        yield Header()
        how = ("Click a value (or Enter) to edit it." if self.editable
               else "Read-only: this is a backup. Reload it to edit.")
        where = "live save" if self.editable else f"backup '{s.path.parent.name}'"
        yield Static(f"{s.name}   {where}  ({core.stamp(s.path)})\n"
                     f"level {s.num(core.PC_LEVEL, 'h')}, turn {s.num(core.TURN)}, "
                     f"exp {s.num(core.EXP, 'q')}, saved {s.num(core.SAVE_COUNT)} times\n{how}", id="info")
        with TabbedContent():
            with TabPane("Stats", id="tab-stats"):
                with VerticalScroll():
                    yield ClickTable(id="attrs", cursor_type="cell")
                    yield ClickTable(id="other", cursor_type="cell")
                    yield Label("Intrinsics" + (" (tick to add, untick to remove)" if self.editable else ""),
                                classes="section")
                    yield SelectionList(id="intrinsics", disabled=not self.editable)
                    yield Static(id="intrinsics-pending")
            with TabPane("Skills & spells", id="tab-skills"):
                with VerticalScroll():
                    yield Label("Skills" + (" (click a value to edit)" if self.editable else ""),
                                classes="section")
                    yield ClickTable(id="skills", cursor_type="cell", zebra_stripes=True)
                    yield Label("Weapon skills" + (" (click a level or hits value to edit)"
                                                   if self.editable else ""), classes="section")
                    yield ClickTable(id="weapons", cursor_type="cell", zebra_stripes=True)
                    yield Label("Spells" + (" (click memory or level to edit)" if self.editable else ""),
                                classes="section")
                    yield ClickTable(id="spells", cursor_type="cell", zebra_stripes=True)
            with TabPane("Inventory", id="tab-inventory"):
                yield Label(("Click Count or Charges to edit (stackable items, wands). " if self.editable else "")
                            + "Click Notes to add your own note. Colours as in game; italic = status "
                            "still hidden in game.", classes="note")
                yield ClickTable(id="inventory", cursor_type="cell", zebra_stripes=True, classes="full")
            with TabPane("Kills", id="tab-kills"):
                yield Static(id="kill-summary", classes="section")
                yield DataTable(id="kills", cursor_type="row", zebra_stripes=True, classes="full")
            with TabPane("Condition", id="tab-condition"):
                yield Label("Read-only. Meanings come from savadomer's notes and are not all "
                            "checked against the game.", classes="note")
                yield DataTable(id="condition", cursor_type="row", zebra_stripes=True, classes="full")
        with Horizontal(classes="buttons"):
            if self.editable:
                yield Button("Save", id="save", variant="success")
                yield Button("Discard", id="discard")
            yield Button("Back", id="back")
        yield Footer()

    def on_mount(self):
        attrs = self.query_one("#attrs", DataTable)
        attrs.add_column("Attribute", key="label")
        attrs.add_column("Now", key="now", width=VALUE_WIDTH)
        attrs.add_column("Max", key="max", width=VALUE_WIDTH)
        attrs.add_column("Marks", key="marks")
        for i, (now, top) in enumerate(core.ATTR_ROWS):
            attrs.add_row(now.label, self.cell(now), self.cell(top),
                          self.save.num(core.ATTR_MARKS + 4 * i), key=str(i))
        other = self.query_one("#other", DataTable)
        other.add_column("Setting", key="label")
        other.add_column("Value", key="value", width=2 * VALUE_WIDTH)
        for i, (f,) in enumerate(core.OTHER_ROWS):
            other.add_row(f.label, self.cell(f), key=str(i))
        self.fill_intrinsics()
        self.fill_info()

    def fill_info(self):
        """The other tabs."""
        skills = self.query_one("#skills", DataTable)
        skills.add_column("Skill", key="label")
        skills.add_column("Value", key="value", width=VALUE_WIDTH)
        for i, (name, value) in enumerate(self.skills):
            skills.add_row(name, self.cell(value), key=str(i))
        weapons = self.query_one("#weapons", DataTable)
        weapons.add_column("Skill", key="label")
        weapons.add_column("Level", key="level", width=VALUE_WIDTH)
        weapons.add_column("Hits", key="hits", width=VALUE_WIDTH)
        weapons.add_column("Next level at", key="next")
        for i, (name, level, hits, needed) in enumerate(self.weapons):
            weapons.add_row(name, self.cell(level), self.cell(hits),
                            "" if needed is None else needed, key=str(i))
        spells = self.query_one("#spells", DataTable)
        spells.add_column("Spell", key="label")
        spells.add_column("Memory", key="memory", width=VALUE_WIDTH)
        spells.add_column("Level", key="level", width=VALUE_WIDTH)
        spells.add_column("To next level", key="next")
        for i, (name, memory, level, to_next) in enumerate(self.spells):
            spells.add_row(name, self.cell(memory), self.cell(level), to_next, key=str(i))
        if not self.spells:
            spells.add_row("(none)", "", "", "")
        inventory = self.query_one("#inventory", DataTable)
        for label, key in (("Slot", "slot"), ("Item", "label"), ("Notes", "notes"), ("Count", "count"),
                           ("Status", "status"),
                           ("Melee", "melee"), ("Missile", "missile"), ("[DV, PV]", "dvpv"),
                           ("Charges", "charges"), ("Bonus", "bonus"), ("Identified", "identified"),
                           ("Status known", "known")):
            inventory.add_column(label, key=key)
        for n, it in enumerate(self.items):
            style = BLESSING_COLORS.get(it["blessing"], "") + ("" if it["blessing_known"] else " italic")
            inventory.add_row(it["slot"], Text(it["name"], style=style), self.notes.get(it["uid"], ""),
                              self.item_cell(it, "count"),
                              Text(it["blessing"], style=style),
                              plain(it["melee"]), plain(it["missile"]),
                              "" if it["dv_pv"] == "[+0, +0]" else it["dv_pv"],
                              self.item_cell(it, "charges"), it["bonus"],
                              yes_no(it["identified"]), yes_no(it["blessing_known"]), key=str(n))
        first, killed = core.kills(self.save)
        total = sum(count for _, count in killed)
        self.query_one("#kill-summary", Static).update(
            f"First kill: {first or 'none yet'}.   {total} kills of {len(killed)} kinds."
            if killed else "No kills yet.")
        table = self.query_one("#kills", DataTable)
        table.add_columns("Monster", "Killed")
        for name, count in killed:
            table.add_row(name, count)
        cond = self.query_one("#condition", DataTable)
        cond.add_columns("What", "Value")
        for label, text in core.condition(self.save):
            cond.add_row(label, text)

    def flags(self):
        return self.changes.get(core.INTRINSIC_FLAGS, self.save.get(core.INTRINSIC_FLAGS))

    def fill_intrinsics(self):
        flags = self.flags()
        box = self.query_one("#intrinsics", SelectionList)
        box.clear_options()
        box.add_options([Selection(name, i, bool(flags >> i & 1))
                         for i, name in enumerate(core.INTRINSICS)])

    def on_selection_list_selected_changed(self, event):
        if event.selection_list.id != "intrinsics":
            return
        unknown = self.flags() & ~core.KNOWN_INTRINSICS        # keep bits we have no name for
        flags = sum(1 << i for i in event.selection_list.selected) | unknown
        if flags != self.flags():
            core.set_change(self.save, self.changes, core.INTRINSIC_FLAGS, flags)
            self.redraw()

    def item_cell(self, it, what):
        """Count or charges: editable ones go through cell() so pending edits show."""
        f = it[f"{what}_field"]
        if f:
            return self.cell(f)
        return it[what] if what == "count" else (it["charges"] or "")

    def cell(self, f):
        old = self.save.get(f)
        if f in self.changes:
            return Text(f"{old} → {self.changes[f]}", style="bold yellow")
        return Text(str(old))

    def redraw(self):
        attrs = self.query_one("#attrs", DataTable)
        for i, (now, top) in enumerate(core.ATTR_ROWS):
            attrs.update_cell(str(i), "now", self.cell(now))
            attrs.update_cell(str(i), "max", self.cell(top))
        other = self.query_one("#other", DataTable)
        for i, (f,) in enumerate(core.OTHER_ROWS):
            other.update_cell(str(i), "value", self.cell(f))
        inventory = self.query_one("#inventory", DataTable)
        for n, it in enumerate(self.items):
            for what in ("count", "charges"):
                if it[f"{what}_field"]:
                    inventory.update_cell(str(n), what, self.cell(it[f"{what}_field"]))
        skills = self.query_one("#skills", DataTable)
        for i, (_, value) in enumerate(self.skills):
            skills.update_cell(str(i), "value", self.cell(value))
        weapons = self.query_one("#weapons", DataTable)
        for i, (_, level, hits, _) in enumerate(self.weapons):
            weapons.update_cell(str(i), "level", self.cell(level))
            weapons.update_cell(str(i), "hits", self.cell(hits))
        spells = self.query_one("#spells", DataTable)
        for i, (_, memory, level, _) in enumerate(self.spells):
            spells.update_cell(str(i), "memory", self.cell(memory))
            spells.update_cell(str(i), "level", self.cell(level))
        old, new = self.save.get(core.INTRINSIC_FLAGS), self.flags()
        added = [n for i, n in enumerate(core.INTRINSICS) if (new & ~old) >> i & 1]
        removed = [n for i, n in enumerate(core.INTRINSICS) if (old & ~new) >> i & 1]
        pending = [f"+ {n}" for n in added] + [f"- {n}" for n in removed]
        self.query_one("#intrinsics-pending", Static).update(
            Text("Pending: " + ", ".join(pending), style="bold yellow") if pending else "")
        self.sub_title = f"{len(self.changes)} unsaved change(s)" if self.changes else ""

    def on_data_table_cell_selected(self, event):
        if event.data_table.id == "inventory" and event.cell_key.column_key.value == "notes":
            self.edit_note(self.items[int(event.cell_key.row_key.value)], event.cell_key.row_key.value)
            return
        if not self.editable:
            self.notify("Read-only. Reload this backup to edit it.", severity="warning")
            return
        key, column = event.cell_key.row_key.value, event.cell_key.column_key.value
        table = event.data_table.id
        if table == "attrs" and column != "marks":
            self.edit(core.ATTR_ROWS[int(key)][1 if column == "max" else 0])
        elif table == "other":
            self.edit(core.OTHER_ROWS[int(key)][0])
        elif table == "inventory" and column in ("count", "charges"):
            f = self.items[int(key)][f"{column}_field"]
            if f:
                self.edit(f)
            else:
                self.notify("Only stackable items (count) and wands or fletchery sets (charges) "
                            "can be edited.", severity="warning")
        elif table == "skills" and column == "value":
            self.edit(self.skills[int(key)][1])
        elif table == "weapons" and column in ("level", "hits"):
            self.edit(self.weapons[int(key)][1 if column == "level" else 2])
        elif table == "spells" and column in ("memory", "level") and key is not None:
            self.edit(self.spells[int(key)][1 if column == "memory" else 2])
        elif column != "label":
            self.notify("That column is view-only.", severity="warning")

    @work
    async def edit_note(self, it, key):
        text = await self.app.push_screen_wait(Ask(f"Note for {it['name']}", self.notes.get(it["uid"], "")))
        if text is None:
            return
        try:
            core.save_note(self.save.name, it["uid"], text)
        except OSError as e:
            self.notify(f"Could not save the note: {e}", severity="error")
            return
        self.notes = core.load_notes(self.save.name)
        self.query_one("#inventory", DataTable).update_cell(key, "notes", self.notes.get(it["uid"], ""))
        self.notify("Note saved (stored beside your backups, not in the game save).")

    @work
    async def edit(self, f):
        current = self.changes.get(f, self.save.get(f))
        text = await self.app.push_screen_wait(
            Ask(f"{f.label} ({f.low} to {f.high})", str(current), number=True))
        if not text:
            return
        try:
            core.set_change(self.save, self.changes, f, int(text))
        except ValueError:
            self.notify(f"Not a number: {text}", severity="error")
        except core.SaveError as e:
            self.notify(str(e), severity="error")
        self.redraw()

    async def on_button_pressed(self, event):
        await self.run_action(event.button.id)

    def action_save(self):
        if not self.editable:
            return
        if not self.changes:
            self.notify("Nothing to save.")
            return
        try:
            backup = core.save_edits(self.save, self.changes)
        except ERRORS as e:
            self.notify(str(e), severity="error", timeout=15)
            return
        self.app.notify(f"Saved. Restore point: '{backup}' in backups.")
        self.app.pop_screen()

    def action_discard(self):
        if self.changes:
            self.changes.clear()
            self.fill_intrinsics()
            self.redraw()
            self.notify("Changes discarded.")

    @work
    async def action_back(self):
        if self.changes and not await self.app.push_screen_wait(Confirm("Discard unsaved changes?")):
            return
        self.app.pop_screen()


# ---------------------------------------------------------------- app

class Manager(App):
    TITLE = "ADOM save manager"
    CSS = """
    Ask, Confirm { align: center middle; }
    .dialog { width: 70; height: auto; border: thick $primary; background: $surface; padding: 1 2; }
    .buttons { height: auto; margin: 1 0 0 0; }
    .buttons Button { margin-right: 1; }
    #info { padding: 0 1 1 1; }
    DataTable { height: auto; margin: 0 1 1 1; }
    Character > Label { padding: 1 1 0 1; }
    SelectionList { height: 1fr; margin: 0 1; }
    #intrinsics { height: auto; margin: 0 1; }
    SelectionList > .selection-list--button,
    SelectionList > .selection-list--button-highlighted { color: $panel; background: $panel; }
    SelectionList > .selection-list--button-selected,
    SelectionList > .selection-list--button-selected-highlighted {
        color: $background; background: $success; text-style: bold;
    }
    TabbedContent { height: 1fr; }
    TabPane { height: 1fr; padding: 0; }
    TabPane > VerticalScroll { height: 1fr; }
    VerticalScroll > DataTable { max-height: 1000; }     /* only the tab scrolls, not each table */
    DataTable.full { height: 1fr; margin-bottom: 0; }     /* a tab's only table: it owns both scrollbars */
    .section { padding: 1 1 0 1; text-style: bold; }
    .note { padding: 1 1 0 1; color: $text-muted; width: 100%; }
    #intrinsics-pending { padding: 0 1; }
    """

    def __init__(self):
        super().__init__()
        self.autosave = False
        self.last, self.previous = {}, {}

    def on_mount(self):
        self.push_screen(Characters())
        self.set_interval(2, self.capture_autosaves)

    def toggle_autosave(self):
        self.autosave = not self.autosave
        now = core.save_times() or {}
        self.last, self.previous = dict(now), now

    def capture_autosaves(self):
        """While switched on, back up every save that changed and has been still for 2 s."""
        now = core.save_times()
        if now is None or not self.autosave:
            return
        if core.watcher_skip.is_set():          # our own writes are not new saves
            core.watcher_skip.clear()
            self.last, self.previous = dict(now), now
            return
        captured = False
        for char, t in now.items():
            if self.last.get(char) != t and self.previous.get(char) == t:
                try:
                    core.store(char, "auto " + core.default_name())
                    self.notify(f"Autosave captured: {char}")
                except ERRORS as e:
                    self.notify(f"Autosave capture failed: {e}", severity="error")
                self.last[char] = t
                captured = True
        self.previous = now
        if captured and isinstance(self.screen, (Characters, Character)):
            self.screen.refresh_list()


if __name__ == "__main__":
    Manager().run()
