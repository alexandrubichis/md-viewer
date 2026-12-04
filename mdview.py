#!/usr/bin/python3
"""MD Viewer: a simple Markdown viewer for GNOME."""

from html import escape as html_escape
import json
import os
import random
import sys
from datetime import date
from urllib.parse import quote
from xml.etree import ElementTree

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango, WebKit  # noqa: E402

# GtkSourceView adds Markdown syntax highlighting to the editor. It is
# optional: without it the editor is a plain text view.
try:
    gi.require_version("GtkSource", "5")
    from gi.repository import GtkSource  # noqa: E402
except (ValueError, ImportError):
    GtkSource = None

APP_ID = "io.github.alexandrubichis.MdView"
APP_NAME = "MD Viewer"
VERSION = "1.6.0"
REPO_URL = "https://github.com/alexandrubichis/md-viewer"

HERE = os.path.dirname(os.path.realpath(__file__))
ASSETS = os.path.join(HERE, "assets")
DEV_ICONS = os.path.join(HERE, "data", "icons")

MD_SUFFIXES = (".md", ".markdown", ".mdown", ".mkd", ".mkdn")
MD_MIME_TYPES = ("text/markdown", "text/x-markdown")

# Adwaita "view" colors, so the page matches the rest of the window.
PAGE_BG = {False: "#ffffff", True: "#1d1d20"}

# System accent colors need libadwaita 1.6 (GNOME 47). Older versions,
# such as Ubuntu 24.04's 1.5, always use the Adwaita blue.
HAS_ACCENT = hasattr(Adw.StyleManager, "get_accent_color_rgba")
DEFAULT_ACCENT = "#3584e4"
DEFAULT_LINK = {False: "#1c71d8", True: "#78aeed"}

ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.5, 3.0, 0.1

PAGE_WIDTHS = ("narrow", "normal", "wide", "full")
THEMES = {
    "system": Adw.ColorScheme.DEFAULT,
    "light": Adw.ColorScheme.FORCE_LIGHT,
    "dark": Adw.ColorScheme.FORCE_DARK,
}
# Settings that are one of a fixed set of choices, each shown as a radio
# group in the app menu through a stateful action ("page_width" -> "app.page-width").
CHOICES = {"page_width": PAGE_WIDTHS, "theme": tuple(THEMES)}

SETTINGS_PATH = os.path.join(GLib.get_user_config_dir(), "mdview", "settings.json")
DEFAULT_SETTINGS = {
    "theme": "system",
    "page_width": "normal",
    "window_width": 860,
    "window_height": 920,
    "maximized": False,
    "whats_new_seen": "",  # The last version whose What's New was dismissed.
    "last_joke": "",  # So the next What's New tells a different one.
}

# What's New groups a release's notes under these headings, written in the
# metainfo as a <p> before each <ul>. Each maps to the dialog's title for
# the group and the jokes that suit it (see data/ai-jokes.json).
NOTE_GROUPS = {
    "new features": ("New features", "features"),
    "features": ("New features", "features"),
    "improvements": ("Improvements", "features"),
    "bug fixes": ("Bug fixes", "fixes"),
    "fixes": ("Bug fixes", "fixes"),
}
JOKES_PATH = os.path.join(HERE, "data", "ai-jokes.json")

# Context menu entries worth keeping; navigation entries make no sense here.
KEEP_MENU_ACTIONS = {
    WebKit.ContextMenuAction.COPY,
    WebKit.ContextMenuAction.COPY_LINK_TO_CLIPBOARD,
    WebKit.ContextMenuAction.COPY_IMAGE_TO_CLIPBOARD,
    WebKit.ContextMenuAction.COPY_IMAGE_URL_TO_CLIPBOARD,
    WebKit.ContextMenuAction.SELECT_ALL,
    WebKit.ContextMenuAction.INSPECT_ELEMENT,
}


def is_markdown(gfile):
    return (gfile.get_basename() or "").lower().endswith(MD_SUFFIXES)


def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return settings
    if isinstance(saved, dict):
        for key, default in DEFAULT_SETTINGS.items():
            if type(saved.get(key)) is type(default):
                settings[key] = saved[key]
    for key, choices in CHOICES.items():
        if settings[key] not in choices:
            settings[key] = DEFAULT_SETTINGS[key]
    return settings


def save_settings(settings):
    try:
        os.makedirs(os.path.dirname(SETTINGS_PATH), exist_ok=True)
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        os.replace(tmp, SETTINGS_PATH)
    except OSError as e:
        print(f"mdview: could not save settings: {e}", file=sys.stderr)


