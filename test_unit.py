"""Unit tests that need no tmux. Run: python3 test_unit.py"""
import importlib.machinery
import importlib.util
import contextlib
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader("babysitter", os.path.join(HERE, "babysitter"))
_spec = importlib.util.spec_from_loader("babysitter", _loader)
b = importlib.util.module_from_spec(_spec)
_loader.exec_module(b)


def _read(p):
    with open(p) as f:
        return f.read()


class Classify(unittest.TestCase):
    def c(self, screen, kind=None):
        return b.classify(screen, kind or b.GENERIC_KIND, 15)

    def test_idle_prompt(self):
        self.assertEqual(self.c("some output\n> "), "idle")

    def test_busy_beats_error(self):
        self.assertEqual(self.c("error: old\nthinking...\n"), "busy")

    def test_permission_beats_busy(self):
        self.assertEqual(self.c("running\nAllow this command? (y/n)\n"), "waiting")

    def test_error(self):
        self.assertEqual(self.c("Traceback (most recent call last):\n"), "errored")

    def test_unknown(self):
        self.assertEqual(self.c("just some text\n"), "unknown")

    def test_only_tail_is_looked_at(self):
        screen = "Error: long ago\n" + "\n".join("line %d" % i for i in range(30)) + "\n> "
        self.assertEqual(self.c(screen), "idle")

    def test_empty_screen(self):
        self.assertEqual(self.c(""), "unknown")


class Fingerprint(unittest.TestCase):
    def test_no_ignore_sees_every_change(self):
        k = {}
        self.assertNotEqual(b.fingerprint("working 1s", k), b.fingerprint("working 2s", k))

    def test_ignore_blanks_a_ticking_counter(self):
        k = {"ignore": [r"\d+s\b"]}
        self.assertEqual(b.fingerprint("working 1s", k), b.fingerprint("working 2s", k))
        self.assertNotEqual(b.fingerprint("working 1s", k), b.fingerprint("done 1s", k))


class Resume(unittest.TestCase):
    def test_resume_removes_marker_and_resets_errors(self):
        with tempfile.TemporaryDirectory() as d:
            st = {"state_dir": d}
            panes = [{"name": "a"}]
            open(os.path.join(d, "a.paused"), "w").close()
            b.save_state(d, "a", {"errors": 3, "hash": "x"})
            self.assertEqual(b.resume(st, panes, "a"), 0)
            self.assertFalse(os.path.exists(os.path.join(d, "a.paused")))
            self.assertEqual(b.load_state(d, "a"), {"errors": 0, "hash": "x"})

    def test_resume_unknown_pane_exits(self):
        with self.assertRaises(SystemExit):
            b.resume({"state_dir": "/nonexistent"}, [{"name": "a"}], "zzz")


class Status(unittest.TestCase):
    def test_status_table(self):
        with tempfile.TemporaryDirectory() as d:
            st = {"state_dir": d}
            panes = [{"name": "a"}, {"name": "b"}, {"name": "c"}]
            b.save_state(d, "a", {"state": "busy", "checked": 100.0, "unchanged": 2})
            b.save_state(d, "b", {"state": "errored", "checked": 90.0, "errors": 2})
            open(os.path.join(d, "b.paused"), "w").close()
            lines = b.status_lines(st, panes, now=130.0)
            self.assertIn("busy", lines[1])
            self.assertIn("30s ago", lines[1])
            self.assertIn("unchanged 2", lines[1])
            self.assertIn("paused", lines[2])
            self.assertIn("errors 2", lines[2])
            self.assertIn("never", lines[3])


class Notify(unittest.TestCase):
    def tearDown(self):
        b.NOTIFY = []

    def test_notify_gets_the_alert_as_last_argument(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "got.txt")
            b.NOTIFY = [sys.executable, "-c",
                        "import sys; open(sys.argv[1], 'w').write(sys.argv[2])", out]
            b.alert("a: stalled")
            self.assertEqual(_read(out), "ALERT a: stalled")

    def test_a_missing_notify_program_does_not_crash(self):
        b.NOTIFY = ["/nonexistent/notifier"]
        b.alert("a: stalled")


