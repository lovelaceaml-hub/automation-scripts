"""claude-run, driven against a fake claude CLI and a fake Keychain."""
import json
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / "bin" / "claude-run"

FAKE_CLAUDE = textwrap.dedent("""\
    #!/bin/sh
    # Records its arguments and environment, then behaves as the mode file says.
    # claude-run strips the environment, so the folder is written into the script.
    FAKE_DIR="@DIR@"
    printf '%s\\n' "$@" > "$FAKE_DIR/args"
    env > "$FAKE_DIR/env"
    cat > "$FAKE_DIR/stdin"
    case "$(cat "$FAKE_DIR/mode")" in
      ok) printf 'The answer is 42.\\n' ;;
      signed-out) printf 'Failed to authenticate: this login reached its time limit and cannot be renewed. Run `claude auth login`\\n'; exit 1 ;;
      limit) printf "Claude AI usage limit reached|1765900000\\n"; exit 1 ;;
      limit-stderr) printf "Error: You've hit your limit . resets 3pm\\n" >&2; exit 1 ;;
      empty) exit 0 ;;
      crash) printf 'SECRET ANSWER TEXT\\n'; printf 'SECRET STDERR TEXT\\n' >&2; exit 7 ;;
      slow) sleep 30 ;;
    esac
    """)

FAKE_SECURITY = textwrap.dedent("""\
    #!/bin/sh
    FAKE_DIR="@DIR@"
    if [ -f "$FAKE_DIR/token" ]; then cat "$FAKE_DIR/token"; exit 0; fi
    echo "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
    exit 44
    """)