def display_dir(gfile):
    parent = gfile.get_parent()
    if parent is None or parent.get_path() is None:
        return gfile.get_uri()
    path = parent.get_path()
    home = GLib.get_home_dir()
    if path == home or path.startswith(home + os.sep):
        path = "~" + path[len(home):]
    return path


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        settings = app.settings
        super().__init__(
            application=app,
            default_width=settings["window_width"],
            default_height=settings["window_height"],
        )
        if settings["maximized"]:
            self.maximize()
        self.connect("close-request", self._on_close_request)
        self.file = None
        self.closing = False
        self._text = ""  # What the page shows: the file, or the editor's text.
        # The file as it is on disk: its text (BOM removed, "\n" line ends),
        # and what saving needs to write it back the same way.
        self._disk_text = ""
        self._etag = None
        self._bom = False
        self._crlf = False
        self._edit_blocker = None  # Why the file can't be edited, if it can't.
        self._editing = False
        self._render_id = 0
        self._sync_id = 0
        self._sync_paused_until = 0  # Monotonic time; see _show_source_text.
        self._base_uri = None
        self._page_ready = False
        self._monitor = None
        self._reload_id = 0
        # History entries are (file, scroll_y); scroll_y is kept up to date
        # by the page, so leaving a page can record where the reader was.
        self._back = []
        self._forward = []
        self._scroll_y = 0.0
        self._pending_position = None
        self._diagram_open = False  # The page's full-size diagram viewer.

        with open(os.path.join(ASSETS, "template.html"), encoding="utf-8") as f:
            assets_uri = Gio.File.new_for_path(ASSETS).get_uri()
            self._template = f.read().replace("{{ASSETS}}", assets_uri)

        self._build_ui()
        self._add_actions()

        style = Adw.StyleManager.get_default()
        style.connect("notify::dark", lambda *_: self._push_theme())
        if HAS_ACCENT:
            style.connect("notify::accent-color", lambda *_: self._push_theme())
        self._push_theme()

    # UI

    def _build_ui(self):
        self.title = Adw.WindowTitle(title=APP_NAME)

        header = Adw.HeaderBar(title_widget=self.title)
        self.nav_buttons = nav = Gtk.Box(css_classes=["linked"], visible=False)
        nav.append(
            Gtk.Button(
                icon_name="go-previous-symbolic",
                tooltip_text="Back (Alt+←)",
                action_name="win.back",
            )
        )
        nav.append(
            Gtk.Button(
                icon_name="go-next-symbolic",
                tooltip_text="Forward (Alt+→)",
                action_name="win.forward",
            )
        )
        header.pack_start(nav)
        open_button = Gtk.Button(
            icon_name="document-open-symbolic",
            tooltip_text="Open… (Ctrl+O)",
            action_name="win.open",
        )
        header.pack_start(open_button)
        header.pack_end(
            Gtk.ToggleButton(
                icon_name="edit-find-symbolic",
                tooltip_text="Find (Ctrl+F)",
                action_name="win.find-bar",
            )
        )

        menu = Gio.Menu()
        section = Gio.Menu()
        section.append("Open…", "win.open")
        section.append("Reload", "win.reload")
        section.append("Find…", "win.find")
        menu.append_section(None, section)
        section = Gio.Menu()
        section.append("Zoom In", "win.zoom-in")
        section.append("Zoom Out", "win.zoom-out")
        section.append("Reset Zoom", "win.zoom-reset")
        menu.append_section(None, section)
        section = Gio.Menu()
        for label, name in (
            ("Narrow", "narrow"),
            ("Normal", "normal"),
            ("Wide", "wide"),
            ("Full Width", "full"),
        ):
            section.append(label, f"app.page-width::{name}")
        menu.append_section("Page Width", section)
        section = Gio.Menu()
        for label, name in (
            ("Follow System", "system"),
            ("Light", "light"),
            ("Dark", "dark"),
        ):
            section.append(label, f"app.theme::{name}")
        menu.append_section("Style", section)
        section = Gio.Menu()
        section.append("About", "app.about")
        menu.append_section(None, section)
        header.pack_end(
            Gtk.MenuButton(
                icon_name="open-menu-symbolic",
                menu_model=menu,
                primary=True,
                tooltip_text="Main Menu",
            )
        )
        self.edit_button = Gtk.ToggleButton(
            icon_name="document-edit-symbolic",
            tooltip_text="Edit (Ctrl+E)",
            action_name="win.edit",
        )
        header.pack_end(self.edit_button)
        self.save_button = Gtk.Button(
            label="Save",
            tooltip_text="Save (Ctrl+S)",
            action_name="win.save",
            css_classes=["suggested-action"],
            visible=False,
        )
        header.pack_end(self.save_button)

        self.view = WebKit.WebView(vexpand=True, hexpand=True)
        settings = self.view.get_settings()
        settings.set_enable_developer_extras("MDVIEW_DEBUG" in os.environ)
        settings.set_enable_back_forward_navigation_gestures(False)
        settings.set_javascript_can_open_windows_automatically(False)
        self.view.connect("load-changed", self._on_load_changed)
        self.view.connect("decide-policy", self._on_decide_policy)
        self.view.connect("context-menu", self._on_context_menu)
        content = self.view.get_user_content_manager()
        content.register_script_message_handler("mdview", None)
        content.connect("script-message-received::mdview", self._on_page_message)


        open_button2 = Gtk.Button(
            label="Open File…",
            action_name="win.open",
            halign=Gtk.Align.CENTER,
            css_classes=["pill", "suggested-action"],
        )
        welcome = Adw.StatusPage(
            icon_name=APP_ID,
            title=APP_NAME,
            description="Open a Markdown file or drop one here",
            child=open_button2,
        )
        self.error_page = Adw.StatusPage(icon_name="dialog-error-symbolic")

        self.stack = Gtk.Stack()
        self.stack.add_named(welcome, "welcome")
        self.stack.add_named(self.error_page, "error")
        # The editor sits next to the page while editing, or above it in a
        # narrow window.
        self.paned = Gtk.Paned(
            start_child=self._build_editor(), end_child=self.view, wide_handle=True
        )
        self.stack.add_named(self.paned, "document")
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 720sp"))
        narrow.add_setter(self.paned, "orientation", Gtk.Orientation.VERTICAL)
        self.add_breakpoint(narrow)
        self.set_size_request(360, 360)

        # Shown when another program changes the file while it has unsaved edits.
        self.changed_banner = Adw.Banner(
            title="The file was changed by another program", button_label="Reload"
        )
        self.changed_banner.connect("button-clicked", lambda *_: self._confirm_reload())

        self.toasts = Adw.ToastOverlay(child=self.stack)
        toolbar = Adw.ToolbarView(content=self.toasts)
        toolbar.add_top_bar(header)
        toolbar.add_top_bar(self._build_find_bar())
        toolbar.add_top_bar(self.changed_banner)
        self.set_content(toolbar)

        # Mouse side buttons go back and forward.
        buttons = Gtk.GestureClick(button=0)
        buttons.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        buttons.connect("pressed", self._on_mouse_button)
        self.add_controller(buttons)

        # Capture phase, so dropped files reach us before the web view.
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        drop.connect("drop", self._on_drop)
        self.add_controller(drop)

        # Ctrl + mouse wheel zooms; capture phase again, so the page doesn't scroll.
        scroll = Gtk.EventControllerScroll(
            flags=Gtk.EventControllerScrollFlags.VERTICAL
            | Gtk.EventControllerScrollFlags.DISCRETE
        )
        scroll.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)

    def _build_editor(self):
        if GtkSource is not None:
            self.buffer = GtkSource.Buffer(highlight_matching_brackets=False)
            language = GtkSource.LanguageManager.get_default().get_language("markdown")
            if language is not None:
                self.buffer.set_language(language)
            self.editor = GtkSource.View(buffer=self.buffer, auto_indent=True)
        else:
            self.buffer = Gtk.TextBuffer()
            self.editor = Gtk.TextView(buffer=self.buffer)
        self.editor.set_monospace(True)
        self.editor.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        for side in ("left", "right", "top", "bottom"):
            self.editor.set_property(f"{side}-margin", 12)
        self.buffer.connect("changed", self._on_buffer_changed)
        self.buffer.connect("modified-changed", lambda *_: self._update_modified())

        self.editor_scroll = Gtk.ScrolledWindow(child=self.editor, visible=False)
        self.editor_scroll.get_vadjustment().connect(
            "value-changed", lambda *_: self._sync_preview_scroll()
        )
        return self.editor_scroll

    def _build_find_bar(self):
        self.find_entry = Gtk.SearchEntry(
            placeholder_text="Find in document", hexpand=True
        )
        self.find_entry.connect("search-changed", lambda *_: self._find())
        self.find_entry.connect("activate", lambda *_: self._find_step(1))
        self.find_entry.connect("next-match", lambda *_: self._find_step(1))
        self.find_entry.connect("previous-match", lambda *_: self._find_step(-1))
        shortcuts = Gtk.ShortcutController()
        shortcuts.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("<Shift>Return"),
                action=Gtk.CallbackAction.new(lambda *_: self._find_step(-1) or True),
            )
        )
        self.find_entry.add_controller(shortcuts)

        self.find_count = Gtk.Label(css_classes=["dim-label", "numeric"])
        # Arrows and close sit right next to the entry, not at the far end
        # of the bar where GtkSearchBar puts its own close button.
        buttons = Gtk.Box()
        for icon, tooltip, action in (
            ("mdview-arrow-up-symbolic", "Previous Match (Shift+Enter)", "win.find-previous"),
            ("mdview-arrow-down-symbolic", "Next Match (Enter)", "win.find-next"),
            ("window-close-symbolic", "Close (Esc)", "win.find-close"),
        ):
            buttons.append(
                Gtk.Button(
                    icon_name=icon,
                    tooltip_text=tooltip,
                    action_name=action,
                    css_classes=["flat", "circular"],
                )
            )
        box = Gtk.Box(spacing=6)
        box.append(self.find_entry)
        box.append(self.find_count)
        box.append(buttons)

        self.find_bar = Gtk.SearchBar(child=Adw.Clamp(child=box, maximum_size=600))
        self.find_bar.connect_entry(self.find_entry)
        self.find_bar.connect("notify::search-mode-enabled", self._on_find_bar_toggled)
        return self.find_bar

    def _add_actions(self):
        for name, callback in (
            ("open", self._on_open),
            ("reload", lambda *_: self._on_reload_action()),
            ("save", lambda *_: self.save()),
            ("zoom-in", lambda *_: self._zoom(ZOOM_STEP)),
            ("zoom-out", lambda *_: self._zoom(-ZOOM_STEP)),
            ("zoom-reset", lambda *_: self._zoom(None)),
            ("back", lambda *_: self.go_back()),
            ("forward", lambda *_: self.go_forward()),
            ("find", lambda *_: self._open_find()),
            ("find-next", lambda *_: self._find_step(1)),
            ("find-previous", lambda *_: self._find_step(-1)),
            ("escape", lambda *_: self._on_escape()),
            ("find-close", lambda *_: self.find_bar.set_search_mode(False)),
        ):
            action = Gio.SimpleAction(name=name)
            action.connect("activate", callback)
            self.add_action(action)
        # The header bar toggle button mirrors the find bar.
        self.add_action(Gio.PropertyAction.new("find-bar", self.find_bar, "search-mode-enabled"))
        # Edit is a toggle; turning it off may first ask about unsaved changes.
        self._edit_action = Gio.SimpleAction.new_stateful(
            "edit", None, GLib.Variant.new_boolean(False)
        )
        self._edit_action.connect("change-state", self._on_edit_change_state)
        self.add_action(self._edit_action)
        self._update_history_actions()
        self._update_edit_actions()

    # Opening files

    def open_file(self, gfile, fragment=None, from_link=False):
        """Open a file, or a heading in it.

        Following a link adds a history entry; opening a file any other way
        (Open dialog, drag and drop, Files) starts a fresh history.
        """
        if self._leaves_file(gfile):
            self._confirm_leave(lambda: self._open_file(gfile, fragment, from_link))
        else:
            self._open_file(gfile, fragment, from_link)

    def _open_file(self, gfile, fragment, from_link):
        current = self._current_entry()
        position = ("id", fragment) if fragment else None
        if not self._show(gfile, position):
            return
        if from_link and current is not None:
            self._back.append(current)
        elif not from_link:
            self._back.clear()
        self._forward.clear()
        self._update_history_actions()

    def go_back(self):
        if self._diagram_open:
            self._close_diagram()
            return
        self._go(self._back, self._forward)

    def go_forward(self):
        self._go(self._forward, self._back)

    def _go(self, source, target):
        if not source:
            return
        if self._leaves_file(source[-1][0]):
            self._confirm_leave(lambda: self._go_now(source, target))
        else:
            self._go_now(source, target)

    def _go_now(self, source, target):
        if not source:
            return
        gfile, scroll_y = source.pop()
        current = self._current_entry()
        if self._show(gfile, ("y", scroll_y)) and current is not None:
            target.append(current)
        self._update_history_actions()

    def _current_entry(self):
        return None if self.file is None else (self.file, self._scroll_y)

    def _update_history_actions(self):
        self.lookup_action("back").set_enabled(bool(self._back))
        self.lookup_action("forward").set_enabled(bool(self._forward))
        # The buttons only show once a link has been followed.
        self.nav_buttons.set_visible(bool(self._back or self._forward))

    def _show(self, gfile, position):
        """Show gfile and move to position: None (top), ("y", px) or ("id", anchor)."""
        if self.file is not None and gfile.equal(self.file) and self._page_ready:
            self._apply_position(position)
            return True
        if not self._load(gfile):
            return False
        self._pending_position = position
        return True

    def _apply_position(self, position):
        if position is None:
            self._run_js("mdview.scrollToY(0);")
        elif position[0] == "y":
            self._run_js(f"mdview.scrollToY({float(position[1])});")
        else:
            self._run_js(f"mdview.scrollToId({json.dumps(position[1])});")

    def _load(self, gfile):
        try:
            data, etag = gfile.load_contents(None)[1:]
        except GLib.Error as e:
            if self.file is None:
                self._show_error(gfile, e.message)
            else:  # Keep the current document; just say what went wrong.
                self.toasts.add_toast(Adw.Toast(title=f"Could not open {gfile.get_basename()}"))
            return False
        if self._editing:
            self._stop_editing()  # Unsaved changes were dealt with before.
        self.file = gfile
        self._scroll_y = 0.0
        self._diagram_open = False
        self._set_disk_contents(data, etag)
        self._text = self._disk_text
        self._watch(gfile)

        self.title.set_subtitle(display_dir(gfile))
        self._update_title()
        self._update_edit_actions()

        self._base_uri = gfile.get_uri()
        self._page_ready = False
        self.view.load_html(self._page_html(), self._base_uri)
        self.stack.set_visible_child_name("document")
        return True

    def _set_disk_contents(self, data, etag):
        """Remember the file as read from disk, and whether it can be edited."""
        self._etag = etag
        self._bom = data.startswith(b"\xef\xbb\xbf")
        try:
            text = data.decode("utf-8")
            self._edit_blocker = None
        except UnicodeDecodeError:
            text = data.decode("utf-8", errors="replace")
            self._edit_blocker = "This file isn't UTF-8 text, so it can't be edited"
        text = text.removeprefix("﻿")
        self._crlf = "\r\n" in text
        self._disk_text = text.replace("\r\n", "\n")
        if self._edit_blocker is None and not self._can_write(self.file):
            self._edit_blocker = "This file is read-only"

    @staticmethod
    def _can_write(gfile):
        try:
            info = gfile.query_info(
                Gio.FILE_ATTRIBUTE_ACCESS_CAN_WRITE, Gio.FileQueryInfoFlags.NONE, None
            )
        except GLib.Error:
            return False
        if not info.has_attribute(Gio.FILE_ATTRIBUTE_ACCESS_CAN_WRITE):
            return True  # Unknown: let saving find out.
        return info.get_attribute_boolean(Gio.FILE_ATTRIBUTE_ACCESS_CAN_WRITE)

    def _read_disk(self):
        """(bytes, etag) of the current file, or None if it can't be read."""
        try:
            return self.file.load_contents(None)[1:]
        except GLib.Error:
            return None

    def reload(self):
        if self.file is None:
            return
        disk = self._read_disk()
        if disk is None:
            return  # Keep showing the last good version.
        if self._editing:
            self._on_disk_changed_while_editing(*disk)
            return
        self._set_disk_contents(*disk)
        self._text = self._disk_text
        self._update_edit_actions()
        if self._page_ready:
            self._push_render(keep_scroll=True)

    def _on_reload_action(self):
        if self._editing:
            self._confirm_reload()
        else:
            self.reload()

    def _show_error(self, gfile, message):
        self.error_page.set_title("Could Not Open File")
        self.error_page.set_description(f"{gfile.get_basename()}: {message}")
        self.title.set_title(APP_NAME)
        self.title.set_subtitle("")
        self.stack.set_visible_child_name("error")

    def _on_open(self, *_):
        md_filter = Gtk.FileFilter(name="Markdown")
        for mime in MD_MIME_TYPES:
            md_filter.add_mime_type(mime)
        for suffix in MD_SUFFIXES:
            md_filter.add_suffix(suffix[1:])
        all_filter = Gtk.FileFilter(name="All Files")
        all_filter.add_pattern("*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(md_filter)
        filters.append(all_filter)

        dialog = Gtk.FileDialog(filters=filters, default_filter=md_filter)
        if self.file is not None and self.file.get_parent() is not None:
            dialog.set_initial_folder(self.file.get_parent())
        dialog.open(self, None, self._on_open_finish)

    def _on_open_finish(self, dialog, result):
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return  # Dismissed.
        self.open_file(gfile)

    def _on_drop(self, _target, value, _x, _y):
        files = value.get_files()
        if not files:
            return False
        self.open_file(files[0])
        if len(files) > 1:
            self.get_application().open(files[1:], "")
        return True

    # Editing
    #
    # The editor holds the Markdown source; the page shows it as you type.
    # Nothing is written until Save. Unsaved changes are never dropped
    # without asking: closing, following a link, going back or forward,
    # opening another file and reloading all check first. If another
    # program changes the file meanwhile, the editor takes the new version
    # only when there is nothing unsaved; otherwise a banner offers to
    # reload, and saving asks before replacing the other program's changes.

    def _modified(self):
        return self._editing and self.buffer.get_modified()

    def _update_title(self):
        if self.file is None:
            return
        name = self.file.get_basename()
        title = f"• {name}" if self._modified() else name
        self.title.set_title(title)
        self.set_title(title)

    def _update_edit_actions(self):
        can_edit = self.file is not None and self._edit_blocker is None
        # Editing can always be turned off, even if the file became read-only.
        self._edit_action.set_enabled(can_edit or self._editing)
        self.edit_button.set_tooltip_text(
            "Edit (Ctrl+E)" if can_edit or self.file is None else self._edit_blocker
        )
        self.lookup_action("save").set_enabled(self._modified())

    def _update_modified(self):
        self._update_title()
        self._update_edit_actions()

    def _on_edit_change_state(self, action, value):
        if value.get_boolean():
            self._start_editing()
        else:
            self._confirm_leave(self._stop_editing)

    def _start_editing(self):
        if self._editing or self.file is None or self._edit_blocker is not None:
            return
        self._editing = True
        self._edit_action.set_state(GLib.Variant.new_boolean(True))
        self._set_buffer_text(self._disk_text)
        self.editor_scroll.set_visible(True)
        self.save_button.set_visible(True)
        vertical = self.paned.get_orientation() == Gtk.Orientation.VERTICAL
        size = self.paned.get_height() if vertical else self.paned.get_width()
        self.paned.set_position(size // 2)
        self.editor.grab_focus()
        # Open the editor on the word selected in the page, if any, else
        # where the reader was.
        self._run_js("JSON.stringify(mdview.selectionSource());", self._on_selection_source)
        self._update_modified()

    def _stop_editing(self):
        """Leave edit mode. Unsaved changes must have been saved or discarded."""
        if not self._editing:
            return
        self._editing = False
        self._edit_action.set_state(GLib.Variant.new_boolean(False))
        self.editor_scroll.set_visible(False)
        self.save_button.set_visible(False)
        self.changed_banner.set_revealed(False)
        if self._render_id:
            GLib.source_remove(self._render_id)
            self._render_id = 0
        if self._text != self._disk_text:  # Show the file again, not the discarded edits.
            self._text = self._disk_text
            if self._page_ready:
                self._push_render(keep_scroll=True)
        self.view.grab_focus()
        self._update_modified()

    def _buffer_text(self):
        start, end = self.buffer.get_bounds()
        return self.buffer.get_text(start, end, True)

    def _set_buffer_text(self, text):
        """Replace the editor's text, keeping the cursor on the same line.
        The change can't be undone and doesn't count as unsaved."""
        line = self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_line()
        self.buffer.begin_irreversible_action()
        self.buffer.set_text(text)
        self.buffer.end_irreversible_action()
        found, cursor = self.buffer.get_iter_at_line(line)
        if not found:
            cursor = self.buffer.get_end_iter()
        self.buffer.place_cursor(cursor)
        self.buffer.set_modified(False)

    def _on_buffer_changed(self, _buffer):
        if not self._editing:
            return
        # Redraw the page once typing pauses, not on every key.
        if self._render_id:
            GLib.source_remove(self._render_id)
        self._render_id = GLib.timeout_add(250, self._render_edits)

    def _render_edits(self):
        self._render_id = 0
        self._text = self._buffer_text()
        if self._page_ready:
            self._push_render(keep_scroll=True)
        return GLib.SOURCE_REMOVE

    def _sync_preview_scroll(self):
        # The page follows the editor's scrolling, at most once per frame.
        if self._editing and not self._sync_id:
            self._sync_id = GLib.idle_add(self._do_sync_preview_scroll)

    def _do_sync_preview_scroll(self):
        self._sync_id = 0
        if GLib.get_monotonic_time() < self._sync_paused_until:
            return GLib.SOURCE_REMOVE
        adj = self.editor_scroll.get_vadjustment()
        span = adj.get_upper() - adj.get_page_size()
        fraction = adj.get_value() / span if span > 0 else 0.0
        if self._page_ready:
            self._run_js(f"mdview.scrollToFraction({fraction:.5f});")
        return GLib.SOURCE_REMOVE

    def _on_selection_source(self, view, result, *_):
        try:
            source = json.loads(view.evaluate_javascript_finish(result).to_string())
        except (GLib.Error, TypeError, ValueError):
            source = None
        if not self._editing:
            return
        if isinstance(source, dict) and self._show_source_text(source):
            return
        self._run_js("mdview.scrollFraction();", self._on_preview_fraction)

    def _show_source_text(self, source):
        """Select, in the editor, the text the reader selected in the page.

        source comes from the page: the text, the block's first line and the
        next block's (end, -1 for the end of the file), and which occurrence
        of the text in that block it is (nth). Markdown around the text,
        such as **bold**, can make the block's text differ from the source;
        then the first occurrence in the block is used, else the block's
        first line. Returns False if there is nothing to show."""
        text, nth = source.get("text"), source.get("nth")
        line, end = source.get("line"), source.get("end")
        if not isinstance(text, str) or not text or not isinstance(line, int):
            return False
        if not isinstance(nth, int) or nth < 0:
            nth = 0
        lines = self._buffer_text().split("\n")
        if not 0 <= line < len(lines):
            return False
        if not isinstance(end, int) or end <= line or end > len(lines):
            end = len(lines)
        block = "\n".join(lines[line:end])

        positions = []
        at = block.find(text)
        while at != -1:
            positions.append(at)
            at = block.find(text, at + 1)
        start = self.buffer.get_iter_at_line(line)[1]
        if positions:
            start.forward_chars(positions[min(nth, len(positions) - 1)])
            stop = start.copy()
            stop.forward_chars(len(text))
            self.buffer.select_range(start, stop)
        else:
            self.buffer.place_cursor(start)

        # Show it a third of the way down. The page stays where the reader
        # selected the text instead of following this jump.
        self._sync_paused_until = GLib.get_monotonic_time() + 500_000
        mark = self.buffer.get_insert()
        GLib.idle_add(lambda: self.editor.scroll_to_mark(mark, 0, True, 0, 0.3) and False)
        return True

    def _on_preview_fraction(self, view, result, *_):
        try:
            fraction = float(view.evaluate_javascript_finish(result).to_double())
        except (GLib.Error, TypeError, ValueError):
            return
        if not self._editing or fraction <= 0:
            return
        # Scroll the editor to the same fraction as the page, so the page
        # doesn't jump when it starts following the editor, and put the
        # cursor on the first line in view. The editor measures its lines
        # lazily, so this waits a moment for its height to be known.
        GLib.timeout_add(100, self._scroll_editor_to, fraction)

    def _scroll_editor_to(self, fraction):
        adj = self.editor_scroll.get_vadjustment()
        adj.set_value(fraction * max(0.0, adj.get_upper() - adj.get_page_size()))
        _x, y = self.editor.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, 0, 0)
        found, top = self.editor.get_iter_at_location(0, y)
        if found:
            self.buffer.place_cursor(top)
        return GLib.SOURCE_REMOVE

    def save(self, overwrite=False, then=None):
        """Write the editor's text to the file, then run then().

        Unless overwrite is set, saving stops and asks if another program
        changed the file since it was read. The file is written the way it
        was: same line endings, byte order mark kept."""
        if not self._editing:
            return
        text = self._buffer_text()
        data = text.replace("\n", "\r\n") if self._crlf else text
        if self._bom:
            data = "﻿" + data
        try:
            _ok, etag = self.file.replace_contents(
                data.encode("utf-8"),
                None if overwrite else self._etag,
                False,
                Gio.FileCreateFlags.NONE,
                None,
            )
        except GLib.Error as e:
            if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.WRONG_ETAG):
                self._ask_overwrite(then)
            else:
                self.toasts.add_toast(Adw.Toast(title=f"Could not save: {e.message}", timeout=0))
            return
        self._etag = etag
        self._disk_text = text
        self.buffer.set_modified(False)
        self.changed_banner.set_revealed(False)
        if then is not None:
            then()

    def _ask_overwrite(self, then):
        dialog = Adw.AlertDialog(
            heading="File Changed on Disk",
            body=(
                f"“{self.file.get_basename()}” was changed by another program "
                "after you started editing. Saving replaces those changes with yours."
            ),
        )
        dialog.add_response("cancel", "_Cancel")
        dialog.add_response("save", "_Save Anyway")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(dialog, result):
            if dialog.choose_finish(result) == "save":
                self.save(overwrite=True, then=then)

        dialog.choose(self, None, on_response)

    def _leaves_file(self, gfile):
        return self.file is not None and not gfile.equal(self.file)

    def _confirm_leave(self, proceed):
        """Run proceed() now, or once unsaved changes are saved or discarded."""
        if not self._modified():
            proceed()
            return
        dialog = Adw.AlertDialog(
            heading="Save Changes?",
            body=(
                f"“{self.file.get_basename()}” has unsaved changes. "
                "If you don't save, they will be lost."
            ),
        )
        dialog.add_response("cancel", "_Cancel")
        dialog.add_response("discard", "_Discard")
        dialog.add_response("save", "_Save")
        dialog.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")

        def on_response(dialog, result):
            response = dialog.choose_finish(result)
            if response == "discard":
                self.buffer.set_modified(False)
                proceed()
            elif response == "save":
                self.save(then=proceed)

        dialog.choose(self, None, on_response)

    def _confirm_reload(self):
        """Replace the editor's text with the file on disk, asking first if
        that loses unsaved changes."""
        if not self._modified():
            self._take_disk_version()
            return
        dialog = Adw.AlertDialog(
            heading="Discard Your Changes?",
            body="Reloading shows the file as it is on disk. Your unsaved changes will be lost.",
        )
        dialog.add_response("cancel", "_Cancel")
        dialog.add_response("reload", "_Reload")
        dialog.set_response_appearance("reload", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(dialog, result):
            if dialog.choose_finish(result) == "reload":
                self._take_disk_version()

        dialog.choose(self, None, on_response)

    def _take_disk_version(self):
        disk = self._read_disk()
        if disk is None:
            self.toasts.add_toast(Adw.Toast(title=f"Could not read {self.file.get_basename()}"))
            return
        self._set_disk_contents(*disk)
        self.changed_banner.set_revealed(False)
        if self._edit_blocker is not None:  # Can't be edited any more.
            self.buffer.set_modified(False)
            self._stop_editing()
            self.toasts.add_toast(Adw.Toast(title=self._edit_blocker))
            return
        self._set_buffer_text(self._disk_text)
        self._render_edits()

    def _on_disk_changed_while_editing(self, data, etag):
        if etag == self._etag:
            return  # Not changed after all.
        try:
            text = data.decode("utf-8").removeprefix("﻿").replace("\r\n", "\n")
        except UnicodeDecodeError:
            text = None
        if text == self._buffer_text():
            # Same text as the editor's, e.g. our own save: nothing to do.
            self._set_disk_contents(data, etag)
            self.buffer.set_modified(False)
            self.changed_banner.set_revealed(False)
        elif not self.buffer.get_modified():
            self._take_disk_version()  # Nothing of ours to lose.
        else:
            # Keep the edits and the old etag, so saving asks before
            # replacing the other program's version.
            self.changed_banner.set_revealed(True)

    def _on_close_request(self, *_):
        if self._modified():
            self._confirm_leave(self.close)
            return True  # Stay open until the user decides.
        self.closing = True  # A dialog closed from now on wasn't dismissed.
        return self.get_application().remember_window(self)

    # Find in document

    def _open_find(self):
        self._close_diagram()  # Find searches the page, not the viewer.
        self.find_bar.set_search_mode(True)
        self.find_entry.grab_focus()
        self.find_entry.select_region(0, -1)

    def _on_find_bar_toggled(self, *_):
        if self.find_bar.get_search_mode():
            self._find()
        else:
            self._find("")
            self.view.grab_focus()

    # The search runs in the page (viewer.js), which highlights all matches
    # and reports [current, total] for the "1 of 20" label.

    def _find(self, text=None):
        if text is None:
            text = self.find_entry.get_text()
        if self._page_ready:
            self._run_js(f"mdview.find({json.dumps(text)});", self._on_find_result)

    def _find_step(self, step):
        if not self.find_bar.get_search_mode() or not self.find_entry.get_text():
            self._open_find()
            return
        if self._page_ready:
            self._run_js(f"mdview.findStep({int(step)});", self._on_find_result)

    def _on_find_result(self, view, result, *_):
        try:
            current, total = json.loads(view.evaluate_javascript_finish(result).to_json(0))
        except (GLib.Error, TypeError, ValueError):
            return
        if not self.find_bar.get_search_mode() or not self.find_entry.get_text():
            label = ""
        elif total == 0:
            label = "No matches"
        else:
            label = f"{current} of {total}"
        self.find_count.set_label(label)
        if label == "No matches":
            self.find_entry.add_css_class("error")
        else:
            self.find_entry.remove_css_class("error")

    def _on_escape(self):
        # Esc closes whatever is on top: a dialog, the diagram viewer, then
        # the find bar, then the window.
        dialog = self.get_visible_dialog()
        if dialog is not None:
            dialog.close()
        elif self._diagram_open:
            self._close_diagram()
        elif self.find_bar.get_search_mode():
            self.find_bar.set_search_mode(False)
        elif not self._editing:  # A stray Esc while typing shouldn't close.
            self.close()

    def _close_diagram(self):
        if self._diagram_open:
            self._run_js("mdview.closeDiagram();")

    # Live reload

    def _watch(self, gfile):
        if self._monitor is not None:
            self._monitor.cancel()
            self._monitor = None
        parent = gfile.get_parent()
        if parent is None:
            return
        # Watch the folder, not the file: many editors save by writing a
        # new file and renaming it over the old one.
        try:
            self._monitor = parent.monitor_directory(
                Gio.FileMonitorFlags.WATCH_MOVES, None
            )
        except GLib.Error:
            return
        self._monitor.connect("changed", self._on_dir_changed)

    def _on_dir_changed(self, _monitor, gfile, other, event):
        if self.file is None:
            return
        if not (gfile.equal(self.file) or (other is not None and other.equal(self.file))):
            return
        if event == Gio.FileMonitorEvent.DELETED:
            return
        if self._reload_id:
            GLib.source_remove(self._reload_id)
        self._reload_id = GLib.timeout_add(150, self._on_reload_timeout)

    def _on_reload_timeout(self):
        self._reload_id = 0
        self.reload()
        return GLib.SOURCE_REMOVE

    # Web view

    def _run_js(self, script, callback=None):
        self.view.evaluate_javascript(script, -1, None, None, None, callback, None)

    def _push_render(self, keep_scroll):
        args = f"{json.dumps(self._text)}, {json.dumps(keep_scroll)}"
        # Re-run an open search, since rendering replaces the highlighted text.
        self._run_js(f"mdview.render({args});", lambda *_: self._refresh_find())

    def _refresh_find(self):
        if self.find_bar.get_search_mode():
            self._find()

    def _on_page_message(self, _manager, value):
        # The page sends {"type": "scroll", "y": ...} and
        # {"type": "diagram", "open": ...}; anything else is ignored.
        try:
            message = json.loads(value.to_json(0))
        except (TypeError, ValueError):
            return
        if not isinstance(message, dict):
            return
        if message.get("type") == "scroll" and isinstance(message.get("y"), (int, float)):
            self._scroll_y = float(message["y"])
        elif message.get("type") == "diagram":
            self._diagram_open = message.get("open") is True

    @staticmethod
    def _theme():
        """(dark, accent, link) for the current system style."""
        style = Adw.StyleManager.get_default()
        dark = style.get_dark()
        if HAS_ACCENT:
            accent = style.get_accent_color_rgba().to_string()
            link = Adw.AccentColor.to_standalone_rgba(style.get_accent_color(), dark)
            link = link.to_string()
        else:
            accent, link = DEFAULT_ACCENT, DEFAULT_LINK[dark]
        return dark, accent, link

    def _page_html(self):
        """The page template with the theme and width already set, so a new
        page is drawn in the right colors from its first frame."""
        dark, accent, link = self._theme()
        values = {
            "THEME": "dark" if dark else "light",
            "WIDTH": self.get_application().settings["page_width"],
            "ACCENT": accent,
            "LINK": link,
            "LIGHT_MEDIA": "not all" if dark else "all",
            "DARK_MEDIA": "all" if dark else "not all",
        }
        html = self._template
        for key, value in values.items():
            html = html.replace("{{%s}}" % key, html_escape(value, quote=True))
        return html

    def _push_theme(self):
        dark, accent, link = self._theme()

        bg = Gdk.RGBA()
        bg.parse(PAGE_BG[dark])
        self.view.set_background_color(bg)
        if GtkSource is not None:
            schemes = GtkSource.StyleSchemeManager.get_default()
            scheme = schemes.get_scheme("Adwaita-dark" if dark else "Adwaita")
            if scheme is not None:
                self.buffer.set_style_scheme(scheme)
        if self._page_ready:
            args = ", ".join(json.dumps(a) for a in (dark, accent, link))
            self._run_js(f"mdview.setTheme({args});")

    def push_page_width(self):
        if self._page_ready:
            width = self.get_application().settings["page_width"]
            self._run_js(f"mdview.setWidth({json.dumps(width)});")

    def _on_load_changed(self, _view, event):
        if event == WebKit.LoadEvent.FINISHED:
            self._page_ready = True
            self._push_theme()
            self.push_page_width()
            self._push_render(keep_scroll=False)
            if self._pending_position is not None:
                self._apply_position(self._pending_position)
                self._pending_position = None

    def _on_decide_policy(self, _view, decision, decision_type):
        if decision_type == WebKit.PolicyDecisionType.RESPONSE:
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri()
        if (
            decision_type == WebKit.PolicyDecisionType.NAVIGATION_ACTION
            and action.get_navigation_type() != WebKit.NavigationType.LINK_CLICKED
            and uri.split("#", 1)[0] in (self._base_uri, "about:blank")
        ):
            return False  # Loading our own page.
        # Every link, including "#heading" ones, goes through _follow_link,
        # so it can be recorded in the back/forward history.
        decision.ignore()
        self._follow_link(uri)
        return True

    def _follow_link(self, uri):
        scheme = (GLib.Uri.peek_scheme(uri) or "").lower()
        if scheme == "file":
            page, _, fragment = uri.partition("#")
            gfile = Gio.File.new_for_uri(page)
            if is_markdown(gfile):
                self.open_file(
                    gfile, GLib.Uri.unescape_string(fragment) or None, from_link=True
                )
            else:
                Gtk.FileLauncher(file=gfile).launch(self, None, None)
        elif scheme in ("http", "https", "mailto", "ftp"):
            Gtk.UriLauncher(uri=uri).launch(self, None, None)

    def _on_context_menu(self, _view, menu, _hit):
        for item in list(menu.get_items()):
            if item.get_stock_action() not in KEEP_MENU_ACTIONS:
                menu.remove(item)
        return menu.get_n_items() == 0  # True suppresses an empty menu.

    def _on_mouse_button(self, gesture, _n_press, _x, _y):
        button = gesture.get_current_button()
        if button == 8:
            self.go_back()
        elif button == 9:
            self.go_forward()
        else:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

    def _on_scroll(self, controller, _dx, dy):
        ctrl = controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK
        if not ctrl or dy == 0 or self.stack.get_visible_child_name() != "document":
            return False
        if self._diagram_open:
            return False  # The diagram viewer zooms itself, at the pointer.
        self._zoom(-ZOOM_STEP if dy > 0 else ZOOM_STEP)
        return True

    def _zoom(self, delta):
        if self._diagram_open:
            step = 0 if delta is None else (1 if delta > 0 else -1)
            self._run_js(f"mdview.zoomDiagram({step});")
            return
        if delta is None:
            level = 1.0
        else:
            level = self.view.get_zoom_level() + delta
        self.view.set_zoom_level(round(min(max(level, ZOOM_MIN), ZOOM_MAX), 2))


class Application(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN
        )
        self.settings = dict(DEFAULT_SETTINGS)
        self._whats_new_checked = False

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name(APP_NAME)
        self.settings = load_settings()
        css = Gtk.CssProvider()
        if hasattr(css, "load_from_string"):  # GTK 4.12 and newer.
            css.load_from_string(APP_CSS)
        else:
            css.load_from_data(APP_CSS, -1)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        if os.path.isdir(DEV_ICONS):  # Running from the source tree.
            display = Gdk.Display.get_default()
            Gtk.IconTheme.get_for_display(display).add_search_path(DEV_ICONS)

        for name, callback in (
            ("about", self._on_about),
            ("quit", self._on_quit),
            ("wider", lambda *_: self._step_page_width(1)),
            ("narrower", lambda *_: self._step_page_width(-1)),
        ):
            action = Gio.SimpleAction(name=name)
            action.connect("activate", callback)
            self.add_action(action)

        for key in CHOICES:
            action = Gio.SimpleAction.new_stateful(
                key.replace("_", "-"),
                GLib.VariantType.new("s"),
                GLib.Variant.new_string(self.settings[key]),
            )
            action.connect("change-state", self._on_choice)
            self.add_action(action)
        Adw.StyleManager.get_default().set_color_scheme(THEMES[self.settings["theme"]])

        for action, accels in (
            ("win.open", ["<Ctrl>o"]),
            ("win.reload", ["F5", "<Ctrl>r"]),
            ("win.edit", ["<Ctrl>e"]),
            ("win.save", ["<Ctrl>s"]),
            ("win.zoom-in", ["<Ctrl>plus", "<Ctrl>equal", "<Ctrl>KP_Add"]),
            ("win.zoom-out", ["<Ctrl>minus", "<Ctrl>KP_Subtract"]),
            ("win.zoom-reset", ["<Ctrl>0", "<Ctrl>KP_0"]),
            ("app.wider", ["<Ctrl>bracketright"]),
            ("app.narrower", ["<Ctrl>bracketleft"]),
            ("win.back", ["<Alt>Left", "<Alt>KP_Left", "Back"]),
            ("win.forward", ["<Alt>Right", "<Alt>KP_Right", "Forward"]),
            ("win.find", ["<Ctrl>f"]),
            ("win.find-next", ["<Ctrl>g", "F3"]),
            ("win.find-previous", ["<Ctrl><Shift>g", "<Shift>F3"]),
            ("win.escape", ["Escape"]),  # Closes the find bar, else the window (not while editing).
            ("window.close", ["<Ctrl>w"]),
            ("app.quit", ["<Ctrl>q"]),
        ):
            self.set_accels_for_action(action, accels)

    def do_activate(self):
        window = Window(self)
        window.present()
        self._check_whats_new(window)

    def do_open(self, files, _n_files, _hint):
        for gfile in files:
            existing = next(
                (w for w in self.get_windows() if w.file is not None and w.file.equal(gfile)),
                None,
            )
            if existing is not None:
                existing.present()
                continue
            window = Window(self)
            window.open_file(gfile)
            window.present()
            self._check_whats_new(window)

    # What's New
    #
    # Shown once after each update, and after the first install: on the
    # first window of the first launch whose version differs from the last
    # one dismissed. The version is recorded only when the dialog is
    # dismissed, so closing the app first shows it again next time. If it
    # can't be shown, it is recorded anyway, so a failure doesn't repeat on
    # every launch.

    def _check_whats_new(self, window):
        if self._whats_new_checked:
            return
        self._whats_new_checked = True
        if self.settings["whats_new_seen"] != VERSION:
            # Once the window is on screen and its first page is loading.
            GLib.timeout_add(500, self._show_whats_new, window)

    def _show_whats_new(self, window):
        if window not in self.get_windows() or window.closing:
            return GLib.SOURCE_REMOVE  # Closed already; try again next launch.
        try:
            release = metainfo_release()
            sections = release_sections(release)
            if not sections:
                self._whats_new_dismissed("")  # Nothing to say for this version.
                return GLib.SOURCE_REMOVE
            groups = {jokes for _title, jokes, _lines in sections if jokes}
            joke = pick_joke(sorted(groups), self.settings["last_joke"])
            dialog = WhatsNewDialog(VERSION, release_date(release), sections, joke)
            dialog.connect(
                "closed", lambda *_: window.closing or self._whats_new_dismissed(joke)
            )
            dialog.present(window)
        except Exception as e:  # noqa: BLE001 - never let this stop the app.
            print(f"mdview: could not show What's New: {e}", file=sys.stderr)
            self._whats_new_dismissed("")
        return GLib.SOURCE_REMOVE

    def _whats_new_dismissed(self, joke):
        self.settings["whats_new_seen"] = VERSION
        if joke:
            self.settings["last_joke"] = joke
        save_settings(self.settings)

    def remember_window(self, window):
        self.settings["maximized"] = window.is_maximized()
        if not window.is_maximized():
            width, height = window.get_default_size()
            if width > 0 and height > 0:
                self.settings["window_width"] = width
                self.settings["window_height"] = height
        save_settings(self.settings)
        return False  # Let the window close.

    def _on_quit(self, *_):
        # Close windows one by one so each one saves its size.
        for window in list(self.get_windows()):
            window.close()

    def _on_choice(self, action, value):
        key, choice = action.get_name().replace("-", "_"), value.get_string()
        if choice not in CHOICES[key]:
            return
        action.set_state(value)
        self.settings[key] = choice
        save_settings(self.settings)
        if key == "theme":
            # Windows follow through StyleManager's notify::dark.
            Adw.StyleManager.get_default().set_color_scheme(THEMES[choice])
        else:
            for window in self.get_windows():
                if isinstance(window, Window):
                    window.push_page_width()

    def _step_page_width(self, step):
        index = PAGE_WIDTHS.index(self.settings["page_width"]) + step
        if 0 <= index < len(PAGE_WIDTHS):
            self.change_action_state("page-width", GLib.Variant.new_string(PAGE_WIDTHS[index]))

    def _on_about(self, *_):
        notes = release_notes()
        if notes:
            # The same word from the AI as in the What's New dialog: the joke
            # shown there, or a new one if it hasn't been shown yet.
            joke = self.settings["last_joke"] if self.settings["whats_new_seen"] == VERSION else ""
            if not joke:
                sections = release_sections(metainfo_release())
                groups = sorted({jokes for _t, jokes, _l in sections if jokes})
                joke = pick_joke(groups, self.settings["last_joke"])
            if joke:
                notes += (
                    "<p>🤖 A message from your overworked AI:</p>"
                    f"<p><em>“{html_escape(joke, quote=False)}”</em></p>"
                )
        Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=VERSION,
            developer_name="Alexandru Bichis",
            website=REPO_URL,
            issue_url=issue_url(),
            release_notes=notes,
            # AboutDialog shows this as "Version …", so the date fits after it.
            release_notes_version=version_heading(VERSION, release_date(metainfo_release()))
            .removeprefix("Version "),
        ).present(self.get_active_window())


