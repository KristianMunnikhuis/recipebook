"""Recipe Book.
   python3 app.py           -> run the editable app at http://localhost:8000
   python3 app.py --build   -> write a read-only index.html (for phone / offline)
"""
import html
import json
import re
import shutil
import sys
import unicodedata
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ---------------- settings ----------------
ROOT = Path(__file__).parent
RECIPE_DIR = ROOT / "recipes"
IMAGE_DIR = ROOT / "images"               # local photos, used as  image: images/name.jpg
DELETED_DIR = RECIPE_DIR / ".deleted"     # "deleted" recipes are moved here, not erased
OUTPUT = ROOT / "index.html"              # read-only export (--build)
HOST = "127.0.0.1"                        # "0.0.0.0" = reachable from phone on same wifi (home network only — no password)
PORT = 8000
PAGE_TITLE = "Recipe Book"
FONT_SIZE = "20px"
ACCENT = "#9a3b26"
HIDE_FIELDS = ["tags", "image", "image credit", "image source"]                    # header fields not shown on the recipe page
NO_CATEGORY = "Uncategorized"
NEW_DETAILS = "servings: \ntime: "
NEW_BODY = "## Ingredients\n- \n\n## Steps\n1. \n\n## Notes\n- "
API_URL = "https://recipe-book.kmunnik.workers.dev"   # website edits are saved through this (empty = website is read-only)
# ------------------------------------------


def inline(s):
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    return s


def md_to_html(text):
    out, list_type = [], None
    for line in text.splitlines():
        s = line.strip()
        m_ul = re.match(r"^[-*]\s+(.*)", s)
        m_ol = re.match(r"^\d+\.\s+(.*)", s)
        new_type = "ul" if m_ul else ("ol" if m_ol else None)
        if list_type and new_type != list_type:
            out.append(f"</{list_type}>")
            list_type = None
        if new_type:
            if not list_type:
                out.append(f"<{new_type}>")
                list_type = new_type
            out.append(f"<li>{inline((m_ul or m_ol).group(1))}</li>")
        elif s.startswith("#"):
            level = min(len(s) - len(s.lstrip("#")), 6)
            out.append(f"<h{level}>{inline(s.lstrip('#').strip())}</h{level}>")
        elif s:
            out.append(f"<p>{inline(s)}</p>")
    if list_type:
        out.append(f"</{list_type}>")
    return "\n".join(out)


def load_all():
    recipes = []
    for path in sorted(RECIPE_DIR.glob("*.md")):
        if path.name.startswith("_"):
            continue
        text = path.read_text(encoding="utf-8")
        title, cats, details, body = path.stem.replace("-", " ").title(), [], [], text
        if text.startswith("---"):
            _, header, body = text.split("---", 2)
            for line in header.strip().splitlines():
                key, _, val = line.partition(":")
                key, val = key.strip(), val.strip()
                if key == "title":
                    title = val
                elif key == "categories":
                    cats = [c.strip() for c in val.strip("[]").split(",") if c.strip()]
                elif line.strip():
                    details.append(line.strip())
        body = body.strip()

        meta, img = [], {}
        for line in details:
            k, _, v = line.partition(":")
            if k.strip() in ("image", "image credit", "image source"):
                img[k.strip()] = v.strip()
        for line in details:
            k, _, v = line.partition(":")
            if k.strip() not in HIDE_FIELDS and v.strip():
                meta.append([k.strip(), v.strip().strip("[]")])

        recipes.append({
            "slug": path.stem,
            "title": title,
            "cats": cats or [NO_CATEGORY],
            "rawCats": cats,
            "details": "\n".join(details),
            "body": body,
            "meta": meta,
            "image": img.get("image", ""),
            "imageCredit": img.get("image credit", ""),
            "imageSource": img.get("image source", ""),
            "html": md_to_html(body),
            "search": (title + " " + " ".join(cats) + " " + body).lower(),
            "edited": path.stat().st_mtime,
        })
    return recipes