def write_exec(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class ClaudeRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        write_exec(self.dir / "claude", FAKE_CLAUDE.replace("@DIR@", str(self.dir)))
        write_exec(self.dir / "security", FAKE_SECURITY.replace("@DIR@", str(self.dir)))
        (self.dir / "home").mkdir()
        self.env = {
            "HOME": str(self.dir / "home"),
            "PATH": "/usr/bin:/bin",
            "FAKE_LEAK_CHECK": "must-not-leak",
            "CLAUDE_RUN_BIN": str(self.dir / "claude"),
            "CLAUDE_RUN_SECURITY": str(self.dir / "security"),
            "CLAUDE_RUN_HOME": str(self.dir),
            "CLAUDE_RUN_LOG": str(self.dir / "runs.log"),
            "ANTHROPIC_API_KEY": "must-not-leak",
            "CLAUDECODE": "1",
        }

    def tearDown(self):
        self.tmp.cleanup()

    def run_runner(self, mode, *args, prompt="What is six times seven? PROMPT-MARKER", env=None):
        (self.dir / "mode").write_text(mode)
        return subprocess.run(
            [sys.executable, str(RUNNER), *args], input=prompt, capture_output=True, text=True,
            env={**self.env, **(env or {})}, timeout=60,
        )

    def child_env(self):
        lines = (self.dir / "env").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)

    def logged(self):
        return (self.dir / "runs.log").read_text()

    def test_answer_on_stdout_prompt_on_stdin_and_isolated(self):
        result = self.run_runner("ok", "--model", "haiku", "--caller", "test")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "The answer is 42.\n")
        self.assertEqual(result.stderr, "")
        self.assertIn("PROMPT-MARKER", (self.dir / "stdin").read_text())
        args = (self.dir / "args").read_text().splitlines()
        self.assertEqual(args[:3], ["-p", "--model", "haiku"])
        for flag in ("--strict-mcp-config", "--no-session-persistence", "--setting-sources", "--tools"):
            self.assertIn(flag, args)

    def test_clean_environment_uses_normal_sign_in_without_a_token(self):
        self.run_runner("ok")
        env = self.child_env()
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("CLAUDECODE", env)
        self.assertNotIn("FAKE_LEAK_CHECK", env)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertEqual(env["HOME"], str(self.dir / "home"))

    def test_keychain_token_is_used_when_the_item_exists(self):
        (self.dir / "token").write_text("sk-ant-oat-test\n")
        result = self.run_runner("ok")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.child_env()["CLAUDE_CODE_OAUTH_TOKEN"], "sk-ant-oat-test")
        self.assertIn('"auth": "keychain-token"', self.logged())
        self.assertNotIn("sk-ant-oat-test", self.logged())

    def test_callers_token_wins(self):
        (self.dir / "token").write_text("from-keychain")
        self.run_runner("ok", env={"CLAUDE_CODE_OAUTH_TOKEN": "from-caller"})
        self.assertEqual(self.child_env()["CLAUDE_CODE_OAUTH_TOKEN"], "from-caller")

    def test_signed_out_is_exit_10_with_the_cli_message(self):
        result = self.run_runner("signed-out")
        self.assertEqual(result.returncode, 10)
        self.assertEqual(result.stdout, "")
        self.assertIn("signed-out", result.stderr)
        self.assertIn("Failed to authenticate", result.stderr)

    def test_limit_is_exit_11_from_either_stream(self):
        self.assertEqual(self.run_runner("limit").returncode, 11)
        result = self.run_runner("limit-stderr")
        self.assertEqual(result.returncode, 11)
        self.assertIn("hit your limit", result.stderr)

    def test_timeout_is_exit_12_and_stops_the_child(self):
        result = self.run_runner("slow", "--timeout", "1")
        self.assertEqual(result.returncode, 12)
        self.assertIn("timeout", result.stderr)

    def test_other_failures_are_exit_13_and_never_repeat_output(self):
        for mode in ("crash", "empty"):
            result = self.run_runner(mode)
            self.assertEqual(result.returncode, 13, mode)
            self.assertEqual(result.stdout, "")
            self.assertNotIn("SECRET", result.stderr)
        self.assertNotIn("SECRET", self.logged())

    def test_missing_cli_is_exit_3(self):
        result = self.run_runner("ok", env={"CLAUDE_RUN_BIN": str(self.dir / "nope")})
        self.assertEqual(result.returncode, 3)

    def test_empty_prompt_and_bad_flags_are_exit_2(self):
        self.assertEqual(self.run_runner("ok", prompt="  \n").returncode, 2)
        self.assertEqual(self.run_runner("ok", "--bogus").returncode, 2)
        self.assertEqual(self.run_runner("ok", "--heartbeat", "x").returncode, 2)

    def test_log_never_holds_prompt_or_answer(self):
        self.run_runner("ok", "--caller", "docs-scout")
        log = self.logged()
        self.assertNotIn("PROMPT-MARKER", log)
        self.assertNotIn("42", log)
        row = json.loads(log.splitlines()[-1])
        self.assertEqual((row["caller"], row["status"], row["auth"]), ("docs-scout", "ok", "login"))

    def test_extra_flags_after_double_dash_reach_claude(self):
        self.run_runner("ok", "--", "--max-turns", "1")
        args = (self.dir / "args").read_text().splitlines()
        self.assertEqual(args[-2:], ["--max-turns", "1"])

    def test_health_writes_a_heartbeat(self):
        result = self.run_runner("ok", "--health", "--heartbeat", "claude-runner-health", prompt="")
        self.assertEqual(result.returncode, 0)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["auth"], "login")
        beat = json.loads((self.dir / "heartbeats.jsonl").read_text().splitlines()[-1])
        self.assertEqual(beat["job"], "claude-runner-health")
        self.assertTrue(beat["ok"])
        self.assertIn("haiku", (self.dir / "args").read_text())

    def test_health_failure_beats_not_ok_with_the_reason(self):
        result = self.run_runner("signed-out", "--health", "--heartbeat", "claude-runner-health", prompt="")
        self.assertEqual(result.returncode, 10)
        beat = json.loads((self.dir / "heartbeats.jsonl").read_text().splitlines()[-1])
        self.assertFalse(beat["ok"])
        self.assertTrue(beat["detail"].startswith("signed-out via login"))
        self.assertLessEqual(len(beat["detail"]), 140)


if __name__ == "__main__":
    unittest.main()
