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
                    yield Label("Weapon skills", classes="section")
                    yield DataTable(id="weapons", cursor_type="row", zebra_stripes=True)
                    yield Label("Spells", classes="section")
                    yield DataTable(id="spells", cursor_type="row", zebra_stripes=True)
            with TabPane("Kills", id="tab-kills"):
                with VerticalScroll():
                    yield Static(id="kill-summary", classes="section")
                    yield DataTable(id="kills", cursor_type="row", zebra_stripes=True)
            with TabPane("Condition", id="tab-condition"):
                with VerticalScroll():
                    yield Label("Read-only. Meanings come from savadomer's notes and are not all "
                                "checked against the game.", classes="note")
                    yield DataTable(id="condition", cursor_type="row", zebra_stripes=True)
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
        """The read-only tabs."""
        weapons = self.query_one("#weapons", DataTable)
        weapons.add_columns("Skill", "Level", "Hits", "Next level at")
        for name, level, hits, needed in core.weapon_skills(self.save):
            weapons.add_row(name, level, hits, "" if needed is None else needed)
        spells = self.query_one("#spells", DataTable)
        spells.add_columns("Spell", "Memory", "Level", "To next level")
        for row in core.spells(self.save) or [("(none)", "", "", "")]:
            spells.add_row(*row)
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
        old, new = self.save.get(core.INTRINSIC_FLAGS), self.flags()
        added = [n for i, n in enumerate(core.INTRINSICS) if (new & ~old) >> i & 1]
        removed = [n for i, n in enumerate(core.INTRINSICS) if (old & ~new) >> i & 1]
        pending = [f"+ {n}" for n in added] + [f"- {n}" for n in removed]
        self.query_one("#intrinsics-pending", Static).update(
            Text("Pending: " + ", ".join(pending), style="bold yellow") if pending else "")
        self.sub_title = f"{len(self.changes)} unsaved change(s)" if self.changes else ""

    def on_data_table_cell_selected(self, event):
        if not self.editable:
            self.notify("Read-only. Reload this backup to edit it.", severity="warning")
            return
        row, column = int(event.cell_key.row_key.value), event.cell_key.column_key.value
        if event.data_table.id == "attrs":
            if column == "marks":
                self.notify("Training marks are view-only.", severity="warning")
                return
            self.edit(core.ATTR_ROWS[row][1 if column == "max" else 0])
        else:
            self.edit(core.OTHER_ROWS[row][0])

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
    .section { padding: 1 1 0 1; text-style: bold; }
    .note { padding: 1 1 0 1; color: $text-muted; }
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
