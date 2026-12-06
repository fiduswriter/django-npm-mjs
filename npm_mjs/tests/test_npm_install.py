import json
import os
import tempfile
import unittest
from unittest.mock import patch

import django
from django.conf import settings

if not settings.configured:
    settings.configure(
        INSTALLED_APPS=["django.contrib.contenttypes"],
        USE_TZ=True,
    )
    django.setup()

from npm_mjs.management.commands import npm_install


class TestPnpmWorkspaceConfig(unittest.TestCase):
    def test_creates_workspace_with_hoist_patterns(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            workspace = os.path.join(tmpdir, "pnpm-workspace.yaml")
            npm_install._write_pnpm_workspace_config(
                workspace,
                ["*@fiduswriter*", "fwtoolkit"],
                {},
            )
            with open(workspace) as f:
                content = f.read()

        self.assertEqual(
            content,
            'publicHoistPattern:\n  - "*@fiduswriter*"\n  - "fwtoolkit"\n',
        )

    def test_creates_workspace_with_overrides_only(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            workspace = os.path.join(tmpdir, "pnpm-workspace.yaml")
            npm_install._write_pnpm_workspace_config(
                workspace,
                [],
                {"fwtoolkit": "^1.0.12"},
            )
            with open(workspace) as f:
                content = f.read()

        self.assertEqual(
            content,
            'overrides:\n  "fwtoolkit": "^1.0.12"\n',
        )

    def test_replaces_existing_overrides_and_preserves_other_keys(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            workspace = os.path.join(tmpdir, "pnpm-workspace.yaml")
            with open(workspace, "w") as f:
                f.write(
                    "allowBuilds:\n"
                    "  core-js-pure: set this to true or false\n"
                    "overrides:\n"
                    '  "fwtoolkit": "1.0.11"\n'
                    "publicHoistPattern:\n"
                    '  - "*@fiduswriter*"\n',
                )

            npm_install._write_pnpm_workspace_config(
                workspace,
                ["*@fiduswriter*"],
                {"fwtoolkit": "^1.0.12"},
            )

            with open(workspace) as f:
                content = f.read()

        self.assertIn('  "fwtoolkit": "^1.0.12"\n', content)
        self.assertNotIn("1.0.11", content)
        self.assertIn("allowBuilds:", content)
        self.assertIn("publicHoistPattern:", content)

    def test_strips_generated_pnpm_field(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            package_path = os.path.join(tmpdir, "package.json")
            with open(package_path, "w") as f:
                json.dump({"dependencies": {"x": "1"}, "pnpm": {"overrides": {}}}, f)

            with patch.object(npm_install, "TRANSPILE_CACHE_PATH", tmpdir):
                npm_install._strip_generated_pnpm_field()

            with open(package_path) as f:
                package = json.load(f)

        self.assertEqual(package, {"dependencies": {"x": "1"}})

    def test_collects_overrides_from_merged_package(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            package_path = os.path.join(tmpdir, "package.json")
            with open(package_path, "w") as f:
                json.dump({"pnpm": {"overrides": {"fwtoolkit": "^1.0.12"}}}, f)

            with patch.object(
                npm_install,
                "TRANSPILE_CACHE_PATH",
                tmpdir,
            ), patch.object(
                settings,
                "NPM_MJS_PNPM_OVERRIDES",
                {"fwtoolkit": "^1.0.11", "other": "^1.0.0"},
                create=True,
            ):
                overrides = npm_install._pnpm_workspace_overrides()

        self.assertEqual(
            overrides,
            {"fwtoolkit": "^1.0.12", "other": "^1.0.0"},
        )


class TestPnpmInstallArgs(unittest.TestCase):
    def test_uses_kebab_case_release_age(self):
        args = npm_install._pnpm_install_args()

        self.assertEqual(args[0], "install")
        self.assertIn("--config.minimum-release-age=0", args)
        self.assertNotIn("--config.minimumReleaseAge=0", args)
        self.assertIn("--config.strict-dep-builds=false", args)

    def test_never_contains_both_release_age_spellings(self):
        with patch.object(
            settings,
            "NPM_MJS_PNPM_INSTALL_ARGS",
            ["--config.minimumReleaseAge=0"],
            create=True,
        ):
            args = npm_install._pnpm_install_args()

        self.assertEqual(
            [arg for arg in args if arg.startswith("--config.minimum")],
            ["--config.minimum-release-age=0"],
        )

    def test_appends_extra_install_args(self):
        with patch.object(
            settings,
            "NPM_MJS_PNPM_INSTALL_ARGS",
            ["--frozen-lockfile", "--config.minimum-release-age=0"],
            create=True,
        ):
            args = npm_install._pnpm_install_args()

        self.assertEqual(
            args,
            [
                "install",
                "--config.strict-dep-builds=false",
                "--config.minimum-release-age=0",
                "--frozen-lockfile",
            ],
        )


if __name__ == "__main__":
    unittest.main()