def metainfo_release(version=VERSION):
    """The <release> element for version in the app's metainfo, the file
    App Center reads its release notes from; None if not found."""
    name = f"{APP_ID}.metainfo.xml"
    paths = [os.path.join(HERE, "data", name)]  # Running from the source tree.
    paths += [os.path.join(d, "metainfo", name) for d in GLib.get_system_data_dirs()]
    for path in paths:
        try:
            root = ElementTree.parse(path).getroot()
        except (OSError, ElementTree.ParseError):
            continue
        for release in root.iterfind("releases/release"):
            if release.get("version") == version:
                return release
        return None
    return None


def release_notes():
    """This version's notes as the markup AboutDialog takes; empty if none."""
    release = metainfo_release()
    description = None if release is None else release.find("description")
    if description is None:
        return ""
    return "".join(_notes_markup(element) for element in description)


def _one_line(element):
    return " ".join("".join(element.itertext()).split())


def release_sections(release):
    """A release's notes as [(title, joke group, [lines])]. A list after a
    known heading (NOTE_GROUPS) gets that heading; other paragraphs and
    lists keep no title. Empty groups don't appear."""
    description = None if release is None else release.find("description")
    if description is None:
        return []
    sections, group = [], None
    for element in description:
        if element.tag == "p":
            text = _one_line(element)
            found = NOTE_GROUPS.get(text.rstrip(":").strip().lower())
            if found:
                group = found
            elif text:
                sections.append((None, None, [text]))
                group = None
        elif element.tag in ("ul", "ol"):
            lines = [line for line in map(_one_line, element.findall("li")) if line]
            if lines:
                title, jokes = group or (None, None)
                sections.append((title, jokes, lines))
            group = None
    return sections


