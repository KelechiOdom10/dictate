import argparse
import contextlib
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


OUTPUTS = {
    "native": ("src-tauri/target",),
    "frontend": ("dist", "site/dist", "site/.astro"),
    "dependencies": ("node_modules", "site/node_modules"),
}
ROOT = Path(__file__).resolve().parents[1]


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def common_dir(repo):
    return Path(
        run("git", "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=repo)
    ).resolve()


def cache_dir(repo):
    key = hashlib.sha256(os.fsencode(common_dir(repo))).hexdigest()[:16]
    base = (
        Path.home() / "Library/Caches"
        if sys.platform == "darwin"
        else Path.home() / ".cache"
    )
    return base / "dictate-builds" / key


def worktrees(repo):
    output = subprocess.check_output(
        ["git", "worktree", "list", "--porcelain", "-z"], cwd=repo
    )
    return [
        Path(os.fsdecode(field[len(b"worktree ") :])).resolve()
        for field in output.split(b"\0")
        if field.startswith(b"worktree ")
    ]


def paths_for(repo, worktree, kind):
    if kind == "shared":
        return [cache_dir(repo) / "target"]
    return [worktree / name for name in OUTPUTS[kind]]


def sizes(path):
    seen = set()
    allocated = apparent = 0
    for base, _, files in os.walk(path, followlinks=False):
        for item in [Path(base)] + [Path(base) / name for name in files]:
            stat = item.lstat()
            identity = (stat.st_dev, stat.st_ino)
            if identity not in seen:
                allocated += stat.st_blocks * 512
                if not item.is_dir():
                    apparent += stat.st_size
                seen.add(identity)
    return allocated, apparent


def validate(repo, worktree, kind):
    registered = worktrees(repo)
    if worktree not in registered or not worktree.is_dir():
        raise ValueError("Select an existing registered worktree of this clone.")
    checked = registered if kind == "shared" else [worktree]
    for tree in checked:
        if tree.is_dir() and run(
            "git", "status", "--porcelain", "--untracked-files=all", cwd=tree
        ):
            raise ValueError(f"Worktree has owner edits or untracked files: {tree}")
    paths = paths_for(repo, worktree, kind)
    for path in paths:
        if path.is_symlink() or path.resolve() != path.absolute():
            raise ValueError(f"Refusing symlinked output: {path}")
        if path.exists() and not path.is_dir():
            raise ValueError(f"Output is not a directory: {path}")
        for tree in checked:
            if tree.is_dir():
                tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=tree)
                if any(
                    (tree / os.fsdecode(name)).is_relative_to(path)
                    for name in tracked.split(b"\0")
                    if name
                ):
                    raise ValueError(f"Output contains tracked files: {path}")
    return paths


def assert_quiet(paths):
    process_list = run("ps", "-axo", "pid=,comm=,args=")
    pattern = re.compile(
        r"(^|[/\s])(cargo|rustc|rustdoc|tauri|vite|vitest|playwright)([\s/.]|$)"
    )
    installer = re.compile(
        r"(^|[/\s])(pnpm|npm|yarn|bun)\s+.*\b(install|add|update|remove)\b"
    )
    for line in process_list.splitlines():
        pid, command = line.strip().split(None, 1)
        if int(pid) != os.getpid() and (
            pattern.search(command) or installer.search(command)
        ):
            raise ValueError(
                f"Build/test process is active; stop it before cleanup (PID {pid})."
            )
    result = subprocess.run(["lsof", "-n", "-F", "pn"], capture_output=True, text=True)
    if result.returncode != 0 or result.stderr:
        raise ValueError("Cannot establish open-file safety with lsof; refusing cleanup.")
    pid = ""
    for line in result.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("n") and line[1:].startswith("/"):
            opened = Path(line[1:])
            if any(opened == path or path in opened.parents for path in paths):
                raise ValueError(f"Output is open by PID {pid}: {opened}")


@contextlib.contextmanager
def lock(repo):
    cache = cache_dir(repo)
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "build.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(
                "Another wrapped build or cleanup holds this clone's storage lock."
            )
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def inspect(repo):
    usage = shutil.disk_usage(repo)
    print(f"Free: {usage.free / 2**30:.2f} GiB")
    print(f"Managed shared target: {cache_dir(repo) / 'target'}")
    print(f"CARGO_TARGET_DIR override: {os.environ.get('CARGO_TARGET_DIR', '(unset)')}")
    seen = set()
    for tree in worktrees(repo):
        if not tree.is_dir():
            print(f"Missing registered worktree (not removed): {tree}")
            continue
        state = "dirty" if run("git", "status", "--porcelain", cwd=tree) else "clean"
        print(f"\n{tree} [{state}]")
        for kind in (*OUTPUTS, "shared"):
            for path in paths_for(repo, tree, kind):
                if path in seen or (not path.exists() and not path.is_symlink()):
                    continue
                seen.add(path)
                if path.is_symlink() or path.resolve() != path.absolute():
                    print(f"  {kind}: {path} [symlink; protected]")
                    continue
                allocated, apparent = sizes(path)
                print(
                    f"  {kind}: {allocated / 2**30:.3f} GiB allocated, "
                    f"{apparent / 2**30:.3f} GiB apparent: {path}"
                )
    print("\nPer-path totals deduplicate hardlinks only within that path; do not sum blindly.")
    print(
        "Root target/, release/, Git, models, app data and global package caches "
        "are never cleaned."
    )


def clean(repo, worktree, kind, apply):
    paths = validate(repo, worktree, kind)
    for path in paths:
        if path.exists():
            allocated, _ = sizes(path)
            action = "SELECTED FOR DELETION" if apply else "WOULD DELETE"
            print(f"{action} {allocated / 2**30:.3f} GiB: {path}")
    if not apply:
        print("Dry run only. Re-run with --apply after approval and with all builds stopped.")
        return
    with lock(repo):
        paths = validate(repo, worktree, kind)
        assert_quiet(paths)
        for path in paths:
            if path.exists():
                shutil.rmtree(path)


def build(repo, command):
    if command == ["release"]:
        command = ["bash", str(repo / "scripts/make-release.sh")]
    elif not command or command[0] not in ("cargo", "tauri"):
        raise ValueError("Build wrapper accepts cargo, tauri or release only.")
    with lock(repo):
        env = os.environ.copy()
        env.setdefault("CARGO_TARGET_DIR", str(cache_dir(repo) / "target"))
        env.setdefault("CARGO_INCREMENTAL", "0")
        print(
            f"Native target: {env['CARGO_TARGET_DIR']} "
            f"(incremental={env['CARGO_INCREMENTAL']})",
            flush=True,
        )
        return subprocess.call(command, cwd=repo, env=env)


def main():
    parser = argparse.ArgumentParser(
        description="Inspect, explicitly clean, or reuse Dictate build output."
    )
    parser.add_argument("--repo", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("inspect")
    commands.add_parser("path")
    cleaner = commands.add_parser("clean")
    cleaner.add_argument("--worktree", required=True, type=Path)
    cleaner.add_argument("--kind", required=True, choices=(*OUTPUTS, "shared"))
    cleaner.add_argument("--apply", action="store_true")
    builder = commands.add_parser("build")
    builder.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    repo = args.repo.resolve()
    try:
        if args.action == "inspect":
            inspect(repo)
        elif args.action == "path":
            print(cache_dir(repo) / "target")
        elif args.action == "clean":
            clean(repo, args.worktree.absolute(), args.kind, args.apply)
        else:
            return build(repo, args.command)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
