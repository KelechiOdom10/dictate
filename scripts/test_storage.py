import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location("storage", Path(__file__).with_name("storage.py"))
storage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(storage)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.repo / ".git/info/exclude").write_text(
            "src-tauri/target/\nnode_modules/\ndist/\nsite/dist/\nsite/.astro/\nsite/node_modules/\n"
        )
        self.env = patch.dict(os.environ, {"HOME": str(self.root)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.output = self.repo / "src-tauri/target"
        self.output.mkdir(parents=True)
        (self.output / "artifact").write_text("rebuildable")
        self.capture = contextlib.redirect_stdout(io.StringIO())
        self.capture.__enter__()
        self.addCleanup(self.capture.__exit__, None, None, None)

    def test_dry_run_preserves_files_and_creates_no_cache(self):
        storage.clean(self.repo, self.repo, "native", False)
        self.assertTrue((self.output / "artifact").exists())
        self.assertFalse(storage.cache_dir(self.repo).exists())

    def test_apply_deletes_only_selected_output(self):
        for name in ["models/model.bin", "target/owner-note", "release/key.pem", "source.rs"]:
            path = self.repo / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("keep")
        with (self.repo / ".git/info/exclude").open("a") as handle:
            handle.write("models/\ntarget/\nrelease/\nsource.rs\n")
        with patch.object(storage, "assert_quiet"):
            storage.clean(self.repo, self.repo, "native", True)
        self.assertFalse(self.output.exists())
        for name in ["models/model.bin", "target/owner-note", "release/key.pem", "source.rs"]:
            self.assertEqual((self.repo / name).read_text(), "keep")

    def test_dirty_worktree_blocks_even_preview(self):
        (self.repo / "owner-edit").write_text("keep")
        with self.assertRaisesRegex(ValueError, "owner edits"):
            storage.clean(self.repo, self.repo, "native", False)
        self.assertTrue(self.output.exists())

    def test_symlink_root_and_symlink_parent_are_protected(self):
        with (self.repo / ".git/info/exclude").open("a") as handle:
            handle.write("node_modules\nsite\n")
        for relative in ["node_modules", "site"]:
            with self.subTest(relative=relative):
                path = self.repo / relative
                path.symlink_to(self.root, target_is_directory=True)
                with self.assertRaisesRegex(ValueError, "symlink"):
                    storage.validate(self.repo, self.repo, "dependencies")
                path.unlink()

    def test_unregistered_checkout_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "registered"):
            storage.validate(self.repo, self.root, "native")

    def test_tracked_output_is_rejected(self):
        subprocess.run(["git", "-C", str(self.repo), "add", "-f", "src-tauri/target/artifact"], check=True)
        with patch.object(storage, "run", side_effect=lambda *args, **kw:
                          "" if args[:2] == ("git", "status") else
                          subprocess.check_output(args, cwd=kw.get("cwd"), text=True).strip()):
            with self.assertRaisesRegex(ValueError, "tracked"):
                storage.validate(self.repo, self.repo, "native")

    def test_lock_blocks_other_builds_and_cleanup(self):
        with storage.lock(self.repo):
            with self.assertRaisesRegex(ValueError, "lock"):
                with storage.lock(self.repo):
                    self.fail("second lock acquired")
            with self.assertRaisesRegex(ValueError, "lock"):
                storage.clean(self.repo, self.repo, "native", True)
        self.assertTrue(self.output.exists())

    def test_live_build_blocks_deletion(self):
        with patch.object(storage, "run", return_value="123 /usr/bin/cargo cargo test"):
            with self.assertRaisesRegex(ValueError, "PID 123"):
                storage.assert_quiet([self.output])

    def test_dependency_install_blocks_deletion(self):
        with patch.object(storage, "run", return_value="123 /usr/bin/node pnpm install"):
            with self.assertRaisesRegex(ValueError, "PID 123"):
                storage.assert_quiet([self.output])

    def test_open_file_blocks_deletion(self):
        result = subprocess.CompletedProcess([], 0, f"p456\nn{self.output}/artifact\n", "")
        with patch.object(storage, "run", return_value=""), patch.object(
            storage.subprocess, "run", return_value=result
        ):
            with self.assertRaisesRegex(ValueError, "PID 456"):
                storage.assert_quiet([self.output])

    def test_failed_open_file_check_fails_closed(self):
        result = subprocess.CompletedProcess([], 1, "", "permission denied")
        with patch.object(storage, "run", return_value=""), patch.object(
            storage.subprocess, "run", return_value=result
        ):
            with self.assertRaisesRegex(ValueError, "refusing"):
                storage.assert_quiet([self.output])

    def test_shared_cleanup_does_not_follow_override(self):
        with patch.dict(os.environ, {"CARGO_TARGET_DIR": str(self.root / "owner-data")}):
            self.assertEqual(
                storage.paths_for(self.repo, self.repo, "shared"),
                [storage.cache_dir(self.repo) / "target"],
            )

    def test_shared_cleanup_checks_other_worktree_edits(self):
        other = self.root / "other"
        other.mkdir()
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        (other / "owner-edit").write_text("keep")
        with patch.object(storage, "worktrees", return_value=[self.repo, other]):
            with self.assertRaisesRegex(ValueError, "owner edits"):
                storage.validate(self.repo, self.repo, "shared")

    def test_symlink_inside_output_does_not_delete_destination(self):
        outside = self.root / "owner-data"
        outside.write_text("keep")
        (self.output / "link").symlink_to(outside)
        with patch.object(storage, "assert_quiet"):
            storage.clean(self.repo, self.repo, "native", True)
        self.assertEqual(outside.read_text(), "keep")

    def test_size_counts_a_hardlink_once(self):
        original = self.output / "artifact"
        before = storage.sizes(self.output)
        os.link(original, self.output / "duplicate")
        self.assertEqual(storage.sizes(self.output), before)

    def test_build_environment_at_real_child_boundary(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        cargo = bin_dir / "cargo"
        cargo.write_text(
            "#!/usr/bin/env python3\nimport json, os\n"
            "print(json.dumps({key: os.environ[key] for key in "
            "['CARGO_TARGET_DIR', 'CARGO_INCREMENTAL']}))\n"
        )
        cargo.chmod(0o755)
        with patch.dict(os.environ, {"PATH": f"{bin_dir}:{os.environ['PATH']}"}):
            os.environ.pop("CARGO_TARGET_DIR", None)
            os.environ.pop("CARGO_INCREMENTAL", None)
            result = subprocess.run(
                ["/usr/bin/python3", "-B", str(Path(storage.__file__)),
                 "--repo", str(self.repo), "build", "cargo", "--version"],
                check=True, capture_output=True, text=True,
            )
            environment = json.loads(result.stdout.splitlines()[-1])
            self.assertEqual(environment["CARGO_TARGET_DIR"], str(storage.cache_dir(self.repo) / "target"))
            self.assertEqual(environment["CARGO_INCREMENTAL"], "0")
            with patch.dict(os.environ, {"CARGO_TARGET_DIR": str(self.root / "custom"), "CARGO_INCREMENTAL": "1"}):
                result = subprocess.run(
                    ["/usr/bin/python3", "-B", str(Path(storage.__file__)),
                     "--repo", str(self.repo), "build", "cargo", "--version"],
                    check=True, capture_output=True, text=True,
                )
                environment = json.loads(result.stdout.splitlines()[-1])
                self.assertEqual(environment["CARGO_TARGET_DIR"], str(self.root / "custom"))
                self.assertEqual(environment["CARGO_INCREMENTAL"], "1")

    def test_real_clean_cli_dry_run_and_apply(self):
        command = ["/usr/bin/python3", "-B", storage.__file__, "--repo", str(self.repo),
                   "clean", "--worktree", str(self.repo), "--kind", "native"]
        subprocess.run(command, check=True, capture_output=True)
        self.assertTrue(self.output.exists())
        subprocess.run(command + ["--apply"], check=True, capture_output=True)
        self.assertFalse(self.output.exists())

    def test_running_wrapped_child_holds_lock_and_blocks_cleanup(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        cargo = bin_dir / "cargo"
        cargo.write_text(
            "#!/usr/bin/env python3\nimport sys\n"
            "print('ready', flush=True)\nsys.stdin.readline()\n"
        )
        cargo.chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}:{env['PATH']}"
        child = subprocess.Popen(
            ["/usr/bin/python3", "-B", storage.__file__, "--repo", str(self.repo),
             "build", "cargo"],
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )
        try:
            self.assertIn("Native target:", child.stdout.readline())
            self.assertEqual(child.stdout.readline().strip(), "ready")
            with self.assertRaisesRegex(ValueError, "lock"):
                storage.clean(self.repo, self.repo, "native", True)
            with self.assertRaisesRegex(ValueError, "process is active"):
                storage.assert_quiet([self.output])
        finally:
            child.communicate("\n", timeout=5)
        self.assertEqual(child.returncode, 0)
        self.assertTrue(self.output.exists())


if __name__ == "__main__":
    unittest.main()
