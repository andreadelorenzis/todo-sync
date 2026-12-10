"""Simula due dispositivi che condividono lo stesso Pi (ssh finto)."""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from todo_planner import cli, sync


class FakePi:
    """Server finto con la stessa interfaccia di sync.pull/sync.push.
    `version` fa da impronta: cambia a ogni scrittura."""

    def __init__(self):
        self.text = ""
        self.meta = {}
        self.version = 0
        self.online = True
        self.before_push = None  # funzione chiamata appena prima di un push

    def set_text(self, text):
        self.text = text
        self.version += 1

    def pull(self, remote):
        if not self.online:
            return None
        return self.text, dict(self.meta), self.version

    def push(self, remote, text, meta, token):
        if not self.online:
            return "error"
        if self.before_push:
            hook, self.before_push = self.before_push, None
            hook()
        if token != self.version:
            return "changed"
        self.text, self.meta = text, meta
        self.version += 1
        return "ok"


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
        # il PC ha solo aggiunto: la sua riga va dopo la zona modificata dal telefono
        self.assertEqual(self.lines(), ["- [x] spesa", "- [ ] solo telefono", "- [ ] solo pc"])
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
        self.pi.set_text("- [ ] dal telefono\n- [ ] a\n- [ ] b\n")
        self.run_on("pc", "ls")  # stampa [a, b], poi la sync porta "dal telefono"
        self.run_on("pc", "rm", "2")
        self.assertEqual(self.lines(), ["- [ ] dal telefono", "- [ ] a"])

    def test_sync_during_editing_is_not_lost(self):
        self.run_on("pc", "add", "a")
        self.pi.set_text("- [ ] a\n- [ ] dal telefono\n")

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

    def test_simultaneous_sync_does_not_lose_changes(self):
        """Il telefono sincronizza mentre il PC è tra pull e push: il push del PC
        viene rifiutato, il PC riscarica e unisce. Nessuna modifica persa."""
        self.run_on("pc", "add", "comune")
        self.run_on("phone", "ls")
        self.pi.before_push = lambda: self.run_on("phone", "add", "dal telefono")
        self.run_on("pc", "add", "dal pc")
        self.assertEqual(sorted(self.lines()), ["- [ ] comune", "- [ ] dal pc", "- [ ] dal telefono"])
        with open(os.path.join(self.tmp.name, "pc", "todo.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), self.lines())
        # la sincronizzazione successiva del telefono non deve cancellare "dal pc"
        self.run_on("phone", "sync")
        self.assertIn("- [ ] dal pc", self.lines())

    def test_offline_edit_same_line_newest_wins(self):
        self.run_on("pc", "add", "pane")
        self.run_on("phone", "ls")
        self.pi.online = False
        with mock.patch("todo_planner.merge.time.time", return_value=1000):
            self.run_on("pc", "edit", "1", "pane e burro")
        with mock.patch("todo_planner.merge.time.time", return_value=2000):
            self.run_on("phone", "edit", "1", "pane integrale")
        self.pi.online = True
        self.run_on("phone", "sync")
        self.run_on("pc", "sync")
        self.assertEqual(self.lines(), ["- [ ] pane integrale"])
        self.run_on("phone", "sync")
        with open(os.path.join(self.tmp.name, "phone", "todo.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), ["- [ ] pane integrale"])

    def test_insert_above_and_edit_example(self):
        """L'esempio discusso: PC aggiunge 'latte' sopra, telefono modifica 'pane'."""
        self.run_on("pc", "add", "pane")
        self.run_on("pc", "add", "succo")
        self.run_on("phone", "ls")
        self.pi.online = False
        pc_file = os.path.join(self.tmp.name, "pc", "todo.txt")
        with open(pc_file, "w", encoding="utf-8") as f:   # come se l'avessi fatto in nano
            f.write("- [ ] latte\n- [ ] pane\n- [ ] succo\n")
        self.run_on("phone", "edit", "1", "pane integrale")
        self.pi.online = True
        self.run_on("phone", "sync")
        self.run_on("pc", "sync")
        self.assertEqual(self.lines(), ["- [ ] latte", "- [ ] pane integrale", "- [ ] succo"])


if __name__ == "__main__":
    unittest.main()