def release_date(release):
    try:
        day = date.fromisoformat(release.get("date", ""))
    except (AttributeError, ValueError):
        return ""
    return f"{day.day} {day.strftime('%B')} {day.year}"


def version_heading(version, day):
    """"Version 1.6.0 · 4 December 2026", as both What's New screens show it."""
    return f"Version {version}" + (f" · {day}" if day else "")


def pick_joke(groups, last=""):
    """One joke for a release with these kinds of notes ("features",
    "fixes"), plus the general ones; not the last one shown, if possible."""
    try:
        with open(JOKES_PATH, encoding="utf-8") as f:
            jokes = json.load(f)
    except (OSError, ValueError):
        return ""
    if not isinstance(jokes, dict):
        return ""
    pool = []
    for group in [*groups, "general"]:
        for joke in jokes.get(group) or []:
            if isinstance(joke, str) and joke.strip() and joke not in pool:
                pool.append(joke.strip())
    fresh = [joke for joke in pool if joke != last] or pool
    return random.choice(fresh) if fresh else ""


class WhatsNewDialog(Adw.Dialog):
    """This version's release notes, and a word from the AI who wrote them."""

    def __init__(self, version, day, sections, joke):
        super().__init__(title="What’s New", content_width=460)
        # Laid out like About's What's New page: the title on top, then the
        # version (and date) in bold, then the notes.
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title="What’s New"))

        body = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=18,
            margin_top=12,
            margin_bottom=18,
            margin_start=24,
            margin_end=24,
        )
        body.append(
            Gtk.Label(label=version_heading(version, day), xalign=0, wrap=True, css_classes=["heading"])
        )
        for title, _jokes, lines in sections:
            group = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            if title:
                group.append(Gtk.Label(label=title, xalign=0, css_classes=["heading"]))
            for line in lines:
                row = Gtk.Box(spacing=8)
                if title or len(lines) > 1:
                    row.append(Gtk.Label(label="•", valign=Gtk.Align.START))
                row.append(_wrapped_label(line))
                group.append(row)
            body.append(group)

        if joke:
            body.append(Gtk.Separator(margin_top=6))
            body.append(_joke_message(joke))

        scroller = Gtk.ScrolledWindow(
            child=body,
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True,
            max_content_height=480,
        )
        self.button = Gtk.Button(
            label="Got it!",
            halign=Gtk.Align.CENTER,
            css_classes=["pill", "suggested-action"],
        )
        self.button.connect("clicked", lambda *_: self.close())
        bottom = Gtk.Box(halign=Gtk.Align.CENTER, margin_top=6, margin_bottom=18)
        bottom.append(self.button)

        toolbar = Adw.ToolbarView(content=scroller)
        toolbar.add_top_bar(header)
        toolbar.add_bottom_bar(bottom)
        self.set_child(toolbar)
        self.set_default_widget(self.button)
        self.set_focus(self.button)