class IdleStarvation(unittest.TestCase):
    def run_checks(self, n, queue_text):
        class Args:
            dry_run = False
            verbose = False
        with tempfile.TemporaryDirectory() as d:
            q = os.path.join(d, "q.txt")
            with open(q, "w") as f:
                f.write(queue_text)
            st = dict(b.DEFAULTS, state_dir=d, idle_alert_checks=2, send_delay=0)
            kinds = {"generic": b.GENERIC_KIND}
            pane = {"name": "a", "target": "x:0", "kind": "generic", "queue": q}
            old_cap, old_send = b.capture, b.send
            b.capture, b.send = lambda st, t: "done\n> ", lambda *a: None
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    for _ in range(n):
                        b.check_pane(st, kinds, pane, Args)
            finally:
                b.capture, b.send = old_cap, old_send
            return buf.getvalue()

    def test_alert_once_after_limit_with_empty_queue(self):
        out = self.run_checks(4, "")
        self.assertEqual(out.count("idle with an empty queue"), 1)

    def test_no_alert_before_limit(self):
        self.assertNotIn("ALERT", self.run_checks(1, ""))

    def test_no_alert_while_queue_has_work(self):
        self.assertNotIn("idle with an empty queue", self.run_checks(3, "a\nb\nc\n"))


class BuildValidation(unittest.TestCase):
    base = {"settings": {"socket": "s"}, "panes": [{"name": "a", "target": "s:0"}]}

    def test_bad_regex_is_reported_at_startup(self):
        cfg = dict(self.base, kinds={"k": {"idle": ["(unclosed"]}})
        with self.assertRaises(SystemExit):
            b.build(cfg)

    def test_good_config_builds(self):
        st, kinds, panes = b.build(dict(self.base))
        self.assertEqual(panes[0]["kind"], "generic")

    def test_unknown_kind_is_refused(self):
        cfg = {"settings": {"socket": "s"}, "panes": [{"name": "a", "target": "s:0", "kind": "nope"}]}
        with self.assertRaises(SystemExit):
            b.build(cfg)

    def test_no_socket_is_refused(self):
        with self.assertRaises(SystemExit):
            b.build({"panes": [{"name": "a", "target": "s:0"}]})


class ResolvePaths(unittest.TestCase):
    def test_relative_paths_follow_the_config_dir(self):
        cfg = {"settings": {"socket": "s", "socket_path": "run/tmux.sock"},
               "panes": [{"name": "a", "target": "s:0", "queue": "queues/a.txt"},
                         {"name": "b", "target": "s:1", "queue": "/abs/b.txt"},
                         {"name": "c", "target": "s:2"}]}
        out = b.resolve_paths(cfg, "/cfg/dir")
        self.assertEqual(out["settings"]["state_dir"], "/cfg/dir/.babysitter-state")
        self.assertEqual(out["settings"]["socket_path"], "/cfg/dir/run/tmux.sock")
        self.assertEqual(out["panes"][0]["queue"], "/cfg/dir/queues/a.txt")
        self.assertEqual(out["panes"][1]["queue"], "/abs/b.txt")
        self.assertNotIn("queue", out["panes"][2])

    def test_absolute_state_dir_is_kept(self):
        out = b.resolve_paths({"settings": {"state_dir": "/var/x"}}, "/cfg")
        self.assertEqual(out["settings"]["state_dir"], "/var/x")


