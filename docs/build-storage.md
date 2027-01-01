# Build without leaving a native cache in every worktree

## Daily workflow

```sh
python3 scripts/storage.py inspect
source "$HOME/.cargo/env"
python3 scripts/storage.py build cargo check --manifest-path src-tauri/Cargo.toml
pnpm tauri dev
pnpm release:mac
```

Run one native command at a time. The wrappers hold a nonblocking per-clone lock,
so a second build or cleanup stops instead of racing. They give Cargo one shared
target under `~/Library/Caches/dictate-builds/<clone-id>/target` on macOS
(`~/.cache/dictate-builds/…` elsewhere). The clone ID comes from the absolute Git
common-directory path: linked worktrees share it; unrelated clones do not.
`python3 scripts/storage.py path` prints it without creating anything.

The wrappers default `CARGO_INCREMENTAL=0`: disposable agent builds should not
leave branch-specific incremental state behind. This can make subsequent edits
slower. Set `CARGO_INCREMENTAL=1` deliberately for an interactive session.
An explicit `CARGO_TARGET_DIR` still wins, but its contents are never cleaned
by this tool. No global Cargo configuration is changed.

Use these wrappers rather than plain `cargo`, `pnpm exec tauri` or invoking
`make-release.sh` directly. The release wrapper passes the same target to build,
signing and packaging. `release:publish` delegates to it too. For a later
standalone signing/packaging invocation, either pass the app path or set
`CARGO_TARGET_DIR="$(python3 scripts/storage.py path)"`; the existing release
helpers continue to respect Cargo's target resolution.

## Inspect first, then approve exactly one cleanup scope

```sh
python3 scripts/storage.py inspect
python3 scripts/storage.py clean --worktree "$PWD" --kind native
python3 scripts/storage.py clean --worktree "$PWD" --kind native --apply
```

The first two commands do not delete anything. `--apply` is an explicit deletion,
not a move to Trash. Obtain the owner's approval for existing artifacts before
using it. Only the selected registered worktree is considered; it is never
removed. For a separate clone, run the command there, or use
`python3 /path/to/scripts/storage.py --repo /path/to/clone inspect`.

| Kind           | Exact scope                                                 |
| -------------- | ----------------------------------------------------------- |
| `native`       | Selected worktree's legacy `src-tauri/target/`              |
| `frontend`     | Selected worktree's `dist/`, `site/dist/`, `site/.astro/`   |
| `dependencies` | Selected worktree's `node_modules/`, `site/node_modules/`   |
| `shared`       | This clone's managed native target, not any target override |

Deleting native output costs a recompilation. Deleting dependencies costs an
install. Before deleting shared output, finish the work session and copy any
release bundle you need to keep out of the cache. Then preview and explicitly
approve:

```sh
python3 scripts/storage.py clean --worktree "$PWD" --kind shared
python3 scripts/storage.py clean --worktree "$PWD" --kind shared --apply
```

Shared cleanup requires **all existing worktrees of that clone** to have clean
Git state. Other cleanup requires the selected worktree to be clean. Modified,
staged and untracked source files block cleanup. Tracked files inside an output
also block it. Symlinked output roots or ancestors are rejected; interior
symlinks are unlinked, not followed.

On apply, the tool acquires the build lock and rechecks Git state. It refuses
while Cargo, Rust, Tauri, Vite, Vitest, Playwright or package install processes are observed, even
for another project, and refuses if `lsof` cannot establish safety or any selected
output is open. Stop builds/watchers yourself; the tool never kills them.
These are conservative checks, not an atomic guarantee against a new command
that bypasses the wrapper. Keep the build session quiet during cleanup.

## Things this tool never cleans

- Root `target/`: may contain measurements, recordings, screenshots and owner notes.
- `release/`, website public update assets and distribution files.
- Models, recordings, signing/update keys, source files and Git history.
- Installed apps and their settings/history/databases or other app data.
- Global Cargo registry, pnpm store and browser caches; other projects use them.
- Whole worktrees, missing-worktree registrations, arbitrary custom target paths.

Ignored does not mean disposable: the output scopes above must contain only
rebuildable output. Do not store owner-authored files or secrets inside them.
There is no scheduled cleanup, arbitrary size cap or automatic old-worktree removal.
At handoff, inspect again and get approval to clear completed native output.
Keep useful shared output only while it is saving the next build real work.

## Reading disk numbers

Inspection reports allocated filesystem blocks and apparent file lengths,
deduplicating hardlinks inside each output. Separate paths can still share
hardlinks, so their totals are not additive. APFS clones and snapshots can retain
blocks after deletion; `du` does not reveal exclusive physical ownership.
Reclaimable figures are estimates, never a promise about the next `df` reading.
The installed application is distinct from the compiled application bundle.

## Lightweight verification

`python3 -B -m unittest discover -s scripts -p 'test_storage.py'` uses throwaway Git repositories and fake child build commands.
It tests dry-run preservation, scoped deletion, dirty/foreign worktrees,
tracked files, symlinks, locks, live-process/open-file refusal, hardlink counting,
shared-cache boundaries and the child environment. It does not compile or install.

Inspection, cleanup and fixture tests intentionally run directly with Python,
not through package-script aliases. This machine's pnpm runner can automatically
install dependencies before running even a Python-only script in a fresh checkout.
Native Tauri commands need an explicit dependency installation first; inspecting
storage never does.