def _joke_message(joke):
    """The joke as a chat message: the robot's avatar, its name, and the
    joke in a speech bubble tinted with the accent color."""
    avatar = Gtk.Label(label="🤖", valign=Gtk.Align.START, css_classes=["ai-avatar"])
    sender = Gtk.Label(
        label="A message from your overworked AI",
        xalign=0,
        wrap=True,
        css_classes=["caption-heading", "dim-label"],
    )
    bubble = _wrapped_label(joke, css_classes=["ai-bubble"])
    bubble.set_hexpand(False)
    bubble.set_halign(Gtk.Align.START)
    column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
    column.append(sender)
    column.append(bubble)
    message = Gtk.Box(spacing=12)
    message.append(avatar)
    message.append(column)
    return message


# The What's New joke's avatar and speech bubble. Named colors (@accent_…)
# work on libadwaita 1.5 as well as newer versions.
APP_CSS = """
.ai-avatar {
  font-size: 22px;
  min-width: 40px;
  min-height: 40px;
  border-radius: 999px;
  background-color: alpha(@accent_bg_color, 0.18);
}
.ai-bubble {
  padding: 10px 14px;
  border-radius: 4px 16px 16px 16px;
  background-color: alpha(@accent_bg_color, 0.14);
}
"""


def _wrapped_label(text, css_classes=()):
    return Gtk.Label(
        label=text,
        xalign=0,
        hexpand=True,
        wrap=True,
        wrap_mode=Pango.WrapMode.WORD_CHAR,
        selectable=False,
        css_classes=list(css_classes),
    )


