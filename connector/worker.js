// Recipe book connector for Claude: a tiny remote MCP server on Cloudflare Workers.
// Lets Claude read the style rules, read recipes, and save a recipe to GitHub.
// Also saves/deletes recipes edited on the website (/api/save, /api/delete), with a password.
// Secrets (set in Cloudflare, not here): GITHUB_TOKEN, SECRET_PATH, EDIT_PASSWORD.

// ---- settings ----
const REPO = "KristianMunnikhuis/recipebook";
const BRANCH = "main";
const EXAMPLE = "recipes/yogurt-mayo-sauce.md";
const SITE = "https://kristianmunnikhuis.github.io/recipebook/";
const NO_CATEGORY = "Uncategorized";
// ------------------

const RULES = `How to add a recipe to the family recipe book:
1. Read the photos or text carefully. Copy ingredients, amounts and steps faithfully; never guess an amount.
2. Show the person the full recipe in plain words, and ask about anything unclear (handwriting, missing amounts, oven temperature, which category).
3. Only call save_recipe after they say it's right.
4. Write the file exactly in the format below. No calories line. No filler or explanatory copy.
5. Before saving a new recipe, call list_recipes so you don't overwrite one by accident. To change a recipe, read_recipe first and change only what was asked.
6. When you show the draft, ask once who is adding it (optional). If they give a name, add an "added by: Name" line in the header. If they skip it, leave the line out.`;

const TOOLS = [
  {
    name: "get_recipe_rules",
    description: "Call this first, before writing or changing any recipe. Returns the format rules, the template and an example.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "list_recipes",
    description: "List the file names of all recipes in the book.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "read_recipe",
    description: "Read one recipe file, e.g. tuna-salad.md.",
    inputSchema: { type: "object", properties: { file_name: { type: "string" } }, required: ["file_name"] },
  },
  {
    name: "save_recipe",
    description: "Add a new recipe or replace an existing one. Only call after the person has confirmed the recipe is right. The website updates about a minute later.",
    inputSchema: {
      type: "object",
      properties: {
        file_name: { type: "string", description: "lowercase-with-hyphens.md, e.g. grandmas-apple-pie.md" },
        markdown: { type: "string", description: "The complete recipe file, starting with ---" },
      },
      required: ["file_name", "markdown"],
    },
  },
];

const toB64 = (s) => btoa(String.fromCharCode(...new TextEncoder().encode(s)));
const fromB64 = (b) => new TextDecoder().decode(Uint8Array.from(atob(b.replace(/\n/g, "")), (c) => c.charCodeAt(0)));

