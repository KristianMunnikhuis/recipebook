# Recipe Book

Recipes live in `recipes/` as markdown (one file per recipe).

Run the app (view, edit, create, change categories — saves straight to the .md files):
```
python3 app.py
```
Opens http://localhost:8000. Ctrl+C to stop.

Read-only copy for phone/offline:
```
python3 app.py --build
```
Writes `index.html`.

Deleted recipes are moved to `recipes/.deleted/`, not erased.
Context for AI assistants: `ai/CONTEXT.md`.
