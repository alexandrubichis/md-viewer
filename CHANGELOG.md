# Changelog

All notable changes to MD Viewer are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [1.6.0] - 2026-12-04

### Added
- Edit mode for quick fixes (<kbd>Ctrl</kbd>+<kbd>E</kbd> or the pencil
  button): the Markdown source next to the page, or above it in a narrow
  window, and the page updates as you type. <kbd>Ctrl</kbd>+<kbd>S</kbd> or
  **Save** writes the file; a dot in the title marks unsaved changes.
- Select a word in the page before <kbd>Ctrl</kbd>+<kbd>E</kbd> and the
  editor opens with that word selected in the Markdown; otherwise it opens
  where you were reading.
- What's New opens once after each update (and after the first install),
  with the release notes grouped as Features, Improvements and Bug Fixes,
  and a word from the overworked AI who wrote them. It shows again on the
  next launch until it's dismissed. The notes come from the metainfo file,
  the jokes from `data/ai-jokes.json`.
- Saving keeps the file as it was: line endings, byte order mark and
  permissions. The file is replaced in one step, so a failed save can't
  leave it half written.
- Unsaved changes are never dropped without asking: closing the window,
  quitting, following a link, going back or forward, opening another file,
  reloading and leaving edit mode offer Save, Discard or Cancel.
- If another program changes the file while you edit, the editor takes the
  new version when you have no unsaved changes. Otherwise your text is kept,
  a banner offers to reload, and saving asks before replacing the other
  program's version.
- Markdown highlighting in the editor when GtkSourceView 5 is installed
  (recommended by the package).
- Read-only files and files that aren't UTF-8 open as before; the edit button
  is disabled and says why.

### Changed
- <kbd>Esc</kbd> no longer closes the window while editing.

## [1.5.0] - 2026-12-04

### Added
- **Report an Issue** in About opens a new GitHub issue, already filled in
  with the app, Ubuntu, GTK, libadwaita and WebKitGTK versions.
- A link to the project on GitHub in About.
- **What's New** in About shows the changes in the installed version, from
  the same release notes App Center shows.

### Changed
- The main menu item is now just "About".

## [1.4.2] - 2026-12-04

### Fixed
- Dragging selected text, a link or an image no longer shows a large ghost
  copy of it over the page. Text can still be selected and copied.

## [1.4.1] - 2026-11-24

### Fixed
- No white flash when following a link in dark style: a new page is drawn in
  the right colors and width from its first frame.

## [1.4.0] - 2026-11-11

### Added
- Mermaid diagrams (```` ```mermaid ```` blocks): flowcharts, sequence
  diagrams, Gantt charts and the other Mermaid types. They follow the light or
  dark style, are redrawn when it changes, and work offline. The diagram
  library is loaded only for documents that contain diagrams.
- Full-size diagram viewer: the expand button on a diagram (or a
  double-click) shows it alone in the window, with zoom in / out / actual size
  / fit, dragging to move around and <kbd>Ctrl</kbd> + mouse wheel to zoom at
  the pointer. Back, <kbd>Esc</kbd> or <kbd>Alt</kbd>+<kbd>←</kbd> return to
  the document.
- A diagram with a syntax error is shown as code, with the error below it.

### Changed
- Tables and diagrams keep the width chosen in Page Width and scroll sideways
  when they don't fit, instead of growing wider than the text. A diagram is
  shrunk to at most 75% before it scrolls, so its text stays readable.

## [1.3.0] - 2026-11-06

### Added
- Back and forward through followed links, returning to the same scroll
  position: header bar buttons, <kbd>Alt</kbd>+<kbd>←</kbd> /
  <kbd>Alt</kbd>+<kbd>→</kbd>, or the mouse side buttons. Links to headings
  in the same document are part of the history too. The buttons appear only
  after a link has been followed; opening a file from the Open dialog, by
  drag and drop or from Files starts a fresh history.
- Find in document (<kbd>Ctrl</kbd>+<kbd>F</kbd>): all matches are
  highlighted, the current one in the accent color, with a "1 of 20" position.
  <kbd>Enter</kbd> / <kbd>Shift</kbd>+<kbd>Enter</kbd> or
  <kbd>Ctrl</kbd>+<kbd>G</kbd> / <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>G</kbd>
  go to the next / previous match.

### Changed
- <kbd>Esc</kbd> closes the find bar first, then the window.
- A link to a missing file shows a notification instead of replacing the
  current document with an error page.

## [1.2.1] - 2026-10-22

### Fixed
- Works on Ubuntu 24.04 (libadwaita 1.5). The system accent color is used on
  libadwaita 1.6 and newer; older versions use the standard Adwaita blue.

## [1.2.0] - 2026-10-22

### Added
- Page width setting in the main menu: Narrow, Normal, Wide or Full Width.
  <kbd>Ctrl</kbd>+<kbd>]</kbd> makes the page wider, <kbd>Ctrl</kbd>+<kbd>[</kbd>
  narrower.
- Style setting in the main menu: Follow System, Light or Dark.
- Tables and code blocks that don't fit the text column grow wider (centered,
  up to 1100px) instead of scrolling sideways.
- Settings and the window size are remembered between sessions
  (`~/.config/mdview/settings.json`).

### Changed
- The default text column is slightly wider (760px instead of 720px).

## [1.1.0] - 2026-10-22

### Added
- Zoom in and out with <kbd>Ctrl</kbd> + mouse wheel (or touchpad scroll).

## [1.0.0] - 2026-10-22

### Added
- Markdown viewer window built with GTK 4, libadwaita and WebKitGTK 6.
- Follows the system light/dark style and accent color.
- Tables, task lists, strikethrough and syntax-highlighted code blocks.
- Live reload when the file is saved, keeping the scroll position.
- Open files from the command line, with <kbd>Ctrl</kbd>+<kbd>O</kbd>, by
  drag-and-drop, or with **Open With** in Files.
- Links open in the default browser; links to `.md` files open in the viewer.
- Zoom with <kbd>Ctrl</kbd>+<kbd>+</kbd> / <kbd>-</kbd> / <kbd>0</kbd>.
- Raw HTML in documents is sanitized; scripts don't run.
- `.deb` package with app icon, menu entry and App Center metadata.

[1.6.0]: https://github.com/alexandrubichis/md-viewer/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/alexandrubichis/md-viewer/compare/v1.4.2...v1.5.0
[1.4.2]: https://github.com/alexandrubichis/md-viewer/compare/v1.4.1...v1.4.2
[1.4.1]: https://github.com/alexandrubichis/md-viewer/compare/v1.4.0...v1.4.1
[1.4.0]: https://github.com/alexandrubichis/md-viewer/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/alexandrubichis/md-viewer/compare/v1.2.1...v1.3.0
[1.2.1]: https://github.com/alexandrubichis/md-viewer/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/alexandrubichis/md-viewer/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/alexandrubichis/md-viewer/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/alexandrubichis/md-viewer/releases/tag/v1.0.0
