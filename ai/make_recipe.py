# Recipe agent. Talks with the submitter in a GitHub issue: posts a draft and questions,
# revises on each reply, and on "looks good" writes the file for a PR to K.
# Run by .github/workflows/recipe-from-issue.yml (not meant to be run by hand).

import base64, difflib, io, json, os, pathlib, re, unicodedata, urllib.request
from PIL import Image, ImageOps

# ---- settings ----
MODEL = "openai/gpt-4o"
ENDPOINT = "https://models.github.ai/inference/chat/completions"
EXAMPLE = "recipes/yogurt-mayo-sauce.md"   # finished recipe shown to the model as a style example
MAX_PHOTOS = 4
MAX_SIDE = 1600                             # photos shrunk to this many pixels on the long side
APPROVE = r"^\s*(looks good|send it)\b"     # a reply starting with this sends the recipe to K
MARK = "<!-- recipe-draft -->"              # marks the bot's draft comments
# ------------------

TOKEN = os.environ["GITHUB_TOKEN"]
REPO = os.environ["GITHUB_REPOSITORY"]
event = json.load(open(os.environ["GITHUB_EVENT_PATH"]))
issue = event["issue"]
number = issue["number"]
labels = [l["name"] for l in issue["labels"]]
body = issue["body"] or ""
mode = "change" if "change-recipe" in labels else "new"
reply = event.get("comment")                # None when the issue was just opened


def github(path, data=None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/{path}",
        data=json.dumps(data).encode() if data else None,
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json"})
    return json.load(urllib.request.urlopen(req, timeout=60))


# Issue forms arrive as "### Label" sections
fields = {}
for block in re.split(r"^### ", body, flags=re.M)[1:]:
    head, _, text = block.partition("\n")
    text = text.strip()
    fields[head.strip()] = "" if text == "_No response_" else text

strip_images = lambda s: re.sub(r"<img[^>]*>|!\[[^\]]*\]\([^)]*\)", "", s).strip()

# Conversation so far, and the latest draft the bot posted
comments = github(f"issues/{number}/comments?per_page=100")
drafts = [c["body"] for c in comments if MARK in c["body"]]
latest = None
if drafts:
    m = re.search(r"````markdown\n(.*?\n)````", drafts[-1], re.S)
    latest = m.group(1) if m else None

# Which existing file a change request is about
target = None
if mode == "change":
    titles = {}
    for p in sorted(pathlib.Path("recipes").glob("[!_]*.md")):
        m = re.search(r"^title:\s*(.+)$", p.read_text(), re.M)
        titles[(m.group(1) if m else p.stem).strip().lower()] = p
    wanted = fields.get("Recipe", "").strip().lower()
    hits = [t for t in titles if wanted and wanted in t] or difflib.get_close_matches(wanted, list(titles), n=1, cutoff=0.3)
    if not hits:
        github(f"issues/{number}/comments", {"body": f"I couldn't find a recipe called \"{wanted}\". Check the name and open a new request."})
        raise SystemExit(0)
    target = titles[hits[0]]

# Photos from the issue and from all replies: download, fix rotation, shrink, save for review
all_text = body + "\n".join(c["body"] for c in comments if MARK not in c["body"])
urls = list(dict.fromkeys(re.findall(r"https://github\.com/user-attachments/assets/[\w-]+", all_text)))[:MAX_PHOTOS]
photo_dir = pathlib.Path(f"photos/issue-{number}")
images = []
for i, url in enumerate(urls, 1):
    raw = urllib.request.urlopen(url, timeout=60).read()
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    photo_dir.mkdir(parents=True, exist_ok=True)
    (photo_dir / f"{i}.jpg").write_bytes(buf.getvalue())
    data = base64.b64encode(buf.getvalue()).decode()
    images.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}})

# ---------- "looks good": write the file and hand off to the PR step ----------
if reply and re.match(APPROVE, reply["body"], re.I):
    if not latest:
        raise SystemExit("No draft to approve yet")
    title = re.search(r"^title:\s*(.+)$", latest, re.M).group(1).strip()
    if mode == "new":
        slug = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
        slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
        target = pathlib.Path(f"recipes/{slug}.md")
        n = 2
        while target.exists():
            target = pathlib.Path(f"recipes/{slug}-{n}.md")
            n += 1
    target.write_text(latest)
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"action=pr\ntitle={title}\n")
    raise SystemExit(0)