def write_recipe(slug, title, cats, details, body):
    lines = ["---", f"title: {title}"]
    if cats:
        lines.append(f"categories: [{', '.join(cats)}]")
    lines += [l.strip() for l in details.splitlines() if l.strip()]
    lines += ["---", "", body.strip(), ""]
    (RECIPE_DIR / f"{slug}.md").write_text("\n".join(lines), encoding="utf-8")


def new_slug(title):
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "recipe"
    slug, n = s, 2
    while (RECIPE_DIR / f"{slug}.md").exists():
        slug, n = f"{s}-{n}", n + 1
    return slug


def render_page(editable):
    data = json.dumps(load_all(), ensure_ascii=False).replace("</", "<\\/")
    return (PAGE.replace("__TITLE__", html.escape(PAGE_TITLE))
                .replace("__FONT__", FONT_SIZE)
                .replace("__ACCENT__", ACCENT)
                .replace("__EDIT__", "true" if editable or API_URL else "false")
                .replace("__API__", json.dumps("" if editable else API_URL))
                .replace("__HIDE__", json.dumps(HIDE_FIELDS))
                .replace("__NOCAT__", json.dumps(NO_CATEGORY))
                .replace("__NEWDETAILS__", json.dumps(NEW_DETAILS))
                .replace("__NEWBODY__", json.dumps(NEW_BODY))
                .replace("__DATA__", data))


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, text, ctype="application/json"):
        data = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self.reply(200, render_page(True), "text/html; charset=utf-8")
        elif re.fullmatch(r"/images/[\w.-]+\.(jpg|jpeg|png|webp)", path) and (ROOT / path[1:]).is_file():
            data = (ROOT / path[1:]).read_bytes()
            ext = path.rsplit(".", 1)[1]
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.reply(404, '{"error": "not found"}')

    def do_POST(self):
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self.reply(400, '{"error": "bad request"}')

        slug = req.get("slug") or ""
        if slug and not (re.fullmatch(r"[a-z0-9-]+", slug) and (RECIPE_DIR / f"{slug}.md").exists()):
            return self.reply(400, '{"error": "unknown recipe"}')

        if self.path == "/api/save":
            title = " ".join(str(req.get("title", "")).split()) or "Untitled Recipe"
            cats = []
            for c in req.get("categories", []):
                c = " ".join(re.sub(r"[\[\],]", " ", str(c)).split())
                if c and c != NO_CATEGORY and c not in cats:
                    cats.append(c)
            slug = slug or new_slug(title)
            write_recipe(slug, title, cats, str(req.get("details", "")), str(req.get("body", "")))
        elif self.path == "/api/delete" and slug:
            DELETED_DIR.mkdir(exist_ok=True)
            shutil.move(str(RECIPE_DIR / f"{slug}.md"), str(DELETED_DIR / f"{slug}.md"))
            slug = ""
        else:
            return self.reply(404, '{"error": "not found"}')

        self.reply(200, json.dumps({"slug": slug, "recipes": load_all()}, ensure_ascii=False))

    def log_message(self, *args):
        pass


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#f7f4ef">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="Recipes">
<link rel="apple-touch-icon" href="images/icon-180.png">
<link rel="icon" href="images/icon-180.png">
<link rel="manifest" href="images/manifest.webmanifest">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #f7f4ef; --panel: #fffdf9; --line: #e7e1d7; --ink: #2b2925; --muted: #8a8378;
    --accent: __ACCENT__;
    --serif: "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
    --sans: -apple-system, BlinkMacSystemFont, "Helvetica Neue", "Segoe UI", sans-serif;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { margin: 0; background: var(--bg); color: var(--ink); }
  body { font: __FONT__/1.6 var(--sans); -webkit-font-smoothing: antialiased; }
  button { font: inherit; color: inherit; background: none; border: 0; cursor: pointer; padding: 0; }

  .app { display: grid; grid-template-columns: 360px 1fr; height: 100vh; height: 100dvh; }

  /* ---- sidebar ---- */
  .side { background: var(--panel); border-right: 1px solid var(--line); display: flex; flex-direction: column; min-height: 0; }
  .side header { padding: 28px 24px 14px; }
  .headrow { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
  .side h1 { font: 600 1.6em/1.2 var(--serif); margin: 0; letter-spacing: .01em; }
  #q { width: 100%; padding: 12px 14px; font-size: .95em; border: 1px solid var(--line); border-radius: 10px;
       background: var(--bg); outline: none; -webkit-appearance: none; }
  #q:focus { border-color: var(--accent); }
  .controls { display: flex; gap: 8px; margin-top: 12px; }
  .controls select {
    flex: 1; min-width: 0; font-size: .8em; padding: 8px 10px; border: 1px solid var(--line); border-radius: 8px;
    background: var(--panel); color: var(--ink); -webkit-appearance: none; }
  #list { overflow-y: auto; padding: 4px 12px 28px; flex: 1; }
  .group { font-size: .68em; text-transform: uppercase; letter-spacing: .12em; color: var(--muted); padding: 18px 12px 6px; }
  .item { display: block; padding: 11px 12px; border-radius: 10px; text-decoration: none; color: var(--ink); }
  .item:hover { background: var(--bg); }
  .item.cur { background: var(--bg); box-shadow: inset 3px 0 0 var(--accent); }
  .item .name { font-family: var(--serif); font-size: 1.05em; }
  .item .sub { display: block; font-size: .7em; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .count { padding: 0 24px 4px; font-size: .72em; color: var(--muted); }
  .empty { color: var(--muted); padding: 20px 12px; font-size: .9em; }

  /* ---- buttons ---- */
  .btn { border: 1px solid var(--line); border-radius: 8px; padding: 6px 14px; font-size: .78em; color: var(--muted); background: var(--panel); }
  .btn:hover { color: var(--ink); border-color: var(--muted); }
  .btn.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  .btn.danger { color: #b3261e; margin-left: auto; }

  /* ---- recipe ---- */
  .main { overflow-y: auto; min-height: 0; }
  article { max-width: 760px; margin: 0 auto; padding: 48px 44px 90px; }
  .topbar { display: flex; align-items: center; gap: 10px; min-height: 34px; margin-bottom: 14px; }
  .topbar .btn { margin-left: auto; }
  .back { display: none; color: var(--accent); font-size: .95em; }
  article h1 { font: 600 2.3em/1.15 var(--serif); margin: 0; }
  .meta { display: flex; flex-wrap: wrap; gap: 10px 26px; margin: 18px 0 8px; padding: 14px 0;
          border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); font-size: .82em; }
  .meta div { display: flex; flex-direction: column; }
  .meta span { font-size: .72em; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); }
  .photo { margin: 20px 0 0; }
  .photo img { width: 100%; max-height: 420px; object-fit: cover; border-radius: 10px; display: block; }
  .photo figcaption { font-size: .62em; color: var(--muted); margin-top: 6px; }
  .photo figcaption a { color: inherit; }
  article h2 { font: 600 1.35em/1.3 var(--serif); color: var(--accent); margin: 2em 0 .5em; }
  article h3 { font-size: .75em; text-transform: uppercase; letter-spacing: .1em; color: var(--muted); margin: 1.4em 0 .3em; }
  article ul, article ol { padding-left: 1.3em; margin: .3em 0; }
  article li { margin: 7px 0; padding-left: 4px; cursor: pointer; transition: color .15s; }
  article li::marker { color: var(--muted); }
  article li.done { color: #bdb6aa; text-decoration: line-through; }
  code { background: var(--line); padding: 1px 5px; border-radius: 4px; font-size: .9em; }

  /* ---- editor ---- */
  .field { display: block; font-size: .7em; text-transform: uppercase; letter-spacing: .1em; color: var(--muted); margin: 24px 0 8px; }
  .field small { text-transform: none; letter-spacing: 0; font-size: 1em; opacity: .8; }
  .editor input[type=text], .editor input[type=password], .editor textarea {
    width: 100%; font: .9em/1.55 var(--sans); color: var(--ink); background: var(--panel);
    border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; outline: none; -webkit-appearance: none; }
  .editor input[type=text]:focus, .editor textarea:focus { border-color: var(--accent); }
  .editor #e-title { font: 600 1.4em/1.3 var(--serif); }
  .editor textarea { resize: vertical; }
  .checks { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
  .checks label { display: inline-flex; align-items: center; gap: 7px; font-size: .82em; border: 1px solid var(--line);
                  border-radius: 8px; padding: 6px 12px; background: var(--panel); cursor: pointer; }
  .checks input { accent-color: var(--accent); }
  .actions { display: flex; gap: 10px; margin-top: 28px; }
  .actions .btn { font-size: .85em; padding: 9px 18px; }
  .msg { color: #b3261e; font-size: .85em; }
  .menu { position: relative; margin-left: auto; }
  .menu .btn { font-size: 1em; padding: 2px 12px; }
  .dropdown { position: absolute; right: 0; top: calc(100% + 6px); min-width: 150px; padding: 6px; z-index: 5;
              background: var(--panel); border: 1px solid var(--line); border-radius: 10px; box-shadow: 0 6px 20px rgba(0,0,0,.08); }
  .dropdown button { display: block; width: 100%; text-align: left; padding: 8px 12px; border-radius: 6px; font-size: .85em; }
  .dropdown button:hover { background: var(--bg); }

  /* ---- phone ---- */
  @media (max-width: 760px) {
    .app { display: block; height: auto; }
    .side { border-right: 0; min-height: 100dvh; }
    .side header { padding: calc(env(safe-area-inset-top) + 22px) 20px 12px; position: sticky; top: 0; background: var(--panel); z-index: 2; }
    #q, .controls select, .editor input[type=text], .editor textarea { font-size: 16px; }   /* stops iOS zoom */
    .editor #e-title { font-size: 20px; }
    .main { display: none; }
    body.reading .side { display: none; }
    body.reading .main { display: block; }
    article { padding: calc(env(safe-area-inset-top) + 14px) 20px 60px; }
    article h1 { font-size: 1.9em; }
    .back { display: inline-block; }
  }
</style>
</head><body>
<div class="app">
  <aside class="side">
    <header>
      <div class="headrow"><h1>__TITLE__</h1><button class="btn" id="newbtn">+ New</button></div>
      <input id="q" type="search" placeholder="Search recipes or ingredients" autocomplete="off">
      <div class="controls">
        <select id="cat"></select>
        <select id="sort">
          <option value="az">Name A–Z</option>
          <option value="za">Name Z–A</option>
          <option value="new">Recently edited</option>
        </select>
      </div>
    </header>
    <div class="count" id="count"></div>
    <nav id="list"></nav>
  </aside>
  <main class="main"><article id="view"></article></main>
</div>
<script>
let R = __DATA__;
const EDIT = __EDIT__, NOCAT = __NOCAT__, NEW_DETAILS = __NEWDETAILS__, NEW_BODY = __NEWBODY__;
const API = __API__, HIDE = __HIDE__;   // API: where the website saves edits ("" = this local app)
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const KEY = "recipebook";
let CATS = [];

// remembered choices (category filter, sort) — per browser
let state = { cat: "all", sort: "az" };
try { Object.assign(state, JSON.parse(localStorage.getItem(KEY)) || {}); } catch (e) {}
function save() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} }

function refreshCats() {
  CATS = [...new Set(R.flatMap(r => r.cats))].sort((a, b) => (a === NOCAT) - (b === NOCAT) || a.localeCompare(b));
  if (state.cat !== "all" && !CATS.includes(state.cat)) state.cat = "all";
  $("cat").innerHTML = `<option value="all">All categories</option>` +
    CATS.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join("");
}

const hash = () => decodeURIComponent(location.hash.slice(1));
const currentSlug = () => hash().replace(/^edit\//, "");

function itemHTML(r) {
  const sub = r.meta.slice(0, 2).map(m => esc(m[1])).join(" · ");
  return `<a class="item${r.slug === currentSlug() ? " cur" : ""}" href="#${r.slug}">
            <span class="name">${esc(r.title)}</span><span class="sub">${sub}</span></a>`;
}

function renderList() {
  const s = $("q").value.toLowerCase().trim();
  let items = R.filter(r => (!s || r.search.includes(s)) && (state.cat === "all" || r.cats.includes(state.cat)));
  if (state.sort === "az") items.sort((a, b) => a.title.localeCompare(b.title));
  if (state.sort === "za") items.sort((a, b) => b.title.localeCompare(a.title));
  if (state.sort === "new") items.sort((a, b) => b.edited - a.edited);

  $("count").textContent = items.length + (items.length === 1 ? " recipe" : " recipes");
  let out = "";
  if (!items.length) out = `<div class="empty">No recipes found.</div>`;
  else if (state.cat === "all") {
    for (const c of CATS) {
      const inCat = items.filter(r => r.cats.includes(c));
      if (inCat.length) out += `<div class="group">${esc(c)}</div>` + inCat.map(itemHTML).join("");
    }
  } else out = items.map(itemHTML).join("");
  $("list").innerHTML = out;
  $("cat").value = state.cat;
  $("sort").value = state.sort;
}

function renderRecipe(slug) {
  const r = R.find(x => x.slug === slug) || (window.innerWidth > 760 ? R[0] : null);
  if (!r) { $("view").innerHTML = ""; return; }
  const meta = r.meta.map(([k, v]) => `<div><span>${esc(k)}</span>${esc(v)}</div>`).join("");
  $("view").innerHTML = `
    <div class="topbar"><button class="back" onclick="location.hash=''">‹ All recipes</button>
      ${EDIT ? `<div class="menu"><button class="btn" id="morebtn" aria-label="More">⋯</button>
        <div class="dropdown" id="dropdown" hidden>
          <button onclick="location.hash='edit/${r.slug}'">Edit</button>
        </div></div>` : ""}</div>
    <h1>${esc(r.title)}</h1>
    ${r.image ? `<figure class="photo"><img src="${esc(r.image)}" alt="${esc(r.title)}">
      ${r.imageCredit ? `<figcaption>${r.imageSource ? `<a href="${esc(r.imageSource)}" target="_blank">${esc(r.imageCredit)}</a>` : esc(r.imageCredit)}</figcaption>` : ""}</figure>` : ""}
    ${meta ? `<div class="meta">${meta}</div>` : ""}
    ${r.html}`;
  $("view").querySelectorAll("li").forEach(li => li.onclick = () => li.classList.toggle("done"));
  if (EDIT) $("morebtn").onclick = () => $("dropdown").toggleAttribute("hidden");
}

function renderEditor(slug) {
  const r = slug ? R.find(x => x.slug === slug) : null;
  if (slug && !r) { location.hash = ""; return; }
  const leave = () => { location.hash = r ? r.slug : ""; };
  const mine = r ? r.rawCats : (state.cat !== "all" && state.cat !== NOCAT ? [state.cat] : []);
  const checks = CATS.filter(c => c !== NOCAT).map(c =>
    `<label><input type="checkbox" value="${esc(c)}" ${mine.includes(c) ? "checked" : ""}>${esc(c)}</label>`).join("");

  $("view").innerHTML = `
    <div class="editor">
      <div class="topbar"><button class="back" id="e-back">‹ Cancel</button></div>
      <label class="field">Title</label><input type="text" id="e-title" placeholder="Recipe name">
      <label class="field">Categories</label>
      <div class="checks">${checks}</div>
      <input type="text" id="e-newcat" placeholder="New category (separate several with commas)">
      <label class="field">Added by <small>— optional</small></label>
      <input type="text" id="e-by" placeholder="Your name">
      <label class="field">Details <small>— one per line, e.g. servings: 4</small></label>
      <textarea id="e-details" rows="5"></textarea>
      <label class="field">Recipe <small>— ## section, ### subgroup, - ingredient, 1. step</small></label>
      <textarea id="e-body" rows="24"></textarea>
      <input type="password" id="e-pw" placeholder="Recipe book password" hidden style="margin-top:24px">
      <div class="actions">
        <button class="btn primary" id="e-save">Save</button>
        <button class="btn" id="e-cancel">Cancel</button>
        ${r ? `<button class="btn danger" id="e-del">Delete</button>` : ""}
      </div>
      <p class="msg" id="e-msg"></p>
    </div>`;
  $("e-title").value = r ? r.title : "";
  const BY = /^added by\s*:\s*/i;
  let myName = ""; try { myName = localStorage.getItem("recipebook-name") || ""; } catch (e) {}
  const byLine = r ? r.details.split("\n").find(l => BY.test(l)) : null;
  $("e-by").value = byLine ? byLine.replace(BY, "") : (r ? "" : myName);
  $("e-details").value = r ? r.details.split("\n").filter(l => !BY.test(l)).join("\n") : NEW_DETAILS;
  $("e-body").value = r ? r.body : NEW_BODY;
  $("e-back").onclick = $("e-cancel").onclick = leave;
  if (!r) $("e-title").focus();
  if (API && !savedPassword()) $("e-pw").hidden = false;

  $("e-save").onclick = async () => {
    const cats = [...document.querySelectorAll(".checks input:checked")].map(i => i.value)
      .concat($("e-newcat").value.split(",").map(s => s.trim()).filter(Boolean));
    const by = $("e-by").value.trim();
    if (by) try { localStorage.setItem("recipebook-name", by); } catch (e) {}
    const details = $("e-details").value.split("\n").filter(l => !BY.test(l)).join("\n") + (by ? `\nadded by: ${by}` : "");
    const out = await api("/api/save", { slug: r ? r.slug : null, title: $("e-title").value,
      categories: cats, details, body: $("e-body").value });
    if (out) location.hash = out.slug;
  };
  if (r) $("e-del").onclick = async () => {
    if ($("e-del").dataset.sure !== "1") {          // first click asks, second click deletes
      $("e-del").dataset.sure = "1";
      $("e-del").textContent = "Click again to delete";
      return;
    }
    $("e-del").textContent = "Deleting…";
    if (await api("/api/delete", { slug: r.slug })) location.hash = "";
    else $("e-del").textContent = "Delete";
  };
}

// Same steps as md_to_html / load_all in Python, for recipes saved from the website
function inline(s) {
  return esc(s).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\*(.+?)\*/g, "<em>$1</em>").replace(/`(.+?)`/g, "<code>$1</code>");
}
function mdToHtml(text) {
  const out = []; let type = null;
  for (const line of text.split("\n")) {
    const s = line.trim(), ul = s.match(/^[-*]\s+(.*)/), ol = s.match(/^\d+\.\s+(.*)/);
    const t = ul ? "ul" : (ol ? "ol" : null);
    if (type && t !== type) { out.push(`</${type}>`); type = null; }
    if (t) {
      if (!type) { out.push(`<${t}>`); type = t; }
      out.push(`<li>${inline((ul || ol)[1])}</li>`);
    } else if (s.startsWith("#")) {
      const lv = Math.min(s.length - s.replace(/^#+/, "").length, 6);
      out.push(`<h${lv}>${inline(s.replace(/^#+/, "").trim())}</h${lv}>`);
    } else if (s) out.push(`<p>${inline(s)}</p>`);
  }
  if (type) out.push(`</${type}>`);
  return out.join("\n");
}
function toRecipe(slug, p) {
  const title = p.title.split(/\s+/).filter(Boolean).join(" ") || "Untitled Recipe";
  const cats = [...new Set(p.categories.map(c => c.replace(/[\[\],]/g, " ").split(/\s+/).filter(Boolean).join(" ")))].filter(c => c && c !== NOCAT);
  const details = p.details.split("\n").map(l => l.trim()).filter(Boolean);
  const kv = details.map(l => { const i = l.indexOf(":"); return i < 0 ? [l, ""] : [l.slice(0, i).trim(), l.slice(i + 1).trim()]; });
  const img = Object.fromEntries(kv.filter(([k]) => ["image", "image credit", "image source"].includes(k)));
  const body = p.body.trim();
  return { slug, title, cats: cats.length ? cats : [NOCAT], rawCats: cats, details: details.join("\n"), body,
    meta: kv.filter(([k, v]) => !HIDE.includes(k) && v).map(([k, v]) => [k, v.replace(/^\[|\]$/g, "")]),
    image: img["image"] || "", imageCredit: img["image credit"] || "", imageSource: img["image source"] || "",
    html: mdToHtml(body), search: (title + " " + cats.join(" ") + " " + body).toLowerCase(), edited: Date.now() / 1000 };
}

let PASSWORD = "";   // asked once, then remembered (this page + this browser)
function savedPassword() { let pw = PASSWORD; try { pw = pw || localStorage.getItem("recipebook-password") || ""; } catch (e) {} return pw; }
async function api(url, payload) {
  const PW = "recipebook-password";
  try {
    const headers = { "Content-Type": "application/json" };
    if (API) {
      const pw = savedPassword() || $("e-pw").value.trim();
      if (!pw) { $("e-pw").hidden = false; $("e-pw").focus(); $("e-msg").textContent = "Enter the recipe book password first."; return null; }
      headers["X-Edit-Key"] = pw;
    }
    const resp = await fetch(API + url, { method: "POST", headers, body: JSON.stringify(payload) });
    const out = await resp.json();
    if (resp.status === 401) { PASSWORD = ""; try { localStorage.removeItem(PW); } catch (e) {} $("e-pw").value = ""; $("e-pw").hidden = false; throw new Error("wrong password"); }
    if (!resp.ok) throw new Error(out.error || resp.status);
    if (API) { PASSWORD = headers["X-Edit-Key"]; try { localStorage.setItem(PW, PASSWORD); } catch (e) {} }

    if (out.recipes) R = out.recipes;                                        // local app sends the full list back
    else if (url === "/api/delete") R = R.filter(x => x.slug !== payload.slug);
    else R = R.filter(x => x.slug !== out.slug).concat(toRecipe(out.slug, payload));
    refreshCats(); renderList();
    return out;
  } catch (e) {
    $("e-msg").textContent = "Couldn't save: " + e.message + (API ? "" : ". Is app.py running?");
    return null;
  }
}

function route() {
  const h = hash();
  document.body.classList.toggle("reading", !!h);
  if (EDIT && h === "new") renderEditor(null);
  else if (EDIT && h.startsWith("edit/")) renderEditor(h.slice(5));
  else renderRecipe(currentSlug());
}

if (EDIT) $("newbtn").onclick = () => { location.hash = "new"; };
else $("newbtn").remove();
$("q").oninput = renderList;
document.addEventListener("click", e => { if (!e.target.closest(".menu") && $("dropdown")) $("dropdown").hidden = true; });
$("cat").onchange = e => { state.cat = e.target.value; save(); renderList(); };
$("sort").onchange = e => { state.sort = e.target.value; save(); renderList(); };
window.onhashchange = () => { renderList(); route(); document.querySelector(".main").scrollTo(0, 0); window.scrollTo(0, 0); };
refreshCats(); renderList(); route();
</script>
</body></html>
"""


if __name__ == "__main__":
    if "--build" in sys.argv:
        OUTPUT.write_text(render_page(False), encoding="utf-8")
        print(f"Wrote read-only {OUTPUT}")
    else:
        url = f"http://localhost:{PORT}"
        print(f"Recipe Book running at {url}   (Ctrl+C to stop)")
        webbrowser.open(url)
        ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
