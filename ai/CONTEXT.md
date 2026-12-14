# Recipe Book — Context for AI

Read this first if you're an AI helping with this folder.

## What this is
K's personal recipe collection. Recipes are plain markdown files.
`app.py` is a small local web app (Python standard library only) that reads and writes these files.
The markdown files are the source of truth; `index.html` is a disposable read-only export.

## Layout
```
recipebook/
  recipes/          one .md file per recipe
    _template.md    copy this for new recipes (files starting with _ are skipped by the build)
  ai/CONTEXT.md     this file
  app.py            local app: `python3 app.py` (edit) or `python3 app.py --build` (read-only index.html)
  index.html        generated read-only export — never edit by hand
  recipes/.deleted/ recipes deleted in the app (recoverable)
  README.md         short human instructions
```

## Recipe file format (keep consistent)
- File name: lowercase, hyphens, e.g. `bacon-jalapeno-chicken-salad.md`
- YAML-style header between `---` lines. Supported fields:
  - `title:` display name (descriptive, e.g. "Bacon Jalapeño Chicken Salad")
  - `categories: [Salads & Sandwiches]` — K's own categories (Title Case, can list several). Drives the category filter and list grouping; not shown on the recipe page.
  - `servings:`, `time:`, `made:` (YYYY-MM-DD), any other `key: value` shows as metadata
- Body sections, in this order: `## Ingredients` (optional `###` subgroups), `## Steps` (numbered), `## Notes`
- Supported markdown: `#`–`######` headings, `-` lists, `1.` lists, paragraphs, **bold**, *italic*, `code`.
  The build script uses a tiny custom parser — avoid tables, links, images, nested lists.

## How K likes things
- Names: descriptive only, no cute names.
- Put "next time" tweaks in `## Notes`, and update the ingredient amounts when a tweak is confirmed.
- No filler or explanatory copy in recipes (e.g. "X is what makes it taste like Y"). Notes only hold K's own facts: tweaks, substitutions, variations. If prose seems useful, ask K to write it.
- Doesn't like grapes in salads.
- Keep code simple: inputs at the top, minimal helper functions, no extra dependencies.
- K runs code themselves.

## Changing the reader
All app logic is in `app.py`: settings at the top, then parsing/writing, the HTTP handler (/api/save, /api/delete), then one HTML/CSS/JS template string.
Any new reader (Obsidian, web app, etc.) should read `recipes/*.md` as-is and not require changing the files.

## App features (app.py)
- Search (title + full text), category filter, sort (A–Z, Z–A, recently edited). List is grouped by category.
- Category filter and sort are remembered in the browser (localStorage), per device.
- Edit mode (Edit button on a recipe, "+ New" in sidebar): title, category checkboxes + new categories, details (key: value lines), markdown body. Save rewrites the .md file in the standard format. Delete moves the file to recipes/.deleted/.
- HOST setting: 127.0.0.1 by default (this Mac only). 0.0.0.0 exposes it to the local network with no password — home wifi only.
- Phone layout: list screen → tap → recipe screen with "‹ All recipes" back button.
- Tap ingredients/steps to cross them off.
- Serif headings (Iowan Old Style/Palatino/Georgia), system sans body. No external fonts or network needed.
