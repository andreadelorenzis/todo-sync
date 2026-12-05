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
        patches = [mock.patch.object(sync, "pull", self.pi.pull),
                   mock.patch.object(sync, "push", self.pi.push)]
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
        self.run_on("phone", "rm", "1")
        self.run_on("pc", "ls")
        self.assertEqual(self.lines(), ["- [ ] b"])
        with open(os.path.join(self.tmp.name, "pc", "todo.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), ["- [ ] b"])


if __name__ == "__main__":
    unittest.main()
