"""Unit tests for the feature launcher with subscription auth and OpenRouter fallback."""

import importlib.util
import io
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


_LAUNCHER_PATH = Path(__file__).resolve().parents[1] / "run_feature_with_fallback.py"
_spec = importlib.util.spec_from_file_location("run_feature_with_fallback", _LAUNCHER_PATH)
_launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_launcher)


FEATURE = "202608312253-aquavoice-transcription"
OAUTH_TOKEN = "oauth-distinctive-secret-value"
OPENROUTER_KEY = "openrouter-distinctive-secret-value"


def _environment(**extra):
    return {
        "PATH": "test-path",
        "CLAUDE_CODE_OAUTH_TOKEN": OAUTH_TOKEN,
        "OPENROUTER_API_KEY": OPENROUTER_KEY,
        **extra,
    }


def _process(text: str, exit_code: int) -> Mock:
    process = Mock()
    process.stdout = io.StringIO(text)
    process.wait.return_value = exit_code
    return process


def _argument_value(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


class FeatureFallbackTests(unittest.TestCase):
    @patch.object(_launcher.subprocess, "Popen")
    def test_Run_SubscriptionSuccess_InvokesOnlyPrimaryProfile(self, popen):
        popen.return_value = _process("completed\n", 0)

        result = _launcher.run(
            FEATURE,
            model="sonnet",
            max_parallel=3,
            dry_run=True,
            allow_dirty=True,
            environ=_environment(),
            output=io.StringIO(),
        )

        self.assertEqual(result, 0)
        popen.assert_called_once()
        argv = popen.call_args.args[0]
        self.assertIsInstance(argv, list)
        self.assertEqual(_argument_value(argv, "--feature"), FEATURE)
        self.assertEqual(_argument_value(argv, "--agent"), "claude-subscription")
        self.assertEqual(_argument_value(argv, "--model"), "sonnet")
        self.assertEqual(_argument_value(argv, "--max-parallel"), "3")
        self.assertIn("--dry-run", argv)
        self.assertIn("--allow-dirty", argv)

    @patch.object(_launcher.subprocess, "Popen")
    def test_Run_AccountHold_RerunsFeatureWithOpenRouterProfile(self, popen):
        popen.side_effect = [
            _process("Your account is on hold and can't use Claude Code\n", 1),
            _process("completed\n", 0),
        ]

        result = _launcher.run(FEATURE, environ=_environment(), output=io.StringIO())

        self.assertEqual(result, 0)
        self.assertEqual(popen.call_count, 2)
        primary_argv = popen.call_args_list[0].args[0]
        fallback_argv = popen.call_args_list[1].args[0]
        self.assertEqual(_argument_value(primary_argv, "--feature"), FEATURE)
        self.assertEqual(_argument_value(fallback_argv, "--feature"), FEATURE)
        self.assertEqual(_argument_value(primary_argv, "--agent"), "claude-subscription")
        self.assertEqual(_argument_value(fallback_argv, "--agent"), "claude-openrouter")

    @patch.object(_launcher.subprocess, "Popen")
    def test_Run_ExpiredOAuth_RerunsFeatureWithOpenRouterProfile(self, popen):
        popen.side_effect = [
            _process("OAuth token has expired; authenticate again\n", 1),
            _process("fallback failed safely\n", 23),
        ]

        result = _launcher.run(FEATURE, environ=_environment(), output=io.StringIO())

        self.assertEqual(result, 23)
        self.assertEqual(popen.call_count, 2)
        fallback_argv = popen.call_args_list[1].args[0]
        self.assertEqual(_argument_value(fallback_argv, "--agent"), "claude-openrouter")

    @patch.object(_launcher.subprocess, "Popen")
    def test_Run_BuildFailure_DoesNotChangeProvider(self, popen):
        popen.return_value = _process("dotnet test failed with error CS1002\n", 1)

        result = _launcher.run(FEATURE, environ=_environment(), output=io.StringIO())

        self.assertEqual(result, 1)
        popen.assert_called_once()

    @patch.object(_launcher.subprocess, "Popen")
    def test_Run_MissingOpenRouterKey_FailsBeforePrimary(self, popen):
        environment = _environment()
        del environment["OPENROUTER_API_KEY"]
        output = io.StringIO()

        result = _launcher.run(FEATURE, environ=environment, output=output)

        self.assertNotEqual(result, 0)
        self.assertEqual(output.getvalue().strip(), "OPENROUTER_API_KEY")
        popen.assert_not_called()

    def test_BuildSubscriptionEnvironment_RemovesApiCredentials(self):
        parent = _environment(
            ANTHROPIC_BASE_URL="https://unexpected.example",
            ANTHROPIC_AUTH_TOKEN="unexpected-auth",
            ANTHROPIC_API_KEY="unexpected-api-key",
            ANTHROPIC_DEFAULT_SONNET_MODEL="unexpected-model",
        )

        result = _launcher.build_subscription_environment(parent)

        self.assertEqual(result["CLAUDE_CODE_OAUTH_TOKEN"], OAUTH_TOKEN)
        self.assertEqual(result["PATH"], "test-path")
        for name in (
            "ANTHROPIC_BASE_URL",
            "ANTHROPIC_AUTH_TOKEN",
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_DEFAULT_SONNET_MODEL",
            "OPENROUTER_API_KEY",
        ):
            self.assertNotIn(name, result)

    def test_BuildOpenRouterEnvironment_RemovesOAuthAndSetsNativeEndpoint(self):
        result = _launcher.build_openrouter_environment(_environment())

        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", result)
        self.assertNotIn("OPENROUTER_API_KEY", result)
        self.assertEqual(result["ANTHROPIC_BASE_URL"], "https://openrouter.ai/api")
        self.assertEqual(result["ANTHROPIC_AUTH_TOKEN"], OPENROUTER_KEY)
        self.assertEqual(result["ANTHROPIC_API_KEY"], "")
        self.assertEqual(
            result["ANTHROPIC_DEFAULT_SONNET_MODEL"],
            "~anthropic/claude-sonnet-latest",
        )

    @patch.object(_launcher.subprocess, "Popen")
    def test_Run_ProfileDiagnostics_RedactSecrets(self, popen):
        popen.side_effect = [
            _process(
                f"Your account is on hold: {OAUTH_TOKEN} and {OPENROUTER_KEY}\n",
                1,
            ),
            _process(f"fallback diagnostic: {OPENROUTER_KEY} {OAUTH_TOKEN}\n", 0),
        ]
        output = io.StringIO()

        result = _launcher.run(FEATURE, environ=_environment(), output=output)

        self.assertEqual(result, 0)
        self.assertNotIn(OAUTH_TOKEN, output.getvalue())
        self.assertNotIn(OPENROUTER_KEY, output.getvalue())
        for call in popen.call_args_list:
            argv = call.args[0]
            self.assertNotIn(OAUTH_TOKEN, argv)
            self.assertNotIn(OPENROUTER_KEY, argv)


if __name__ == "__main__":
    unittest.main()
