## JavaScript and TypeScript tooling

- Use Bun instead of npm/npx for package management and script execution: `bun install`, `bun add`, `bun run`, and `bunx`.
- Respect explicit project-specific tooling requirements. Do not migrate lockfiles or change a project's runtime solely to apply this global preference.

## Python tooling

- Use uv to run Python and manage its environments and dependencies. Use `uv run python ...` instead of invoking `python` or `python3` directly, and use `uv add` / `uv sync` for project dependencies.
- For standalone scripts outside a Python project, use `uv run --no-project python ...`; use `uv run --with <package> python ...` for temporary dependencies and `uvx <tool>` for isolated Python CLI tools.
- Preserve existing project configuration unless migration is requested. uv manages the Python interpreter; it is not itself a replacement interpreter.