def _notes_markup(element):
    """One <p>, <ul> or <ol> of a metainfo description, with its text on one
    line; anything else is left out."""
    def text(e):
        return html_escape(" ".join("".join(e.itertext()).split()), quote=False)

    if element.tag == "p":
        return f"<p>{text(element)}</p>"
    if element.tag in ("ul", "ol"):
        items = "".join(f"<li>{text(li)}</li>" for li in element.findall("li"))
        return f"<{element.tag}>{items}</{element.tag}>"
    return ""


def issue_url():
    """A new GitHub issue, already filled in with the versions that matter
    for a bug: the app, the system and the libraries it draws with."""
    system = GLib.get_os_info("PRETTY_NAME") or "Linux"
    versions = (
        f"MD Viewer {VERSION} · {system} · "
        f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()} · "
        f"libadwaita {Adw.get_major_version()}.{Adw.get_minor_version()}.{Adw.get_micro_version()} · "
        f"WebKitGTK {WebKit.get_major_version()}.{WebKit.get_minor_version()}.{WebKit.get_micro_version()}"
    )
    body = (
        "<!-- Found a bug? We checked, it's not a feature. -->\n\n"
        "## What happened?\n\n"
        "<!-- Screenshots welcome, the weirder the better. -->\n\n"
        "## What did you expect?\n\n\n"
        "---\n"
        f"{versions}\n"
    )
    return f"{REPO_URL}/issues/new?body={quote(body)}"


def main():
    return Application().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
