import os
import shutil
import tempfile
import unittest
from unittest import mock

from platzmacher import core


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "Bilder")
        os.mkdir(self.root)
        env = mock.patch.dict(os.environ, PLATZMACHER_DATA=os.path.join(self.tmp, "data"))
        env.start()
        self.addCleanup(env.stop)

    def write(self, rel, data=b"inhalt", mtime=None):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(core.long_path(os.path.dirname(path)), exist_ok=True)
        with open(core.long_path(path), "wb") as fh:
            fh.write(data)
        if mtime:
            os.utime(core.long_path(path), (mtime, mtime))
        return path

    def read(self, path):
        with open(core.long_path(path), "rb") as fh:
            return fh.read()

    def scan(self):
        return core.scan(self.root, protected=())

    def snapshot(self):
        return {os.path.relpath(os.path.join(d, f), self.root): self.read(os.path.join(d, f))
                for d, _, files in os.walk(self.root) for f in files}


class ScanTests(Base):
    def test_finds_copy_across_folders_regardless_of_name(self):
        a = self.write("Ordner 11/strand.jpg", mtime=1000)
        b = self.write("Ordner 23/anders.dat", mtime=2000)
        self.write("Ordner 5/gleich gross.jpg", b"INHALT")
        result = self.scan()
        self.assertEqual([[f.path for f in g.files] for g in result.groups], [[a, b]])
        self.assertEqual(result.groups[0].keep.path, a)
        self.assertEqual([os.path.basename(f) for f in result.folders], ["Ordner 5", "Ordner 11", "Ordner 23"])

    def test_difference_only_in_the_middle_is_no_duplicate(self):
        data = bytearray(os.urandom(500_000))
        self.write("a.bin", data)
        data[250_000] ^= 1
        self.write("b.bin", data)
        self.assertEqual(self.scan().groups, [])

    def test_skips_duplicates_folder_empty_files_and_hardlinks(self):
        a = self.write("a.jpg")
        self.write("Duplicates/a.jpg")
        self.write("leer1.txt", b"")
        self.write("leer2.txt", b"")
        os.link(a, os.path.join(self.root, "link.jpg"))
        self.assertEqual(self.scan().groups, [])

    def test_does_not_follow_junctions(self):
        self.write("a.jpg")
        outside = os.path.join(self.tmp, "aussen")
        os.mkdir(outside)
        with open(os.path.join(outside, "a.jpg"), "wb") as fh:
            fh.write(b"inhalt")
        import _winapi
        _winapi.CreateJunction(outside, os.path.join(self.root, "verweis"))
        self.assertEqual(self.scan().groups, [])

    def test_scan_changes_nothing(self):
        self.write("x/a.jpg")
        self.write("y/a.jpg")
        before = self.snapshot()
        self.scan()
        self.assertEqual(self.snapshot(), before)

    def test_refuses_protected_folder_and_cancels(self):
        with self.assertRaises(ValueError):
            core.scan(os.environ["WINDIR"])
        with self.assertRaises(core.Cancelled):
            core.scan(self.root, cancelled=lambda: True, protected=())

    def test_suggestion_prefers_original_name_over_age(self):
        self.write("bild (1).jpg", mtime=1000)
        self.write("bild - Kopie.jpg", mtime=1000)
        original = self.write("bild.jpg", mtime=9000)
        self.assertEqual(self.scan().groups[0].keep.path, original)


class ActionTests(Base):
    def move_all(self, result):
        batch = core.MoveBatch()
        return [batch.move(f, g.keep) for g in result.groups for f in g.copies]

    def test_move_goes_to_own_folder_and_undo_restores_everything(self):
        self.write("Urlaub/bild.jpg", mtime=2000)
        self.write("Backup/bild.jpg", mtime=1000)
        self.write("Urlaub/tief/bild.jpg", mtime=3000)
        before = self.snapshot()
        moved = self.move_all(self.scan())
        self.assertEqual(sorted(os.path.relpath(m, self.root) for m in moved),
                         [r"Urlaub\duplicates\bild.jpg", r"Urlaub\tief\duplicates\bild.jpg"])
        self.assertEqual(self.scan().groups, [])
        journal, n = core.last_undoable()
        self.assertEqual(n, 2)
        self.assertEqual(core.undo(journal), (2, []))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.exists(os.path.join(self.root, "Urlaub", "duplicates")))
        self.assertIsNone(core.last_undoable())

    def test_move_never_overwrites(self):
        self.write("a/b.jpg", mtime=1000)
        self.write("c/b.jpg", mtime=2000)
        other = self.write("c/duplicates/b.jpg", b"etwas anderes")
        moved = self.move_all(self.scan())
        self.assertTrue(moved[0].endswith("b (2).jpg"))
        self.assertEqual(self.read(other), b"etwas anderes")

    def test_undo_never_overwrites(self):
        self.write("a/b.jpg", mtime=1000)
        src = self.write("c/b.jpg", mtime=2000)
        self.move_all(self.scan())
        self.write("c/b.jpg", b"neu")
        restored, notes = core.undo(core.last_undoable()[0])
        self.assertEqual((restored, len(notes)), (1, 1))
        self.assertEqual(self.read(src), b"neu")
        self.assertEqual(self.read(src.replace("b.jpg", "b (2).jpg")), b"inhalt")

    def test_refuses_when_content_changed_or_keeper_is_gone(self):
        keep = self.write("a/b.jpg", mtime=1000)
        copy = self.write("c/b.jpg", mtime=2000)
        g = self.scan().groups[0]
        self.write("c/b.jpg", b"INHALT")
        with self.assertRaises(core.UnsafeAction):
            core.MoveBatch().move(g.copies[0], g.keep)
        self.write("c/b.jpg")
        os.remove(keep)
        with self.assertRaises(core.UnsafeAction):
            core.MoveBatch().move(g.copies[0], g.keep)
        self.assertEqual(self.read(copy), b"inhalt")

    def test_group_always_keeps_one(self):
        self.write("a.jpg", mtime=1000)
        self.write("b.jpg", mtime=2000)
        g = self.scan().groups[0]
        old, new = g.keep, g.copies[0]
        with self.assertRaises(core.UnsafeAction):
            g.remove(old)
        g.set_keep(new)
        self.assertEqual(g.copies, [old])
        g.toggle_also_keep(old)
        self.assertEqual(g.copies, [])

    def test_crash_after_rename_is_still_undoable(self):
        self.write("a/b.jpg", mtime=1000)
        self.write("c/b.jpg", mtime=2000)
        before = self.snapshot()
        real = core.MoveBatch._log

        def crash(batch, record):
            if "done" in record:
                raise KeyboardInterrupt
            real(batch, record)

        with mock.patch.object(core.MoveBatch, "_log", crash), self.assertRaises(KeyboardInterrupt):
            self.move_all(self.scan())
        core.undo(core.last_undoable()[0])
        self.assertEqual(self.snapshot(), before)

    def test_very_long_paths(self):
        deep = "/".join(["ordner" * 8] * 7)
        self.write("a.jpg", mtime=1000)
        self.write(deep + "/a.jpg", mtime=2000)
        self.assertEqual(len(self.move_all(self.scan())), 1)
        self.assertEqual(core.undo(core.last_undoable()[0])[0], 1)
        shutil.rmtree(core.long_path(self.root))


if __name__ == "__main__":
    unittest.main()
