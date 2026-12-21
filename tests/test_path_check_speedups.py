"""Safety regressions for the O(depth) directory walk and shared-descriptor reads.

The speedups check the ancestor chain once per directory_fd instead of at every
step, read snapshot files through the walk's held folder descriptor, and share
one state-folder descriptor across many read_file calls. Each test swaps a path
component for a symlink and expects the same rejection as before.
"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from omniforge import markdown_privacy as mp, note_path_transaction as tx  # noqa: E402


class DirectoryWalkSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / 'a' / 'b' / 'c').mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def swap_for_link(self, folder, target=None):
        """Move folder aside and leave a symlink in its place."""
        aside = folder.with_name(folder.name + '-real')
        folder.rename(aside)
        folder.symlink_to(target or aside)
        return aside

    def test_static_intermediate_symlink_rejected(self):
        self.swap_for_link(self.root / 'a')
        with self.assertRaises(ValueError):
            mp.directory_fd(self.root / 'a' / 'b' / 'c')

    def test_reads_below_a_symlinked_intermediate_rejected(self):
        (self.root / 'a' / 'b' / 'c' / 'n.md').write_text('x')
        self.swap_for_link(self.root / 'a' / 'b')
        with self.assertRaises(ValueError):
            mp.read_file(self.root / 'a' / 'b' / 'c', 'n.md', 100)
        with self.assertRaises(OSError):
            mp.read_file(self.root, 'a/b/c/n.md', 100)

    @unittest.skipUnless(sys.platform == 'darwin', 'absolute reopen is the macOS branch')
    def test_ancestor_swapped_during_walk_to_same_directory_rejected(self):
        # The fd walk and the absolute reopen agree on identity here, so only
        # the final whole-chain check can see that 'a' became a symlink.
        real_open = os.open
        trigger = str(self.root / 'a' / 'b' / 'c')
        fired = []

        def racing_open(path, *args, **kwargs):
            if path == trigger and not fired:
                fired.append(True)
                self.swap_for_link(self.root / 'a')
            return real_open(path, *args, **kwargs)

        with patch.object(mp.os, 'open', racing_open):
            with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
                mp.directory_fd(self.root / 'a' / 'b' / 'c')
        self.assertTrue(fired)

    @unittest.skipUnless(sys.platform == 'darwin', 'absolute reopen is the macOS branch')
    def test_ancestor_swapped_during_walk_to_other_directory_rejected(self):
        (self.root / 'decoy' / 'b' / 'c').mkdir(parents=True)
        real_open = os.open
        trigger = str(self.root / 'a' / 'b')
        fired = []

        def racing_open(path, *args, **kwargs):
            if path == trigger and not fired:
                fired.append(True)
                self.swap_for_link(self.root / 'a', self.root / 'decoy')
            return real_open(path, *args, **kwargs)

        with patch.object(mp.os, 'open', racing_open):
            with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
                mp.directory_fd(self.root / 'a' / 'b' / 'c')
        self.assertTrue(fired)

    def test_held_directory_reads_cannot_escape_root(self):
        (self.root / 'a' / 'n.md').write_text('inside')
        (self.root / 'outside.md').write_text('outside')
        (self.root / 'a' / 'b' / 'link.md').symlink_to(self.root / 'outside.md')
        with mp.held_directory(self.root / 'a') as fd:
            self.assertEqual(mp.read_file(fd, 'n.md', 100), b'inside')
            for name in ('../outside.md', '/etc/hosts', 'b/../n.md'):
                with self.assertRaises(ValueError):
                    mp.read_file(fd, name, 100)
            with self.assertRaises(OSError):
                mp.read_file(fd, 'b/link.md', 100)
            self.swap_for_link(self.root / 'a' / 'b')
            with self.assertRaises(OSError):
                mp.read_file(fd, 'b/link.md', 100)
            # The borrowed descriptor stays open for later reads.
            self.assertEqual(mp.read_file(fd, 'n.md', 100), b'inside')


class SnapshotSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / 'notes'
        (self.root / 'sub').mkdir(parents=True)
        (self.root / 'sub' / 'one.md').write_text('one')
        (self.root / 'sub' / 'two.md').write_text('two')
        (self.root / 'top.md').write_text('top')

    def tearDown(self):
        self.tmp.cleanup()

    def test_folder_swapped_for_symlink_during_walk_rejected(self):
        real = tx.pinned_file
        fired = []

        def racing(fd, leaf, path):
            if path.parent.name == 'sub' and not fired:
                fired.append(True)
                aside = self.root.parent / 'sub-real'
                (self.root / 'sub').rename(aside)
                (self.root / 'sub').symlink_to(aside)
            return real(fd, leaf, path)

        with patch.object(tx, 'pinned_file', racing):
            with self.assertRaises((ValueError, OSError)):
                tx.snapshot(self.root)
        self.assertTrue(fired)

    def test_deep_ancestor_swapped_to_same_directory_during_walk_rejected(self):
        # Root mtime and file pins stay identical; only the per-folder chain
        # check notices that an ancestor above the root became a symlink.
        outer = self.root.parent / 'outer'
        outer.mkdir()
        self.root.rename(outer / 'notes')
        self.root = outer / 'notes'
        real = tx.pinned_file
        fired = []

        def racing(fd, leaf, path):
            if not fired:
                fired.append(True)
                aside = outer.with_name('outer-real')
                outer.rename(aside)
                outer.symlink_to(aside)
            return real(fd, leaf, path)

        with patch.object(tx, 'pinned_file', racing):
            with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
                tx.snapshot(self.root)
        self.assertTrue(fired)

    def test_file_swapped_for_symlink_after_snapshot_rejected(self):
        expected = tx.snapshot(self.root)
        (self.root / 'sub' / 'one.md').rename(self.root.parent / 'one-real.md')
        (self.root / 'sub' / 'one.md').symlink_to(self.root.parent / 'one-real.md')
        with self.assertRaises(ValueError):
            tx.validate(self.root, expected)

    def test_same_size_content_change_rejected(self):
        expected = tx.snapshot(self.root)
        path = self.root / 'sub' / 'two.md'
        stamp = path.stat()
        path.write_text('TWO')
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            tx.validate(self.root, expected)

    def test_snapshot_pins_match_per_file_reads(self):
        tree = tx.snapshot(self.root)
        for name, pin in tree['files'].items():
            self.assertEqual(tx.file_bytes(self.root, name)[1], pin)


if __name__ == '__main__':
    unittest.main()
