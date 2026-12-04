# MD Viewer

A simple Markdown viewer for GNOME. Open a `.md` file and read it in a clean
window, and fix a typo when you spot one. No browser needed.

- Follows the system light/dark style and accent color, like other GNOME apps,
  or a fixed Light or Dark style chosen in the menu
- Adjustable page width (Narrow, Normal, Wide, Full Width); tables and
  diagrams that don't fit scroll sideways
- Tables, task lists, syntax-highlighted code and Mermaid diagrams, with a
  full-size zoomable view for each diagram
- Reloads automatically when the file is saved, keeping your place
- Links open in your browser; links to other `.md` files open in the viewer,
  with back and forward like a browser
- Quick edits: <kbd>Ctrl</kbd>+<kbd>E</kbd> shows the Markdown next to the
  page, which updates as you type, on the word you selected;
  <kbd>Ctrl</kbd>+<kbd>S</kbd> saves. Unsaved
  changes are never lost without asking, even if another program changes the
  file meanwhile
- Find text in the document with <kbd>Ctrl</kbd>+<kbd>F</kbd>
- Open files with <kbd>Ctrl</kbd>+<kbd>O</kbd> or by dropping them on the window

## Install

Download `mdview_<version>_all.deb` from the
[Releases](https://github.com/alexandrubichis/md-viewer/releases) page and
double-click it, or run:

```sh
sudo apt install ./mdview_1.6.0_all.deb
```

apt installs the dependencies (GTK 4, libadwaita, WebKitGTK 6, and GtkSourceView 5
for Markdown highlighting in the editor) automatically.
Requires Ubuntu 24.04 or newer.

Then open a Markdown file with **Open With → MD Viewer**, or from a terminal:

```sh
mdview README.md
```

## Keyboard shortcuts

| Shortcut                    | Action        |
|-----------------------------|---------------|
| <kbd>Ctrl</kbd>+<kbd>O</kbd> | Open file    |
| <kbd>F5</kbd> / <kbd>Ctrl</kbd>+<kbd>R</kbd> | Reload |
| <kbd>Ctrl</kbd>+<kbd>+</kbd> / <kbd>-</kbd> / <kbd>0</kbd> | Zoom in / out / reset |
| <kbd>Ctrl</kbd>+mouse wheel | Zoom in / out |
| <kbd>Ctrl</kbd>+<kbd>]</kbd> / <kbd>Ctrl</kbd>+<kbd>[</kbd> | Wider / narrower page |
| <kbd>Alt</kbd>+<kbd>←</kbd> / <kbd>Alt</kbd>+<kbd>→</kbd>, mouse side buttons | Back / forward |
| <kbd>Ctrl</kbd>+<kbd>E</kbd> | Edit / stop editing |
| <kbd>Ctrl</kbd>+<kbd>S</kbd> | Save (while editing) |
| <kbd>Ctrl</kbd>+<kbd>F</kbd> | Find in document |
| <kbd>Enter</kbd> / <kbd>Shift</kbd>+<kbd>Enter</kbd>, <kbd>Ctrl</kbd>+<kbd>G</kbd> / <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>G</kbd> | Next / previous match |
| <kbd>Esc</kbd> | Close the find bar, or the window (not while editing) |
| <kbd>Ctrl</kbd>+<kbd>W</kbd> | Close window |
| <kbd>Ctrl</kbd>+<kbd>Q</kbd> | Quit         |

## Development

Install the runtime dependencies, then run the app straight from the source tree:

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-webkit-6.0 gir1.2-gtksource-5
./mdview.py samples/test.md
```

Use the system Python (`/usr/bin/python3`). Conda or other Python installs
can't load the system GTK libraries.

Build the `.deb` package (needs only `dpkg-deb`):

```sh
./build-deb.sh    # writes dist/mdview_<version>_all.deb
```

Save screenshots of a rendered file, for checking changes:

```sh
tools/snapshot.py samples/test.md /tmp/shot dark   # or light
```

### Releasing a new version

1. **Version:** set `VERSION` in `mdview.py` (the package and About read it
   from there). New features: raise the middle number (1.6.0 → 1.7.0); only
   fixes: the last one (1.6.0 → 1.6.1).
2. **`CHANGELOG.md`:** add a section at the top (Added / Changed / Fixed) and
   a compare link at the bottom. This is the detailed history.
3. **Release notes in
   `data/io.github.alexandrubichis.MdView.metainfo.xml`:** add a `<release>`
   at the top of `<releases>`, with the version and date. Write for users, in
   short lines, grouped under these headings, leaving out groups with nothing
   in them:

   ```xml
   <release version="1.7.0" date="2027-01-15">
     <description>
       <p>New features</p>
       <ul><li>…</li></ul>
       <p>Improvements</p>
       <ul><li>…</li></ul>
       <p>Bug fixes</p>
       <ul><li>…</li></ul>
     </description>
   </release>
   ```

   These notes are shown in App Center, in **About → What's New**, and in the
   **What's New** dialog that opens once after an update. The dialog adds a
   joke from `data/ai-jokes.json` that suits the notes (`features` for New
   features and Improvements, `fixes` for Bug fixes, plus `general`); add new
   jokes there.
4. **README:** update the version in the install command, and the feature
   list or shortcuts if they changed.
5. **Build and check:** `./build-deb.sh`, then
   `xmllint --noout data/*.metainfo.xml`. Install the package, start the app
   once, and check that What's New opens with the new notes. A rebuild with
   the same version number needs `sudo apt install --reinstall ./dist/…deb`;
   without `--reinstall`, apt keeps the copy already installed.

## Found a bug?

We checked, it's not a feature. Open **About → Report an Issue** in the app:
it starts a [GitHub issue](https://github.com/alexandrubichis/md-viewer/issues/new)
with your Ubuntu and library versions already filled in. Screenshots welcome,
the weirder the better.

## Credits

Markdown rendering uses [marked](https://github.com/markedjs/marked),
[DOMPurify](https://github.com/cure53/DOMPurify),
[highlight.js](https://highlightjs.org/) and
[Mermaid](https://mermaid.js.org/), included in `assets/vendor/`.