# ---------- otherwise: make or revise the draft and ask questions ----------
system = f"""You turn recipes into files for K's recipe book, and you check anything unclear with the person who sent it.
Follow CONTEXT.md, with one exception: never include a calories: line.

=== CONTEXT.md ===
{open("ai/CONTEXT.md").read()}

=== Template ===
{open("recipes/_template.md").read()}

=== Example of a finished recipe ===
{open(EXAMPLE).read()}

Rules for the file:
- Copy ingredients, amounts and steps faithfully. Never invent or guess amounts; if unsure, put your best reading and ask.
- Use tbsp, tsp, lb, oz, cup. Include servings/time only if given. Leave out made: and calories:.
- If a cookbook or source is visible, add a based on: line (with page number if shown).
- No filler or explanatory copy. ## Notes only holds facts printed with the recipe or given by the person. Leave out ## Notes if there are none.

Rules for questions:
- Ask only about things you can't read or that are genuinely ambiguous: unclear handwriting, missing amounts or units, missing oven temperature or time, which category.
- Plain, friendly language for a non-technical person. Quote what you think it says, e.g. "Is it 1/2 cup or 1/3 cup of sugar?"
- At most 5. Use an empty list if nothing is unclear.
- Apply the person's answers and corrections to the file; don't ask again about anything they answered.

Reply with JSON only: {{"file": "<the complete .md file, starting with --->", "questions": ["...", "..."]}}
"""

if mode == "new":
    cats = re.findall(r"- \[[xX]\] (.+)", fields.get("Categories", ""))
    cats += [c.strip() for c in fields.get("New category", "").split(",") if c.strip()]
    request = (f"New recipe.\n"
               f"Recipe name: {fields.get('Recipe name') or '(use the name in the photos)'}\n"
               f"Categories: {', '.join(cats) or '(pick the best existing category)'}\n"
               f"Their notes: {strip_images(fields.get('Notes', '')) or '(none)'}\n"
               f"Typed recipe text: {strip_images(fields.get('Photos', '')) or '(none, see photos)'}")
else:
    request = (f"Change an existing recipe.\n\n=== Current file ({target.name}) ===\n{target.read_text()}\n"
               f"=== Requested change ===\n{strip_images(fields.get('What to change', ''))}\n"
               f"Apply only this change. Keep everything else exactly as it is.")

thread = ""
for c in comments:
    if MARK in c["body"]:
        q = c["body"].split("**Questions**")[-1].split("<details>")[0] if "**Questions**" in c["body"] else "(no questions)"
        thread += f"\nYou (bot) posted a draft and asked: {q.strip()}\n"
    else:
        thread += f"\n{c['user']['login']}: {strip_images(c['body'])}\n"

text = request
if latest:
    text += f"\n\n=== Your latest draft ===\n{latest}"
if thread:
    text += f"\n\n=== Conversation so far ===\n{thread}"

req = urllib.request.Request(
    ENDPOINT, method="POST",
    headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"},
    data=json.dumps({"model": MODEL, "temperature": 0.2, "response_format": {"type": "json_object"}, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": [{"type": "text", "text": text}] + images},
    ]}).encode())
out = json.loads(json.load(urllib.request.urlopen(req, timeout=180))["choices"][0]["message"]["content"])

md = out["file"].strip() + "\n"
questions = [q for q in out.get("questions", []) if q.strip()]
if not md.startswith("---") or not re.search(r"^title:", md, re.M):
    raise SystemExit("Model did not return a recipe file:\n" + md)

# Readable version for the comment: header lines in bold, then the body
meta, _, rest = md[3:].partition("\n---\n")
pretty = "\n".join(f"**{k.strip()}:** {v.strip()}" for k, _, v in (l.partition(":") for l in meta.strip().splitlines()))
pretty += "\n\n" + rest.strip()

msg = f"{MARK}\n**Here's the recipe as I read it.**\n\n{pretty}\n\n"
if questions:
    msg += "**Questions**\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
    msg += "\n\nReply with your answers, or tell me anything that's wrong.\n\n"
else:
    msg += "Nothing looked unclear. Tell me anything that's wrong.\n\n"
msg += "When it's right, reply **looks good** and it goes to K.\n\n"
msg += f"<details><summary>File</summary>\n\n````markdown\n{md}````\n</details>"

github(f"issues/{number}/comments", {"body": msg})