class Explain(unittest.TestCase):
    def test_names_the_pattern_that_decided(self):
        out = "\n".join(b.explain("Allow this command? (y/n)\n", b.GENERIC_KIND, 15))
        self.assertIn("state: waiting", out)
        self.assertRegex(out, r"permission\s+matched")
        self.assertRegex(out, r"busy\s+no match")

    def test_idle_reports_the_last_line(self):
        out = "\n".join(b.explain("done\n> \n", b.GENERIC_KIND, 15))
        self.assertIn("state: idle", out)
        self.assertRegex(out, r"idle\s+last line '> ' matches")

    def test_unknown_says_nothing_matched(self):
        out = "\n".join(b.explain("just text\n", b.GENERIC_KIND, 15))
        self.assertIn("state: unknown", out)
        self.assertIn("matches nothing", out)

    def test_cli_explain_with_a_saved_screen(self):
        import subprocess, tempfile
        with tempfile.TemporaryDirectory() as d:
            scr = os.path.join(d, "screen.txt")
            with open(scr, "w") as f:
                f.write("Traceback (most recent call last):\n")
            r = subprocess.run([sys.executable, os.path.join(HERE, "babysitter"), "--config",
                                os.path.join(HERE, "examples", "three-kinds.toml"),
                                "--explain", "repl", "--screen", scr], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pane repl (kind repl-agent)", r.stdout)
        self.assertIn("state: errored", r.stdout)


class ExampleConfig(unittest.TestCase):
    def setUp(self):
        cfg = b.load_config(os.path.join(HERE, "examples", "three-kinds.toml"))
        self.st, self.kinds, self.panes = b.build(cfg)

    def cls(self, kind, screen):
        return b.classify(screen, self.kinds[kind], 15)

    def test_three_panes_three_kinds(self):
        self.assertEqual([p["kind"] for p in self.panes], ["chat-agent", "repl-agent", "build-loop"])

    def test_chat_agent_states(self):
        self.assertEqual(self.cls("chat-agent", "done\n> \n"), "idle")
        self.assertEqual(self.cls("chat-agent", "working (12s - esc to interrupt)\n"), "busy")
        self.assertEqual(self.cls("chat-agent", "Do you want to proceed?\n"), "waiting")

    def test_repl_agent_states(self):
        self.assertEqual(self.cls("repl-agent", "ok\nrepl$ "), "idle")
        self.assertEqual(self.cls("repl-agent", "\u280b\n"), "busy")
        self.assertEqual(self.cls("repl-agent", "Traceback (most recent call last):\n"), "errored")

    def test_build_loop_states(self):
        self.assertEqual(self.cls("build-loop", "compiling crate 3/9\n"), "busy")
        self.assertEqual(self.cls("build-loop", "test result: FAILED. 1 failed\n"), "errored")
        self.assertEqual(self.cls("build-loop", "done\n$ "), "idle")


class Timestamps(unittest.TestCase):
    def tearDown(self):
        b.TIMESTAMPS = False

    def alert_text(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            b.alert("a: stalled")
        return buf.getvalue()

    def test_off_by_default(self):
        self.assertEqual(self.alert_text(), "ALERT a: stalled\n")

    def test_prefix_when_on(self):
        b.TIMESTAMPS = True
        self.assertRegex(self.alert_text(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d ALERT a: stalled\n$")


class CheckConfig(unittest.TestCase):
    def test_reports_missing_target_and_queue(self):
        old = b.capture
        b.capture = lambda st, t: "screen" if t == "s:0" else None
        try:
            panes = [{"name": "a", "target": "s:0", "queue": "/nonexistent/q.txt"},
                     {"name": "b", "target": "s:1"},
                     {"name": "c", "target": "s:0"}]
            lines, problems = b.check_config({}, panes)
        finally:
            b.capture = old
        self.assertEqual(problems, 2)
        self.assertIn("queue file /nonexistent/q.txt does not exist", lines[0])
        self.assertIn("tmux target s:1 not found", lines[1])
        self.assertTrue(lines[2].endswith("ok"))


class Queue(unittest.TestCase):
    def test_pop_skips_blanks_and_comments(self):
        with tempfile.TemporaryDirectory() as d:
            q = os.path.join(d, "q.txt")
            with open(q, "w") as f:
                f.write("# note\n\nfirst\nsecond\n")
            self.assertTrue(b.queue_has(q))
            self.assertEqual(b.pop_queue(q), "first")
            self.assertEqual(_read(q), "# note\n\nsecond\n")
            self.assertEqual(b.pop_queue(q), "second")
            self.assertFalse(b.queue_has(q))
            self.assertIsNone(b.pop_queue(q))

    def test_missing_queue(self):
        self.assertIsNone(b.pop_queue("/nonexistent/queue.txt"))
        self.assertFalse(b.queue_has(""))


class MiniToml(unittest.TestCase):
    def test_sample_subset(self):
        cfg = b.mini_toml(
            "[settings]\nsocket = \"f\" # c\nstall_checks = 5\nflag = true\n"
            "[kinds.x]\nidle = ['^>$', \"a\\\\b\"]\n"
            "[[panes]]\nname = \"a\"\ntarget = \"f:0\"\n[[panes]]\nname = \"b\"\ntarget = \"f:1\"\n")
        self.assertEqual(cfg["settings"], {"socket": "f", "stall_checks": 5, "flag": True})
        self.assertEqual(cfg["kinds"]["x"]["idle"], ["^>$", "a\\b"])
        self.assertEqual([p["name"] for p in cfg["panes"]], ["a", "b"])

    def test_multiline_array(self):
        cfg = b.mini_toml("[k]\nidle = [\n  'a',\n  'b',\n]\n")
        self.assertEqual(cfg["k"]["idle"], ["a", "b"])

    def test_hash_inside_string_is_kept(self):
        self.assertEqual(b.mini_toml("x = 'a#b'\n")["x"], "a#b")


if __name__ == "__main__":
    unittest.main()