async function github(env, path, options = {}) {
  const res = await fetch(`https://api.github.com/repos/${REPO}/${path}`, {
    ...options,
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "recipe-book-connector",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`GitHub error ${res.status}: ${await res.text()}`);
  return res.json();
}

async function readFile(env, path) {
  const f = await github(env, `contents/${path}?ref=${BRANCH}`);
  return f ? { text: fromB64(f.content), sha: f.sha } : null;
}

async function putFile(env, path, text, message) {
  const existing = await readFile(env, path);
  await github(env, `contents/${path}`, {
    method: "PUT",
    body: JSON.stringify({ message, content: toB64(text), branch: BRANCH, ...(existing ? { sha: existing.sha } : {}) }),
  });
}

async function callTool(name, args, env) {
  if (name === "get_recipe_rules") {
    const context = await readFile(env, "ai/CONTEXT.md");
    const template = await readFile(env, "recipes/_template.md");
    const example = await readFile(env, EXAMPLE);
    return `${RULES}\n\n=== CONTEXT.md ===\n${context?.text}\n\n=== Template ===\n${template?.text}\n\n=== Example ===\n${example?.text}`;
  }

  if (name === "list_recipes") {
    const files = await github(env, `contents/recipes?ref=${BRANCH}`);
    return files.filter((f) => f.name.endsWith(".md") && !f.name.startsWith("_")).map((f) => f.name).join("\n");
  }

  const file = String(args.file_name || "").trim();
  if (!/^[a-z0-9][a-z0-9-]*\.md$/.test(file)) throw new Error("file_name must look like grandmas-apple-pie.md");

  if (name === "read_recipe") {
    const f = await readFile(env, `recipes/${file}`);
    if (!f) throw new Error(`No recipe called ${file}. Use list_recipes.`);
    return f.text;
  }

  if (name === "save_recipe") {
    const md = String(args.markdown || "").trim() + "\n";
    if (!md.startsWith("---") || !/^title:\s*\S/m.test(md)) throw new Error("markdown must start with --- and have a title: line");
    if (md.length > 20000) throw new Error("Recipe is too long");
    const title = md.match(/^title:\s*(.+)$/m)[1].trim();
    await putFile(env, `recipes/${file}`, md, `Save ${title} (via Claude)`);
    return `Saved ${title}. It will be on ${SITE} in about a minute.`;
  }

  throw new Error(`Unknown tool ${name}`);
}

// Website edits: same file format as write_recipe() in app.py
async function siteApi(path, p, env) {
  let slug = String(p.slug || "");
  if (slug && !/^[a-z0-9-]+$/.test(slug)) throw new Error("unknown recipe");
  if (slug && !(await readFile(env, `recipes/${slug}.md`))) throw new Error("unknown recipe");

  if (path === "/api/delete") {
    if (!slug) throw new Error("unknown recipe");
    const f = await readFile(env, `recipes/${slug}.md`);
    await github(env, `contents/recipes/${slug}.md`, {
      method: "DELETE",
      body: JSON.stringify({ message: `Delete ${slug} (from website)`, sha: f.sha, branch: BRANCH }),
    });
    return { slug: "" };
  }

  if (path === "/api/save") {
    const title = String(p.title || "").split(/\s+/).filter(Boolean).join(" ") || "Untitled Recipe";
    const cats = [];
    for (const c of p.categories || []) {
      const clean = String(c).replace(/[\[\],]/g, " ").split(/\s+/).filter(Boolean).join(" ");
      if (clean && clean !== NO_CATEGORY && !cats.includes(clean)) cats.push(clean);
    }
    if (!slug) {
      const base = title.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "recipe";
      slug = base;
      for (let n = 2; await readFile(env, `recipes/${slug}.md`); n++) slug = `${base}-${n}`;
    }
    const lines = ["---", `title: ${title}`];
    if (cats.length) lines.push(`categories: [${cats.join(", ")}]`);
    lines.push(...String(p.details || "").split("\n").map((l) => l.trim()).filter(Boolean));
    lines.push("---", "", String(p.body || "").trim(), "");
    await putFile(env, `recipes/${slug}.md`, lines.join("\n"), `Save ${title} (from website)`);
    return { slug };
  }

  throw new Error("not found");
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname.startsWith("/api/")) {
      const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Content-Type, X-Edit-Key", "Access-Control-Allow-Methods": "POST, OPTIONS" };
      const send = (code, body) => new Response(JSON.stringify(body), { status: code, headers: { ...cors, "Content-Type": "application/json" } });
      if (request.method === "OPTIONS") return new Response(null, { headers: cors });
      if (!env.EDIT_PASSWORD || request.headers.get("X-Edit-Key") !== env.EDIT_PASSWORD) return send(401, { error: "wrong password" });
      try {
        return send(200, await siteApi(url.pathname, await request.json(), env));
      } catch (e) {
        return send(400, { error: String(e.message || e) });
      }
    }

    if (url.pathname !== `/${env.SECRET_PATH}`) return new Response("Not found", { status: 404 });
    if (request.method !== "POST") return new Response("Method not allowed", { status: 405 });

    const msg = await request.json();
    if (msg.id === undefined) return new Response(null, { status: 202 }); // notifications need no reply
    const reply = (body) => new Response(JSON.stringify({ jsonrpc: "2.0", id: msg.id, ...body }), { headers: { "Content-Type": "application/json" } });

    if (msg.method === "initialize") {
      return reply({ result: {
        protocolVersion: msg.params?.protocolVersion || "2025-06-18",
        capabilities: { tools: {} },
        serverInfo: { name: "family-recipe-book", version: "1.0" },
        instructions: RULES,
      } });
    }
    if (msg.method === "ping") return reply({ result: {} });
    if (msg.method === "tools/list") return reply({ result: { tools: TOOLS } });
    if (msg.method === "tools/call") {
      try {
        const text = await callTool(msg.params.name, msg.params.arguments || {}, env);
        return reply({ result: { content: [{ type: "text", text }] } });
      } catch (e) {
        return reply({ result: { content: [{ type: "text", text: String(e.message || e) }], isError: true } });
      }
    }
    return reply({ error: { code: -32601, message: `Unknown method ${msg.method}` } });
  },
};
