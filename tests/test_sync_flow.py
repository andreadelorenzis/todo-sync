"""Simula due dispositivi che condividono lo stesso Pi (ssh finto)."""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from todo_sync import cli, sync


class FakePi:
    def __init__(self):
        self.text = ""
        self.online = True

    def pull(self, remote):
        return self.text if self.online else None

    def push(self, remote, text):
        if not self.online:
            return False
        self.text = text
        return True


class SyncFlowTest(unittest.TestCase):
    def setUp(self):
        self.pi = FakePi()
        self.tmp = tempfile.TemporaryDirectory()
        # la sync "in background" qui gira subito, nello stesso processo
        patches = [mock.patch.object(sync, "pull", self.pi.pull),
                   mock.patch.object(sync, "push", self.pi.push),
                   mock.patch.object(cli, "start_background_sync", cli.sync_worker)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def run_on(self, device, *argv):
        env = {"TODO_HOME": os.path.join(self.tmp.name, device)}
        with mock.patch.dict(os.environ, env), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return cli.main(list(argv))

    def lines(self):
        return self.pi.text.splitlines()

    def test_two_devices_one_offline(self):
        self.run_on("pc", "add", "spesa")
        self.run_on("phone", "ls")  # il telefono scarica la lista
        self.pi.online = False
        self.run_on("pc", "add", "solo pc")          # resta in locale
        self.pi.online = True
        self.run_on("phone", "add", "solo telefono")
        self.run_on("phone", "done", "1")
        self.run_on("pc", "sync")
        self.assertEqual(self.lines(), ["- [x] spesa", "- [ ] solo pc", "- [ ] solo telefono"])
        self.run_on("phone", "sync")
        with open(os.path.join(self.tmp.name, "phone", "todo.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), self.lines())

    def test_remote_delete_propagates(self):
        self.run_on("pc", "add", "a")
        self.run_on("pc", "add", "b")
        self.run_on("phone", "ls")  # i numeri si riferiscono all'ultima lista vista
        self.run_on("phone", "rm", "1")
        self.run_on("pc", "ls")
        self.assertEqual(self.lines(), ["- [ ] b"])
        with open(os.path.join(self.tmp.name, "pc", "todo.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), ["- [ ] b"])

    def test_numbers_refer_to_list_shown(self):
        """`todo ls` mostra [a, b]; la sync in background aggiunge una riga in cima:
        `todo rm 2` deve eliminare b (quello visto), non a."""
        self.run_on("pc", "add", "a")
        self.run_on("pc", "add", "b")
        self.pi.text = "- [ ] dal telefono\n- [ ] a\n- [ ] b\n"
        self.run_on("pc", "ls")  # stampa [a, b], poi la sync porta "dal telefono"
        self.run_on("pc", "rm", "2")
        self.assertEqual(self.lines(), ["- [ ] dal telefono", "- [ ] a"])

    def test_sync_during_editing_is_not_lost(self):
        self.run_on("pc", "add", "a")
        self.pi.text = "- [ ] a\n- [ ] dal telefono\n"

        def fake_editor(cmd):
            path = cmd[-1]
            with open(path, "a", encoding="utf-8") as f:
                f.write("- [ ] scritto nell'editor\n")
            self.run_on("pc", "sync")  # una sync arriva mentre l'editor è aperto

        with mock.patch.object(cli.subprocess, "call", fake_editor):
            self.run_on("pc")
        self.assertEqual(sorted(self.lines()), ["- [ ] a", "- [ ] dal telefono", "- [ ] scritto nell'editor"])

    def test_offline_warning_in_ls(self):
        self.pi.online = False
        self.run_on("pc", "add", "x")
        env = {"TODO_HOME": os.path.join(self.tmp.name, "pc")}
        err = io.StringIO()
        with mock.patch.dict(os.environ, env), redirect_stdout(io.StringIO()), redirect_stderr(err):
            cli.main(["--no-sync", "ls"])
        self.assertIn("non sincronizzato", err.getvalue())


if __name__ == "__main__":
    unittest.main()
