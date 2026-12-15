// Recipe book connector for Claude: a tiny remote MCP server on Cloudflare Workers.
// Lets Claude read the style rules, read recipes, and save a recipe to GitHub.
// Secrets (set in Cloudflare, not here): GITHUB_TOKEN, SECRET_PATH.

// ---- settings ----
const REPO = "KristianMunnikhuis/recipebook";
const BRANCH = "main";
const EXAMPLE = "recipes/yogurt-mayo-sauce.md";
const SITE = "https://kristianmunnikhuis.github.io/recipebook/";
// ------------------

const RULES = `How to add a recipe to the family recipe book:
1. Read the photos or text carefully. Copy ingredients, amounts and steps faithfully; never guess an amount.
2. Show the person the full recipe in plain words, and ask about anything unclear (handwriting, missing amounts, oven temperature, which category).
3. Only call save_recipe after they say it's right.
4. Write the file exactly in the format below. No calories line. No filler or explanatory copy.
5. Before saving a new recipe, call list_recipes so you don't overwrite one by accident. To change a recipe, read_recipe first and change only what was asked.`;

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
    const existing = await readFile(env, `recipes/${file}`);
    const title = md.match(/^title:\s*(.+)$/m)[1].trim();
    await github(env, `contents/recipes/${file}`, {
      method: "PUT",
      body: JSON.stringify({
        message: `${existing ? "Update" : "Add"} ${title} (via Claude)`,
        content: toB64(md),
        branch: BRANCH,
        ...(existing ? { sha: existing.sha } : {}),
      }),
    });
    return `Saved ${title}. It will be on ${SITE} in about a minute.`;
  }

  throw new Error(`Unknown tool ${name}`);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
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
